"""What a dataset holds, as its publisher documents it: the [datasets.<id>.facts] table.

Facts describe a dataset for search, cohorts and the documentation. They never change what is
fetched. Each was read from the dataset's own record, paper or tables on the day in checked, and
what a source does not say is left out, never guessed.
"""

from __future__ import annotations

from dataclasses import dataclass

# What a clinical variable is about. A dataset's inventory names its columns under these.
CATEGORIES = (
    "demographics",
    "disease",
    "treatment",
    "outcomes",
    "imaging",
    "pathology",
    "molecular",
    "longitudinal",
)
# What an annotation is, and who or what made it.
ANNOTATION_KINDS = ("mask", "contour", "box", "point", "score", "dose", "map")
ANNOTATION_METHODS = ("manual", "semiautomatic", "automatic", "mixed", "unstated")
# How it is known that two datasets hold the same people: verified (radget checked it, and the
# note says how), documented (a source says so) or suspected (likely, with nothing to show it).
RELATION_STATUSES = ("verified", "documented", "suspected")
# What the two share.
RELATION_KINDS = ("same images", "same people", "some people", "same centre")


@dataclass(frozen=True)
class Annotation:
    """One kind of annotation, and the group or companion whose files hold it."""

    of: tuple[str, ...]  # the structures
    kind: str
    made: str
    group: str = ""  # "" when it comes in a companion or an archive with other files


@dataclass(frozen=True)
class Endpoint:
    """One documented outcome: its columns and what they mean.

    Two datasets' endpoints of the same name are comparable only when origin, the moment time is
    counted from, is the same.
    """

    name: str
    event: str  # the column that says whether the event happened
    time: str  # the column with the time, "" for an outcome without one
    unit: str  # of time
    origin: str
    file: str  # the published table the columns are in
    note: str = ""


@dataclass(frozen=True)
class Relation:
    """Another registered dataset that holds, or may hold, some of the same people or images."""

    dataset: str
    kind: str
    status: str
    note: str


@dataclass(frozen=True)
class Facts:
    """What a dataset holds, as its publisher documents it."""

    checked: str  # ISO date
    diseases: tuple[str, ...] = ()  # keys of data/diseases.toml
    everyone_has: tuple[str, ...] = ()  # those of them, or wider terms, that every patient has
    counts: tuple[tuple[str, int], ...] = ()  # (unit, how many): patients, exams, ct_series ...
    phases: tuple[str, ...] = ()  # contrast phases
    annotations: tuple[Annotation, ...] = ()
    variables: tuple[tuple[str, tuple[str, ...]], ...] = ()  # (category, column names)
    endpoints: tuple[Endpoint, ...] = ()
    related: tuple[Relation, ...] = ()
    cautions: tuple[str, ...] = ()  # what a user must know before analysing it

    def count(self, unit: str) -> int | None:
        """How many of a unit there are, or None when the source does not say."""
        return dict(self.counts).get(unit)
