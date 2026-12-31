"""Read data/harmonization.toml: a cohort's common columns, and how published tables map to them."""

from __future__ import annotations

import fnmatch
import re
import tomllib
from dataclasses import dataclass, fields, replace
from functools import cache
from pathlib import Path
from typing import Any

from radget.errors import ConfigError
from radget.hashing import sha256

FILE = Path(__file__).resolve().parents[1] / "data" / "harmonization.toml"
SCHEMA = 1  # of harmonization.toml
KINDS = ("category", "number", "text")
CONCEPT_TABLES = ("patients", "diagnoses")
TAKES = ("first", "min", "max", "agreed")
# Time units, in days. A month is a twelfth of 365.25 days.
DAYS = {"days": 1.0, "weeks": 7.0, "months": 30.4375, "years": 365.25}
RADIOLOGY = ("CT", "MR", "PT", "NM", "US", "MG", "CR", "DX", "XA", "RF")
PATHOLOGY = "SM"
# DICOM objects made from exams, and what the annotations table calls them. The last three are
# neither an exam nor an annotation: only the files table has them.
DERIVED = {
    "SEG": "mask",
    "RTSTRUCT": "contour",
    "RTDOSE": "dose",
    "RTPLAN": "plan",
    "SR": "report",
    "ANN": "annotation",
    "M3D": "surface",
    "OT": "other",
    "PR": "other",
    "FUSION": "other",
}
MODALITIES = (*RADIOLOGY, PATHOLOGY, *DERIVED)
DISEASE = "disease"  # the concept that the criterion on the disease reads
EVENTS = ("diagnosis", "treatment")  # what an exam can be placed before or after
EXAMS = ("every", "first and last")  # which of a patient's exams a source speaks of
TREATMENT_TYPES = (
    "surgery",
    "chemotherapy",
    "immunotherapy",
    "targeted therapy",
    "hormone therapy",
    "radiotherapy",
    "embolization",
    "ablation",
    "other",
    "not stated",
)


@dataclass(frozen=True)
class Concept:
    """One common column, with one meaning in every dataset."""

    name: str
    table: str
    kind: str
    definition: str
    unit: str = ""
    values: tuple[str, ...] = ()


@dataclass(frozen=True)
class Column:
    """How published columns give one concept (see the head of harmonization.toml)."""

    concept: str
    sources: tuple[str, ...]
    values: tuple[tuple[str, str], ...] = ()
    remove: str = ""
    upper: bool = False
    prefix: str = ""
    per: float = 1.0
    take: str = "first"
    most_apart: float = 0.0
    missing: tuple[str, ...] = ()
    only_values: bool = False
    not_for: tuple[str, ...] = ()
    definition: str = ""


@dataclass(frozen=True)
class Outcome:
    """How published columns give one time-to-event endpoint."""

    endpoint: str
    event: str
    events: tuple[tuple[str, bool], ...]
    time_event: tuple[str, ...]
    time_censored: tuple[str, ...]
    unit: str
    origin: str
    definition: str


@dataclass(frozen=True)
class Treatment:
    """How the rows of a published table give treatments."""

    type: str = ""
    type_from: str = ""
    types: tuple[tuple[str, str], ...] = ()
    agent_from: tuple[str, ...] = ()
    agent_types: tuple[tuple[str, str], ...] = ()
    start_from: str = ""
    origin: str = ""
    when: tuple[str, str] | None = None


@dataclass(frozen=True)
class Series:
    """How the rows of a published table list images.

    The modality is given, or a column's text starts with one of the keys of modalities.
    """

    modality: str = ""
    modality_from: str = ""
    modalities: tuple[tuple[str, str], ...] = ()
    study_from: str = ""
    series_from: str = ""
    date_from: str = ""
    phase_from: str = ""
    phases: tuple[tuple[str, str], ...] = ()
    mask_from: str = ""
    mask_made: str = "unstated"


@dataclass(frozen=True)
class TableMap:
    """One published table, or several with the same columns, and what they give."""

    datasets: tuple[str, ...]
    files: tuple[str, ...]
    patient: tuple[str, ...]
    exclude: tuple[str, ...] = ()
    patient_pattern: str = ""
    sheet: str = ""
    skip: int = 0
    missing: tuple[str, ...] = ()
    columns: tuple[Column, ...] = ()
    outcomes: tuple[Outcome, ...] = ()
    treatments: tuple[Treatment, ...] = ()
    series: tuple[Series, ...] = ()

    def covers(self, dataset_id: str) -> bool:
        """Whether the map is for this dataset."""
        return any(fnmatch.fnmatchcase(dataset_id, pattern) for pattern in self.datasets)

    def reads(self, name: str) -> bool:
        """Whether the map is for a file of this published name."""
        return any(fnmatch.fnmatchcase(name, pattern) for pattern in self.files) and not any(
            fnmatch.fnmatchcase(name, pattern) for pattern in self.exclude
        )


