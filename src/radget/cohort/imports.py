"""`radget import`: copy a file the owner has into a dataset, with the records of a download.

The file belongs either to a manual companion, which radget never fetches (a personal Google Drive
share, a page behind a form), or to the images manifest, where its size and checksum find it (a
Zenodo zip, say). It is checked, copied into a .partial folder (never moved, unpacked or run),
checked again, renamed into place and made read-only, with a ledger line and a deep check. A
companion holds one file. Importing it again replaces the earlier copy only if that one no longer
matches its checksum.
"""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING, Any

from radget.cohort import extract, manifests
from radget.cohort.dataset_manifests import (
    built_images_manifest,
    identity,
    label,
    source_module,
    write_card,
)
from radget.cohort.layout import Paths
from radget.cohort.licences import confirm
from radget.errors import IntegrityError, RadgetError
from radget.fetching import refetch, transfer
from radget.fetching.verification import check, expect, ledger_checksums, verify_manifest
from radget.output import Log
from radget.registry import Companion, Dataset

if TYPE_CHECKING:  # the source modules are imported when a file is imported, not before
    from radget.sources import manual


# ----------------------------------------------------------------------
# What the file can be
# ----------------------------------------------------------------------


def imported_companions(ds: Dataset) -> list[Companion]:
    """The dataset's companions whose files the owner imports."""
    return [companion for companion in ds.companions if not source_module(companion.source).FETCHED]


def manual_companion(ds: Dataset, accession: str | None) -> Companion:
    """The manual companion with that accession, or the only one.

    Raises:
        RadgetError: there is none, or there are several to choose from.
    """
    candidates = imported_companions(ds)
    if accession:
        candidates = [companion for companion in candidates if companion.accession == accession]
    if len(candidates) == 1:
        return candidates[0]
    if not candidates:
        raise RadgetError(
            f"{ds.dataset_id} has no manual companion{f' {accession!r}' if accession else ''}"
        )
    accessions = [companion.accession for companion in candidates]
    raise RadgetError(f"{ds.dataset_id} has several manual companions; name one: {accessions}")


def same_size_rows(
    ds: Dataset, paths: Paths, size: int, release: str | None
) -> tuple[Path | None, list[dict[str, str]]]:
    """The built images manifest, and its rows that a file of this size could be.

    Those are its single-file rows of that size that carry a checksum. The manifest is None when
    none is built.
    """
    manifest_dir = built_images_manifest(ds, paths, release)
    if manifest_dir is None:
        return None, []
    summary = manifests.read_summary(manifest_dir)
    if manifests.is_idc(summary):
        return manifest_dir, []
    rows = [
        row
        for row in manifests.rows(manifest_dir, summary)
        if row.get("stored_name")
        and int(row["bytes"]) == size
        and (row.get("md5") or row.get("sha256"))
    ]
    return manifest_dir, rows


# ----------------------------------------------------------------------
# Import
# ----------------------------------------------------------------------


def import_file(
    ds: Dataset,
    paths: Paths,
    file: str | Path,
    *,
    companion: str | None = None,
    expect_sha256: str | None = None,
    accept_licence: bool = False,
    release: str | None = None,
    log: Log = print,
) -> dict[str, Any]:
    """Import a file the owner has.

    Without companion, a file whose size matches a single-file row of the built images manifest is
    placed as that row's object, and its checksum must match too. Any other file goes to the manual
    companion.

    Args:
        ds: the dataset.
        paths: its folders.
        file: the file to copy.
        companion: the accession of the manual companion the file belongs to.
        expect_sha256: refuse the file unless it has this sha256.
        accept_licence: confirm the terms, where there are any.
        release: the images manifest's release.
        log: where progress lines go.

    Returns:
        The record of the import and of its verification.

    Raises:
        RadgetError: the file has nowhere to go, or the companion already holds another one.
        IntegrityError: the file does not have the expected checksum.
        LicenceNotAccepted: there are terms, and they were not accepted.
    """
    path = Path(file).expanduser()
    if not path.is_file():
        raise RadgetError(f"{path} is not a file")
    if companion is None:
        manifest_dir, rows = same_size_rows(ds, paths, path.stat().st_size, release)
        if rows and manifest_dir is not None:
            return adopt(
                ds,
                paths,
                path,
                mdir=manifest_dir,
                rows=rows,
                expect_sha256=expect_sha256,
                accept=accept_licence,
                log=log,
            )
        if not imported_companions(ds):
            raise _nowhere_to_import(ds, path, manifest_dir)
    return _import_companion_file(
        ds,
        paths,
        path=path,
        companion=manual_companion(ds, companion),
        expect_sha256=expect_sha256,
        accept=accept_licence,
        log=log,
    )


