from pathlib import Path
import json
import tempfile
import unittest

from tools import dreem_evidence_manifest as evidence


class DreemEvidenceManifestTests(unittest.TestCase):
    def test_create_and_verify_manifest(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / "nested").mkdir()
            (root / "one.bin").write_bytes(b"one")
            (root / "nested" / "two.bin").write_bytes(b"two")
            manifest_path = root / "evidence-file-manifest.json"

            manifest = evidence.create_manifest(root, manifest_path)
            evidence.write_manifest(manifest_path, manifest)
            result = evidence.verify_manifest(root, manifest_path)

            self.assertEqual(manifest["file_count"], 2)
            self.assertEqual(result, {"verified": True, "file_count": 2})
            self.assertNotIn(str(root), json.dumps(manifest))

    def test_detects_changed_file(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            target = root / "one.bin"
            target.write_bytes(b"one")
            manifest_path = root / "evidence-file-manifest.json"
            evidence.write_manifest(manifest_path, evidence.create_manifest(root, manifest_path))
            target.write_bytes(b"changed")

            with self.assertRaisesRegex(ValueError, "verification failed"):
                evidence.verify_manifest(root, manifest_path)

    def test_detects_unexpected_file(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / "one.bin").write_bytes(b"one")
            manifest_path = root / "evidence-file-manifest.json"
            evidence.write_manifest(manifest_path, evidence.create_manifest(root, manifest_path))
            (root / "unexpected.bin").write_bytes(b"unexpected")

            with self.assertRaisesRegex(ValueError, "file set differs"):
                evidence.verify_manifest(root, manifest_path)


if __name__ == "__main__":
    unittest.main()
