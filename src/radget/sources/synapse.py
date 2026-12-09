"""Synapse: file manifests and downloads through the Synapse REST API, with a personal access token.

Endpoints (https://rest-docs.synapse.org/rest/): POST /repo/v1/entity/children (list a folder),
GET /repo/v1/entity/{id}/version/{n}/filehandles (size and MD5), POST /file/v1/fileHandle/batch (a
pre-signed download URL). The token is read only from SYNAPSE_AUTH_TOKEN, sent as a Bearer header, and
never written or logged.

Files are stored as <synapse id><extension> in images/<group>/<uu>/<synapse id>/, because original names
can carry DICOM UIDs and dates; the private manifest keeps the original name. Each file is checked
against Synapse's size and MD5.
"""

from __future__ import annotations

import os
import re
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

from radget import http, manifests, provenance
from radget.errors import AccessRefused, RadgetError, SourceError
from radget.layout import object_relpath
from radget.registry import Dataset
from radget.sources.common import safe_ext
from radget.transfer import Placed, TransferFailed, stored_path

REPO = "https://repo-prod.prod.sagebase.org/repo/v1"
FILE = "https://repo-prod.prod.sagebase.org/file/v1"
TOKEN_VAR = "SYNAPSE_AUTH_TOKEN"
COLUMNS = [*manifests.COLUMNS, "file_handle_id", "parent_id", "file_name"]
PUBLIC_NAMES = False  # published file names: they can carry DICOM UIDs and dates
STORAGE_ATTEMPTS = 3  # fresh pre-signed URLs tried when the storage host refuses one


def token() -> str:
    """The personal access token from SYNAPSE_AUTH_TOKEN.

    Raises:
        AccessRefused: the variable is not set.
    """
    tok = os.environ.get(TOKEN_VAR, "").strip()
    if not tok:
        raise AccessRefused(
            f"Synapse needs a personal access token in {TOKEN_VAR} (create one on synapse.org; "
            "it is read from the environment only and never stored)"
        )
    return tok