def _nowhere_to_import(ds: Dataset, path: Path, manifest_dir: Path | None) -> RadgetError:
    """The error for a file that the manifest does not list and no companion takes."""
    if manifest_dir is None:
        return RadgetError(
            f"{ds.dataset_id} has no manual companion, and its images manifest is not built: run "
            f"radget manifest {ds.dataset_id}, then import a file of it"
        )
    name = _shown_name(ds, path)
    return RadgetError(
        f"{name} is none of {ds.dataset_id}'s files: no file of {manifest_dir} has its size"
    )


# ----------------------------------------------------------------------
# A manual companion's file
# ----------------------------------------------------------------------


def _import_companion_file(
    ds: Dataset,
    paths: Paths,
    *,
    path: Path,
    companion: Companion,
    expect_sha256: str | None,
    accept: bool,
    log: Log,
) -> dict[str, Any]:
    """Place a manual companion's file under its own manifest, and check it."""
    from radget.sources import manual

    subject = f"{ds.dataset_id} manual:{companion.accession}"
    confirmation = confirm(subject, companion.confirm, accept)
    local = manual.inspect(path)
    manual.check(companion, local, expect_sha256)
    name = companion.file_name or local.path.name
    members = extract.count_members(local.path, name) if name.lower().endswith(".zip") else None
    release = manual.release_of(companion, local)
    manifest_dir = paths.manifest_dir("manual", release)
    _refuse_a_second_file(paths, companion, manifest_dir)
    if not manifests.is_built(manifest_dir):
        manual.build_manifest(
            ds,
            [companion],
            manifest_dir,
            release=release,
            local=local,
            expected=bool(expect_sha256),
        )
    area = paths.companion_root("manual")
    # a damaged earlier copy is removed, so that it is placed again
    refetch.clear_mismatched(manifest_dir, area, {manual.object_id(local)}, log=log)
    shard = transfer.run_shard(
        manifest_dir / manifests.shard_name(0),
        area=area,
        fetcher=manual.Fetcher(release, local),
        workers=1,
        retries=1,
        log=log,
    )
    report = verify_manifest(manifest_dir, area, dataset=ds.dataset_id, deep=True, log=log)
    write_card(ds, paths, confirmation=confirmation)
    return {
        "dataset": ds.dataset_id,
        "companion": f"manual:{companion.accession}",
        "origin": companion.origin,
        "licence": companion.licence,
        "sha256": local.sha256,
        "bytes": local.bytes,
        **({"zip_members": members} if members is not None else {}),
        "manifest_dir": str(manifest_dir),
        "import": shard,
        "verify": {k: report[k] for k in ("passed", "check", "complete", "objects_expected")},
    }


def _refuse_a_second_file(paths: Paths, companion: Companion, manifest_dir: Path) -> None:
    """Refuse the file when the companion holds one already, under another manifest."""
    from radget.sources import manual

    for held in manual.imported(paths.manifests / "manual", companion.accession):
        if held != manifest_dir:
            raise RadgetError(
                f"{companion.accession} already holds another file (manifest {held}); "
                "a companion holds one file. To replace it, remove that folder and "
                f"{paths.companion_root('manual') / companion.accession} "
                "(chmod -R u+w first), then import again"
            )


