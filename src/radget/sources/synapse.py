"""Synapse: file manifests and downloads through the REST API, with a personal access token.

- Endpoints (https://rest-docs.synapse.org/rest/): entity/children,
  entity/{id}/version/{n}/filehandles and fileHandle/batch.
- The token is read only from SYNAPSE_AUTH_TOKEN and sent as a Bearer header. It is never
  written or logged.
- Original names can carry DICOM UIDs and dates. So a file is stored as
  <synapse id><extension>, and its name stays in the private manifest.
- Each file is checked against Synapse's size and MD5.
"""

from __future__ import annotations

import os
import re
import time
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any, NamedTuple

from radget.cohort import manifests
from radget.cohort.layout import object_relpath
from radget.errors import AccessRefused, RadgetError, SourceError
from radget.fetching import http
from radget.fetching.placement import Placed, TransferFailed, stored_path
from radget.registry import Dataset, Group
from radget.sources.common import (
    ObjectFetcher,
    bearer,
    capped_shards,
    image_summary,
    manifest_row,
    safe_ext,
)

REPO = "https://repo-prod.prod.sagebase.org/repo/v1"
FILE = "https://repo-prod.prod.sagebase.org/file/v1"
TOKEN_VAR = "SYNAPSE_AUTH_TOKEN"
COLUMNS = [*manifests.COLUMNS, "file_handle_id", "parent_id", "file_name"]
PUBLIC_NAMES = False  # published file names: they can carry DICOM UIDs and dates
STORAGE_ATTEMPTS = 3  # fresh pre-signed URLs tried when the storage host refuses one


# ----------------------------------------------------------------------
# The REST API
# ----------------------------------------------------------------------


def token() -> str:
    """The personal access token in SYNAPSE_AUTH_TOKEN.

    Raises:
        AccessRefused: the variable is not set.
    """
    value = os.environ.get(TOKEN_VAR, "").strip()
    if not value:
        raise AccessRefused(
            f"Synapse needs a personal access token in {TOKEN_VAR} (create one on synapse.org; "
            "it is read from the environment only and never stored)"
        )
    return value


def children(parent: str, tok: str) -> Iterator[dict[str, Any]]:
    """The folder and file headers directly under a folder or project, from every page."""
    page_token = None
    while True:
        request: dict[str, Any] = {"parentId": parent, "includeTypes": ["folder", "file"]}
        if page_token:
            request["nextPageToken"] = page_token
        answer = http.post_json(f"{REPO}/entity/children", request, headers=bearer(tok))
        yield from answer.get("page", [])
        page_token = answer.get("nextPageToken")
        if not page_token:
            return


def files_under(parent: str, tok: str) -> Iterator[dict[str, Any]]:
    """The header of every file under a folder or project, through its sub-folders."""
    for header in children(parent, tok):
        kind = str(header.get("type", ""))
        if kind.endswith("Folder") or kind == "folder":
            yield from files_under(header["id"], tok)
        elif kind.endswith("FileEntity") or kind == "file":
            yield {**header, "parentId": parent}


def file_handle(entity_id: str, version: int, tok: str) -> dict[str, Any]:
    """The file handle of one file version, previews left out.

    It has the id, contentSize, contentMd5 and fileName.

    Raises:
        SourceError: there is not exactly one such handle.
    """
    answer = http.get_json(
        f"{REPO}/entity/{entity_id}/version/{version}/filehandles", headers=bearer(tok)
    )
    handles = [handle for handle in answer.get("list", []) if not handle.get("isPreview")]
    if len(handles) != 1:
        raise SourceError(f"{entity_id}.{version}: expected one file handle, got {len(handles)}")
    return dict(handles[0])


