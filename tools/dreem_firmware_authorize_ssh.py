#!/usr/bin/env python3
"""Add recovery SSH support to a Dreem firmware bundle.

Archive members are copied without extracting the root filesystem. The only
default payload addition is ``/root/.ssh/authorized_keys``; the parent
directories are also emitted with explicit root ownership and mode 0700. An
optional late-boot init script can launch a separate, key-only recovery
Dropbear after the network services have initialized. The persistent variant
also launches a restartable, LAN-isolated BusyBox recovery shell.
"""

from __future__ import annotations

import argparse
import base64
import binascii
import copy
from dataclasses import dataclass
import hashlib
import io
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import sys
import tarfile
import tempfile


EXPECTED_OUTER_MEMBERS = {
    "INSTALL",
    "imx6ul-nano.dtb",
    "rootfs.tar.gz",
    "zImage",
}
AUTHORIZED_KEYS_PATH = "root/.ssh/authorized_keys"
LATE_DROPBEAR_PATH = "etc/init.d/S99dropbear-recovery"
DREEM_VERSION_PATH = "etc/dreem_version"
SECURE_DIRECTORIES = ("root", "root/.ssh")
DEFAULT_MTIME = 1_586_254_720  # 2020-04-07T10:12:00Z
LATE_DROPBEAR_SCRIPT = b"""#!/bin/sh

RECOVERY_LOG=/tmp/dropbear-recovery.log
RECOVERY_PORT=2222
RECOVERY_SHELL_PORT=2223

start_recovery() {
    # Leave the vendor daemon on port 22 untouched. This instance accepts only
    # public-key authentication and uses the persistent vendor host key.
    sleep 15
    /usr/sbin/dropbear \
        -F -E -s -g \
        -p "$RECOVERY_PORT" \
        -r /etc/dropbear/dropbear_ecdsa_host_key \
        >>"$RECOVERY_LOG" 2>&1 &

    # Dropbear 2019.78 on this image accepts TCP but stalls before its SSH
    # identification banner. Provide a one-shot shell for recovery. Network
    # policy permits this port only from the dedicated analysis host, and nc exits
    # after that first session.
    /usr/bin/nc -l -p "$RECOVERY_SHELL_PORT" -e /bin/sh \
        >>"$RECOVERY_LOG" 2>&1 &

}

case "$1" in
    start)
        start_recovery &
        ;;
    stop)
        ;;
esac

exit 0
"""
PERSISTENT_RECOVERY_SHELL_SCRIPT = b"""#!/bin/sh

RECOVERY_LOG=/tmp/dropbear-recovery.log
RECOVERY_PORT=2222
RECOVERY_SHELL_PORT=2224

persistent_recovery_shell() {
    while true; do
        /usr/bin/nc -l -p "$RECOVERY_SHELL_PORT" -e /bin/sh
        sleep 1
    done
}

start_recovery() {
    sleep 15
    /usr/sbin/dropbear \
        -F -E -s -g \
        -p "$RECOVERY_PORT" \
        -r /etc/dropbear/dropbear_ecdsa_host_key \
        >>"$RECOVERY_LOG" 2>&1 &

    # Owner-authorized local recovery shell. The network firewall restricts
    # this port to the dedicated analysis host. The loop recreates the listener
    # after every shell exits, so access survives disconnects and every reboot.
    persistent_recovery_shell >>"$RECOVERY_LOG" 2>&1 &

}

case "$1" in
    start)
        start_recovery &
        ;;
    stop)
        ;;
esac

exit 0
"""
VERSION_PATTERN = re.compile(r"^\d+\.\d+\.\d+\+[A-Z0-9_-]+$")
VERSION_LINE_PATTERN = re.compile(
    rb"^(Root version|Firmware version) : [^\r\n]+$",
    re.MULTILINE,
)


@dataclass(frozen=True)
class PublicKey:
    line: bytes
    algorithm: str
    fingerprint: str


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while chunk := handle.read(1024 * 1024):
            digest.update(chunk)
    return digest.hexdigest()


def normalized_member_name(name: str) -> str:
    normalized = str(PurePosixPath(name.removeprefix("./"))).rstrip("/")
    path = PurePosixPath(normalized)
    if not normalized or path.is_absolute() or ".." in path.parts:
        raise ValueError(f"unsafe archive member name: {name!r}")
    return normalized


