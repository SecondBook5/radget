"""Manual companions: files the user downloads and copies in with `radget import`.

Some files are published where radget should not fetch them unattended, such as a personal
Google Drive share or a page behind a form. The registry names each as a companion with
source = "manual". The import places it in companions/manual/<accession>/files/<uu>/<object
id>/ with the records of a download: a one-row manifest, a ledger line and a deep
verification. The local file is only read, never moved, run or unpacked. `radget unpack`
extracts an archive on request.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, NamedTuple

from radget.cohort import manifests
from radget.cohort.layout import companion_relpath
from radget.errors import IntegrityError, RadgetError, long_path_hint
from radget.fetching.placement import Placed, TransferFailed, stored_path
from radget.hashing import BLOCK, md5_and_sha256
from radget.registry import Companion, Dataset
from radget.sources.common import FileFetcher, manifest_row, safe_ext, summary, url_object_id

GROUP = "files"
COLUMNS = [*manifests.COLUMNS, "accession", "file_name"]
RELEASE = re.compile(r"^sha256-[0-9a-f]{12}$")  # after "<accession>-"

FETCHED = False  # never fetched: the owner downloads the file and runs radget import
LINKS = False  # an imported file carries no patient-to-case table
PUBLIC_NAMES = True  # published file names: the name is the registry's or the user's own


# ----------------------------------------------------------------------
# The local file
# ----------------------------------------------------------------------


@dataclass(frozen=True)
class Local:
    """A local file to import, with its size and checksums."""

    path: Path
    bytes: int
    md5: str
    sha256: str


def inspect(path: Path | str) -> Local:
    """The size and checksums of a local file.

    Raises:
        RadgetError: it is not a regular file.
    """
    source = Path(path).expanduser()
    if not source.is_file():
        raise RadgetError(f"{source} is not a file")
    md5, sha = md5_and_sha256(source)
    return Local(path=source, bytes=source.stat().st_size, md5=md5, sha256=sha)


def release_of(comp: Companion, local: Local) -> str:
    """The manifest release of an imported file: <accession>-sha256-<first 12 hex>."""
    return f"{comp.accession}-sha256-{local.sha256[:12]}"


def imported(source_dir: Path, accession: str) -> list[Path]:
    """The manifest folders of a companion's imports, <accession>-sha256-*, sorted."""
    prefix = f"{accession}-"
    return sorted(
        path.parent
        for path in source_dir.glob("*/summary.json")
        if path.parent.name.startswith(prefix) and RELEASE.match(path.parent.name[len(prefix) :])
    )


def object_id(local: Local) -> str:
    """The id and folder name of an imported file: uuid5 of "sha256:<hex>".

    It follows from the content, so importing the same file again changes nothing. A companion
    holds one file, and an import of another one is refused.
    """
    return url_object_id(f"sha256:{local.sha256}")


def check(comp: Companion, local: Local, expect_sha256: str | None) -> None:
    """Raise when the file's sha256 or size differs from the one given or pinned.

    Raises:
        IntegrityError: the file is not the one expected.
    """
    if expect_sha256 and local.sha256 != expect_sha256.strip().lower():
        raise IntegrityError(
            f"{local.path.name}: sha256 {local.sha256} differs from the expected {expect_sha256}"
        )
    if comp.sha256 and local.sha256 != comp.sha256:
        raise IntegrityError(
            f"{local.path.name}: sha256 differs from the registry's pin for {comp.accession}"
        )
    if comp.bytes and local.bytes != comp.bytes:
        raise IntegrityError(
            f"{local.path.name}: {local.bytes} bytes, the registry pins {comp.bytes}"
        )


# ----------------------------------------------------------------------
# Manifest and fetcher
# ----------------------------------------------------------------------


