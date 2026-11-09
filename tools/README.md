# Current recovery tools

Run commands from the repository root after installing `requirements.txt` into
a virtual environment. Each Python CLI supports `--help`; the [full guide](../REPLICATION_GUIDE.md)
provides the tested sequence and explains the evidence limits.

| Tool | Purpose and effect |
| --- | --- |
| `dreem_firmware_authorize_ssh.py` | Build and verify a modified firmware archive locally. Adds an operator public key; optional init scripts add unauthenticated recovery shells requiring external firewall isolation. Does not flash a device. |
| `provision_rythm_device_session.py` | Use an operator's private account session to allot their headset, rotate its device password, and obtain a device session. Makes live API changes; keep input and output under `private/`. |
| `dreem_recovery_access.py` / `open_dreem_shell.sh` | Connect to the raw recovery shell; optionally wake Wi-Fi using saved credentials on a rooted Android phone. `--wake-only` needs a BLE address and SSID, but no headset IP. |
| `dreem_evidence_manifest.py` | Create or verify a SHA-256 manifest of a local evidence tree; reject symlinks and detect changed or extra files. |
| `dreem_ext4_record_scan.py` | Read an ext partition image and report plausible filename-to-inode candidates. Candidates need separate recovery and validation. |
| `dreem_gzip_tar_scan.py` | Read a raw image and preserve complete or partial contiguous gzip/tar candidates. A recovered prefix is not a complete recording. |
| `dreem_native_record_to_h5.py` | Archive one flat native record directory into HDF5, decode known matrices, and verify every embedded source file by size and SHA-256. This is a recovery format, not the former cloud export schema. |

Write HDF5 output outside the input record directory. Nested directories and
symlinks are rejected so files cannot be silently omitted. Keep original native
data and manifests alongside the recovered archive.

The raw TCP shell has no authentication, encryption, or reliable remote exit
status. `--command` is intended for short diagnostics and stops reading after
three seconds of idle time. Check output and independently verify acquired
files. The router/firewall must restrict access before booting shell-enabled
firmware; the scripts do not create that isolation.

For offline verification:

```sh
python -m unittest discover -v
```

Tests use synthetic files and mocked API/ADB calls; they do not flash firmware
or change a live headset.