def load_public_key(path: Path) -> PublicKey:
    lines = [line.strip() for line in path.read_bytes().splitlines() if line.strip()]
    if len(lines) != 1:
        raise ValueError("public key file must contain exactly one non-empty line")
    fields = lines[0].split()
    if len(fields) < 2:
        raise ValueError("public key must contain an algorithm and base64 key blob")
    try:
        algorithm = fields[0].decode("ascii")
        key_blob = base64.b64decode(fields[1], validate=True)
    except (UnicodeDecodeError, binascii.Error) as exc:
        raise ValueError("public key is not valid OpenSSH public-key text") from exc
    if not algorithm.startswith(("ssh-rsa", "ssh-ed25519", "ecdsa-sha2-")):
        raise ValueError(f"unsupported public-key algorithm: {algorithm}")
    if not key_blob:
        raise ValueError("public key blob is empty")
    digest = base64.b64encode(hashlib.sha256(key_blob).digest()).decode("ascii").rstrip("=")
    return PublicKey(lines[0] + b"\n", algorithm, f"SHA256:{digest}")


def directory_info(name: str, mtime: int) -> tarfile.TarInfo:
    info = tarfile.TarInfo(f"./{name}/")
    info.type = tarfile.DIRTYPE
    info.mode = 0o700
    info.uid = info.gid = 0
    info.uname = info.gname = "root"
    info.mtime = mtime
    return info


def authorized_key_info(size: int, mtime: int) -> tarfile.TarInfo:
    info = tarfile.TarInfo(f"./{AUTHORIZED_KEYS_PATH}")
    info.mode = 0o600
    info.uid = info.gid = 0
    info.uname = info.gname = "root"
    info.mtime = mtime
    info.size = size
    return info


def late_dropbear_info(size: int, mtime: int) -> tarfile.TarInfo:
    info = tarfile.TarInfo(f"./{LATE_DROPBEAR_PATH}")
    info.mode = 0o755
    info.uid = info.gid = 0
    info.uname = info.gname = "root"
    info.mtime = mtime
    info.size = size
    return info


def copy_member(destination: tarfile.TarFile, source: tarfile.TarFile, member: tarfile.TarInfo) -> None:
    info = copy.copy(member)
    if member.isfile():
        content = source.extractfile(member)
        if content is None:
            raise ValueError(f"cannot read archive member: {member.name}")
        destination.addfile(info, content)
    else:
        destination.addfile(info)


def rewrite_version_text(content: bytes, firmware_version: str) -> bytes:
    if not VERSION_PATTERN.fullmatch(firmware_version):
        raise ValueError(f"invalid firmware version: {firmware_version!r}")
    encoded_version = firmware_version.encode("ascii")

    def replacement(match: re.Match[bytes]) -> bytes:
        return match.group(1) + b" : " + encoded_version

    rewritten, count = VERSION_LINE_PATTERN.subn(replacement, content)
    if count != 2:
        raise ValueError(
            "version manifest must contain exactly one Root version and one Firmware version"
        )
    return rewritten


def patch_rootfs(
    source_path: Path,
    destination_path: Path,
    public_key: PublicKey,
    *,
    replace_existing: bool,
    late_dropbear_restart: bool,
    persistent_recovery_shell: bool,
    firmware_version: str | None,
) -> dict[str, object]:
    with tarfile.open(source_path, "r:gz") as source:
        members = source.getmembers()
        names = [normalized_member_name(member.name) for member in members]
        existing_key = AUTHORIZED_KEYS_PATH in names
        existing_late_dropbear = LATE_DROPBEAR_PATH in names
        version_entries = names.count(DREEM_VERSION_PATH)
        if existing_key and not replace_existing:
            raise ValueError(
                "rootfs already contains authorized_keys; use --replace-existing to replace it"
            )
        if late_dropbear_restart and existing_late_dropbear:
            raise ValueError(f"rootfs already contains {LATE_DROPBEAR_PATH}")
        if firmware_version is not None and version_entries != 1:
            raise ValueError(
                f"rootfs contains {version_entries} {DREEM_VERSION_PATH} entries"
            )
        mtime = max([DEFAULT_MTIME, *(int(member.mtime) for member in members)])
        existing_directories: dict[str, tarfile.TarInfo] = {}
        for name, member in zip(names, members, strict=True):
            if name not in SECURE_DIRECTORIES:
                continue
            if not member.isdir():
                raise ValueError(f"SSH parent path is not a directory: {name}")
            if member.uid != 0 or member.gid != 0 or member.mode & 0o022:
                raise ValueError(f"SSH parent directory has unsafe metadata: {name}")
            existing_directories[name] = member
        added_directories = sorted(set(SECURE_DIRECTORIES) - set(existing_directories))

        with tarfile.open(destination_path, "w:gz", format=tarfile.PAX_FORMAT) as destination:
            for name, member in zip(names, members, strict=True):
                if name == AUTHORIZED_KEYS_PATH:
                    continue
                if firmware_version is not None and name == DREEM_VERSION_PATH:
                    content = source.extractfile(member)
                    if content is None:
                        raise ValueError(f"cannot read archive member: {member.name}")
                    rewritten = rewrite_version_text(content.read(), firmware_version)
                    info = copy.copy(member)
                    info.size = len(rewritten)
                    destination.addfile(info, io.BytesIO(rewritten))
                    continue
                copy_member(destination, source, member)
            for directory in added_directories:
                destination.addfile(directory_info(directory, mtime))
            destination.addfile(
                authorized_key_info(len(public_key.line), mtime),
                io.BytesIO(public_key.line),
            )
            if late_dropbear_restart:
                recovery_script = (
                    PERSISTENT_RECOVERY_SHELL_SCRIPT
                    if persistent_recovery_shell
                    else LATE_DROPBEAR_SCRIPT
                )
                destination.addfile(
                    late_dropbear_info(len(recovery_script), mtime),
                    io.BytesIO(recovery_script),
                )
    return {
        "original_member_count": len(members),
        "modified_member_count": (
            len(members)
            - int(existing_key)
            + len(added_directories)
            + 1
            + int(late_dropbear_restart)
        ),
        "replaced_existing_authorized_keys": existing_key,
        "added_late_dropbear_restart": late_dropbear_restart,
        "added_persistent_recovery_shell": persistent_recovery_shell,
        "rewritten_firmware_version": firmware_version,
        "added_directory_entries": added_directories,
        "preserved_directory_entries": sorted(existing_directories),
    }


