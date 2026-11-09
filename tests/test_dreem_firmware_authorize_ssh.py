import io
from pathlib import Path
import tarfile
import tempfile
import unittest


from tools import dreem_firmware_authorize_ssh


PUBLIC_KEY = (
    b"ssh-rsa "
    b"AAAAB3NzaC1yc2EAAAADAQABAAABAQCy5beA6xOp9ut+JHuRIGB1WBxQWCbJrKQ+"
    b"tBoVYR5vKpWGgUQ+cJJMcqUCBJqE8y2F4nXQ8fLFrxXBD9dQnZgEJyvBR8FTMpcM"
    b"yXqLjmL7Xy5z2z8n9Gdw5wEwkr9ORh8h8iXKMdvB8jy99xFHaF/Bk2BHdP9w7HsM"
    b"d20dWOssZPuhzk3EiM3tupYUKzEmS1Dq46tBK4AlM/LtTmMSrK6fxdpS8w7Z2D1s"
    b"tQYh7LPGsukEjwhXwL0k/x0Qh8pOeE9gTZLoZqZ6uEnxmWpQw49Deo7dJXX7XyV2"
    b"UOa8O52r9X2OeM8yiSop76D7hE/G+Peu3vYl sample@test\n"
)


def add_bytes(archive: tarfile.TarFile, name: str, data: bytes, mode: int = 0o644) -> None:
    info = tarfile.TarInfo(name)
    info.size = len(data)
    info.mode = mode
    info.uid = info.gid = 0
    info.mtime = 1_600_000_000
    archive.addfile(info, io.BytesIO(data))


def make_fixture(directory: Path, *, existing_authorized_keys: bool = False) -> Path:
    rootfs = directory / "rootfs.tar.gz"
    with tarfile.open(rootfs, "w:gz", format=tarfile.GNU_FORMAT) as archive:
        root = tarfile.TarInfo(".")
        root.type = tarfile.DIRTYPE
        root.mode = 0o755
        root.uid = root.gid = 0
        root.mtime = 1_600_000_000
        archive.addfile(root)
        add_bytes(archive, "./etc/example", b"unchanged\n", 0o755)
        add_bytes(
            archive,
            "./etc/dreem_version",
            b"Root version : 4.7.11+PRODUCTION\n"
            b"Firmware version : 4.7.11+PRODUCTION\n"
            b"Mode : PRODUCTION\n",
            0o755,
        )
        add_bytes(archive, "./root/.ssh/id_rsa", b"vendor-key\n", 0o644)
        if existing_authorized_keys:
            add_bytes(archive, "./root/.ssh/authorized_keys", b"old-key\n", 0o600)

    outer = directory / "firmware.tar.bz2"
    members = {
        "zImage": b"kernel",
        "rootfs.tar.gz": rootfs.read_bytes(),
        "imx6ul-nano.dtb": b"dtb",
        "INSTALL": (
            b"Root version : 4.7.11+PRODUCTION\n"
            b"Firmware version : 4.7.11+PRODUCTION\n"
            b"Mode : PRODUCTION\n"
        ),
    }
    with tarfile.open(outer, "w:bz2", format=tarfile.GNU_FORMAT) as archive:
        for name, data in members.items():
            add_bytes(archive, name, data)
    return outer


