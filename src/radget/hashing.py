"""Checksums, folder statistics and read-only placement, shared by every source."""

from __future__ import annotations

import hashlib
import os
import stat
from pathlib import Path

BLOCK = 1 << 20
NO_WRITE = ~(stat.S_IWUSR | stat.S_IWGRP | stat.S_IWOTH)


def sha256(path: Path) -> str:
    """Hex sha256 of a file."""
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for block in iter(lambda: fh.read(BLOCK), b""):
            h.update(block)
    return h.hexdigest()


def md5_and_sha256(path: Path) -> tuple[str, str]:
    """Hex md5 and sha256 of a file, read once."""
    m, s = hashlib.md5(usedforsecurity=False), hashlib.sha256()
    with open(path, "rb") as fh:
        for block in iter(lambda: fh.read(BLOCK), b""):
            m.update(block)
            s.update(block)
    return m.hexdigest(), s.hexdigest()


def folder_stats(path: Path) -> tuple[int, int]:
    """Number of regular files directly in a folder, and their total bytes."""
    n = size = 0
    with os.scandir(path) as it:
        for e in it:
            if e.is_file(follow_symlinks=False):
                n += 1
                size += e.stat(follow_symlinks=False).st_size
    return n, size


def make_read_only(folder: Path) -> None:
    """Remove write permission from a folder and the files directly in it."""
    with os.scandir(folder) as it:
        for e in it:
            os.chmod(e.path, e.stat(follow_symlinks=False).st_mode & NO_WRITE)
    os.chmod(folder, os.stat(folder).st_mode & NO_WRITE)