def presigned_url(entity_id: str, handle_id: str, tok: str) -> str:
    """A pre-signed URL for one file.

    Raises:
        AccessRefused: Synapse refused: conditions for use not accepted, or no access.
    """
    request = {
        "requestedFiles": [
            {
                "fileHandleId": handle_id,
                "associateObjectId": entity_id,
                "associateObjectType": "FileEntity",
            }
        ],
        "includePreSignedURLs": True,
        "includeFileHandles": False,
    }
    answer = http.post_json(f"{FILE}/fileHandle/batch", request, headers=bearer(tok))
    result = (answer.get("requestedFiles") or [{}])[0]
    if result.get("failureCode") or not result.get("preSignedURL"):
        raise AccessRefused(
            f"Synapse refused {entity_id} ({result.get('failureCode', 'no URL')}): accept the "
            "project's conditions for use on synapse.org, or check the token's access"
        )
    return str(result["preSignedURL"])


def matching_extension(name: str, extensions: tuple[str, ...]) -> str:
    """The longest extension the name ends with, ignoring case, or ""."""
    matching = [extension for extension in extensions if name.lower().endswith(extension)]
    return max(matching, key=len) if matching else ""


def file_type(name: str) -> str:
    """The suffix of a file name that looks like a file type, such as ".mha", else "(none)".

    Messages and listings show nothing else of a name, because the rest can carry identifiers.
    """
    extension = safe_ext(name).lower()
    if not extension:
        return "(none)"
    return extension if extension.endswith(".gz") else "." + extension.rsplit(".", 1)[-1]


# ----------------------------------------------------------------------
# Manifest
# ----------------------------------------------------------------------


def pinned_release(ds: Dataset) -> str | None:
    """None: a Synapse project has no release, so the build date names a manifest."""
    return None


def build_manifest(
    ds: Dataset, out: Path, *, groups: list[str], shards: int, release: str, force: bool = False
) -> dict[str, Any]:
    """Write the manifest of the files under the dataset's group folders.

    A file goes to the group of its folder that takes its extension. A group without
    extensions takes the files that no other group of its folder takes. Files of groups that
    are not asked for are counted in summary.json (files_left_out). See radget.sources for the
    arguments.

    Returns:
        summary.json as written.

    Raises:
        RadgetError: a file fits no group. The message gives its extension, not its name.
        AccessRefused: no token is set.
    """
    access_token = token()
    rows: list[dict[str, Any]] = []
    unfit: dict[str, int] = {}
    left_out = 0
    for found in _listed_files(ds, access_token):
        if found.group is None:
            extension = file_type(found.name)
            unfit[extension] = unfit.get(extension, 0) + 1
        elif found.group.name not in groups:
            left_out += 1
        else:
            row = _file_row(found, group=found.group, licence=ds.licence, access_token=access_token)
            rows.append(row)
    if unfit:
        raise RadgetError(
            f"files fit no group of [datasets.{ds.dataset_id}] (by extension: {unfit}); "
            "add the extensions to a group"
        )
    summary = image_summary(
        ds,
        "synapse",
        release,
        groups=groups,
        api=REPO,
        files_left_out=left_out,
        parents=sorted({group.parent for group in ds.groups if group.parent}),
    )
    return manifests.build(
        out,
        rows,
        shards=capped_shards(shards, rows),
        summary=summary,
        columns=COLUMNS,
        force=force,
    )


@dataclass(frozen=True)
class _ListedFile:
    """A file found under a group folder, with the group that takes it."""

    header: dict[str, Any]
    folder: str  # the group folder it was found under
    name: str
    extension: str
    group: Group | None  # None when no group of the folder takes it


class _Fit(NamedTuple):
    """A group that takes a file, and the extension by which it does."""

    extension: str
    group: Group | None


def _listed_files(ds: Dataset, access_token: str) -> Iterator[_ListedFile]:
    """Every file under the dataset's group folders, each matched to a group."""
    for parent in sorted({group.parent for group in ds.groups if group.parent}):
        candidates = [group for group in ds.groups if group.parent == parent]
        for header in files_under(parent, access_token):
            name = str(header.get("name", ""))
            extension, group = _fitting_group(name, candidates)
            yield _ListedFile(
                header=header, folder=parent, name=name, extension=extension, group=group
            )


