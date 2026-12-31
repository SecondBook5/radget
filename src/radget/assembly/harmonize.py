"""Apply harmonization.toml to published tables: common values, outcomes, treatments and exams.

Nothing is imputed. A word that means no value, a value no rule covers and a time before its own
origin all give a missing value with the reason, and the source's own word is kept beside it.
"""

from __future__ import annotations

import math
import re
from collections import defaultdict
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field, replace
from typing import Any

from radget.assembly.vocabulary import (
    DAYS,
    DISEASE,
    MODALITIES,
    Column,
    Concept,
    Outcome,
    Series,
    TableMap,
    Treatment,
)

# Words that mean no value in the tables radget maps, in lower case
NO_VALUE = {
    "",
    "[not available]",
    "[not evaluated]",
    "[unknown]",
    "[completed]",
    "[discrepancy]",
    "na",
    "n/a",
    "nan",
    "none",
    "null",
    "not available",
    "not reported",
    "not stated",
    "unknown",
}
PLACEBO = "placebo"
NOT_ILL = "healthy"  # what a patient is not once any row names a disease
BETWEEN_AGENTS = re.compile(r"[/+,;&]|\band\b")
# What is left of "10 mg/kg" and of "Avastin," once split
NO_AGENT = re.compile(r"[\s\d.]*(mg|mcg|ug|g|kg|m2|ml|iu|units?|day|week|wk)?[\s\d.]*")
NOT_APPLICABLE = {"[not applicable]", "not applicable"}
# Why a value is missing
MISSING = "missing"  # the source gives none
INAPPLICABLE = "not applicable"  # the source says so
UNMAPPED = "unmapped"  # the source gives one that no rule covers
NEGATIVE = "negative time"  # the time is before the moment it is counted from
CONFLICT = "contradictory"  # the source gives several that cannot all be true
# What a published table is called when it is the headers in IDC's index
HEADERS = "DICOM headers (IDC index)"

type Row = dict[str, str]


@dataclass
class Found:
    """What the maps of one dataset gave, as rows of the cohort's tables."""

    values: list[dict[str, Any]] = field(default_factory=list)
    diseases: list[dict[str, Any]] = field(default_factory=list)  # every one that a row names
    outcomes: list[dict[str, Any]] = field(default_factory=list)
    treatments: list[dict[str, Any]] = field(default_factory=list)
    exams: list[dict[str, Any]] = field(default_factory=list)
    patients: dict[str, None] = field(default_factory=dict)  # every id read, in order
    unread: int = 0  # rows that list an image of no known modality
    of_headers: bool = False  # read from the image headers, not from a clinical table


def apply(
    table: TableMap, files: Iterable[tuple[str, list[Row]]], concepts: dict[str, Concept]
) -> Found:
    """What one map gives for the files it reads.

    Args:
        table: the map.
        files: (published name, rows) of each file.
        concepts: the common columns.

    Returns:
        The rows found. Each has patient_id as the source writes it.
    """
    by_patient: dict[str, list[tuple[str, Row]]] = defaultdict(list)
    for name, rows in files:
        for row in rows:
            if patient := _patient(table, row):
                by_patient[patient].append((name, row))
    found = Found(patients=dict.fromkeys(by_patient), of_headers=table.reads(HEADERS))
    no_value = NO_VALUE | {word.lower() for word in table.missing}
    for patient, rows_of in by_patient.items():
        said = _said_by(table, rows_of, concepts, no_value)
        for name in ("values", "diseases", "outcomes", "treatments", "exams"):
            whole = getattr(found, name)
            whole += [{"patient_id": patient, **item} for item in getattr(said, name)]
        found.unread += said.unread
    return found


def _said_by(
    table: TableMap, rows: list[tuple[str, Row]], concepts: dict[str, Concept], no_value: set[str]
) -> Found:
    """What the rows of one patient give, by every rule of the map."""
    values = [_value(rule, concepts[rule.concept], rows, no_value) for rule in table.columns]
    known_diseases = [
        disease
        for rule, value in zip(table.columns, values, strict=True)
        if rule.concept == DISEASE and value is not None and value["value"] is not None
        for disease in _diseases(rule, concepts[DISEASE], rows, no_value)
    ]
    exams = [_exam(rule, name, row, no_value) for name, row in rows for rule in table.series]
    known = [exam for exam in exams if exam["modality"] in MODALITIES]
    return Found(
        values=[value for value in values if value is not None],
        diseases=known_diseases,
        outcomes=[_outcome(rule, rows, no_value) for rule in table.outcomes],
        treatments=[
            treatment
            for name, row in rows
            for rule in table.treatments
            for treatment in _treatments(rule, name, row, no_value)
        ],
        exams=known,
        unread=len(exams) - len(known),
    )


