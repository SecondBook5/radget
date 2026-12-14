"""The term rows of a review file, as the term table would hold them, and their problems.

A row's `accept` cell, and whether its pattern was accepted, decide whether the row is accepted
and by whom.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, NamedTuple

from radget.curation import term_drafting
from radget.curation.ncit import Concept
from radget.curation.term_matching import Pattern
from radget.discovery import vocabulary

ACCEPT = ("yes", "no", "auto", "")
AUTOMATIC = "ncit_exact"  # who accepted an automatic row, in its accepted_by
PATTERN_ROW = "pattern"
PATTERN_DRAFT = "pattern:"
Lines = list[tuple[int, dict[str, str]]]  # the review file's rows, each with its line number


class Problem(NamedTuple):
    """A problem of the review file."""

    line: int
    message: str  # starts "line <n>: "


Problems = list[Problem]


def problem_at(line: int, what: str) -> Problem:
    """The problem of a line of the review file."""
    return Problem(line, f"line {line}: {what}")


# ----------------------------------------------------------------------
# The patterns' rows
# ----------------------------------------------------------------------


def patterns_accepted(lines: Lines, pats: dict[str, Pattern], problems: Problems) -> list[str]:
    """The patterns whose own row says yes, in the file's order.

    The problems of the patterns' rows are added to problems.
    """
    seen: dict[str, int] = {}
    accepted = []
    for line, row in lines:
        if row["source"].strip() != PATTERN_ROW:
            continue
        name, accept = row["term"].strip(), row["accept"].strip().casefold()
        if name not in pats:
            what = f"no pattern named {name!r} in {term_drafting.PATTERNS.name}"
            problems.append(problem_at(line, what))
        elif name in seen:
            what = f"the pattern {name} has another row (line {seen[name]})"
            problems.append(problem_at(line, what))
        elif accept not in ("yes", "no", ""):
            what = f"a pattern's accept must be yes, no or empty, not {row['accept']!r}"
            problems.append(problem_at(line, what))
        elif accept == "yes":
            accepted.append(name)
        seen.setdefault(name, line)
    return accepted


# ----------------------------------------------------------------------
# The term rows
# ----------------------------------------------------------------------


@dataclass
class Reviewed:
    """The review file's term rows as the table would hold them, by (source, term)."""

    patterns: dict[str, Pattern]
    accepted_patterns: list[str]
    known: set[tuple[str, str]]  # IDC's terms
    reviewer: str
    today: str
    problems: Problems
    rows: dict[tuple[str, str], vocabulary.Term] = field(default_factory=dict)
    # the review file's line of each term
    line: dict[tuple[str, str], int] = field(default_factory=dict)
    to_accept: list[dict[str, Any]] = field(default_factory=list)
    pending: int = 0
    rejected: int = 0

    def take(self, line: int, row: dict[str, str]) -> None:
        """Add the term row on a line, as the table would hold it, with its own problems."""
        source, term, accept = row["source"].strip(), row["term"], row["accept"].strip().casefold()
        mapped = ("structure", "organ", "kind", "ncit", "drafted_by")
        cells = {column: row[column].strip() for column in mapped}
        if not self._new_term(line, source, term):
            return
        self._check_accept(line, written=row["accept"], accept=accept, cells=cells)
        how = self._accepted_how(line, accept=accept, cells=cells)
        if accept == "no":
            cells.update(structure="", organ="", kind="", ncit="")
        accepted_by = (AUTOMATIC if how == "auto" else self.reviewer) if how else ""
        self.rows[(source, term)] = vocabulary.Term(
            source=source,
            term=term,
            **cells,
            accepted_by=accepted_by,
            accepted_on=self.today if how else "",
        )
        if how:
            shown = {column: cells[column] for column in ("structure", "organ", "kind")}
            self.to_accept.append({"line": line, "source": source, **shown, "accept": how})

    def _report(self, line: int, what: str) -> None:
        """Note a problem of a line."""
        self.problems.append(problem_at(line, what))

    def _new_term(self, line: int, source: str, term: str) -> bool:
        """Whether the line names a usable term that no earlier line named.

        The term's line is noted, with a problem when IDC does not hold the term.
        """
        if source not in vocabulary.SOURCES:
            allowed = ", ".join((*vocabulary.SOURCES, PATTERN_ROW))
            self._report(line, f"unknown source {source!r} (one of {allowed})")
            return False
        if not term:
            self._report(line, "the term is empty")
            return False
        if (key := (source, term)) in self.line:
            self._report(line, f"the same source and term as line {self.line[key]}")
            return False
        self.line[key] = line
        if key not in self.known:
            self._report(line, f"IDC's tables hold no such {source} term (was it edited?)")
        return True

    def _check_accept(self, line: int, *, written: str, accept: str, cells: dict[str, str]) -> None:
        """The problems of a row's accept cell (as written, and casefolded) and of its kind."""
        if accept not in ACCEPT:
            self._report(line, f"accept must be yes, no, auto or empty, not {written!r}")
        elif accept == "auto" and cells["drafted_by"] != AUTOMATIC:
            self._report(
                line, f"accept auto is for rows drafted by {AUTOMATIC}; write yes to accept it"
            )
        # A rejected row's kind is cleared, so it is not checked.
        if cells["kind"] and cells["kind"] not in vocabulary.KINDS and accept != "no":
            self._report(
                line,
                f"unknown kind {cells['kind']!r} (one of {', '.join(vocabulary.KINDS)})",
            )

    def _accepted_how(self, line: int, *, accept: str, cells: dict[str, str]) -> str:
        """How a row is accepted: "yes", "auto", "pattern:<name>", or "" if it is not.

        A row that is not accepted is counted as pending or rejected.
        """
        pattern = cells["drafted_by"].removeprefix(PATTERN_DRAFT)
        if accept in ("yes", "auto"):
            return accept
        by_pattern = cells["drafted_by"].startswith(PATTERN_DRAFT)
        if accept == "" and by_pattern and pattern in self.accepted_patterns:
            self._check_unchanged(line, self.patterns[pattern], cells)
            return cells["drafted_by"]
        if accept == "no":
            self.rejected += 1
        else:
            self.pending += 1
        return ""

    def _check_unchanged(self, line: int, drafted: Pattern, cells: dict[str, str]) -> None:
        """The problems of a row accepted with its pattern that no longer says what it does."""
        for column, value in (
            ("structure", drafted.structure),
            ("kind", drafted.kind),
            ("ncit", drafted.ncit),
        ):
            if cells[column] != value:
                why = (
                    f"accepted with the pattern {drafted.name}, but its {column} is not the "
                    f"pattern's ({value!r})"
                )
                self._report(line, f"{why}: write yes on the row to accept it as it stands")


