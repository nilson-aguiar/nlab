#!/usr/bin/env python3
"""Long-lived channel watcher for yt-dlp with crash-safe .part recovery and Stash scan triggers."""

from __future__ import annotations

import datetime
import json
import logging
import os
import signal
import stat
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Mapping


LOG_FORMAT = "%(asctime)s [%(levelname)s] %(message)s"
logging.basicConfig(stream=sys.stdout, level=logging.INFO, format=LOG_FORMAT)
logger = logging.getLogger("ytdlp-watcher")

METADATA_SCAN_MUTATION = (
    "mutation MetadataScan($input: ScanMetadataInput!) {\n"
    "  metadataScan(input: $input)\n"
    "}"
)
METADATA_SCAN_VARIABLES = {
    "input": {
        "scanGenerateClipPreviews": True,
        "scanGenerateCovers": True,
        "scanGenerateImagePreviews": True,
        "scanGeneratePhashes": True,
        "scanGeneratePreviews": True,
        "scanGenerateSprites": True,
        "scanGenerateThumbnails": True,
    }
}

stop_event = threading.Event()


@dataclass(frozen=True)
class WatcherConfig:
    """Runtime configuration resolved from environment variables."""

    channel: str
    video_url: str
    download_dir: str
    until_date: str
    poll_interval_seconds: int
    segment_gap_seconds: int
    max_duration_seconds: int
    graceful_stop_timeout_seconds: int
    scan_on_download: bool
    stash_url: str
    stash_token: str


def _parse_bool(raw: str | None, default: bool = True) -> bool:
    if raw is None or raw == "":
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def _parse_int(raw: str | None, default: int, name: str) -> int:
    if raw is None or raw.strip() == "":
        return default
    try:
        return int(raw.strip())
    except ValueError as exc:
        raise ValueError(f"Invalid integer for {name}: {raw!r}") from exc


def resolve_stash_url(env: Mapping[str, str] | None = None) -> str:
    """Resolve the Stash GraphQL endpoint from STASH_URL or Kubernetes service env vars."""
    source = env if env is not None else os.environ
    explicit = source.get("STASH_URL", "").strip()
    if explicit:
        return explicit
    host = source.get("STASH_SERVICE_HOST", "").strip()
    if not host:
        return ""
    port = source.get("STASH_SERVICE_PORT", "").strip() or "9999"
    return f"http://{host}:{port}/graphql"


def load_config(env: Mapping[str, str] | None = None) -> WatcherConfig:
    """Load and validate watcher configuration from environment variables."""
    source = env if env is not None else os.environ
    channel = source.get("CHANNEL", "").strip()
    video_url = source.get("VIDEO_URL", "").strip()
    if not channel:
        raise ValueError("CHANNEL environment variable is required")
    if not video_url:
        raise ValueError("VIDEO_URL environment variable is required")

    return WatcherConfig(
        channel=channel,
        video_url=video_url,
        download_dir=source.get("DOWNLOAD_DIR", "/downloads").strip() or "/downloads",
        until_date=source.get("UNTIL_DATE", "").strip(),
        poll_interval_seconds=max(
            1, _parse_int(source.get("POLL_INTERVAL_SECONDS"), 60, "POLL_INTERVAL_SECONDS")
        ),
        segment_gap_seconds=max(
            0, _parse_int(source.get("SEGMENT_GAP_SECONDS"), 2, "SEGMENT_GAP_SECONDS")
        ),
        max_duration_seconds=max(
            0, _parse_int(source.get("MAX_DURATION_SECONDS"), 1800, "MAX_DURATION_SECONDS")
        ),
        graceful_stop_timeout_seconds=max(
            1,
            _parse_int(
                source.get("GRACEFUL_STOP_TIMEOUT_SECONDS"),
                240,
                "GRACEFUL_STOP_TIMEOUT_SECONDS",
            ),
        ),
        scan_on_download=_parse_bool(source.get("SCAN_ON_DOWNLOAD"), default=True),
        stash_url=resolve_stash_url(source),
        stash_token=source.get("STASH_TOKEN", "").strip(),
    )


def _resolve_collision_safe_path(dst: str) -> str:
    """Return dst unless a non-empty file already exists there, otherwise add a UTC recovery suffix."""
    try:
        if not os.path.exists(dst) or os.path.getsize(dst) == 0:
            return dst
    except OSError:
        return dst

    stem, ext = os.path.splitext(dst)
    stamp = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%d-%H%M%S")
    candidate = f"{stem}.recovered-{stamp}{ext}"
    counter = 1
    while os.path.exists(candidate):
        candidate = f"{stem}.recovered-{stamp}-{counter}{ext}"
        counter += 1
    return candidate


