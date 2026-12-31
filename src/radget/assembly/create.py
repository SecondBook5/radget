"""Create a cohort: gather its datasets, apply the recipe, write the tables and the lockfile."""

from __future__ import annotations

import shutil
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

from radget import provenance
from radget.assembly import build as builder
from radget.assembly import clinical_tables, holdings, recipes, store, timing, vocabulary
from radget.assembly.build import Cohort
from radget.assembly.recipes import Recipe
from radget.assembly.records import Gathered
from radget.assembly.vocabulary import Harmonization
from radget.cohort import licences
from radget.cohort.dataset_manifests import (
    built_images_manifest,
    reads_manifest,
    resolve,
    write_card,
)
from radget.cohort.layout import Paths
from radget.errors import RadgetError
from radget.output import Log
from radget.parallel import in_order
from radget.registry import Dataset
from radget.sources import idc
from radget.sources.idc_excerpt import Excerpt

AT_ONCE = 4  # datasets listed and fetched in parallel
PACKAGES = ("duckdb", "pandas", "idc-index-data")  # what the tables depend on, for the lockfile


def create(
    recipe: Recipe,
    datasets: list[Dataset],
    root: Path,
    *,
    accept_licence: bool = False,
    offline: bool = False,
    force: bool = False,
    log: Log = print,
) -> tuple[Path, dict[str, Any]]:
    """Create a cohort under root/cohorts/.

    Args:
        recipe: the recipe. Its name is the cohort's.
        datasets: its datasets, in its order.
        root: the cohort root.
        accept_licence: confirm the terms of the clinical tables to fetch.
        offline: use only what is here already.
        force: replace a cohort of the same name.
        log: where progress lines go.

    Returns:
        The cohort's folder and its lockfile.

    Raises:
        RadgetError: the cohort exists, or no dataset could be read.
        LicenceNotAccepted: terms need a confirmation that was not given.
    """
    target = store.folder(root, recipe.name)
    if target.exists() or target.is_symlink():
        if not force:
            raise RadgetError(f"{target} exists: --force replaces it (downloaded images stay)")
        store.refuse_foreign(target)
    harmonization = vocabulary.load()
    placed = [(ds, resolve(ds, root=root)[1]) for ds in datasets]
    if not offline:
        _confirm(recipe, placed, harmonization, accept_licence)
        problems = _fetch_all(placed, harmonization, log)
    else:
        problems = {}
    gathered = _gather_all(placed, harmonization, problems, offline=offline, log=log)
    if not any(item.holdings or item.found for item in gathered):
        said = "; ".join(f"{g.dataset.dataset_id}: {'; '.join(g.problems)}" for g in gathered)
        raise RadgetError(f"none of the cohort's datasets could be read: {said}")
    cohort = builder.build(recipe, gathered, harmonization)
    if not cohort.tables["patients"]:
        log(f"nobody meets every criterion. Most often unmet: {_most_unmet(cohort)}")
    if cohort.unseen:
        log(f"no patient has {', '.join(cohort.unseen)}: is it written as the tables write it?")
    built = store.staging(target)
    try:
        lock = _write(built, recipe, gathered, cohort, harmonization)
        store.put_in_place(built, target, force=force)
    finally:
        if built.exists():
            shutil.rmtree(built)
    return target, lock


# ----------------------------------------------------------------------
# Gathering
# ----------------------------------------------------------------------


def _obtained(ds: Dataset, paths: Paths) -> bool:
    """Whether a dataset that only its owner gives out has been imported."""
    return ds.obtain is None or built_images_manifest(ds, paths) is not None


def _confirm(
    recipe: Recipe,
    placed: list[tuple[Dataset, Paths]],
    harmonization: Harmonization,
    accept_licence: bool,
) -> None:
    """Ask for every set of terms at once, and record each confirmation on its dataset's card."""
    asked: list[tuple[str, str]] = []
    of: dict[str, tuple[Dataset, Paths]] = {}
    for ds, paths in placed:
        for subject, terms in clinical_tables.terms(ds, harmonization):
            asked.append((subject, terms))
            of[subject] = (ds, paths)
    for subject, record in licences.confirm_all(recipe.name, asked, accept_licence):
        ds, paths = of[subject]
        write_card(ds, paths, confirmation=(subject, record))


