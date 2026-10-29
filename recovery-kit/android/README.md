# Dreem BLE helper for the recovery kit

This source was adapted from the Dreem BLE helper working tree on 2026-10-29 (base commit `164dc0e699bcb3ae0b3c659960ec505e4a122614`). That tree had a correction to the firmware command: D703 uses a four-byte little-endian value `1`; D706 remains a separate mobile-version command.

The kit keeps the existing BLE connection and GATT implementation. Launching the Activity without a valid six-octet BLE address and explicit `mode` only shows an inert message. Supported modes are:

| Mode | BLE operations |
| --- | --- |
| `status` | Read battery, health, recording, firmware version, and Wi-Fi status. No characteristic writes. |
| `server` | Write D902 server URLs; read D904 password-required flag. No user ID, time, password, or mobile-version write. |
| `wifi` | Write encrypted D102 Wi-Fi configuration, then release the BLE connection. |
| `firmware` | Read D701 and D705 versions, write D703 value `1`, then release the BLE connection. Requires exact `firmwareAuthorization` intent extra. |

Use [`../tools/ble.py`](../tools/ble.py) to launch these modes. The host wrapper checks local firmware bytes and SHA-256 against the server configuration, requires a prior matching transfer/ACK/disarm event run, a distinct fresh arm lease and active watcher, and a typed authorization phrase before D703. Immediately after the phrase, it atomically marks the evidence file `.consumed` before contacting ADB. A failed ADB launch leaves that evidence consumed because the trigger outcome may be uncertain. Re-exporting evidence does not justify repeating D703. A `downloaded_acknowledged` event means the production API returned a successful reply to the proxy; receipt of that reply by the headset is inferred. This kit does not establish that a first install works on an unmodified Dreem 2. After D703, inspect the helper log for `writeResult startFirmwareUpdate status=0` and confirm the server watcher records the subsequent transfer. The wrapper's `Started` message means only that Android accepted the Activity launch. If the outcome is uncertain, inspect the evidence and headset state before considering another trigger.

## Phone preparation

Install the signed APK on an Android phone using ADB or Android's package installer. This task built the APK but did **not** install or run it on any phone. If pairing is needed, perform it manually in Android Bluetooth settings and follow the phone's prompt. The helper never removes a bond, injects a default PIN, or automatically confirms pairing. A rooted Android setup worked in the original investigation; modern stock phones and their Bluetooth permission flows have not been validated. Grant Nearby Devices and Location permissions when Android requests them. The Activity log is in the app's external files directory as `dreem_ble_helper.log`. Wi-Fi passwords and sensitive Wi-Fi characteristic values are not printed in that log, but the password is conveyed to the app as an ADB intent extra and may be visible to sufficiently privileged local observers during launch.

## Build

The build requires `aapt`, JDK `javac` and `keytool`, `d8`, `zipalign`, `apksigner`, Python 3, and the Android 23 platform jar. It accepts `ANDROID_JAR` and requires `DREEM_KEYSTORE` outside this source tree. The keystore is a debug signing key and must remain private. From a Linux shell:

```sh
cd android
export DREEM_KEYSTORE="$HOME/dreem-ota-kit-build/keys/dreem-kit-debug.keystore"
./build.sh
mkdir -p dist
cp build/dreem-ble-helper.apk dist/dreem-ble-helper.apk
```

For this deliverable the build ran on a Linux host with an Android 23 platform jar. The tools reported `aapt v0.2-10229193`, `javac 21.0.12.1`, `d8 8.2.2-dev`, and `apksigner 0.9`. The build produced the copied [`dist/dreem-ble-helper.apk`](dist/dreem-ble-helper.apk). Verify with:

```sh
zipalign -c 4 dist/dreem-ble-helper.apk
apksigner verify --print-certs dist/dreem-ble-helper.apk
sha256sum dist/dreem-ble-helper.apk
```

APK SHA-256: `b4fc07d6639bb29f4799aa0434547e147c30e855a8f9d8f444c8a9757fad66d8`

Signer certificate SHA-256: `5b9983709f4523cf9db52bcf03ea091079bd6b31fb691aa5c8d4349e98391f23`

The APK is a packaged deliverable and is intentionally ignored by Git; the source and build instructions are tracked. Rebuilding with a new signing key changes the APK hash and certificate fingerprint.
