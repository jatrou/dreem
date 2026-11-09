# Dreem 2 owner-authorized firmware recovery and data acquisition

## Scope and result

This guide documents the successful end-to-end procedure reported in the supplied owner-operated Dreem 2 recovery notes. The public scripts have offline tests; publication does not represent a fresh hardware replication or a live check of the retired backend. Treat the hardware results below as the recorded result of that recovery, and reproduce each verification on your own device. It covers firmware acquisition, creation and installation of a minimally modified recovery image, root access, physical eMMC acquisition, deleted-record recovery, and conversion of the native streams to a lossless HDF5 recovery container.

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

The registration endpoint was useful for reconstructing the abandoned account/device flow, but it was not the vulnerability that produced root access. The decisive conditions observed on that device were the writable BLE server configuration and the OTA path accepting the repacked firmware bundle. No signature enforcement was identified in the analyzed updater path; this does not establish the absence of every hardware security feature on other firmware or board revisions.

### Repository conventions

Use a Linux host and a checkout of this repository. Run host commands from the repository root in Bash unless a block explicitly says it runs inside the headset shell:

```bash
git clone https://github.com/jatrou/dreem.git
cd dreem
```

Replace every `<PLACEHOLDER>` before running a command; the brackets are explanatory notation. Do not paste secrets into shell history or publish the populated configuration. Keep an unmodified production firmware copy before building anything.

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

These sizes were observed on the recovered device. Confirm `/proc/partitions` and the partition table on your own headset before using the fixed-size commands below; do not assume every Dreem revision has this geometry. The acquisition hashes are intentionally per-device placeholders: generate them from the acquired files, preserve them in the evidence manifest, and use those generated values for every later integrity check.

The ordinary block read of `/dev/mmcblk1rpmb` returned zero bytes. RPMB uses the MMC RPMB request/authentication protocol rather than ordinary sequential block reads. A zero-byte result from `dd` is not an RPMB acquisition and is not proof that the region is empty.

## 1. Required equipment and isolation

The successful setup used:

- an owner-operated Dreem 2;
- a rooted Android phone for BLE/GATT control;
- a Linux host for Caddy, the reverse proxy, capture tooling, and evidence storage;
- a real DNS hostname under an operator-controlled domain;
- a publicly trusted TLS certificate obtained by Caddy;
- a router/firewall capable of exact source/destination rules; and
- at least 15 GB of trusted evidence storage.

Do not expose SSH on the analysis host to the Internet. Forward only TCP/443 to Caddy. Internally, allow only the analysis host to reach the headset's recovery ports. The recorded setup allowed the exact analysis-host address to the exact headset address on TCP 22, 2222, 2223, and 2224, with established return traffic. The final persistent build only needs TCP/2224 for its raw shell; 22/2222 were SSH diagnostics and 2223 belongs to the earlier one-shot build. Open only the ports you actually use. A router rule cannot isolate peers that communicate directly on the same bridged LAN: place the headset behind a firewall or enforce equivalent switch/AP isolation, then verify an unapproved peer cannot connect.

Ports 2223 and 2224 are unauthenticated, unencrypted root shells and must never be broadly reachable. The firmware script does not install firewall rules itself. Its public SSH key does not protect these raw TCP listeners.

Keep the headset powered and idle, avoid recording or resetting it during acquisition, and preserve its original configuration privately. Flashing changes storage before imaging, so this is a recovery workflow rather than a write-free forensic acquisition. The public repository contains neither vendor firmware nor owner credentials.

## 2. Reconstruct the backend identity and firmware protocol

### Optional consumer registration

During testing, the retired consumer registration endpoint accepted an account without requiring email verification. That behavior may change. Use a throwaway address and a unique password that is not reused anywhere else.

Create `./private/registration.json` with a local editor so the password does not enter shell history or command arguments:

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

A successful registration creates only a consumer account. It does not automatically associate a headset, reveal firmware, create the headset's device credentials, or provide root access. The registration response is usable by the next step only if the resulting owner-authorized account session contains `token.body.token` and `token.body.user_id`. Store that session as `./private/account.json`, mode `0600`, and validate its required fields without printing them:

```bash
chmod 600 ./private/account.json
jq -e '.token.body.token and .token.body.user_id' \
  ./private/account.json >/dev/null
```

