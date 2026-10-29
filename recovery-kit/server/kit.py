#!/usr/bin/env python3
"""Render and install a disarmed, single-headset Dreem OTA serving kit.

No command in this module contacts a headset or starts a service. ``arm`` only
creates the exact-target marker after the operator has started the services.
"""

from __future__ import annotations

import argparse
import hashlib
import ipaddress
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from urllib.parse import urlsplit
import uuid


STOCK_NAME = "firmware_FEMTO_4.7.11_production.tar.bz2"
STOCK_BYTES = 25_636_230
STOCK_SHA256 = "6e6356b51cf197a63fc73acfd7580e5f009c97569d6e716d82767ef13c15f17d"
DEFAULT_PRIVATE = Path(__file__).resolve().parents[1] / "private"
DEFAULT_RUNTIME = "/var/lib/dreem-ota"


def sha256_file(path: Path) -> tuple[int, str]:
    digest = hashlib.sha256()
    total = 0
    with path.open("rb") as source:
        for block in iter(lambda: source.read(1024 * 1024), b""):
            total += len(block)
            digest.update(block)
    return total, digest.hexdigest()


def verify_firmware(path: Path, expected_bytes: int, expected_sha256: str) -> None:
    size, digest = sha256_file(path)
    if size != expected_bytes or digest != expected_sha256:
        raise ValueError(f"firmware size/SHA-256 mismatch: {size} bytes, {digest}")


def validate_config(config: dict) -> None:
    host = config["hostname"]
    if not re.fullmatch(r"(?=.{4,253}$)[a-zA-Z0-9-]+(?:\.[a-zA-Z0-9-]+)+", host):
        raise ValueError("hostname must be a public DNS name without a scheme or path")
    uuid.UUID(config["headband_uuid"])
    address = ipaddress.ip_address(config["client_ip"])
    if address.is_unspecified or address.is_multicast:
        raise ValueError("client_ip must be a single usable source IP")
    if not re.fullmatch(r"[A-Za-z0-9.+_-]+", config["version"]):
        raise ValueError("invalid firmware version")
    name = config["firmware_name"]
    if not re.fullmatch(r"[A-Za-z0-9._-]+\.tar\.bz2", name):
        raise ValueError("firmware name must be a plain .tar.bz2 filename")
    if int(config["bytes"]) <= 0 or not re.fullmatch(r"[0-9a-f]{64}", config["sha256"]):
        raise ValueError("exact firmware bytes and lowercase SHA-256 required")
    if (int(config["bytes"]), config["sha256"]) == (STOCK_BYTES, STOCK_SHA256) and config["version"] != "4.7.11+PRODUCTION":
        raise ValueError("stock 4.7.11 artifact must keep its 4.7.11+PRODUCTION version")
    root = PurePosixPath(config["runtime_root"])
    if root.parts[:3] != ("/", "var", "lib") or len(root.parts) < 4 or any(not re.fullmatch(r"[A-Za-z0-9._-]+", part) or part in (".", "..") for part in root.parts[3:]):
        raise ValueError("runtime root must be an ordinary child path of /var/lib")


def caddy_skip_directive(binary: str) -> str:
    if not shutil.which(binary):
        raise RuntimeError("Caddy must be installed on this host before configuring")
    version = subprocess.run([binary, "version"], check=True, capture_output=True, text=True).stdout
    match = re.search(r"v?2\.(\d+)\.", version)
    if not match:
        raise RuntimeError(f"cannot determine Caddy version: {version.strip()}")
    return "log_skip" if int(match.group(1)) >= 8 else "skip_log"


