#!/usr/bin/env python3
"""Stdio <-> Streamable HTTP MCP bridge for OpenObserve."""
import base64
import json
import os
import signal
import ssl
import sys
import urllib.error
import urllib.request


def _parse_bool(val: str) -> bool:
    return val.strip().lower() in ("1", "true", "yes", "on")


def _build_endpoint(raw_url: str, org: str) -> str:
    url = raw_url.strip().rstrip("/")
    if not url:
        raise ValueError("OPENOBSERVE_URL must be set in the encrypted env file.")
    if url.endswith("/mcp"):
        return url
    return f"{url}/api/{org}/mcp"


def _build_auth_header() -> tuple[str, list[str]]:
    secrets_to_scrub: list[str] = []
    basic_auth = os.environ.get("OPENOBSERVE_BASIC_AUTH", "").strip()
    if basic_auth:
        if basic_auth.lower().startswith("basic "):
            basic_auth = basic_auth[6:].strip()
        if not basic_auth:
            raise ValueError("OPENOBSERVE_BASIC_AUTH is set but empty.")
        secrets_to_scrub.append(basic_auth)
        return f"Basic {basic_auth}", secrets_to_scrub

    user = os.environ.get("OPENOBSERVE_USER", "")
    password = os.environ.get("OPENOBSERVE_PASSWORD", "")
    if not user or not password:
        raise ValueError(
            "Set either OPENOBSERVE_BASIC_AUTH or both OPENOBSERVE_USER and OPENOBSERVE_PASSWORD."
        )
    token = base64.b64encode(f"{user}:{password}".encode("utf-8")).decode("ascii")
    secrets_to_scrub.extend([token, password])
    return f"Basic {token}", secrets_to_scrub


def _scrub(text: str, secrets: list[str], limit: int = 500) -> str:
    cleaned = text
    for secret in secrets:
        if secret:
            cleaned = cleaned.replace(secret, "[REDACTED]")
    cleaned = cleaned.replace("\r", " ").replace("\n", " ").strip()
    if len(cleaned) > limit:
        cleaned = cleaned[:limit] + "..."
    return cleaned


def _write_stdout_json(obj: object) -> None:
    sys.stdout.write(json.dumps(obj, separators=(",", ":")) + "\n")
    sys.stdout.flush()


def _emit_error(msg_id: object, message: str, code: int = -32000) -> None:
    _write_stdout_json(
        {
            "jsonrpc": "2.0",
            "id": msg_id,
            "error": {
                "code": code,
                "message": message,
            },
        }
    )


def _handle_payload(payload_text: str, state: dict[str, str | None]) -> None:
    stripped = payload_text.strip()
    if not stripped:
        return
    try:
        parsed = json.loads(stripped)
    except json.JSONDecodeError:
        sys.stderr.write("Warning: received non-JSON payload from OpenObserve MCP server.\n")
        sys.stderr.flush()
        return

    if isinstance(parsed, dict):
        result = parsed.get("result")
        if isinstance(result, dict):
            proto = result.get("protocolVersion")
            if isinstance(proto, str) and proto:
                state["protocol_version"] = proto
    _write_stdout_json(parsed)


def _close_session(
    endpoint: str,
    auth_header: str,
    ssl_context: ssl.SSLContext | None,
    state: dict[str, str | None],
) -> None:
    session_id = state.get("session_id")
    if not session_id:
        return
    headers = {
        "Authorization": auth_header,
        "Mcp-Session-Id": session_id,
    }
    if state.get("protocol_version"):
        headers["MCP-Protocol-Version"] = state["protocol_version"]
    req = urllib.request.Request(endpoint, method="DELETE", headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=2, context=ssl_context):
            pass
    except Exception:
        pass
    finally:
        state["session_id"] = None


