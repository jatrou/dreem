from pathlib import Path
import gzip
import io
import json
import tarfile
import tempfile
import unittest

from tools import dreem_gzip_tar_scan as scanner


def make_gzip_tar() -> bytes:
    tar_buffer = io.BytesIO()
    with tarfile.open(fileobj=tar_buffer, mode="w") as archive:
        payload = b"0123456789abcdef" * 4
        info = tarfile.TarInfo("eeg.data")
        info.size = len(payload)
        info.mtime = 1_700_000_000
        archive.addfile(info, io.BytesIO(payload))
    return gzip.compress(tar_buffer.getvalue(), mtime=0)


class DreemGzipTarScanTests(unittest.TestCase):
    def test_finds_complete_gzip_tar_and_saves_member(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            image = root / "image.bin"
            stream = make_gzip_tar()
            image.write_bytes(b"prefix" + stream + b"suffix")
            fragments = root / "fragments"

            report = scanner.scan_image(image, fragments_dir=fragments)

            self.assertEqual(report["image"], "image.bin")
            self.assertEqual(report["gzip_signature_count"], 1)
            candidate = report["candidates"][0]
            self.assertTrue(candidate["gzip_eof"])
            self.assertTrue(candidate["valid_initial_tar_header"])
            self.assertEqual(candidate["tar_members"][0]["name"], "eeg.data")
            self.assertTrue(candidate["tar_members"][0]["complete"])
            saved = fragments / candidate["tar_members"][0]["saved_as"]
            self.assertEqual(saved.read_bytes(), b"0123456789abcdef" * 4)

    def test_reports_truncated_stream_as_incomplete(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            image = Path(td) / "truncated.bin"
            stream = make_gzip_tar()
            image.write_bytes(stream[:-8])

            report = scanner.scan_image(image)

            self.assertEqual(report["gzip_signature_count"], 1)
            self.assertFalse(report["candidates"][0]["gzip_eof"])

    def test_cli_writes_json(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            image = root / "image.bin"
            output = root / "scan.json"
            image.write_bytes(make_gzip_tar())

            self.assertEqual(scanner.main([str(image), "--output", str(output)]), 0)
            self.assertEqual(json.loads(output.read_text(encoding="utf-8"))["complete_gzip_count"], 1)


if __name__ == "__main__":
    unittest.main()