def build_manifest(
    ds: Dataset,
    comps: list[Companion],
    out: Path,
    *,
    release: str,
    force: bool = False,
    local: Local | None = None,
    expected: bool = False,
) -> dict[str, Any]:
    """Write the one-row manifest of an imported file.

    local is the hashed file, and expected says whether the user gave its sha256. comps holds
    the one companion the file belongs to. See radget.sources for the other arguments.

    Raises:
        RadgetError: there is no local file, or not exactly one companion. radget does not
            fetch these files.
    """
    if local is None or len(comps) != 1:
        names = ", ".join(companion.accession for companion in comps)
        raise RadgetError(
            f"{names}: radget does not fetch manual companions; download the file yourself, "
            f"then run radget import {ds.dataset_id} <file>"
        )
    comp = comps[0]
    file_id = object_id(local)
    name = comp.file_name or local.path.name
    row = manifest_row(
        object_id=file_id,
        relpath=companion_relpath(comp.accession, GROUP, file_id),
        stored_name=file_id + safe_ext(name),
        group=GROUP,
        size=local.bytes,
        md5=local.md5,
        sha256=local.sha256,
        version=release,
        licence=comp.licence,
        accession=comp.accession,
        file_name=name,
    )
    info = summary(
        ds_id=ds.dataset_id,
        source="manual",
        accessions=[comp.accession],
        release=release,
        api="none: imported from a local file with radget import",
        acquisition="manual",
        origin=comp.origin,
        published_name=comp.file_name or None,
        sha256_expected_by_user=expected,
        sha256_pinned_in_registry=bool(comp.sha256),
        groups=[GROUP],
    )
    return manifests.build(out, [row], shards=1, summary=info, columns=COLUMNS, force=force)


class _Copy(NamedTuple):
    """The size and checksums of the bytes that were copied."""

    bytes: int
    md5: str
    sha256: str


def _copy_hashing(source: Path, target: Path) -> _Copy:
    """Copy a file to a new one, hashing the bytes on the way."""
    md5, sha, size = hashlib.md5(usedforsecurity=False), hashlib.sha256(), 0
    with open(source, "rb") as src, open(target, "xb") as dest:
        for block in iter(lambda: src.read(BLOCK), b""):
            dest.write(block)
            md5.update(block)
            sha.update(block)
            size += len(block)
    return _Copy(bytes=size, md5=md5.hexdigest(), sha256=sha.hexdigest())


def place_copy(row: dict[str, str], source: Local, part: Path) -> Placed:
    """Copy a hashed local file into part/<stored_name>, checked against its hash and its row.

    Raises:
        TransferFailed: the copy differs from what was hashed, or from the row, or it failed. The
            reason is given without the file's path, which can name a patient.
    """
    try:
        copied = _copy_hashing(source.path, stored_path(row, part))
    except OSError as e:
        why, hint = e.strerror or type(e).__name__, long_path_hint(e)
        raise TransferFailed(f"copying the file failed: {why}{hint}", retry=not hint) from e
    if copied != (source.bytes, source.md5, source.sha256):
        raise TransferFailed(
            "the copy differs from the file that was hashed (did it change?)", retry=False
        )
    if (
        copied.bytes != int(row["bytes"])
        or (row.get("md5") or copied.md5) != copied.md5
        or (row.get("sha256") or copied.sha256) != copied.sha256
    ):
        raise TransferFailed("the file differs from the manifest's size or checksum", retry=False)
    return Placed(1, copied.bytes, copied.sha256)


class Fetcher(FileFetcher):
    """Copies a local file into the object folder and checks it against its row.

    The file is an import, or a copy of a download that the owner already has (see imports).
    source is the hashed file, None when there is nothing to copy.
    """

    def __init__(self, release: str, source: Local | None = None) -> None:
        super().__init__(release)
        self.source = source

    def fetch(self, row: dict[str, str], part: Path) -> Placed:
        """Copy into part/<stored_name>, checked against the row and the hashed file."""
        if self.source is None:
            raise TransferFailed(
                "manual files are not downloaded: import the file again with radget import",
                retry=False,
            )
        return place_copy(row, self.source, part)


def fetcher(release: str, opts: Any) -> Fetcher:
    """The downloader of a download run. It reports a missing file and fetches none."""
    return Fetcher(release)
