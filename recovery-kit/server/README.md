# Self-hosted OTA server components

Read [the full owner guide](../GUIDE.md) before operating these tools. The
server needs Linux with systemd, Python 3.11+, Caddy, mitmproxy (`mitmdump`),
and curl. Configure on the **target Linux host after Caddy is installed** so
the renderer selects `skip_log` for Caddy 2.6/2.7 or `log_skip` for 2.8+.
`install` validates that version and the rendered Caddyfile again. The guide
targets a dedicated Ubuntu 24.04 host; sharing ports 80/443 with an existing
web server requires a deliberate, separately reviewed integration.

`kit.py configure` requires your own hostname, exact backend headset UUID,
single allowed source IP, firmware path, actual version, exact byte count, and
SHA-256. It rejects a changed version label on the supplied stock 4.7.11
firmware. The optional `--skip-content` is an experimental exact-target
content-details override; without it those requests are forwarded unchanged.
Configuration goes to `../private/`, which is ignored by Git. `kit.py install`
copies verified firmware and configuration into `/var/lib/dreem-ota`, installs
three systemd units, and leaves them disabled, stopped, and disarmed. It
refuses to run over active units or an armed runtime.

The operator starts `dreem-ota-proxy.service`, `dreem-ota-caddy.service`, and
`dreem-ota-watch.service` explicitly. The first proxies all API paths to
`api.rythm.co` except exact UUID paths while an arm marker is live. Production
authentication remains on `login.rythm.co`. Caddy serves one exact firmware
path over HTTPS to the allowed IP; it also allows loopback for local health
checks. API requests are omitted from Caddy access logs, and the proxy writes
only sanitized event names/statuses. No token, request body, or raw capture is
saved by default.

`kit.py preflight --online` verifies the installed file's size/hash, validates
the Caddyfile, checks active services, and makes a TLS HEAD request through
loopback with the real hostname. A separate test from the headset's network
is required to prove the source-IP allowlist and external route. `kit.py arm
--online` repeats local preflight, then creates a two-hour, exact-target lease.
The watcher waits for an exact full-byte HTTP 200 firmware transfer **and** a
successful `downloaded/` API response before deleting the marker. It waits
briefly after the API response and never restarts the proxy. The API event
proves the upstream response, not receipt of that response by the headset.
If the watcher times out, crashes, or is stopped, its service removes the arm
marker; the proxy also rejects expired leases on every request.

The watcher writes `/var/lib/dreem-ota/events/watch.jsonl`. `kit.py
export-evidence --output FILE` produces a private JSON snapshot with `config`,
`events`, `arm`, `watcher_active`, and `exported_at`; the BLE wrapper requires a
prior completed transfer, API acknowledgement, and disarm from one run, plus
a distinct live arm run for D703. Export immediately before that command and
keep the file private. `kit.py disarm` deletes the current marker without
stopping any service.

The actual server path was checked with Caddy 2.6.2 configuration validation
and a localhost-only mitmdump 8.1.1 integration test against a synthetic API.
Those checks do not establish compatibility or installation behavior on a
different headset.