The repository does not synthesize an owner account token. Keep the raw registration response private; the nested `token.body` wrapper is the provisioning helper's input convention, not a promise about the server's response format. If the retired registration endpoint no longer returns a compatible authenticated session, obtain `./private/account.json` through an authorized account login or supply an existing authorized session in that shape.

Skip registration and provisioning if you already have working, authorized device credentials. The Linux helper `./tools/provision_rythm_device_session.py` implements the separate companion-app flow for allotting an owned headset and rotating its backend device password. This is a real account/device change, not a read-only probe; repeated runs can rotate it again. It writes the rotated password and device token to a mode-`0600` output file:

```bash
python3 ./tools/provision_rythm_device_session.py \
  --account-secret ./private/account.json \
  --output-secret ./private/device-session.json \
  --headset-mac '<OWNED_HEADSET_MAC>' \
  --headset-id '<OWNED_HEADSET_UUID>' \
  >./private/provisioning-summary.json
```

The helper does **not** write the rotated password to the headset. If you run it, apply the matching D905 write described in Section 5 before attempting a headset server sync. Do not rotate an already-working session merely to follow the examples. Headset UUID, backend MAC identity, and BLE advertising address are different fields; obtain them from your own authorized app/device records and do not guess one from another.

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

The `download/` response contains a short-lived AWS-presigned URL. Download it immediately without printing its query string. If you already have credentials, create `./private/device-session.json` with the minimal structure below using a local editor; the provisioning helper's larger output uses the same fields:

```json
{
  "headset": {"mac": "<DEVICE_BASIC_AUTH_USERNAME>", "id": "<HEADBAND_UUID>"},
  "device_password": "<DEVICE_PASSWORD>"
}
```

Keep it mode `0600`. This Python example keeps Basic/Bearer credentials and the signed URL out of command arguments and terminal output. It writes the download to a temporary file and verifies the known production hash before promoting it:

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

This route depends on the vendor service still accepting the owner's device credentials and serving the image. If it no longer does, an authorized, separately preserved firmware copy matching the expected hash is required; the public kit cannot recreate the vendor backend or firmware.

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

The version `4.7.17+PRODUCTION` is a local recovery version label used by this procedure, not a claim that the vendor released a new production version. The tool preserves the kernel and device tree hashes and verifies the embedded key, init script, version fields, archive ownership, and modes. Omit `--force` for the first build; preserve the earlier bundle and manifest before intentionally overwriting either.

Run the tests and independently enumerate the archive:

```bash
python3 -m unittest -v ./tests/test_dreem_firmware_authorize_ssh.py
bzip2 --test ./private/firmware/modified/firmware_FEMTO_4.7.17_production_persistent-recovery-shell.tar.bz2
tar -tjf ./private/firmware/modified/firmware_FEMTO_4.7.17_production_persistent-recovery-shell.tar.bz2
stat -c '%s bytes' ./private/firmware/modified/firmware_FEMTO_4.7.17_production_persistent-recovery-shell.tar.bz2
sha256sum ./private/firmware/modified/firmware_FEMTO_4.7.17_production_persistent-recovery-shell.tar.bz2
```

The updater was found to unpack the outer tar, write the inactive kernel/rootfs slot, set a candidate distribution, and reboot. No firmware signature or firmware hash enforcement was found on this analyzed path. Check the resulting build manifest yourself; unit tests use synthetic firmware and cannot prove a real headset will accept an image.

Intermediate key-only, late-Dropbear, and one-shot shell builds were tested first. The final 4.7.17 image uses a boot-time loop around BusyBox `nc` because Dropbear 2019.78 accepted TCP but stalled before emitting an SSH identification banner in the recorded run. RSA authorization was added, but a working SSH login was not demonstrated; expect to use the isolated raw shell.

## 4. Deploy a trusted HTTPS endpoint safely

Create an A record for a hostname you control and point it at the public address of your recovery endpoint. If you publish an AAAA record, its IPv6 route must also reach that endpoint; otherwise omit it. Forward only TCP/443 to Caddy. The supplied configuration disables HTTP-01 and uses ACME TLS-ALPN-01 on TCP/443. The recovery notes report that the resulting certificate chain was trusted by the headset's CA store; verify this with your own firmware and current certificate chain. In this setup, no custom CA is installed and no vendor hostname is impersonated.

