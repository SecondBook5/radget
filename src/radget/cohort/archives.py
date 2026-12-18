"""Find, check and unpack a dataset's ZIP archives (`radget unpack`).

This module picks the archive among the dataset's single-file objects and checks it against its
checksum. extract.py unpacks it, with its safety checks. The unpacked copy must be outside the
dataset's folders, which hold downloads only.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, NamedTuple

from radget.cohort import manifests
from radget.cohort.dataset_manifests import (
    built_images_manifest,
    companion_manifests,
    file_name_of,
    identity,
    label,
    source_module,
)
from radget.cohort.layout import Paths
from radget.errors import IntegrityError, RadgetError
from radget.fetching.verification import check, expect, ledger_checksums
from radget.output import Log
from radget.registry import Dataset

# ----------------------------------------------------------------------
# The archives a dataset lists
# ----------------------------------------------------------------------


class Listed(NamedTuple):
    """One ZIP archive that a manifest lists."""

    source: str
    row: dict[str, str]  # its manifest row
    area: Path  # the folder relpaths start from
    mdir: Path  # the manifest folder

    @property
    def label(self) -> str:
        """Its published name, or its object id where names can carry identifiers."""
        return label(self.source, self.row)

    @property
    def placed(self) -> bool:
        """Whether its object folder exists (downloaded or imported)."""
        return (self.area / self.row["relpath"]).is_dir()


def found(ds: Dataset, paths: Paths, release: str | None = None) -> list[Listed]:
    """Every ZIP archive that the dataset's manifests list as a single-file object, placed or not.

    release picks the images manifest (default: the registry's, or the latest built).
    """
    manifest_dirs = companion_manifests(ds, paths)
    images = built_images_manifest(ds, paths, release)
    if images is not None:
        manifest_dirs.insert(0, (ds.source, images))
    listed = []
    for source, manifest_dir in manifest_dirs:
        summary = manifests.read_summary(manifest_dir)
        if manifests.is_idc(summary):
            continue
        if source == ds.source and manifest_dir == images:
            area = paths.images
        else:
            area = paths.companion_root(source)
        listed += [
            Listed(source=source, row=row, area=area, mdir=manifest_dir)
            for row in manifests.rows(manifest_dir, summary)
            if _is_zip(row)
        ]
    return listed


def _is_zip(row: dict[str, str]) -> bool:
    name = row.get("file_name") or row.get("stored_name", "")
    return name.lower().endswith(".zip")


def imported(ds: Dataset, archive: Listed) -> bool:
    """Whether it is a companion file that the owner imports, as radget never fetches it."""
    return archive.source != ds.source and not source_module(archive.source).FETCHED


def how_to_get(ds: Dataset, archive: Listed) -> str:
    """What to do about a missing archive: download it, or import a copy."""
    if imported(ds, archive):
        return f"download {archive.label} yourself, then radget import {ds.dataset_id} <file>"
    return (
        f"radget download {ds.dataset_id} "
        f"(or radget import {ds.dataset_id} <file> for a copy you have)"
    )


# ----------------------------------------------------------------------
# Choosing one and unpacking it
# ----------------------------------------------------------------------


def choose(ds: Dataset, listed: list[Listed], file_name: str | None) -> Listed:
    """The archive to unpack: the one named, else the only one that is placed, or listed.

    Raises:
        RadgetError: none is listed, the name (file name or object id) matches none, or several
            remain to choose from.
    """
    if not listed:
        raise RadgetError(
            f"{ds.dataset_id}'s manifests list no ZIP archive: "
            "build its manifest, then download or import it"
        )
    if file_name:
        chosen = _named(ds, listed, file_name)
    else:
        chosen = [archive for archive in listed if archive.placed] or listed
    if len(chosen) > 1:
        labels = sorted(archive.label for archive in chosen)
        raise RadgetError(f"name the archive with --file-name; {ds.dataset_id} holds {labels}")
    return chosen[0]


def _named(ds: Dataset, listed: list[Listed], file_name: str) -> list[Listed]:
    """The archives that a file name or object id stands for. Raises when there is none."""
    keys = ("file_name", "stored_name", "object_id")
    chosen = [archive for archive in listed if file_name in (archive.row.get(key) for key in keys)]
    if not chosen:
        public = all(source_module(archive.source).PUBLIC_NAMES for archive in listed)
        asked = repr(file_name) if public else "by that name"
        raise RadgetError(
            f"{ds.dataset_id} lists no archive {asked}; "
            f"it lists {sorted(archive.label for archive in listed)}"
        )
    return chosen


def unpack(
    ds: Dataset,
    paths: Paths,
    dest: str | Path,
    *,
    file_name: str | None = None,
    release: str | None = None,
    log: Log = print,
) -> dict[str, Any]:
    """Check one of the dataset's archives against its checksum, then extract it.

    Args:
        ds: the dataset.
        paths: its folders.
        dest: a new or empty folder outside the dataset's folders, which hold downloads only.
        file_name: which archive, by file name or object id, when there are several.
        release: the images manifest's release (default: the registry's, or the latest built).
        log: where progress lines go.

    Returns:
        The dataset, the archive's object id (and name, where public), the counts and the paths.

    Raises:
        RadgetError: the archive is not placed yet, or the folder is not allowed.
        IntegrityError: the archive does not match its checksum, or one of its members is unsafe.
    """
    from radget.cohort import extract

    target = Path(dest).expanduser().resolve()
    _refuse_inside_dataset(paths, target)
    archive = choose(ds, found(ds, paths, release), file_name)
    _check_archive(ds, archive)
    log(f"{archive.label}: checksum ok; extracting into {target}")
    row = archive.row
    zip_file = archive.area / row["relpath"] / row["stored_name"]
    record = _listing_record(ds, archive)
    got = extract.extract(zip_file, target, record=record, label=archive.label)
    return {"dataset": ds.dataset_id, **identity(archive.source, row), **got}


def _refuse_inside_dataset(paths: Paths, target: Path) -> None:
    if paths.clinical is not None and target.is_relative_to(paths.clinical.resolve()):
        raise RadgetError(f"unpack outside {paths.clinical}: radget clinical writes it")
    for folder in (paths.dataset_dir, paths.images, paths.manifests):
        if folder is not None and target.is_relative_to(folder.resolve()):
            raise RadgetError(
                f"unpack outside {folder}: the dataset's folders hold its downloads only"
            )


def _check_archive(ds: Dataset, archive: Listed) -> None:
    """Refuse an archive that is not placed or does not match its checksum."""
    expected = expect(archive.row, idc=False, recorded=ledger_checksums(archive.mdir))
    status, note = check(archive.area / archive.row["relpath"], expected, deep=True)
    if status == "missing":
        raise RadgetError(f"{archive.label} is not downloaded yet: {how_to_get(ds, archive)}")
    if status != "ok":
        if imported(ds, archive):
            again = f"radget import {ds.dataset_id} <file> with your copy of it"
        else:
            again = (
                f"radget verify {ds.dataset_id} --deep, "
                f"then radget download {ds.dataset_id} --refetch-mismatched"
            )
        raise IntegrityError(
            f"{archive.label} does not check out ({note}), so it is not opened; replace it: {again}"
        )


def _listing_record(ds: Dataset, archive: Listed) -> dict[str, Any]:
    """What the listing of an unpacked archive says about it."""
    row, manifest_dir = archive.row, archive.mdir
    return {
        "dataset": ds.dataset_id,
        "object_id": row["object_id"],
        "file_name": file_name_of(row),
        "archive_bytes": int(row["bytes"]),
        "archive_md5": row.get("md5") or None,
        "archive_sha256": row.get("sha256")
        or ledger_checksums(manifest_dir).get(row["object_id"])
        or None,
        "manifest_dir": str(manifest_dir),
    }