def _fitting_group(name: str, candidates: list[Group]) -> _Fit:
    """The group whose extension matches most of the name, or one that takes any."""
    fits = []
    for group in candidates:
        extension = matching_extension(name, group.extensions)
        if extension or not group.extensions:
            fits.append(_Fit(extension, group))
    return max(fits, key=lambda fit: len(fit.extension), default=_Fit("", None))


def _file_row(
    found: _ListedFile, *, group: Group, licence: str, access_token: str
) -> dict[str, Any]:
    """The manifest row of one file, with the size and MD5 of its file handle."""
    header = found.header
    entity_id = str(header["id"])
    if not re.fullmatch(r"syn[0-9]+", entity_id):
        raise SourceError("Synapse returned a malformed entity id")
    version = int(header.get("versionNumber") or 1)
    handle = file_handle(entity_id, version, access_token)
    return manifest_row(
        object_id=entity_id,
        relpath=object_relpath(group.name, entity_id),
        stored_name=entity_id + found.extension,
        group=group.name,
        size=int(handle["contentSize"]),
        md5=handle.get("contentMd5", ""),
        version=version,
        licence=licence,
        file_handle_id=handle["id"],
        parent_id=header.get("parentId", found.folder),
        file_name=found.name,
    )


# ----------------------------------------------------------------------
# Transfers and listing
# ----------------------------------------------------------------------


class Fetcher(ObjectFetcher):
    """Downloads one Synapse file through a pre-signed URL and checks its size and MD5."""

    def __init__(self, release: str) -> None:
        """Read the token now, so that a missing one stops the run at once."""
        super().__init__(release)
        self._token = token()

    def fetch(self, row: dict[str, str], part: Path) -> Placed:
        """Download the file into part and check it."""
        dest = stored_path(row, part)
        got = self._download(row, dest)
        if got.bytes != int(row["bytes"]) or (row["md5"] and got.md5 != row["md5"]):
            raise TransferFailed(
                f"bytes={got.bytes}/{row['bytes']} "
                f"md5 {'ok' if got.md5 == row['md5'] else 'differs'}"
            )
        return Placed(1, got.bytes, got.sha256)

    def _download(self, row: dict[str, str], dest: Path) -> http.Fetched:
        """Fetch the file to dest, with a new URL when the storage host refuses one."""
        refused: AccessRefused | None = None
        for attempt in range(1, STORAGE_ATTEMPTS + 1):
            try:
                # A refusal here comes from Synapse itself (no access, conditions not accepted):
                # AccessRefused propagates and stops the shard.
                url = presigned_url(row["object_id"], row["file_handle_id"], self._token)
            except SourceError as e:
                raise TransferFailed.of(e) from e
            try:
                return http.download(url, dest, retries=1, signed=True)
            except AccessRefused as e:
                # The storage host refused the pre-signed URL, typically because it expired before
                # a queued worker used it: fetch a fresh URL and try again.
                refused = e
                time.sleep(2 * attempt)
            except SourceError as e:
                raise TransferFailed.of(e) from e
        raise TransferFailed(
            f"the storage host refused {STORAGE_ATTEMPTS} fresh pre-signed URLs ({refused})"
        )


def fetcher(release: str, opts: Any) -> Fetcher:
    """The downloader of a manifest of this release."""
    return Fetcher(release)


def listing(entity_id: str) -> list[dict[str, Any]]:
    """The number of files of each extension under a folder or project. No names."""
    access_token = token()
    by_extension: dict[str, dict[str, Any]] = {}
    for header in files_under(entity_id, access_token):
        name = str(header.get("name", ""))
        extension = file_type(name)
        entry = by_extension.setdefault(
            extension, {"entity": entity_id, "extension": extension, "files": 0}
        )
        entry["files"] += 1
    return sorted(by_extension.values(), key=lambda entry: entry["extension"])
