"""Fetch one object of a manifest and put it in place, the same way for every source.

An object is downloaded into <folder>.partial and checked there: its files, its bytes and the
source's checksum. Only then is it renamed to <folder> and made read-only, and it is never changed
after that. So a run can be stopped and repeated at any time. A placed object is skipped, and a
leftover .partial folder is started again.
"""

from __future__ import annotations

import os
import shutil
import stat
import sys
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import NamedTuple, Protocol

from radget.errors import AccessRefused, RateLimited, Stopped, long_path_hint
from radget.fetching import locking
from radget.fetching.partial_file import version_file
from radget.hashing import folder_stats, make_read_only

LONGEST_PAUSE = 60  # seconds between two attempts, unless the source asks for more


# ----------------------------------------------------------------------
# What a source provides
# ----------------------------------------------------------------------


class TransferFailed(Exception):
    """One attempt at one object failed.

    The message says how, and holds no identifiers. retry=False means that another attempt would
    fail in the same way, as when a checksum differs from a pin. wait is how many seconds the source
    asked radget to wait before another attempt.
    """

    def __init__(self, message: str, *, retry: bool = True, wait: float = 0.0) -> None:
        super().__init__(message)
        self.retry = retry
        self.wait = wait

    @classmethod
    def of(cls, e: Exception) -> TransferFailed:
        """A failure made from a source's error. It keeps the wait a rate limit asks for."""
        return cls(str(e), wait=e.retry_after if isinstance(e, RateLimited) else 0.0)


def free_space(folder: Path) -> tuple[int, Path]:
    """The free bytes of the disk that a folder is or will be on, and the part that exists."""
    there = next(one for one in (folder, *folder.parents) if one.exists())
    return shutil.disk_usage(there).free, there


def stored_path(row: dict[str, str], part: Path) -> Path:
    """Where the file of a manifest row is written: part/<stored_name>.

    Raises:
        TransferFailed: the name is empty or leads out of part, so nothing is written.
    """
    dest = part / row["stored_name"]
    if dest.resolve().parent != part.resolve():
        raise TransferFailed("the manifest's stored_name is not a plain file name", retry=False)
    return dest


@dataclass(frozen=True)
class Placed:
    """What a fetcher put into the .partial folder."""

    files: int
    bytes: int
    sha256: str = ""


class Fetcher(Protocol):
    """How one source fetches one manifest row into a folder.

    With resumable = True, the object is one file from a server that serves byte ranges, and its
    partial file is kept between attempts. A fetcher that gets several objects in one transfer also
    has two methods. plan(rows, area, stop) is told which objects a run is about to fetch. finish()
    is called when the run ends, however it ends.
    """

    release: str
    ledger_header: tuple[str, ...]
    failed_header: tuple[str, ...]

    def fetch(self, row: dict[str, str], part: Path) -> Placed:
        """Fill part with the object. Raise TransferFailed if it does not check out."""
        ...

    def ledger_row(
        self, row: dict[str, str], placed: Placed, now: str, job: str
    ) -> tuple[str, ...]:
        """The ledger line of a placed object."""
        ...

    def failed_row(self, row: dict[str, str], error: str) -> tuple[str, ...]:
        """The failed-list line of an object. Its first column is the object id."""
        ...


Record = Callable[[dict[str, str], Placed], None]


# ----------------------------------------------------------------------
# One object
# ----------------------------------------------------------------------


class Outcome(NamedTuple):
    """How placing one object ended."""

    status: str  # ok, skipped, failed or stopped
    placed: Placed | None = None  # what was placed, when ok
    error: str = ""  # why, when failed


@dataclass(frozen=True)
class _Job:
    """One object to place, and what is needed to fetch and record it."""

    row: dict[str, str]
    final: Path
    fetcher: Fetcher
    stop: threading.Event
    record: Record

    @property
    def part(self) -> Path:
        """The folder the object downloads into."""
        return self.final.with_name(self.final.name + ".partial")


class _Failure(NamedTuple):
    """Why one attempt at one object did not place it."""

    error: str
    retry: bool = True
    wait: float = 0.0  # the least number of seconds the source asked for


