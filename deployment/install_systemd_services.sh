#!/usr/bin/env bash
set -euo pipefail

script_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
bundle_root="$(cd -- "$script_dir/.." && pwd)"

if [[ ${EUID} -ne 0 ]]; then
  export DREEM_INSTALL_PYTHON="$(command -v python3)"
  export DREEM_INSTALL_MITMDUMP="$(command -v mitmdump)"
  exec sudo --preserve-env=SUDO_USER,DREEM_INSTALL_PYTHON,DREEM_INSTALL_MITMDUMP "$0" "$@"
fi

if [[ "$bundle_root" =~ [[:space:]] ]]; then
  echo "error: the bundle path must not contain whitespace for these systemd units" >&2
  exit 1
fi

target_user="${SUDO_USER:-${USER}}"
target_group="$(id -gn "$target_user")"
target_home="$(getent passwd "$target_user" | cut -d: -f6)"
if [[ -x "$bundle_root/.venv/bin/python3" && -x "$bundle_root/.venv/bin/mitmdump" ]]; then
  python_bin="$bundle_root/.venv/bin/python3"
  mitmdump_bin="$bundle_root/.venv/bin/mitmdump"
else
  python_bin="${DREEM_INSTALL_PYTHON:-$(command -v python3)}"
  mitmdump_bin="${DREEM_INSTALL_MITMDUMP:-$(command -v mitmdump)}"
fi
env_file="$bundle_root/private/recovery.env"
capture_dir="$bundle_root/private/proxy-captures"
access_log="/var/log/caddy/dreem-api-access.json"

if [[ ! -f "$env_file" ]]; then
  echo "error: create $env_file from deployment/recovery.env.example first" >&2
  exit 1
fi

install -d -m 0700 -o "$target_user" -g "$target_group" "$bundle_root/private"
install -d -m 0700 -o "$target_user" -g "$target_group" "$capture_dir"
install -d -m 0700 -o "$target_user" -g "$target_group" "$target_home/.mitmproxy"
chown "$target_user:$target_group" "$env_file"
chmod 0600 "$env_file"

proxy_unit="$(mktemp)"
watch_unit="$(mktemp)"
trap 'rm -f "$proxy_unit" "$watch_unit"' EXIT

cat >"$proxy_unit" <<EOF
[Unit]
Description=Dreem firmware API reverse proxy
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
User=$target_user
Group=$target_group
WorkingDirectory=$bundle_root
UMask=0077
EnvironmentFile=$env_file
Environment=DREEM_PROXY_CAPTURE_DIR=$capture_dir
ExecStart=$mitmdump_bin --mode reverse:https://api.rythm.co --listen-host 127.0.0.1 --listen-port 18080 --set block_global=false --set flow_detail=3 -s $bundle_root/experiments/backend/capture_firmware_proxy.py -w $bundle_root/private/api.flows
Restart=on-failure
RestartSec=3s
NoNewPrivileges=true
PrivateTmp=true
PrivateDevices=true
ProtectSystem=full
ProtectHome=read-only
ReadWritePaths=$bundle_root/private $target_home/.mitmproxy
ProtectKernelTunables=true
ProtectKernelModules=true
ProtectControlGroups=true
RestrictSUIDSGID=true
LockPersonality=true
RestrictAddressFamilies=AF_UNIX AF_INET AF_INET6

[Install]
WantedBy=multi-user.target
EOF

cat >"$watch_unit" <<EOF
[Unit]
Description=One-shot Dreem recovery firmware download watcher
After=dreem-firmware-proxy.service caddy.service
Requires=dreem-firmware-proxy.service

[Service]
Type=oneshot
User=root
WorkingDirectory=$bundle_root
UMask=0077
EnvironmentFile=$env_file
ExecStart=$python_bin $bundle_root/experiments/backend/recovery_download_watch.py --env-file $env_file --access-log $access_log --event-log $bundle_root/private/recovery-download-watch.jsonl
PrivateTmp=true
ProtectSystem=full
ProtectHome=read-only
ReadWritePaths=$bundle_root/private /run/systemd
RestrictAddressFamilies=AF_UNIX
EOF

install -m 0644 "$proxy_unit" /etc/systemd/system/dreem-firmware-proxy.service
install -m 0644 "$watch_unit" /etc/systemd/system/dreem-recovery-watch.service
systemctl daemon-reload
systemctl enable --now dreem-firmware-proxy.service

echo "Installed and started dreem-firmware-proxy.service"
echo "After arming recovery.env, run:"
echo "  sudo systemctl restart dreem-firmware-proxy.service"
echo "  sudo systemctl start --no-block dreem-recovery-watch.service"
