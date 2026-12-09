"""Direct downloads: one archive published on a web server or Google Drive, pinned by sha256 and size.

A direct dataset names its archive in the registry ([datasets.<id>.archive]: url or gdrive_id, file_name,
sha256, bytes). The archive is stored as downloaded in images/archive/<uu>/<object_id>/<file_name> and is
not unpacked, since inner folder names are the publisher's. Google Drive files are fetched with gdown
(`radget setup direct` installs it). A file whose sha256 or size differs from the pin is refused.
"""

from __future__ import annotations

import uuid
from pathlib import Path
from typing import Any

from radget import http, manifests, provenance
from radget.errors import RadgetError, SourceError
from radget.hashing import md5_and_sha256
from radget.layout import object_relpath
from radget.registry import Archive, Dataset
from radget.transfer import Placed, TransferFailed, stored_path

DRIVE_URL = "https://drive.google.com/uc?id={id}"
PUBLIC_NAMES = True  # published file names: the name is the registry's or the user's own


def source_url(a: Archive) -> str:
    """The URL the archive is fetched from."""
    return a.url or DRIVE_URL.format(id=a.gdrive_id)


def object_id(a: Archive) -> str:
    """uuid5(NAMESPACE_URL, source URL): the archive's folder name."""
    return str(uuid.uuid5(uuid.NAMESPACE_URL, source_url(a)))


def pinned_release(ds: Dataset) -> str | None:
    """sha256-<first 12 hex> of the archive the registry pins."""
    return f"sha256-{ds.archive.sha256[:12]}" if ds.archive is not None else None


def build_manifest(
    ds: Dataset, out: Path, *, groups: list[str], shards: int, release: str, force: bool = False
) -> dict[str, Any]:
    """The one-row manifest of a pinned archive."""
    a = ds.archive
    if a is None:
        raise RadgetError(f"{ds.dataset_id} has no [archive] table")
    group = groups[0] if groups else "archive"
    oid = object_id(a)
    row = {
        "object_id": oid,
        "relpath": object_relpath(group, oid),
        "stored_name": a.file_name,
        "group": group,
        "files": 1,
        "bytes": a.bytes,
        "md5": "",
        "sha256": a.sha256,
        "url": source_url(a),
        "version": release,
        "licence": ds.licence,
    }
    summary = {
        "dataset": ds.dataset_id,
        "source": "direct",
        "accession": ds.accession,
        "release": release,
        "packages": provenance.package_versions(("radget", "gdown")),
        "repo_commit": provenance.repo_commit(),
        "created_utc": provenance.utc_now(),
        "groups": [group],
        "selection": ds.selection([group]),
    }
    return manifests.build(out, [row], shards=1, summary=summary, force=force)


def drive_download(file_id: str, dest: Path) -> None:
    """Fetch a Google Drive file with gdown.

    Raises:
        RadgetError: gdown is not installed.
        TransferFailed: the download failed in any way (gdown's own errors included), so it is retried and,
            in the end, listed as failed rather than ending the run.
    """
    try:
        import gdown
    except ImportError as e:
        raise RadgetError("Google Drive downloads need gdown: run `radget setup direct`") from e
    try:
        result = gdown.download(id=file_id, output=str(dest), quiet=True)
    except Exception as e:  # gdown raises its own exception types (quota, permission, network)
        raise TransferFailed(f"Google Drive download failed: {type(e).__name__}: {e}") from e
    if not result or not dest.exists():
        raise TransferFailed("Google Drive did not deliver the file (quota or permission); try again later")


class Fetcher:
    """Downloads the archive and checks it against the pinned sha256 and size."""

    ledger_header = ("object_id", "release", "files", "bytes", "completed_utc", "slurm_job", "sha256")
    failed_header = ("object_id", "group", "error")

    def __init__(self, release: str) -> None:
        """Set up for one manifest release."""
        self.release = release

    def fetch(self, row: dict[str, str], part: Path) -> Placed:
        """Download into part and check sha256 and size."""
        dest = stored_path(row, part)
        url = row["url"]
        try:
            if url.startswith("https://drive.google.com/uc?id="):
                drive_download(url.split("=", 1)[1], dest)
            else:
                http.download(url, dest, retries=1)
        except SourceError as e:
            raise TransferFailed.of(e) from e
        size = dest.stat().st_size
        if size != int(row["bytes"]):  # a cut-off transfer: worth another attempt
            raise TransferFailed(f"bytes={size}/{row['bytes']}")
        _, sha = md5_and_sha256(dest)
        if sha != row["sha256"]:  # the publisher's file differs from the pin: another attempt would repeat it
            raise TransferFailed("sha256 differs from the pinned value (the published file changed?)", retry=False)
        return Placed(1, size, sha)

    def ledger_row(self, row: dict[str, str], placed: Placed, now: str, job: str) -> tuple[str, ...]:
        """object_id, release, files, bytes, time, job, sha256."""
        return (row["object_id"], self.release, "1", str(placed.bytes), now, job, placed.sha256)

    def failed_row(self, row: dict[str, str], error: str) -> tuple[str, ...]:
        """object_id, group, error."""
        return (row["object_id"], row["group"], error)


def fetcher(release: str, opts: Any) -> Fetcher:
    """The fetcher for a manifest of this release."""
    return Fetcher(release)


def listing(url: str) -> list[dict[str, Any]]:
    """What a URL serves: its size (from a HEAD request); Google Drive ids are reported as given."""
    if url.startswith("gdrive:"):
        return [{"url": DRIVE_URL.format(id=url[len("gdrive:") :]), "bytes": None}]
    return [{"url": url, "bytes": http.content_length(url)}]
