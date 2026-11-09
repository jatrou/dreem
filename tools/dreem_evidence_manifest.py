#!/usr/bin/env python3
"""Create or verify a deterministic SHA-256 manifest for an evidence tree."""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import sys
import tempfile
from typing import Any


def sha256_stable_file(path: Path) -> tuple[int, str]:
    before = path.stat()
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    after = path.stat()
    if (before.st_size, before.st_mtime_ns) != (after.st_size, after.st_mtime_ns):
        raise ValueError(f"file changed while hashing: {path}")
    return after.st_size, digest.hexdigest()


def evidence_files(root: Path, excluded: Path | None = None) -> list[Path]:
    files = []
    for path in root.rglob("*"):
        if path.is_symlink():
            raise ValueError(f"evidence tree contains a symbolic link: {path}")
        if path.is_file() and (excluded is None or path.resolve() != excluded.resolve()):
            files.append(path)
    return sorted(files, key=lambda path: path.relative_to(root).as_posix())


def create_manifest(root: Path, excluded: Path | None = None) -> dict[str, Any]:
    root = root.resolve()
    if not root.is_dir():
        raise ValueError(f"evidence root is not a directory: {root}")
    entries = []
    for path in evidence_files(root, excluded):
        size, digest = sha256_stable_file(path)
        entries.append(
            {
                "path": path.relative_to(root).as_posix(),
                "bytes": size,
                "sha256": digest,
            }
        )
    return {
        "format": "dreem-evidence-file-manifest-v1",
        "generated_utc": datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z"),
        "root": ".",
        "file_count": len(entries),
        "files": entries,
    }


def write_manifest(path: Path, manifest: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary_name = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
    temporary = Path(temporary_name)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8", newline="\n") as handle:
            json.dump(manifest, handle, indent=2, sort_keys=True)
            handle.write("\n")
        os.chmod(temporary, 0o600)
        os.replace(temporary, path)
        os.chmod(path, 0o600)
    except Exception:
        temporary.unlink(missing_ok=True)
        raise


def verify_manifest(root: Path, manifest_path: Path) -> dict[str, Any]:
    root = root.resolve()
    manifest_path = manifest_path.resolve()
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    if manifest.get("format") != "dreem-evidence-file-manifest-v1":
        raise ValueError("unsupported evidence-manifest format")
    listed = manifest.get("files")
    if not isinstance(listed, list):
        raise ValueError("manifest files field is not a list")
    expected = {entry["path"]: entry for entry in listed}
    if len(expected) != len(listed):
        raise ValueError("manifest contains duplicate paths")
    actual_paths = {
        path.relative_to(root).as_posix(): path for path in evidence_files(root, manifest_path)
    }
    if set(expected) != set(actual_paths):
        raise ValueError(
            f"evidence file set differs: missing={sorted(set(expected) - set(actual_paths))!r}, "
            f"unexpected={sorted(set(actual_paths) - set(expected))!r}"
        )
    for relative, path in actual_paths.items():
        size, digest = sha256_stable_file(path)
        if size != expected[relative].get("bytes") or digest != expected[relative].get("sha256"):
            raise ValueError(f"evidence verification failed: {relative}")
    return {"verified": True, "file_count": len(actual_paths)}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path, help="evidence directory")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--output", type=Path, help="create this manifest")
    mode.add_argument("--verify", type=Path, metavar="MANIFEST", help="verify this manifest")
    args = parser.parse_args(argv)
    try:
        if args.output:
            manifest = create_manifest(args.root, args.output)
            write_manifest(args.output, manifest)
            result: dict[str, Any] = manifest
        else:
            result = verify_manifest(args.root, args.verify)
    except (OSError, ValueError, KeyError, json.JSONDecodeError) as exc:
        parser.error(str(exc))
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
