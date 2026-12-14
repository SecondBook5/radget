"""radget catalog promote: put the reviewed rows of a `radget catalog mine` file into the catalog.

Rows go in all or nothing. A row with verified 1 goes to data/radiology_db_additions.csv, in the
catalog's columns. A row with verified 0 (rejected) goes to data/radiology_db_rejected.csv, by
PubMed id, a file that search never reads.
"""

from __future__ import annotations

import csv
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from radget import provenance
from radget.discovery import catalog
from radget.discovery.catalog import COLUMNS, VOCABULARY
from radget.errors import RadgetError

Log = Callable[[str], None]


# ----------------------------------------------------------------------
# Checks of one reviewed row
# ----------------------------------------------------------------------


def _dataset_problems(cells: dict[str, str]) -> list[str]:
    """What is wrong with the dataset's own fields in an accepted row."""
    problems = []
    if not cells["name"]:
        problems.append("name is empty")
    if not re.fullmatch(r"\d{4}", cells["paper_year"]):
        problems.append("paper_year is not a year")
    for column, allowed in VOCABULARY.items():
        if bad := sorted(set(catalog.items(cells[column])) - allowed):
            problems.append(f"{column} has {', '.join(bad)}; use {', '.join(sorted(allowed))}")
    for column in ("num_images", "num_patients"):
        if cells[column] and not cells[column].isdigit():
            problems.append(f"{column} must be a whole number or empty")
    if cells["dataset_link"] and not re.match(r"https?://", cells["dataset_link"]):
        problems.append("dataset_link must be an http(s) URL or empty")
    for column in ("link_works", "dataset_is_available"):
        if cells[column] and cells[column].upper() not in ("TRUE", "FALSE"):
            problems.append(f"{column} must be TRUE, FALSE or empty")
    return problems


def row_problems(row: dict[str, str]) -> list[str]:
    """What keeps a reviewed row of a review file out of the catalog.

    A rejected row needs only its pmid and title.
    """
    cells = {column: (row.get(column) or "").strip() for column in COLUMNS}
    problems = []
    if cells["verified"] not in ("0", "1"):
        problems.append("verified must be 1 (a public dataset, fields checked) or 0 (rejected)")
    if not cells["pmid"].isdigit():
        problems.append("pmid is not a PubMed id")
    if not cells["paper_title"]:
        problems.append("paper_title is empty")
    if cells["verified"] == "0":
        return problems
    return problems + _dataset_problems(cells)


# ----------------------------------------------------------------------
# The review file's rows
# ----------------------------------------------------------------------


def read_rows(path: Path) -> tuple[list[str], list[dict[str, str]]]:
    """The column names and rows of a CSV file.

    Raises:
        RadgetError: the file is not UTF-8 text.
    """
    try:
        # utf-8-sig: a spreadsheet may add a byte-order mark
        with open(path, newline="", encoding="utf-8-sig") as fh:
            reader = csv.DictReader(fh)
            return list(reader.fieldnames or []), list(reader)
    except UnicodeDecodeError as e:
        raise RadgetError(
            f"{path} is not UTF-8 text (byte {e.start} is not): save it from the spreadsheet as "
            "CSV UTF-8, then run promote again"
        ) from e


def _as_written(row: dict[str, str]) -> dict[str, str]:
    """A row without the ' that guards some cells against a spreadsheet's formulas."""
    return {
        column: catalog.as_written(value) if isinstance(value, str) else value
        for column, value in row.items()
    }


def _review_rows(review: Path) -> list[dict[str, str]]:
    """The rows of a review file, with the spreadsheet guards removed."""
    if not review.is_file():
        raise RadgetError(f"{review}: no such review file")
    fields, rows = read_rows(review)
    rows = [_as_written(row) for row in rows]
    if missing := [column for column in COLUMNS if column not in fields]:
        raise RadgetError(
            f"{review} lacks catalog columns ({', '.join(missing)}): is it a radget catalog mine "
            "file?"
        )
    return rows


