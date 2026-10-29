# Dreem 2: self-hosted firmware setup and OTA guide

Reusable owner-operated kit • October 29, 2026

This guide explains how to host the supplied firmware on **your own Linux
server** and configure **your own headset** to use it. It does not use anyone
else's recovery server, Wi-Fi, phone, credentials or recovery keys.

> **Read before connecting a headset.** The original OTA method worked on a
> lab headset. This revised, reusable package has software validation, not a
> completed installation on another device. A factory reset is not a
> prerequisite and this guide does not instruct you to reset. Compatibility
> with another hardware revision, recovery after reset, and downgrade from
> 4.7.21 remain unverified. If image suitability cannot be established, stop
> at server preparation.

[TOC]

## 1. What you have

| File or folder | Purpose |
| --- | --- |
| `firmware/firmware_FEMTO_4.7.11_production.tar.bz2` | Original, unmodified vendor firmware |
| `android/dist/dreem-ble-helper.apk` | Newly built helper with explicit modes and corrected D703 command |
| `android/` | Helper source and build instructions |
| `server/kit.py` | Configure, install, check, arm/disarm and export evidence |
| `server/proxy.py`, `server/watch.py` | Exact-headset API override and download/acknowledgment watcher |
| `tools/ble.py` | Explicit-target Android/ADB launcher with a firmware evidence gate |
| `tools/verify_bundle.py` | Release and firmware integrity checks |
| `VERIFICATION.md` | Full list of verified behavior and unresolved limits |
| `MANIFEST.json`, `SHA256SUMS` | File inventory, source commit and checksums |

The archive is **4.7.11+PRODUCTION**, 25,636,230 bytes. Its SHA-256 is:

```text
6e6356b51cf197a63fc73acfd7580e5f009c97569d6e716d82767ef13c15f17d
```

The historical recovery builds labeled 4.7.17/4.7.18 were modified 4.7.11,
not newer vendor releases. They are not included because they added the
original lab's root access. This kit does not install a root shell or provide
the lab's separately provisioned recovery toolkit.

## 2. What the method depends on

The headset uses BLE for configuration, **Wi-Fi for firmware download**, and
its normal A/B firmware updater for installation. A server override supplies
the chosen URL for one exact device UUID. Authentication still goes to
`https://login.rythm.co`; unhandled API requests go to `https://api.rythm.co`.
This is not a complete offline replacement for the Dreem backend.

You need:

- A compatible Dreem 2 whose exact model/board and installed firmware you
  have identified. A filename or a higher advertised version is not proof of
  compatibility. Do not relabel 4.7.11 to force an update.
- Working headset Wi-Fi and a valid device identity/authentication path. A
  continuing WLAN startup fault prevents this method from working.
- A dedicated Linux machine with systemd (the setup below targets Ubuntu
  24.04), sudo access, Internet access and available TCP ports 80 and 443.
- A DNS hostname you control, reachable with a publicly trusted TLS
  certificate. A bare LAN IP or self-signed certificate is not the proven
  route. Your router/ISP must allow the chosen certificate and HTTPS route;
  CGNAT, broken IPv6 DNS and NAT loopback can prevent it.
- An Android phone with BLE, USB debugging enabled, and a USB data cable.
  The original pairing setup used a rooted/privileged phone. Ordinary
  Android pairing is supported by the kit's design but not yet validated
  across stock phones. If pairing or permissions fail, stop; do not clear
  device credentials or repeatedly reset the headset to compensate.
- The headset's **backend UUID**, **BLE MAC**, and phone's **ADB serial**.
  These are three different identifiers. Obtain the UUID from your own
  existing app/backend device metadata; do not substitute the BLE MAC or
  invent a UUID. Credential extraction is not provided by this kit.

Back up recordings through your working workflow before any update. The
historical normal updater preserved the data partition, but that is not a
guarantee for another unit and says nothing about factory reset. Keep the
headset idle and on continuous external power for an actual install.

## 3. Extract and verify

