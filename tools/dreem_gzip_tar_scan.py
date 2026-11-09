#!/usr/bin/env python3
"""Triage gzip/tar candidates in a raw image and preserve recoverable prefixes.

The scanner is read-only. It finds gzip headers, attempts contiguous gzip
decompression, validates tar headers, records complete and partial tar members,
and optionally writes the exact accepted compressed/decompressed prefixes and
member bytes. It does not claim that a truncated stream is complete.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import mmap
import os
from pathlib import Path
import re
import sys
from typing import Any
import zlib


GZIP_MAGIC = b"\x1f\x8b\x08"
TAR_BLOCK_SIZE = 512
EEG_FRAME_SIZE = 16


def sha256_bytes(data: bytes | bytearray | memoryview) -> str:
    return hashlib.sha256(data).hexdigest()


def parse_tar_number(raw: bytes) -> int:
    if raw and raw[0] & 0x80:
        return int.from_bytes(raw, "big", signed=True)
    cleaned = raw.rstrip(b"\x00 ").lstrip(b" ")
    return int(cleaned or b"0", 8)


def parse_tar_prefix(raw: bytes | bytearray) -> list[dict[str, Any]]:
    members: list[dict[str, Any]] = []
    offset = 0
    while offset + TAR_BLOCK_SIZE <= len(raw):
        header = bytes(raw[offset : offset + TAR_BLOCK_SIZE])
        if header == bytes(TAR_BLOCK_SIZE):
            break
        try:
            stored_checksum = parse_tar_number(header[148:156])
            checksum_header = header[:148] + (b" " * 8) + header[156:]
            if sum(checksum_header) != stored_checksum:
                break
            name = header[0:100].split(b"\x00", 1)[0].decode("utf-8", "replace")
            prefix = header[345:500].split(b"\x00", 1)[0].decode("utf-8", "replace")
            if prefix:
                name = f"{prefix}/{name}"
            size = parse_tar_number(header[124:136])
            mtime = parse_tar_number(header[136:148])
        except (UnicodeError, ValueError):
            break
        if size < 0:
            break
        data_offset = offset + TAR_BLOCK_SIZE
        available = max(0, min(size, len(raw) - data_offset))
        complete = available == size
        members.append(
            {
                "name": name,
                "typeflag": header[156:157].decode("ascii", "replace") or "0",
                "header_offset": offset,
                "data_offset": data_offset,
                "expected_bytes": size,
                "available_bytes": available,
                "complete": complete,
                "mtime_unix_seconds": mtime,
            }
        )
        if not complete:
            break
        offset = data_offset + ((size + TAR_BLOCK_SIZE - 1) // TAR_BLOCK_SIZE) * TAR_BLOCK_SIZE
    return members


def safe_label(name: str) -> str:
    basename = Path(name).name
    label = re.sub(r"[^A-Za-z0-9._-]+", "_", basename).strip("._")
    return label[:80] or "unnamed"


def save_candidate_fragments(
    root: Path,
    index: int,
    result: dict[str, Any],
    compressed: bytes,
    decompressed: bytes,
) -> None:
    candidate_dir = root / f"candidate-{index:04d}-offset-{result['offset']}"
    candidate_dir.mkdir(parents=True, exist_ok=False)
    if compressed:
        path = candidate_dir / "accepted-compressed-prefix.gz"
        path.write_bytes(compressed)
        os.chmod(path, 0o600)
    if decompressed:
        path = candidate_dir / "decompressed-prefix.bin"
        path.write_bytes(decompressed)
        os.chmod(path, 0o600)
    for member_index, member in enumerate(result["tar_members"]):
        start = member["data_offset"]
        end = start + member["available_bytes"]
        member_bytes = decompressed[start:end]
        state = "complete" if member["complete"] else "partial"
        member_path = candidate_dir / f"member-{member_index:03d}-{safe_label(member['name'])}.{state}"
        member_path.write_bytes(member_bytes)
        os.chmod(member_path, 0o600)
        member["saved_as"] = str(member_path.relative_to(root))
        if member["name"].endswith("eeg.data") and member_bytes:
            aligned_size = len(member_bytes) - (len(member_bytes) % EEG_FRAME_SIZE)
            if aligned_size and aligned_size != len(member_bytes):
                aligned_path = candidate_dir / f"member-{member_index:03d}-eeg.frame-aligned.bin"
                aligned_path.write_bytes(member_bytes[:aligned_size])
                os.chmod(aligned_path, 0o600)
                member["frame_aligned_saved_as"] = str(aligned_path.relative_to(root))
                member["frame_aligned_bytes"] = aligned_size


def analyze_candidate(
    raw_image: mmap.mmap,
    offset: int,
    *,
    chunk_size: int,
    max_input_bytes: int,
    max_output_bytes: int,
) -> tuple[dict[str, Any], bytes, bytes]:
    decompressor = zlib.decompressobj(16 + zlib.MAX_WBITS)
    cursor = offset
    input_limit = min(len(raw_image), offset + max_input_bytes)
    accepted_end = offset
    decompressed = bytearray()
    status = "input-limit"
    error: str | None = None

    while cursor < input_limit:
        chunk_end = min(input_limit, cursor + chunk_size)
        chunk = raw_image[cursor:chunk_end]
        try:
            produced = decompressor.decompress(chunk)
        except zlib.error as exc:
            status = "decompression-error"
            error = str(exc)
            break
        consumed = len(chunk) - len(decompressor.unused_data)
        accepted_end = cursor + consumed
        if len(decompressed) + len(produced) > max_output_bytes:
            status = "output-limit"
            error = f"decompressed data exceeded {max_output_bytes} bytes"
            break
        decompressed.extend(produced)
        cursor = accepted_end
        if decompressor.eof:
            status = "complete"
            break
        if consumed == 0:
            status = "no-progress"
            break

    compressed = bytes(raw_image[offset:accepted_end])
    decompressed_bytes = bytes(decompressed)
    members = parse_tar_prefix(decompressed_bytes)
    result: dict[str, Any] = {
        "offset": offset,
        "status": status,
        "gzip_eof": decompressor.eof,
        "accepted_compressed_prefix_bytes": len(compressed),
        "accepted_compressed_prefix_sha256": sha256_bytes(compressed),
        "decompressed_prefix_bytes": len(decompressed_bytes),
        "decompressed_prefix_sha256": sha256_bytes(decompressed_bytes),
        "valid_initial_tar_header": bool(members and members[0]["header_offset"] == 0),
        "tar_member_count": len(members),
        "tar_members": members,
    }
    if error:
        result["error"] = error
    return result, compressed, decompressed_bytes


def scan_image(
    image: Path,
    *,
    fragments_dir: Path | None = None,
    chunk_size: int = 4096,
    max_input_bytes: int = 256 * 1024 * 1024,
    max_output_bytes: int = 256 * 1024 * 1024,
) -> dict[str, Any]:
    if chunk_size <= 0 or max_input_bytes <= 0 or max_output_bytes <= 0:
        raise ValueError("chunk and limit values must be positive")
    if fragments_dir is not None:
        fragments_dir.mkdir(parents=True, exist_ok=False)

    candidates: list[dict[str, Any]] = []
    seen_decompressed: dict[str, int] = {}
    with image.open("rb") as handle:
        with mmap.mmap(handle.fileno(), length=0, access=mmap.ACCESS_READ) as raw_image:
            offsets = []
            search_from = 0
            while True:
                offset = raw_image.find(GZIP_MAGIC, search_from)
                if offset < 0:
                    break
                offsets.append(offset)
                search_from = offset + 1
            for index, offset in enumerate(offsets, start=1):
                result, compressed, decompressed = analyze_candidate(
                    raw_image,
                    offset,
                    chunk_size=chunk_size,
                    max_input_bytes=max_input_bytes,
                    max_output_bytes=max_output_bytes,
                )
                digest = result["decompressed_prefix_sha256"]
                if decompressed and digest in seen_decompressed:
                    result["duplicate_of_offset"] = seen_decompressed[digest]
                elif decompressed:
                    seen_decompressed[digest] = offset
                if fragments_dir is not None and (compressed or decompressed):
                    save_candidate_fragments(fragments_dir, index, result, compressed, decompressed)
                candidates.append(result)

    return {
        "format": "dreem-gzip-tar-raw-scan-v1",
        "image": image.name,
        "image_bytes": image.stat().st_size,
        "gzip_signature_count": len(candidates),
        "valid_initial_tar_count": sum(item["valid_initial_tar_header"] for item in candidates),
        "complete_gzip_count": sum(item["gzip_eof"] for item in candidates),
        "limits": {
            "chunk_bytes": chunk_size,
            "max_input_bytes_per_candidate": max_input_bytes,
            "max_output_bytes_per_candidate": max_output_bytes,
        },
        "candidates": candidates,
        "warning": "Only gzip_eof=true denotes a complete contiguous gzip stream; validate all recovered members independently.",
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("image", type=Path, help="raw image to scan (read only)")
    parser.add_argument("--output", type=Path, help="write the JSON report to this path")
    parser.add_argument("--fragments-dir", type=Path, help="new directory for recovered prefixes and members")
    parser.add_argument("--chunk-bytes", type=int, default=4096)
    parser.add_argument("--max-input-bytes", type=int, default=256 * 1024 * 1024)
    parser.add_argument("--max-output-bytes", type=int, default=256 * 1024 * 1024)
    args = parser.parse_args(argv)

    if not args.image.is_file():
        parser.error(f"image does not exist or is not a file: {args.image}")
    try:
        report = scan_image(
            args.image,
            fragments_dir=args.fragments_dir,
            chunk_size=args.chunk_bytes,
            max_input_bytes=args.max_input_bytes,
            max_output_bytes=args.max_output_bytes,
        )
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    rendered = json.dumps(report, indent=2, sort_keys=True) + "\n"
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(rendered, encoding="utf-8")
        os.chmod(args.output, 0o600)
    sys.stdout.write(rendered)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