def place(
    row: dict[str, str],
    area: Path,
    fetcher: Fetcher,
    retries: int,
    stop: threading.Event,
    record: Record,
) -> Outcome:
    """Fetch one object into area/<relpath> while holding its lock.

    Args:
        row: the manifest row.
        area: the folder relpaths start from.
        fetcher: the source's fetcher.
        retries: the number of attempts.
        stop: once it is set, nothing new is started.
        record: called as record(row, placed) right after the rename. It writes the ledger line.

    Returns:
        The status (ok, skipped, failed or stopped), what was placed and the error.
    """
    final = area / row["relpath"]
    if _holds_something(final):
        return Outcome("skipped")
    if stop.is_set():
        return Outcome("stopped")
    with locking.held(final.with_name(final.name + ".lock")) as ours:
        if not ours:
            return Outcome(
                "failed",
                error="another radget run is fetching it: run this again when that one has ended",
            )
        if _holds_something(final):  # that run finished it between the two looks
            return Outcome("skipped")
        if final.is_dir():  # emptied since it was placed: fetched again
            _remove_empty(final)
        job = _Job(row=row, final=final, fetcher=fetcher, stop=stop, record=record)
        return _fetch_into(job, retries)


def _remove_empty(folder: Path) -> None:
    """Remove an empty folder that may be read-only, which Windows would not remove."""
    if sys.platform == "win32":
        os.chmod(folder, stat.S_IWRITE)
    folder.rmdir()


def _holds_something(folder: Path) -> bool:
    return folder.is_dir() and any(folder.iterdir())


def _fetch_into(job: _Job, retries: int) -> Outcome:
    """Try up to retries times to place an object whose lock the caller holds."""
    resumes = bool(getattr(job.fetcher, "resumable", False))
    error = ""
    for attempt in range(1, retries + 1):
        prepare(job.part, job.row.get("stored_name", "") if resumes else "")
        try:
            result = _attempt(job)
        except Stopped:
            shutil.rmtree(job.part, ignore_errors=True)
            return Outcome("stopped")
        if not isinstance(result, _Failure):
            why = _move_into_place(job, result)
            if not why:
                return Outcome("ok", result)
            result = _Failure(why)
        error = result.error
        if not result.retry or job.stop.is_set() or attempt == retries:
            break
        time.sleep(max(float(min(LONGEST_PAUSE, 5 * attempt)), result.wait))
    if not resumes:
        shutil.rmtree(job.part, ignore_errors=True)
    return Outcome("failed", error=error)


def _attempt(job: _Job) -> Placed | _Failure:
    """Fetch once into the .partial folder.

    Returns what was put there, or why the attempt failed. Stopped is not caught. An access refusal
    also sets the stop event.
    """
    try:
        return job.fetcher.fetch(job.row, job.part)
    except Stopped:
        raise
    except AccessRefused as e:
        # the credentials or the access tier are wrong for every object, not just this one
        job.stop.set()
        return _Failure(str(e), retry=False)
    except TransferFailed as e:
        return _Failure(str(e), e.retry, e.wait)
    except Exception as e:  # any other error is this object's failure, never a lost ledger line
        hint = long_path_hint(e)  # such a path is as long at the next attempt
        return _Failure(f"{type(e).__name__}: {e}{hint}", retry=not hint)


def _move_into_place(job: _Job, placed: Placed) -> str:
    """Check the .partial folder, rename it into place, make it read-only and record it.

    Returns "" when that is done. A folder that does not check out is removed, and the reason is
    returned.
    """
    part = job.part
    files, size = folder_stats(part)
    if (files, size) == (placed.files, placed.bytes):
        os.rename(part, job.final)
        make_read_only(job.final)
        job.record(job.row, placed)
        return ""
    why = (
        f"the folder holds {files} files / {size} B, "
        f"not the {placed.files} / {placed.bytes} B fetched"
    )
    shutil.rmtree(part, ignore_errors=True)  # nothing in it can be resumed from
    return why


def prepare(part: Path, keep: str) -> None:
    """Leave an empty .partial folder.

    keep is the name of a resumable file, or "". That file and the note of its version are not
    removed.
    """
    if not keep or not part.is_dir():
        shutil.rmtree(part, ignore_errors=True)
        part.mkdir(parents=True)
        return
    kept = (keep, version_file(part / keep).name)
    for entry in part.iterdir():
        if entry.name not in kept:
            if entry.is_dir() and not entry.is_symlink():
                shutil.rmtree(entry)
            else:
                entry.unlink()
