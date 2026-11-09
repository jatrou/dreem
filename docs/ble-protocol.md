# Dreem 2 BLE protocol notes

These notes describe the tested Dreem 2 and the included [Android helper](../apps/android/dreem-ble-helper/src/com/codex/dreemble/MainActivity.java). They are an observed protocol map, not a complete specification for every firmware revision. Follow the [replication guide](../REPLICATION_GUIDE.md) for the complete firmware-recovery sequence.

## UUIDs and characteristic roles

The short form `D902` expands to `0000d902-0000-1000-8000-00805f9b34fb`. Discover services and characteristics by UUID on the connected device; numeric ATT handles are not portable.

| Characteristic | Observed role and limits |
| --- | --- |
| `D003` | Fragmented diagnostic text/JSON with hardware-status fields; not a recording export. |
| `D007`, `D008` | Advertised read/write properties, but passive reads returned status `2` without a payload in the tested state. |
| `D101` | Wi-Fi network list. |
| `D102` | Encrypted Wi-Fi configuration write; a read returns Wi-Fi status. |
| `D103` | Wi-Fi configuration read. |
| `D203`, `D204`, `D208` | Battery level, plugged state, and health/error bits. |
| `D301` | Live preview notifications. |
| `D302` | Recording command. The tested nap sequence used `3` to start and `0` to finalize. |
| `D304`, `D309` | Recording status and current-record identifier. |
| `D30A` | Nap configuration JSON written before starting a nap. |
| `D401`, `D402` | Latest compact report UUID and report bytes. |
| `D601` | Time write. The helper encodes a little-endian 32-bit Unix time followed by the UTF-8 timezone string. |
| `D701`, `D705` | Firmware version reads; the helper decodes three little-endian 32-bit version components. |
| `D702` | Mobile-app compatibility information. |
| `D704` | Firmware status notification. |
| `D706` | Mobile-app version declaration, not the firmware installation trigger. |
| `D707` | Firmware installation trigger. |
| `D708`, `D709` | Environment/version and hardware-version reads. |
| `D901` | User identifier write. UUID-shaped values were accepted in the recorded tests. |
| `D902` | Authentication/API server URL configuration. |
| `D903` | Headband MAC address read. |
| `D904`, `D905` | Server-password-required status and encrypted device-password write. |
| `D951`, `D952` | Pharma report data/UUID in app code; absent from the tested headset's GATT inventory. |

Historical value handles were `D905=0x003d`, `D902=0x0043`, `D901=0x0045`, `D402=0x0075`, `D401=0x0077`, `D309=0x0085`, and `D301=0x0095`, with its notification descriptor at `0x0096`. These are diagnostic reference values only.

## Server redirection: D902

The successful write is plain framed JSON:

```text
[uint32 little-endian UTF-8 JSON byte length][UTF-8 JSON]
```

There is no additional opcode, application encryption, or application fragment header. The JSON fields are `user_auth_url` and `user_api_url`:

```json
{
  "user_auth_url": "https://login.rythm.co",
  "user_api_url": "https://<YOUR_HOST>?.rythm.co/v1/dreem"
}
```

On the tested firmware, the query suffix satisfied the observed URL validator while the HTTPS connection went to the operator-controlled hostname. The controlled proxy restores the API path. If a firmware accepts that hostname directly, the suffix is unnecessary. Use a certificate trusted by the headset for the hostname it actually contacts; this does not require a certificate for a vendor domain.

Earlier local-IP, HTTP, and simple alternate-host writes were rejected. Those tests did **not** establish that all custom hosts were impossible: the trusted HTTPS route above subsequently worked. The [replication guide](../REPLICATION_GUIDE.md) contains the endpoint configuration, exact helper invocation, and required download verification.

## Wi-Fi and device credentials

The tested D102 write uses the app's encrypted, length-prefixed JSON format. Its fields include `SSID`, `password`, `security`, `hidden`, `known`, and `strength`. The helper implements the app's AES/CBC framing; D902 does not use this encryption layer. Use the guide's access wrapper instead of assembling credential-bearing packets manually.

Configuration writes worked with the headset awake and the charger off. Some writes while charging returned GATT status `0`, yet a subsequent D102 status read was `9` and the saved SSID was cleared. A working configuration returned Wi-Fi status `0`. Check device status after the write; an accepted GATT operation alone does not establish Wi-Fi connectivity. Charger activation after configuration was used to wake Wi-Fi/server sync.

D905 changes the device's server password; it is not an SSH password. In the recorded tests, a valid write cleared D904 to four zero bytes. Rewriting D905 alone neither produced root access nor exported native recordings. Preserve working credentials during server redirection; the guide explicitly skips unnecessary D901/D905 writes.

## Firmware download and installation

D706 carries two little-endian 32-bit integers in the helper: mobile version code and platform. D707 accepts the four-byte little-endian integer `1` (`01 00 00 00`) to begin installation.

The successful order was:

1. Configure D902 and, if needed, D102 to start server sync.
2. Disconnect the BLE client so the firmware manager can check for an update.
3. Verify the complete replacement firmware download and its `downloaded/` acknowledgement, then confirm the proxy override has disarmed.
4. Write D707 once and immediately disconnect BLE again.

An open GATT connection caused the firmware manager to skip the update check with `Upgrade process is currently busy due to ble service.` Triggering D707 before the replacement download completed installed the previously cached image. Neither a D707 write acknowledgement nor a `latest/` request proves that the intended firmware booted.

## Recording, compact reports, and live preview

For the tested nap, the sequence was D30A configuration, D302=`3`, then D302=`0` to stop and finalize. D302=`2` did not finalize that nap despite apparently successful status. These observations do not establish every command's behavior for full-night recording or other firmware.

D401/D402 returned a small ZIP containing `reporting_v2.data`; one fresh-nap report was 402 bytes. Bluetooth Classic/RFCOMM IDs `601`/`602` and the tested backend report route exposed the same compact report surface. That result did not contain native high-rate EEG streams or an HDF5 file.

For D402 and certain other long reads, the helper interprets the first four bytes as the total payload length, accumulates the remaining first-chunk bytes, and appends subsequent reads. Compare the collected length with the declared length before treating a saved payload as complete. The helper can save partial results when it encounters repeated chunks or a retry limit.

D301 notifications provided a useful live-preview smoke test. One capture contained 484 notifications and 13,552 bytes in approximately 20 seconds. Four little-endian float values were explored per packet, but the helper tries both byte offsets `0` and `7`; this is not a validated complete packet schema or a proven channel/unit mapping. The preview is separate from the native stored recording described in the guide.

The readable GATT inventory did not expose a general file browser, raw stored-record download, or eMMC interface. Root access ultimately made the native files available through storage acquisition. Their conversion produces this project's recovery HDF5 container, not a reconstructed vendor cloud-export schema.

Keep BLE logs and saved payloads private: status reads can include identifiers, network configuration, and recording data even when a command is read-only.
