# What is verified, and what is not

As of October 29, 2026.

| Item | Evidence and limit |
| --- | --- |
| Included vendor archive | Exact retained 25,636,230-byte 4.7.11 download; SHA-256, outer bzip2 and inner gzip integrity checked; all regular rootfs entries read. |
| Historical OTA route | A lab headset downloaded a modified image through Caddy/mitmproxy and installed it through its normal A/B update path. This was not a test of the reusable kit on a factory-reset headset. |
| Firmware command | Corrected helper source and retained successful 4.7.18 installation log identify D703, value 1. D707 is quick-sound/content. |
| Historical 4.7.18 result | Retained logs record complete downloads/acknowledgments, GATT status 0, new version/boot ID/root slot, and three later cold boots. The image was derived from stock 4.7.11. |
| Historical first root installation | A later record proves a running 4.7.17 root installation. The retained initial records do not establish its exact trigger or a pre-root on-device cache-hash check. |
| Reusable helper | Built and APK signature checked; tests cover explicit targeting, safe defaults, D703 mapping and operator evidence gates. Not installed/tested on a new phone or headset during packaging. |
| Reusable server | Tests exercise target routing, exact transfer/acknowledgment matching and disarming. Setup/start/arm remain separate. This revised implementation has not been used for a real firmware installation. |
| Watcher change | The historical watcher disarmed after a full-sized firmware GET and restarted the proxy. This kit waits for transfer plus a successful downloaded/ response and removes a live marker without restarting. This revised sequence needs a real-device trial; it is not claimed to be a hardware-verified equivalent. |
| Rootless staging | A server-side full-sized GET and successful acknowledgment do not prove a headset cache SHA-256. The helper gate verifies the local artifact and recorded server evidence only. Without existing trusted read access, the on-headset hash cannot be checked using this kit. |
| Android pairing | Earlier work used a rooted/privileged Android lab phone. The kit permits normal user-driven pairing, but a stock Android phone, every Android version, and all bonding states have not been validated. |
| Factory reset | The restored firmware version, effect on recordings/credentials, and ability to recover afterward are unverified for other headsets. No reset command or button-hold procedure is supplied. |
| Other firmware/models | No compatibility matrix, v2plus validation, 4.7.21 vendor image, or verified 4.7.21 downgrade is included. Relabeling 4.7.11 does not establish compatibility. |
| Backend availability | The route still uses production authentication and forwards other API traffic to the production API. Current authenticated operation for the recipient must be checked. A complete offline backend is not included. |
| Wi-Fi fault recovery | Wi-Fi must work before HTTPS download. No evidence shows that these files repair a persistent WLAN startup fault or make a factory reset solve it. |
| Recording preservation | Normal A/B updating preserved the lab's data partition, but that is not proof that factory reset or another device/update will preserve recordings. |
| Rollback | Candidate-slot metadata suggested fallback, but automatic recovery from every bad image or boot failure was not proven. |

Packaging validation included 22 passing unit tests on Windows, plus a real
mitmdump 8.1.1 localhost integration test against a synthetic upstream on
Linux. Caddy 2.6.2 accepted the generated configuration. The Android APK
passed signing/alignment checks. The installer was reviewed but was not used
to replace the existing lab services; a fresh recipient OS/service deployment
and current upstream package versions still need validation on that host.

## Before a real installation

Treat an unknown item as unknown, not as a passed check. Identify the exact
headset and installed version, establish image suitability, preserve any
data that matters, and prove the recipient's own network/authentication path.
If these cannot be established, stop at offline/server preparation. There is
no generally verified “factory reset, then run this” recovery promise.

The guide includes an explicitly experimental first-install branch so the
operator understands the gap. It does not manufacture an on-device checksum
or treat a typed authorization as evidence of compatibility.

## Evidence provenance

Historical observations came from retained July 15, 2026 installation logs,
the later 4.7.18 firmware audit, and the current helper implementation. Raw
logs, device identities, populated configurations, keys and recordings are
not distributed. The stock artifact provenance and checksum are in
`firmware/README.md`.