def extract_outer_members(
    source_path: Path,
    directory: Path,
) -> tuple[list[tarfile.TarInfo], dict[str, Path]]:
    infos: list[tarfile.TarInfo] = []
    paths: dict[str, Path] = {}
    with tarfile.open(source_path, "r:bz2") as source:
        for member in source.getmembers():
            name = normalized_member_name(member.name)
            if name in paths:
                raise ValueError(f"duplicate outer archive member: {name}")
            if name not in EXPECTED_OUTER_MEMBERS:
                raise ValueError(f"unexpected outer archive member: {name}")
            if not member.isfile():
                raise ValueError(f"outer archive member is not a regular file: {name}")
            content = source.extractfile(member)
            if content is None:
                raise ValueError(f"cannot read outer archive member: {name}")
            path = directory / name
            with path.open("wb") as output:
                shutil.copyfileobj(content, output)
            infos.append(copy.copy(member))
            paths[name] = path
    if set(paths) != EXPECTED_OUTER_MEMBERS:
        raise ValueError(
            f"outer archive missing members: {sorted(EXPECTED_OUTER_MEMBERS - set(paths))}"
        )
    return infos, paths


def write_outer_bundle(
    destination_path: Path,
    infos: list[tarfile.TarInfo],
    paths: dict[str, Path],
) -> None:
    with tarfile.open(destination_path, "w:bz2", format=tarfile.PAX_FORMAT) as destination:
        for original in infos:
            name = normalized_member_name(original.name)
            info = copy.copy(original)
            info.size = paths[name].stat().st_size
            with paths[name].open("rb") as content:
                destination.addfile(info, content)