def main() -> int:
    try:
        org = os.environ.get("OPENOBSERVE_ORG", "default").strip() or "default"
        endpoint = _build_endpoint(os.environ.get("OPENOBSERVE_URL", ""), org)
        auth_header, secrets_to_scrub = _build_auth_header()
        timeout_raw = os.environ.get("OPENOBSERVE_TIMEOUT", "120").strip() or "120"
        timeout = float(timeout_raw)
    except ValueError as exc:
        sys.stderr.write(f"Error: {exc}\n")
        return 1

    ssl_context: ssl.SSLContext | None = None
    if _parse_bool(os.environ.get("OPENOBSERVE_INSECURE_TLS", "false")):
        ssl_context = ssl._create_unverified_context()

    state: dict[str, str | None] = {
        "session_id": None,
        "protocol_version": None,
    }
    shutting_down = False

    def _on_signal(_signum: int, _frame: object) -> None:
        nonlocal shutting_down
        if shutting_down:
            return
        shutting_down = True
        _close_session(endpoint, auth_header, ssl_context, state)
        sys.exit(0)

    signal.signal(signal.SIGINT, _on_signal)
    signal.signal(signal.SIGTERM, _on_signal)

    try:
        for raw_line in sys.stdin:
            line = raw_line.strip()
            if not line:
                continue

            try:
                msg = json.loads(line)
            except json.JSONDecodeError as exc:
                sys.stderr.write(f"Error: invalid JSON-RPC input on stdin: {exc}\n")
                sys.stderr.flush()
                continue

            is_request = isinstance(msg, dict) and "id" in msg
            msg_id = msg.get("id") if isinstance(msg, dict) else None
            req_proto: str | None = None
            if (
                isinstance(msg, dict)
                and msg.get("method") == "initialize"
                and isinstance(msg.get("params"), dict)
            ):
                candidate = msg["params"].get("protocolVersion")
                if isinstance(candidate, str) and candidate:
                    req_proto = candidate

            headers = {
                "Content-Type": "application/json",
                "Accept": "application/json, text/event-stream",
                "Authorization": auth_header,
            }
            if state["session_id"]:
                headers["Mcp-Session-Id"] = state["session_id"]
            if state["protocol_version"]:
                headers["MCP-Protocol-Version"] = state["protocol_version"]

            req = urllib.request.Request(
                endpoint,
                data=line.encode("utf-8"),
                method="POST",
                headers=headers,
            )

            try:
                with urllib.request.urlopen(req, timeout=timeout, context=ssl_context) as resp:
                    new_session_id = resp.headers.get("Mcp-Session-Id")
                    if new_session_id:
                        state["session_id"] = new_session_id.strip()

                    if resp.status in (202, 204):
                        continue

                    content_type = (resp.headers.get("Content-Type") or "").lower()
                    if "text/event-stream" in content_type:
                        data_lines: list[str] = []
                        while True:
                            raw_sse = resp.readline()
                            if not raw_sse:
                                break
                            sse_line = raw_sse.decode("utf-8", errors="replace").rstrip("\r\n")
                            if sse_line == "":
                                if data_lines:
                                    _handle_payload("\n".join(data_lines), state)
                                    data_lines = []
                                continue
                            if sse_line.startswith(":"):
                                continue
                            if sse_line.startswith("data:"):
                                val = sse_line[5:]
                                if val.startswith(" "):
                                    val = val[1:]
                                data_lines.append(val)
                        if data_lines:
                            _handle_payload("\n".join(data_lines), state)
                    else:
                        body_bytes = resp.read()
                        if body_bytes:
                            _handle_payload(body_bytes.decode("utf-8", errors="replace"), state)

                    if req_proto and not state["protocol_version"]:
                        state["protocol_version"] = req_proto

            except urllib.error.HTTPError as exc:
                if exc.code == 404 and state["session_id"]:
                    state["session_id"] = None
                try:
                    err_body = exc.read().decode("utf-8", errors="replace")
                except Exception:
                    err_body = ""
                safe_body = _scrub(err_body, secrets_to_scrub)
                reason = exc.reason or ""
                detail = f"HTTP {exc.code} {reason}".strip()
                if safe_body:
                    detail = f"{detail}: {safe_body}"
                sys.stderr.write(f"Error from OpenObserve MCP server ({detail})\n")
                sys.stderr.flush()
                if is_request:
                    _emit_error(msg_id, f"OpenObserve MCP request failed: {detail}")

            except (urllib.error.URLError, TimeoutError) as exc:
                safe_err = _scrub(str(exc), secrets_to_scrub)
                sys.stderr.write(f"Error connecting to OpenObserve MCP server: {safe_err}\n")
                sys.stderr.flush()
                if is_request:
                    _emit_error(msg_id, f"OpenObserve MCP connection error: {safe_err}")

            except Exception as exc:
                safe_err = _scrub(str(exc), secrets_to_scrub)
                sys.stderr.write(f"Unexpected error in OpenObserve MCP proxy: {safe_err}\n")
                sys.stderr.flush()
                if is_request:
                    _emit_error(msg_id, f"OpenObserve MCP proxy error: {safe_err}")
    finally:
        if not shutting_down:
            _close_session(endpoint, auth_header, ssl_context, state)

    return 0


if __name__ == "__main__":
    sys.exit(main())