@dataclass
class _Sorted:
    """A review file's rows, sorted by what promote does with each."""

    known_pmids: set[int]  # in the catalog
    rejected_before: set[int]
    known_names: set[str]  # casefolded
    now: str
    add: list[dict[str, str]] = field(default_factory=list)
    reject: list[dict[str, str]] = field(default_factory=list)
    already: list[str] = field(default_factory=list)
    already_rejected: list[str] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)
    pending: int = 0
    pmids: set[str] = field(default_factory=set)  # of the reviewed rows so far
    names: set[str] = field(default_factory=set)

    def take(self, line: int, row: dict[str, str]) -> None:
        """Sort the row on a line of the review file."""
        flag, pmid = (row.get("verified") or "").strip(), (row.get("pmid") or "").strip()
        name = (row.get("name") or "").strip()
        if not flag:
            self.pending += 1
        elif pmid.isdigit() and int(pmid) in self.known_pmids:
            self.already.append(f"{name or '(no name)'} (PubMed {pmid})")
        elif pmid.isdigit() and int(pmid) in self.rejected_before:
            self.already_rejected.append(f"PubMed {pmid}")
        else:
            self._take_new(line, row, verified=flag, pmid=pmid, name=name)

    def _take_new(
        self, line: int, row: dict[str, str], *, verified: str, pmid: str, name: str
    ) -> None:
        """Sort a reviewed row of a new paper: to add, to reject, or its problems."""
        found = row_problems(row)
        if pmid in self.pmids:
            found.append("another reviewed row has this PubMed id")
        self.pmids.add(pmid)
        if verified != "0":
            if name and (name.casefold() in self.known_names or name.casefold() in self.names):
                found.append(
                    f"the catalog or another reviewed row already has a dataset named {name!r}"
                )
            self.names.add(name.casefold())
        if found:
            self.problems += [f"line {line} (PubMed {pmid or '?'}): {what}" for what in found]
        elif verified == "1":
            self.add.append({column: (row.get(column) or "").strip() for column in COLUMNS})
        else:
            title = (row.get("paper_title") or "").strip()
            reason = (row.get("Comments") or "").strip()
            self.reject.append(
                {"pmid": pmid, "paper_title": title, "reason": reason, "date_rejected": self.now}
            )


def _against_catalog() -> _Sorted:
    """A _Sorted with no rows yet, which knows what the catalog and rejections hold."""
    frame = catalog.load()
    return _Sorted(
        known_pmids={int(pmid) for pmid in frame["pmid"]},
        rejected_before=catalog.rejected(),
        known_names={str(name).casefold() for name in frame["name"]},
        now=provenance.utc_now(),
    )


# ----------------------------------------------------------------------
# radget catalog promote
# ----------------------------------------------------------------------


def _append(path: Path, rows: list[dict[str, str]], columns: tuple[str, ...]) -> None:
    """Add rows to a catalog file, after the ones it holds."""
    kept = read_rows(path)[1] if path.exists() else []
    catalog.write_rows(path, [*kept, *rows], columns)


def _write(sorting: _Sorted, log: Log) -> None:
    """Add the accepted rows to the additions, and the rejected ones to the rejections."""
    if sorting.add:
        _append(catalog.ADDITIONS, sorting.add, COLUMNS)
        log(f"added {len(sorting.add)} rows to {catalog.ADDITIONS.name}")
    if sorting.reject:
        _append(catalog.REJECTED, sorting.reject, catalog.REJECTED_COLUMNS)
        log(f"recorded {len(sorting.reject)} rejected papers in {catalog.REJECTED.name}")


def promote(review: Path, execute: bool = False, log: Log = print) -> dict[str, Any]:
    """Put the reviewed rows of a review file into the catalog.

    A row with verified 1 joins the catalog's additions, and one with verified 0 its rejections. A
    row with an empty verified cell is pending and stays out. A paper that the catalog already has,
    or that was rejected before, is skipped.

    Args:
        review: a review file written by radget catalog mine.
        execute: add the rows; without it, only say what would be added and every problem.
        log: progress lines.

    Returns:
        The rows to add and to reject, those pending or skipped, every problem by line, and whether
        anything was written.

    Raises:
        RadgetError: the file cannot be read or lacks a catalog column. With execute, also when a
            reviewed row has a problem (execute is all or nothing) or this copy of radget is
            installed.
    """
    if execute:
        catalog.require_source_tree("catalog promote")
    rows = _review_rows(review)
    sorting = _against_catalog()
    for line, row in enumerate(rows, start=2):
        sorting.take(line, row)
    problems = sorting.problems
    result: dict[str, Any] = {
        "review": str(review),
        "rows": len(rows),
        "pending": sorting.pending,
        "to_add": [{"name": row["name"], "pmid": int(row["pmid"])} for row in sorting.add],
        "to_reject": [
            {"pmid": int(row["pmid"]), "paper_title": row["paper_title"]} for row in sorting.reject
        ],
        "already_in_catalog": sorting.already,
        "already_rejected": sorting.already_rejected,
        "problems": problems,
        "applied": False,
    }
    if not execute:
        return result
    if problems:
        more = f" (and {len(problems) - 1} more)" if len(problems) > 1 else ""
        raise RadgetError(
            f"{review}: fix the reviewed rows first, nothing was added: {problems[0]}{more}"
        )
    _write(sorting, log)
    if sorting.add or sorting.reject:
        catalog.load.cache_clear()
        result["applied"] = True
    return result