This distinction matters: the headset is deliberately configured to contact the new hostname, so the certificate's subject matches the requested hostname. Caddy is not decrypting traffic addressed to `api.rythm.co`.

The sanitized `./deployment/Caddyfile.recovery.example` captures the configuration pattern from the successful recovery without retaining site-specific hostnames or addresses. Copy it, replace every angle-bracketed placeholder, validate it, and add its dedicated host block to your Caddy configuration. The sample has a global options block, so merge it with an existing global block rather than adding a second one. For a dedicated Caddy host only, the following installs the whole file; back up an existing configuration first:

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

The important properties are:

- a single named virtual host;
- a publicly trusted certificate;
- exact, non-indexed firmware paths;
- source-IP restrictions;
- request-size and unsafe-method limits;
- reverse proxying only to a loopback listener; and
- access logs written mode `0600`.

The Caddy `remote_ip` allowlist sees the direct TCP peer. With NAT hairpinning this may be the router/public NAT address rather than the headset; allowing a shared NAT address also allows other clients behind that NAT. Enforce isolation at the network layer and use the exact observed source address in the watcher. Do not substitute a broad subnet.

Place only the verified final bundle at the exact non-guessable path configured in Caddy, and verify the installed copy:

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

The installer starts and enables the disarmed proxy. The foreground equivalent below is an alternative, not a second process to run while the service already owns port 18080. Its captures and any full mitmproxy flow files contain credentials, URLs, and device metadata; they belong only in `private/`:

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

The watcher at `./experiments/backend/recovery_download_watch.py` observes the exact full firmware response, atomically changes `DREEM_RECOVERY_ARMED` back to `0`, and restarts the proxy so later requests use the disarmed configuration. This is a one-shot serving guard, not proof of a headset-side hash check or successful installation. Its trigger is a Caddy log entry with the exact source IP, URI, GET method, status 200, and byte count. It does not accept partial HTTP 206 responses.

While disarmed, validate the served firmware hash and that Caddy creates its access log. Keep BLE disconnected and the headset out of a sync cycle until the watcher is ready. Then change only `DREEM_RECOVERY_ARMED` to `1` in `private/recovery.env` and start the sequence. The watcher is a long-running `Type=oneshot` service: use `--no-block`, or `systemctl start` will wait for its completion and prevent you from reaching the BLE steps:

```bash
sudo systemctl restart dreem-firmware-proxy.service
sudo systemctl start --no-block dreem-recovery-watch.service
sudo systemctl status --no-pager \
  dreem-firmware-proxy.service dreem-recovery-watch.service
sudo tail -n 1 ./private/recovery-download-watch.jsonl
```

Require a fresh `watch_started` event before starting the headset sync, and confirm the watcher is still running. Avoid diagnostic downloads while armed: a GET from an allowed shared NAT address can satisfy its match. Preserve the event log privately. The public watcher also disarms on its default two-hour deadline, logs `watch_timeout_disarmed`, and returns exit code 2. Interrupted processes, other errors, or access-log rotation can still prevent the expected result; monitor them rather than assuming the guard is infallible; the cleanup procedure below describes explicit disarming.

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

The `?.rythm.co` suffix satisfied the production-style URL validator observed on this headset while libcurl connected to the operator hostname before the query marker. The proxy restores the intended API path. If a device accepts the operator hostname directly, do not add the compatibility suffix. Keep authentication pointed at production; only the API URL needs redirection.

Build and install the included Android helper from the repository root:

```bash
./apps/android/dreem-ble-helper/build.sh
adb install -r ./apps/android/dreem-ble-helper/build/dreem-ble-helper.apk
```

Give the helper Bluetooth/Nearby Devices and location permissions in Android. Never launch the helper without explicit options: its default mode writes several characteristics. Use the rooted phone's ADB serial when more than one device is attached:

```bash
export ANDROID_SERIAL='<ADB_SERIAL>'
export HEADSET_MAC='<OWNED_HEADSET_BLE_MAC>'
export RECOVERY_HOST='<RECOVERY_HOST>'
```