def _patient(table: TableMap, row: Row) -> str:
    """The patient's id in a row, or "" for a row that the map leaves out."""
    value = next((row[column] for column in table.patient if row.get(column)), "")
    if not table.patient_pattern:
        return value
    fits = re.search(table.patient_pattern, value)
    return fits.group(1) if fits else ""


def _absent(text: str, no_value: set[str]) -> str:
    """Why a text is no value, or "" when it is one."""
    word = text.strip().lower()
    if word in no_value:
        return MISSING
    return INAPPLICABLE if word in NOT_APPLICABLE else ""


# ----------------------------------------------------------------------
# One concept
# ----------------------------------------------------------------------


@dataclass(frozen=True)
class _Reading:
    """One cell, read by a rule."""

    value: str | float | None
    original: str
    column: str
    file: str
    change: str
    missing: str


def _value(
    column: Column, concept: Concept, rows: list[tuple[str, Row]], no_value: set[str]
) -> dict[str, Any] | None:
    """The patient's value of a concept, or None when the table has none of its columns."""
    readings = [
        reading
        for name, row in rows
        if (reading := _read(column, concept, name, row, no_value)) is not None
    ]
    if not readings:
        return None
    known = [reading for reading in readings if reading.value is not None]
    if not known:
        chosen = readings[0]
    elif _contradicts(column, known):
        chosen = replace(known[0], value=None, change="", missing=CONFLICT)
    elif column.take in ("first", "agreed"):
        chosen = known[0]
    else:
        ordered = sorted(known, key=_order)
        chosen = ordered[0] if column.take == "min" else ordered[-1]
    change = chosen.change
    if column.take in ("min", "max") and len({reading.value for reading in known}) > 1:
        change = f"{change}; {column.take} of {len(known)} rows"
    return {
        "concept": concept.name,
        "table_name": concept.table,
        "value": chosen.value,
        "original_value": chosen.original,
        "source_file": chosen.file,
        "source_column": chosen.column,
        "transformation": change,
        "unit": concept.unit,
        "definition": column.definition or concept.definition,
        "time_origin": "",
        "missingness": chosen.missing,
    }


def _diseases(
    column: Column, concept: Concept, rows: list[tuple[str, Row]], no_value: set[str]
) -> list[dict[str, Any]]:
    """Every disease that the patient's rows name, with the first row that names it."""
    named: dict[str, _Reading] = {}
    for name, row in rows:
        reading = _read(column, concept, name, row, no_value)
        if reading is not None and reading.value is not None:
            named.setdefault(str(reading.value), reading)
    if len(named) > 1:
        named.pop(NOT_ILL, None)
    return [
        {
            "disease": disease,
            "evidence": "the patient's own record",
            "original_value": reading.original,
            "source_file": reading.file,
            "source_column": reading.column,
            "transformation": reading.change,
            "definition": column.definition,
        }
        for disease, reading in named.items()
    ]


def _contradicts(column: Column, known: list[_Reading]) -> bool:
    """Whether a patient's rows say things that cannot all be true, by the column's own rule."""
    if column.take == "agreed":
        return len({reading.value for reading in known}) > 1
    numbers = [reading.value for reading in known if isinstance(reading.value, float)]
    return bool(column.most_apart and max(numbers) - min(numbers) > column.most_apart)


def _order(reading: _Reading) -> tuple[float, str]:
    """Where a known value sorts: numbers by size, words by the alphabet."""
    value = reading.value
    return (value, "") if isinstance(value, float) else (0.0, str(value))


