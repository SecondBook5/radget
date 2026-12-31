"""Say when each exam was made: before or after the diagnosis or the treatment, and by how much.

Three kinds of evidence count, each a rule of harmonization.toml: the days that TCIA publishes with
an exam, a table of a trial's screening rounds, and what a source says of all its patients. An exam
without any is placed nowhere, and meets no criterion on time.
"""

from __future__ import annotations

import hashlib
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from radget import provenance
from radget.assembly import people, published
from radget.assembly.selection import AFTER, BEFORE, SAME_DAY, Exam, Moment, Profile
from radget.assembly.vocabulary import EVENTS, ExamOrder, ExamRounds, Harmonization
from radget.cohort import manifests
from radget.cohort.layout import Paths
from radget.errors import RadgetError
from radget.hashing import sha256
from radget.output import Log
from radget.registry import Dataset
from radget.sources import tcia

SOURCE = "tcia"  # links/tcia_<collection>.csv holds what TCIA publishes of a collection's exams

type Placed = dict[str, Moment]  # by event


@dataclass
class Moments:
    """What is published about when the exams of one dataset were made."""

    by_exam: dict[str, Placed] = field(default_factory=dict)  # by study id
    by_year: dict[tuple[str, str], Placed] = field(default_factory=dict)  # (patient's key, year)
    pins: list[dict[str, Any]] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)


# ----------------------------------------------------------------------
# Fetching and reading
# ----------------------------------------------------------------------


def _file(ds: Dataset, paths: Paths, harmonization: Harmonization) -> tuple[str, Path | None]:
    """TCIA's name of the collection and where its days are kept, or no path when none are used."""
    for rule in harmonization.exam_days:
        collection = dict(rule.collections).get(ds.dataset_id)
        if collection and paths.links is not None:
            return collection, paths.link_table(SOURCE, collection)
    return "", None


def fetch(ds: Dataset, paths: Paths, harmonization: Harmonization, log: Log) -> list[str]:
    """Ask TCIA for the days of a dataset's exams, unless they are here. Returns what went wrong."""
    collection, path = _file(ds, paths, harmonization)
    if path is None or path.exists():
        return []
    try:
        rows = tcia.exam_days(collection)
    except RadgetError as e:
        return [f"the days of its exams were not fetched: {e}"]
    provenance.private_dir(path.parent)
    manifests.write_csv(path, rows, private=True)
    log(f"{ds.dataset_id}: the days of {len(rows)} exams from TCIA")
    return []


def here(
    ds: Dataset, paths: Paths, harmonization: Harmonization, tables: Iterable[tuple[str, Path]]
) -> Moments:
    """What is published about the exams of a dataset and is here.

    Args:
        ds: the dataset.
        paths: its folders.
        harmonization: the rules.
        tables: its clinical tables that are here, by published name.
    """
    found = Moments()
    collection, path = _file(ds, paths, harmonization)
    if path is not None and path.exists():
        _read_days(found, path, collection, harmonization)
        size = path.stat().st_size
        found.pins.append(
            {"name": path.name, "source": SOURCE, "bytes": size, "sha256": sha256(path)}
        )
    elif path is not None:
        found.problems.append("the days of its exams are not here")
    for rule in harmonization.exam_rounds:
        table = dict(tables).get(rule.file)
        if rule.dataset == ds.dataset_id and table is not None:
            _read_rounds(found, ds, table, rule)
    return found


def _read_days(found: Moments, path: Path, collection: str, harmonization: Harmonization) -> None:
    used = {
        rule.published_as: rule
        for rule in harmonization.exam_days
        if collection in dict(rule.collections).values()
    }
    for row in manifests.read_csv(path):
        rule = used.get(row["event"])
        days = _whole(row["days"])
        if rule is not None and days is not None:
            found.by_exam.setdefault(row["study_id"], {})[rule.event] = _counted(days, rule.source)


def _read_rounds(found: Moments, ds: Dataset, path: Path, rule: ExamRounds) -> None:
    """Place the exam of each screening round, known by its year, from the trial's own days."""
    try:
        rows = published.rows(path)
    except Exception as e:  # a damaged file raises many kinds, whose text can quote a cell
        found.problems.append(
            f"{rule.file}: the days of the exams are not read: {type(e).__name__}"
        )
        return
    for row in rows:
        event = _whole(row.get(rule.event_day, ""))
        patient = row.get(rule.patient, "")
        if event is None or not patient:
            continue
        for year, column in rule.exam_days:
            if (exam := _whole(row.get(column, ""))) is not None:
                who = people.key(ds, patient), year
                found.by_year[who] = {rule.event: _counted(exam - event, rule.source)}


def _whole(text: str) -> int | None:
    """A whole number of days, or None. TCIA writes 12.0."""
    try:
        number = float(text)
    except ValueError:
        return None
    return int(number) if number.is_integer() else None


def _counted(days: int, source: str) -> Moment:
    """The moment of an exam made this many days after an event, or before it when below 0.

    On the day itself nothing published says which came first, so it is neither.
    """
    side = SAME_DAY if days == 0 else BEFORE if days < 0 else AFTER
    return Moment(side, days, source=source)


# ----------------------------------------------------------------------
# Placing the exams
# ----------------------------------------------------------------------


def place(
    ds: Dataset,
    names: dict[str, str],
    profiles: dict[str, Profile],
    moments: Moments,
    harmonization: Harmonization,
) -> None:
    """Say of each patient's exams when they were made. Published days win over a statement.

    Args:
        ds: the dataset.
        names: the id of each patient as the dataset writes it, by key.
        profiles: what each patient has, by key. Their exams are changed.
        moments: what is published.
        harmonization: the rules, for what a source says of all its patients.
    """
    orders = [rule for rule in harmonization.exam_order if ds.dataset_id in rule.datasets]
    for patient, profile in profiles.items():
        for study, exam in profile.exams.items():
            exam.when |= moments.by_exam.get(study, {})
            exam.when |= moments.by_year.get((patient, exam.date[:4]), {})
        for rule in orders:
            if _digest(names[patient]) not in rule.except_sha256:
                _follow(rule, list(profile.exams.values()))


def _digest(name: str) -> str:
    return hashlib.sha256(name.encode()).hexdigest()


def _follow(rule: ExamOrder, exams: list[Exam]) -> None:
    """Place exams by what a source says of all its patients.

    "every": each exam was made before the treatment. "first and last": the first day was before it
    and the last one after it. Nothing is said of a day between them.
    """
    before = Moment(BEFORE, at_most=rule.at_most_days, source=rule.source)
    if rule.exams == "every":
        for exam in exams:
            exam.when.setdefault(rule.event, before)
        return
    days = sorted({exam.date for exam in exams})
    if not days or not days[0]:  # a day that is not published could be the first
        return
    for exam in exams:
        if exam.date == days[0]:
            exam.when.setdefault(rule.event, before)
        elif exam.date == days[-1]:
            exam.when.setdefault(rule.event, Moment(AFTER, source=rule.source))


def columns(exam: Exam | None) -> dict[str, Any]:
    """When an exam was made, as the columns of the cohort's studies and series tables."""
    when = exam.when if exam else {}
    row: dict[str, Any] = {}
    for event in EVENTS:
        moment = when.get(event)
        row[f"days_from_{event}"] = moment.days if moment else None
        row[f"side_of_{event}"] = moment.side if moment else ""
    row["timing_source"] = "; ".join(dict.fromkeys(when[event].source for event in sorted(when)))
    return row
