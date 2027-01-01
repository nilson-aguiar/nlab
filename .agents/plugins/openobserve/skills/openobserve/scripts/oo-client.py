#!/usr/bin/env python3
"""Direct REST API client helper for OpenObserve (Basic Auth via env)."""
import base64
import json
import os
import re
import subprocess
import sys


def _parse_bool(val: str) -> bool:
    return val.strip().lower() in ("1", "true", "yes", "on")


def _normalize_base_url(raw_url: str) -> str:
    url = raw_url.strip().rstrip("/")
    url = re.sub(r"/api/[^/]+/mcp$", "", url)
    if url.endswith("/mcp"):
        url = url[:-4]
    return url.rstrip("/")


def _build_auth_header() -> str:
    basic_auth = os.environ.get("OPENOBSERVE_BASIC_AUTH", "").strip()
    if basic_auth:
        if basic_auth.lower().startswith("basic "):
            basic_auth = basic_auth[6:].strip()
        if not basic_auth:
            raise ValueError("OPENOBSERVE_BASIC_AUTH is set but empty.")
        return f"Basic {basic_auth}"

    user = os.environ.get("OPENOBSERVE_USER", "")
    password = os.environ.get("OPENOBSERVE_PASSWORD", "")
    if not user or not password:
        raise ValueError(
            "Set either OPENOBSERVE_BASIC_AUTH or both OPENOBSERVE_USER and OPENOBSERVE_PASSWORD."
        )
    token = base64.b64encode(f"{user}:{password}".encode("utf-8")).decode("ascii")
    return f"Basic {token}"


def main() -> int:
    raw_url = os.environ.get("OPENOBSERVE_URL", "")
    org = os.environ.get("OPENOBSERVE_ORG", "default").strip() or "default"

    base_url = _normalize_base_url(raw_url)
    if not base_url:
        sys.stderr.write("Error: OPENOBSERVE_URL must be set in encrypted env file.\n")
        return 1

    try:
        auth_header = _build_auth_header()
    except ValueError as exc:
        sys.stderr.write(f"Error: {exc}\n")
        return 1

    endpoint = os.environ.get("OO_REQ_ENDPOINT", "").strip() or f"/api/{org}/streams"
    endpoint = endpoint.replace("{org}", org)
    if not endpoint.startswith("/"):
        endpoint = "/" + endpoint

    raw_args_json = os.environ.get("OO_REQ_ARGS_JSON", "[]")
    try:
        extra_args = json.loads(raw_args_json)
    except Exception:
        extra_args = []

    url = f"{base_url}{endpoint}"

    cmd = ["curl", "-sS"]
    if _parse_bool(os.environ.get("OPENOBSERVE_INSECURE_TLS", "false")):
        cmd.append("-k")
    cmd.extend(["-H", f"Authorization: {auth_header}", "-H", "Content-Type: application/json"])

    has_data = any(a in ("-d", "--data", "--data-raw", "--data-binary") for a in extra_args)
    has_method = any(a in ("-X", "--request") for a in extra_args)

    if not has_method:
        cmd.extend(["-X", "POST" if has_data else "GET"])

    cmd.extend(extra_args)
    cmd.append(url)

    res = subprocess.run(cmd)
    return res.returncode


if __name__ == "__main__":
    sys.exit(main())
