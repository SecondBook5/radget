"""A dataset's ZIP archives: find them among its single-file objects, check one, and unpack it (`radget unpack`).

The extraction itself, and its safety checks, are in extract.py; this module picks the archive, checks it
against its checksum and keeps the unpacked copy outside the dataset's folders, which hold downloads only.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any, NamedTuple

from radget import manifests
from radget.errors import IntegrityError, RadgetError
from radget.layout import Paths
from radget.pipeline import built_images_manifest, companion_manifests, identity, label, source_module
from radget.registry import Dataset
from radget.verify import check, expect, ledger_checksums

Log = Callable[[str], None]


class Listed(NamedTuple):
    """One ZIP archive a manifest lists: its source, manifest row, the folder relpaths start from, the manifest."""

    source: str
    row: dict[str, str]
    area: Path
    mdir: Path

    @property
    def label(self) -> str:
        """What messages call it: its published name, or its object id where names can carry identifiers."""
        return label(self.source, self.row)

    @property
    def placed(self) -> bool:
        """True when its object folder exists (downloaded or imported)."""
        return (self.area / self.row["relpath"]).is_dir()


def found(ds: Dataset, paths: Paths, release: str | None = None) -> list[Listed]:
    """Every ZIP archive a dataset's manifests list as a single-file object, placed or not.

    release picks the images manifest (default: the registry's, or the latest built).
    """
    mdirs = companion_manifests(ds, paths)
    images = built_images_manifest(ds, paths, release)
    if images is not None:
        mdirs.insert(0, (ds.source, images))
    out = []
    for source, mdir in mdirs:
        summary = manifests.read_summary(mdir)
        if manifests.is_idc(summary):
            continue
        area = paths.images if source == ds.source and mdir == images else paths.companion_root(source)
        out += [
            Listed(source, row, area, mdir)
            for row in manifests.rows(mdir, summary)
            if (row.get("file_name") or row.get("stored_name", "")).lower().endswith(".zip")
        ]
    return out


def imported(ds: Dataset, archive: Listed) -> bool:
    """True for a companion file the owner imports (radget never fetches it)."""
    return archive.source != ds.source and not source_module(archive.source).FETCHED


def how_to_get(ds: Dataset, archive: Listed) -> str:
    """The command that places a missing archive: download it, or import the file you have."""
    if imported(ds, archive):
        return f"download {archive.label} yourself, then radget import {ds.dataset_id} <file>"
    return f"radget download {ds.dataset_id} (or radget import {ds.dataset_id} <file> for a copy you have)"


def choose(ds: Dataset, listed: list[Listed], file_name: str | None) -> Listed:
    """The archive to unpack: the one named (by file name or object id), else the only one placed (or listed).

    Raises:
        RadgetError: none is listed, the name matches none, or several remain to choose from.
    """
    if not listed:
        raise RadgetError(
            f"{ds.dataset_id}'s manifests list no ZIP archive: build its manifest, then download or import it"
        )
    if file_name:
        chosen = [a for a in listed if file_name in (a.row.get(k) for k in ("file_name", "stored_name", "object_id"))]
        if not chosen:
            public = all(source_module(a.source).PUBLIC_NAMES for a in listed)
            asked = repr(file_name) if public else "by that name"
            raise RadgetError(f"{ds.dataset_id} lists no archive {asked}; it lists {sorted(a.label for a in listed)}")
    else:
        chosen = [a for a in listed if a.placed] or listed
    if len(chosen) > 1:
        labels = sorted(a.label for a in chosen)
        raise RadgetError(f"name the archive with --file-name; {ds.dataset_id} holds {labels}")
    return chosen[0]


def unpack(
    ds: Dataset,
    paths: Paths,
    dest: str | Path,
    *,
    file_name: str | None = None,
    release: str | None = None,
    log: Log = print,
) -> dict[str, Any]:
    """Check one of the dataset's archives against its checksum, then extract it into a new, empty folder.

    The folder must lie outside the dataset's folders, which hold downloads only.

    Raises:
        RadgetError: the archive is not placed yet, or the folder is not allowed.
        IntegrityError: the archive does not match its checksum, or one of its members is unsafe.
    """
    from radget import extract

    target = Path(dest).expanduser().resolve()
    for folder in (paths.dataset_dir, paths.images, paths.manifests):
        if folder is not None and target.is_relative_to(folder.resolve()):
            raise RadgetError(f"unpack outside {folder}: the dataset's folders hold its downloads only")
    archive = choose(ds, found(ds, paths, release), file_name)
    row, mdir = archive.row, archive.mdir
    status, note = check(archive.area / row["relpath"], expect(row, False, ledger_checksums(mdir)), deep=True)
    if status == "missing":
        raise RadgetError(f"{archive.label} is not downloaded yet: {how_to_get(ds, archive)}")
    if status != "ok":
        again = (
            f"radget import {ds.dataset_id} <file> with your copy of it"
            if imported(ds, archive)
            else f"radget verify {ds.dataset_id} --deep, then radget download {ds.dataset_id} --refetch-mismatched"
        )
        raise IntegrityError(f"{archive.label} does not check out ({note}), so it is not opened; replace it: {again}")
    log(f"{archive.label}: checksum ok; extracting into {target}")
    record = {
        "dataset": ds.dataset_id,
        "object_id": row["object_id"],
        "file_name": row.get("file_name") or row["stored_name"],
        "archive_bytes": int(row["bytes"]),
        "archive_md5": row.get("md5") or None,
        "archive_sha256": row.get("sha256") or ledger_checksums(mdir).get(row["object_id"]) or None,
        "manifest_dir": str(mdir),
    }
    got = extract.extract(archive.area / row["relpath"] / row["stored_name"], target, record, archive.label)
    return {"dataset": ds.dataset_id, **identity(archive.source, row), **got}
