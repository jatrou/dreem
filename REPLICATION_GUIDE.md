# Dreem 2 firmware recovery and data acquisition

## Scope and result

This guide documents the recorded Dreem 2 recovery: firmware acquisition, a modified recovery image installed through OTA, root access, eMMC imaging, deleted-record recovery, and conversion of native streams to a lossless HDF5 recovery container. Hardware observations come from that recovery; the public scripts were validated with offline tests.

The successful chain was:

```text
device identity/API study
  -> production firmware download
  -> BLE server redirection to a trusted HTTPS hostname
  -> controlled firmware API response
  -> normal OTA installation of a modified rootfs
  -> boot-time root recovery shell
  -> raw eMMC imaging and offline forensics
```

Root access came from the writable BLE server configuration and the OTA path accepting the repacked firmware bundle. No signature enforcement was identified in the analyzed updater path. Consumer registration was a separate part of reconstructing the account/device flow.

### Repository conventions

Use a Linux host and a checkout of this repository. Run host commands from the repository root in Bash unless a block explicitly says it runs inside the headset shell:

```bash
git clone https://github.com/jatrou/dreem.git
cd dreem
```

Replace every `<PLACEHOLDER>` with the corresponding value; the brackets are explanatory notation.

All included files are referenced with `./` paths relative to that directory. Firmware, keys, credentials, captures, and acquired images are intentionally not included. Create them under the ignored `./private/` directory:

```bash
umask 077
mkdir -p \
  ./private/firmware/modified \
  ./private/keys \
  ./private/proxy-captures \
  ./private/evidence
chmod 700 ./private ./private/*
chmod +x \
  ./tools/open_dreem_shell.sh \
  ./deployment/install_systemd_services.sh \
  ./apps/android/dreem-ble-helper/build.sh
```

Use Python 3.10 or newer. Create an isolated environment and install the repository dependencies:

```bash
python3 -m venv ./.venv
source ./.venv/bin/activate
python3 -m pip install --upgrade pip
python3 -m pip install -r ./requirements.txt
python3 -m unittest discover -v -s ./tests
```

The remaining host tools are `curl`, `jq`, `ssh-keygen`, `bzip2`, GNU `tar` and coreutils (`timeout`, `stat`, `dd`, `sha256sum`), `nc`, `adb`, Caddy, `extundelete`, `debugfs` (from e2fsprogs), `file`, `gzip`, and `h5ls` (HDF5 tools). The service installer requires systemd and sudo; the foreground proxy can be used on other Linux setups. Building the Android helper needs JDK 9 or newer (`javac --release 8` and `keytool`) plus Android SDK tools `aapt`, `d8`, `zipalign`, and `apksigner` on `PATH`. Set `ANDROID_SDK_ROOT` if the SDK is not at `/usr/lib/android-sdk`; the default compile platform is `android-23`, overrideable with `ANDROID_PLATFORM` or `ANDROID_JAR`. Package availability varies by distribution.

The Android build creates a local debug signing keystore and APK. Neither belongs in Git. Root access on Android is required by the automatic Wi-Fi wake helper, which reads `/data/misc/apexdata/com.android.wifi/WifiConfigStore.xml`; that path and XML layout are Android-version dependent. BLE helper behavior also depends on Android permissions and the headset firmware.

## Expected artifacts and per-run verification

### Original production firmware

```text
File: firmware_FEMTO_4.7.11_production.tar.bz2
Bytes: 25,636,230
SHA-256: 6e6356b51cf197a63fc73acfd7580e5f009c97569d6e716d82767ef13c15f17d
```

The production API identified it as `4.7.11+PRODUCTION`. Its top-level members are `zImage`, `rootfs.tar.gz`, `imx6ul-nano.dtb`, and `INSTALL`.

### Final persistent recovery firmware

```text
File: firmware_FEMTO_4.7.17_production_persistent-recovery-shell.tar.bz2
Bytes: <OUTPUT_BYTES>
SHA-256: <OUTPUT_SHA256>
Modified rootfs SHA-256: <MODIFIED_ROOTFS_SHA256>
```

It adds `/root/.ssh/authorized_keys` and `/etc/init.d/S99dropbear-recovery`, changes the two version manifests to `4.7.17+PRODUCTION`, and starts a restartable root shell on TCP/2224 at every boot. The kernel and device tree are byte-identical to production.

The final firmware embeds a newly generated owner public key, so its byte count and hashes are specific to each build. `./tools/dreem_firmware_authorize_ssh.py` writes the output byte count, bundle SHA-256, and modified rootfs SHA-256 to the requested manifest. Record those generated values and use them throughout deployment.

### Acquired storage

```text
Full /dev/mmcblk1 bytes: 3,791,650,816
Full /dev/mmcblk1 SHA-256: <FULL_EMMC_SHA256>

/dev/mmcblk1boot0 bytes: 2,097,152
/dev/mmcblk1boot0 SHA-256: <BOOT0_SHA256>

/dev/mmcblk1boot1 bytes: 2,097,152
/dev/mmcblk1boot1 SHA-256: <BOOT1_SHA256>

/dev/mmcblk1p10 bytes: 1,297,088,512
/dev/mmcblk1p10 SHA-256: <DATA_PARTITION_SHA256>
```

These are the recovered device's sizes. The fixed-size acquisition commands require matching `/proc/partitions` and partition-table values. Acquisition hashes are per-device: generate them from the received files and record them in the evidence manifest.

An ordinary block read of `/dev/mmcblk1rpmb` returned zero bytes. RPMB requires the MMC RPMB request/authentication protocol; `dd` did not acquire its contents.

## 1. Required equipment

The successful setup used:

- an owner-operated Dreem 2;
- a rooted Android phone for BLE/GATT control;
- a Linux host for Caddy, the reverse proxy, capture tooling, and evidence storage;
- a real DNS hostname under an operator-controlled domain;
- a publicly trusted TLS certificate obtained by Caddy;
- a router/firewall capable of exact source/destination rules; and
- at least 15 GB of evidence storage.

## 2. Reconstruct the backend identity and firmware protocol

### Optional consumer registration

During the recorded recovery, the consumer registration endpoint accepted an account without email verification.

Create `./private/registration.json` with a local editor:

```json
{
  "email": "<TEST_EMAIL>",
  "username": "<TEST_EMAIL>",
  "password1": "<TEST_PASSWORD>",
  "password2": "<TEST_PASSWORD>",
  "locale": "en"
}
```

```bash
chmod 600 ./private/registration.json
curl --fail-with-body --silent --show-error \
  --request POST \
  --header 'Content-Type: application/json' \
  --header 'x-app-version: 2.15.1' \
  --header 'x-app-build-code: 478' \
  --header 'x-app-os: 10' \
  --header 'Accept-Language: en' \
  --output ./private/registration-response.json \
  --data-binary @./private/registration.json \
  'https://login.rythm.co/auth/registration/'
```

Registration creates a consumer account; headset allotment and device credentials use separate endpoints. The next helper expects an account session with `token.body.token` and `token.body.user_id` in `./private/account.json`:

```bash
chmod 600 ./private/account.json
jq -e '.token.body.token and .token.body.user_id' \
  ./private/account.json >/dev/null
```

The nested `token.body` wrapper is the helper's expected input format. An existing account login session can also supply those fields.

With working device credentials, skip registration and provisioning. Otherwise, `./tools/provision_rythm_device_session.py` performs the companion-app allotment flow and rotates the backend device password on each run. It writes the password and device token to a mode-`0600` output file:

```bash
python3 ./tools/provision_rythm_device_session.py \
  --account-secret ./private/account.json \
  --output-secret ./private/device-session.json \
  --headset-mac '<OWNED_HEADSET_MAC>' \
  --headset-id '<OWNED_HEADSET_UUID>' \
  >./private/provisioning-summary.json
```

The helper updates the backend only. Apply the same password to the headset with the D905 write in Section 5 before server sync. Headset UUID, backend MAC identity, and BLE advertising address are separate fields in the app/device records.

### Headset authentication and firmware routes

Static analysis of the old Android app and `/usr/bin/nano_core` established the device flow:

```text
POST https://login.rythm.co/token/
GET  https://api.rythm.co/v1/dreem/headband/headband/<HEADBAND_UUID>/latest/
GET  https://api.rythm.co/v1/dreem/headband/headband/<HEADBAND_UUID>/download/
POST/GET .../downloaded/
POST/GET .../installed/
```

The device token request uses HTTP Basic authentication, an empty POST body, `User-Agent: libcurl/dreem`, and `Accept: */*`. Firmware API requests use the returned bearer token with the same user agent.

The `download/` response contains a short-lived AWS-presigned URL. With existing credentials, create `./private/device-session.json` using the structure below; the provisioning helper's output uses the same fields:

```json
{
  "headset": {"mac": "<DEVICE_BASIC_AUTH_USERNAME>", "id": "<HEADBAND_UUID>"},
  "device_password": "<DEVICE_PASSWORD>"
}
```

This example reads the credential file, downloads to a temporary file, and verifies the production hash before renaming it:

```bash
chmod 600 ./private/device-session.json
python3 - <<'PYDOWNLOAD'
import base64, hashlib, json, os, shutil
from pathlib import Path
from urllib.parse import quote
from urllib.request import Request, urlopen

secret = json.loads(Path("private/device-session.json").read_text())
username = secret["headset"]["mac"]
password = secret["device_password"]
headband = quote(secret["headset"]["id"], safe="")
headers = {"User-Agent": "libcurl/dreem", "Accept": "*/*"}
basic = base64.b64encode(f"{username}:{password}".encode()).decode()
output = Path("private/firmware/firmware_FEMTO_4.7.11_production.tar.bz2")
partial = output.with_name(output.name + ".partial")
if output.exists() or partial.exists():
    raise SystemExit("Download destination already exists; preserve and inspect it first.")
try:
    request = Request("https://login.rythm.co/token/", data=b"",
                      headers={**headers, "Authorization": "Basic " + basic})
    with urlopen(request, timeout=45) as response:
        token = json.load(response)["token"]
    request = Request(f"https://api.rythm.co/v1/dreem/headband/headband/{headband}/download/",
                      headers={**headers, "Authorization": "Bearer " + token})
    with urlopen(request, timeout=45) as response:
        signed_url = json.load(response)["url"]
    with urlopen(signed_url, timeout=120) as response, partial.open("xb") as target:
        shutil.copyfileobj(response, target)
    digest = hashlib.sha256(partial.read_bytes()).hexdigest()
    expected = "6e6356b51cf197a63fc73acfd7580e5f009c97569d6e716d82767ef13c15f17d"
    if digest != expected:
        raise ValueError("unexpected firmware hash; inspect the private partial file")
    os.chmod(partial, 0o400)
    partial.rename(output)
except Exception as error:
    # Exception strings can contain signed URLs; do not print them.
    raise SystemExit("Download failed: " + type(error).__name__) from None
print(output.name, output.stat().st_size, digest)
PYDOWNLOAD
bzip2 --test ./private/firmware/firmware_FEMTO_4.7.11_production.tar.bz2
tar --list --bzip2 --file ./private/firmware/firmware_FEMTO_4.7.11_production.tar.bz2
```

This route requires a working vendor firmware endpoint. Alternatively, use an existing firmware copy matching the expected hash.

The Android-only headers such as `x-app-version` were not required for the headset firmware route.

## 3. Build and verify the recovery firmware

Generate a dedicated key. RSA was used because the device has an old Dropbear build:

```bash
ssh-keygen -t rsa -b 3072 -C 'dreem-recovery' -f ./private/keys/dreem_recovery_root
```

Create the final image with the included tool:

```bash
python3 ./tools/dreem_firmware_authorize_ssh.py \
  ./private/firmware/firmware_FEMTO_4.7.11_production.tar.bz2 \
  ./private/keys/dreem_recovery_root.pub \
  ./private/firmware/modified/firmware_FEMTO_4.7.17_production_persistent-recovery-shell.tar.bz2 \
  --manifest ./private/firmware/modified/firmware_FEMTO_4.7.17_production_persistent-recovery-shell.manifest.json \
  --expected-sha256 6e6356b51cf197a63fc73acfd7580e5f009c97569d6e716d82767ef13c15f17d \
  --late-dropbear-restart \
  --persistent-recovery-shell \
  --firmware-version 4.7.17+PRODUCTION
```

