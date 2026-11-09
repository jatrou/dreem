#!/usr/bin/env python3
"""Create a lossless, self-describing HDF5 archive from a Dreem record tree.

The headset stores native binary streams rather than a ready-made HDF5 file.
This converter exposes the known sample matrices while also embedding every
source file byte-for-byte under ``/native_files`` so future decoders do not
lose information.
"""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import struct
import sys
import tempfile
from typing import Any

import h5py
import numpy as np


FORMAT_NAME = "dreem-native-recovery-h5"
FORMAT_VERSION = 1
STREAMS = {
    "eeg.data": ("eeg", "<f4", 4, 250.0, ("F7-O1", "F8-O2", "Fpz-F8", "F8-F7")),
    "accelerometer.data": ("accelerometer", "<f4", 3, 50.0, ("x", "y", "z")),
    "pulse.data": ("pulse", "<i4", 2, 50.0, ("channel_0", "channel_1")),
}


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def read_channel_names(record_dir: Path, fallback: tuple[str, ...]) -> tuple[str, ...]:
    path = record_dir / "channels_order.info"
    if not path.is_file():
        return fallback
    names = tuple(line.strip() for line in path.read_text(encoding="utf-8").splitlines() if line.strip())
    return names or fallback


def read_channel_count(record_dir: Path, fallback: int) -> int:
    path = record_dir / "nb_channel.info"
    if not path.is_file() or path.stat().st_size < 4:
        return fallback
    return struct.unpack("<I", path.read_bytes()[:4])[0]


def read_record_times(record_dir: Path) -> tuple[int | None, int | None]:
    """Read the two known little-endian epoch fields in firmware 4.x meta.data."""
    path = record_dir / "meta.data"
    if not path.is_file():
        return None, None
    raw = path.read_bytes()
    if len(raw) < 118:
        return None, None
    start, end = struct.unpack_from("<II", raw, 110)
    earliest = int(datetime(2015, 1, 1, tzinfo=timezone.utc).timestamp())
    latest = int(datetime(2100, 1, 1, tzinfo=timezone.utc).timestamp())
    if not (earliest <= start <= end <= latest):
        return None, None
    return start, end


def load_matrix(path: Path, dtype: str, columns: int) -> np.ndarray[Any, Any]:
    if columns <= 0:
        raise ValueError(f"{path.name}: channel count must be positive")
    item_size = np.dtype(dtype).itemsize
    row_size = item_size * columns
    size = path.stat().st_size
    if size % row_size:
        raise ValueError(f"{path.name}: {size} bytes is not divisible by {row_size}-byte rows")
    return np.fromfile(path, dtype=dtype).reshape((-1, columns))


def verify_embedded_sources(path: Path, expected: dict[str, dict[str, Any]]) -> dict[str, Any]:
    """Re-read every embedded native file and verify its size and SHA-256."""
    with h5py.File(path, "r") as h5:
        if "native_files" not in h5:
            raise ValueError("HDF5 output has no /native_files group")
        native = h5["native_files"]
        actual_names = set(native.keys())
        expected_names = set(expected)
        if actual_names != expected_names:
            raise ValueError(
                f"embedded source set differs: missing={sorted(expected_names - actual_names)!r}, "
                f"unexpected={sorted(actual_names - expected_names)!r}"
            )
        for name in sorted(expected):
            dataset = native[name]
            digest = hashlib.sha256()
            for start in range(0, dataset.shape[0], 1024 * 1024):
                digest.update(dataset[start : start + 1024 * 1024].tobytes())
            observed_size = int(dataset.shape[0])
            observed_hash = digest.hexdigest()
            stored_hash = str(dataset.attrs["sha256"])
            if observed_size != expected[name]["bytes"]:
                raise ValueError(f"embedded size mismatch for {name}")
            if observed_hash != expected[name]["sha256"] or stored_hash != observed_hash:
                raise ValueError(f"embedded SHA-256 mismatch for {name}")
    return {
        "embedded_file_count": len(expected),
        "all_embedded_source_sizes_match": True,
        "all_embedded_source_hashes_match": True,
    }


