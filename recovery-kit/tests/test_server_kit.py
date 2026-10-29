import hashlib
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest


KIT = Path(__file__).resolve().parents[1] / "server" / "kit.py"
spec = importlib.util.spec_from_file_location("dreem_ota_kit", KIT)
kit = importlib.util.module_from_spec(spec)
spec.loader.exec_module(kit)


class KitTests(unittest.TestCase):
    def test_render_is_disarmed_and_exact_target(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            firmware = root / "firmware_FEMTO_4.7.11_production.tar.bz2"
            firmware.write_bytes(b"fixture firmware")
            digest = hashlib.sha256(firmware.read_bytes()).hexdigest()
            from argparse import Namespace
            args = Namespace(
                hostname="ota.example.org",
                headband_uuid="12345678-1234-1234-1234-123456789abc",
                client_ip="192.0.2.42",
                firmware=firmware,
                version="4.7.11+PRODUCTION",
                bytes=firmware.stat().st_size,
                sha256=digest,
                runtime_root="/var/lib/dreem-ota",
                mitmdump_bin="/usr/local/bin/mitmdump",
                caddy_bin="/usr/bin/caddy",
                caddy_skip_directive="skip_log",
                skip_content=False,
                private=root / "private",
            )
            kit.do_configure(args)
            config = json.loads((args.private / "config.json").read_text())
            self.assertEqual(config["sha256"], digest)
            caddy = (args.private / "Caddyfile").read_text()
            self.assertIn("remote_ip 192.0.2.42", caddy)
            self.assertIn("@firmware path /firmware/firmware_FEMTO_4.7.11_production.tar.bz2", caddy)
            self.assertIn("reverse_proxy 127.0.0.1:18080", caddy)
            self.assertFalse((args.private / "armed.json").exists())
            self.assertIn("/usr/local/bin/mitmdump", (args.private / "dreem-ota-proxy.service").read_text())
            self.assertIn("ExecStopPost=/usr/bin/rm -f /var/lib/dreem-ota/state/armed.json", (args.private / "dreem-ota-watch.service").read_text())

    def test_hash_mismatch_rejected(self):
        with tempfile.TemporaryDirectory() as folder:
            file = Path(folder) / "bundle.tar.bz2"
            file.write_bytes(b"x")
            with self.assertRaises(ValueError):
                kit.verify_firmware(file, 1, "0" * 64)

    def test_stock_version_cannot_be_rebadged(self):
        config = {"hostname": "ota.example.org", "headband_uuid": "12345678-1234-1234-1234-123456789abc",
                  "client_ip": "192.0.2.42", "version": "4.7.18+PRODUCTION", "firmware_name": kit.STOCK_NAME,
                  "bytes": kit.STOCK_BYTES, "sha256": kit.STOCK_SHA256, "runtime_root": "/var/lib/dreem-ota"}
        with self.assertRaises(ValueError):
            kit.validate_config(config)


if __name__ == "__main__":
    unittest.main()
