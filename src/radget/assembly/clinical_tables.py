"""Fetch and read the clinical tables a cohort needs, and nothing else of a dataset.

The tables are ordinary objects of the dataset's own manifests, placed where `radget download` would
place them. So a later download finds them there, and no table is fetched twice.
"""

from __future__ import annotations

import json
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

from radget.assembly import people, published
from radget.assembly.harmonize import HEADERS, Found, Row, apply
from radget.assembly.vocabulary import Harmonization, TableMap
from radget.cohort import clinical, links, manifests, pipeline
from radget.cohort.dataset_manifests import (
    built_images_manifest,
    by_source,
    companion_manifests,
    file_name_of,
    not_built,
    reads_manifest,
    source_module,
)
from radget.cohort.layout import Paths
from radget.cohort.licences import companion_terms
from radget.errors import RadgetError
from radget.output import Log
from radget.registry import Companion, Dataset

WORKERS = 4

# How many patients must have a sex in both places, and what share of them must agree
FEWEST_COMPARED = 20
LEAST_AGREEMENT = 0.9
MOST_BY_CHANCE = 0.8  # agreement of shuffled ids above which the comparison shows nothing


@dataclass
class Tables:
    """The clinical tables of one dataset that are here, by published name."""

    files: list[tuple[str, Path]] = field(default_factory=list)
    pins: list[dict[str, Any]] = field(default_factory=list)  # name, bytes and sha256, for the lock
    problems: list[str] = field(default_factory=list)


def wanted(ds: Dataset, harmonization: Harmonization) -> Callable[[str], bool]:
    """A test of whether a map or a crosswalk reads the published file of a name."""
    maps = harmonization.maps_for(ds.dataset_id)
    crosswalks = {one.file for one in harmonization.crosswalks if one.other == ds.dataset_id}
    return lambda name: name in crosswalks or any(table.reads(name) for table in maps)


def terms(ds: Dataset, harmonization: Harmonization) -> list[tuple[str, str]]:
    """(subject, terms) that fetching the dataset's clinical tables needs confirmed."""
    asked = []
    maps = harmonization.maps_for(ds.dataset_id)
    if reads_manifest(ds) and any(table.files != (HEADERS,) for table in maps):
        asked.append((ds.dataset_id, ds.confirm))  # its tables may be among its own files
    held = tuple(one for one in ds.companions if _may_hold(ds, one, harmonization))
    asked += companion_terms(replace(ds, companions=held))
    return [(subject, text) for subject, text in asked if text]


def _may_hold(ds: Dataset, companion: Companion, harmonization: Harmonization) -> bool:
    """Whether a companion can hold a table that is read: its names say so, or are not listed."""
    names = [file.name for file in companion.files]
    names += [file.name for file in companion.downloads]
    return not names or any(map(wanted(ds, harmonization), names))


# ----------------------------------------------------------------------
# Fetching
# ----------------------------------------------------------------------


def fetch(ds: Dataset, paths: Paths, harmonization: Harmonization, log: Log) -> list[str]:
    """Build the missing companion manifests and place the tables. Returns what was not listed.

    A table that did not arrive is not reported here: here() finds which are missing.
    """
    problems = _build_companions(ds, paths, harmonization, log)
    places = [
        (source, manifest_dir, paths.companion_root(source))
        for source, manifest_dir in companion_manifests(ds, paths)
        if source_module(source).FETCHED
    ]
    own = built_images_manifest(ds, paths) if reads_manifest(ds) else None
    if own is not None:
        places.append((ds.source, own, paths.images))
    reads = wanted(ds, harmonization)
    for source, manifest_dir, area in places:
        ids = {
            row["object_id"]
            for row in manifests.rows(manifest_dir, manifests.read_summary(manifest_dir))
            if reads(file_name_of(row))
        }
        _place(ds, source, manifest_dir, area, ids, log)
    return problems


def _build_companions(
    ds: Dataset, paths: Paths, harmonization: Harmonization, log: Log
) -> list[str]:
    """Build the manifest of each companion source that has none. Each fails on its own.

    A source is left out when no map reads its files and none of them links patients to cases.
    """
    problems = []
    for source in not_built(ds, companion_manifests(ds, paths)) if ds.companions else []:
        part = replace(ds, companions=tuple(by_source(ds)[source]))
        useful = any(_may_hold(ds, one, harmonization) for one in part.companions)
        if not useful and not source_module(source).LINKS:
            continue
        log(f"{ds.dataset_id}: listing its {source} files")
        try:
            pipeline.build_companions(part, paths, force=False, log=log)
        except RadgetError as e:
            if source in dict(companion_manifests(ds, paths)):
                continue  # another run built it meanwhile
            problems.append(f"{source}: {e}")
    return problems


def _place(
    ds: Dataset, source: str, manifest_dir: Path, area: Path, ids: set[str], log: Log
) -> None:
    """Download some objects of a manifest."""
    if not ids:
        return
    release = manifests.release_of(manifests.read_summary(manifest_dir))
    options = pipeline.Options(workers=WORKERS)
    fetcher = source_module(source).fetcher(release, options)
    runs = pipeline.run_manifest(
        manifest_dir, area, fetcher, options, None, log=lambda _: None, only=ids
    )
    here = sum(run["ok"] + run["skipped"] for run in runs)
    log(f"{ds.dataset_id}: {here} clinical table(s) from {source}")


