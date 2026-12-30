"""Hosted datasets: files of outside repositories, each pinned to one state (see sources.hosts).

- A dataset names its repositories, and each group says which one its files are in and under which
  paths. So one manifest can hold the images from Hugging Face and the masks from GitHub, and
  `--groups` works across hosts. A new dataset of a known host needs only a registry entry.
- The release is a digest of the pins, so a manifest of other pins is another manifest.
- A file is stored under a uuid5 of its pinned address, never under its published path. The path
  stays in the private shards. Two datasets that pin the same file therefore share its id.
- Every file is checked against what its host publishes: a sha256, an MD5 or a git blob id. Where
  the host publishes none (S3), the sha256 is the one radget records at the download. The manifest
  says which (checked_against).
- A file that fits no group is counted in summary.json and logged, never dropped in silence.

As a companion source, it fetches the files a companion pins by address.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections import Counter
from pathlib import Path
from typing import Any

from radget.cohort import manifests
from radget.cohort.layout import companion_relpath, object_relpath
from radget.errors import RadgetError
from radget.fetching.placement import Placed, TransferFailed, stored_path
from radget.hashing import git_blob_sha1
from radget.registry import Companion, Dataset, Repository, WebFile, path_matches
from radget.sources.common import (
    FileFetcher,
    by_accession,
    capped_shards,
    image_summary,
    manifest_row,
    safe_ext,
    summary,
    url_object_id,
)
from radget.sources.hosts import Listing, RemoteFile, list_files

COLUMNS = [
    *manifests.COLUMNS,
    "file_name",
    "path",
    "repository",
    "git_sha1",
    "etag",
    "checked_against",
]
COMPANION_COLUMNS = [*manifests.COLUMNS, "accession", "file_name"]
FETCHED = True
LINKS = False  # a file at an address carries no patient-to-case table
PUBLIC_NAMES = True  # published paths: anyone can list these repositories
COMPANION_GROUP = "files"
LFS_POINTER = b"version https://git-lfs.github.com/spec/"
LONGEST_POINTER = 1024  # bytes; a pointer has about 130


# ----------------------------------------------------------------------
# Releases
# ----------------------------------------------------------------------


def pinned_release(ds: Dataset) -> str:
    """pins-<12 hex>: a digest of the repositories and the state each is pinned to."""
    pins = sorted(
        [repository.host, repository.name, repository.revision, repository.prefix]
        + [f"{file.url} {file.sha256 or file.md5}" for file in repository.files]
        for repository in ds.repositories
    )
    return f"pins-{hashlib.sha256(json.dumps(pins).encode()).hexdigest()[:12]}"


# ----------------------------------------------------------------------
# Manifest of the images
# ----------------------------------------------------------------------


def build_images(
    ds: Dataset,
    out: Path,
    *,
    groups: list[str],
    shards: int,
    release: str,
    force: bool = False,
) -> dict[str, Any]:
    """Write the manifest of the groups asked for, from the listings of their repositories.

    See radget.sources for the arguments. Only the repositories those groups need are asked.

    Raises:
        AccessRefused: a repository is not open to everyone.
        RadgetError: a group's patterns match no file, or the release is not that of the pins.
    """
    if release != pinned_release(ds):
        raise RadgetError(
            f"a hosted manifest's release is {pinned_release(ds)}, the digest of its pins, not "
            f"{release!r}"
        )
    needed = {ds.group(name).repository for name in groups}
    rows: list[dict[str, Any]] = []
    outside: dict[str, int] = {}
    described: dict[str, dict[str, Any]] = {}
    for repository in ds.repositories:
        if repository.key in needed:
            listing = list_files(repository)
            found, outside[repository.key] = _repository_rows(
                ds, repository, listing, groups=groups, release=release
            )
            rows += found
            described[repository.key] = _described(repository, listing)
    _require_files(ds, groups, rows)
    info = image_summary(
        ds,
        "hosted",
        release,
        groups=groups,
        repositories=described,
        outside_groups=outside,
        checked_against=dict(Counter(row["checked_against"] for row in rows)),
        cases=case_counts(ds, rows),
    )
    return manifests.build(
        out,
        rows,
        shards=capped_shards(shards, rows),
        summary=info,
        columns=COLUMNS,
        force=force,
        companions=False,
    )


def _described(repository: Repository, listing: Listing) -> dict[str, Any]:
    """What summary.json says of one repository."""
    return {
        "host": repository.host,
        "name": repository.name or None,
        "revision": repository.revision or listing.revision or None,
        "prefix": repository.prefix or None,
        "api": listing.api,
        "files_listed": len(listing.files),
        "links_and_submodules": listing.not_files,
        **listing.details,
    }


def group_of(ds: Dataset, path: str, repository: str = "") -> str | None:
    """The first group that takes a path of a repository, or of an imported folder, or None."""
    for group in ds.groups:
        if group.repository == repository and any(path_matches(path, p) for p in group.files):
            return group.name
    return None


def _repository_rows(
    ds: Dataset, repository: Repository, listing: Listing, *, groups: list[str], release: str
) -> tuple[list[dict[str, Any]], int]:
    """The rows of one repository's files in the groups asked for, and how many fit no group."""
    rows, unfit = [], 0
    for file in listing.files:
        group = group_of(ds, file.path, repository.key)
        if group is None:
            unfit += 1
        elif group in groups:
            rows.append(_row(file, repository, group=group, release=release, ds=ds))
    return rows, unfit