def _read(
    column: Column, concept: Concept, name: str, row: Row, no_value: set[str]
) -> _Reading | None:
    """Read a rule's first column that holds a value, else say why there is none."""
    present = [source for source in column.sources if source in row]
    if not present:
        return None
    no_value = no_value | {word.lower() for word in column.missing}
    source = next((s for s in present if not _absent(row[s], no_value)), present[0])
    original = row[source]
    absent = _absent(original, no_value)
    if absent:
        return _Reading(None, original, source, name, "", absent)
    value, change = _converted(column, concept, original)
    return _Reading(value, original, source, name, change, "" if value is not None else UNMAPPED)


def _converted(column: Column, concept: Concept, original: str) -> tuple[str | float | None, str]:
    """A published value as the concept's, and what was done. None when no rule covers it."""
    text, changes = original, []
    if column.remove:
        text = re.sub(column.remove, "", text)
        changes.append(f"removed {column.remove}")
    if column.upper:
        text = text.upper()
    mapped = dict(column.values).get(text)
    if mapped is not None:
        changes = [f"{original} = {mapped}"]
    elif column.only_values:
        return None, ""
    text = column.prefix + (mapped if mapped is not None else text)
    if column.prefix:
        changes.append(f"prefix {column.prefix}")
    if concept.kind == "number":
        number = _number(text)
        if number is None:
            return None, ""
        if column.per != 1:
            changes.append(f"divided by {column.per:g}")
        return round(number / column.per, 2), "; ".join(changes) or "as published"
    if concept.kind == "category" and text not in concept.values:
        return None, ""
    return text, "; ".join(changes) or "as published"


def _number(text: str) -> float | None:
    """A finite number, or None."""
    try:
        number = float(text)
    except ValueError:
        return None
    return number if math.isfinite(number) else None


# ----------------------------------------------------------------------
# Outcomes
# ----------------------------------------------------------------------


@dataclass(frozen=True)
class _Status:
    """What one row says about an endpoint."""

    event: bool | None
    days: float | None
    missing: str
    original_event: str
    original_time: str
    file: str
    column: str


def _outcome(rule: Outcome, rows: list[tuple[str, Row]], no_value: set[str]) -> dict[str, Any]:
    """A patient's endpoint over all the rows about them.

    The event counts once any row has it. Without one, the longest follow-up counts.
    """
    said = [_status(rule, name, row, no_value) for name, row in rows if rule.event in row]
    happened = [status for status in said if status.event]
    open_ended = [status for status in said if status.event is False]
    chosen = _timed(happened, min) or _timed(open_ended, max) or next(iter(said), None)
    if chosen is None:
        chosen = _Status(None, None, MISSING, "", "", rows[0][0], "")
    factor = DAYS[rule.unit]
    change = "as published" if factor == 1 else f"{rule.unit} x {factor:g}"
    return {
        "endpoint": rule.endpoint,
        "event": chosen.event,
        "time_days": chosen.days,
        "time_origin": rule.origin,
        "definition": rule.definition,
        "original_event": chosen.original_event,
        "original_time": chosen.original_time,
        "original_unit": rule.unit,
        "event_column": rule.event,
        "time_column": chosen.column,
        "source_file": chosen.file,
        "transformation": change,
        "missingness": chosen.missing,
    }


def _timed(statuses: list[_Status], pick: Any) -> _Status | None:
    """The row to believe: with a time if any has one, by the least or greatest of them."""
    timed = [status for status in statuses if status.days is not None]
    if timed:
        chosen: _Status = pick(timed, key=lambda status: status.days)
        return chosen
    return next(iter(statuses), None)


def _status(rule: Outcome, name: str, row: Row, no_value: set[str]) -> _Status:
    """What one row says. A dead patient's time is never taken from the last contact."""
    original_event = row[rule.event]
    event = dict(rule.events).get(original_event)
    if event is None:
        missing = _absent(original_event, no_value) or UNMAPPED
        return _Status(None, None, missing, original_event, "", name, "")
    columns = [c for c in (rule.time_event if event else rule.time_censored) if c in row]
    column = next((c for c in columns if not _absent(row[c], no_value)), "")
    original_time = row.get(column, "")
    number = _number(original_time)
    if number is None:
        missing = UNMAPPED if original_time else MISSING
        return _Status(event, None, missing, original_event, original_time, name, column)
    if number < 0:
        return _Status(event, None, NEGATIVE, original_event, original_time, name, column)
    days = round(number * DAYS[rule.unit], 1)
    return _Status(event, days, "", original_event, original_time, name, column)