# ----------------------------------------------------------------------
# Checks against the table as written
# ----------------------------------------------------------------------


def _row_faults(
    row: vocabulary.Term, *, organs: set[str], concepts: dict[str, Concept], version: str
) -> list[str]:
    """What is wrong with an accepted row.

    It needs a structure and a kind. Its organ, if given, must be the structure of an accepted organ
    row of the new table. It may name one NCI Thesaurus concept at most, from the release the review
    was drafted from.
    """
    faults = []
    if not row.structure:
        faults.append("an accepted row needs a structure")
    if not row.kind:
        faults.append(f"an accepted row needs a kind (one of {', '.join(vocabulary.KINDS)})")
    if row.organ and row.organ not in organs:
        faults.append(f"the organ {row.organ!r} is not the structure of an accepted organ row")
    if len(codes := [code for code in row.ncit.split("|") if code]) > 1:
        faults.append(f"an accepted row names one NCI Thesaurus code at most, not {len(codes)}")
    elif codes and codes[0] not in concepts:
        faults.append(f"NCI Thesaurus {version} has no concept {codes[0]}")
    return faults


def check_accepted(
    reviewed: Reviewed, table: list[vocabulary.Term], concepts: dict[str, Concept], version: str
) -> None:
    """Add the problems of the accepted rows against the table and the NCI Thesaurus."""
    organs = {row.structure for row in table if row.accepted and row.kind == "organ"}
    for key, row in reviewed.rows.items():
        if row.accepted:
            line = reviewed.line[key]
            faults = _row_faults(row, organs=organs, concepts=concepts, version=version)
            reviewed.problems += [problem_at(line, fault) for fault in faults]


def lost_concepts(
    kept: list[vocabulary.Term], concepts: dict[str, Concept], version: str
) -> list[str]:
    """The problems of the bundled rows that stay.

    A structure whose concept is gone from the release would lose its synonyms.
    """
    problems = []
    for row in kept:
        if row.accepted and row.ncit and row.ncit not in concepts:
            why = (
                f"NCI Thesaurus {version} has no concept {row.ncit}, the code of the accepted "
                f"structure {row.structure!r}"
            )
            problems.append(f"{vocabulary.TABLE.name}: {why}")
    return problems
