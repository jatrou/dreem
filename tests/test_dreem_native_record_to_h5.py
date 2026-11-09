from pathlib import Path
import struct
import tempfile
import unittest

try:
    import h5py
    import numpy as np
    from tools import dreem_native_record_to_h5 as converter
except ImportError:
    h5py = None
    np = None
    converter = None

SYNTHETIC_START_TIME = 1_700_000_000
SYNTHETIC_END_TIME = SYNTHETIC_START_TIME + 60


@unittest.skipUnless(h5py is not None and np is not None and converter is not None, "h5py and numpy are required")
class DreemNativeRecordToH5Tests(unittest.TestCase):
    def make_record(self, root: Path) -> Path:
        record = root / "record"
        record.mkdir()
        np.arange(24, dtype="<f4").reshape(6, 4).tofile(record / "eeg.data")
        np.arange(18, dtype="<f4").reshape(6, 3).tofile(record / "accelerometer.data")
        np.arange(12, dtype="<i4").reshape(6, 2).tofile(record / "pulse.data")
        (record / "channels_order.info").write_text("A\nB\nC\nD\n", encoding="utf-8")
        (record / "nb_channel.info").write_bytes(struct.pack("<I", 4))
        meta = bytearray(659)
        struct.pack_into("<II", meta, 110, SYNTHETIC_START_TIME, SYNTHETIC_END_TIME)
        (record / "meta.data").write_bytes(meta)
        (record / "empty.data").write_bytes(b"")
        return record

    def test_create_h5_decodes_streams_and_embeds_sources(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            record = self.make_record(root)
            output = root / "recovered.h5"

            manifest = converter.create_h5(record, output)

            self.assertEqual(manifest["output"], "recovered.h5")
            self.assertEqual(manifest["signals"]["eeg"]["shape"], [6, 4])
            self.assertEqual(manifest["verification"]["embedded_file_count"], 7)
            self.assertTrue(manifest["verification"]["all_embedded_source_hashes_match"])
            with h5py.File(output, "r") as h5:
                self.assertEqual(h5.attrs["format"], converter.FORMAT_NAME)
                self.assertEqual(h5["signals/eeg"].shape, (6, 4))
                self.assertEqual(list(h5["signals/eeg"].attrs["channel_names"]), ["A", "B", "C", "D"])
                self.assertEqual(bytes(h5["native_files/meta.data"][:]), (record / "meta.data").read_bytes())
                self.assertEqual(h5["native_files/empty.data"].shape, (0,))

    def test_rejects_partial_sample_row(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            record = self.make_record(root)
            (record / "eeg.data").write_bytes(b"partial")
            with self.assertRaisesRegex(ValueError, "not divisible"):
                converter.create_h5(record, root / "bad.h5")

    def test_empty_known_stream_is_preserved(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            record = self.make_record(root)
            (record / "eeg.data").write_bytes(b"")
            output = root / "empty-stream.h5"
            manifest = converter.create_h5(record, output)
            self.assertEqual(manifest["signals"]["eeg"]["shape"], [0, 4])
            with h5py.File(output, "r") as h5:
                self.assertEqual(h5["native_files/eeg.data"].shape, (0,))

    def test_rejects_zero_channel_count_without_creating_output(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            record = self.make_record(root)
            (record / "nb_channel.info").write_bytes(struct.pack("<I", 0))
            output = root / "bad.h5"
            with self.assertRaisesRegex(ValueError, "channel count must be positive"):
                converter.create_h5(record, output)
            self.assertFalse(output.exists())

    def test_rejects_subdirectories_instead_of_silently_omitting_them(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            record = self.make_record(root)
            (record / "nested").mkdir()
            with self.assertRaisesRegex(ValueError, "must be flat"):
                converter.create_h5(record, root / "bad.h5")

    def test_does_not_overwrite_native_input_even_with_force(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            record = self.make_record(root)
            eeg = record / "eeg.data"
            before = eeg.read_bytes()
            with self.assertRaisesRegex(ValueError, "outside the native record directory"):
                converter.create_h5(record, eeg, force=True)
            self.assertEqual(eeg.read_bytes(), before)


if __name__ == "__main__":
    unittest.main()
