"""Decide for each patient whether their own records meet a recipe's criteria.

A criterion that the records cannot show is not met: a patient is never let in on what the dataset
is said to hold. The reasons are kept, so a report can say how many patients each one cost.
"""

from __future__ import annotations

from collections.abc import Callable, Set
from dataclasses import dataclass, field, replace
from typing import Any

from radget.assembly.recipes import Criteria, Recipe
from radget.assembly.vocabulary import PATHOLOGY, RADIOLOGY
from radget.discovery import diseases

NO_IMAGING = "no radiology exam"
BEFORE, AFTER, SAME_DAY = "before", "after", "same day"


@dataclass(frozen=True)
class Moment:
    """When an exam was made, counted from an event such as the diagnosis."""

    side: str  # BEFORE, AFTER or SAME_DAY
    days: int | None = None  # below 0 before the event; None when only the side is published
    at_most: int = 0  # then how many days away it is at most, where the source says so
    source: str = ""  # who says it


@dataclass
class Exam:
    """One radiology exam of a patient."""

    modalities: set[str] = field(default_factory=set)
    phases: set[tuple[str, str]] = field(default_factory=set)  # (modality, contrast phase)
    date: str = ""
    when: dict[str, Moment] = field(default_factory=dict)  # by event


def exam_key(row: dict[str, Any]) -> str:
    """What tells the exams of one patient apart: the study, else the day, else nothing does."""
    return str(row["study_id"] or row["study_date"] or "")


@dataclass
class Profile:
    """What the records of one patient of one dataset show."""

    modalities: set[str] = field(default_factory=set)
    exams: dict[str, Exam] = field(default_factory=dict)  # of radiology, by exam_key
    outcomes: set[str] = field(default_factory=set)  # with a known event and time
    values: dict[str, str] = field(default_factory=dict)  # known values, as text
    treatments: set[str] = field(default_factory=set)
    masks: set[tuple[str, str]] = field(default_factory=set)  # (exam_key, how it was made)
    diseases: set[str] = field(default_factory=set)  # keys of the disease vocabulary
    molecular: bool = False

    @property
    def days(self) -> set[str]:
        """The days with a radiology exam."""
        return {exam.date for exam in self.exams.values() if exam.date}

    @property
    def phases(self) -> set[tuple[str, str]]:
        """The contrast phases of every exam, each with its modality."""
        return {phase for exam in self.exams.values() for phase in exam.phases}

    def in_time(self, criteria: Criteria) -> Profile:
        """The same with only the exams that were made when the criteria ask, and their masks."""
        kept = {key: exam for key, exam in self.exams.items() if _in_time(exam, criteria)}
        left_out = self.exams.keys() - kept.keys()
        masks = {(key, made) for key, made in self.masks if key not in left_out}
        return replace(self, exams=kept, masks=masks)


def _expert(profile: Profile) -> bool:
    made = {made for _, made in profile.masks}
    return bool(made & {"manual", "semiautomatic", "mixed", "expert"})


def _phases(profile: Profile, asked: set[str]) -> int:
    """In how many contrast phases the patient has exams of the modalities asked for, or of any.

    "After contrast" is no phase of its own beside a named one: it may be the same acquisition.
    """
    named = {phase for modality, phase in profile.phases if not asked or modality in asked}
    if named - {"non_contrast", "post_contrast"}:
        named.discard("post_contrast")
    return len(named)


type Test = tuple[str, Callable[[Profile], bool]]


# ----------------------------------------------------------------------
# When an exam was made
# ----------------------------------------------------------------------


def _windows(criteria: Criteria) -> list[tuple[str, str]]:
    """Each (side, event) that an exam is asked for on."""
    asked = ((BEFORE, criteria.exam_before), (AFTER, criteria.exam_after))
    return [(side, event) for side, event in asked if event]


def _made(exam: Exam, side: str, event: str, within: int) -> bool:
    """Whether an exam is known to be on this side of an event, and at most so many days away."""
    moment = exam.when.get(event)
    if moment is None or moment.side != side:
        return False
    away = moment.at_most if moment.days is None else abs(moment.days)
    return not within or 0 < away <= within


def _in_time(exam: Exam, criteria: Criteria) -> bool:
    """Whether an exam was made when the criteria ask for one. Without such a criterion, any was."""
    windows = _windows(criteria)
    within = criteria.within_days
    return not windows or any(_made(exam, side, event, within) for side, event in windows)