def cleanup_and_rename_parts(channel: str, download_dir: str) -> list[str]:
    """Remove orphaned fragment/ytdl files and safely finalize non-empty .part recordings."""
    renamed: list[str] = []
    channel_lower = channel.lower()

    try:
        entries = list(os.scandir(download_dir))
    except FileNotFoundError:
        logger.warning("Download directory %s does not exist yet", download_dir)
        return renamed

    for entry in sorted(entries, key=lambda e: e.name):
        name = entry.name
        lower_name = name.lower()
        if not lower_name.startswith(channel_lower):
            continue

        try:
            st = entry.stat(follow_symlinks=False)
        except FileNotFoundError:
            continue

        if not stat.S_ISREG(st.st_mode):
            continue

        src = entry.path
        if ".part-frag" in lower_name or lower_name.endswith(".part.ytdl"):
            try:
                os.unlink(src)
                logger.info("Removed orphaned temp file %s", name)
            except FileNotFoundError:
                pass
            except OSError as exc:
                logger.warning("Failed to remove orphaned temp file %s: %s", name, exc)
            continue

        if lower_name.endswith(".part"):
            if st.st_size == 0:
                try:
                    os.unlink(src)
                    logger.info("Removed empty 0-byte .part file %s", name)
                except FileNotFoundError:
                    pass
                except OSError as exc:
                    logger.warning("Failed to remove empty .part file %s: %s", name, exc)
                continue

            base_dst = src[: -len(".part")]
            dst = _resolve_collision_safe_path(base_dst)
            try:
                os.replace(src, dst)
                dst_name = os.path.basename(dst)
                renamed.append(dst_name)
                logger.info(
                    "Recovered .part file %s -> %s (%d bytes)",
                    name,
                    dst_name,
                    st.st_size,
                )
            except OSError as exc:
                logger.warning("Failed to rename .part file %s -> %s: %s", name, dst, exc)

    return renamed


def snapshot_channel_files(channel: str, download_dir: str) -> dict[str, tuple[int, int]]:
    """Capture (size, mtime_ns) of completed non-temp files matching this channel."""
    snapshot: dict[str, tuple[int, int]] = {}
    channel_lower = channel.lower()

    try:
        entries = os.scandir(download_dir)
    except FileNotFoundError:
        return snapshot

    with entries:
        for entry in entries:
            lower_name = entry.name.lower()
            if not lower_name.startswith(channel_lower):
                continue
            if (
                lower_name.endswith(".part")
                or lower_name.endswith(".ytdl")
                or ".part-frag" in lower_name
            ):
                continue
            try:
                st = entry.stat(follow_symlinks=False)
            except FileNotFoundError:
                continue
            if stat.S_ISREG(st.st_mode) and st.st_size > 0:
                snapshot[entry.name] = (st.st_size, st.st_mtime_ns)

    return snapshot


def trigger_stash_scan(
    stash_url: str,
    stash_token: str,
    scan_enabled: bool = True,
    warn_state: dict[str, bool] | None = None,
) -> bool:
    """Trigger Stash MetadataScan GraphQL mutation without raising on transient failures."""
    if not scan_enabled:
        return False

    if not stash_url or not stash_token:
        if warn_state is None or not warn_state.get("missing_scan_cfg"):
            logger.warning(
                "Skipping Stash scan trigger: missing %s",
                "STASH_URL/STASH_SERVICE_HOST" if not stash_url else "STASH_TOKEN",
            )
            if warn_state is not None:
                warn_state["missing_scan_cfg"] = True
        return False

    payload = json.dumps(
        {
            "operationName": "MetadataScan",
            "variables": METADATA_SCAN_VARIABLES,
            "query": METADATA_SCAN_MUTATION,
        }
    ).encode("utf-8")

    req = urllib.request.Request(
        stash_url,
        data=payload,
        headers={
            "ApiKey": stash_token,
            "Content-Type": "application/json",
        },
        method="POST",
    )

    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            body = resp.read().decode("utf-8", errors="replace")
            snippet = body[:200].replace("\n", " ")
            logger.info("Triggered Stash scan (HTTP %s): %s", resp.status, snippet)
            return True
    except (urllib.error.HTTPError, urllib.error.URLError, OSError, ValueError) as exc:
        logger.warning("Failed to trigger Stash scan at %s: %s", stash_url, exc)
        return False


def stop_process_gracefully(
    proc: subprocess.Popen[bytes] | subprocess.Popen[str],
    timeout_s: int,
    reason: str,
) -> None:
    """Send SIGINT to yt-dlp process group and escalate to SIGTERM/SIGKILL only on timeout."""
    if proc.poll() is not None:
        return

    logger.info("%s; sending SIGINT to yt-dlp process group (pid=%d)", reason, proc.pid)
    try:
        os.killpg(proc.pid, signal.SIGINT)
    except ProcessLookupError:
        proc.wait()
        return

    try:
        proc.wait(timeout=timeout_s)
        logger.info("yt-dlp terminated cleanly after SIGINT (rc=%s)", proc.returncode)
        return
    except subprocess.TimeoutExpired:
        logger.warning(
            "yt-dlp did not exit within %ds after SIGINT; sending SIGTERM",
            timeout_s,
        )

    try:
        os.killpg(proc.pid, signal.SIGTERM)
    except ProcessLookupError:
        proc.wait()
        return

    try:
        proc.wait(timeout=10)
        logger.warning("yt-dlp terminated after SIGTERM (rc=%s)", proc.returncode)
        return
    except subprocess.TimeoutExpired:
        logger.warning("yt-dlp did not exit after SIGTERM; sending SIGKILL")

    try:
        os.killpg(proc.pid, signal.SIGKILL)
    except ProcessLookupError:
        pass
    proc.wait(timeout=5)


