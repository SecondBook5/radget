"""Decide for each patient whether their own records meet a recipe's criteria.

A criterion that the records cannot show is not met: a patient is never let in on what the dataset
is said to hold. The reasons are kept, so a report can say how many patients each one cost.
"""

from __future__ import annotations

from collections.abc import Callable, Set
from dataclasses import dataclass, field, replace

from radget.assembly.recipes import Criteria, Recipe
from radget.assembly.vocabulary import PATHOLOGY, RADIOLOGY
from radget.discovery import diseases

NO_IMAGING = "no radiology exam"


@dataclass
class Profile:
    """What the records of one patient of one dataset show."""

    modalities: set[str] = field(default_factory=set)
    days: set[str] = field(default_factory=set)  # days with a radiology exam
    phases: set[tuple[str, str]] = field(default_factory=set)  # (modality, contrast phase)
    outcomes: set[str] = field(default_factory=set)  # with a known event and time
    values: dict[str, str] = field(default_factory=dict)  # known values, as text
    treatments: set[str] = field(default_factory=set)
    masks: set[str] = field(default_factory=set)  # how each was made
    diseases: set[str] = field(default_factory=set)  # keys of the disease vocabulary
    molecular: bool = False


def _expert(profile: Profile) -> bool:
    return bool(profile.masks & {"manual", "semiautomatic", "mixed", "expert"})


def _phases(profile: Profile, asked: set[str]) -> int:
    """In how many contrast phases the patient has exams of the modalities asked for, or of any.

    "After contrast" is no phase of its own beside a named one: it may be the same acquisition.
    """
    named = {phase for modality, phase in profile.phases if not asked or modality in asked}
    if named - {"non_contrast", "post_contrast"}:
        named.discard("post_contrast")
    return len(named)


type Test = tuple[str, Callable[[Profile], bool]]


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
    if not profile.modalities & set(RADIOLOGY):  # says why no criterion on the exams can be met
        reasons = [NO_IMAGING]
        asked = _clinical_tests(required)
    else:
        reasons = []
    reasons += [name for name, holds in asked if not holds(profile)]
    for concept, refused in recipe.exclude.values:
        if (value := profile.values.get(concept)) in refused:
            reasons.append(f"excluded: {concept} {value}")
    others = replace(recipe.exclude, values=())
    reasons += [f"excluded: {name}" for name, holds in _tests(others) if holds(profile)]
    return reasons