def verify_bundle(
    path: Path,
    expected_key: PublicKey,
    *,
    expect_late_dropbear_restart: bool,
    expect_persistent_recovery_shell: bool,
    expected_firmware_version: str | None,
) -> dict[str, object]:
    with tempfile.TemporaryDirectory(prefix="dreem-verify-") as temp_name:
        _, paths = extract_outer_members(path, Path(temp_name))
        outer_members = {
            name: {"bytes": member.stat().st_size, "sha256": sha256_file(member)}
            for name, member in sorted(paths.items())
        }
        keys: list[tarfile.TarInfo] = []
        late_dropbear_entries: list[tarfile.TarInfo] = []
        version_entries: list[tarfile.TarInfo] = []
        directories: dict[str, tarfile.TarInfo] = {}
        with tarfile.open(paths["rootfs.tar.gz"], "r:gz") as rootfs:
            for member in rootfs.getmembers():
                name = normalized_member_name(member.name)
                if name == AUTHORIZED_KEYS_PATH:
                    keys.append(member)
                if name == LATE_DROPBEAR_PATH:
                    late_dropbear_entries.append(member)
                if name == DREEM_VERSION_PATH:
                    version_entries.append(member)
                if name in SECURE_DIRECTORIES and member.isdir():
                    directories[name] = member
            if len(keys) != 1:
                raise ValueError(f"modified rootfs contains {len(keys)} authorized_keys entries")
            key_info = keys[0]
            content = rootfs.extractfile(key_info)
            if content is None or content.read() != expected_key.line:
                raise ValueError("authorized_keys content mismatch")
            if (key_info.mode, key_info.uid, key_info.gid) != (0o600, 0, 0):
                raise ValueError("authorized_keys ownership or mode is unsafe")
            directory_modes: dict[str, str] = {}
            for name in SECURE_DIRECTORIES:
                info = directories.get(name)
                if (
                    info is None
                    or info.uid != 0
                    or info.gid != 0
                    or info.mode & 0o022
                ):
                    raise ValueError(f"unsafe or missing directory entry: {name}")
                directory_modes[f"/{name}"] = f"{info.mode:04o}"
            if expect_late_dropbear_restart:
                if len(late_dropbear_entries) != 1:
                    raise ValueError(
                        "modified rootfs does not contain exactly one late Dropbear init script"
                    )
                late_info = late_dropbear_entries[0]
                late_content = rootfs.extractfile(late_info)
                expected_script = (
                    PERSISTENT_RECOVERY_SHELL_SCRIPT
                    if expect_persistent_recovery_shell
                    else LATE_DROPBEAR_SCRIPT
                )
                if late_content is None or late_content.read() != expected_script:
                    raise ValueError("late Dropbear init script content mismatch")
                if (late_info.mode, late_info.uid, late_info.gid) != (0o755, 0, 0):
                    raise ValueError("late Dropbear init script ownership or mode is unsafe")
            elif late_dropbear_entries:
                raise ValueError("unexpected late Dropbear init script in modified rootfs")
            if expected_firmware_version is not None:
                if len(version_entries) != 1:
                    raise ValueError(
                        "modified rootfs does not contain exactly one version manifest"
                    )
                version_content = rootfs.extractfile(version_entries[0])
                if version_content is None:
                    raise ValueError("cannot read modified rootfs version manifest")
                version_bytes = version_content.read()
                rewritten_version = rewrite_version_text(
                    version_bytes,
                    expected_firmware_version,
                )
                if version_bytes != rewritten_version:
                    raise ValueError("rootfs firmware version mismatch")
        if expected_firmware_version is not None:
            install_content = paths["INSTALL"].read_bytes()
            rewritten_install = rewrite_version_text(
                install_content,
                expected_firmware_version,
            )
            if install_content != rewritten_install:
                raise ValueError("outer INSTALL firmware version mismatch")
    return {
        "outer_members": outer_members,
        "authorized_keys_path": f"/{AUTHORIZED_KEYS_PATH}",
        "authorized_keys_mode": "0600",
        "authorized_keys_owner": "0:0",
        "verified_directory_modes": directory_modes,
        "late_dropbear_restart_path": (
            f"/{LATE_DROPBEAR_PATH}" if expect_late_dropbear_restart else None
        ),
        "persistent_recovery_shell": expect_persistent_recovery_shell,
        "firmware_version": expected_firmware_version,
    }


