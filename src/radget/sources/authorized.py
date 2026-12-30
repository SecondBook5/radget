"""Authorized datasets: files that only their owner gives out, or that no public address serves.

radget never fetches them. It says where to ask, and `radget import <dataset> <folder>` files what
the user was given: every file is hashed, put in a group by its path, copied and checked (see
cohort.folder_import). The names of such files can carry identifiers, so messages give object ids
and counts, and the paths stay in the private shards.
"""

from __future__ import annotations

from collections.abc import Iterable
from pathlib import Path
from typing import Any

from radget.cohort import manifests
from radget.cohort.layout import object_relpath
from radget.errors import AccessRefused, ConfigError
from radget.fetching.placement import Placed, TransferFailed
from radget.registry import Dataset, Obtain
from radget.sources.common import FileFetcher, manifest_row, safe_ext, url_object_id
from radget.sources.manual import Local, place_copy

COLUMNS = [*manifests.COLUMNS, "file_name", "path"]
PUBLIC_NAMES = False  # the owner's own file names, which can carry identifiers


def _obtain(ds: Dataset) -> Obtain:
    if ds.obtain is None:
        raise ConfigError(f"{ds.dataset_id} is not an authorized dataset")
    return ds.obtain


def pinned_release(ds: Dataset) -> str:
    """The version the registry describes."""
    return _obtain(ds).version


def instructions(ds: Dataset) -> str:
    """Why radget does not fetch the dataset, how to get it, and what to run then."""
    obtain = _obtain(ds)
    return (
        f"{ds.dataset_id} is not downloaded by radget. {obtain.how} See {obtain.url}. Then run "
        f"radget import {ds.dataset_id} <the folder you were given> --accept-licence"
    )


def build_images(ds: Dataset, out: Path, **_: Any) -> dict[str, Any]:
    """There is nothing to list: the manifest is written when the files are imported.

    Raises:
        AccessRefused: always, with how to get the files.
    """
    raise AccessRefused(instructions(ds))


def object_id(path: str, local: Local) -> str:
    """The id of an imported file: uuid5 of its sha256 and its path.

    So the same folder imported again changes nothing, and two files of the same content (an empty
    mask, say) stay two objects.
    """
    return url_object_id(f"sha256:{local.sha256}:{path}")


def rows(ds: Dataset, files: Iterable[tuple[str, str, Local]]) -> list[dict[str, Any]]:
    """The manifest rows of (path, group, hashed file)."""
    found = []
    for path, group, local in files:
        file_id = object_id(path, local)
        found.append(
            manifest_row(
                object_id=file_id,
                relpath=object_relpath(group, file_id),
                stored_name=file_id + safe_ext(path),
                group=group,
                size=local.bytes,
                md5=local.md5,
                sha256=local.sha256,
                version=pinned_release(ds),
                licence=ds.licence,
                file_name=path.rsplit("/", 1)[-1],
                path=path,
            )
        )
    return found


class Fetcher(FileFetcher):
    """Copies imported files, given by object id. It downloads nothing."""

    def __init__(self, release: str, sources: dict[str, Local] | None = None) -> None:
        super().__init__(release)
        self.sources = sources or {}

    def fetch(self, row: dict[str, str], part: Path) -> Placed:
        """Copy the row's file into part, checked against its hash."""
        source = self.sources.get(row["object_id"])
        if source is None:
            raise TransferFailed(
                "radget does not download this dataset: import your copy again (radget import)",
                retry=False,
            )
        return place_copy(row, source, part)


def fetcher(release: str, opts: Any) -> Fetcher:
    """The fetcher of a download run, which reports what is missing and fetches nothing."""
    return Fetcher(release)