Define these shell helpers once for the following BLE examples. Each launch must start with a fresh log, and each successful configuration write must have a `writeResult ... status=0` callback. `write ... ok=true` means only that Android accepted a queued request. Save the diagnostic log privately and release BLE on success **or** timeout:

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

If Section 2 rotated the backend password, first synchronize **that same saved password** to D905. Skip this entire block for an already-working device session. The Python command reads the protected JSON and feeds its launch script to ADB stdin, keeping the password out of host arguments and output. The password necessarily reaches the trusted Android process/Intent state:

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

Do not proceed on a failed callback. D904 returning `00 00 00 00` after a successful D905 write was the reported password-status confirmation. The `serverPasswordOnly` mode itself changes only D905. If the account association/user ID also needs repair, restore D901 through the authorized app's provisioning flow; rotating a password alone does not establish that state. The recovery redirect below deliberately preserves the existing D901 value.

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

If the headset needs a D102 Wi-Fi write to begin the server sync, the Linux access helper reads the saved passphrase from the rooted phone without intentionally printing it or writing a credential file. Keep the phone and diagnostic logs private:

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

Use the maintained helper's dedicated `firmwareOnly` mode below. It queues firmware-version reads and the explicitly requested D707 write without changing D901, D902, D905, device time, or Wi-Fi settings. `readOnly=false` is intentional because triggering installation is a write. Wait for the D707 callback rather than assuming the launch itself sent it:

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

Before triggering, verify continuous power, Caddy/proxy health, the served SHA-256, and the one-shot disarm watcher. Do not infer success merely from `latest/`; require the exact complete firmware GET and `downloaded/` acknowledgement.

## 6. Establish root access

After the successful candidate-slot boot, the custom rootfs reported `4.7.17+PRODUCTION`. The vendor Dropbear listener still did not complete the SSH banner exchange, but the boot script created the persistent UID-0 BusyBox root shell on TCP/2224 automatically. This is a raw TCP shell, not the SSH protocol, and it has no authentication. Keep the LAN-only firewall restriction from Section 1 in place.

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

The wrapper runs `./tools/dreem_recovery_access.py`. If port 2224 is already reachable, it uses that connection directly. Otherwise it uses the USB-connected rooted Android phone and installed BLE helper to read the WLAN passphrase from Android's root-only `WifiConfigStore.xml`, queue the encrypted D102 write, release GATT, wait for Wi-Fi, and open the shell. The Linux wrapper does not intentionally print the passphrase or write a credential file. It passes the launch script through ADB stdin, then the Android helper makes the Wi-Fi write. Android process/Intent state and diagnostic logs remain private material. The public helper redacts known credential payloads, but logs can still contain BLE addresses and record/device identifiers; do not publish raw logs. `DREEM_HEADSET_IP`, `DREEM_HEADSET_ADDRESS`, `DREEM_WIFI_SSID`, and `DREEM_PHONE_MODEL` may be exported instead of repeating their matching options.

When headset Wi-Fi is already active, manual access is also possible:

```bash
nc '<HEADSET_IP>' 2224
```

Do not probe port 2224 and then immediately reconnect: a connect-only probe consumes one listener instance. The access utility therefore reuses a successful connection instead of probing and reconnecting. Wait about two seconds between sessions. The wrapper's optional `--command` mode is for short diagnostics: it stops reading after three seconds of idle time and does not propagate the remote command's exit status. Do not use its host exit status as transfer or acquisition proof.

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

Require its GATT status `0`. Restoring D902 restores a URL configuration; it does not prove a retired cloud service will work. Remove the recovery virtual host/firmware serving rule from Caddy, validate the remaining configuration, reload Caddy, and remove only the recovery-created public forwarding rules and DNS record. Preserve unrelated sites, routing, and the isolated LAN rules for local access. Removing only the proxy does not remove Caddy's direct firmware-file route.

### Disabling the device's persistent shell

Public-endpoint cleanup leaves the modified firmware and TCP/2224 shell installed. The injected init script's `stop` branch is a **no-op**: running `/etc/init.d/S99dropbear-recovery stop` does not stop its loop. Firewall isolation remains necessary while it is present.

