#!/usr/bin/env python3
"""Verify release checksums and the stock firmware without extracting it."""
from __future__ import annotations
import argparse
import bz2
import gzip
import hashlib
import io
import json
from pathlib import Path
import tarfile

STOCK_NAME = 'firmware_FEMTO_4.7.11_production.tar.bz2'
STOCK_BYTES = 25636230
STOCK_SHA256 = '6e6356b51cf197a63fc73acfd7580e5f009c97569d6e716d82767ef13c15f17d'

def sha256(path):
    with Path(path).open('rb') as source:
        return hashlib.file_digest(source, 'sha256').hexdigest()

def verify_firmware(path):
    path = Path(path)
    if path.stat().st_size != STOCK_BYTES or sha256(path) != STOCK_SHA256:
        raise ValueError('Stock firmware size or SHA-256 differs from the retained vendor archive')
    raw = bz2.decompress(path.read_bytes())
    with tarfile.open(fileobj=io.BytesIO(raw), mode='r:') as outer:
        members = outer.getmembers()
        if len(members) != 4 or {m.name.removeprefix('./') for m in members} != {'INSTALL','zImage','imx6ul-nano.dtb','rootfs.tar.gz'}:
            raise ValueError('Unexpected outer firmware entries')
        root = next(m for m in members if m.name.removeprefix('./') == 'rootfs.tar.gz')
        stream = outer.extractfile(root)
        if stream is None:
            raise ValueError('Missing root filesystem data')
        inner = gzip.decompress(stream.read())
    with tarfile.open(fileobj=io.BytesIO(inner), mode='r:') as archive:
        entries = archive.getmembers()
        for item in entries:
            if item.isfile():
                data = archive.extractfile(item)
                if data is None or len(data.read()) != item.size:
                    raise ValueError('Incomplete root filesystem member')
    return {'bytes': STOCK_BYTES, 'sha256': STOCK_SHA256, 'rootfs_members': len(entries), 'compression_integrity': 'passed'}

def verify_release(root):
    root = Path(root).resolve()
    manifest = json.loads((root/'MANIFEST.json').read_text(encoding='utf-8'))
    for entry in manifest['files']:
        path = (root/entry['path']).resolve()
        if not path.is_relative_to(root):
            raise ValueError('Unsafe manifest path')
        if path.stat().st_size != entry['bytes'] or sha256(path) != entry['sha256']:
            raise ValueError('Checksum mismatch: '+entry['path'])
    return len(manifest['files'])

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument('--firmware-only', action='store_true')
    args = parser.parse_args()
    try:
        if not args.firmware_only:
            print('Release files verified:', verify_release(args.root))
        print(json.dumps(verify_firmware(args.root/'firmware'/STOCK_NAME), indent=2))
        print('Integrity verified. This does NOT verify headset compatibility or authorize installation.')
    except (OSError, ValueError, KeyError, tarfile.TarError, EOFError) as exc:
        parser.exit(1, str(exc)+'\n')

if __name__ == '__main__':
    main()
