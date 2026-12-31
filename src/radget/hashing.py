"""Checksums, folder statistics and read-only placement, shared by every source."""

from __future__ import annotations

import contextlib
import hashlib
import os
import shutil
import stat
import sys
from collections.abc import Iterator
from pathlib import Path
from typing import IO

BLOCK = 1 << 20
# a file mode with every write permission taken out
NO_WRITE = ~(stat.S_IWUSR | stat.S_IWGRP | stat.S_IWOTH)


def blocks(stream: IO[bytes]) -> Iterator[bytes]:
    """What is left of a binary stream, BLOCK bytes at a time."""
    return iter(lambda: stream.read(BLOCK), b"")


def sha256(path: Path) -> str:
    """The sha256 of a file, in hex."""
    digest = hashlib.sha256()
    with open(path, "rb") as fh:
        for block in blocks(fh):
            digest.update(block)
    return digest.hexdigest()


def md5_and_sha256(path: Path) -> tuple[str, str]:
    """The md5 and sha256 of a file, in hex, reading it once."""
    md5_digest, sha256_digest = hashlib.md5(usedforsecurity=False), hashlib.sha256()
    with open(path, "rb") as fh:
        for block in blocks(fh):
            md5_digest.update(block)
            sha256_digest.update(block)
    return md5_digest.hexdigest(), sha256_digest.hexdigest()


def git_blob_sha1(path: Path) -> str:
    """The id git gives a file's content, in hex: the sha1 of "blob <size>", a NUL and the content.

    GitHub and Hugging Face list it for every file kept in git itself, so it shows that a copy is
    the published one.
    """
    digest = hashlib.sha1(usedforsecurity=False)
    digest.update(b"blob %d\0" % path.stat().st_size)
    with open(path, "rb") as fh:
        for block in blocks(fh):
            digest.update(block)
    return digest.hexdigest()


def folder_stats(path: Path) -> tuple[int, int]:
    """The number of files directly in a folder, links not counted, and their total bytes."""
    files = size = 0
    with os.scandir(path) as entries:
        for entry in entries:
            if entry.is_file(follow_symlinks=False):
                files += 1
                size += entry.stat(follow_symlinks=False).st_size
    return files, size


def make_read_only(folder: Path) -> None:
    """Remove write permission from a folder and the files directly in it."""
    with os.scandir(folder) as entries:
        for entry in entries:
            os.chmod(entry.path, entry.stat(follow_symlinks=False).st_mode & NO_WRITE)
    os.chmod(folder, os.stat(folder).st_mode & NO_WRITE)


def remove_link(file: Path, source: Path | None = None) -> None:
    """Remove a file, if it is there, that may be a hard link to source.

    Windows removes no read-only file, and links share their mode. So there the file is made
    writable first, and source then gets back the mode it had.
    """
    if sys.platform != "win32":
        file.unlink(missing_ok=True)
        return
    mode = source.stat().st_mode if source is not None else None
    with contextlib.suppress(FileNotFoundError):
        os.chmod(file, stat.S_IWRITE)
        file.unlink()
    if source is not None and mode is not None:
        os.chmod(source, mode)


def remove_read_only(folder: Path) -> None:
    """Give back write permission inside a placed folder, then remove it.

    Links are neither followed nor changed: only the link itself is removed. A file that another
    dataset shares (a hard link, see cohort.reuse) keeps its mode, as the mode is shared too.
    Windows cannot remove a read-only file, so there it is changed.
    """
    for entry in [folder, *folder.rglob("*")]:
        if entry.is_symlink():
            continue
        status = entry.stat()
        shared = stat.S_ISREG(status.st_mode) and status.st_nlink > 1
        if not shared or sys.platform == "win32":
            os.chmod(entry, status.st_mode | stat.S_IWUSR)
    shutil.rmtree(folder)
