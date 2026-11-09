#!/usr/bin/env python3
"""Find recoverable Dreem filenames in raw ext4 directory-entry slack.

The scanner is read-only. It searches a partition image for known Dreem record
filenames, validates the eight-byte ext4_dir_entry_2 header immediately before
each name, and emits candidate filename-to-inode mappings as JSON. Candidates
must still be validated with ext4 recovery tools and file-format checks.
"""

from __future__ import annotations

import argparse
import json
import mmap
from pathlib import Path
import struct
import sys
from typing import Any, Iterable


DEFAULT_NAMES = (
    "record.tar.gzip",
    "eeg.data",
    "accelerometer.data",
    "pulse.data",
    "meta.data",
    "microphone_processing.data",
    "channels_order.info",
    "nb_channel.info",
)
EXT4_SUPERBLOCK_OFFSET = 1024
EXT4_SUPERBLOCK_MAGIC_OFFSET = 56
EXT4_SUPERBLOCK_LOG_BLOCK_SIZE_OFFSET = 24
EXT4_SUPER_MAGIC = 0xEF53
EXT4_FT_MAX = 8


def ext4_block_size(handle: Any) -> int:
    handle.seek(EXT4_SUPERBLOCK_OFFSET + EXT4_SUPERBLOCK_MAGIC_OFFSET)
    magic_raw = handle.read(2)
    if len(magic_raw) != 2 or struct.unpack("<H", magic_raw)[0] != EXT4_SUPER_MAGIC:
        raise ValueError("input does not contain an ext filesystem superblock at offset 1024")
    handle.seek(EXT4_SUPERBLOCK_OFFSET + EXT4_SUPERBLOCK_LOG_BLOCK_SIZE_OFFSET)
    log_raw = handle.read(4)
    if len(log_raw) != 4:
        raise ValueError("input is too short to contain a complete ext superblock")
    log_block_size = struct.unpack("<I", log_raw)[0]
    if log_block_size > 6:
        raise ValueError(f"implausible ext block-size exponent: {log_block_size}")
    return 1024 << log_block_size


def scan_image(image: Path, names: Iterable[str]) -> dict[str, Any]:
    encoded_names = []
    for name in dict.fromkeys(names):
        raw = name.encode("utf-8")
        if not raw or len(raw) > 255 or "/" in name or "\x00" in name:
            raise ValueError(f"invalid ext directory-entry name: {name!r}")
        encoded_names.append((name, raw))
    if not encoded_names:
        raise ValueError("at least one filename is required")

    entries: list[dict[str, Any]] = []
    with image.open("rb") as handle:
        block_size = ext4_block_size(handle)
        with mmap.mmap(handle.fileno(), length=0, access=mmap.ACCESS_READ) as raw_image:
            for name, needle in encoded_names:
                search_from = 8
                while True:
                    name_offset = raw_image.find(needle, search_from)
                    if name_offset < 0:
                        break
                    search_from = name_offset + 1
                    header_offset = name_offset - 8
                    if header_offset < 0:
                        continue
                    inode, record_length, name_length, file_type = struct.unpack_from(
                        "<IHBB", raw_image, header_offset
                    )
                    minimum_length = (8 + name_length + 3) & ~3
                    offset_in_block = header_offset % block_size
                    if (
                        inode == 0
                        or name_length != len(needle)
                        or record_length < minimum_length
                        or record_length % 4
                        or record_length > block_size
                        or offset_in_block + record_length > block_size
                        or file_type >= EXT4_FT_MAX
                    ):
                        continue
                    entries.append(
                        {
                            "name": name,
                            "inode": inode,
                            "directory_entry_offset": header_offset,
                            "name_offset": name_offset,
                            "record_length": record_length,
                            "file_type": file_type,
                        }
                    )

    entries.sort(key=lambda entry: (entry["directory_entry_offset"], entry["name"]))
    return {
        "format": "dreem-ext4-directory-entry-scan-v1",
        "image": image.name,
        "image_bytes": image.stat().st_size,
        "ext4_block_size": block_size,
        "searched_names": [name for name, _ in encoded_names],
        "candidate_count": len(entries),
        "candidates": entries,
        "warning": "Candidates require validation with ext4 recovery and file-format tools.",
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("image", type=Path, help="raw ext partition image (read only)")
    parser.add_argument(
        "--name",
        action="append",
        dest="names",
        help="filename to scan for; repeat as needed (defaults to known Dreem record files)",
    )
    parser.add_argument("--output", type=Path, help="write the JSON report to this path")
    args = parser.parse_args(argv)

    if not args.image.is_file():
        parser.error(f"image does not exist or is not a file: {args.image}")
    try:
        report = scan_image(args.image, args.names or DEFAULT_NAMES)
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    rendered = json.dumps(report, indent=2, sort_keys=True) + "\n"
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(rendered, encoding="utf-8")
    sys.stdout.write(rendered)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
