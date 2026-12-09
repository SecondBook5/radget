"""`radget import`: copy a file the owner already has into a dataset, with the records of a download.

Two kinds of file come in this way:

* a manual companion's file, which radget never fetches (a personal Google Drive share, a page behind a
  form). It is checked against any expected or pinned sha256 (and, for a .zip, that it is a ZIP archive),
  then placed under its own manifest. A companion holds one file: another one is refused.
* a file of a download the owner already has (a Zenodo zip fetched on a laptop, say). Its size and checksum
  must equal those of one row of the dataset's built images manifest (Zenodo's MD5, a pinned sha256), and it
  is placed as that row's object, so the download skips it and verification checks it like any other.

Either way the file is hashed first, copied (never moved, unpacked or run) into a .partial folder, checked
again, renamed into place and made read-only, with a ledger line and a deep check. Importing the same file
again replaces a copy placed earlier only if that copy no longer matches its checksum (recorded in
ledger/removed.tsv).
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

from radget import extract, manifests, transfer
from radget.errors import IntegrityError, RadgetError
from radget.layout import Paths
from radget.pipeline import built_images_manifest, confirm, identity, label, source_module, write_card
from radget.registry import Companion, Dataset
from radget.verify import check, expect, ledger_checksums, verify_manifest

Log = Callable[[str], None]


def imported_companions(ds: Dataset) -> list[Companion]:
    """The dataset's companions whose files the owner imports (radget does not fetch them)."""
    return [c for c in ds.companions if not source_module(c.source).FETCHED]


def manual_companion(ds: Dataset, accession: str | None) -> Companion:
    """The dataset's manual companion of that accession (or its only one)."""
    manual = imported_companions(ds)
    if accession:
        manual = [c for c in manual if c.accession == accession]
    if len(manual) == 1:
        return manual[0]
    if not manual:
        raise RadgetError(f"{ds.dataset_id} has no manual companion{f' {accession!r}' if accession else ''}")
    raise RadgetError(f"{ds.dataset_id} has several manual companions; name one: {[c.accession for c in manual]}")


def same_size_rows(
    ds: Dataset, paths: Paths, size: int, release: str | None
) -> tuple[Path | None, list[dict[str, str]]]:
    """The built images manifest and its single-file rows of this size that carry a checksum."""
    mdir = built_images_manifest(ds, paths, release)
    if mdir is None:
        return None, []
    summary = manifests.read_summary(mdir)
    if manifests.is_idc(summary):
        return mdir, []
    rows = [
        r
        for r in manifests.rows(mdir, summary)
        if r.get("stored_name") and int(r["bytes"]) == size and (r.get("md5") or r.get("sha256"))
    ]
    return mdir, rows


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
    """Import a file the owner has: a manual companion's file, or a file of the dataset's images manifest.

    Without companion, a file whose size matches a single-file row of the built images manifest is placed as
    that row's object (its checksum must match too); any other file goes to the manual companion.
    """
    from radget.sources import manual

    path = Path(file).expanduser()
    if not path.is_file():
        raise RadgetError(f"{path} is not a file")
    if companion is None:
        mdir, rows = same_size_rows(ds, paths, path.stat().st_size, release)
        if rows and mdir is not None:
            return adopt(ds, paths, path, mdir, rows, expect_sha256=expect_sha256, accept=accept_licence, log=log)
        if not imported_companions(ds):
            if mdir is None:
                raise RadgetError(
                    f"{ds.dataset_id} has no manual companion, and its images manifest is not built: run "
                    f"radget manifest {ds.dataset_id}, then import a file of it"
                )
            raise RadgetError(f"{_own(ds, path)} is none of {ds.dataset_id}'s files: no file of {mdir} has its size")
    comp = manual_companion(ds, companion)
    confirmation = confirm(f"{ds.dataset_id} manual:{comp.accession}", comp.confirm, accept_licence)
    local = manual.inspect(path)
    manual.check(comp, local, expect_sha256)
    name = comp.file_name or local.path.name
    members = extract.count_members(local.path, name) if name.lower().endswith(".zip") else None
    release_ = manual.release_of(comp, local)
    mdir = paths.manifest_dir("manual", release_)
    for held in manual.imported(paths.manifests / "manual", comp.accession):
        if held != mdir:
            raise RadgetError(
                f"{comp.accession} already holds another file (manifest {held}); a companion holds one file. "
                f"To replace it, remove that folder and {paths.companion_root('manual') / comp.accession} "
                "(chmod -R u+w first), then import again"
            )
    if not (mdir / "summary.json").exists():
        manual.build_manifest(ds, [comp], mdir, release=release_, local=local, expected=bool(expect_sha256))
    area = paths.companion_root("manual")
    transfer.clear_mismatched(mdir, area, {manual.object_id(local)}, log=log)  # a damaged earlier copy
    shard = transfer.run_shard(
        mdir / manifests.shard_name(0), area, manual.Fetcher(release_, local), workers=1, retries=1, log=log
    )
    report = verify_manifest(mdir, area, dataset=ds.dataset_id, deep=True, log=log)
    write_card(ds, paths, confirmation=confirmation)
    return {
        "dataset": ds.dataset_id,
        "companion": f"manual:{comp.accession}",
        "origin": comp.origin,
        "licence": comp.licence,
        "sha256": local.sha256,
        "bytes": local.bytes,
        **({"zip_members": members} if members is not None else {}),
        "manifest_dir": str(mdir),
        "import": shard,
        "verify": {k: report[k] for k in ("passed", "check", "complete", "objects_expected")},
    }