def _fetch_all(
    placed: list[tuple[Dataset, Paths]], harmonization: Harmonization, log: Log
) -> dict[str, list[str]]:
    """List and fetch what each dataset lacks here. Returns the problems, by dataset."""

    def fetch(item: tuple[Dataset, Paths]) -> list[str]:
        ds, paths = item
        try:
            if reads_manifest(ds):  # IDC's index is here already
                holdings.listed(ds, paths, log)
            unplaced = timing.fetch(ds, paths, harmonization, log)
            return [*clinical_tables.fetch(ds, paths, harmonization, log), *unplaced]
        except RadgetError as e:
            return [str(e)]

    with ThreadPoolExecutor(max_workers=AT_ONCE) as pool:
        found = list(in_order(pool, fetch, placed))
    return {ds.dataset_id: problems for (ds, _), problems in zip(placed, found, strict=True)}


def _gather_all(
    placed: list[tuple[Dataset, Paths]],
    harmonization: Harmonization,
    problems: dict[str, list[str]],
    *,
    offline: bool,
    log: Log,
) -> list[Gathered]:
    """Read every dataset, those of IDC from one look at its index.

    Without that look each of them asks the index itself, and says what is wrong with it.
    """
    try:
        index = idc.excerpt([ds for ds, _ in placed])
    except RadgetError:
        index = None
    return [
        _gather(ds, paths, harmonization, problems.get(ds.dataset_id, []), offline, log, index)
        for ds, paths in placed
    ]


def _gather(
    ds: Dataset,
    paths: Paths,
    harmonization: Harmonization,
    problems: list[str],
    offline: bool,
    log: Log,
    index: Excerpt | None,
) -> Gathered:
    """Read one dataset. What goes wrong is written down, and the other datasets go on."""
    item = Gathered(ds, problems=list(dict.fromkeys(problems)))
    try:
        if _obtained(ds, paths):
            item.holdings = holdings.read(
                ds, paths, harmonization, offline=offline, log=log, index=index
            )
            if said := holdings.unlisted(ds, paths):
                item.problems.insert(0, said)
        tables = clinical_tables.here(ds, paths, harmonization)
        headers = item.holdings.headers if item.holdings else []
        item.found = clinical_tables.harmonized(ds, tables, headers, harmonization)
        item.crosswalks = {
            crosswalk.file: clinical_tables.crosswalk(tables, crosswalk.file)
            for crosswalk in harmonization.crosswalks
            if crosswalk.other == ds.dataset_id
        }
        item.moments = timing.here(ds, paths, harmonization, tables.files)
        item.pins = [*tables.pins, *item.moments.pins]
        tables.problems += item.moments.problems
        try:
            item.cases = clinical_tables.cases(ds, paths)
        except RadgetError as e:  # the clinical tables can be used without them
            tables.problems.append(str(e))
        compared = clinical_tables.compared(ds, item.found)
        item.compared = compared.said
        if compared.of_other_people:
            item.found = [found for found in item.found if found.of_headers]
            item.cases = []
            tables.problems.append(
                f"{compared.said}: they do not name the same people, so neither the clinical "
                "tables nor the molecular cases are used"
            )
        item.problems += [p for p in tables.problems if p not in item.problems]
    except RadgetError as e:  # nothing of it is used, as half of it could mislead
        problems = list(dict.fromkeys([*item.problems, str(e)]))
        return Gathered(ds, problems=problems, status="failed")
    _judge(item)
    for problem in item.problems:
        log(f"{ds.dataset_id}: {problem}")
    return item


def _judge(item: Gathered) -> None:
    """Set the status of a dataset that was read, and say what keeps it from being whole."""
    if item.dataset.obtain is not None and item.holdings is None:
        item.status = "not obtained"
        item.problems.insert(0, f"only its owner gives out its images: {item.dataset.obtain.url}")
        return
    objects = item.holdings.objects if item.holdings else []
    named = any(thing["patient_id"] for thing in objects)
    if objects and not item.found and not named:
        item.problems.append("none of its files or tables names a patient")
    exams = any(thing["modality"] for thing in objects) or any(f.exams for f in item.found)
    if named and not exams:
        item.problems.append("no rule says which modality its images are, so nobody has an exam")
    item.status = "partly read" if item.problems else "read"


# ----------------------------------------------------------------------
# Writing
# ----------------------------------------------------------------------


