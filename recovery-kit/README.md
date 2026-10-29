# Dreem 2 self-hosted OTA kit

Open **[GUIDE.html](GUIDE.html)** in the distribution ZIP, or read
[GUIDE.md](GUIDE.md) here. This is a reusable owner-operated setup, with no
dependency on the original researcher's server or phone.

The ZIP includes the unmodified **4.7.11+PRODUCTION** vendor archive, a freshly
built Android BLE helper, helper source, Linux server tools, configuration
generation, verification tools and tests. Internet access, a Linux server,
an Android phone, a publicly trusted HTTPS hostname, and a working device
authentication path are still required. Software dependencies are installed
from their normal package sources; this is not an offline installer.

**D703 installs system firmware (`01 00 00 00`). D707 updates sound/content;
it does not install system firmware. D706 declares the mobile-app version.**

Read the [verification boundaries](VERIFICATION.md) before connecting a
headset. The original OTA route worked on one lab headset. This reusable
package has software tests; it has not been used to flash another headset.
Factory-reset recovery, hardware-revision compatibility, a downgrade from
4.7.21, and first-install cache verification without root remain unverified.
The kit cannot repair an unavailable Wi-Fi radio through BLE alone.

Nothing starts or arms an OTA override merely by unpacking, verifying,
building the helper or generating configuration. Starting services, arming
the override, writing settings and triggering D703 are separate explicit
steps in the guide.

From the extracted distribution (Python 3.11+):

```bash
python3 tools/verify_bundle.py
python3 -B -m unittest discover -s tests -v
```

`MANIFEST.json` identifies the source commit and file hashes. `SHA256SUMS`
also covers the manifest. Checksums detect changes; they are not a publisher
signature and do not establish firmware compatibility.

The old lab-modified 4.7.17/4.7.18 images are not included. They contain root
access customizations and are not newer vendor releases. See
[firmware provenance](firmware/README.md).
