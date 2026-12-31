"""Turn what each dataset holds and says into the tables of one cohort."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from typing import Any

from radget.assembly import people, schema, selection, timing
from radget.assembly.recipes import Criteria, Recipe
from radget.assembly.records import Gathered, Records, as_text, read
from radget.assembly.vocabulary import DERIVED, PATHOLOGY, Harmonization
from radget.discovery import diseases


@dataclass
class Cohort:
    """The tables of a cohort, and which objects of each dataset it takes."""

    tables: dict[str, list[dict[str, Any]]]
    objects: dict[str, dict[str, list[str]]]  # dataset: group: object ids
    unseen: list[str] = field(default_factory=list)  # values of the recipe that no patient has


def build(recipe: Recipe, gathered: list[Gathered], harmonization: Harmonization) -> Cohort:
    """Apply a recipe to what was gathered.

    Args:
        recipe: the recipe.
        gathered: its datasets, in the recipe's order.
        harmonization: the vocabulary the values were mapped with.

    Returns:
        The cohort. Every patient considered is in cohort_memberships, with the criteria they do
        not meet. The other tables hold the cohort's patients only.
    """
    records = [read(item, harmonization) for item in gathered]
    crosswalked = _match_people(records, harmonization)
    for record in records:
        record.unmet = {
            patient: selection.unmet(profile, recipe)
            for patient, profile in record.profiles.items()
        }
    speakers = _speakers(records)
    tables: dict[str, list[dict[str, Any]]] = {name: [] for name in schema.tables()}
    objects = {}
    for place, record in enumerate(records):
        tables["datasets"].append(_dataset_row(place, record))
        _add_people(tables, recipe, record, speakers)
        _add_clinical(tables, record, harmonization.version)
        objects[record.dataset.dataset_id] = _add_objects(tables, record, recipe.required)
        _add_samples(tables, record)
    tables["dataset_overlaps"] = people.overlaps((r.dataset for r in records), crosswalked)
    return Cohort(tables, objects, _unseen(recipe, records))


def _unseen(recipe: Recipe, records: list[Records]) -> list[str]:
    """The values that the recipe asks for or refuses and no patient has: perhaps misspelled."""
    seen = {
        item
        for record in records
        for profile in record.profiles.values()
        for item in profile.values.items()
    }
    return [
        f"{concept}={value}"
        for criteria in (recipe.include, recipe.exclude)
        for concept, values in criteria.values
        for value in values
        if (concept, value) not in seen
    ]


# ----------------------------------------------------------------------
# People
# ----------------------------------------------------------------------


def _match_people(records: list[Records], harmonization: Harmonization) -> set[frozenset[str]]:
    """Give the patients that a crosswalk file names their person in the other dataset.

    Returns:
        The pairs of datasets joined that way.
    """
    by_id = {record.dataset.dataset_id: record for record in records}
    joined = set()
    for crosswalk in harmonization.crosswalks:
        one, other = by_id.get(crosswalk.dataset), by_id.get(crosswalk.other)
        content = other.gathered.crosswalks.get(crosswalk.file) if other else None
        if one is None or other is None or not content:
            continue
        matched, ambiguous = people.joined(crosswalk, content, other.dataset)
        for patient, person in matched.items():
            found = people.key(one.dataset, patient)
            if found in one.people:
                one.people[found] = person
                one.rules[found] = f"crosswalk {crosswalk.file}"
        if ambiguous:
            one.gathered.problems.append(
                f"{ambiguous} patient(s) of {crosswalk.file} lead to several people: not matched"
            )
        joined.add(frozenset((crosswalk.dataset, crosswalk.other)))
    return joined


def _speakers(records: list[Records]) -> dict[str, tuple[str, str]]:
    """{person: (dataset, patient key)}: the record that stands for each person of the cohort.

    It is the one in the dataset that comes first in the recipe.
    """
    speakers: dict[str, tuple[str, str]] = {}
    for record in records:
        for patient in record.included():
            speakers.setdefault(record.people[patient], (record.dataset.dataset_id, patient))
    return speakers


# ----------------------------------------------------------------------
# Rows
# ----------------------------------------------------------------------


def _dataset_row(place: int, record: Records) -> dict[str, Any]:
    ds = record.dataset
    holdings = record.gathered.holdings
    return {
        "dataset_id": ds.dataset_id,
        "place": place,
        "title": ds.title,
        "status": record.gathered.status,
        "problems": "; ".join(record.gathered.problems),
        "source": ds.source,
        "accession": ds.accession,
        "release": holdings.release if holdings else "",
        "access": ds.access,
        "licence": ds.licence,
        "dois": "; ".join(ds.dois),
    }


def _who(record: Records, patient: str) -> dict[str, str]:
    return {
        "dataset_id": record.dataset.dataset_id,
        "patient_id": record.names[patient],
        "person_id": record.people[patient],
    }


def _add_people(
    tables: dict[str, list[dict[str, Any]]],
    recipe: Recipe,
    record: Records,
    speakers: dict[str, tuple[str, str]],
) -> None:
    for patient, reasons in record.unmet.items():
        who = _who(record, patient)
        speaks = speakers.get(who["person_id"]) == (who["dataset_id"], patient)
        tables["cohort_memberships"].append(
            {
                "cohort": recipe.name,
                **who,
                "included": not reasons,
                "speaks_for_person": speaks,
                "unmet": "; ".join(reasons),
            }
        )
        if reasons:
            continue
        known = {
            concept: row["value"]
            for concept, row in record.values.get(patient, {}).items()
            if row["value"] is not None
        }
        tables["patients"].append({**who, "speaks_for_person": speaks, **known})
        tables["diagnoses"].append({**who, **known})
        mapping = {**who, "rule": record.rules[patient], "status": "verified"}
        tables["identity_mappings"].append(mapping)


def _add_clinical(tables: dict[str, list[dict[str, Any]]], record: Records, version: str) -> None:
    for patient in record.included():
        who = _who(record, patient)
        for row in record.values.get(patient, {}).values():
            value = None if row["value"] is None else as_text(row["value"])
            tables["provenance"].append(
                {**row, **who, "value": value, "harmonization_version": version}
            )
        for row in record.diseases[patient]:
            name = diseases.names([row["disease"]])[0]
            tables["diseases"].append({**row, **who, "name": name})
        for row in record.outcomes.get(patient, {}).values():
            tables["outcomes"].append({**row, **who})
            tables["provenance"] += [
                {**part, **who, "harmonization_version": version} for part in _outcome_parts(row)
            ]
    cohort = set(record.included())
    tables["treatments"] += [
        {**row, **_who(record, patient)} for patient, row in record.treatments if patient in cohort
    ]


def _outcome_parts(row: dict[str, Any]) -> list[dict[str, Any]]:
    """The provenance of an outcome: its event and its time are two values."""
    name = row["endpoint"].lower().replace(" ", "_")
    shared = {
        "table_name": "outcomes",
        "source_file": row["source_file"],
        "definition": row["definition"],
        "time_origin": row["time_origin"],
        "missingness": row["missingness"],
    }
    event = None if row["event"] is None else str(int(row["event"]))
    days = None if row["time_days"] is None else as_text(row["time_days"])
    return [
        {
            **shared,
            "concept": f"{name}_event",
            "value": event,
            "original_value": row["original_event"],
            "source_column": row["event_column"],
            "transformation": "1 = the event happened, 0 = censored",
            "unit": "",
            "missingness": "" if event is not None else row["missingness"],
        },
        {
            **shared,
            "concept": f"{name}_time_days",
            "value": days,
            "original_value": row["original_time"],
            "source_column": row["time_column"],
            "transformation": row["transformation"],
            "unit": "days",
        },
    ]


def _add_objects(
    tables: dict[str, list[dict[str, Any]]], record: Records, criteria: Criteria
) -> dict[str, list[str]]:
    """Add the objects of the cohort's patients. Returns their ids, by group.

    An object of no single patient, such as an archive, is taken whole once a patient is. With a
    criterion on time, only the exams that meet it are taken.
    """
    cohort = set(record.included())
    holdings = record.gathered.holdings
    taken: dict[str, list[str]] = defaultdict(list)
    exams: dict[tuple[str, str], dict[str, Any]] = {}
    for thing in holdings.objects if holdings and cohort else []:
        patient = people.key(record.dataset, thing["patient_id"]) if thing["patient_id"] else ""
        if patient and patient not in cohort:
            continue
        if patient and not selection.takes(record.profiles[patient], thing, criteria):
            continue
        nobody = {"dataset_id": record.dataset.dataset_id, "patient_id": None}
        row = {**thing, **(_placed(record, patient, thing) if patient else nobody)}
        taken[thing["group_name"]].append(thing["object_id"])
        tables["files"].append({**row, "kind": thing["kind"] or "other"})
        if patient:
            _add_object(tables, row, exams)
    for patient, exam in record.exams:
        if patient in cohort and selection.takes(record.profiles[patient], exam, criteria):
            _add_listed(tables, {**exam, **_placed(record, patient, exam)}, exams)
    tables["studies"] += [
        {**exam, "modalities": ", ".join(sorted(exam["modalities"]))} for exam in exams.values()
    ]
    return dict(taken)


def _placed(record: Records, patient: str, row: dict[str, Any]) -> dict[str, Any]:
    """Whose an image is, and when its exam was made."""
    exam = record.profiles[patient].exams.get(selection.exam_key(row))
    return _who(record, patient) | timing.columns(exam)


def _add_object(
    tables: dict[str, list[dict[str, Any]]],
    row: dict[str, Any],
    exams: dict[tuple[str, str], dict[str, Any]],
) -> None:
    """Add one patient's object to the table of its kind."""
    if row["modality"] == PATHOLOGY:
        tables["pathology"].append(row)
    elif row["kind"] == "image":
        _add_series(tables, {**row, "listed_in": row["source"]}, exams)
    elif row["kind"] not in ("", "other"):
        tables["annotations"].append({**row, "annotates_series_id": row["annotates"]})


