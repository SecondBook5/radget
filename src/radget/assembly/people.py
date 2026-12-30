"""Say who is who across datasets: person ids, crosswalks and overlaps that nothing resolves.

Two records are one person only when a registry entry or a published file says so. Everything else
that is documented as an overlap is reported, never merged.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from typing import Any

from radget.assembly.vocabulary import Crosswalk
from radget.discovery.facts_filter import facts_of
from radget.registry import Dataset


def key(ds: Dataset, text: str) -> str:
    """The part of an id that all of a dataset's files and tables agree on.

    KiTS23 names a patient case_00012 in its table and in its paths: the key is 00012.
    """
    fits = re.search(ds.subjects.patient, text) if ds.subjects else None
    return fits.group(1) if fits else text


def person(ds: Dataset, patient_key: str) -> str:
    """The person a patient key stands for: shared by the datasets known to hold the same people."""
    if ds.subjects:
        return ds.subjects.person.format(patient_key)
    return f"{ds.dataset_id}:{patient_key}"


def joined(
    crosswalk: Crosswalk, content: dict[str, str], other: Dataset
) -> tuple[dict[str, str], int]:
    """{patient of crosswalk.dataset: person of the other dataset}, and how many are ambiguous.

    A patient whose exams lead to two people of the other dataset is ambiguous and is left out.
    """
    leads: dict[str, set[str]] = {}
    for exam, other_exam in content.items():
        patient = re.search(crosswalk.patient, exam)
        other_patient = re.search(crosswalk.other_patient, other_exam)
        if patient and other_patient:
            found = person(other, key(other, other_patient.group(1)))
            leads.setdefault(patient.group(1), set()).add(found)
    sure = {patient: next(iter(people)) for patient, people in leads.items() if len(people) == 1}
    return sure, len(leads) - len(sure)


def overlaps(datasets: Iterable[Dataset], crosswalked: set[frozenset[str]]) -> list[dict[str, Any]]:
    """The documented relations between the datasets, and whether their people are matched.

    Args:
        datasets: the cohort's datasets.
        crosswalked: the pairs that a crosswalk file joined.

    Returns:
        One row per pair and direction-free, with resolved True when one person counts once.
    """
    chosen = {ds.dataset_id: ds for ds in datasets}
    rows: dict[frozenset[str], dict[str, Any]] = {}
    for ds in chosen.values():
        for relation in facts_of(ds).related:
            pair = frozenset((ds.dataset_id, relation.dataset))
            if relation.dataset not in chosen or pair in rows:
                continue
            shared = _same_key(ds, chosen[relation.dataset])
            how = (
                "shared patient key" if shared else "crosswalk file" if pair in crosswalked else ""
            )
            rows[pair] = {
                "dataset_a": ds.dataset_id,
                "dataset_b": relation.dataset,
                "relation": relation.kind,
                "status": relation.status,
                "resolved": bool(how),
                "resolved_by": how,
                "note": relation.note,
            }
    return list(rows.values())


def _same_key(one: Dataset, other: Dataset) -> bool:
    return bool(one.subjects and other.subjects and one.subjects.person == other.subjects.person)