After evidence acquisition, if you intend to retire recovery access, the narrow file-level action is to disable that exact startup script on the active rootfs, preserve its original bytes privately, and reboot. First inspect `/proc/mounts` to establish whether that rootfs is writable; this repository does not provide a tested universal remount/slot-switch procedure. On a rootfs confirmed writable, `chmod a-x /etc/init.d/S99dropbear-recovery` prevents the normal executable-init-script startup on a later boot, but does not kill an already-running listener. Verify after reboot from the analysis host that TCP/2224 and the added TCP/2222 no longer listen. Check this against the device's actual init behavior before treating it as complete removal.

A complete return to stock would also remove the injected authorized key and restore the firmware/version files in the relevant slot. Automated stock reinstallation, downgrade acceptance, and recovery from an unbootable candidate were not established by the supplied public kit. Do not assume restoring the API URL, calling the script's no-op `stop`, or changing a version string performs that rollback. Preserve the stock image and all evidence before any device-side removal work.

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

Exit the headset shell and run the following Bash commands on the **Linux analysis host** from the repository root. The observed full block device is exactly 3,616 MiB. Acquire it over the recovery socket in independently retried 32 MiB chunks. This Linux loop accepts only full-length chunk responses before appending them. It does not make the mounted live storage an atomic snapshot: background writes can produce a mixed-time image. Record that limitation with the acquisition times, minimize activity, and do not present repeated reads of a changing filesystem as identical evidence:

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

The script above is for the observed 3,616 MiB device only, uses finite retries, and deliberately refuses to overwrite an existing partial or final image. A failed partial file is not a complete image; preserve it and investigate connectivity/storage before planning a new run. Require exactly 33,554,432 bytes before appending a normal chunk. The final total must be exactly 3,791,650,816 bytes. Keep the output mode `0600` while acquiring, atomically rename it when complete, change it to `0400`, and calculate SHA-256. TCP supplies transport error detection, and the length check catches short reads or added text that changes the size. Length alone cannot detect same-length corruption or prove snapshot consistency. The SHA-256 identifies the received artifact; without a stable independent source hash it does not prove a bit-for-bit match to a single instant on the live device.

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

An optional ordinary-read attempt documents this limitation; it is not a supported RPMB dump. Record both stderr and the received byte count, and label an empty result as a failed acquisition:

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

Create supplemental logical archives, allowing the recovery listener to restart between connections. They are also live, non-atomic captures and can include account/device credentials. The explicit rootfs list intentionally avoids `/proc`, `/sys`, and `/dev`; confirm the paths on your device, and inspect any tar errors rather than treating this as a full block-image substitute:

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

Validate each received gzip/tar, record its member count and member list (for example, `tar -tzf ARCHIVE >PRIVATE_MEMBER_LIST`), and calculate its SHA-256. A valid gzip footer alone does not prove a complete filesystem capture. Counts vary with device state; save the observed values in the evidence manifest instead of comparing them with another device's results.

## 8. Recover deleted recordings after a factory reset

If the live `/data/record` tree is empty after a factory reset, deleted recordings may still be recoverable because the reset can remove directory/inode references without immediately erasing every former data block.

The reset/recovery result is device- and overwrite-dependent. A reset does not guarantee recoverability, and new recordings, OTA updates, TRIM/discard, or repeated writes can destroy remnants. Stop ordinary device use once recovery is the objective.

Always work from a copy of the partition image. Extract p10 from the acquired full image using the observed sector layout, verify the exact partition size, keep this source image mode `0400`, and never modify it. Make and hash a working copy, then clear only the ext4 `needs_recovery` flag on that copy so recovery tools can parse it; do not replay the journal against the source evidence:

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

Clearing this flag does not repair the filesystem or replay its journal; it changes a copied superblock so a recovery tool can attempt parsing. Keep that modification in the acquisition notes.

Start with a broad recovery into a new output directory. If it recovers logs or configuration but not the recording, scan raw directory blocks for Dreem filenames and preserve the discovered filename-to-inode map. Treat scan results as candidate directory entries, not proof that an inode still contains the named recording. Inspect the map and try the candidate `record.tar.gzip` inode(s) separately. Use a discovered candidate for targeted recovery:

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

