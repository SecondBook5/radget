"""The file a download is writing: its content, its checksums and the version it comes from.

A resumable download keeps the file between attempts and runs. It notes the server's version of the
file beside it, so that the rest is only ever joined to that same version.
"""

from __future__ import annotations

import hashlib
import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from radget.errors import SourceError
from radget.hashing import blocks

RANGE = re.compile(r"^bytes (\d+)-(\d+)/(\d+|\*)$")


@dataclass(frozen=True)
class Fetched:
    """A downloaded file: its size and checksums."""

    bytes: int
    md5: str
    sha256: str


def continues(answer: Any, start: int) -> bool:
    """Whether an answer continues a file from byte start: 206, with a range from there."""
    match = RANGE.match(str(answer.headers.get("Content-Range", "")))
    partial = getattr(answer, "status", 200) == 206
    return partial and match is not None and int(match.group(1)) == start


def version_file(dest: Path) -> Path:
    """Where a resumable download notes which version of the file dest is a part of.

    The note is removed once dest is whole.
    """
    return dest.with_name(dest.name + ".version")


def version(answer: Any) -> str:
    """What names the version of the file in an answer: a strong ETag, else Last-Modified.

    Returns "" when there is neither, or when the value could not be sent back in a header.
    """
    etag = str(answer.headers.get("ETag") or "")
    if etag and not etag.startswith("W/"):
        name = etag
    else:
        name = str(answer.headers.get("Last-Modified") or "")
    return name if name.isascii() and name.isprintable() else ""  # it must fit in a request header


def _readable(note: Path) -> bool:
    """Whether a version note holds something that version() gives, or is not there."""
    try:
        text = note.read_bytes()
    except FileNotFoundError:
        return True
    return text.isascii() and text.decode("ascii").isprintable()


class PartialFile:
    """The destination file of one download call, over all its attempts.

    For each attempt, call read_back, then receive with the server's answer, then complete. After a
    failed attempt, call discard_after.
    """

    def __init__(self, dest: Path, resume: bool) -> None:
        self.dest = dest
        self.resume = resume
        self.note = version_file(dest)
        self.created = False  # whether this download made dest
        self.start = 0  # bytes dest held when the current attempt began
        self._start_over()

    def _start_over(self) -> None:
        """Forget what has been hashed and counted."""
        self.md5 = hashlib.md5(usedforsecurity=False)
        self.sha256 = hashlib.sha256()
        self.size = 0

    def drop_if_note_is_damaged(self) -> None:
        """Remove dest too when its note cannot be read, so that the download starts afresh."""
        if self.resume and not _readable(self.note):  # a crash damaged it, and perhaps dest too
            self.dest.unlink(missing_ok=True)
            self.note.unlink()

    def read_back(self) -> dict[str, str]:
        """Hash what dest already holds. Return the headers that ask for only the rest."""
        self._start_over()
        if self.resume and self.dest.is_file():
            with open(self.dest, "rb") as fh:
                for block in blocks(fh):
                    self._add(block)
        self.start = self.size
        headers = {"Range": f"bytes={self.start}-"} if self.start else {}
        if self.start and self.note.is_file() and (noted := self.note.read_text(encoding="utf-8")):
            headers["If-Range"] = noted
        return headers

    def _add(self, block: bytes) -> None:
        self.md5.update(block)
        self.sha256.update(block)
        self.size += len(block)

    def receive(self, answer: Any) -> None:
        """Write an answer's body to dest: appended if the answer continues it, else from the start.

        Raises:
            SourceError: the body is not as long as its Content-Length says.
        """
        mode = "ab" if self.start and continues(answer, self.start) else "wb"
        if mode == "wb" and self.start:  # the server sent the whole file: start over
            self._start_over()
        length, before = answer.headers.get("Content-Length"), self.size
        self.created = self.created or not os.path.lexists(self.dest)
        with open(self.dest, mode) as fh:
            if self.resume and mode == "wb":  # now that dest is empty: never of another version
                self.note.write_text(version(answer), encoding="utf-8")
            for block in blocks(answer):
                fh.write(block)
                self._add(block)
        received = self.size - before
        # the connection can close early, without an error
        if length is not None and received != int(length):
            raise SourceError(f"cut off after {received} of {length} bytes")

    def complete(self) -> Fetched:
        """The size and checksums of the whole file. Removes a resumable download's note."""
        if self.resume:
            self.note.unlink(missing_ok=True)
        return Fetched(self.size, self.md5.hexdigest(), self.sha256.hexdigest())

    def discard_after(self, error: Exception) -> None:
        """After a failed attempt, remove dest unless a later attempt or run can use it."""
        too_long = isinstance(error, SourceError) and error.code == 416
        if (self.created and not self.resume) or (self.resume and too_long):
            self.dest.unlink(missing_ok=True)