def write_private(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    os.chmod(path, 0o600)


def render(config: dict, private: Path) -> None:
    validate_config(config)
    root = config["runtime_root"]
    host = config["hostname"]
    name = config["firmware_name"]
    client = config["client_ip"]
    skip_directive = config["caddy_skip_directive"]
    # Exact firmware path and single client IP. Every other request from that
    # IP is sent to the live production API by the mitmproxy reverse service.
    caddy = f'''{host} {{
    log {{
        output file /var/log/dreem-ota/caddy-access.json {{
            mode 0640
        }}
        format filter {{
            fields {{
                request>headers delete
                resp_headers delete
            }}
            wrap json
        }}
    }}
    @allowed remote_ip {client} 127.0.0.1 ::1
    handle @allowed {{
        @firmware path /firmware/{name}
        handle @firmware {{
            root * {root}
            file_server
            header Cache-Control "no-store"
        }}
        handle {{
            {skip_directive}
            reverse_proxy 127.0.0.1:18080
        }}
    }}
    respond 404
}}
'''
    write_private(private / "Caddyfile", caddy)
    write_private(private / "config.json", json.dumps(config, indent=2, sort_keys=True) + "\n")
    units = {
        "dreem-ota-proxy.service": f'''[Unit]
Description=Dreem OTA production API reverse proxy (exact target override)
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
User=dreem-ota
Group=dreem-ota
Environment=DREEM_OTA_CONFIG={root}/config.json
ExecStart={config['mitmdump_bin']} --mode reverse:https://api.rythm.co --listen-host 127.0.0.1 --listen-port 18080 -s /usr/local/lib/dreem-ota/proxy.py --set connection_strategy=lazy --set confdir={root}/proxy-state
Restart=on-failure
NoNewPrivileges=true
ProtectSystem=strict
ReadWritePaths={root}/events {root}/proxy-state
PrivateTmp=true

[Install]
WantedBy=multi-user.target
''',
        "dreem-ota-caddy.service": f'''[Unit]
Description=Dreem OTA HTTPS frontend
After=network-online.target dreem-ota-proxy.service
Wants=network-online.target

[Service]
Type=notify
User=caddy
Group=caddy
ExecStart={config['caddy_bin']} run --environ --config {root}/Caddyfile
ExecReload={config['caddy_bin']} reload --config {root}/Caddyfile --force
Restart=on-failure
AmbientCapabilities=CAP_NET_BIND_SERVICE
CapabilityBoundingSet=CAP_NET_BIND_SERVICE
NoNewPrivileges=true
ProtectSystem=strict
ReadWritePaths=/var/log/dreem-ota /var/lib/caddy

[Install]
WantedBy=multi-user.target
''',
        "dreem-ota-watch.service": f'''[Unit]
Description=Dreem OTA exact download and acknowledgement watcher
After=dreem-ota-proxy.service dreem-ota-caddy.service

[Service]
Type=simple
User=dreem-ota
Group=dreem-ota
ExecStart=/usr/bin/python3 /usr/local/lib/dreem-ota/watch.py --config {root}/config.json --access-log /var/log/dreem-ota/caddy-access.json
ExecStopPost=/usr/bin/rm -f {root}/state/armed.json
Restart=no
NoNewPrivileges=true
ProtectSystem=strict
ReadWritePaths={root}/events {root}/state

[Install]
WantedBy=multi-user.target
''',
    }
    for name_, body in units.items():
        write_private(private / name_, body)


def load_config(private: Path) -> dict:
    config = json.loads((private / "config.json").read_text(encoding="utf-8"))
    validate_config(config)
    return config


def do_configure(args: argparse.Namespace) -> None:
    firmware = args.firmware.resolve()
    verify_firmware(firmware, args.bytes, args.sha256)
    skip_directive = args.caddy_skip_directive or caddy_skip_directive(args.caddy_bin)
    config = {
        "hostname": args.hostname.lower(),
        "headband_uuid": str(uuid.UUID(args.headband_uuid)),
        "client_ip": str(ipaddress.ip_address(args.client_ip)),
        "version": args.version,
        "firmware_name": firmware.name,
        "bytes": args.bytes,
        "sha256": args.sha256,
        "firmware_source": str(firmware),
        "runtime_root": args.runtime_root,
        "firmware_url": f"https://{args.hostname.lower()}/firmware/{firmware.name}",
        "skip_content": args.skip_content,
        "mitmdump_bin": args.mitmdump_bin,
        "caddy_bin": args.caddy_bin,
        "caddy_skip_directive": skip_directive,
    }
    render(config, args.private)
    print(f"Rendered private configuration at {args.private}; override DISARMED")


def do_install(args: argparse.Namespace) -> None:
    if os.geteuid() != 0:
        raise PermissionError("install requires root on the Linux server")
    config = load_config(args.private)
    root = Path(config["runtime_root"])
    if root.is_symlink() or any((root / name).is_symlink() for name in ("firmware", "events", "state", "proxy-state")):
        raise RuntimeError("runtime directories must not be symlinks")
    if config["caddy_skip_directive"] != caddy_skip_directive(config["caddy_bin"]):
        raise RuntimeError("Caddy version differs from rendered config; reconfigure on target host")
    subprocess.run([config["caddy_bin"], "validate", "--config", str(args.private / "Caddyfile")], check=True)
    source = Path(config["firmware_source"])
    verify_firmware(source, config["bytes"], config["sha256"])
    if (root / "state" / "armed.json").exists():
        raise RuntimeError("refusing to install over an armed runtime")
    for unit in ("dreem-ota-proxy.service", "dreem-ota-caddy.service", "dreem-ota-watch.service"):
        if subprocess.run(["systemctl", "is-active", "--quiet", unit]).returncode == 0:
            raise RuntimeError(f"refusing to install while {unit} is active")
    for directory in (root, root / "firmware", root / "events", root / "state", root / "proxy-state", Path("/var/log/dreem-ota"), Path("/usr/local/lib/dreem-ota")):
        directory.mkdir(parents=True, exist_ok=True)
    if not shutil.which("useradd") or not shutil.which("id"):
        raise RuntimeError("Linux user management tools missing")
    if subprocess.run(["id", "-u", "dreem-ota"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode:
        subprocess.run(["useradd", "--system", "--home", str(root), "--shell", "/usr/sbin/nologin", "dreem-ota"], check=True)
    for filename in ("config.json", "Caddyfile"):
        shutil.copy2(args.private / filename, root / filename)
    shutil.copy2(source, root / "firmware" / source.name)
    verify_firmware(root / "firmware" / source.name, config["bytes"], config["sha256"])
    for filename in ("proxy.py", "watch.py"):
        shutil.copy2(Path(__file__).parent / filename, Path("/usr/local/lib/dreem-ota") / filename)
    for filename in ("dreem-ota-proxy.service", "dreem-ota-caddy.service", "dreem-ota-watch.service"):
        shutil.copy2(args.private / filename, Path("/etc/systemd/system") / filename)
    subprocess.run(["chown", "-R", "dreem-ota:dreem-ota", str(root / "events"), str(root / "state"), str(root / "proxy-state")], check=True)
    subprocess.run(["chown", "root:root", str(root), str(root / "firmware"), "/usr/local/lib/dreem-ota"], check=True)
    subprocess.run(["chown", "root:dreem-ota", str(root / "config.json")], check=True)
    subprocess.run(["chown", "root:root", str(root / "Caddyfile")], check=True)
    subprocess.run(["chown", "caddy:dreem-ota", "/var/log/dreem-ota"], check=True)
    root.chmod(0o755)
    (root / "firmware").chmod(0o755)
    for directory in (root / "events", root / "state", root / "proxy-state"):
        directory.chmod(0o700)
    Path("/usr/local/lib/dreem-ota").chmod(0o755)
    Path("/var/log/dreem-ota").chmod(0o2750)
    (root / "config.json").chmod(0o640)
    (root / "Caddyfile").chmod(0o644)
    (root / "firmware" / source.name).chmod(0o644)
    log = Path("/var/log/dreem-ota/caddy-access.json")
    log.touch(exist_ok=True)
    subprocess.run(["chown", "caddy:dreem-ota", str(log)], check=True)
    log.chmod(0o640)
    subprocess.run(["systemctl", "daemon-reload"], check=True)
    for unit in ("dreem-ota-proxy.service", "dreem-ota-caddy.service", "dreem-ota-watch.service"):
        subprocess.run(["systemctl", "disable", unit], check=True)
    print("Installed. All three units remain disabled; no unit started; override DISARMED.")


def do_preflight(args: argparse.Namespace) -> None:
    config = load_config(args.private)
    root = Path(config["runtime_root"])
    firmware = root / "firmware" / config["firmware_name"]
    verify_firmware(firmware, config["bytes"], config["sha256"])
    for name in (config["caddy_bin"], config["mitmdump_bin"], "curl"):
        if not shutil.which(name):
            raise RuntimeError(f"missing required program: {name}")
    subprocess.run([config["caddy_bin"], "validate", "--config", str(root / "Caddyfile")], check=True)
    if args.online:
        result = subprocess.run(["curl", "--noproxy", "*", "--fail", "--silent", "--show-error", "--head", "--max-time", "20", "--resolve", f"{config['hostname']}:443:127.0.0.1", config["firmware_url"]], check=True, capture_output=True, text=True)
        headers = result.stdout.lower()
        if " 200 " not in headers or f"content-length: {config['bytes']}" not in headers:
            raise RuntimeError("local TLS endpoint did not report HTTP 200 with exact firmware Content-Length")
        for service in ("dreem-ota-proxy.service", "dreem-ota-caddy.service", "dreem-ota-watch.service"):
            subprocess.run(["systemctl", "is-active", "--quiet", service], check=True)
    print(f"Preflight OK: {config['bytes']} bytes, SHA-256 {config['sha256']}; online={args.online}")


def do_arm(args: argparse.Namespace) -> None:
    if not args.online:
        raise RuntimeError("arm requires --online local TLS preflight")
    do_preflight(args)
    config = load_config(args.private)
    marker = Path(config["runtime_root"]) / "state" / "armed.json"
    if marker.exists():
        raise RuntimeError("already armed")
    run_id = str(uuid.uuid4())
    armed_epoch = datetime.now(timezone.utc).timestamp()
    write_private(marker, json.dumps({"headband_uuid": config["headband_uuid"], "sha256": config["sha256"], "run_id": run_id, "armed_at": datetime.fromtimestamp(armed_epoch, timezone.utc).isoformat(), "armed_epoch": armed_epoch, "expires_epoch": armed_epoch + 7200}) + "\n")
    subprocess.run(["chown", "dreem-ota:dreem-ota", str(marker)], check=True)
    print("Override ARMED for exact configured headset; watcher must disarm after transfer and acknowledgement")


def do_disarm(args: argparse.Namespace) -> None:
    config = load_config(args.private)
    (Path(config["runtime_root"]) / "state" / "armed.json").unlink(missing_ok=True)
    print("Override DISARMED")


def do_export_evidence(args: argparse.Namespace) -> None:
    config = load_config(args.private)
    root = Path(config["runtime_root"])
    marker = root / "state" / "armed.json"
    arm = json.loads(marker.read_text(encoding="utf-8")) if marker.exists() else None
    events_path = root / "events" / "watch.jsonl"
    events = [json.loads(line) for line in events_path.read_text(encoding="utf-8").splitlines() if line.strip()] if events_path.exists() else []
    watcher_active = subprocess.run(["systemctl", "is-active", "--quiet", "dreem-ota-watch.service"]).returncode == 0
    payload = {"config": config, "events": events, "arm": arm, "watcher_active": watcher_active, "exported_at": datetime.now(timezone.utc).isoformat()}
    write_private(args.output, json.dumps(payload, indent=2, sort_keys=True) + "\n")
    print(f"Evidence exported to {args.output}")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    setup = sub.add_parser("configure")
    setup.add_argument("--private", type=Path, default=DEFAULT_PRIVATE)
    setup.add_argument("--hostname", required=True)
    setup.add_argument("--headband-uuid", required=True)
    setup.add_argument("--client-ip", required=True)
    setup.add_argument("--firmware", type=Path, required=True)
    setup.add_argument("--version", required=True)
    setup.add_argument("--bytes", type=int, required=True)
    setup.add_argument("--sha256", required=True)
    setup.add_argument("--runtime-root", default=DEFAULT_RUNTIME)
    setup.add_argument("--mitmdump-bin", default=shutil.which("mitmdump") or "/usr/bin/mitmdump")
    setup.add_argument("--caddy-bin", default=shutil.which("caddy") or "/usr/bin/caddy")
    setup.add_argument("--caddy-skip-directive", choices=("skip_log", "log_skip"), help="auto-select from installed Caddy version; override only if needed")
    setup.add_argument("--skip-content", action="store_true")
    install = sub.add_parser("install")
    install.add_argument("--private", type=Path, default=DEFAULT_PRIVATE)
    for command in ("preflight", "arm"):
        item = sub.add_parser(command)
        item.add_argument("--private", type=Path, default=DEFAULT_PRIVATE)
        item.add_argument("--online", action="store_true")
    disarm = sub.add_parser("disarm")
    disarm.add_argument("--private", type=Path, default=DEFAULT_PRIVATE)
    export = sub.add_parser("export-evidence")
    export.add_argument("--private", type=Path, default=DEFAULT_PRIVATE)
    export.add_argument("--output", type=Path, required=True)
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    try:
        {"configure": do_configure, "install": do_install, "preflight": do_preflight, "arm": do_arm, "disarm": do_disarm, "export-evidence": do_export_evidence}[args.command](args)
    except (OSError, ValueError, RuntimeError, subprocess.CalledProcessError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