`4.7.17+PRODUCTION` is this procedure's local recovery version label. The tool preserves the kernel and device tree hashes and verifies the embedded key, init script, version fields, ownership, and modes. Existing output files require `--force` to overwrite.

Run the tests and independently enumerate the archive:

```bash
python3 -m unittest -v ./tests/test_dreem_firmware_authorize_ssh.py
bzip2 --test ./private/firmware/modified/firmware_FEMTO_4.7.17_production_persistent-recovery-shell.tar.bz2
tar -tjf ./private/firmware/modified/firmware_FEMTO_4.7.17_production_persistent-recovery-shell.tar.bz2
stat -c '%s bytes' ./private/firmware/modified/firmware_FEMTO_4.7.17_production_persistent-recovery-shell.tar.bz2
sha256sum ./private/firmware/modified/firmware_FEMTO_4.7.17_production_persistent-recovery-shell.tar.bz2
```

The analyzed updater unpacks the outer tar, writes the inactive kernel/rootfs slot, sets a candidate distribution, and reboots. No firmware signature or hash enforcement was found on this path. The firmware builder's unit tests use synthetic archives.

Intermediate key-only, late-Dropbear, and one-shot shell builds preceded the final persistent BusyBox `nc` boot loop.

## 4. Deploy a trusted HTTPS endpoint

Point your recovery hostname's A record at the endpoint's public address and forward TCP/443 to Caddy. A published AAAA record also needs a working IPv6 route. The supplied configuration uses ACME TLS-ALPN-01 on TCP/443, with HTTP-01 disabled. The resulting certificate chain was accepted by the headset's existing CA store during recovery.

D902 points the headset at the recovery hostname, matching the certificate; no custom CA or certificate for `api.rythm.co` is involved.

Copy `./deployment/Caddyfile.recovery.example`, fill in its placeholders, and validate it. On an existing Caddy deployment, merge the sample's global options into the existing global block and add its host block. The following commands back up and replace the whole configuration on a dedicated Caddy host:

```bash
cp ./deployment/Caddyfile.recovery.example ./private/Caddyfile.recovery
${EDITOR:-vi} ./private/Caddyfile.recovery
caddy validate --config ./private/Caddyfile.recovery
if [ -e /etc/caddy/Caddyfile ]; then
  sudo cp -a /etc/caddy/Caddyfile ./private/Caddyfile.before-recovery
fi
sudo install -o root -g root -m 0644 \
  ./private/Caddyfile.recovery /etc/caddy/Caddyfile
sudo systemctl reload caddy
```

The configuration provides:

- a single named virtual host;
- a publicly trusted certificate;
- exact, non-indexed firmware paths;
- source-IP restrictions;
- request-size and unsafe-method limits;
- reverse proxying only to a loopback listener; and
- access logs written mode `0600`.

Caddy's `remote_ip` allowlist and the watcher match the direct TCP peer. With NAT hairpinning, that can be a shared router/public NAT address rather than the headset address. Set both from the observed connection source.

Install the final bundle at the path configured in Caddy and compare its hash:

```bash
sudo install -d -o caddy -g caddy -m 0750 \
  '/var/lib/caddy/dreem-recovery/<NON_GUESSABLE_PATH>'
sudo install -o caddy -g caddy -m 0640 \
  ./private/firmware/modified/firmware_FEMTO_4.7.17_production_persistent-recovery-shell.tar.bz2 \
  '/var/lib/caddy/dreem-recovery/<NON_GUESSABLE_PATH>'/
sudo sha256sum \
  ./private/firmware/modified/firmware_FEMTO_4.7.17_production_persistent-recovery-shell.tar.bz2 \
  '/var/lib/caddy/dreem-recovery/<NON_GUESSABLE_PATH>/firmware_FEMTO_4.7.17_production_persistent-recovery-shell.tar.bz2'
```

Prepare the private environment before starting the reverse proxy:

```bash
cp ./deployment/recovery.env.example ./private/recovery.env
chmod 600 ./private/recovery.env
# Replace every placeholder, but leave DREEM_RECOVERY_ARMED=0 for setup.
${EDITOR:-vi} ./private/recovery.env
```

The reverse proxy runs mitmproxy in reverse mode toward the production API. The included systemd installer resolves the current checkout path and the installed `python3` and `mitmdump` binaries, then installs the proxy and one-shot watcher units:

```bash
./deployment/install_systemd_services.sh
```

The installer starts and enables the disarmed proxy on port 18080. As an alternative to the service, run it in the foreground:

```bash
set -a
source ./private/recovery.env
set +a
export DREEM_PROXY_CAPTURE_DIR="$PWD/private/proxy-captures"
mitmdump --mode reverse:https://api.rythm.co \
  --listen-host 127.0.0.1 --listen-port 18080 \
  --set block_global=false \
  -s ./experiments/backend/capture_firmware_proxy.py
```

Its private environment contains:

```text
DREEM_RECOVERY_ARMED=0|1
DREEM_RECOVERY_HEADBAND_UUID=<EXACT_OWNED_HEADSET_UUID>
DREEM_RECOVERY_FIRMWARE_URL=https://<HOST>/recovery/<NON_GUESSABLE_PATH>/<BUNDLE>
DREEM_RECOVERY_LATEST_VERSION=4.7.17+PRODUCTION
DREEM_RECOVERY_FIRMWARE_BYTES=<EXACT_OUTPUT_BYTES>
DREEM_RECOVERY_REMOTE_IPS=<EXACT_HEADSET_SOURCE_IP>
DREEM_RECOVERY_SKIP_CONTENT=1
```

When armed, the proxy changes only routes for the configured exact headset UUID: it overrides `latest/` and `download/`, rewrites the two firmware-version fields in a successful headband-details response, and, when `DREEM_RECOVERY_SKIP_CONTENT=1`, returns an empty array for that headset's `content_details/` to avoid content downloads. Other requests go upstream after the compatibility path normalization described below. Even while disarmed the proxy still forwards traffic and can capture it.