def _timed_tests(criteria: Criteria) -> list[Test]:
    """An exam before an event, one after it, or both, of the modalities asked for."""
    every = set(criteria.all_modalities) & set(RADIOLOGY)
    some = set(criteria.modalities)
    what = " and ".join(sorted(every)) or " or ".join(criteria.modalities) or "exam"
    near = f" within {criteria.within_days} days" if criteria.within_days else ""

    def has(side: str, event: str) -> Callable[[Profile], bool]:
        def test(profile: Profile) -> bool:
            found = set[str]().union(
                *(
                    exam.modalities
                    for exam in profile.exams.values()
                    if _made(exam, side, event, criteria.within_days)
                )
            )
            return bool(found & some if some & set(RADIOLOGY) else found) and every <= found

        return test

    return [
        (f"{what}{near} {side} {event}", has(side, event)) for side, event in _windows(criteria)
    ]


def takes(profile: Profile, row: dict[str, Any], criteria: Criteria) -> bool:
    """Whether a cohort takes an object of one of its patients.

    With a criterion on time it takes the exams that meet it, and what was made from them. An object
    of no radiology exam, such as a slide, is not held to it.
    """
    exam = profile.exams.get(exam_key(row))
    if exam is None or row["modality"] == PATHOLOGY:
        return True
    return _in_time(exam, criteria)


def _tests(criteria: Criteria) -> list[Test]:
    """Each criterion that is set: what an unmet one is called, and its test."""
    return [*_imaging_tests(criteria), *_clinical_tests(criteria)]


def _imaging_tests(criteria: Criteria) -> list[Test]:
    """The criteria on exams, slides and annotations."""
    tests: list[Test] = []
    if criteria.modalities:
        name = f"modality {' or '.join(criteria.modalities)}"
        tests.append((name, _shares("modalities", set(criteria.modalities))))
    for modality in criteria.all_modalities:
        tests.append((f"modality {modality}", _shares("modalities", {modality})))
    if criteria.pathology:
        tests.append(("pathology slide", _shares("modalities", {PATHOLOGY})))
    if criteria.segmentation:
        found = _expert if criteria.segmentation == "expert" else lambda p: bool(p.masks)
        tests.append((f"segmentation ({criteria.segmentation})", found))
    tests += _timed_tests(criteria)
    if least := criteria.min_timepoints:
        tests.append((f"{least} days with an exam", lambda p: len(p.days) >= least))
    if fewest := criteria.min_phases:
        asked = {*criteria.modalities, *criteria.all_modalities}
        of = f" of {' or '.join(sorted(asked))}" if asked else ""
        tests.append((f"{fewest} contrast phases{of}", lambda p: _phases(p, asked) >= fewest))
    return tests


def _clinical_tests(criteria: Criteria) -> list[Test]:
    """The criteria on the disease, outcomes, values, treatments and samples."""
    tests: list[Test] = []
    if criteria.diseases:
        meant = frozenset[str]().union(*(diseases.meant(name) for name in criteria.diseases))
        tests.append((f"disease {' or '.join(criteria.diseases)}", _shares("diseases", meant)))
    tests += [
        (f"outcome {outcome}", _shares("outcomes", {outcome})) for outcome in criteria.outcomes
    ]
    tests += [(f"known {concept}", _is_known(concept)) for concept in criteria.known]
    tests += [
        (f"{concept} {' or '.join(allowed)}", _is_among(concept, allowed))
        for concept, allowed in criteria.values
    ]
    if criteria.treatments:
        name = f"treatment {' or '.join(criteria.treatments)}"
        tests.append((name, _shares("treatments", set(criteria.treatments))))
    if criteria.molecular:
        tests.append(("molecular data", lambda p: p.molecular))
    return tests


def _is_known(concept: str) -> Callable[[Profile], bool]:
    return lambda profile: concept in profile.values


def _is_among(concept: str, allowed: tuple[str, ...]) -> Callable[[Profile], bool]:
    return lambda profile: profile.values.get(concept) in allowed


def _shares(what: str, wanted: Set[str]) -> Callable[[Profile], bool]:
    return lambda profile: bool(getattr(profile, what) & wanted)


def unmet(profile: Profile, recipe: Recipe) -> list[str]:
    """Why the patient is not in the cohort: the criteria not met, and the exclusions met.

    Every cohort needs a radiology exam. A recipe that asks for no modality asks for any.
    """
    required = recipe.required
    asked = _tests(required)
    in_time = profile.in_time(required)
    if not profile.modalities & set(RADIOLOGY):  # says why no criterion on the exams can be met
        reasons = [NO_IMAGING]
        asked = _clinical_tests(required)
    else:
        reasons = []
    reasons += [name for name, holds in asked if not holds(in_time)]
    for concept, refused in recipe.exclude.values:
        if (value := profile.values.get(concept)) in refused:
            reasons.append(f"excluded: {concept} {value}")
    others = replace(recipe.exclude, values=())
    reasons += [f"excluded: {name}" for name, holds in _tests(others) if holds(profile)]
    return reasons