def _auth(tok: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {tok}"}


def children(parent: str, tok: str) -> Iterator[dict[str, Any]]:
    """Folder and file headers directly under parent (all pages)."""
    page_token = None
    while True:
        req: dict[str, Any] = {"parentId": parent, "includeTypes": ["folder", "file"]}
        if page_token:
            req["nextPageToken"] = page_token
        answer = http.post_json(f"{REPO}/entity/children", req, headers=_auth(tok))
        yield from answer.get("page", [])
        page_token = answer.get("nextPageToken")
        if not page_token:
            return


def files_under(parent: str, tok: str) -> Iterator[dict[str, Any]]:
    """Every file header under parent, through sub-folders."""
    for h in children(parent, tok):
        kind = str(h.get("type", ""))
        if kind.endswith("Folder") or kind == "folder":
            yield from files_under(h["id"], tok)
        elif kind.endswith("FileEntity") or kind == "file":
            yield {**h, "parentId": parent}


def file_handle(entity_id: str, version: int, tok: str) -> dict[str, Any]:
    """The (non-preview) file handle of one file version: id, contentSize, contentMd5, fileName."""
    answer = http.get_json(f"{REPO}/entity/{entity_id}/version/{version}/filehandles", headers=_auth(tok))
    handles = [h for h in answer.get("list", []) if not h.get("isPreview")]
    if len(handles) != 1:
        raise SourceError(f"{entity_id}.{version}: expected one file handle, got {len(handles)}")
    return dict(handles[0])


def presigned_url(entity_id: str, handle_id: str, tok: str) -> str:
    """A pre-signed URL for one file.

    Raises:
        AccessRefused: Synapse refused (conditions for use not accepted, or no access).
    """
    req = {
        "requestedFiles": [
            {"fileHandleId": handle_id, "associateObjectId": entity_id, "associateObjectType": "FileEntity"}
        ],
        "includePreSignedURLs": True,
        "includeFileHandles": False,
    }
    answer = http.post_json(f"{FILE}/fileHandle/batch", req, headers=_auth(tok))
    result = (answer.get("requestedFiles") or [{}])[0]
    if result.get("failureCode") or not result.get("preSignedURL"):
        raise AccessRefused(
            f"Synapse refused {entity_id} ({result.get('failureCode', 'no URL')}): accept the "
            "project's conditions for use on synapse.org, or check the token's access"
        )
    return str(result["preSignedURL"])


def matching_extension(name: str, extensions: tuple[str, ...]) -> str:
    """The longest of extensions that name ends with (case-insensitive), or ""."""
    hits = [e for e in extensions if name.lower().endswith(e)]
    return max(hits, key=len) if hits else ""


def file_type(name: str) -> str:
    """The suffix of a file name that looks like a file type (".mha", ".nii.gz"), else "(none)".

    It is all that a message or a listing shows of a name: the rest can carry identifiers.
    """
    ext = safe_ext(name).lower()
    if not ext:
        return "(none)"
    return ext if ext.endswith(".gz") else "." + ext.rsplit(".", 1)[-1]


def pinned_release(ds: Dataset) -> str | None:
    """None: a Synapse project has no release, so a manifest is named by the date it was built."""
    return None


def build_manifest(
    ds: Dataset, out: Path, *, groups: list[str], shards: int, release: str, force: bool = False
) -> dict[str, Any]:
    """List every file under the dataset's group folders, with its size and MD5, filed by extension.

    A group without extensions takes the files its folder's other groups do not. A file that fits no group
    stops the build (its extension is named, not its name); those of groups that are not asked for are
    counted in summary.json (files_left_out).
    """
    tok = token()
    rows: list[dict[str, Any]] = []
    unfit: dict[str, int] = {}
    left_out = 0
    for parent in sorted({g.parent for g in ds.groups if g.parent}):
        candidates = [g for g in ds.groups if g.parent == parent]
        for h in files_under(parent, tok):
            name = str(h.get("name", ""))
            found = [(matching_extension(name, g.extensions), g) for g in candidates]
            found = [(ext, g) for ext, g in found if ext or not g.extensions]
            if not found:
                ext = file_type(name)
                unfit[ext] = unfit.get(ext, 0) + 1
                continue
            ext, group = max(found, key=lambda x: len(x[0]))
            if group.name not in groups:
                left_out += 1
                continue
            if not re.fullmatch(r"syn[0-9]+", str(h["id"])):
                raise SourceError("Synapse returned a malformed entity id")
            version = int(h.get("versionNumber") or 1)
            fh = file_handle(h["id"], version, tok)
            rows.append(
                {
                    "object_id": h["id"],
                    "relpath": object_relpath(group.name, h["id"]),
                    "stored_name": h["id"] + ext,
                    "group": group.name,
                    "files": 1,
                    "bytes": int(fh["contentSize"]),
                    "md5": fh.get("contentMd5", ""),
                    "sha256": "",
                    "url": "",
                    "version": version,
                    "licence": ds.licence,
                    "file_handle_id": fh["id"],
                    "parent_id": h.get("parentId", parent),
                    "file_name": name,
                }
            )
    if unfit:
        raise RadgetError(
            f"files fit no group of [datasets.{ds.dataset_id}] (by extension: {unfit}); add the extensions to a group"
        )
    summary = {
        "dataset": ds.dataset_id,
        "source": "synapse",
        "accession": ds.accession,
        "release": release,
        "api": REPO,
        "packages": provenance.package_versions(("radget",)),
        "repo_commit": provenance.repo_commit(),
        "created_utc": provenance.utc_now(),
        "groups": groups,
        "selection": ds.selection(groups),
        "files_left_out": left_out,
        "parents": sorted({g.parent for g in ds.groups if g.parent}),
    }
    return manifests.build(
        out, rows, shards=min(shards, max(len(rows), 1)), summary=summary, columns=COLUMNS, force=force
    )


class Fetcher:
    """Downloads one Synapse file through a pre-signed URL; checks size and MD5."""

    ledger_header = ("object_id", "release", "files", "bytes", "completed_utc", "slurm_job", "sha256")
    failed_header = ("object_id", "group", "error")

    def __init__(self, release: str) -> None:
        """Set up for one manifest release (the token is read here, so a missing one fails early)."""
        self.release = release
        self._token = token()

    def fetch(self, row: dict[str, str], part: Path) -> Placed:
        """Download the file into part and check it."""
        dest = stored_path(row, part)
        refused: AccessRefused | None = None
        for attempt in range(1, STORAGE_ATTEMPTS + 1):
            try:
                # A refusal here comes from Synapse itself (no access, conditions not accepted):
                # AccessRefused propagates and stops the shard.
                url = presigned_url(row["object_id"], row["file_handle_id"], self._token)
            except SourceError as e:
                raise TransferFailed.of(e) from e
            try:
                got = http.download(url, dest, retries=1, signed=True)
                break
            except AccessRefused as e:
                # The storage host refused the pre-signed URL, typically because it expired before
                # a queued worker used it: fetch a fresh URL and try again.
                refused = e
                time.sleep(2 * attempt)
            except SourceError as e:
                raise TransferFailed.of(e) from e
        else:
            raise TransferFailed(f"the storage host refused {STORAGE_ATTEMPTS} fresh pre-signed URLs ({refused})")
        if got.bytes != int(row["bytes"]) or (row["md5"] and got.md5 != row["md5"]):
            raise TransferFailed(f"bytes={got.bytes}/{row['bytes']} md5 {'ok' if got.md5 == row['md5'] else 'differs'}")
        return Placed(1, got.bytes, got.sha256)

    def ledger_row(self, row: dict[str, str], placed: Placed, now: str, job: str) -> tuple[str, ...]:
        """object_id, release, files, bytes, time, job, sha256."""
        return (row["object_id"], self.release, "1", str(placed.bytes), now, job, placed.sha256)

    def failed_row(self, row: dict[str, str], error: str) -> tuple[str, ...]:
        """object_id, group, error."""
        return (row["object_id"], row["group"], error)


def fetcher(release: str, opts: Any) -> Fetcher:
    """The fetcher for a manifest of this release."""
    return Fetcher(release)


def listing(entity_id: str) -> list[dict[str, Any]]:
    """Files under a Synapse folder or project, by extension (counts and sizes only, no names)."""
    tok = token()
    out: dict[str, dict[str, Any]] = {}
    for h in files_under(entity_id, tok):
        name = str(h.get("name", ""))
        ext = file_type(name)
        e = out.setdefault(ext, {"entity": entity_id, "extension": ext, "files": 0})
        e["files"] += 1
    return sorted(out.values(), key=lambda e: e["extension"])