def _write(
    built: Path,
    recipe: Recipe,
    gathered: list[Gathered],
    cohort: Cohort,
    harmonization: Harmonization,
) -> dict[str, Any]:
    """Write the cohort's folder. Returns the lockfile."""
    provenance.write_text(built / store.RECIPE, recipes.to_toml(recipe))
    tables = store.write_tables(built / store.TABLES, cohort.tables)
    for item in gathered:
        for group, ids in cohort.objects[item.dataset.dataset_id].items():
            assert item.holdings is not None
            out = provenance.private_dir(built / store.MANIFESTS / item.dataset.dataset_id / group)
            item.holdings.write_manifest(out, group, ids)
    lock = {
        "schema": store.LOCK_SCHEMA,
        "cohort": recipe.name,
        "created_utc": provenance.utc_now(),
        "radget": {
            "version": provenance.radget_version(),
            "commit": provenance.repo_commit(),
            "registry_sha256": gathered[0].dataset.registry_sha256,
            "packages": provenance.package_versions(PACKAGES),
        },
        "harmonization": {"version": harmonization.version, "sha256": harmonization.sha256},
        "recipe": recipe.as_dict(),
        "datasets": [_locked_dataset(item, cohort) for item in gathered],
        "people": _locked_people(cohort),
        "tables": tables,
    }
    provenance.write_json(built / store.LOCK, lock)
    return lock


def _locked_dataset(item: Gathered, cohort: Cohort) -> dict[str, Any]:
    ds = item.dataset
    considered = [
        row for row in cohort.tables["cohort_memberships"] if row["dataset_id"] == ds.dataset_id
    ]
    things = {
        thing["object_id"]: thing for thing in (item.holdings.objects if item.holdings else [])
    }
    checksums = {object_id: thing["checksum"] for object_id, thing in things.items()}
    return {
        "dataset_id": ds.dataset_id,
        "status": item.status,
        "problems": item.problems,
        "source": ds.source,
        "accession": ds.accession,
        "release": item.holdings.release if item.holdings else "",
        "access": ds.access,
        "licence": ds.licence,
        "terms_to_confirm": ds.confirm,
        "patients_considered": len(considered),
        "patients_included": sum(row["included"] for row in considered),
        "clinical_tables": item.pins,
        "tables_and_images": item.compared,
        "objects": {
            group: {
                "objects": len(ids),
                "bytes": sum(things[object_id]["bytes"] for object_id in ids),
                "sha256": store.object_digest(ids, checksums),
            }
            for group, ids in sorted(cohort.objects[ds.dataset_id].items())
        },
    }


def _most_unmet(cohort: Cohort) -> str:
    """The three criteria that left out the most patients, with their counts."""
    reasons = Counter(
        reason
        for row in cohort.tables["cohort_memberships"]
        if row["unmet"]
        for reason in row["unmet"].split("; ")
    )
    return ", ".join(f"{reason} ({count})" for reason, count in reasons.most_common(3)) or "none"


def _locked_people(cohort: Cohort) -> dict[str, Any]:
    """How the people were told apart, in counts."""
    mapped = cohort.tables["identity_mappings"]
    return {
        "records": len(mapped),
        "unique": len({row["person_id"] for row in mapped}),
        "by_rule": dict(Counter(row["rule"] for row in mapped)),
        "unresolved_overlaps": [
            {name: row[name] for name in ("dataset_a", "dataset_b", "relation", "status")}
            for row in cohort.tables["dataset_overlaps"]
            if not row["resolved"]
        ],
    }


def differences(shared: dict[str, Any], made: dict[str, Any]) -> list[str]:
    """What a cohort rebuilt from a shared lockfile has that differs from it."""
    found = []
    if shared["harmonization"] != made["harmonization"]:
        found.append(
            f"harmonization {shared['harmonization'].get('version')} there, "
            f"{made['harmonization']['version']} here"
        )
    before = {entry["dataset_id"]: entry for entry in shared["datasets"]}
    for entry in made["datasets"]:
        name, there = entry["dataset_id"], before.get(entry["dataset_id"])
        if there is None:
            found.append(f"{name}: not in the lockfile")
            continue
        for what in ("release", "status", "patients_included", "clinical_tables", "objects"):
            if there[what] != entry[what]:
                found.append(f"{name}: {what.replace('_', ' ')} differ")
    found += [
        f"{name}: missing here"
        for name in before.keys() - {e["dataset_id"] for e in made["datasets"]}
    ]
    found += [
        f"table {name} differs"
        for name, entry in made["tables"].items()
        if shared["tables"].get(name) != entry
    ]
    return found