The watcher at `./experiments/backend/recovery_download_watch.py` matches a Caddy log entry with the exact source IP, URI, GET method, status 200, and byte count. It then atomically sets `DREEM_RECOVERY_ARMED=0` and restarts the proxy. This records a completed server response, not headset installation; partial HTTP 206 responses do not match.

While disarmed, check the served firmware hash and Caddy access log. Set `DREEM_RECOVERY_ARMED=1` in `private/recovery.env`, then start the watcher before initiating headset sync. Its `Type=oneshot` service requires `--no-block` to return while waiting for the download:

```bash
sudo systemctl restart dreem-firmware-proxy.service
sudo systemctl start --no-block dreem-recovery-watch.service
sudo systemctl status --no-pager \
  dreem-firmware-proxy.service dreem-recovery-watch.service
sudo tail -n 1 ./private/recovery-download-watch.jsonl
```

A fresh `watch_started` event marks readiness. Any matching GET, including a diagnostic request through the same NAT address, can trigger disarming. The two-hour deadline also disarms, logs `watch_timeout_disarmed`, and exits with code 2. Process interruption, other errors, and log rotation require the manual disarm procedure in Section 6.

## 5. Redirect the headset over BLE

The server configuration characteristic is:

```text
0000d902-0000-1000-8000-00805f9b34fb
```

Its write has no opcode, encryption layer, or app-level fragment header:

```text
[uint32 little-endian JSON byte length][UTF-8 JSON]
```

Construct it as:

```python
import json
import struct

config = {
    "user_auth_url": "https://login.rythm.co",
    "user_api_url": "https://<YOUR_HOST>?.rythm.co/v1/dreem",
}
body = json.dumps(config, separators=(",", ":")).encode("utf-8")
payload = struct.pack("<I", len(body)) + body
```

The `?.rythm.co` suffix satisfied this firmware's URL validator while libcurl connected to the hostname before the query marker. The proxy restores the intended API path. Firmware that accepts the hostname directly can omit the suffix. Authentication remains at the production endpoint; only the API URL changes.

Build and install the included Android helper from the repository root:

```bash
./apps/android/dreem-ble-helper/build.sh
adb install -r ./apps/android/dreem-ble-helper/build/dreem-ble-helper.apk
```

Grant the helper Bluetooth/Nearby Devices and location permissions. The examples select targeted modes; its default mode writes several characteristics. Set the ADB serial to select the rooted phone:

```bash
export ANDROID_SERIAL='<ADB_SERIAL>'
export HEADSET_MAC='<OWNED_HEADSET_BLE_MAC>'
export RECOVERY_HOST='<RECOVERY_HOST>'
```

Define these helpers once for the BLE examples. They reset the log, wait for a `writeResult ... status=0` callback, save the result, and release BLE on success or timeout. `write ... ok=true` means only that Android queued the request:

```bash
reset_dreem_helper() {
  adb shell am force-stop com.codex.dreemble &&
    adb shell rm -f /sdcard/Android/data/com.codex.dreemble/files/dreem_ble_helper.log
}
wait_dreem_write() {
  local operation="$1" result=1
  if timeout 180 bash -c '
    until adb shell cat /sdcard/Android/data/com.codex.dreemble/files/dreem_ble_helper.log 2>/dev/null |
      grep -Fq "$1"; do sleep 0.5; done
  ' _ "writeResult $operation status=0"; then
    result=0
  fi
  adb shell cat /sdcard/Android/data/com.codex.dreemble/files/dreem_ble_helper.log \
    >"./private/ble-${operation}.log" 2>/dev/null
  adb shell am force-stop com.codex.dreemble
  if [ "$result" -ne 0 ]; then
    echo "No successful $operation callback; inspect the private log and stop here." >&2
  fi
  return "$result"
}
```

If Section 2 rotated the backend password, write that saved password to D905. Skip this block for an already-working session. The command reads the JSON file and sends the Android launch script through ADB stdin:

```bash
reset_dreem_helper
python3 - <<'PYPASSWORD'
import json, os, shlex, subprocess
from pathlib import Path
secret = json.loads(Path("private/device-session.json").read_text())
words = ["am", "start", "-S", "-n", "com.codex.dreemble/.MainActivity",
         "--es", "address", os.environ["HEADSET_MAC"],
         "--ez", "serverPasswordOnly", "true",
         "--es", "serverPassword", secret["device_password"]]
result = subprocess.run(["adb", "shell", "sh"],
                        input=shlex.join(words) + "\n", text=True,
                        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
if result.returncode:
    raise SystemExit("D905 helper launch failed; inspect the phone privately.")
PYPASSWORD
wait_dreem_write setServerPasswordOnly
```

After a successful D905 write, D904 returned `00 00 00 00` in the recorded recovery. `serverPasswordOnly` changes only D905. Account/user association is a separate D901 operation in the app's provisioning flow; the redirect below retains its existing value.

The following targeted launch writes D902 and the device time (D601), while skipping D901 and D905:

```bash
reset_dreem_helper
adb shell am start -S \
  -n com.codex.dreemble/.MainActivity \
  --es address "$HEADSET_MAC" \
  --es authUrl 'https://login.rythm.co' \
  --es apiUrl "https://${RECOVERY_HOST}?.rythm.co/v1/dreem" \
  --ez serverOnly true \
  --ez skipUserId true \
  --ez skipServerPasswordWrite true
wait_dreem_write setServerUrls
```

If server sync needs a D102 Wi-Fi write, the Linux access helper reads the saved network from the rooted phone:

```bash
./tools/open_dreem_shell.sh \
  --wake-only \
  --headset-address "$HEADSET_MAC" \
  --wifi-ssid '<SAVED_WIFI_SSID>' \
  --adb-serial "$ANDROID_SERIAL"
```

The source-reported D902 framing is implemented by the helper. D707 accepts the four-byte little-endian integer `1`:

```text
D704: firmware status notification
D707: 01 00 00 00 to start firmware update
```

The earlier attempt that wrote an eight-byte mobile-version payload to D706 was a mobile-app version declaration, not an installer trigger.

The order is critical:

1. Write D902 and D102 as needed to start a server sync.
2. As soon as the D102 write is queued, terminate the Android helper so no GATT client remains connected.
3. Observe `latest/`, `download/`, a complete firmware GET with exactly the configured `DREEM_RECOVERY_FIRMWARE_BYTES`, and the `downloaded/` acknowledgement.
4. Confirm the proxy auto-disarmed and the backend now reports `downloaded_firmware_version=4.7.17+PRODUCTION`.
5. Only then write D707 once, confirm GATT status `0`, and immediately release BLE again.

The helper's `firmwareOnly` mode queues firmware-version reads and D707 without changing the account, server, time, or Wi-Fi configuration. `readOnly=false` enables the installation trigger; `wait_dreem_write` checks its callback:

```bash
reset_dreem_helper
adb shell am start -S \
  -n com.codex.dreemble/.MainActivity \
  --es address "$HEADSET_MAC" \
  --ez firmwareOnly true \
  --ez readOnly false \
  --ez triggerFirmwareUpdate true \
  --ei firmwareUpdateValue 1
wait_dreem_write startFirmwareUpdate
```

The headset log explained the otherwise silent failure mode: `Upgrade process is currently busy due to ble service.` If the helper holds GATT open during the server-manager cycle, the headset completes its ordinary API sync but deliberately skips `latest/`. Sending D707 before the new download is complete installs whichever older image is already cached; that mistake reinstalled stock 4.7.11 twice during recovery.

## 6. Establish root access

After the candidate-slot boot, the rootfs reported `4.7.17+PRODUCTION`. Dropbear 2019.78 on TCP/22 and TCP/2222 accepted connections but stalled before the SSH banner. Access instead used the boot script's UID-0 BusyBox shell on TCP/2224: raw TCP with no authentication or encryption. TCP/2223 belonged to the earlier one-shot shell build.

The returned identity was:

```text
uid=0(root) gid=0(root)
```

The kernel was Linux 4.1.15 on ARMv7. Port 2224 accepts one shell at a time and the init-script loop recreates the listener after every connection. A first connection attempt immediately after a previous shell can receive `ECONNREFUSED`; wait two seconds and retry.

The recovery notes report that persistence was explicitly tested: two sequential sessions returned UID 0 and version 4.7.17, then a shell-issued reboot changed the kernel boot ID, port 2224 returned after 25 seconds, and the new session again returned UID 0 and version 4.7.17.

### Normal local access

The headset may power Wi-Fi down between server sessions. Run the repository's Linux wrapper locally on the analysis host:

```bash
./tools/open_dreem_shell.sh \
  --headset-ip '<HEADSET_IP>' \
  --headset-address '<OWNED_HEADSET_BLE_MAC>' \
  --wifi-ssid '<SAVED_WIFI_SSID>' \
  --adb-serial '<ADB_SERIAL>'
```

The wrapper runs `./tools/dreem_recovery_access.py` and reuses a reachable TCP/2224 connection. Otherwise it reads the saved WLAN passphrase from the rooted phone's `WifiConfigStore.xml`, sends the helper launch through ADB stdin, queues encrypted D102, releases GATT, and connects once Wi-Fi is active. `DREEM_HEADSET_IP`, `DREEM_HEADSET_ADDRESS`, `DREEM_WIFI_SSID`, and `DREEM_PHONE_MODEL` can replace their matching command options.

When headset Wi-Fi is already active, manual access is also possible:

```bash
nc '<HEADSET_IP>' 2224
```

A connect-only probe consumes a listener instance, so the utility reuses successful connections. Allow about two seconds between sessions. `--command` stops reading after three seconds of idle time and does not propagate the remote command's exit status.

### Verify persistent access

Inside the root shell, record the identity, firmware version, and boot ID:

```sh
id
sed -n '1,2p' /etc/dreem_version
cat /proc/sys/kernel/random/boot_id
```

To verify another reboot, run `sync; reboot`, wait for the headset to boot, and rerun `./tools/open_dreem_shell.sh` with the same options. The boot ID must change while UID 0 and version `4.7.17+PRODUCTION` remain.

If wake-up fails, confirm that the rooted Android phone is connected over USB, ADB can see its serial, Bluetooth is enabled, and `com.codex.dreemble` is installed. If necessary, rebuild it with `./apps/android/dreem-ble-helper/build.sh`, then reinstall the generated `./apps/android/dreem-ble-helper/build/dreem-ble-helper.apk`. The public recovery hostname and proxy are not required after persistent local access has been established.

### Disarm public recovery and restore the server configuration

The public API hostname, ACME certificate, and public TCP/443 mapping are not required for later local access. After persistent boot is verified, explicitly disarm the API override. Stopping the watcher alone does not disarm the proxy. On the host, stop both dedicated services first, then set the saved configuration back to zero so a later service start is also disarmed:

```bash
sudo systemctl stop dreem-recovery-watch.service dreem-firmware-proxy.service
sudo systemctl disable dreem-firmware-proxy.service
sudo python3 - <<'PYDISARM'
from pathlib import Path
import os
path = Path("private/recovery.env")
original = path.stat()
lines = path.read_text().splitlines()
lines = [line for line in lines if not line.strip().startswith("DREEM_RECOVERY_ARMED=")]
lines.append("DREEM_RECOVERY_ARMED=0")
temporary = path.with_name(".recovery.env.disarmed.tmp")
temporary.write_text("\n".join(lines) + "\n")
os.chmod(temporary, 0o600)
os.chown(temporary, original.st_uid, original.st_gid)
os.replace(temporary, path)
PYDISARM
sudo grep '^DREEM_RECOVERY_ARMED=' ./private/recovery.env
sudo systemctl is-active dreem-firmware-proxy.service
```

`is-active` should print `inactive` and return a nonzero status. Restore D902 using the same fresh-log helpers defined in Section 5, preserving the device's password and user ID:

```bash
reset_dreem_helper
adb shell am start -S \
  -n com.codex.dreemble/.MainActivity \
  --es address "$HEADSET_MAC" \
  --es authUrl 'https://login.rythm.co' \
  --es apiUrl 'https://api.rythm.co/v1/dreem' \
  --ez serverOnly true \
  --ez skipUserId true \
  --ez skipServerPasswordWrite true
wait_dreem_write setServerUrls
```

