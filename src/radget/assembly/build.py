"""Turn what each dataset holds and says into the tables of one cohort."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Any

from radget.assembly import people, schema, selection
from radget.assembly.harmonize import Found, exposed
from radget.assembly.holdings import Holdings
from radget.assembly.recipes import Recipe
from radget.assembly.selection import Profile
from radget.assembly.vocabulary import (
    DERIVED,
    PATHOLOGY,
    RADIOLOGY,
    Concept,
    Harmonization,
)
from radget.discovery.facts_filter import facts_of
from radget.registry import Dataset

MASKS = ("mask", "contour")
DISEASE = "disease"  # the concept that the criterion on the disease reads


@dataclass
class Gathered:
    """One dataset as it was found: its objects, what its tables say, and what went wrong."""

    dataset: Dataset
    holdings: Holdings | None = None
    found: list[Found] = field(default_factory=list)
    cases: list[dict[str, str]] = field(default_factory=list)
    crosswalks: dict[str, dict[str, str]] = field(default_factory=dict)  # by file name
    pins: list[dict[str, Any]] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)
    compared: str = ""  # whether its tables and images name the same people, as far as is seen
    status: str = "read"  # read, partly read, not obtained or failed


@dataclass
class Records:
    """What is known of each patient of one dataset, by the patient's key."""

    gathered: Gathered
    names: dict[str, str] = field(default_factory=dict)  # the id as the dataset writes it
    people: dict[str, str] = field(default_factory=dict)
    rules: dict[str, str] = field(default_factory=dict)  # how each person was told
    profiles: dict[str, Profile] = field(default_factory=dict)
    values: dict[str, dict[str, dict[str, Any]]] = field(default_factory=dict)
    outcomes: dict[str, dict[str, dict[str, Any]]] = field(default_factory=dict)
    treatments: list[tuple[str, dict[str, Any]]] = field(default_factory=list)
    exams: list[tuple[str, dict[str, Any]]] = field(default_factory=list)
    unmet: dict[str, list[str]] = field(default_factory=dict)

    @property
    def dataset(self) -> Dataset:
        """The dataset the records are of."""
        return self.gathered.dataset

    def profile(self, text: str) -> tuple[str, Profile]:
        """The key and profile of the patient an id stands for, made on first use."""
        patient = people.key(self.dataset, text)
        self.names.setdefault(patient, text)
        return patient, self.profiles.setdefault(patient, Profile())

    def included(self) -> list[str]:
        """The keys of the cohort's patients."""
        return [patient for patient, reasons in self.unmet.items() if not reasons]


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
    records = [_records(item, harmonization) for item in gathered]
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
        objects[record.dataset.dataset_id] = _add_objects(tables, record)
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
# What each patient's records show
# ----------------------------------------------------------------------


def _records(item: Gathered, harmonization: Harmonization) -> Records:
    record = Records(item)
    for found in item.found:  # before the objects: a table's way of writing an id is the clearest
        _take_tables(record, found)
    for thing in item.holdings.objects if item.holdings else []:
        if thing["patient_id"]:
            _take_object(record, thing)
    for case in item.cases:
        if case["sample_ids"]:
            _, profile = record.profile(case["patient_id"])
            profile.molecular = True
    for exposure in harmonization.exposures:
        if exposure.dataset == record.dataset.dataset_id:
            names = [record.names[patient] for patient in record.profiles]
            rows = exposed(names, exposure.type, exposure.agent, exposure.source)
            _take_treatments(record, rows)
    _take_disease(record, harmonization.concepts[DISEASE])
    for patient in record.profiles:
        shared = record.dataset.subjects is not None
        record.people[patient] = people.person(record.dataset, patient)
        record.rules[patient] = "registry patient key" if shared else "own id"
    return record


def _take_tables(record: Records, found: Found) -> None:
    """Add what one map gave. A known value of an earlier map stands."""
    for text in found.patients:
        record.profile(text)
    for row in found.values:
        patient, profile = record.profile(row["patient_id"])
        kept = record.values.setdefault(patient, {})
        before = kept.get(row["concept"])
        if before is None or (before["value"] is None and row["value"] is not None):
            kept[row["concept"]] = row
            if row["value"] is not None:
                profile.values[row["concept"]] = _as_text(row["value"])
    for row in found.outcomes:
        patient, profile = record.profile(row["patient_id"])
        kept = record.outcomes.setdefault(patient, {})
        if row["endpoint"] not in kept or not _is_complete(kept[row["endpoint"]]):
            kept[row["endpoint"]] = row
        if _is_complete(row):
            profile.outcomes.add(row["endpoint"])
    _take_treatments(record, found.treatments)
    for row in found.exams:
        patient, profile = record.profile(row["patient_id"])
        record.exams.append((patient, row))
        _show_exam(profile, row["modality"], row["study_date"], row["contrast_phase"])
        if row["has_mask"] or DERIVED.get(row["modality"]) in MASKS:
            profile.masks.add(row["mask_made"])


