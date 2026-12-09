"""Manual companions: files the user downloads and copies in with `radget import`, never fetched.

Some files are only published where radget should not fetch them unattended (a personal Google Drive
share, a page behind a form). The registry names such a file as a companion with source = "manual": where
it comes from (origin), its published name, its licence and citation, and, once known, its sha256 and size.
The user downloads it, and `radget import <dataset> <file>` copies it into the standard layout:

    companions/manual/<accession>/files/<uu>/<object id>/<object id><suffix>

with a one-row manifest (manifests/manual/<accession>-sha256-<first 12 hex>/), a ledger line and a deep
verification, the same records as a download. The object id is uuid5(NAMESPACE_URL, "sha256:<hex>"), so
importing the same file again changes nothing; a companion holds one file (imports.py refuses another). The
local file is read, never moved, executed or unpacked (`radget unpack` extracts an archive, separately and
on request). The same copy, checked against a manifest row's size and checksum, places a file of a download
that the owner already has (imports.py).
"""

from __future__ import annotations

import hashlib
import re
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from radget import manifests
from radget.errors import IntegrityError, RadgetError
from radget.hashing import BLOCK, md5_and_sha256
from radget.layout import companion_relpath
from radget.registry import Companion, Dataset
from radget.sources.common import FileFetcher, safe_ext, summary
from radget.transfer import Placed, TransferFailed, stored_path

GROUP = "files"
COLUMNS = [*manifests.COLUMNS, "accession", "file_name"]
RELEASE = re.compile(r"^sha256-[0-9a-f]{12}$")  # after "<accession>-"

FETCHED = False  # never fetched: the owner downloads the file and runs radget import
LINKS = False  # an imported file carries no patient-to-case table
PUBLIC_NAMES = True  # published file names: the name is the registry's or the user's own


@dataclass(frozen=True)
class Local:
    """A local file to import, with its size and checksums (read once)."""

    path: Path
    bytes: int
    md5: str
    sha256: str


def inspect(path: Path | str) -> Local:
    """Size and checksums of a local file.

    Raises:
        RadgetError: it is not a regular file.
    """
    p = Path(path).expanduser()
    if not p.is_file():
        raise RadgetError(f"{p} is not a file")
    md5, sha = md5_and_sha256(p)
    return Local(p, p.stat().st_size, md5, sha)


def release_of(comp: Companion, local: Local) -> str:
    """<accession>-sha256-<first 12 hex>: the manifest release of a file imported into one companion."""
    return f"{comp.accession}-sha256-{local.sha256[:12]}"


def imported(source_dir: Path, accession: str) -> list[Path]:
    """The manifest folders of the files imported into one companion (manifests/manual/<accession>-sha256-*)."""
    prefix = f"{accession}-"
    return sorted(
        p.parent
        for p in source_dir.glob("*/summary.json")
        if p.parent.name.startswith(prefix) and RELEASE.match(p.parent.name[len(prefix) :])
    )


def object_id(local: Local) -> str:
    """uuid5(NAMESPACE_URL, "sha256:<hex>"): the imported file's folder name."""
    return str(uuid.uuid5(uuid.NAMESPACE_URL, f"sha256:{local.sha256}"))


def check(comp: Companion, local: Local, expect_sha256: str | None) -> None:
    """Refuse a file whose sha256 or size differs from the one given or pinned in the registry.

    Raises:
        IntegrityError: the file is not the one expected.
    """
    if expect_sha256 and local.sha256 != expect_sha256.strip().lower():
        raise IntegrityError(f"{local.path.name}: sha256 {local.sha256} differs from the expected {expect_sha256}")
    if comp.sha256 and local.sha256 != comp.sha256:
        raise IntegrityError(f"{local.path.name}: sha256 differs from the registry's pin for {comp.accession}")
    if comp.bytes and local.bytes != comp.bytes:
        raise IntegrityError(f"{local.path.name}: {local.bytes} bytes, the registry pins {comp.bytes}")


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
    """The one-row manifest of an imported file (one companion); without a local file there is nothing to list.

    Raises:
        RadgetError: no local file was given (manual files are imported, not listed from a provider).
    """
    if local is None or len(comps) != 1:
        names = ", ".join(c.accession for c in comps)
        raise RadgetError(
            f"{names}: radget does not fetch manual companions; download the file yourself, then run "
            f"radget import {ds.dataset_id} <file>"
        )
    comp = comps[0]
    oid = object_id(local)
    name = comp.file_name or local.path.name
    row = {
        "object_id": oid,
        "relpath": companion_relpath(comp.accession, GROUP, oid),
        "stored_name": oid + safe_ext(name),
        "group": GROUP,
        "files": 1,
        "bytes": local.bytes,
        "md5": local.md5,
        "sha256": local.sha256,
        "url": "",
        "version": release,
        "licence": comp.licence,
        "accession": comp.accession,
        "file_name": name,
    }
    info = summary(
        ds.dataset_id,
        "manual",
        [comp.accession],
        release,
        "none: imported from a local file with radget import",
        acquisition="manual",
        origin=comp.origin,
        published_name=comp.file_name or None,
        sha256_expected_by_user=expected,
        sha256_pinned_in_registry=bool(comp.sha256),
        groups=[GROUP],
    )
    return manifests.build(out, [row], shards=1, summary=info, columns=COLUMNS, force=force)


class Fetcher(FileFetcher):
    """Copies a local file into the object folder, hashing it on the way; checks it against the manifest row."""

    def __init__(self, release: str, source: Local | None = None) -> None:
        """Set up for one manifest release; source is the hashed local file (None: nothing to copy from)."""
        super().__init__(release)
        self.source = source

    def fetch(self, row: dict[str, str], part: Path) -> Placed:
        """Copy the file into part/<stored_name>; its size and checksums must match the row and the hashed file."""
        if self.source is None:
            raise TransferFailed(
                "manual files are not downloaded: import the file again with radget import", retry=False
            )
        stored = stored_path(row, part)
        md5, sha, n = hashlib.md5(usedforsecurity=False), hashlib.sha256(), 0
        with open(self.source.path, "rb") as src, open(stored, "xb") as dest:
            for block in iter(lambda: src.read(BLOCK), b""):
                dest.write(block)
                md5.update(block)
                sha.update(block)
                n += len(block)
        got = (n, md5.hexdigest(), sha.hexdigest())
        if got != (self.source.bytes, self.source.md5, self.source.sha256):
            raise TransferFailed("the copy differs from the file that was hashed (did it change?)", retry=False)
        if n != int(row["bytes"]) or (row.get("md5") or got[1]) != got[1] or (row.get("sha256") or got[2]) != got[2]:
            raise TransferFailed("the file differs from the manifest's size or checksum", retry=False)
        return Placed(1, n, got[2])


def fetcher(release: str, opts: Any) -> Fetcher:
    """The fetcher of a download run: an imported file that went missing is reported, never fetched."""
    return Fetcher(release)
