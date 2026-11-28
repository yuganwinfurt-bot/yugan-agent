#!/usr/bin/env python3
"""Validate and unpack an Agent tar.gz before invoking its deployment driver."""

from __future__ import annotations

import gzip
import hashlib
import os
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path, PurePosixPath

MAX_BYTES = 64 * 1024 * 1024
MAX_MEMBERS = 200
TOP_FILES = {
    "agent_update.py",
    "manifest.json",
    "SHA256SUMS",
    "UPDATE_NOTES.md",
    "LOCAL_TEST_RESULTS.md",
    "preflight.sh",
    "deploy.sh",
    "rollback.sh",
}


def check_members(archive):
    """Reject every unsafe entry before extracting even the first file."""
    members, names, total = archive.getmembers(), set(), 0
    if not members or len(members) > MAX_MEMBERS:
        raise ValueError("Empty or oversized tar.gz member list")
    for item in members:
        name = item.name.rstrip("/") if item.isdir() else item.name
        parts = name.split("/")
        if (
            not name
            or PurePosixPath(name).is_absolute()
            or any(part in {"", ".", ".."} for part in parts)
            or "\\" in name
            or ":" in name
            or any(ord(char) < 32 or ord(char) == 127 for char in name)
            or name in names
        ):
            raise ValueError("Unsafe or duplicate archive path")
        names.add(name)
        if not (item.isfile() or item.isdir()) or item.linkname or item.issparse():
            raise ValueError("Archive links and special entries are forbidden")
        expected_mode = 0o755 if item.isdir() or name.endswith(".sh") else 0o644
        if item.mode != expected_mode:
            raise ValueError("Unexpected archive permissions: " + name)
        if item.size < 0 or (item.isdir() and item.size):
            raise ValueError("Invalid archive entry size")
        total += item.size
        if total > MAX_BYTES:
            raise ValueError("Archive exceeds the unpacked size limit")
        if item.isfile() and name not in TOP_FILES:
            if (
                not name.startswith("payload/src/yugan_agent/")
                or any(part.startswith(".") for part in parts)
                or PurePosixPath(name).suffix
                not in {".py", ".js", ".html", ".css", ".json", ".svg"}
            ):
                raise ValueError("Unexpected archive file: " + name)
    regular = {item.name for item in members if item.isfile()}
    directories = {item.name.rstrip("/") for item in members if item.isdir()}
    parents = {str(parent) for name in regular for parent in PurePosixPath(name).parents}
    if not directories <= parents or regular & parents:
        raise ValueError("Archive contains a file/directory collision or unused directory")
    return members


def check_gzip(path):
    with path.open("rb") as stream:
        magic = stream.read(2)
    if not path.name.endswith(".tar.gz") or magic != b"\x1f\x8b":
        raise ValueError("A real .tar.gz archive is required")
    size = 0
    with gzip.open(path, "rb") as stream:
        while chunk := stream.read(1024 * 1024):
            size += len(chunk)
            if size > MAX_BYTES:
                raise ValueError("Decompressed tar exceeds the size limit")


def verify_checksum(path):
    sidecar = Path(str(path) + ".sha256")
    expected = sidecar.read_text("ascii").strip()
    checksum = hashlib.sha256()
    with path.open("rb") as stream:
        while chunk := stream.read(1024 * 1024):
            checksum.update(chunk)
    checksum = checksum.hexdigest()
    if expected != checksum + "  " + path.name:
        raise ValueError("tar.gz SHA-256 verification failed")
    return checksum


def extract_checked(path, destination):
    check_gzip(path)
    with tarfile.open(path, "r:gz") as archive:
        members = check_members(archive)
        if destination.is_symlink():
            raise ValueError("Extraction destination may not be a symlink")
        if destination.exists() and any(destination.iterdir()):
            raise ValueError("Extraction requires an empty staging directory")
        destination.mkdir(parents=True, exist_ok=True, mode=0o700)
        root = destination.resolve()
        for item in members:
            target = root.joinpath(*PurePosixPath(item.name).parts)
            if not target.resolve().is_relative_to(root) or target.is_symlink():
                raise ValueError("Extraction path escapes the staging directory")
            if item.isdir():
                target.mkdir(parents=True, exist_ok=True, mode=0o755)
                os.chmod(target, 0o755)
                continue
            target.parent.mkdir(parents=True, exist_ok=True, mode=0o755)
            with archive.extractfile(item) as source, target.open("xb") as output:
                while chunk := source.read(1024 * 1024):
                    output.write(chunk)
            os.chmod(target, item.mode)
    return destination


def main(argv=None):
    args = list(sys.argv[1:] if argv is None else argv)
    if len(args) < 2 or args[1] not in {"inspect", "apply", "rollback"}:
        raise ValueError("Expected: archive.tar.gz inspect|apply|rollback [options]")
    path = Path(args[0]).resolve()
    verify_checksum(path)
    with tempfile.TemporaryDirectory(prefix="yugan-agent-update-") as folder:
        stage = extract_checked(path, Path(folder))
        # The driver checks SHA256SUMS and the manifest before touching any service.
        result = subprocess.run(
            [sys.executable, "-B", str(stage / "agent_update.py"), *args[1:]], check=False
        )
    return result.returncode


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (ValueError, OSError, EOFError, tarfile.TarError) as error:
        print("Archive check stopped: " + str(error), file=sys.stderr)
        raise SystemExit(1) from None
