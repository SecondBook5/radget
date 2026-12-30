"""Bring a cohort's objects into the folders of their datasets, check them, and export its tables.

A cohort's manifests are ordinary radget manifests, so transfer, resume, sharing and verification
are those of every dataset. What another cohort or `radget download` placed is found and kept.
"""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any

from radget import provenance
from radget.assembly import clinical_tables, schema, store, vocabulary
from radget.cohort import licences, manifests, pipeline, reuse
from radget.cohort.dataset_manifests import file_name_of, resolve, source_module, write_card
from radget.errors import RadgetError
from radget.fetching.placement import free_space
from radget.fetching.verification import last_completed, verify_manifest
from radget.output import Log
from radget.registry import Dataset
from radget.sources.idc_transfers import row_bytes

FORMATS = ("parquet", "csv", "duckdb")


def groups_of(cohort: Path) -> dict[str, list[tuple[str, Path]]]:
    """{group: (dataset id, manifest folder) of each dataset that has it}."""
    found: dict[str, list[tuple[str, Path]]] = {}
    for summary in sorted((cohort / store.MANIFESTS).glob("*/*/summary.json")):
        folder = summary.parent
        found.setdefault(folder.name, []).append((folder.parent.name, folder))
    return found


def _chosen(
    cohort: Path, lock: dict[str, Any], groups: list[str], registry: dict[str, Dataset]
) -> list[tuple[Dataset, Path]]:
    """The manifests of the groups asked for, in the recipe's order of datasets.

    Raises:
        RadgetError: no dataset of the cohort has one of the groups.
    """
    there = groups_of(cohort)
    if unknown := [group for group in groups if group not in there]:
        raise RadgetError(
            f"no dataset of the cohort has {', '.join(unknown)}: it has {', '.join(sorted(there))}"
        )
    order = [entry["dataset_id"] for entry in lock["datasets"]]
    picked = [item for group in dict.fromkeys(groups) for item in there[group]]
    picked.sort(key=lambda item: order.index(item[0]))
    if gone := {dataset for dataset, _ in picked if dataset not in registry}:
        raise RadgetError(f"no longer registered: {', '.join(sorted(gone))}")
    return [(registry[dataset], folder) for dataset, folder in picked]


# ----------------------------------------------------------------------
# Download
# ----------------------------------------------------------------------


def download(
    cohort: Path,
    lock: dict[str, Any],
    groups: list[str],
    registry: dict[str, Dataset],
    root: Path,
    options: pipeline.Options,
    *,
    accept_licence: bool,
    log: Log,
) -> dict[str, Any]:
    """Fetch the objects of some groups for the cohort's patients.

    Args:
        cohort: the cohort's folder.
        lock: its lockfile.
        groups: the groups, such as ct and seg.
        registry: the registered datasets.
        root: the cohort root.
        options: transfer settings. A limit counts for each dataset and group.
        accept_licence: confirm the datasets' terms.
        log: where progress lines go.

    Returns:
        The shard runs of each dataset and group, as `radget download` gives them.

    Raises:
        RadgetError: a group is in no dataset, or the disk has too little room.
        LicenceNotAccepted: terms need a confirmation that was not given.
    """
    asked_for = _chosen(cohort, lock, groups, registry)
    chosen = [(ds, folder) for ds, folder in asked_for if ds.obtain is None]
    _say_left_out(lock, asked_for, log)
    asked = {ds.dataset_id: ds.confirm for ds, _ in chosen}
    confirmed = dict(licences.confirm_all(lock["cohort"], list(asked.items()), accept_licence))
    if options.limit is None:
        _check_room(chosen, registry, root, log)
    runs: dict[str, dict[str, Any]] = {}
    for ds, folder in chosen:
        _, paths = resolve(ds, root=root)
        if ds.dataset_id in confirmed:
            write_card(ds, paths, confirmation=(ds.dataset_id, confirmed[ds.dataset_id]))
        summary = manifests.read_summary(folder)
        fetcher = source_module(ds.source).fetcher(manifests.release_of(summary), options)
        if held_by := reuse.places(ds, registry.values(), root):
            fetcher = reuse.SharingFetcher(fetcher, held_by)
        log(f"{ds.dataset_id} {folder.name}: {_size(summary)}")
        results = pipeline.run_manifest(
            folder, area=paths.images, fetcher=fetcher, options=options, shard=None, log=log
        )
        runs.setdefault(ds.dataset_id, {})[folder.name] = results
        write_card(ds, paths)
        if any(result["stopped"] for result in results):
            break
    return runs


def _say_left_out(lock: dict[str, Any], asked_for: list[tuple[Dataset, Path]], log: Log) -> None:
    """Name the cohort's datasets that this download takes nothing from, and why."""
    there = {ds.dataset_id: ds for ds, _ in asked_for}
    for entry in lock["datasets"]:
        ds = there.get(entry["dataset_id"])
        if not entry["patients_included"]:
            continue
        if ds is None:
            log(f"{entry['dataset_id']}: has none of these groups")
        elif ds.obtain is not None:
            log(f"{ds.dataset_id}: its files are those you imported; nothing to download")


def _size(summary: dict[str, Any]) -> str:
    count = summary.get("series", summary.get("objects"))
    return f"{count} objects, {summary['bytes'] / 1e9:,.2f} GB"