# ----------------------------------------------------------------------
# Reading
# ----------------------------------------------------------------------


def here(ds: Dataset, paths: Paths, harmonization: Harmonization) -> Tables:
    """The tables that are placed and match their checksums. The others are problems."""
    found = Tables()
    for file in clinical.listed(ds, paths, wanted(ds, harmonization)):
        if file.problem:
            found.problems.append(f"{file.name}: {file.problem}")
            continue
        found.files.append((file.name, file.path))
        found.pins.append(
            {"name": file.name, "source": file.source, "bytes": file.bytes, "sha256": file.sha256}
        )
    return found


def harmonized(
    ds: Dataset, tables: Tables, headers: list[Row], harmonization: Harmonization
) -> list[Found]:
    """What each map of the dataset gives, in the order of the maps.

    A table that is not here or cannot be read is added to the problems, and the others are still
    read.
    """
    results = []
    for table in harmonization.maps_for(ds.dataset_id):
        read = _read(table, tables)
        if headers and table.reads(HEADERS):
            read.append((HEADERS, headers))
        if read:
            found = apply(table, read, harmonization.concepts)
            if found.unread:
                names = ", ".join(name for name, _ in read)
                tables.problems.append(f"{names}: {found.unread} row(s) name no known modality")
            results.append(found)
        elif HEADERS not in table.files and not any(table.reads(name) for name, _ in tables.files):
            tables.problems.append(f"no table {' or '.join(table.files)} is here")
    return results


@dataclass(frozen=True)
class Compared:
    """What the sex in the image headers and in the clinical tables shows."""

    said: str = ""
    of_other_people: bool = False


def compared(ds: Dataset, found: list[Found]) -> Compared:
    """Compare the sex in a dataset's image headers with the one in its clinical tables.

    Ids that were shuffled agree by chance, and then no outcome could be tied to an image. Where
    few patients have both, or nearly all have one sex, chance looks like agreement: nothing is
    concluded, and that is said.
    """
    if all(one.of_headers for one in found):
        return Compared()
    headers: dict[str, str] = {}
    tables_: dict[str, str] = {}
    for row in (row for one in found for row in one.values):
        if row["concept"] == "sex" and row["value"] is not None:
            who = people.key(ds, row["patient_id"])
            (headers if row["source_file"] == HEADERS else tables_).setdefault(who, row["value"])
    both = headers.keys() & tables_.keys()
    same = sum(headers[who] == tables_[who] for who in both)
    if len(both) < FEWEST_COMPARED:
        return Compared(f"not compared: {len(both)} patients have a sex in both")
    shares = [Counter(sexes[who] for who in both) for sexes in (headers, tables_)]
    chance = sum(count * shares[1][sex] for sex, count in shares[0].items()) / len(both) ** 2
    if min(map(len, shares)) < 2 or chance > MOST_BY_CHANCE:
        return Compared("not compared: nearly all patients have one sex")
    return Compared(
        f"the sex in the image headers agrees with the clinical table for {same} of {len(both)} "
        "patients",
        of_other_people=same < LEAST_AGREEMENT * len(both),
    )


def _read(table: TableMap, tables: Tables) -> list[tuple[str, list[Row]]]:
    read = []
    for name, path in sorted(tables.files):
        if not table.reads(name):
            continue
        try:
            read.append((name, published.rows(path, sheet=table.sheet, skip=table.skip)))
        except RadgetError as e:
            tables.problems.append(f"{name}: not read: {e}")
        except Exception as e:  # a damaged file raises many kinds, whose text can quote a cell
            tables.problems.append(f"{name}: not read: it is damaged ({type(e).__name__})")
    return read


def crosswalk(tables: Tables, name: str) -> dict[str, str]:
    """A crosswalk file as published: {an exam of one dataset: the same exam in the other}.

    One that cannot be read is a problem, and then matches nobody.
    """
    path = dict(tables.files).get(name)
    if path is None:
        return {}
    try:
        content = json.loads(path.read_text(encoding="utf-8"))
    except (ValueError, RecursionError) as e:
        content = type(e).__name__
    if not isinstance(content, dict):
        tables.problems.append(f"{name}: not read: it is no crosswalk")
        return {}
    return {str(key): str(value) for key, value in content.items()}


def cases(ds: Dataset, paths: Paths) -> list[dict[str, str]]:
    """The molecular cases of the dataset's companions, with their samples, by imaging patient."""
    built = dict(companion_manifests(ds, paths))
    rows = []
    for companion in ds.companions:
        manifest_dir = built.get(companion.source)
        if manifest_dir is None or not source_module(companion.source).LINKS:
            continue
        for patient, case in links.companion_cases(manifest_dir, companion.accession).items():
            rows.append(
                {
                    "patient_id": patient,
                    "source": companion.source,
                    "accession": companion.accession,
                    "case_id": case["case_id"],
                    "sample_ids": case["sample_ids"],
                }
            )
    return rows
