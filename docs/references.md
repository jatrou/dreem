# References and provenance

The [replication guide](../REPLICATION_GUIDE.md) documents this project's successful firmware and data-recovery procedure. These supporting references provide hardware, protocol, and research context; they are not prerequisites or independent validation of that procedure.

## Retained device documentation

- [Dreem 2 user manual](dreem-2-user-manual.pdf): vendor documentation retained for device operation and layout.
- [FCC internal-construction photographs](../hardware/dreem-2-fcc-internal-construction-photos.pdf): the Bureau Veritas exhibit associated with FCC ID `2AH2Q-DREEM2`.
- [Project board photographs and observations](../hardware/README.md): component markings, test-pad notes, and the limits of the physical investigation.

The vendor manual and FCC exhibit retain their own provenance. See the [third-party notices](../THIRD_PARTY_NOTICES.md); their inclusion does not place them under the project's software license.

## Protocol and data research

- [DreemEEG](https://github.com/jabituyaben/DreemEEG): the author's live-preview work for Dreem headbands. Live preview and stored native recordings are distinct paths; see this project's [BLE notes](ble-protocol.md).
- [Dreem's open-dataset benchmark code](https://github.com/Dreem-Organization/dreem-learning-open): sleep-staging dataset and benchmark context.
- [Dreem's open-dataset evaluation code](https://github.com/Dreem-Organization/dreem-learning-evaluation): the corresponding evaluation implementation.

The research dataset projects do not define compatibility with this repository's `dreem-native-recovery-h5` container. The converter's format and preservation checks are described in the replication guide.

## Background for the earlier physical investigation

- [NXP UUU](https://github.com/nxp-imx/mfgtools): upstream i.MX deployment tooling.
- [U-Boot documentation](https://docs.u-boot-project.org/en/latest/): upstream bootloader documentation.

These links explain tooling mentioned in [prior attempts](prior-attempts.md). A working Dreem U-Boot/USB-mass-storage payload was not established, and those experiments are not required by the successful OTA procedure.

Unverified modified-app claims, copied forum conversations, and account-specific links are omitted. External project links are provided in place of bundled source snapshots; consult each upstream project's own license before reusing its code.