def _add_listed(
    tables: dict[str, list[dict[str, Any]]],
    row: dict[str, Any],
    exams: dict[tuple[str, str], dict[str, Any]],
) -> None:
    """Add an image that a table lists: it has no object of its own, or none that names it."""
    kind = DERIVED.get(row["modality"])
    if row["has_mask"] or kind:
        tables["annotations"].append({**row, "kind": kind or "mask", "made": row["mask_made"]})
    if kind is None:
        _add_series(tables, {**row, "listed_in": row["source_file"]}, exams)


def _add_series(
    tables: dict[str, list[dict[str, Any]]],
    row: dict[str, Any],
    exams: dict[tuple[str, str], dict[str, Any]],
) -> None:
    """Add a series, and count it in its exam when the dataset names one."""
    tables["series"].append(row)
    if not row["study_id"]:
        return
    exam = exams.setdefault(
        (row["person_id"], row["study_id"]),
        {
            **{name: row[name] for name in schema.tables()["studies"] if name in row},
            "modalities": set(),
            "series": 0,
        },
    )
    exam["modalities"].add(row["modality"])
    exam["series"] += 1


def _add_samples(tables: dict[str, list[dict[str, Any]]], record: Records) -> None:
    cohort = set(record.included())
    for case in record.gathered.cases:
        patient = people.key(record.dataset, case["patient_id"])
        samples = [sample for sample in case["sample_ids"].split(";") if sample]
        if patient not in cohort or not samples:
            continue
        row = {**case, **_who(record, patient)}
        tables["molecular_profiles"].append({**row, "samples": len(samples)})
        tables["biospecimens"] += [{**row, "sample_id": sample} for sample in samples]
