# Dreem 2 hardware observations and photographs

This directory preserves board photographs and observations from the physical investigation. The successful [firmware and storage-recovery procedure](../REPLICATION_GUIDE.md) does not require disassembly or test-pad access. These observations are specific to the photographed hardware and do not constitute a verified pinout.

## Components and board identity

The storage-side photographs show the `Femto MP-V2+` marking; the investigation also recorded the `Femto MP-V2` family designation. The [SoC/eMCP overview](dreem-2-mainboard-imx6ull-emcp-side-overview.jpg) and [PMIC closeup](dreem-2-mainboard-imx6ull-pmic-emcp-closeup.jpg) retain the relevant markings.

| Item | Recorded identification | Evidence limit |
| --- | --- | --- |
| SoC | NXP i.MX6ULL, `MCIMX6Y1DVK05AB`, mask marking `1N70S` | Visible package marking. |
| Storage/RAM package | Kingston `04EMCP04-NL2DM627` eMCP | Visible package marking; the earlier interpretation was roughly 4 GB eMMC plus 4 Gb / 512 MB LPDDR2, not an independently verified RAM specification. |
| PMIC | NXP/Freescale `MC32PF3000A6` | Visible package marking. |
| Acquisition frontend | ADS1294-class TI biopotential frontend | Identification recorded during the investigation; exact part/revision not established by the retained storage-side closeups. |
| Sensor/audio-side parts | WM8960 audio codec and a 19.2 MHz oscillator | Recorded board observations; not a full schematic or bill of materials. |

The later software acquisition read 3,791,650,816 bytes from `/dev/mmcblk1` on the tested unit, with separate boot-region reads. That observed user-area size is more useful for acquisition verification than assuming the nominal package capacity. See the replication guide for the full layout and per-run checks.

The eMCP is a BGA package, not a device accessible with an ordinary clip. No exposed, confirmed CLK/CMD/DAT0-DAT3 service footprint was mapped. No JTAG or reset/boot-mode pad group was established. Direct in-circuit eMMC reading and BGA removal remain unverified alternatives in this project.

## Test-pad scope and electrical notes

The CPU/eMCP/USB board and the acquisition/analog board reuse test-point labels. A `TP10` on one board must not be assumed to be the `TP10` on the other. The table below refers only to the CPU/eMCP/USB board in the retained photographs.

Visible labels included TP2, TP3, TP7, TP8, TP9, TP10, TP11, TP21, TP32, TP38, and TP39. The [connector/test-point closeup](dreem-2-mainboard-board-connector-test-points-closeup.jpg) and [USB/test-point closeup](dreem-2-mainboard-imx6ull-usb-test-points-closeup.jpg) provide orientation. The separate acquisition/analog board was recorded with TP2, TP3, TP5, TP6, TP7, TP8, TP9, TP10, TP12, and TP13.

These are approximate historical meter readings. Measurement setup, device state, and lead resistance were not fully preserved. Changing resistance readings are not component-value measurements, and voltage alone does not identify a signal's purpose or permissible drive level.

| Pad | Resistance-to-ground observation | USB-powered voltage |
| --- | --- | --- |
| TP2 | Varied roughly 60–250 kΩ | 4.33 V |
| TP3 | Started around 300 kΩ and increased | 3.11 V |
| TP7 | Started around 300 kΩ and increased | 4.28 V |
| TP8 | Started around 100 kΩ and increased | 3.38 V |
| TP9 | Started around 300 kΩ and increased | 3.28 V |
| TP10 | Started around 400 kΩ and increased | 1.81 V |
| TP11 | Started around 400 kΩ and increased | 0.003 V |
| TP32 | About 0.6 Ω; probable ground | Not recorded |
| TP38 | Started around 300 kΩ and increased | 3.14 V |
| TP39 | About 0.5 Ω; probable ground | Not recorded |

Do not infer a safe short-to-ground or UART connection from these readings. In particular, the mixed voltages do not establish one logic voltage for all pads. TP10 was suspected to affect boot/ROM-downloader entry, but its electrical function and a reproducible manipulation procedure were not proven.

## Capture outcomes

Later logic-analyzer captures used a shared ground, unlike some early trials. TP2 had activity without a valid UART decode; TP3 was idle in the captured boot window; TP8, TP9, TP10, TP11, and TP38 showed few transitions. No readable boot log, login prompt, or usable UART console resulted. No usable JTAG session was established.

ROM downloader USB enumeration as `15a2:0080` and limited register reads were observed, but experimental SPL/U-Boot transfers did not produce a usable console or USB mass storage. These limitations are summarized in [prior attempts](../docs/prior-attempts.md). The later software procedure acquired storage through the running system instead.

## Image index

- [Storage-side overview](dreem-2-mainboard-imx6ull-emcp-side-overview.jpg).
- [eMCP and connector closeup](dreem-2-mainboard-emcp-board-connector-closeup.jpg).
- [SoC, PMIC, and eMCP closeup](dreem-2-mainboard-imx6ull-pmic-emcp-closeup.jpg).
- [SoC and eMCP test points](dreem-2-mainboard-imx6ull-emcp-test-points-closeup.jpg).
- [Board connector and test points](dreem-2-mainboard-board-connector-test-points-closeup.jpg).
- [SoC and board connector](dreem-2-mainboard-imx6ull-board-connector-closeup.jpg).
- [SoC and USB area](dreem-2-mainboard-imx6ull-usb-closeup.jpg).
- [USB test points](dreem-2-mainboard-imx6ull-usb-test-points-closeup.jpg).
- [USB corner](dreem-2-mainboard-usb-corner-closeup.jpg).
- [FCC internal-construction photographs](dreem-2-fcc-internal-construction-photos.pdf).
- [Dreem 2 user manual](../docs/dreem-2-user-manual.pdf).

`dreem-2-fcc-internal-construction-photos.pdf` is the seven-page Bureau Veritas FCC construction-photo exhibit for the Dreem 2.

The project-created JPEG photographs are licensed under [CC BY 4.0](../LICENSES/CC-BY-4.0.txt). The FCC PDF has separate provenance described in the [third-party notices](../THIRD_PARTY_NOTICES.md#fcc-construction-photo-exhibit).
