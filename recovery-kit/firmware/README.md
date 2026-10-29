# Included firmware

The distribution ZIP contains `firmware_FEMTO_4.7.11_production.tar.bz2`.
The Git repository contains the tools and guide; the vendor binary is added
locally when the distribution is built.

| Property | Expected value |
| --- | --- |
| Vendor version | `4.7.11+PRODUCTION` |
| Bytes | `25636230` |
| SHA-256 | `6e6356b51cf197a63fc73acfd7580e5f009c97569d6e716d82767ef13c15f17d` |
| Outer files | `INSTALL`, `zImage`, `imx6ul-nano.dtb`, `rootfs.tar.gz` |

This unmodified archive was retrieved on July 13, 2026 through the original
headset's authorized production firmware API. The object was named
`firmwares/firmware_FEMTO_4.7.11_production.tar.bz2` on
`dreem-legacy-firmware.s3.amazonaws.com`. No signed URL or credentials are
included. Both compressed layers and the expected hash were rechecked on
October 29, 2026.

This is vendor material, not an open-source firmware release or a grant of
redistribution rights from its owner. This kit does not relicense it. The
hash proves identity with the retained vendor download, not compatibility
with every Dreem model or software version.

The historically installed recovery images labeled 4.7.17 and 4.7.18 were
modified copies of this 4.7.11 base. They are deliberately absent: they add
lab-specific root access, and are not newer vendor firmware. No 4.7.21
vendor image or verified downgrade procedure is supplied. Do not rename or
relabel this file to claim it is newer or compatible.
