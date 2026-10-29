#!/usr/bin/env python3
"""Observe exact firmware transfer and forwarded downloaded/ acknowledgement.

The override is disarmed by deleting the live marker after both events. No
proxy restart occurs, so an in-flight downloaded/ reply is not interrupted.
"""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import time
from urllib.parse import urlsplit


def append_event(path: Path, config: dict, run_id: str, event: str, **extra: object) -> None:
    payload = {
        "event": event,
        "time": time.time(),
        "run_id": run_id,
        "headband_uuid": config["headband_uuid"],
        "version": config["version"],
        "sha256": config["sha256"],
        "bytes": config["bytes"],
        **extra,
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as output:
        output.write(json.dumps(payload, sort_keys=True) + "\n")
    os.chmod(path, 0o600)


def exact_transfer(entry: dict, config: dict) -> bool:
    if not isinstance(entry, dict):
        return False
    request = entry.get("request")
    if not isinstance(request, dict):
        return False
    return (
        request.get("remote_ip") == config["client_ip"]
        and request.get("uri", "").split("?", 1)[0] == urlsplit(config["firmware_url"]).path
        and request.get("method") == "GET"
        and entry.get("status") == 200
        and entry.get("size") == config["bytes"]
    )


def load_marker(path: Path, config: dict) -> dict | None:
    try:
        marker = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(marker, dict):
        return None
    if marker.get("headband_uuid") != config["headband_uuid"] or marker.get("sha256") != config["sha256"]:
        return None
    if not isinstance(marker.get("expires_epoch"), (int, float)) or time.time() >= marker["expires_epoch"]:
        return None
    return marker


def watch(config: dict, access_log: Path, deadline_seconds: float, poll_seconds: float = 0.1) -> int:
    root = Path(config["runtime_root"])
    marker_path = root / "state" / "armed.json"
    proxy_log = root / "events" / "proxy.jsonl"
    event_log = root / "events" / "watch.jsonl"
    # Open before an operator arms, and follow only new lines. This prevents
    # stale transfer/ack lines from satisfying a new run.
    with access_log.open("r", encoding="utf-8") as initial_access, proxy_log.open("a+", encoding="utf-8") as proxy:
        access = initial_access
        access.seek(0, os.SEEK_END)
        proxy.seek(0, os.SEEK_END)
        started = None
        run_id = None
        transferred = False
        acknowledged = False
        while started is None or time.monotonic() - started < deadline_seconds:
            marker = load_marker(marker_path, config)
            if marker is None:
                if run_id is not None:
                    append_event(event_log, config, run_id, "externally_disarmed")
                    return 2
                time.sleep(poll_seconds)
                continue
            if run_id is None:
                run_id = marker["run_id"]
                armed_epoch = marker["armed_epoch"]
                started = time.monotonic()
                append_event(event_log, config, run_id, "watch_armed")
            if marker["run_id"] != run_id:
                raise RuntimeError("arm marker changed during watch run")
            while line := access.readline():
                try:
                    entry = json.loads(line)
                except ValueError:
                    continue
                if isinstance(entry, dict) and isinstance(entry.get("ts"), (int, float)) and entry["ts"] >= armed_epoch and exact_transfer(entry, config) and not transferred:
                    transferred = True
                    append_event(event_log, config, run_id, "firmware_transfer_completed", status=200)
            # Caddy may roll its access log. Follow the new inode after
            # consuming the old one so a full transfer is not silently lost.
            try:
                rotated = access_log.stat().st_ino != os.fstat(access.fileno()).st_ino
            except FileNotFoundError:
                rotated = False
            if rotated:
                if access is not initial_access:
                    access.close()
                try:
                    access = access_log.open("r", encoding="utf-8")
                except OSError as exc:
                    marker_path.unlink(missing_ok=True)
                    append_event(event_log, config, run_id, "watch_error_disarmed", error_type=type(exc).__name__)
                    return 2
            while line := proxy.readline():
                try:
                    entry = json.loads(line)
                except ValueError:
                    continue
                if isinstance(entry, dict) and entry.get("run_id") == run_id and entry.get("event") == "downloaded_acknowledged" and entry.get("method") == "POST" and isinstance(entry.get("status"), int) and 200 <= entry["status"] < 300 and isinstance(entry.get("time"), (int, float)) and entry["time"] >= armed_epoch and not acknowledged:
                    acknowledged = True
                    append_event(event_log, config, run_id, "downloaded_acknowledged", status=entry["status"], method=entry.get("method"))
            if transferred and acknowledged:
                # The mitmproxy response hook can log the acknowledgement just
                # before the downstream reply flushes. A short grace period
                # avoids tearing it down; removing the marker itself does not
                # restart or stop any service.
                time.sleep(2)
                current = load_marker(marker_path, config)
                if current is None or current["run_id"] != run_id:
                    raise RuntimeError("arm marker changed before disarm")
                marker_path.unlink()
                append_event(event_log, config, run_id, "override_disarmed")
                return 0
            time.sleep(poll_seconds)
        if run_id is not None:
            marker_path.unlink(missing_ok=True)
            append_event(event_log, config, run_id, "watch_timeout_disarmed", transferred=transferred, acknowledged=acknowledged)
        if access is not initial_access:
            access.close()
        return 2


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, default=Path("/var/lib/dreem-ota/config.json"))
    parser.add_argument("--access-log", type=Path, default=Path("/var/log/dreem-ota/caddy-access.json"))
    parser.add_argument("--deadline-seconds", type=float, default=7200)
    args = parser.parse_args()
    config = json.loads(args.config.read_text(encoding="utf-8"))
    return watch(config, args.access_log, args.deadline_seconds)


if __name__ == "__main__":
    raise SystemExit(main())