def _row(
    file: RemoteFile, repository: Repository, *, group: str, release: str, ds: Dataset
) -> dict[str, Any]:
    file_id = _state_id(file.url, file.sha256 or file.md5 or file.git_sha1 or file.etag)
    return manifest_row(
        object_id=file_id,
        relpath=object_relpath(group, file_id),
        stored_name=file_id + safe_ext(file.path),
        group=group,
        size=file.bytes,
        md5=file.md5,
        sha256=file.sha256,
        url=file.url,
        version=release,
        licence=ds.licence,
        file_name=file.path.rsplit("/", 1)[-1],
        path=file.path,
        repository=repository.key,
        git_sha1=file.git_sha1,
        etag=file.etag,
        checked_against=checked_against(file),
    )


def _state_id(url: str, content: str) -> str:
    """The object id of a file at one state: of its address, and of what its content is known by.

    A bucket or a plain address can serve another file later. That file is another object, so an
    entry pinned to it again never takes the earlier download for the new file.
    """
    return url_object_id(f"{url}#{content}" if content else url)


def checked_against(file: RemoteFile) -> str:
    """What the publisher gives to check a file with, or that it gives nothing but the size."""
    for kind in ("sha256", "md5", "git_sha1"):
        if getattr(file, kind):
            return f"published {kind}"
    return "size only"


def _require_files(ds: Dataset, groups: list[str], rows: list[dict[str, Any]]) -> None:
    empty = sorted(set(groups) - {row["group"] for row in rows})
    if empty:
        raise RadgetError(
            f"{ds.dataset_id}: no file of its repositories fits {', '.join(empty)}: the entry's "
            "paths do not match what is published at the pinned state"
        )


def case_counts(ds: Dataset, rows: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """How many cases each group has files of, and how many of them another group lacks.

    So a case with an image and no mask, or the other way round, is reported and never dropped.
    Empty for a dataset whose file paths do not name cases.
    """
    if ds.subjects is None:
        return {}
    pattern = re.compile(ds.subjects.patient)
    cases: dict[str, set[str]] = {}
    for row in rows:
        found = pattern.search(row["path"])
        if found:
            cases.setdefault(row["group"], set()).add(found.group(1))
    return {
        group: {
            "cases": len(held),
            "without": {
                other: len(held - theirs)
                for other, theirs in cases.items()
                if other != group and held - theirs
            },
        }
        for group, held in cases.items()
    }


# ----------------------------------------------------------------------
# Manifest of companions
# ----------------------------------------------------------------------


def current_release() -> str:
    """The release of a companion manifest: today, as each file carries its own pin."""
    from radget import provenance

    return provenance.utc_date()


def build_manifest(
    ds: Dataset, comps: list[Companion], out: Path, *, release: str, force: bool = False
) -> dict[str, Any]:
    """Write the manifest of the companions' pinned files. See radget.sources for the arguments."""
    rows = [
        _companion_row(companion, file, release)
        for companion in comps
        for file in companion.downloads
    ]
    info = summary(
        ds_id=ds.dataset_id,
        source="hosted",
        accessions=[companion.accession for companion in comps],
        release=release,
        api="none: the registry pins each file",
        selection=by_accession(comps, lambda comp: [file.name for file in comp.downloads]),
    )
    return manifests.build(
        out, rows, shards=1, summary=info, columns=COMPANION_COLUMNS, force=force, companions=True
    )


def _companion_row(companion: Companion, file: WebFile, release: str) -> dict[str, Any]:
    file_id = _state_id(file.url, file.sha256 or file.md5)
    return manifest_row(
        object_id=file_id,
        relpath=companion_relpath(companion.accession, COMPANION_GROUP, file_id),
        stored_name=file_id + safe_ext(file.name),
        group=COMPANION_GROUP,
        size=file.bytes,
        md5=file.md5,
        sha256=file.sha256,
        url=file.url,
        version=release,
        licence=companion.licence,
        accession=companion.accession,
        file_name=file.name,
    )


# ----------------------------------------------------------------------
# Fetcher
# ----------------------------------------------------------------------


class HostedFetcher(FileFetcher):
    """Downloads a pinned file and also checks its git blob id, where that is what is published.

    Messages name the host and not the path, which often holds a case number: in the download of a
    cohort it would say who was chosen.
    """

    names_shown = False

    def headers(self, row: dict[str, str]) -> dict[str, str] | None:
        """If-Match with the listed ETag, so that a replaced object is refused, not mixed in."""
        return {"If-Match": f'"{row["etag"]}"'} if row.get("etag") else None

    def fetch(self, row: dict[str, str], part: Path) -> Placed:
        """Download into part/<stored_name>, checked against everything the row states."""
        placed = super().fetch(row, part)
        check_git(row, stored_path(row, part))
        return placed


def check_git(row: dict[str, str], file: Path) -> None:
    """Raise unless a file has the row's git blob id. Without one there is nothing to check.

    Raises:
        TransferFailed: the content differs, or it is a Git LFS pointer in place of the file.
    """
    if not row.get("git_sha1"):
        return
    if git_blob_sha1(file) != row["git_sha1"]:
        file.unlink(missing_ok=True)
        raise TransferFailed("the git blob id differs from the published one")
    if file.stat().st_size <= LONGEST_POINTER and file.read_bytes().startswith(LFS_POINTER):
        file.unlink(missing_ok=True)
        raise TransferFailed(
            "the repository keeps this file in Git LFS, and this is only its pointer", retry=False
        )


def fetcher(release: str, opts: Any) -> HostedFetcher:
    """The downloader of hosted files. The hosts serve byte ranges, so a cut file is resumed."""
    return HostedFetcher(release, resumable=True)
