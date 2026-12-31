"""Share a file that another dataset already holds, instead of downloading it again.

Two hosted datasets that pin the same repository at the same state list the same files under the
same object ids: KNIGHT's CT volumes are KiTS23's. Such a file is hard-linked (copied where the
file system cannot link), then checked against the checksum its publisher gives, exactly as a
download is. A file without a published checksum is never shared, because nothing would show that
it is the same.
"""

from __future__ import annotations

import contextlib
import os
import shutil
import threading
from collections.abc import Iterable
from pathlib import Path
from typing import Any

from radget.cohort import manifests
from radget.cohort.dataset_manifests import resolve
from radget.cohort.layout import object_relpath
from radget.fetching.placement import Fetcher, Placed, stored_path
from radget.hashing import md5_and_sha256, remove_link, sha256
from radget.registry import Dataset, Repository

type Place = tuple[Path, str]  # another dataset's images folder, and one of its groups


def places(ds: Dataset, others: Iterable[Dataset], root: Path | str | None) -> list[Place]:
    """Where the other datasets under the same root would hold a file that ds lists.

    Only the groups that they take from one of ds's repositories, pinned at the same state, can.
    """
    pins = {_pin(repository) for repository in ds.repositories}
    found: list[Place] = []
    for other in others:
        same = {repository.key for repository in other.repositories if _pin(repository) in pins}
        if same and other.dataset_id != ds.dataset_id:
            images = resolve(other, root=root)[1].images
            found += [(images, group.name) for group in other.groups if group.repository in same]
    return found


def held(row: dict[str, str], where: Iterable[Place]) -> Path | None:
    """The first of these places' copies of a row's file that has its size, or None.

    Its content is checked when it is shared. A file without a published checksum is never one.
    """
    if not manifests.published_checksum(row):
        return None
    for images, group in where:
        file = images / object_relpath(group, row["object_id"]) / row["stored_name"]
        with contextlib.suppress(OSError):  # a folder that this user may not enter
            if file.is_file() and file.stat().st_size == int(row["bytes"]):
                return file
    return None


def _pin(repository: Repository) -> tuple[Any, ...]:
    """What makes two repositories the same: everything but the name an entry gives them."""
    return (repository.host, repository.name, repository.revision, repository.files)


class SharingFetcher:
    """A fetcher that first looks among the files other datasets hold, then downloads.

    shared counts the objects it did not have to download.
    """

    def __init__(self, inner: Fetcher, where: list[Place]) -> None:
        self.inner = inner
        self.where = where
        self.shared = 0
        self.release = inner.release
        self.ledger_header = inner.ledger_header
        self.failed_header = inner.failed_header
        self.resumable = bool(getattr(inner, "resumable", False))
        self._count = threading.Lock()

    def fetch(self, row: dict[str, str], part: Path) -> Placed:
        """Share the row's file if another dataset holds it and it checks out, else download it."""
        source = held(row, self.where)
        placed = _share(row, source, part) if source is not None else None
        if placed is None:
            _drop_links(part)
            return self.inner.fetch(row, part)
        with self._count:
            self.shared += 1
        return placed

    def ledger_row(
        self, row: dict[str, str], placed: Placed, now: str, job: str
    ) -> tuple[str, ...]:
        """The ledger line of a placed object, the same as for a download."""
        return self.inner.ledger_row(row, placed, now, job)

    def failed_row(self, row: dict[str, str], error: str) -> tuple[str, ...]:
        """The failed-list line of an object."""
        return self.inner.failed_row(row, error)


def _drop_links(part: Path) -> None:
    """Remove a file that is linked elsewhere, left by a run killed while it shared one.

    A download that went on from it would write into the other dataset's file.
    """
    for leftover in part.iterdir():
        if leftover.is_file() and leftover.stat().st_nlink > 1:
            remove_link(leftover)


def _share(row: dict[str, str], source: Path, part: Path) -> Placed | None:
    """Link or copy source into part and check it.

    None when it cannot be read, or is not the published file: then it is downloaded.
    """
    target = stored_path(row, part)
    for leftover in part.iterdir():  # of an interrupted download, which is not needed now
        remove_link(leftover, source)
    try:
        try:
            os.link(source, target)
        except OSError:  # another file system, or one without hard links
            shutil.copyfile(source, target)
        digest = _published(row, target)
    except OSError:
        digest = None
    if digest is None:
        remove_link(target, source)
        return None
    return Placed(1, int(row["bytes"]), digest)


def _published(row: dict[str, str], file: Path) -> str | None:
    """The sha256 of a file that has the row's size and checksums, else None."""
    if file.stat().st_size != int(row["bytes"]):
        return None
    md5, digest = md5_and_sha256(file) if row.get("md5") else ("", sha256(file))
    return digest if manifests.has_checksums(row, file, md5=md5, sha256=digest) else None