After the D902 status `0` callback, remove the recovery host and firmware-serving rule from Caddy, validate and reload it, then remove the recovery forwarding rules and DNS record. The Caddy firmware-file route is separate from the proxy service.

### Disabling the device's persistent shell

Endpoint cleanup leaves the modified firmware installed. `/etc/init.d/S99dropbear-recovery stop` is a no-op and does not stop the shell loop.

To disable later startup, first check `/proc/mounts` for a writable active rootfs. With an init system that runs executable startup scripts, `chmod a-x /etc/init.d/S99dropbear-recovery` disables this script on the next boot; the current listener continues until then. Check TCP/2224 and TCP/2222 after reboot. The kit has no tested general remount or slot-switch procedure.

Full stock restoration also requires removing the injected key and restoring firmware/version files in the relevant slot. Stock reinstallation, downgrade acceptance, and unbootable-candidate recovery were not established by this procedure.

## 7. Acquire every readable storage region

Inside the **headset recovery shell**, first capture inventory without deliberately changing filesystems:

```sh
id
uname -a
cat /etc/dreem_version
cat /proc/partitions
cat /proc/mounts
df -h
fdisk -l /dev/mmcblk1
```

Observed layout:

| Device | Start sector | Sectors | Purpose |
| --- | ---: | ---: | --- |
| p1 | 2,048 | 20,480 | boot metadata/kernel area |
| p2 | 22,528 | 512,000 | Linux filesystem/slot material |
| p5 | 536,576 | 32,768 | OTA slot kernel/DTB |
| p6 | 571,392 | 307,200 | OTA rootfs slot; active during acquisition |
| p7 | 880,640 | 32,768 | alternate OTA kernel/DTB |
| p8 | 915,456 | 307,200 | alternate OTA rootfs |
| p9 | 1,224,704 | 3,645,440 | `/audio` ext4 |
| p10 | 4,872,192 | 2,533,376 | `/data` ext4 |

Exit the headset shell and run the following commands on the **Linux analysis host** from the repository root. The observed device is exactly 3,616 MiB. The loop acquires it in 32 MiB chunks with retries and full-length checks. This is a live image taken after OTA modified storage; background writes can make it a mixed-time capture.

```bash
export DREEM_HEADSET_IP='<HEADSET_IP>'
bash <<'ACQUIRE'
set -euo pipefail
umask 077
partial='./private/evidence/mmcblk1.raw.img.partial'
final='./private/evidence/mmcblk1.raw.img'
if [ -e "$partial" ] || [ -e "$final" ]; then
  echo 'Existing acquisition found; preserve it before starting a new run.' >&2
  exit 1
fi
: >"$partial"
chmod 600 "$partial"
date -u +%FT%TZ >./private/evidence/mmcblk1.acquisition-start.txt

for n in $(seq 0 112); do
  chunk="${partial}.chunk.${n}.tmp"
  accepted=0
  for attempt in $(seq 1 5); do
    if printf 'dd if=/dev/mmcblk1 bs=1048576 skip=%d count=32 2>/dev/null\nexit\n' "$((n * 32))" |
      timeout 180 nc "$DREEM_HEADSET_IP" 2224 >"$chunk" &&
      [ "$(stat -c %s "$chunk")" -eq 33554432 ]; then
      accepted=1
      break
    fi
    rm -f "$chunk"
    sleep 2
  done
  if [ "$accepted" -ne 1 ]; then
    echo "Chunk $n failed after five attempts; partial image preserved." >&2
    exit 1
  fi
  cat "$chunk" >>"$partial"
  rm -f "$chunk"
  sleep 2
done

test "$(stat -c %s "$partial")" -eq 3791650816
mv "$partial" "$final"
chmod 400 "$final"
sha256sum "$final" | tee "${final}.sha256"
date -u +%FT%TZ >./private/evidence/mmcblk1.acquisition-end.txt
ACQUIRE
```

Each chunk is 33,554,432 bytes, for a total of 3,791,650,816. The script makes up to five attempts per chunk, refuses existing outputs, and retains a partial image on failure. On completion it renames the image, sets mode `0400`, and records SHA-256. Length checks catch short reads or extra output; the hash identifies the received file.

Acquire the hardware boot areas separately:

```bash
printf 'dd if=/dev/mmcblk1boot0 bs=1048576 count=2 2>/dev/null\nexit\n' \
  | timeout 60 nc "$DREEM_HEADSET_IP" 2224 >./private/evidence/mmcblk1boot0.raw.img
sleep 2
printf 'dd if=/dev/mmcblk1boot1 bs=1048576 count=2 2>/dev/null\nexit\n' \
  | timeout 60 nc "$DREEM_HEADSET_IP" 2224 >./private/evidence/mmcblk1boot1.raw.img
test "$(stat -c %s ./private/evidence/mmcblk1boot0.raw.img)" -eq 2097152
test "$(stat -c %s ./private/evidence/mmcblk1boot1.raw.img)" -eq 2097152
chmod 400 ./private/evidence/mmcblk1boot0.raw.img ./private/evidence/mmcblk1boot1.raw.img
sha256sum ./private/evidence/mmcblk1boot0.raw.img ./private/evidence/mmcblk1boot1.raw.img
```

The optional RPMB read attempt records its byte count and stderr:

```bash
sleep 2
printf 'dd if=/dev/mmcblk1rpmb bs=512 count=1024 2>/tmp/dreem-rpmb-read-error\nexit\n' \
  | timeout 30 nc "$DREEM_HEADSET_IP" 2224 >./private/evidence/mmcblk1rpmb.raw-read-attempt.bin
chmod 400 ./private/evidence/mmcblk1rpmb.raw-read-attempt.bin
stat -c '%s bytes' ./private/evidence/mmcblk1rpmb.raw-read-attempt.bin
sha256sum ./private/evidence/mmcblk1rpmb.raw-read-attempt.bin
sleep 2
printf 'cat /tmp/dreem-rpmb-read-error\nexit\n' \
  | timeout 30 nc "$DREEM_HEADSET_IP" 2224 >./private/evidence/mmcblk1rpmb.read-error.txt
```

Create supplemental logical archives, allowing the listener to restart between connections. The rootfs list excludes `/proc`, `/sys`, and `/dev`; adjust it to the paths in the device inventory:

```bash
sleep 2
printf '%s\nexit\n' \
  'tar -C / -czf - bin etc factory_data lib lib32 linuxrc lost+found media mnt opt root sbin usr var' \
  | nc "$DREEM_HEADSET_IP" 2224 >./private/evidence/live-rootfs.tar.gz
sleep 2
printf '%s\nexit\n' 'tar -C /data -czf - .' \
  | nc "$DREEM_HEADSET_IP" 2224 >./private/evidence/live-data.tar.gz
sleep 2
printf '%s\nexit\n' 'tar -C /audio -czf - .' \
  | nc "$DREEM_HEADSET_IP" 2224 >./private/evidence/live-audio.tar.gz
gzip --test ./private/evidence/live-rootfs.tar.gz
gzip --test ./private/evidence/live-data.tar.gz
gzip --test ./private/evidence/live-audio.tar.gz
chmod 400 ./private/evidence/live-*.tar.gz
sha256sum ./private/evidence/live-*.tar.gz
```

Record each archive's member list and count (for example, `tar -tzf ARCHIVE >PRIVATE_MEMBER_LIST`) plus SHA-256. These are live logical captures; member counts depend on device state.

## 8. Recover deleted recordings after a factory reset

If the live `/data/record` tree is empty after a factory reset, deleted recordings may still be recoverable because the reset can remove directory/inode references without immediately erasing every former data block.

Recovery depends on which former blocks remain after subsequent writes or discard operations.

Extract p10 using the recorded sector layout, check its size, and set the source image to mode `0400`. Create and hash a working copy, then clear its ext4 `needs_recovery` flag:

```bash
dd if=./private/evidence/mmcblk1.raw.img \
  of=./private/evidence/mmcblk1p10.source.img \
  bs=512 skip=4872192 count=2533376 status=progress
test "$(stat -c %s ./private/evidence/mmcblk1p10.source.img)" -eq 1297088512
chmod 400 ./private/evidence/mmcblk1p10.source.img
sha256sum ./private/evidence/mmcblk1p10.source.img \
  >./private/evidence/mmcblk1p10.source.img.sha256
cp --reflink=auto ./private/evidence/mmcblk1p10.source.img \
  ./private/evidence/mmcblk1p10.working.img
chmod 600 ./private/evidence/mmcblk1p10.working.img
sha256sum ./private/evidence/mmcblk1p10.working.img \
  >./private/evidence/mmcblk1p10.working.before.sha256
debugfs -w -R 'feature ^needs_recovery' \
  ./private/evidence/mmcblk1p10.working.img
sha256sum ./private/evidence/mmcblk1p10.working.img \
  >./private/evidence/mmcblk1p10.working.after.sha256
```

Clearing the flag changes the working copy's superblock without repairing the filesystem or replaying the journal. The before/after hashes record that modification.

Start with a broad recovery. If it misses the recording, scan raw directory blocks for Dreem filenames and inspect the filename-to-inode map. These are candidate entries; targeted recovery and file validation establish what each inode still contains:

```bash
mkdir ./private/evidence/extundelete-all
(
  cd ./private/evidence/extundelete-all
  extundelete ../mmcblk1p10.working.img --restore-all
)

python3 ./tools/dreem_ext4_record_scan.py \
  ./private/evidence/mmcblk1p10.working.img \
  --output ./private/evidence/deleted-directory-entry-map.json

RECORD_ARCHIVE_INODE='<INODE_FROM_SCAN>'
mkdir ./private/evidence/extundelete-targeted
(
  cd ./private/evidence/extundelete-targeted
  extundelete ../mmcblk1p10.working.img \
    --restore-inode "$RECORD_ARCHIVE_INODE"
)
RECOVERED_ARCHIVE="./private/evidence/extundelete-targeted/RECOVERED_FILES/file.$RECORD_ARCHIVE_INODE"
stat -c '%s bytes' "$RECOVERED_ARCHIVE"
sha256sum "$RECOVERED_ARCHIVE"
file "$RECOVERED_ARCHIVE"
gzip --test "$RECOVERED_ARCHIVE"
tar -tzf "$RECOVERED_ARCHIVE"
```

The extraction example validates the member list, rejects non-relative paths, links, special files, and duplicates, then copies regular files into a new directory. It does not restore archive ownership or modes:

```bash
python3 - "$RECOVERED_ARCHIVE" <<'PYEXTRACT'
from pathlib import Path, PurePosixPath
import shutil, sys, tarfile

archive = Path(sys.argv[1])
destination = Path("private/evidence/extracted-record")
if destination.exists():
    raise SystemExit("Extraction destination already exists; choose a new directory.")
with tarfile.open(archive, "r:gz") as source:
    members, seen = [], set()
    for member in source.getmembers():
        name = PurePosixPath(member.name)
        if str(name) == "." and member.isdir():
            continue
        if (name.is_absolute() or ".." in name.parts or str(name) == "."
                or not (member.isfile() or member.isdir()) or str(name) in seen):
            raise SystemExit("Unsafe or duplicate archive member; inspect it privately.")
        seen.add(str(name))
        members.append((member, name))
    destination.mkdir(parents=True, mode=0o700)
    for member, name in members:
        target = destination.joinpath(*name.parts)
        if member.isdir():
            target.mkdir(parents=True, exist_ok=True, mode=0o700)
            continue
        target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        content = source.extractfile(member)
        if content is None:
            raise SystemExit("Unreadable member; extraction is incomplete.")
        with content, target.open("xb") as output:
            shutil.copyfileobj(content, output)
        target.chmod(0o400)
        if target.stat().st_size != member.size:
            raise SystemExit("Member size mismatch; extraction is incomplete.")
print("Extracted to", destination)
PYEXTRACT
python3 ./tools/dreem_evidence_manifest.py \
  ./private/evidence/extracted-record \
  --output ./private/evidence/extracted-record.manifest.json
```

If the tar has a top-level record directory, use that directory as the HDF5 input. A failed extraction leaves incomplete derived output; a retry needs a new destination.

The raw scanner can find further gzip signatures with tar headers for `eeg.data` or `microphone_processing.data`. It validates headers, distinguishes complete streams from truncated prefixes, deduplicates prefixes, and optionally writes recovered bytes. Per-candidate input/output limits and stop reasons appear in `--help` and the report; it scans contiguous data rather than reconstructing fragmented files:

```bash
python3 ./tools/dreem_gzip_tar_scan.py \
  ./private/evidence/mmcblk1p10.source.img \
  --output ./private/evidence/gzip-tar-scan.json \
  --fragments-dir ./private/evidence/gzip-tar-fragments
```

Fragmented or partially overwritten streams may not reach a valid gzip EOF by simple contiguous carving. For each candidate, preserve:

- the exact compressed/decompressed prefixes accepted by the tool, plus any further fragments separately recovered;
- every complete tar member before corruption;
- partial first members with expected and available sizes;
- EEG bytes truncated only to a separate 16-byte sample-frame boundary for analysis; and
- offsets, timestamps, hashes, and validation errors.

Deduplicate candidates by content hash and recording metadata, retaining their complete/partial classification.

## 9. Native stream layout and HDF5 conversion

The recovered recording path on the analyzed firmware stored native streams, not a ready official `.h5` export. The historical cloud export was server-generated. This workflow reconstructs a new HDF5 recovery container from native bytes; it does not recover or reproduce the former official export schema.

For each intact recovered record, validate and record:

- `eeg.data`: little-endian float32, four channels, 250 Hz, with the observed row count;
- `accelerometer.data`: little-endian float32, three axes, 50 Hz, with the observed row count;
- `pulse.data`: little-endian int32, two channels, 50 Hz, with the observed row count;
- `channels_order.info`: `F7-O1`, `F8-O2`, `Fpz-F8`, `F8-F7`;
- `meta.data`, analytics/algo outputs, processed streams, hardware/version data, and an empty WAV header.

The converter takes one flat directory containing a record's `.data` and `.info` files. It rejects subdirectories, symlinks, misaligned streams, and output paths inside the source directory. Sampling rates, scalar types, channel defaults, and `meta.data` epoch offsets come from this firmware's observed layout; physical-unit calibration is not established.

Use the included converter:

```bash
python3 ./tools/dreem_native_record_to_h5.py \
  '<RECOVERED_RECORD_DIRECTORY>' \
  ./private/evidence/recovered_session.recovery.h5

h5ls -r ./private/evidence/recovered_session.recovery.h5
python3 -m unittest -v ./tests/test_dreem_native_record_to_h5.py
```

The `dreem-native-recovery-h5` format contains decoded signal matrices and embeds every source file byte-for-byte under `/native_files`, with SHA-256 attributes and a JSON manifest. Uncalibrated units are labeled `native_device_units`.

The converter re-reads every dataset under `/native_files`, verifies its size and SHA-256 against the HDF5 hash attribute and the source manifest held during conversion, and requires the embedded-file count to equal the source-file count. It writes those verification results to an adjacent JSON manifest along with the generated HDF5 byte count, SHA-256, decoded signal shapes, and every source-file hash. Record those per-record values.

## 10. Evidence verification

Generate `evidence-file-manifest.json` for each evidence set. Verify a file with:

```bash
sha256sum '<FILE>'
```

Generate and verify the complete evidence-tree manifest with the bundled tool. The manifest stores only relative paths:

```bash
python3 ./tools/dreem_evidence_manifest.py \
  ./private/evidence \
  --output ./private/evidence/evidence-file-manifest.json

python3 ./tools/dreem_evidence_manifest.py \
  ./private/evidence \
  --verify ./private/evidence/evidence-file-manifest.json
```

The original recovery also used `partition-hashes.json`, `hardware-area-acquisition.json`, `logical-filesystem-archives.json`, and a runtime inventory. Create those per-run records separately. A data-recovery set includes the p10 hash, acquisition record, ext4 outputs, gzip triage, fragment manifests, extracted-record manifest, HDF5 manifest, and HDF5 validation.

Manifest verification checks the recorded file hashes. For filesystem inspection, a working-copy mount with `ro,noload` avoids journal replay where supported.

## 11. What did not work

The following attempts were useful diagnostically but were not the successful route:

- TLS 1.3 packet capture alone showed S3 transfers but could not reveal HTTPS paths or recover a completed object afterward.
- Classic TLS interception failed because no custom root CA could be installed on the headset.
- Caddy with a public certificate works only when D902 intentionally points the headset at the certificate's hostname; Caddy does not magically produce a valid certificate for the vendor hostname.
- A local IP or plain HTTP URL was rejected or unsuitable.
- D706 with an eight-byte mobile-version payload did not trigger firmware installation; D707 with a four-byte `1` was correct.
- Leaving the BLE helper connected caused the firmware manager to log that the upgrade process was busy and skip `latest/`.
- Sending D707 before the replacement image was fully downloaded installed the old cached stock image.
- Vendor Dropbear on ports 22/2222 accepted TCP but stalled before the SSH banner.
- SSH password guessing was stopped and was not used to gain access.
- Generic ext4 undelete missed the deleted recording; targeted inode recovery and raw carving were required.
- RPMB could not be dumped with a normal block read.

## Included implementation files

The repository contains the guide and the maintained scripts/source it invokes:

```text
./requirements.txt
./tools/provision_rythm_device_session.py
./tools/dreem_firmware_authorize_ssh.py
./tools/dreem_recovery_access.py
./tools/open_dreem_shell.sh
./tools/dreem_native_record_to_h5.py
./tools/dreem_ext4_record_scan.py
./tools/dreem_gzip_tar_scan.py
./tools/dreem_evidence_manifest.py
./tests/test_dreem_firmware_authorize_ssh.py
./tests/test_dreem_native_record_to_h5.py
./tests/test_dreem_ext4_record_scan.py
./tests/test_dreem_gzip_tar_scan.py
./tests/test_dreem_evidence_manifest.py
./tests/test_linux_helpers.py
./experiments/backend/capture_firmware_proxy.py
./experiments/backend/recovery_download_watch.py
./apps/android/dreem-ble-helper/
./deployment/Caddyfile.recovery.example
./deployment/recovery.env.example
./deployment/install_systemd_services.sh
```

The ignored `./private/` tree holds per-run credentials, keys, firmware, captures, and acquired data.