def reap_children() -> None:
    """Reap any orphaned child processes without blocking."""
    while True:
        try:
            pid, _ = os.waitpid(-1, os.WNOHANG)
        except ChildProcessError:
            break
        if pid == 0:
            break


def is_past_until_date(until_date: str, today: datetime.date | None = None) -> bool:
    """Return True if until_date is set and strictly earlier than today's YYYY-MM-DD date."""
    if not until_date:
        return False
    current = (today or datetime.date.today()).isoformat()
    return current > until_date


def install_signal_handlers(evt: threading.Event | None = None) -> None:
    """Register SIGTERM/SIGINT handlers that set the target stop event."""
    target = evt if evt is not None else stop_event

    def _handle_signal(signum: int, _frame: object) -> None:
        sig_name = signal.Signals(signum).name
        logger.info("Received %s; shutting down gracefully...", sig_name)
        target.set()

    signal.signal(signal.SIGTERM, _handle_signal)
    signal.signal(signal.SIGINT, _handle_signal)


def run_watcher(config: WatcherConfig, stop_evt: threading.Event | None = None) -> int:
    """Run startup crash recovery and the continuous channel polling/recording loop."""
    evt = stop_evt if stop_evt is not None else stop_event
    warn_state: dict[str, bool] = {}

    logger.info(
        "Starting watcher: channel=%s download_dir=%s poll_interval=%ds "
        "segment_gap=%ds max_duration=%ds graceful_timeout=%ds until_date=%s "
        "scan_on_download=%s stash_url=%s",
        config.channel,
        config.download_dir,
        config.poll_interval_seconds,
        config.segment_gap_seconds,
        config.max_duration_seconds,
        config.graceful_stop_timeout_seconds,
        config.until_date or "<none>",
        config.scan_on_download,
        config.stash_url or "<unset>",
    )

    # Step A: Always run startup crash recovery BEFORE checking UNTIL_DATE.
    recovered = cleanup_and_rename_parts(config.channel, config.download_dir)
    if recovered:
        logger.info("Startup recovery finalized files: %s", ", ".join(recovered))
        trigger_stash_scan(
            config.stash_url,
            config.stash_token,
            scan_enabled=config.scan_on_download,
            warn_state=warn_state,
        )

    output_template = os.path.join(config.download_dir, "%(title)s - [%(id)s].%(ext)s")

    # Step B: Main polling and segment recording loop.
    while not evt.is_set():
        if is_past_until_date(config.until_date):
            logger.info(
                "Channel %s until date (%s) has passed. Entering idle state.",
                config.channel,
                config.until_date,
            )
            evt.wait()
            break

        before = snapshot_channel_files(config.channel, config.download_dir)
        start_time = time.monotonic()
        hit_max_duration = False

        logger.info("Checking/starting yt-dlp for channel %s", config.channel)
        proc = subprocess.Popen(
            ["yt-dlp", "--no-cache-dir", "-o", output_template, config.video_url],
            start_new_session=True,
        )

        while proc.poll() is None:
            if evt.is_set():
                stop_process_gracefully(
                    proc,
                    config.graceful_stop_timeout_seconds,
                    "Received termination signal",
                )
                break
            if (
                config.max_duration_seconds > 0
                and (time.monotonic() - start_time) >= config.max_duration_seconds
            ):
                hit_max_duration = True
                stop_process_gracefully(
                    proc,
                    config.graceful_stop_timeout_seconds,
                    f"Reached max segment duration ({config.max_duration_seconds}s)",
                )
                break
            evt.wait(1.0)

        proc.wait()
        reap_children()

        renamed = cleanup_and_rename_parts(config.channel, config.download_dir)
        after = snapshot_channel_files(config.channel, config.download_dir)
        changed_files = [name for name, meta in after.items() if before.get(name) != meta]

        if renamed or changed_files:
            logger.info(
                "Detected finalized/updated recordings (renamed=%s, changed=%s)",
                renamed,
                changed_files,
            )
            trigger_stash_scan(
                config.stash_url,
                config.stash_token,
                scan_enabled=config.scan_on_download,
                warn_state=warn_state,
            )

        if evt.is_set():
            break

        delay = (
            config.segment_gap_seconds
            if hit_max_duration
            else config.poll_interval_seconds
        )
        if delay > 0:
            evt.wait(delay)

    logger.info("Watcher exiting cleanly for channel %s", config.channel)
    return 0


def main() -> int:
    """Entrypoint for the watcher container."""
    install_signal_handlers(stop_event)
    config = load_config()
    return run_watcher(config, stop_event)


if __name__ == "__main__":
    sys.exit(main())
