"""Direct downloads: one archive on a web server or Google Drive, pinned by sha256 and size.

- The registry's [datasets.<id>.archive] table names it: url or gdrive_id, file_name,
  sha256 and bytes. A file whose sha256 or size differs from the pin is refused.
- The archive is stored as downloaded, in images/archive/<uu>/<object id>/<file_name>. It
  is not unpacked, because the names of its inner folders are the publisher's.
- Google Drive needs gdown (`radget setup direct`).
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from radget.cohort import manifests
from radget.cohort.layout import object_relpath
from radget.errors import RadgetError, SourceError
from radget.fetching import http
from radget.fetching.placement import Placed, TransferFailed, stored_path
from radget.hashing import md5_and_sha256
from radget.registry import Archive, Dataset
from radget.sources.common import ObjectFetcher, image_summary, manifest_row, url_object_id

DRIVE_URL = "https://drive.google.com/uc?id={id}"
PUBLIC_NAMES = True  # published file names: the name is the registry's or the user's own


def source_url(a: Archive) -> str:
    """The URL the archive is fetched from."""
    return a.url or DRIVE_URL.format(id=a.gdrive_id)


def object_id(a: Archive) -> str:
    """The archive's id, which also names its folder: uuid5 of its source URL."""
    return url_object_id(source_url(a))


def pinned_release(ds: Dataset) -> str | None:
    """sha256-<first 12 hex> of the pinned archive, None when there is none."""
    return f"sha256-{ds.archive.sha256[:12]}" if ds.archive is not None else None


def build_manifest(
    ds: Dataset, out: Path, *, groups: list[str], shards: int, release: str, force: bool = False
) -> dict[str, Any]:
    """Write the manifest of a pinned archive, which has one row and one shard.

    See radget.sources for the arguments. shards is not used.

    Raises:
        RadgetError: the dataset has no [archive] table, or a manifest is there already.
    """
    archive = ds.archive
    if archive is None:
        raise RadgetError(f"{ds.dataset_id} has no [archive] table")
    group = groups[0] if groups else "archive"
    archive_id = object_id(archive)
    row = manifest_row(
        object_id=archive_id,
        relpath=object_relpath(group, archive_id),
        stored_name=archive.file_name,
        group=group,
        size=archive.bytes,
        sha256=archive.sha256,
        url=source_url(archive),
        version=release,
        licence=ds.licence,
    )
    summary = image_summary(ds, "direct", release, groups=[group], packages=("radget", "gdown"))
    return manifests.build(out, [row], shards=1, summary=summary, force=force)


def drive_download(file_id: str, dest: Path) -> None:
    """Fetch a Google Drive file with gdown.

    Raises:
        RadgetError: gdown is not installed.
        TransferFailed: the download failed in any way. gdown's own errors count too, so the
            file is retried and in the end listed as failed, and the run goes on.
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
        raise TransferFailed(
            "Google Drive did not deliver the file (quota or permission); try again later"
        )


class Fetcher(ObjectFetcher):
    """Downloads the archive and checks it against the pinned sha256 and size."""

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
        if sha != row["sha256"]:
            # The publisher's file differs from the pin: another attempt would repeat it.
            raise TransferFailed(
                "sha256 differs from the pinned value (the published file changed?)", retry=False
            )
        return Placed(1, size, sha)


def fetcher(release: str, opts: Any) -> Fetcher:
    """The fetcher for a manifest of this release."""
    return Fetcher(release)


def listing(url: str) -> list[dict[str, Any]]:
    """What a URL serves: its size from a HEAD request. A Google Drive id has no size."""
    if url.startswith("gdrive:"):
        return [{"url": DRIVE_URL.format(id=url.removeprefix("gdrive:")), "bytes": None}]
    return [{"url": url, "bytes": http.content_length(url)}]