def build_modified_firmware(
    source: Path,
    public_key_path: Path,
    destination: Path,
    *,
    manifest_path: Path,
    expected_sha256: str | None,
    replace_existing: bool,
    force: bool,
    late_dropbear_restart: bool = False,
    persistent_recovery_shell: bool = False,
    firmware_version: str | None = None,
) -> dict[str, object]:
    if persistent_recovery_shell and not late_dropbear_restart:
        raise ValueError("persistent recovery shell requires --late-dropbear-restart")
    if destination.exists() and not force:
        raise FileExistsError(f"destination already exists: {destination}")
    if manifest_path.exists() and not force:
        raise FileExistsError(f"manifest already exists: {manifest_path}")
    source_sha = sha256_file(source)
    if expected_sha256 and source_sha.lower() != expected_sha256.lower():
        raise ValueError(
            f"source SHA-256 mismatch: expected {expected_sha256.lower()}, got {source_sha}"
        )
    public_key = load_public_key(public_key_path)
    destination.parent.mkdir(parents=True, exist_ok=True)
    manifest_path.parent.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory(prefix="dreem-firmware-") as temp_name:
        temp = Path(temp_name)
        infos, paths = extract_outer_members(source, temp)
        original_hashes = {name: sha256_file(path) for name, path in sorted(paths.items())}
        if firmware_version is not None:
            paths["INSTALL"].write_bytes(
                rewrite_version_text(paths["INSTALL"].read_bytes(), firmware_version)
            )
        patched_rootfs = temp / "rootfs.modified.tar.gz"
        changes = patch_rootfs(
            paths["rootfs.tar.gz"],
            patched_rootfs,
            public_key,
            replace_existing=replace_existing,
            late_dropbear_restart=late_dropbear_restart,
            persistent_recovery_shell=persistent_recovery_shell,
            firmware_version=firmware_version,
        )
        paths["rootfs.tar.gz"] = patched_rootfs
        temporary_output = destination.with_name(f".{destination.name}.tmp")
        if temporary_output.exists():
            temporary_output.unlink()
        try:
            write_outer_bundle(temporary_output, infos, paths)
            verification = verify_bundle(
                temporary_output,
                public_key,
                expect_late_dropbear_restart=late_dropbear_restart,
                expect_persistent_recovery_shell=persistent_recovery_shell,
                expected_firmware_version=firmware_version,
            )
            os.replace(temporary_output, destination)
        finally:
            if temporary_output.exists():
                temporary_output.unlink()

    output_hashes = {
        name: details["sha256"]
        for name, details in verification["outer_members"].items()
    }
    expected_unchanged = EXPECTED_OUTER_MEMBERS - {"rootfs.tar.gz"}
    if firmware_version is not None:
        expected_unchanged.remove("INSTALL")
    unchanged = sorted(
        name for name in expected_unchanged if original_hashes[name] == output_hashes[name]
    )
    if set(unchanged) != expected_unchanged:
        raise ValueError("one or more non-rootfs payload members changed unexpectedly")

    manifest: dict[str, object] = {
        "operation": (
            "add-root-authorized-key-and-persistent-recovery-shell"
            if persistent_recovery_shell
            else (
                "add-root-authorized-key-and-late-dropbear-restart"
                if late_dropbear_restart
                else "add-root-authorized-key"
            )
        ),
        "source": {
            "path": source.name,
            "bytes": source.stat().st_size,
            "sha256": source_sha,
            "rootfs_sha256": original_hashes["rootfs.tar.gz"],
        },
        "output": {
            "path": destination.name,
            "bytes": destination.stat().st_size,
            "sha256": sha256_file(destination),
            "rootfs_sha256": output_hashes["rootfs.tar.gz"],
        },
        "public_key": {
            "algorithm": public_key.algorithm,
            "fingerprint": public_key.fingerprint,
        },
        "changes": {
            "added": [
                f"/{AUTHORIZED_KEYS_PATH}",
                *([f"/{LATE_DROPBEAR_PATH}"] if late_dropbear_restart else []),
            ],
            "verified_directories": [f"/{name}" for name in SECURE_DIRECTORIES],
            "unchanged_outer_members": unchanged,
            "modified": [
                *(["/INSTALL", f"/{DREEM_VERSION_PATH}"] if firmware_version else []),
            ],
            **changes,
        },
        "verification": verification,
    }
    temporary_manifest = manifest_path.with_name(f".{manifest_path.name}.tmp")
    temporary_manifest.write_text(
        json.dumps(manifest, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    os.replace(temporary_manifest, manifest_path)
    return manifest


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Add a root SSH public key to a Dreem firmware bundle."
    )
    parser.add_argument("source", type=Path)
    parser.add_argument("public_key", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--manifest", type=Path)
    parser.add_argument("--expected-sha256")
    parser.add_argument("--replace-existing", action="store_true")
    parser.add_argument(
        "--late-dropbear-restart",
        action="store_true",
        help="add a late-boot init script that starts Dropbear and an unauthenticated TCP/2223 shell after 15 seconds; requires external firewall isolation",
    )
    parser.add_argument(
        "--persistent-recovery-shell",
        action="store_true",
        help="restart the unauthenticated recovery shell on TCP/2224 after every session; requires --late-dropbear-restart and external firewall isolation",
    )
    parser.add_argument(
        "--firmware-version",
        help="rewrite Root/Firmware version in INSTALL and /etc/dreem_version",
    )
    parser.add_argument("--force", action="store_true")
    args = parser.parse_args(argv)
    manifest_path = args.manifest or args.output.with_suffix(args.output.suffix + ".json")
    try:
        manifest = build_modified_firmware(
            args.source,
            args.public_key,
            args.output,
            manifest_path=manifest_path,
            expected_sha256=args.expected_sha256,
            replace_existing=args.replace_existing,
            force=args.force,
            late_dropbear_restart=args.late_dropbear_restart,
            persistent_recovery_shell=args.persistent_recovery_shell,
            firmware_version=args.firmware_version,
        )
    except (FileNotFoundError, FileExistsError, ValueError, tarfile.TarError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(manifest, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
