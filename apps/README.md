# Android BLE helper

[`android/dreem-ble-helper`](android/dreem-ble-helper) is the current source-only
Android helper used to configure Dreem BLE commands, wake Wi-Fi, set the
recovery API URL, and request a firmware update. Read the [full guide](../REPLICATION_GUIDE.md)
before using write operations.

Build on Linux with Bash, Python 3, JDK 9 or newer providing `javac` and `keytool`, Android
platform 23 or newer, and `aapt`, `d8`, `zipalign`, and `apksigner` on `PATH`:

```sh
bash apps/android/dreem-ble-helper/build.sh
adb install -r apps/android/dreem-ble-helper/build/dreem-ble-helper.apk
```

The default SDK is `/usr/lib/android-sdk`, with platform `android-23`. Override
`ANDROID_SDK_ROOT` and `ANDROID_PLATFORM`, or supply `ANDROID_JAR`, for another
installation. The build creates a local debug signing key and verifies the APK
signature. Neither the APK nor signing key belongs in source control.

The package is `com.codex.dreemble`, activity
`com.codex.dreemble/.MainActivity`. Operational examples and the sequence of
required Intent options are in the guide. The Linux Wi-Fi wake wrapper reads
saved Wi-Fi configuration from a rooted ADB-connected phone; the app's ordinary
BLE operations do not themselves require root. Grant the Bluetooth/location
permissions requested by Android.

`readOnly=true` suppresses characteristic writes. To request only the firmware
trigger, use `firmwareOnly=true`, `triggerFirmwareUpdate=true`, and
`readOnly=false` as shown in the guide; this mode does not rewrite user, server,
password, or Wi-Fi settings.

Logs are stored at
`/sdcard/Android/data/com.codex.dreemble/files/dreem_ble_helper.log`.
They can identify the headset and contain operational details. Keep phone
diagnostics and captures private even when credential payloads are redacted.