def _check_room(
    chosen: list[tuple[Dataset, Path]], registry: dict[str, Dataset], root: Path, log: Log
) -> None:
    """Refuse a download that the disk cannot hold. A file held by another dataset needs no room.

    Raises:
        RadgetError: what is missing is larger than what is free.
    """
    missing = 0
    seen: set[str] = set()
    for ds, folder in chosen:
        images = resolve(ds, root=root)[1].images
        summary = manifests.read_summary(folder)
        column = manifests.id_column(summary)
        held_by = reuse.places(ds, registry.values(), root)
        for row in manifests.rows(folder, summary):
            if (
                row[column] not in seen
                and not (images / row["relpath"]).is_dir()
                and not (held_by and reuse.held(row, held_by))
            ):
                missing += row_bytes(row)
            seen.add(row[column])
    free, where = free_space(root)
    log(f"to download: {missing / 1e9:,.2f} GB; free on the disk: {free / 1e9:,.0f} GB")
    if missing > free:
        raise RadgetError(
            f"{missing / 1e9:,.1f} GB to download and {free / 1e9:,.1f} GB free under {where}: "
            "choose fewer groups or another --root"
        )


# ----------------------------------------------------------------------
# Verify
# ----------------------------------------------------------------------


def verify(
    cohort: Path,
    lock: dict[str, Any],
    groups: list[str],
    registry: dict[str, Dataset],
    root: Path,
    *,
    deep: bool,
    workers: int,
    log: Log,
) -> dict[str, Any]:
    """Check the cohort's tables against its lockfile, and its objects against their manifests.

    Args:
        cohort: the cohort's folder.
        lock: its lockfile.
        groups: the groups to check (default: those with an object here).
        registry: the registered datasets.
        root: the cohort root.
        deep: check bytes and checksums, not only presence.
        workers: folders checked in parallel.
        log: where progress lines go.

    Returns:
        passed, the tables that changed, the clinical tables that did, and a verification report
        for each dataset and group.
    """
    asked = _chosen(cohort, lock, groups or sorted(groups_of(cohort)), registry)
    changed = store.changed_tables(cohort, lock)
    clinical = _changed_clinical(lock, registry, root)
    said = [f"table {name} differs from the lockfile" for name in changed]
    said += [
        f"{name}: missing, or not the table that the cohort was made from" for name in clinical
    ]
    for line in said:
        log(line)
    reports, untouched = [], []
    for ds, folder in asked:
        images = resolve(ds, root=root)[1].images
        if not groups and not _started(ds, folder, images):
            untouched.append(f"{ds.dataset_id} {folder.name}")
            continue
        report = verify_manifest(
            folder, images, dataset=ds.dataset_id, deep=deep, workers=workers, log=log
        )
        reports.append({"group": folder.name, **report})
    return {
        "cohort": lock["cohort"],
        "checked_utc": provenance.utc_now(),
        "passed": not changed and not clinical and all(report["passed"] for report in reports),
        "tables_changed": changed,
        "clinical_tables_changed": clinical,
        "objects": reports,
        "not_downloaded": untouched,
    }


def _changed_clinical(lock: dict[str, Any], registry: dict[str, Dataset], root: Path) -> list[str]:
    """The clinical tables that are no longer those the cohort was made from."""
    harmonization = vocabulary.load()
    changed = []
    for entry in lock["datasets"]:
        ds = registry.get(entry["dataset_id"])
        if ds is None or not entry["clinical_tables"]:
            continue
        pins = clinical_tables.here(ds, resolve(ds, root=root)[1], harmonization).pins
        changed += [
            f"{ds.dataset_id} {pin['name']}" for pin in entry["clinical_tables"] if pin not in pins
        ]
    return changed


def _started(ds: Dataset, folder: Path, images: Path) -> bool:
    """Whether a group was downloaded, or has more here than the clinical tables of create.

    The ledger tells of a download whose files are gone since.
    """
    reads = clinical_tables.wanted(ds, vocabulary.load())
    summary = manifests.read_summary(folder)
    named = not manifests.is_idc(summary)  # IDC's rows are series: no table is among them
    return last_completed(folder) is not None or any(
        (images / row["relpath"]).is_dir() and not (named and reads(file_name_of(row)))
        for row in manifests.rows(folder, summary)
    )


# ----------------------------------------------------------------------
# Export
# ----------------------------------------------------------------------


def export(cohort: Path, name: str, to: Path, form: str) -> list[Path]:
    """Copy the cohort's tables, with its recipe and lockfile, to a folder of the user's.

    Args:
        cohort: the cohort's folder.
        name: its name.
        to: a folder that does not exist yet. It is made private, as the tables hold patient ids.
        form: parquet, csv, or duckdb for one database file.

    Returns:
        The files written.

    Raises:
        RadgetError: the format is unknown, or the folder exists.
    """
    if form not in FORMATS:
        raise RadgetError(f"format must be one of {', '.join(FORMATS)}, not {form!r}")
    if to.exists():
        raise RadgetError(f"{to} exists: give a new folder")
    provenance.private_dir(to)
    if form == "duckdb":
        store.database(cohort, to / f"{name}.duckdb").close()
        written = [to / f"{name}.duckdb"]
    elif form == "csv":
        with store.connect(cohort) as db:
            written = [_csv(db, table, to / f"{table}.csv") for table in schema.tables()]
    else:
        written = [
            Path(shutil.copyfile(source, to / source.name))
            for source in sorted((cohort / store.TABLES).glob("*.parquet"))
        ]
    written += [
        Path(shutil.copyfile(cohort / part, to / part)) for part in (store.RECIPE, store.LOCK)
    ]
    for path in written:
        path.chmod(provenance.PRIVATE_FILE)
    return written


def _csv(db: Any, table: str, path: Path) -> Path:
    db.execute(f'SELECT * FROM "{table}"').df().to_csv(path, index=False, lineterminator="\n")
    return path
