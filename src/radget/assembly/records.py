"""What is known of each patient of one dataset, from its objects, tables and documentation."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Any

from radget.assembly import people, selection, timing
from radget.assembly.harmonize import Found, exposed
from radget.assembly.holdings import Holdings
from radget.assembly.selection import Exam, Profile
from radget.assembly.timing import Moments
from radget.assembly.vocabulary import DERIVED, DISEASE, RADIOLOGY, Concept, Harmonization
from radget.discovery.facts_filter import facts_of
from radget.registry import Dataset

MASKS = ("mask", "contour")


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
    moments: Moments = field(default_factory=Moments)  # when its exams were made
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
    diseases: dict[str, list[dict[str, Any]]] = field(default_factory=dict)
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


def read(item: Gathered, harmonization: Harmonization) -> Records:
    """What a dataset's objects and tables show of each of its patients."""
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
    _take_diseases(record, harmonization.concepts[DISEASE])
    timing.place(record.dataset, record.names, record.profiles, item.moments, harmonization)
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
                profile.values[row["concept"]] = as_text(row["value"])
    for row in found.outcomes:
        patient, profile = record.profile(row["patient_id"])
        kept = record.outcomes.setdefault(patient, {})
        if row["endpoint"] not in kept or not is_complete(kept[row["endpoint"]]):
            kept[row["endpoint"]] = row
        if is_complete(row):
            profile.outcomes.add(row["endpoint"])
    _take_named(record, found.diseases)
    _take_treatments(record, found.treatments)
    for row in found.exams:
        patient, profile = record.profile(row["patient_id"])
        record.exams.append((patient, row))
        _show_exam(profile, row)
        if row["has_mask"] or DERIVED.get(row["modality"]) in MASKS:
            profile.masks.add((selection.exam_key(row), row["mask_made"]))


def _take_diseases(record: Records, concept: Concept) -> None:
    """Set each patient's diseases: what their own record says, else what every patient has.

    A dataset that is only known to hold a disease shows it for nobody: a screening trial, or a
    challenge with healthy controls, is documented to hold the disease too.
    """
    stated = [
        {
            "disease": disease,
            "evidence": "stated of every patient",
            "original_value": "",
            "source_file": "radget's registry (datasets.toml)",
            "source_column": "facts.everyone_has",
            "transformation": "the source says it of every patient of the dataset",
        }
        for disease in facts_of(record.dataset).everyone_has
    ]
    for patient, profile in record.profiles.items():
        rows = record.diseases.setdefault(patient, [dict(row) for row in stated])
        profile.diseases = {row["disease"] for row in rows}
        if not rows:
            continue
        named = "; ".join(sorted(profile.diseases))
        profile.values[DISEASE] = named
        kept = record.values.setdefault(patient, {})
        kept[DISEASE] = {
            **{name: rows[0][name] for name in ("original_value", "source_file", "source_column")},
            "concept": concept.name,
            "table_name": concept.table,
            "transformation": rows[0]["transformation"],
            "unit": "",
            "definition": rows[0].get("definition") or concept.definition,
            "time_origin": "",
            "missingness": "",
            "value": named,
        }


def _take_named(record: Records, rows: list[dict[str, Any]]) -> None:
    """Add the diseases that one map names. Those of an earlier map stand."""
    earlier = set(record.diseases)
    for row in rows:
        patient, _ = record.profile(row["patient_id"])
        if patient not in earlier:
            record.diseases.setdefault(patient, []).append(row)


def as_text(value: str | float) -> str:
    """A value as a recipe writes it: a whole number without its decimals."""
    return f"{value:g}" if isinstance(value, float) else value


def is_complete(outcome: dict[str, Any]) -> bool:
    """Whether an outcome has both its event and its time."""
    return outcome["event"] is not None and outcome["time_days"] is not None


def _take_treatments(record: Records, rows: Iterable[dict[str, Any]]) -> None:
    for row in rows:
        patient, profile = record.profile(row["patient_id"])
        record.treatments.append((patient, row))
        profile.treatments.add(row["type"])


def _show_exam(profile: Profile, row: dict[str, Any]) -> None:
    """Add an image to what the patient has, and to its exam when it is of radiology."""
    modality, phase = row["modality"], row["contrast_phase"]
    profile.modalities.add(modality)
    if modality not in RADIOLOGY:
        return
    exam = profile.exams.setdefault(selection.exam_key(row), Exam())
    exam.modalities.add(modality)
    exam.date = exam.date or row["study_date"]
    if phase:
        exam.phases.add((modality, phase))


def _take_object(record: Records, thing: dict[str, Any]) -> None:
    """Add what one object shows about its patient."""
    _, profile = record.profile(thing["patient_id"])
    if thing["modality"]:
        _show_exam(profile, thing)
    if thing["kind"] in MASKS:
        unstated = thing["made"] == "unstated" and thing["group_name"] == "expert"
        made = "expert" if unstated else thing["made"]
        profile.masks.add((selection.exam_key(thing), made))