Extract the ZIP. All subsequent commands assume you are inside the extracted
`dreem-selfhosted-ota` folder unless a different path is shown.

```bash
python3 tools/verify_bundle.py
sha256sum -c SHA256SUMS
python3 -B -m unittest discover -s tests -v
```

Python 3.11 or newer is required. On Windows, `python` can be used for the
verification command; the server installation still requires Linux.
Do not continue after a checksum failure. The checksums verify that files
match this distribution, not that the firmware is suitable for your headset.

## 4. Prepare a dedicated Linux host

Use a fresh destination at `/opt/dreem-ota-kit` so service accounts can read
the executable dependencies. Do not place the runtime in a private home
directory with inaccessible parent directories.

From the extracted kit directory:

```bash
sudo install -d -m 0755 -o "$USER" -g "$(id -gn)" /opt/dreem-ota-kit
cp -a . /opt/dreem-ota-kit/
cd /opt/dreem-ota-kit
sudo apt update
sudo apt install -y python3 python3-venv python3-pip adb curl unzip
python3 -m venv .venv
.venv/bin/pip install mitmproxy
```

Install Caddy using its [official Debian/Ubuntu instructions](https://caddyserver.com/docs/install#debian-ubuntu-raspbian).
The official package creates the `caddy` user and starts a default service.
On this **dedicated new host**, stop that unused default service before the
kit's separate HTTPS service takes port 443:

```bash
sudo systemctl disable --now caddy
caddy version
.venv/bin/mitmdump --version
```

If the machine already hosts other websites, do not stop its service or
overwrite its Caddyfile. Use a separate host, or have an operator deliberately
integrate the kit's generated site and adapt its service checks. Existing-webserver
integration is outside this walkthrough.

The Python package route is supported by
[mitmproxy's installation documentation](https://docs.mitmproxy.org/stable/overview/installation/).
These are online dependency installations. The ZIP does not bundle Linux,
Caddy, Python or Android platform tools.

## 5. Prepare DNS and the network route

Choose your own hostname, for example `recovery.example.net`. Replace that
example throughout. Point its DNS at your server's reachable address. Forward
only the required HTTP/HTTPS ports to this server if it is behind your router.
Caddy normally obtains/renews certificates using port 80 or 443. Do not expose
ADB, SSH or a headset shell as part of the firmware route.

Determine the source IP **as this server will see the headset**. For a server
on the same routed network this may be the headset LAN address; for an
Internet server it is usually the headset network's public NAT address. The
kit permits exactly that address plus loopback for local preflight. Do not
replace it with an unrestricted range if a test returns 404.

Configure correct public DNS/IPv6 records and local DNS or NAT loopback as
needed. TLS success on the server itself does not establish reachability
from the headset's Wi-Fi network. Test that network separately in step 8.

## 6. Install and check the Android helper

Connect the phone to the Linux host, accept its USB-debugging prompt and run:

```bash
adb devices -l
```

Use the displayed serial explicitly. The following variables are examples
to replace, not real device identifiers:

```bash
ADB_SERIAL='YOUR_PHONE_SERIAL'
BLE_MAC='YOUR_HEADSET_BLE_MAC'
HEADBAND_UUID='YOUR_HEADSET_BACKEND_UUID'
RECOVERY_HOST='YOUR_RECOVERY_HOSTNAME'
CLIENT_IP='SOURCE_IP_SEEN_BY_YOUR_SERVER'
adb -s "$ADB_SERIAL" install android/dist/dreem-ble-helper.apk
```

If an older helper with a different signature is already installed, Android
will refuse replacement. Deliberately remove only that old helper if you no
longer need its logs/configuration; do not uninstall the Dreem companion app
or erase Bluetooth/system data. The kit does not automate removal.

Open the helper once to confirm installation. Merely opening it is inert:
it requires an explicit address and mode. Required Bluetooth/Nearby Devices
and Location permissions may be requested on the first explicit status run;
grant them on the phone or in its app settings, then retry the read-only
status command if that first run stopped. Follow pairing prompts manually.

Read status without characteristic writes:

```bash
python3 tools/ble.py --device "$ADB_SERIAL" --address "$BLE_MAC" status
```

Watch the helper on the phone. Check the logged GATT results and returned
firmware, battery, health and recording state. `Started status mode` from the
Python command means only that Android launched the Activity; it does not
mean a BLE transaction succeeded. If status/identity cannot be established,
stop before writing settings. A D904 password-required read is not proof
that backend authentication works.

## 7. Generate and install your server configuration

Only after confirming suitability of the supplied 4.7.11 image, generate the
exact target configuration. You can also do this as offline preparation
without claiming compatibility or connecting the headset.

```bash
python3 server/kit.py configure \
  --hostname "$RECOVERY_HOST" \
  --headband-uuid "$HEADBAND_UUID" \
  --client-ip "$CLIENT_IP" \
  --firmware firmware/firmware_FEMTO_4.7.11_production.tar.bz2 \
  --version '4.7.11+PRODUCTION' \
  --bytes 25636230 \
  --sha256 6e6356b51cf197a63fc73acfd7580e5f009c97569d6e716d82767ef13c15f17d \
  --mitmdump-bin /opt/dreem-ota-kit/.venv/bin/mitmdump
sudo python3 server/kit.py install
```

Configuration is written to `private/`. Installation copies the checked
firmware to `/var/lib/dreem-ota/firmware/`, installs the proxy/watcher scripts
and three systemd units, and leaves them **disabled and stopped**. It does
not change router/DNS settings or send a BLE command. Configuration files and
runtime evidence are private to this deployment; do not add them to a ZIP
you pass to another owner.

The `--skip-content` option is an explicit experimental option that replaces
the exact device's content-details response with an empty list while armed.
The historical lab flow used content suppression. This kit defaults to
normal forwarding. Neither choice has been verified on every firmware; do
not infer that changing it repairs a failing installation.

## 8. Start the serving path, still disarmed

```bash
sudo systemctl start dreem-ota-proxy.service
sudo systemctl start dreem-ota-caddy.service
sudo systemctl start dreem-ota-watch.service
sudo python3 server/kit.py preflight --online
```

If certificate issuance is still in progress, inspect the service journal
and fix DNS/ports before retrying preflight. Never use `curl -k`, a private CA,
or disabled TLS verification to mark the check passed.

```bash
sudo journalctl -u dreem-ota-caddy.service -n 40 --no-pager
sudo journalctl -u dreem-ota-proxy.service -n 40 --no-pager
```

Preflight verifies the local serving copy's exact hash and byte count,
validates Caddy configuration, and checks the local HTTPS endpoint using the
real hostname/certificate. It also requires active services. The override
is still disarmed: these checks do not install firmware.

If the allowed address is a **shared public NAT address**, use a machine
whose connection reaches this server through that same NAT address to check
the URL with normal certificate validation:

```bash
curl --fail --head "https://$RECOVERY_HOST/firmware/firmware_FEMTO_4.7.11_production.tar.bz2"
```

Require HTTP 200 and `Content-Length: 25636230`. If the allowlist instead
contains the headset's unique LAN address, another machine on that LAN has
a different source address and will correctly get 404. Its curl result cannot
verify the headset's allowed path. In that case the actual headset transfer
in step 9 is the first end-to-end route check; keep that uncertainty explicit
until the matching transfer and acknowledgment appear. Do not broaden the
allowlist just to make a test pass. Fix the exact IP/routing and regenerate/
reinstall only while stopped and disarmed if needed. Keep 18080 on loopback.

## 9. Configure the headset and stage a download

This is the first state-changing headset step. Preserve its original API and
authentication URLs from your existing app/backend records before replacing
them. If it already uses a custom backend, restoring production later may
not restore that setup.

Configure D902, keeping production authentication:

```bash
python3 tools/ble.py --device "$ADB_SERIAL" --address "$BLE_MAC" server \
  --auth-url 'https://login.rythm.co' \
  --api-url "https://$RECOVERY_HOST?.rythm.co/v1/dreem"
```

The unusual `?.rythm.co/v1/dreem` portion is intentional. It was accepted by
the historical URL validator while HTTPS connected to the hostname before
the question mark. The proxy restores the API path. This behavior has not
been verified on every firmware. Require a successful D902 GATT result;
do not change user ID or server password to work around rejection.

Start a fresh watcher and arm the exact-device override:

```bash
sudo systemctl restart dreem-ota-watch.service
sudo python3 server/kit.py arm --online
```

Then write the intended Wi-Fi profile to D102. The password is prompted
without echo and is not written in shell history:

```bash
python3 tools/ble.py --device "$ADB_SERIAL" --address "$BLE_MAC" wifi --ssid 'YOUR_WIFI_SSID'
```

The default security code is 2, matching the previously used WPA/WPA2 profile.
Other security modes are not validated by this walkthrough. The password is
passed to Android through ADB, so use your own trusted machine/phone. Do not
share raw ADB/debug logs without reviewing them.

The helper releases BLE after the write. Close the companion app and any
other BLE client too: the headset may skip firmware work while BLE remains
connected. Require actual GATT success rather than just a queued write.
If necessary, release the helper explicitly after observing its result:

```bash
adb -s "$ADB_SERIAL" shell am force-stop com.codex.dreemble
sudo tail -f /var/lib/dreem-ota/events/watch.jsonl
```

The required evidence is a matching `firmware_transfer_completed`,
`downloaded_acknowledged`, and `override_disarmed` for the same run. The proxy
also records sanitized `latest/` and `download/` events. The download must
be a full HTTP 200 GET of the exact byte count, not HEAD, a partial response,
or an earlier transfer. The acknowledgment means the upstream API returned
a successful response; receipt of that response by the headset is inferred.

If authentication or another required backend route fails, **stop here**.
Do not fabricate device credentials or acknowledgment evidence. The watcher
times out and disarms; the arm lease is also bounded. To abort explicitly:

```bash
sudo python3 server/kit.py disarm
```

## 10. Decide whether installation is justified

**Staging is not the same as installation, compatibility, or cache integrity.**
The original later-update procedure checked the headset's actual cached
`/data/firmware/firmware.tar` using existing root access. This kit does not
create that access on stock firmware.

- If you already have trusted, authorized read access, independently compare
  the cached file's byte count and SHA-256 with the intended archive before
  proceeding. A filename or server-side transfer is insufficient.
- If you do not have such access, the cache-hash check remains unavailable.
  A first install is an **unverified hardware experiment**, even when every
  software gate passes. Stop unless you knowingly choose that experiment,
  have established image suitability, can tolerate failure/data loss, and
  have an independent recovery plan. There is no bypass flag that makes this
  unknown a verified fact.

For a factory-reset unit, also establish its actual restored version,
identity/authentication and working Wi-Fi. Do not assume reset restored a
specific version or that advertising a higher number makes 4.7.11 suitable.

## 11. Explicit D703 installation step

Only continue after step 10. Confirm the headset is not recording, has
adequate battery and remains on external power throughout the update.

The later lab run needed a **second** armed download cycle during D703,
after the initial staging cycle had disarmed. Prepare that fresh cycle:

```bash
sudo systemctl restart dreem-ota-watch.service
sudo python3 server/kit.py arm --online
sudo python3 server/kit.py export-evidence --output private/install-evidence.json
sudo chown "$USER":"$(id -gn)" private/install-evidence.json
```

Export immediately before the command below; the wrapper rejects evidence
older than five minutes. If the phone is attached to a separate computer,
copy this private evidence file and the same verified firmware securely to
that computer. Its clock must be correct. An exported snapshot cannot prove
that the server stays armed/healthy after export; keep the server visible.

```bash
python3 tools/ble.py --device "$ADB_SERIAL" --address "$BLE_MAC" firmware \
  --target-uuid "$HEADBAND_UUID" \
  --target-version '4.7.11+PRODUCTION' \
  --artifact firmware/firmware_FEMTO_4.7.11_production.tar.bz2 \
  --evidence private/install-evidence.json
```

The wrapper checks the artifact, target UUID/version, prior complete
transfer/acknowledgment/disarm, a distinct active arm lease and watcher
snapshot. It then asks for an explicit authorization phrase. Those checks
do not prove board compatibility or an on-headset checksum.

After authorization, the wrapper consumes the evidence file before attempting
the ADB launch. An uncertain launch is not automatically retried. Re-exporting
evidence does not justify repeating a firmware command: first establish what
the previous attempt actually did.

**D703 is UUID `0000d703-0000-1000-8000-00805f9b34fb`, payload `01 00 00 00`.**
Use the wrapper once and inspect the GATT result. Do not send D707 (sound/
content) or D706 (mobile-app version). Do not repeatedly trigger firmware
commands if progress is unclear; an updater can act on a previously cached
archive when staging is wrong.

Release all BLE clients. Require a new exact transfer, successful
acknowledgment and disarming during this cycle. Keep power connected while
the inactive slot is written and the device reboots. Server events alone
do not prove installation; after the device has returned, read its firmware
status and actual version. Stock firmware is not expected to expose the lab's
TCP/2224 root shell. Do not use that port as the success criterion.

If the version/normal operation does not return, preserve logs and observed
LED/status behavior. Do not repeatedly power-cycle or assume A/B fallback
will recover every failure. This kit includes no proven hardware rescue.

## 12. Restore settings and shut down temporary serving

Once the headset is back and its state has been checked, restore the original
URLs you recorded. Only if its intended setup uses the production backend:

```bash
python3 tools/ble.py --device "$ADB_SERIAL" --address "$BLE_MAC" server \
  --auth-url 'https://login.rythm.co' \
  --api-url 'https://api.rythm.co/v1/dreem/'
sudo python3 server/kit.py disarm
sudo systemctl stop dreem-ota-watch.service dreem-ota-proxy.service dreem-ota-caddy.service
sudo systemctl disable dreem-ota-watch.service dreem-ota-proxy.service dreem-ota-caddy.service
```

Remove only DNS/NAT/firewall rules you created for this setup. Keep private
evidence securely if needed, but never bundle it, credentials or keys for
the next owner. A later run requires renewed certificate/reachability checks;
an old valid certificate may have expired.

## Troubleshooting

| Symptom | Interpretation and next check |
| --- | --- |
| APK install fails | Check Android version, user-confirmed sideload permission, and signing conflict with an older helper. No automated uninstall is performed. |
| Helper opens but does nothing | Normal without explicit target and mode. Use the wrapper. |
| BLE GATT errors / no status | Check phone permissions, manual pairing and other connected apps. Stock-phone behavior is unverified; do not reset the headset as a generic fix. |
| Wi-Fi cannot scan/associate | OTA cannot proceed. Router/backend configuration does not repair a failed WLAN startup. |
| Certificate error | Fix hostname, DNS, clock and certificate issuance. Never bypass certificate validation. |
| HTTP 404 | Usually wrong source-IP allowlist/path. Verify the actual network path, not a guessed address. |
| Authentication / downloaded callback fails | The route still depends on backend/device authentication. Stop without triggering D703. |
| Full transfer but no acknowledged event | Transfer alone is insufficient. Inspect sanitized proxy events and upstream result; do not fabricate an ACK. |
| Watcher stops/times out | Disarm, investigate, then start a new watcher and arm only after resolving the problem. |
| D703 gate rejects evidence | Check exact target/hash, event run, current lease, watcher, fresh export and clocks. Do not hand-edit evidence to make it pass. |
| No root shell after stock install | Expected: this package installs no recovery shell. Verify normal firmware/status instead. |

See `VERIFICATION.md` for all limits and `android/README.md` for build details.