def _shown_name(ds: Dataset, path: Path) -> str:
    """What messages call the user's file: its name, unless such names can carry identifiers."""
    return path.name if source_module(ds.source).PUBLIC_NAMES else "the file"


# ----------------------------------------------------------------------
# A file of the images manifest
# ----------------------------------------------------------------------


def adopt(
    ds: Dataset,
    paths: Paths,
    path: Path,
    mdir: Path,
    rows: list[dict[str, str]],
    *,
    expect_sha256: str | None,
    accept: bool,
    log: Log,
) -> dict[str, Any]:
    """Place a local copy of a file of the images manifest as that row's object.

    path is the local file, mdir the images manifest and rows its rows of the file's size. accept
    says whether the dataset's terms are confirmed. The other arguments are those of import_file.

    Returns:
        The object, the file's checksums and the verification of this file.

    Raises:
        IntegrityError: the file has the size of a published file but not its checksum.
        LicenceNotAccepted: there are terms, and they were not accepted.
    """
    from radget.sources import manual

    confirmation = confirm(ds.dataset_id, ds.confirm, accept)
    local = manual.inspect(path)
    row = _published_row(ds, path, local=local, rows=rows, expect_sha256=expect_sha256)
    summary = manifests.read_summary(mdir)
    log(
        f"{_shown_name(ds, path)}: size and checksum match the manifest; "
        f"placing it as object {row['object_id']}"
    )
    # the copier writes the same ledger line as a download of a single file
    copier = manual.Fetcher(summary["release"], local)
    # a damaged copy placed earlier is removed, so that it is placed again
    refetch.clear_mismatched(mdir, paths.images, {row["object_id"]}, log=log)
    run = transfer.run_shard(
        shard_of(mdir, summary, row["object_id"]),
        area=paths.images,
        fetcher=copier,
        workers=1,
        retries=1,
        log=log,
        only={row["object_id"]},
    )
    expected = expect(row, idc=False, recorded=ledger_checksums(mdir))
    status, note = check(paths.images / row["relpath"], expected, deep=True)
    write_card(ds, paths, confirmation=confirmation)
    return {
        "dataset": ds.dataset_id,
        **identity(ds.source, row),
        "group": row["group"],
        "release": summary["release"],
        "sha256": local.sha256,
        "md5": local.md5,
        "bytes": local.bytes,
        "manifest_dir": str(mdir),
        "import": run,
        "verify": {
            "passed": status == "ok",
            "check": "deep (size and checksum) of this file",
            "status": status,
            "note": note,
        },
    }


def _published_row(
    ds: Dataset,
    path: Path,
    *,
    local: manual.Local,
    rows: list[dict[str, str]],
    expect_sha256: str | None,
) -> dict[str, str]:
    """The row, among those of the file's size, whose checksums the file has."""
    if expect_sha256 and local.sha256 != expect_sha256.strip().lower():
        raise IntegrityError(
            f"{_shown_name(ds, path)}: sha256 {local.sha256} "
            f"differs from the expected {expect_sha256}"
        )
    matches = [
        row
        for row in rows
        if (row.get("md5") or local.md5) == local.md5
        and (row.get("sha256") or local.sha256) == local.sha256
    ]
    if not matches:
        labels = sorted(label(ds.source, row) for row in rows)
        raise IntegrityError(
            f"{_shown_name(ds, path)} has the size of {labels} but not its checksum: "
            "it is not the published file (an incomplete or altered copy); download it again"
        )
    return matches[0]


def shard_of(mdir: Path, summary: dict[str, Any], object_id: str) -> Path:
    """The shard file that lists an object."""
    for shard in manifests.check_shards(mdir, summary):
        if any(row["object_id"] == object_id for row in manifests.read_csv(shard)):
            return shard
    # not reached: the row came from these shards
    raise RadgetError(f"{mdir} lists no object {object_id}")  # pragma: no cover