# ----------------------------------------------------------------------
# Treatments and exams
# ----------------------------------------------------------------------


def _treatments(
    rule: Treatment, name: str, row: Row, no_value: set[str]
) -> Iterator[dict[str, Any]]:
    """The treatments a row records: one for each type that it names."""
    if rule.when is not None and row.get(rule.when[0]) != rule.when[1]:
        return
    agent = next((row[c] for c in rule.agent_from if not _absent(row.get(c, ""), no_value)), "")
    original_type = row.get(rule.type_from, "") if rule.type_from else ""
    start = _number(row.get(rule.start_from, "")) if rule.start_from else None
    stated = _stated_types(rule, original_type, agent, no_value)
    for type_, change in _types_of_agents(rule, agent, stated).items():
        yield {
            "type": type_,
            "agent": agent,
            "start_days": start,
            "time_origin": rule.origin if start is not None else "",
            "original_type": original_type,
            "source_file": name,
            "transformation": change,
        }


def _stated_types(
    rule: Treatment, original_type: str, agent: str, no_value: set[str]
) -> dict[str, str]:
    """The types the source gives a treatment, and how each was read. A | separates several."""
    if rule.type:
        return {rule.type: "every row of this table"}
    if _absent(original_type, no_value):
        return {"not stated": ""} if agent else {}
    known = dict(rule.types)
    return {known.get(one, "other"): f"from {original_type}" for one in original_type.split("|")}


def _types_of_agents(rule: Treatment, agent: str, stated: dict[str, str]) -> dict[str, str]:
    """The types of the agents, by the rule's words where one fits, else as the source states.

    An agent given "or placebo" in a blinded trial shows no treatment.
    """
    if not agent or not rule.agent_types:
        return stated
    said = "; ".join(filter(None, dict.fromkeys(stated.values())))
    if PLACEBO in agent.lower():
        return {"other": "; ".join(filter(None, (said, "may have been a placebo")))}
    types: dict[str, str] = {}
    parts = [part for part in BETWEEN_AGENTS.split(agent.lower()) if not NO_AGENT.fullmatch(part)]
    for part in parts or [agent.lower()]:
        fits = next((pair for pair in rule.agent_types if _names(part, pair[0])), None)
        if fits is None:
            types |= {type_: change for type_, change in stated.items() if type_ not in types}
        elif fits[1] in stated:
            types.setdefault(fits[1], stated[fits[1]])
        else:
            word, type_ = fits
            types.setdefault(type_, "; ".join(filter(None, (said, f"{word} is {type_}"))))
    return types


def _names(part: str, word: str) -> bool:
    """Whether a text has a word of an agent: "il 2", but not in "fluorouracil 2400"."""
    return bool(re.search(rf"(?<![a-z0-9]){re.escape(word)}(?!\d)", part))


def _exam(rule: Series, name: str, row: Row, no_value: set[str]) -> dict[str, Any]:
    """The image a row lists."""
    phase = row.get(rule.phase_from, "") if rule.phase_from else ""
    mask = row.get(rule.mask_from, "") if rule.mask_from else ""
    return {
        "modality": _modality(rule, row),
        "series_id": row.get(rule.series_from) if rule.series_from else None,
        "study_id": row.get(rule.study_from, "") if rule.study_from else "",
        "study_date": row.get(rule.date_from, "") if rule.date_from else "",
        "contrast_phase": dict(rule.phases).get(phase, ""),
        "has_mask": bool(mask) and not _absent(mask, no_value),
        "mask_made": rule.mask_made,
        "source_file": name,
    }


def _modality(rule: Series, row: Row) -> str:
    """The modality of a listed image, or "" when no key of the rule fits."""
    if not rule.modality_from:
        return rule.modality
    said = row.get(rule.modality_from, "")
    return next((modality for start, modality in rule.modalities if said.startswith(start)), "")


def exposed(
    patients: Iterable[str], type_: str, agent: str, source: str
) -> Iterator[dict[str, Any]]:
    """The treatment rows of a treatment that a whole dataset had."""
    for patient in patients:
        yield {
            "patient_id": patient,
            "type": type_,
            "agent": agent,
            "start_days": None,
            "time_origin": "",
            "original_type": "",
            "source_file": source,
            "transformation": "documented for the whole dataset",
        }