def _own(ds: Dataset, path: Path) -> str:
    """What messages call the user's file: its name, unless the source's names can carry identifiers."""
    return path.name if source_module(ds.source).PUBLIC_NAMES else "the file"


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
    """Place a local copy of a file of the images manifest as that row's object, checked against its checksum.

    Raises:
        IntegrityError: the file has the size of a published file but not its checksum.
    """
    from radget.sources import manual

    confirmation = confirm(ds.dataset_id, ds.confirm, accept)
    local = manual.inspect(path)
    if expect_sha256 and local.sha256 != expect_sha256.strip().lower():
        raise IntegrityError(f"{_own(ds, path)}: sha256 {local.sha256} differs from the expected {expect_sha256}")
    match = [
        r
        for r in rows
        if (r.get("md5") or local.md5) == local.md5 and (r.get("sha256") or local.sha256) == local.sha256
    ]
    if not match:
        labels = sorted(label(ds.source, r) for r in rows)
        raise IntegrityError(
            f"{_own(ds, path)} has the size of {labels} but not its checksum: it is not the published file "
            "(an incomplete or altered copy); download it again"
        )
    row = match[0]
    summary = manifests.read_summary(mdir)
    log(f"{_own(ds, path)}: size and checksum match the manifest; placing it as object {row['object_id']}")
    copier = manual.Fetcher(summary["release"], local)  # the ledger line of any single-file download
    transfer.clear_mismatched(mdir, paths.images, {row["object_id"]}, log=log)  # a damaged copy placed earlier
    run = transfer.run_shard(
        shard_of(mdir, summary, row["object_id"]),
        paths.images,
        copier,
        workers=1,
        retries=1,
        log=log,
        only={row["object_id"]},
    )
    status, note = check(paths.images / row["relpath"], expect(row, False, ledger_checksums(mdir)), deep=True)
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


def shard_of(mdir: Path, summary: dict[str, Any], object_id: str) -> Path:
    """The shard file of a manifest that lists an object."""
    for shard in manifests.check_shards(mdir, summary):
        if any(r["object_id"] == object_id for r in manifests.read_csv(shard)):
            return shard
    raise RadgetError(f"{mdir} lists no object {object_id}")  # pragma: no cover: the row came from these shards
