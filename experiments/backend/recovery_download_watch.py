#!/usr/bin/env python3
"""Disarm the one-shot recovery override after its firmware GET completes."""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import subprocess
import tempfile
import time
from urllib.parse import urlsplit


BUNDLE_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_ACCESS_LOG = Path(
    os.environ.get("DREEM_RECOVERY_ACCESS_LOG", "/var/log/caddy/dreem-api-access.json")
)
DEFAULT_ENV_FILE = Path(
    os.environ.get(
        "DREEM_RECOVERY_ENV_FILE", BUNDLE_ROOT / "private" / "recovery.env"
    )
)
DEFAULT_SERVICE = os.environ.get(
    "DREEM_RECOVERY_PROXY_SERVICE", "dreem-firmware-proxy.service"
)


def load_env(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line or line.lstrip().startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        values[key.strip()] = value.strip()
    return values


def append_event(path: Path, event: dict[str, object]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as output:
        output.write(json.dumps(event, sort_keys=True) + "\n")
    os.chmod(path, 0o600)


def disarm(env_file: Path, service_name: str | None) -> None:
    original_stat = env_file.stat()
    lines = env_file.read_text(encoding="utf-8").splitlines()
    replaced = False
    output: list[str] = []
    for line in lines:
        if line.strip() == "DREEM_RECOVERY_ARMED=1" and not replaced:
            output.append("DREEM_RECOVERY_ARMED=0")
            replaced = True
        else:
            output.append(line)
    if not replaced:
        raise RuntimeError("recovery environment was not armed")
    descriptor, temporary_name = tempfile.mkstemp(prefix=f".{env_file.name}.", dir=env_file.parent)
    temporary = Path(temporary_name)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            handle.write("\n".join(output) + "\n")
        os.chown(temporary, original_stat.st_uid, original_stat.st_gid)
        os.replace(temporary, env_file)
    finally:
        temporary.unlink(missing_ok=True)
    os.chmod(env_file, 0o600)
    if service_name:
        subprocess.run(["systemctl", "restart", service_name], check=True)


def parse_remote_ips(cli_values: list[str] | None, env: dict[str, str]) -> set[str]:
    values = cli_values or []
    if not values:
        configured = env.get("DREEM_RECOVERY_REMOTE_IPS", "")
        values = configured.replace(",", " ").split()
    remote_ips = {value.strip() for value in values if value.strip()}
    if not remote_ips:
        raise RuntimeError(
            "configure DREEM_RECOVERY_REMOTE_IPS or pass at least one --remote-ip"
        )
    return remote_ips


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--access-log", type=Path, default=DEFAULT_ACCESS_LOG)
    parser.add_argument("--env-file", type=Path, default=DEFAULT_ENV_FILE)
    parser.add_argument(
        "--event-log",
        type=Path,
        help="default: recovery-download-watch.jsonl next to --env-file",
    )
    parser.add_argument(
        "--remote-ip",
        action="append",
        help="allowed headset source IP (repeatable; env fallback: DREEM_RECOVERY_REMOTE_IPS)",
    )
    parser.add_argument("--deadline-seconds", type=float, default=2 * 60 * 60)
    parser.add_argument("--service-name", default=DEFAULT_SERVICE)
    parser.add_argument(
        "--no-restart",
        action="store_true",
        help="update the environment file without restarting a proxy service",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    env = load_env(args.env_file)
    if env.get("DREEM_RECOVERY_ARMED") != "1":
        raise RuntimeError("recovery override must be armed before starting watcher")
    try:
        expected_uri = urlsplit(env["DREEM_RECOVERY_FIRMWARE_URL"]).path
        expected_bytes = int(env["DREEM_RECOVERY_FIRMWARE_BYTES"])
    except KeyError as error:
        raise RuntimeError(f"missing required environment value: {error.args[0]}") from error
    remote_ips = parse_remote_ips(args.remote_ip, env)
    event_log = args.event_log or args.env_file.with_name(
        "recovery-download-watch.jsonl"
    )
    started = time.monotonic()
    append_event(
        event_log,
        {
            "event": "watch_started",
            "time": time.time(),
            "expected_uri": expected_uri,
            "expected_bytes": expected_bytes,
            "remote_ips": sorted(remote_ips),
        },
    )
    with args.access_log.open("r", encoding="utf-8") as access_log:
        access_log.seek(0, os.SEEK_END)
        while time.monotonic() - started < args.deadline_seconds:
            line = access_log.readline()
            if not line:
                time.sleep(0.2)
                continue
            try:
                entry = json.loads(line)
            except json.JSONDecodeError:
                continue
            request = entry.get("request", {})
            if not isinstance(request, dict):
                continue
            if request.get("remote_ip") not in remote_ips:
                continue
            if request.get("uri") != expected_uri:
                continue
            event = {
                "event": "headset_firmware_request",
                "time": time.time(),
                "method": request.get("method"),
                "status": entry.get("status"),
                "bytes": entry.get("size"),
            }
            append_event(event_log, event)
            if (
                request.get("method") == "GET"
                and entry.get("status") == 200
                and entry.get("size") == expected_bytes
            ):
                disarm(
                    args.env_file,
                    None if args.no_restart else args.service_name,
                )
                append_event(
                    event_log, {"event": "override_disarmed", "time": time.time()}
                )
                return 0
    disarm(args.env_file, None if args.no_restart else args.service_name)
    append_event(event_log, {"event": "watch_timeout_disarmed", "time": time.time()})
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