Extract into a new empty directory only after verifying every member path is relative and contains no `..` component. Reject symlinks, hard links, and special files as well as duplicate paths; a path-name check alone is insufficient. The flat native record archives used here should contain regular files. Hash every extracted file and keep the archive unchanged.

This extraction example validates the complete member list before writing, creates a fresh destination, and copies regular-file contents without restoring archive ownership or modes:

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

If the tar contains a top-level record directory, use that directory (not `extracted-record` itself) as the HDF5 converter's input. If extraction fails, retain the archive and clearly label/remove only the incomplete derived output before retrying.

A broader raw scan may find additional gzip signatures whose decompressed data starts with a tar header for `eeg.data` or `microphone_processing.data`. Run the bundled read-only triage tool against the source image; it records candidate signatures, distinguishes complete gzip streams from accepted truncated prefixes, validates tar headers, deduplicates decompressed prefixes, and optionally preserves recovered bytes. Default per-candidate input/output limits bound the scan; inspect `--help` and the recorded stop reason before interpreting an input/output limit as actual corruption. Contiguous scanning is triage, not an exhaustive fragmented-file reconstruction:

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

Deduplicate candidate recordings by content hash and recording metadata. Do not label truncated streams as complete recordings.

## 9. Native stream layout and HDF5 conversion

The recovered recording path on the analyzed firmware stored native streams, not a ready official `.h5` export. The historical cloud export was server-generated. This workflow reconstructs a new HDF5 recovery container from native bytes; it does not recover or reproduce the former official export schema.

For each intact recovered record, validate and record:

- `eeg.data`: little-endian float32, four channels, 250 Hz, with the observed row count;
- `accelerometer.data`: little-endian float32, three axes, 50 Hz, with the observed row count;
- `pulse.data`: little-endian int32, two channels, 50 Hz, with the observed row count;
- `channels_order.info`: `F7-O1`, `F8-O2`, `Fpz-F8`, `F8-F7`;
- `meta.data`, analytics/algo outputs, processed streams, hardware/version data, and an empty WAV header.

Keep each intact record in its own flat directory; select the directory directly containing the `.data` and `.info` files. Do not mix records or point the converter at a parent directory. The converter reads direct child files and rejects nested directories and symlinks. Put its output outside the source directory; this prevents a generated HDF5 file or manifest from being mixed into the native evidence. Its sampling rates, scalar types, channel defaults, and the `meta.data` epoch offsets are observations/assumptions for this firmware, not independently calibrated physical-unit measurements. It rejects misaligned decoded streams; keep partial fragments separately.

Use the included converter:

```bash
python3 ./tools/dreem_native_record_to_h5.py \
  '<RECOVERED_RECORD_DIRECTORY>' \
  ./private/evidence/recovered_session.recovery.h5

h5ls -r ./private/evidence/recovered_session.recovery.h5
python3 -m unittest -v ./tests/test_dreem_native_record_to_h5.py
```

The result is deliberately named `dreem-native-recovery-h5`; it is not falsely claimed to match the retired Dreem cloud schema. It provides decoded signal matrices and embeds every direct child source file byte-for-byte under `/native_files`, with SHA-256 attributes and a JSON source manifest. Units that were not proven remain labeled `native_device_units`.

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

The original recovery notes also describe `partition-hashes.json`, `hardware-area-acquisition.json`, `logical-filesystem-archives.json`, and the runtime inventory. These are per-run records to create yourself; the public kit does not generate all of them automatically and does not ship another owner's evidence. For a data-recovery set, preserve the original p10 hash, acquisition record, ext4 recovery outputs, gzip triage, partial salvage manifests, extracted-record manifest, HDF5 manifest, and HDF5 validation.

Do not run filesystem repair tools against the original images. Mount only copies and use read-only/noload options where supported. Evidence manifests prove that files have not changed relative to the recorded hashes; they do not establish acquisition completeness, ownership, or a single consistent device snapshot. Raw images, logical archives, and reconstructed HDF5 files can retain account identifiers, credentials, and recording metadata even when the public repository is sanitized. Keep the complete evidence tree private.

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

The populated `./private/` tree is deliberately excluded because it contains device credentials, private keys, modified firmware, traffic captures, and owner data. Preserve it separately with mode `0700` directories and mode `0600` credential/capture files; make source evidence read-only after acquisition.
