#!/usr/bin/env python3
"""Build the shareable ZIP from reviewed kit sources and exact vendor firmware.

Maintainer dependency: Python-Markdown. Runtime verification is standard-library
only. Never copy a populated private directory into a distribution.
"""
from __future__ import annotations
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import zipfile
from verify_bundle import STOCK_NAME, verify_firmware

ROOT = Path(__file__).resolve().parents[1]
TOP = {'README.md','GUIDE.md','VERIFICATION.md','LICENSE','NOTICE'}
FOLDERS = {'android','server','tools','tests','firmware'}
SUFFIXES = {'.py','.sh','.java','.xml','.md','.txt','.example','.json'}
EXCLUDED = {'private','build','dist','__pycache__','.venv','.git'}

def source_files():
    for path in sorted(ROOT.rglob('*')):
        if not path.is_file():
            continue
        rel = path.relative_to(ROOT)
        if rel.as_posix() == 'tools/build_release.py':
            continue
        if any(p in EXCLUDED for p in rel.parts):
            continue
        if len(rel.parts) == 1:
            if rel.name in TOP:
                yield path, rel.as_posix()
        elif rel.parts[0] in FOLDERS and path.suffix in SUFFIXES:
            yield path, rel.as_posix()

def render_guide(source):
    import markdown
    body = markdown.markdown(source, extensions=['fenced_code','tables','toc'])
    return ('''<!doctype html><html lang="en"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Dreem 2 self-hosted OTA setup guide</title>
<style>body{font:17px/1.6 system-ui,sans-serif;max-width:960px;margin:40px auto;padding:0 24px;color:#172c38}h1,h2,h3{line-height:1.25}h2{border-top:1px solid #ccd7dc;padding-top:24px;margin-top:40px}pre{padding:16px;background:#eef3f5;overflow:auto;border-radius:6px;font-size:14px}code{overflow-wrap:anywhere}table{border-collapse:collapse;display:block;overflow:auto}td,th{padding:9px 12px;border:1px solid #ccd7dc;text-align:left;vertical-align:top}blockquote{margin:20px 0;padding:8px 18px;border-left:4px solid #c87d21;background:#fff5e7}a{color:#075a94}@media print{body{font-size:11pt;margin:0;max-width:none}pre{white-space:pre-wrap;overflow-wrap:anywhere}h2,h3{break-after:avoid}table{display:table}a{color:inherit}}</style>
''' + body + '</html>').encode('utf-8')

def build(firmware, apk, output):
    verify_firmware(firmware)
    with zipfile.ZipFile(apk) as jar:
        if not {'AndroidManifest.xml','classes.dex'} <= set(jar.namelist()):
            raise ValueError('APK is missing its manifest or executable')
        if jar.testzip() is not None:
            raise ValueError('APK ZIP integrity failed')
    files = {name:path.read_bytes() for path,name in source_files()}
    if not TOP <= set(files):
        raise ValueError('Missing required kit documentation')
    files['firmware/'+STOCK_NAME] = Path(firmware).read_bytes()
    files['android/dist/dreem-ble-helper.apk'] = Path(apk).read_bytes()
    files['GUIDE.html'] = render_guide(files['GUIDE.md'].decode('utf-8'))
    for name,data in files.items():
        if name.endswith(('.md','.py','.sh','.java','.xml','.json','.txt','.html')):
            for forbidden in [b'-----BEGIN PRIVATE KEY-----', b'-----BEGIN RSA PRIVATE KEY-----', b'private-recovery.example.invalid', b'192.0.2.23', b'02:00:00:00:00:FE', b'private-legacy.example.invalid']:
                if forbidden in data:
                    raise ValueError('Private/lab marker found in '+name)
    commit = subprocess.check_output(['git','rev-parse','HEAD'], cwd=ROOT, text=True).strip()
    dirty = bool(subprocess.check_output(['git','status','--porcelain','--untracked-files=all'],cwd=ROOT,text=True).strip())
    if dirty:
        raise ValueError('Commit the reviewed source first; release builds require a clean worktree')
    manifest = {'format_version':1,'release':'2026-10-29','source_commit':commit,
        'files':[{'path':name,'bytes':len(data),'sha256':hashlib.sha256(data).hexdigest()} for name,data in sorted(files.items())]}
    files['MANIFEST.json'] = (json.dumps(manifest,indent=2)+'\n').encode()
    files['SHA256SUMS'] = ''.join(hashlib.sha256(data).hexdigest()+'  '+name+'\n' for name,data in sorted(files.items())).encode()
    output = Path(output)
    output.parent.mkdir(parents=True,exist_ok=True)
    with zipfile.ZipFile(output,'w',compression=zipfile.ZIP_DEFLATED,compresslevel=6) as archive:
        for name,data in sorted(files.items()):
            info = zipfile.ZipInfo('dreem-selfhosted-ota/'+name,date_time=(2026,10,29,0,0,0))
            info.compress_type = zipfile.ZIP_DEFLATED
            info.create_system = 3
            mode = 0o755 if name.endswith('.sh') else 0o644
            info.external_attr = (0o100000 | mode) << 16
            archive.writestr(info,data)
    with zipfile.ZipFile(output) as archive:
        if archive.testzip() is not None:
            raise ValueError('Built ZIP failed CRC test')
    digest = hashlib.sha256(output.read_bytes()).hexdigest()
    output.with_suffix(output.suffix+'.sha256').write_text(digest+'  '+output.name+'\n')
    (output.parent/'Dreem-selfhosted-OTA-guide.html').write_bytes(files['GUIDE.html'])
    print(json.dumps({'zip':str(output),'bytes':output.stat().st_size,'sha256':digest,'files':len(files),'source_commit':commit},indent=2))

if __name__ == '__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--firmware',type=Path,required=True)
    p.add_argument('--apk',type=Path,default=ROOT/'android/dist/dreem-ble-helper.apk')
    p.add_argument('--output',type=Path,required=True)
    a=p.parse_args()
    build(a.firmware,a.apk,a.output)
