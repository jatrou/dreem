from pathlib import Path
import json
import struct
import tempfile
import unittest

from tools import dreem_ext4_record_scan as scanner


class DreemExt4RecordScanTests(unittest.TestCase):
    def make_image(self, path: Path) -> None:
        raw = bytearray(8192)
        struct.pack_into("<I", raw, 1024 + scanner.EXT4_SUPERBLOCK_LOG_BLOCK_SIZE_OFFSET, 2)
        struct.pack_into("<H", raw, 1024 + scanner.EXT4_SUPERBLOCK_MAGIC_OFFSET, scanner.EXT4_SUPER_MAGIC)

        name = b"record.tar.gzip"
        header_offset = 4096 + 128
        record_length = (8 + len(name) + 3) & ~3
        struct.pack_into("<IHBB", raw, header_offset, 4242, record_length, len(name), 1)
        raw[header_offset + 8 : header_offset + 8 + len(name)] = name

        invalid_offset = 4096 + 512
        raw[invalid_offset : invalid_offset + len(b"eeg.data")] = b"eeg.data"
        path.write_bytes(raw)

    def test_finds_valid_directory_entry_and_rejects_bare_text(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            image = Path(td) / "partition.img"
            self.make_image(image)

            report = scanner.scan_image(image, scanner.DEFAULT_NAMES)

            self.assertEqual(report["ext4_block_size"], 4096)
            self.assertEqual(report["image"], "partition.img")
            self.assertEqual(report["candidate_count"], 1)
            self.assertEqual(report["candidates"][0]["name"], "record.tar.gzip")
            self.assertEqual(report["candidates"][0]["inode"], 4242)

    def test_cli_writes_json_report(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            image = root / "partition.img"
            output = root / "scan.json"
            self.make_image(image)

            self.assertEqual(scanner.main([str(image), "--output", str(output)]), 0)
            self.assertEqual(json.loads(output.read_text(encoding="utf-8"))["candidate_count"], 1)

    def test_rejects_non_ext_image(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            image = Path(td) / "not-ext.img"
            image.write_bytes(bytes(4096))
            with self.assertRaisesRegex(ValueError, "superblock"):
                scanner.scan_image(image, scanner.DEFAULT_NAMES)


if __name__ == "__main__":
    unittest.main()