def create_h5(record_dir: Path, output: Path, *, force: bool = False) -> dict[str, Any]:
    record_dir = record_dir.resolve()
    output = output.resolve()
    if not record_dir.is_dir():
        raise FileNotFoundError(f"record directory does not exist: {record_dir}")
    if output.exists() and not force:
        raise FileExistsError(f"output already exists (use --force): {output}")
    output.parent.mkdir(parents=True, exist_ok=True)

    entries = list(record_dir.iterdir())
    if any(path.is_symlink() or not path.is_file() for path in entries):
        raise ValueError("record directory must be flat and contain only regular files")
    if output.parent == record_dir:
        raise ValueError("write the HDF5 output outside the native record directory")
    source_files = sorted(entries)
    if not source_files:
        raise ValueError(f"record directory contains no files: {record_dir}")
    file_manifest = {
        path.name: {"bytes": path.stat().st_size, "sha256": sha256_file(path)} for path in source_files
    }
    created = datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")
    start, end = read_record_times(record_dir)

    descriptor, temporary_name = tempfile.mkstemp(prefix=f".{output.name}.", suffix=".tmp", dir=output.parent)
    os.close(descriptor)
    temporary = Path(temporary_name)
    try:
        with h5py.File(temporary, "w") as h5:
            h5.attrs["format"] = FORMAT_NAME
            h5.attrs["format_version"] = FORMAT_VERSION
            h5.attrs["created_utc"] = created
            h5.attrs["source_kind"] = "recovered Dreem native record directory"
            h5.attrs["device_family"] = "Dreem"
            h5.attrs["lossless_native_files_embedded"] = True
            if start is not None and end is not None:
                h5.attrs["record_start_unix_seconds"] = start
                h5.attrs["record_end_unix_seconds"] = end
                h5.attrs["record_start_utc"] = datetime.fromtimestamp(start, timezone.utc).isoformat().replace("+00:00", "Z")
                h5.attrs["record_end_utc"] = datetime.fromtimestamp(end, timezone.utc).isoformat().replace("+00:00", "Z")

            signals = h5.create_group("signals")
            signal_manifest: dict[str, Any] = {}
            for filename, (dataset_name, dtype, default_columns, rate, fallback_names) in STREAMS.items():
                path = record_dir / filename
                if not path.is_file():
                    continue
                columns = read_channel_count(record_dir, default_columns) if dataset_name == "eeg" else default_columns
                names = read_channel_names(record_dir, fallback_names) if dataset_name == "eeg" else fallback_names
                if len(names) != columns:
                    names = tuple(f"channel_{index}" for index in range(columns))
                matrix = load_matrix(path, dtype, columns)
                dataset_options: dict[str, Any] = {}
                if matrix.size:
                    dataset_options.update(
                        chunks=(min(matrix.shape[0], 8192), columns),
                        compression="gzip", compression_opts=6,
                        shuffle=True, fletcher32=True,
                    )
                dataset = signals.create_dataset(
                    dataset_name,
                    data=matrix,
                    **dataset_options,
                )
                dataset.attrs["source_file"] = filename
                dataset.attrs["sample_rate_hz"] = rate
                dataset.attrs["sample_interval_seconds"] = 1.0 / rate
                dataset.attrs["channel_names"] = np.asarray(names, dtype=h5py.string_dtype("utf-8"))
                dataset.attrs["units"] = "native_device_units"
                dataset.attrs["byte_order"] = "little-endian"
                if start is not None:
                    dataset.attrs["start_unix_seconds"] = start
                signal_manifest[dataset_name] = {
                    "shape": list(matrix.shape),
                    "dtype": str(matrix.dtype),
                    "sample_rate_hz": rate,
                    "channel_names": list(names),
                }

            native = h5.create_group("native_files")
            native.attrs["description"] = "Byte-for-byte source files; dataset SHA-256 attributes verify identity."
            for path in source_files:
                raw = np.fromfile(path, dtype=np.uint8)
                kwargs: dict[str, Any] = {}
                if raw.size:
                    kwargs.update(compression="gzip", compression_opts=6, shuffle=True, fletcher32=True)
                dataset = native.create_dataset(path.name, data=raw, **kwargs)
                dataset.attrs["original_size_bytes"] = path.stat().st_size
                dataset.attrs["sha256"] = file_manifest[path.name]["sha256"]

            provenance = h5.create_group("provenance")
            provenance.create_dataset(
                "source_file_manifest_json",
                data=json.dumps(file_manifest, sort_keys=True, separators=(",", ":")),
                dtype=h5py.string_dtype("utf-8"),
            )
            provenance.attrs["note"] = "This recovery container is not claimed to be the former Dreem cloud export schema."
            h5.flush()

        verification = verify_embedded_sources(temporary, file_manifest)
        os.chmod(temporary, 0o600)
        os.replace(temporary, output)
        os.chmod(output, 0o600)
    except Exception:
        temporary.unlink(missing_ok=True)
        raise

    manifest: dict[str, Any] = {
        "format": FORMAT_NAME,
        "format_version": FORMAT_VERSION,
        "created_utc": created,
        "output": output.name,
        "output_bytes": output.stat().st_size,
        "output_sha256": sha256_file(output),
        "source_file_count": len(source_files),
        "source_files": file_manifest,
        "signals": signal_manifest,
        "verification": verification,
    }
    if start is not None and end is not None:
        manifest["record_start_utc"] = datetime.fromtimestamp(start, timezone.utc).isoformat().replace("+00:00", "Z")
        manifest["record_end_utc"] = datetime.fromtimestamp(end, timezone.utc).isoformat().replace("+00:00", "Z")
    return manifest


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("record_dir", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--force", action="store_true")
    parser.add_argument("--manifest", type=Path, help="write a JSON manifest (default: OUTPUT.manifest.json)")
    args = parser.parse_args(argv)

    manifest = create_h5(args.record_dir, args.output, force=args.force)
    manifest_path = args.manifest or args.output.with_name(args.output.name + ".manifest.json")
    manifest_path.write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    os.chmod(manifest_path, 0o600)
    print(json.dumps(manifest, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
