# Recovery proxy and download watcher

The retained backend tools support the current owner-operated recovery flow.
Deployment templates live in [`../deployment`](../deployment), and the
[full guide](../REPLICATION_GUIDE.md) explains configuration and deployment.

- `backend/capture_firmware_proxy.py` is a mitmproxy addon. It restores the API
  path from the validated URL query, captures firmware traffic, and downloads
  firmware from observed presigned URLs. When explicitly armed, it substitutes
  only the configured headset's relevant GET responses: firmware metadata,
  latest version, download URL, and optionally content details.
- `backend/recovery_download_watch.py` follows the Caddy access log and disarms
  the override after an allowed source completes a matching full-size HTTP 200
  GET. It also disarms on its deadline, returning exit code 2 for timeout. By
  default, disarming restarts the proxy service to load the changed environment.

The watcher matches a server-side HTTP response; firmware verification and
boot checks are separate steps. Interruptions and access-log rotation are not
handled by its success/deadline disarm paths. Start its systemd oneshot unit
with `systemctl start --no-block dreem-recovery-watch.service` so the shell is
available to continue the recovery sequence.

The proxy addon expects `DREEM_PROXY_CAPTURE_DIR` and the documented
`DREEM_RECOVERY_*` environment variables. The deployment template starts disarmed;
the guide covers arming, the download sequence, and cleanup.