@dataclass(frozen=True)
class Exposure:
    """A treatment every patient of a dataset had, and who says so."""

    dataset: str
    type: str
    agent: str
    source: str


@dataclass(frozen=True)
class Group:
    """A group of files, one per patient or exam, that holds images of one modality."""

    datasets: tuple[str, ...]
    group: str
    modality: str


@dataclass(frozen=True)
class Crosswalk:
    """A published file that says which patients of two datasets are the same people."""

    dataset: str
    other: str
    file: str
    patient: str
    other_patient: str


@dataclass(frozen=True)
class ExamDays:
    """Collections whose exams TCIA publishes with their days from an event."""

    event: str
    published_as: str  # TCIA's name of the event
    collections: tuple[tuple[str, str], ...]  # (dataset, TCIA's name of its collection)
    source: str


@dataclass(frozen=True)
class ExamRounds:
    """A trial's table with the day of an event and of each screening round, all from one start."""

    dataset: str
    file: str
    patient: str
    event: str
    event_day: str
    exam_days: tuple[tuple[str, str], ...]  # (year in the DICOM headers, column of the round's day)
    source: str


@dataclass(frozen=True)
class ExamOrder:
    """What a source says of every patient: that their exams were made before the treatment."""

    datasets: tuple[str, ...]
    exams: str  # one of EXAMS
    source: str
    event: str = "treatment"
    at_most_days: int = 0  # how long before the event at most, where the source says so
    except_sha256: tuple[str, ...] = ()  # of the ids of patients it is not true of


@dataclass(frozen=True)
class Harmonization:
    """The whole of harmonization.toml."""

    version: str
    sha256: str
    concepts: dict[str, Concept]
    maps: tuple[TableMap, ...]
    exposures: tuple[Exposure, ...] = ()
    groups: tuple[Group, ...] = ()
    crosswalks: tuple[Crosswalk, ...] = ()
    exam_days: tuple[ExamDays, ...] = ()
    exam_rounds: tuple[ExamRounds, ...] = ()
    exam_order: tuple[ExamOrder, ...] = ()

    def maps_for(self, dataset_id: str) -> list[TableMap]:
        """The maps of a dataset, in the order of the file: an earlier one wins."""
        return [
            replace(table, columns=tuple(c for c in table.columns if dataset_id not in c.not_for))
            for table in self.maps
            if table.covers(dataset_id)
        ]

    def modality_of(self, dataset_id: str, group: str) -> str:
        """The modality of a group whose files are images, one per patient or exam, or ""."""
        for entry in self.groups:
            if dataset_id in entry.datasets and group == entry.group:
                return entry.modality
        return ""


# ----------------------------------------------------------------------
# Loading
# ----------------------------------------------------------------------


@cache
def load(path: Path = FILE) -> Harmonization:
    """Read and check a harmonization file.

    Raises:
        ConfigError: an entry has an unknown key, concept, kind, unit or treatment type.
    """
    raw = tomllib.loads(path.read_text(encoding="utf-8"))
    if raw.get("schema") != SCHEMA:
        raise ConfigError(f"{path.name}: schema must be {SCHEMA}")
    concepts = {name: _concept(name, entry) for name, entry in raw["concepts"].items()}
    return Harmonization(
        version=str(raw["version"]),
        sha256=sha256(path),
        concepts=concepts,
        maps=tuple(_table_map(entry, concepts) for entry in raw["maps"]),
        exposures=tuple(_exposure(entry) for entry in raw.get("exposures", [])),
        groups=tuple(_made(Group, entry) for entry in raw.get("groups", [])),
        crosswalks=tuple(_made(Crosswalk, entry) for entry in raw.get("crosswalks", [])),
        exam_days=tuple(_timed(ExamDays, entry) for entry in raw.get("exam_days", [])),
        exam_rounds=tuple(_timed(ExamRounds, entry) for entry in raw.get("exam_rounds", [])),
        exam_order=tuple(_timed(ExamOrder, entry) for entry in raw.get("exam_order", [])),
    )


def _made[T](kind: type[T], entry: dict[str, Any], **given: Any) -> T:
    """An instance of a dataclass from a TOML table: lists become tuples, tables pairs."""
    values = {key: _frozen(value) for key, value in entry.items()} | given
    known = {field.name for field in fields(kind)}  # type: ignore[arg-type]
    if unknown := set(values) - known:
        raise ConfigError(f"harmonization: {kind.__name__} has unknown keys {sorted(unknown)}")
    try:
        return kind(**values)
    except TypeError as e:
        raise ConfigError(f"harmonization: {kind.__name__}: {e}") from e


