# Prior attempts and what changed

The successful route is documented in the [replication guide](../REPLICATION_GUIDE.md): acquire production firmware, redirect the API through D902 to a trusted HTTPS endpoint, install a modified bundle through the normal updater, then acquire storage through the resulting root recovery shell. The following observations explain earlier dead ends and prevent them from being mistaken for current requirements.

## BLE, app, and backend investigations

| Attempt | Observed result | Current interpretation |
| --- | --- | --- |
| BLE D401/D402 and Classic `601`/`602` report retrieval | Small ZIP containing `reporting_v2.data`. | A compact report is not the native recording. See the [BLE protocol notes](ble-protocol.md). |
| Broad readable-GATT inventory | Configuration, diagnostics, status, content, and live preview; no general storage interface. | Useful for device control, but not a direct overnight-record export. |
| Rooted-phone app storage and encrypted preference inspection | No raw recording or usable current account session in the examined app state. | This was a result for that captured state, not proof about all app versions or accounts. |
| Report/download endpoint guesses | No native recording object from the tested report/account state. | The later firmware-specific device-token and download flow supplied the production firmware. |
| D905 password changes | Cleared server-password-required state. | D905 is a backend device credential, not a route to a local root shell. |
| Local-IP, HTTP, and simple alternate-host D902 writes | Rejected or unsuitable in the tested configurations. | Superseded by the successful operator-hostname HTTPS route and the documented query-suffix compatibility workaround. |

The recovered recording contained native streams such as `eeg.data`; a ready-made `.h5` was not found on the headset. Searching only for HDF5 signatures would miss those native recordings. The maintained converter preserves native source bytes in a separately identified recovery HDF5 format.

## Firmware and network pitfalls

- Passive TLS capture revealed transfers but did not recover their encrypted URLs or bodies. Classic interception with a custom CA failed because that CA was not installed on the headset. D902 redirection to a hostname with a trusted certificate solved a different problem: the device intentionally contacted that hostname.
- D706 declared the mobile-app version. D707 was the installer trigger.
- Keeping the BLE helper connected prevented the firmware manager from checking `latest/`. Releasing GATT was necessary during the server-manager cycle.
- Triggering installation before the new download finished selected an old cached stock image. A complete, verified download must precede D707.
- Key-only and late-Dropbear builds did not yield a working SSH session. The tested Dropbear listeners accepted TCP but stalled before an SSH banner. The successful persistent root listener uses raw TCP and has no authentication; retain the exact host-to-headset firewall restriction described in the guide.
- Password guessing and account enumeration did not provide the successful access path. Those scripts are not part of the maintained procedure.

## UART, ROM downloader, and storage hardware

The board photographs and measured pad observations are retained in the [hardware notes](../hardware/README.md). They are not a verified wiring guide.

UART captures with a logic analyzer did not produce readable boot output. Some early tests lacked a shared ground and were weak evidence; later common-ground captures still showed silence, isolated transitions, or undecodable activity. No usable UART console or JTAG session was established.

The i.MX6ULL ROM downloader did appear as USB `15a2:0080` during earlier manual tests, and some register/fuse reads succeeded. Notes associated entry with manipulating TP10 during power-up, but the pad function and a reproducible entry procedure were not established. Automated charger/button timing did not reliably enter that mode.

Experimental U-Boot/SPL payloads based on development-board configurations did not produce a USB mass-storage device or usable console. A tool reporting a completed transfer was not evidence that the payload executed. Security enforcement, DRAM initialization, and console/USB configuration remained possible explanations; no single cause was proven. The ROM security-state observation also does not establish signature enforcement by the later userspace OTA updater.

No confirmed eMMC service pad group was mapped, and chip-off extraction was not performed. Physical disassembly, shorting pads, unsigned ROM payloads, and BGA removal are therefore not steps in the successful software procedure.

## Offline recovery limits

Generic ext4 undelete initially missed the deleted recording. Filename-to-inode discovery followed by targeted recovery, plus gzip/tar scanning for additional fragments, recovered useful native data. A gzip prefix can survive while later blocks are overwritten or fragmented; such output must remain labeled partial.

Ordinary block reads did not acquire the eMMC RPMB region. The guide distinguishes the acquired user/boot regions from that gap and records per-device sizes and hashes. Recovery from a factory-reset device depends on which old blocks survive; it is not guaranteed for every headset.

These are observations from the investigated hardware and firmware. They replace the earlier conclusion that physical SDP or chip-off was the only remaining route; they do not claim that the hardware alternatives can never work.
