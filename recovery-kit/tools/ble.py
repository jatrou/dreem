#!/usr/bin/env python3
"""Guarded ADB launcher for the Dreem recovery-kit BLE helper.

The helper is intentionally inert without an explicit mode and BLE address.
This host wrapper performs additional evidence checks before the D703 mode.
"""

from __future__ import annotations

import argparse
import getpass
import hashlib
import json
import os
import re
import shlex
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit


PACKAGE_ACTIVITY = "com.codex.dreemble/.MainActivity"
MAC_RE = re.compile(r"[0-9a-fA-F]{2}(?::[0-9a-fA-F]{2}){5}\Z")
SHA_RE = re.compile(r"[0-9a-fA-F]{64}\Z")
AUTH_PHRASE = "I AUTHORIZE D703 FIRMWARE INSTALL"


class GuardError(ValueError):
    pass


def nonempty(value: object, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise GuardError(f"missing {field}")
    return value.strip()


def validate_url(value: str, field: str) -> str:
    try:
        url = urlsplit(value)
        host = url.hostname
    except ValueError as exc:
        raise GuardError(f"{field} is malformed") from exc
    if url.scheme not in ("http", "https") or not host or url.username or url.password:
        raise GuardError(f"{field} must be an absolute HTTP(S) URL without embedded credentials")
    return value


def file_digest(path: Path) -> tuple[int, str]:
    digest = hashlib.sha256()
    size = 0
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            size += len(chunk)
            digest.update(chunk)
    return size, digest.hexdigest()


def consume_evidence(path: Path) -> Path:
    """Create a no-overwrite consumed marker before removing the original.

    Hard-link creation is atomic and fails if the marker already exists. If
    unlinking the original fails, the marker still blocks reuse of this path.
    """
    consumed = path.with_name(path.name + ".consumed")
    if path.is_symlink() or not path.is_file():
        raise GuardError("evidence must be a regular local file")
    try:
        os.link(path, consumed)
    except FileExistsError as exc:
        raise GuardError("evidence has already been consumed; do not repeat D703") from exc
    os.unlink(path)
    return consumed


def validate_firmware_evidence(
    evidence_path: Path, artifact_path: Path, target_uuid: str, target_version: str
) -> dict:
    """Require a completed prior download and a distinct active arm for D703."""
    evidence = json.loads(evidence_path.read_text(encoding="utf-8"))
    if not isinstance(evidence, dict):
        raise GuardError("evidence must be a JSON object")
    config = evidence.get("config")
    events = evidence.get("events")
    arm = evidence.get("arm")
    if not isinstance(config, dict) or not isinstance(events, list) or not isinstance(arm, dict):
        raise GuardError("evidence needs config, events, and a fresh arm object")
    exported_at = nonempty(evidence.get("exported_at"), "exported_at")
    try:
        export_epoch = datetime.fromisoformat(exported_at.replace("Z", "+00:00")).astimezone(timezone.utc).timestamp()
    except ValueError as exc:
        raise GuardError("invalid exported_at timestamp") from exc
    now = time.time()
    if abs(now - export_epoch) > 300:
        raise GuardError("evidence export is older than five minutes or host clocks differ")
    uuid = nonempty(config.get("headband_uuid"), "config.headband_uuid")
    version = nonempty(config.get("version"), "config.version")
    sha = nonempty(config.get("sha256"), "config.sha256").lower()
    if not SHA_RE.fullmatch(sha):
        raise GuardError("invalid config.sha256")
    if uuid.lower() != target_uuid.lower() or version != target_version:
        raise GuardError("target UUID/version do not match staged firmware config")
    size, actual_sha = file_digest(artifact_path)
    if size <= 0 or size != config.get("bytes") or actual_sha != sha:
        raise GuardError("local firmware artifact bytes/SHA-256 do not match staged config")
    if nonempty(arm.get("headband_uuid"), "arm.headband_uuid").lower() != uuid.lower():
        raise GuardError("current arm targets a different headband")
    if nonempty(arm.get("sha256"), "arm.sha256").lower() != sha:
        raise GuardError("current arm targets a different firmware hash")
    current_run = nonempty(arm.get("run_id"), "arm.run_id")
    if not isinstance(arm.get("armed_epoch"), (int, float)) or not isinstance(arm.get("expires_epoch"), (int, float)):
        raise GuardError("current arm is missing its lease timestamps")
    if not arm["armed_epoch"] <= now < arm["expires_epoch"]:
        raise GuardError("current arm lease is not active")
    if evidence.get("watcher_active") is not True:
        raise GuardError("evidence does not confirm an active watcher")
    required = {"firmware_transfer_completed", "downloaded_acknowledged", "override_disarmed"}
    by_run: dict[str, set[str]] = {}
    for event in events:
        if not isinstance(event, dict) or event.get("event") not in required:
            continue
        if str(event.get("headband_uuid", "")).lower() != uuid.lower():
            continue
        if event.get("version") != version or str(event.get("sha256", "")).lower() != sha:
            continue
        if event.get("bytes") != size:
            continue
        run_id = event.get("run_id")
        if isinstance(run_id, str) and run_id:
            by_run.setdefault(run_id, set()).add(event["event"])
    completed_runs = [run for run, names in by_run.items() if required <= names and run != current_run]
    if not completed_runs:
        raise GuardError("no prior run has matching transfer, downloaded ACK, and disarm events")
    return {"sha256": sha, "bytes": size, "prior_runs": completed_runs, "current_run": current_run}


def adb_command(device: str, address: str, mode: str, extras: list[tuple[str, str]]) -> list[str]:
    remote = ["am", "start", "-n", PACKAGE_ACTIVITY,
              "--es", "address", address, "--es", "mode", mode]
    for name, value in extras:
        remote.extend(("--ei" if name == "security" else "--es", name, value))
    return ["adb", "-s", device, "shell", " ".join(shlex.quote(part) for part in remote)]


def run(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--device", required=True, help="explicit ADB device serial")
    parser.add_argument("--address", required=True, help="explicit headset BLE MAC address")
    parser.add_argument("--plan", action="store_true", help="show action without contacting ADB/headset")
    subs = parser.add_subparsers(dest="mode", required=True)
    subs.add_parser("status", help="read-only battery, health, firmware, record, and Wi-Fi status")
    server = subs.add_parser("server", help="write only D902 server URLs")
    server.add_argument("--auth-url", required=True)
    server.add_argument("--api-url", required=True)
    wifi = subs.add_parser("wifi", help="write only D102 Wi-Fi configuration")
    wifi.add_argument("--ssid", required=True)
    wifi.add_argument("--security", type=int, choices=(0, 1, 2, 3), default=2)
    firmware = subs.add_parser("firmware", help="guarded D703 firmware install trigger")
    firmware.add_argument("--evidence", required=True, type=Path, help="kit.py export-evidence JSON")
    firmware.add_argument("--artifact", required=True, type=Path, help="local copy of staged firmware")
    firmware.add_argument("--target-uuid", required=True)
    firmware.add_argument("--target-version", required=True)
    args = parser.parse_args(argv)
    try:
        device = nonempty(args.device, "ADB device serial")
        address = nonempty(args.address, "BLE MAC address")
        if not MAC_RE.fullmatch(address):
            raise GuardError("address must be a six-octet BLE MAC (AA:BB:CC:DD:EE:FF)")
        extras: list[tuple[str, str]] = []
        if args.mode == "server":
            extras = [("authUrl", validate_url(args.auth_url, "auth URL")),
                      ("apiUrl", validate_url(args.api_url, "API URL"))]
        elif args.mode == "wifi":
            ssid = nonempty(args.ssid, "SSID")
            if args.plan:
                print(f"PLAN wifi D102: SSID={ssid!r}, security={args.security}, password=<prompted>")
                return 0
            if not sys.stdin.isatty():
                raise GuardError("Wi-Fi password requires an interactive terminal")
            password = getpass.getpass("Wi-Fi password (not echoed): ")
            if not password:
                raise GuardError("Wi-Fi password cannot be empty")
            extras = [("ssid", ssid), ("password", password), ("security", str(args.security))]
        elif args.mode == "firmware":
            summary = validate_firmware_evidence(
                args.evidence, args.artifact,
                nonempty(args.target_uuid, "target UUID"),
                nonempty(args.target_version, "target version"),
            )
            print("Firmware evidence accepted: SHA-256=" + summary["sha256"]
                  + ", bytes=" + str(summary["bytes"])
                  + ", prior run=" + summary["prior_runs"][-1]
                  + ", current arm=" + summary["current_run"])
            if args.plan:
                print("PLAN firmware D703 value=1; no ADB command sent")
                return 0
            if not sys.stdin.isatty():
                raise GuardError("firmware authorization requires an interactive terminal")
            if input(f"Type {AUTH_PHRASE} to trigger D703 on {address}: ") != AUTH_PHRASE:
                raise GuardError("firmware authorization phrase did not match")
            consume_evidence(args.evidence)
            extras = [("firmwareAuthorization", AUTH_PHRASE)]
        if args.plan:
            print(f"PLAN {args.mode} for {address} via ADB device {device}; no ADB command sent")
            return 0
        command = adb_command(device, address, args.mode, extras)
        # Never echo subprocess arguments: the Wi-Fi password is an intent extra.
        result = subprocess.run(command, capture_output=True, text=True, check=False)
        if result.returncode:
            raise GuardError(f"ADB launch failed (exit {result.returncode}); check device connection")
        print(f"Started {args.mode} mode on ADB device {device} for BLE address {address}.")
        return 0
    except (GuardError, OSError, json.JSONDecodeError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(run())