def _frozen(value: Any) -> Any:
    if isinstance(value, list):
        return tuple(value)
    return tuple(value.items()) if isinstance(value, dict) else value


def _texts(value: str | list[str] | None) -> tuple[str, ...]:
    """One name or several, as a tuple."""
    return (value,) if isinstance(value, str) else tuple(value or ())


def _one_of(what: str, value: str, allowed: tuple[str, ...]) -> None:
    if value not in allowed:
        raise ConfigError(f"harmonization: {what} {value!r} is none of {', '.join(allowed)}")


def _concept(name: str, entry: dict[str, Any]) -> Concept:
    concept = _made(Concept, entry, name=name)
    _one_of(f"the kind of {name}", concept.kind, KINDS)
    _one_of(f"the table of {name}", concept.table, CONCEPT_TABLES)
    if (concept.kind == "category") != bool(concept.values):
        raise ConfigError(f"harmonization: {name}: a category, and only one, has values")
    return concept


def _table_map(entry: dict[str, Any], concepts: dict[str, Concept]) -> TableMap:
    return _made(
        TableMap,
        entry,
        patient=_texts(entry["patient"]),
        columns=tuple(
            _column(name, value, concepts) for name, value in entry.get("columns", {}).items()
        ),
        outcomes=tuple(_outcome(value) for value in entry.get("outcomes", [])),
        treatments=tuple(_treatment(value) for value in entry.get("treatments", [])),
        series=tuple(_made(Series, value) for value in entry.get("series", [])),
    )


def _column(name: str, entry: dict[str, Any], concepts: dict[str, Concept]) -> Column:
    if name not in concepts:
        raise ConfigError(f"harmonization: {name!r} is not one of its concepts")
    rest = {key: value for key, value in entry.items() if key != "from"}
    column = _made(Column, rest, concept=name, sources=_texts(entry["from"]))
    _one_of(f"take of {name}", column.take, TAKES)
    re.compile(column.remove)
    if concepts[name].kind == "category":
        for _, value in column.values:
            _one_of(f"a value of {name}", value, concepts[name].values)
    return column


def _outcome(entry: dict[str, Any]) -> Outcome:
    rest = {key: value for key, value in entry.items() if not key.startswith("time")}
    both = _texts(entry.get("time"))
    outcome = _made(
        Outcome,
        rest,
        time_event=_texts(entry.get("time_event")) or both,
        time_censored=_texts(entry.get("time_censored")) or both,
    )
    _one_of(f"the unit of {outcome.endpoint}", outcome.unit, tuple(DAYS))
    if not outcome.time_event or not outcome.time_censored:
        raise ConfigError(f"harmonization: {outcome.endpoint} needs a time for both outcomes")
    return outcome


def _treatment(entry: dict[str, Any]) -> Treatment:
    when = entry.get("when")
    treatment = _made(
        Treatment,
        entry,
        agent_from=_texts(entry.get("agent_from")),
        when=(when["column"], when["is"]) if when else None,
        agent_types=_by_word(entry.get("agent_types", {})),
    )
    named = [value for _, value in (*treatment.types, *treatment.agent_types)]
    for value in [*named, *([treatment.type] if treatment.type else [])]:
        _one_of("a treatment type", value, TREATMENT_TYPES)
    if bool(treatment.type) == bool(treatment.type_from):
        raise ConfigError("harmonization: a treatment has either type or type_from")
    return treatment


def _by_word(types: dict[str, list[str]]) -> tuple[tuple[str, str], ...]:
    """{a type: words of its agents} as (word, type) pairs in lower case, the longest word first."""
    pairs = [(word.lower(), type_) for type_, words in types.items() for word in words]
    if len({word for word, _ in pairs}) < len(pairs):
        raise ConfigError("harmonization: a word of agent_types is listed twice")
    return tuple(sorted(pairs, key=lambda pair: (-len(pair[0]), pair)))


def _exposure(entry: dict[str, Any]) -> Exposure:
    exposure = _made(Exposure, entry)
    _one_of("a treatment type", exposure.type, TREATMENT_TYPES)
    return exposure


def _timed[T: (ExamDays, ExamRounds, ExamOrder)](kind: type[T], entry: dict[str, Any]) -> T:
    """A rule on when exams were made."""
    rule = _made(kind, entry)
    _one_of("the event of an exam", rule.event, EVENTS)
    if isinstance(rule, ExamOrder):
        _one_of("the exams of a rule", rule.exams, EXAMS)
    return rule
