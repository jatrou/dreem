# Dreem 2 root recovery and raw-data acquisition

**Persistent root access and raw-recording recovery were achieved on the tested Dreem 2.** This repository now documents the working firmware-update route, the tools needed to reproduce it on an owned headset, and the subsequent storage acquisition and data recovery.

The successful route used BLE to redirect the firmware API to an operator-controlled HTTPS endpoint. The normal updater accepted a repacked production firmware bundle, which provided a persistent root recovery shell. That access enabled eMMC imaging, recovery of deleted native recordings, and conversion into a lossless HDF5 recovery container.

**Start with the [full replication guide](REPLICATION_GUIDE.md).** It includes prerequisites, exact commands, expected results, verification gates, cleanup, and troubleshooting. Physical probing, chip removal, and password guessing were not needed for the successful route.

## What was recovered

| Result | What it establishes |
| --- | --- |
| Persistent UID-0 shell | Root access returned after reboot on the tested recovery firmware |
| Full readable eMMC user area and both boot areas | Offline access to the filesystem and deleted storage contents; RPMB is not an ordinary readable block region |
| Deleted native recording data | Targeted ext4 recovery and gzip/tar analysis recovered data beyond the compact app report |
| Four-channel EEG and accompanying sensor streams | The observed native EEG layout is float32 at 250 Hz; the guide records the other stream layouts and their limits |
| Byte-preserving HDF5 export | Decoded matrices plus every original source file and its hash in the `dreem-native-recovery-h5` format |

The HDF5 output uses this project's recovery schema rather than the retired Dreem cloud export schema. BLE preview notifications and `reporting_v2.data` reports are separate from these stored raw recordings.

The guide records results from the tested headset and firmware. Automated tests cover the tools using synthetic fixtures; other hardware revisions and backend account states remain untested.

## Follow the recovery workflow

1. [Prepare the host, workspace, and device session](REPLICATION_GUIDE.md#1-required-equipment).
2. [Acquire and verify production firmware](REPLICATION_GUIDE.md#2-reconstruct-the-backend-identity-and-firmware-protocol).
3. [Build a recovery bundle with your own key](REPLICATION_GUIDE.md#3-build-and-verify-the-recovery-firmware).
4. [Serve it through a one-shot HTTPS endpoint](REPLICATION_GUIDE.md#4-deploy-a-trusted-https-endpoint).
5. [Redirect D902, release BLE, verify the complete download, and trigger D707](REPLICATION_GUIDE.md#5-redirect-the-headset-over-ble).
6. [Verify root access and persistence, then remove the temporary public endpoint](REPLICATION_GUIDE.md#6-establish-root-access).
7. [Acquire storage](REPLICATION_GUIDE.md#7-acquire-every-readable-storage-region), [recover native records](REPLICATION_GUIDE.md#8-recover-deleted-recordings-after-a-factory-reset), and [convert and verify them](REPLICATION_GUIDE.md#9-native-stream-layout-and-hdf5-conversion).

## Repository map

| Path | Purpose |
| --- | --- |
| [REPLICATION_GUIDE.md](REPLICATION_GUIDE.md) | Complete working recovery and data-acquisition procedure |
| [tools/](tools/README.md) | Firmware builder, local access helper, storage analysis, HDF5 conversion, and evidence manifests |
| [apps/](apps/README.md) | Android BLE helper source and build instructions |
| [deployment/](deployment/) | Sanitized Caddy, private environment, and systemd templates |
| [experiments/](experiments/README.md) | Exact-device firmware proxy and its one-shot download watcher |
| [tests/](tests/) | Offline regression tests using synthetic data |
| [BLE protocol notes](docs/ble-protocol.md) | Characteristic roles, framing, report/preview distinctions, and observed behavior |
| [Hardware notes and photographs](hardware/README.md) | Board identification and bounded test-point observations |
| [Prior attempts](docs/prior-attempts.md) | Useful context from unsuccessful approaches, without obsolete payloads |
| [References](docs/references.md) | External projects, device documentation, and background research |

The old physical-recovery payloads, credential-guessing experiments, redundant authentication helpers, and source snapshots have been removed from the current tree. Their useful findings are summarized in the focused documentation above. The mixed `other.md` notes have been incorporated into the relevant protocol, hardware, prior-attempts, and reference pages.

## Install dependencies and run offline tests

Use Linux and Python 3.10 or newer:

```bash
git clone https://github.com/jatrou/dreem.git
cd dreem
python3 -m venv .venv
source .venv/bin/activate
python3 -m pip install -r requirements.txt
python3 -m unittest discover -v -s tests
```

The [guide](REPLICATION_GUIDE.md#repository-conventions) lists the additional tools for Android builds, HTTPS deployment, and filesystem recovery. Each Python CLI provides `--help`. Offline tests do not need firmware, credentials, a phone, or a headset.

## Local files and licensing

Firmware, keys, account/device credentials, hostname, and device addresses are operator-supplied inputs stored under the ignored `private/` directory. Raw images, recording files, proxy captures, generated APKs, signing keys, and modified firmware are not included.

Project-authored code and documentation are Apache-2.0. Original hardware photographs are CC BY 4.0; see [NOTICE](NOTICE). Retained vendor documents have separate provenance in [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).

AI assistance was used extensively in the research tooling and documentation.