def _take_disease(record: Records, concept: Concept) -> None:
    """Set each patient's disease: what their own record says, else what every patient has.

    A dataset that is only known to hold a disease shows it for nobody: a screening trial, or a
    challenge with healthy controls, is documented to hold the disease too.
    """
    everyone = facts_of(record.dataset).everyone_has
    for patient, profile in record.profiles.items():
        if own := profile.values.get(DISEASE):
            profile.diseases = {own}
            continue
        profile.diseases = set(everyone)
        if len(everyone) == 1:
            profile.values[DISEASE] = everyone[0]
            record.values.setdefault(patient, {})[DISEASE] = {
                "concept": concept.name,
                "table_name": concept.table,
                "value": everyone[0],
                "original_value": "",
                "source_file": "radget's registry (datasets.toml)",
                "source_column": "facts.everyone_has",
                "transformation": "the source says it of every patient of the dataset",
                "unit": "",
                "definition": concept.definition,
                "time_origin": "",
                "missingness": "",
            }


def _as_text(value: str | float) -> str:
    """A value as a recipe writes it: a whole number without its decimals."""
    return f"{value:g}" if isinstance(value, float) else value


def _is_complete(outcome: dict[str, Any]) -> bool:
    return outcome["event"] is not None and outcome["time_days"] is not None


def _take_treatments(record: Records, rows: Iterable[dict[str, Any]]) -> None:
    for row in rows:
        patient, profile = record.profile(row["patient_id"])
        record.treatments.append((patient, row))
        profile.treatments.add(row["type"])


def _show_exam(profile: Profile, modality: str, date: str, phase: str) -> None:
    profile.modalities.add(modality)
    if date and modality in RADIOLOGY:
        profile.days.add(date)
    if phase:
        profile.phases.add((modality, phase))


def _take_object(record: Records, thing: dict[str, Any]) -> None:
    """Add what one object shows about its patient."""
    _, profile = record.profile(thing["patient_id"])
    if thing["modality"]:
        date = thing["study_date"] if thing["kind"] == "image" else ""
        _show_exam(profile, thing["modality"], date, thing["contrast_phase"])
    if thing["kind"] in MASKS:
        unstated = thing["made"] == "unstated" and thing["group_name"] == "expert"
        profile.masks.add("expert" if unstated else thing["made"])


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
            value = None if row["value"] is None else _as_text(row["value"])
            tables["provenance"].append(
                {**row, **who, "value": value, "harmonization_version": version}
            )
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
    days = None if row["time_days"] is None else _as_text(row["time_days"])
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


def _add_objects(tables: dict[str, list[dict[str, Any]]], record: Records) -> dict[str, list[str]]:
    """Add the objects of the cohort's patients. Returns their ids, by group.

    An object of no single patient, such as an archive, is taken whole once a patient is.
    """
    cohort = set(record.included())
    holdings = record.gathered.holdings
    taken: dict[str, list[str]] = defaultdict(list)
    exams: dict[tuple[str, str], dict[str, Any]] = {}
    for thing in holdings.objects if holdings and cohort else []:
        patient = people.key(record.dataset, thing["patient_id"]) if thing["patient_id"] else ""
        if patient and patient not in cohort:
            continue
        nobody = {"dataset_id": record.dataset.dataset_id, "patient_id": None}
        row = {**thing, **(_who(record, patient) if patient else nobody)}
        taken[thing["group_name"]].append(thing["object_id"])
        tables["files"].append({**row, "kind": thing["kind"] or "other"})
        if patient:
            _add_object(tables, row, exams)
    for patient, exam in record.exams:
        if patient in cohort:
            _add_listed(tables, {**exam, **_who(record, patient)}, exams)
    tables["studies"] += [
        {**exam, "modalities": ", ".join(sorted(exam["modalities"]))} for exam in exams.values()
    ]
    return dict(taken)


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
            **{name: row[name] for name in (*schema.WHO, "study_id", "study_date")},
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