class DreemFirmwareAuthorizeSshTests(unittest.TestCase):
    def test_build_adds_key_and_preserves_other_outer_payloads(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            directory = Path(td)
            source = make_fixture(directory)
            public_key = directory / "recovery.pub"
            public_key.write_bytes(PUBLIC_KEY)
            output = directory / "modified.tar.bz2"
            manifest = directory / "manifest.json"

            result = dreem_firmware_authorize_ssh.build_modified_firmware(
                source,
                public_key,
                output,
                manifest_path=manifest,
                expected_sha256=dreem_firmware_authorize_ssh.sha256_file(source),
                replace_existing=False,
                force=False,
            )

            self.assertTrue(output.is_file())
            self.assertTrue(manifest.is_file())
            self.assertEqual(result["source"]["path"], source.name)
            self.assertEqual(result["output"]["path"], output.name)
            self.assertEqual(
                result["changes"]["unchanged_outer_members"],
                ["INSTALL", "imx6ul-nano.dtb", "zImage"],
            )
            self.assertEqual(result["verification"]["authorized_keys_mode"], "0600")

    def test_refuses_existing_authorized_keys_by_default(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            directory = Path(td)
            source = make_fixture(directory, existing_authorized_keys=True)
            public_key = directory / "recovery.pub"
            public_key.write_bytes(PUBLIC_KEY)

            with self.assertRaisesRegex(ValueError, "already contains authorized_keys"):
                dreem_firmware_authorize_ssh.build_modified_firmware(
                    source,
                    public_key,
                    directory / "modified.tar.bz2",
                    manifest_path=directory / "manifest.json",
                    expected_sha256=None,
                    replace_existing=False,
                    force=False,
                )

    def test_optional_late_dropbear_restart_is_executable_and_verified(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            directory = Path(td)
            source = make_fixture(directory)
            public_key = directory / "recovery.pub"
            public_key.write_bytes(PUBLIC_KEY)
            output = directory / "modified.tar.bz2"

            result = dreem_firmware_authorize_ssh.build_modified_firmware(
                source,
                public_key,
                output,
                manifest_path=directory / "manifest.json",
                expected_sha256=None,
                replace_existing=False,
                force=False,
                late_dropbear_restart=True,
            )

            self.assertEqual(
                result["changes"]["added"],
                [
                    "/root/.ssh/authorized_keys",
                    "/etc/init.d/S99dropbear-recovery",
                ],
            )
            self.assertEqual(
                result["verification"]["late_dropbear_restart_path"],
                "/etc/init.d/S99dropbear-recovery",
            )

    def test_optional_firmware_version_rewrites_both_manifests(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            directory = Path(td)
            source = make_fixture(directory)
            public_key = directory / "recovery.pub"
            public_key.write_bytes(PUBLIC_KEY)

            result = dreem_firmware_authorize_ssh.build_modified_firmware(
                source,
                public_key,
                directory / "modified.tar.bz2",
                manifest_path=directory / "manifest.json",
                expected_sha256=None,
                replace_existing=False,
                force=False,
                late_dropbear_restart=True,
                firmware_version="4.7.14+PRODUCTION",
            )

            self.assertEqual(
                result["verification"]["firmware_version"],
                "4.7.14+PRODUCTION",
            )
            self.assertEqual(
                result["changes"]["modified"],
                ["/INSTALL", "/etc/dreem_version"],
            )

    def test_persistent_recovery_shell_restarts_port_2224(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            directory = Path(td)
            source = make_fixture(directory)
            public_key = directory / "recovery.pub"
            public_key.write_bytes(PUBLIC_KEY)

            result = dreem_firmware_authorize_ssh.build_modified_firmware(
                source,
                public_key,
                directory / "modified.tar.bz2",
                manifest_path=directory / "manifest.json",
                expected_sha256=None,
                replace_existing=False,
                force=False,
                late_dropbear_restart=True,
                persistent_recovery_shell=True,
                firmware_version="4.7.17+PRODUCTION",
            )

            self.assertEqual(
                result["operation"],
                "add-root-authorized-key-and-persistent-recovery-shell",
            )
            self.assertTrue(result["verification"]["persistent_recovery_shell"])
            self.assertIn(
                b'RECOVERY_SHELL_PORT=2224',
                dreem_firmware_authorize_ssh.PERSISTENT_RECOVERY_SHELL_SCRIPT,
            )
            self.assertIn(
                b"while true; do",
                dreem_firmware_authorize_ssh.PERSISTENT_RECOVERY_SHELL_SCRIPT,
            )

    def test_persistent_shell_requires_init_script(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            directory = Path(td)
            source = make_fixture(directory)
            public_key = directory / "recovery.pub"
            public_key.write_bytes(PUBLIC_KEY)

            with self.assertRaisesRegex(ValueError, "requires --late-dropbear-restart"):
                dreem_firmware_authorize_ssh.build_modified_firmware(
                    source,
                    public_key,
                    directory / "modified.tar.bz2",
                    manifest_path=directory / "manifest.json",
                    expected_sha256=None,
                    replace_existing=False,
                    force=False,
                    persistent_recovery_shell=True,
                )


if __name__ == "__main__":
    unittest.main()
