# Recovery proxy and download watcher

The retained backend tools support the current owner-operated recovery flow.
Deployment templates live in [`../deployment`](../deployment), and the
[full guide](../REPLICATION_GUIDE.md) explains configuration and isolation.

- `backend/capture_firmware_proxy.py` is a mitmproxy addon. It restores the API
  path from the validated URL query, captures firmware traffic, and downloads
  firmware from observed presigned URLs. When explicitly armed, it substitutes
  only the configured headset's relevant GET responses: firmware metadata,
  latest version, download URL, and optionally content details. Captures may
  contain credentials and must remain private.
- `backend/recovery_download_watch.py` follows the Caddy access log and disarms
  the override after an allowed source completes a matching full-size HTTP 200
  GET. It also disarms on its deadline, returning exit code 2 for timeout. By
  default, disarming restarts the proxy service to load the changed environment.

The watcher proves only a server-side HTTP response, not firmware integrity,
installation, boot, or successful recovery access. It does not disarm on every
possible interruption and does not follow access-log rotation; verify the
environment and running proxy after any error. Start its systemd oneshot unit
with `systemctl start --no-block dreem-recovery-watch.service` so the shell is
available to continue the recovery sequence.

Start disarmed, fill every deployment placeholder, and use a dedicated private
working directory. The proxy addon expects `DREEM_PROXY_CAPTURE_DIR` and the
documented `DREEM_RECOVERY_*` environment variables. Do not run the installer
until the guide's network restrictions and firmware checks are in place.
