"""radget terms promote: move the reviewed rows of a `radget terms draft` file into the term table.

Only --execute writes, from a clone of radget, and one problem stops all of it. A row's `accept`
cell is one of:

- yes: accept the row as it stands. On a pattern's row, accept the pattern and every row it
  drafted whose own cell is empty. Such a row must keep the pattern's structure, kind and code.
- auto: drafted as an exact NCI Thesaurus name, and recorded as accepted by ncit_exact.
- no: rejected. Written as not accepted, with structure, organ, kind and code cleared.
- empty: pending. Written as not accepted, with its drafted mapping.
"""

from __future__ import annotations

import csv
import json
import re
import tempfile
import tomllib
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from radget import provenance
from radget.curation import ncit, term_drafting, term_synonyms
from radget.curation.ncit import Concept
from radget.curation.term_drafting import REVIEW_COLUMNS, Log
from radget.curation.term_rows import (
    AUTOMATIC,
    PATTERN_ROW,
    Problems,
    Reviewed,
    check_accepted,
    lost_concepts,
    patterns_accepted,
)
from radget.discovery import catalog, vocabulary
from radget.errors import RadgetError

RECORD_KEYS = ("idc_index_data", "idc_tables", "ncit")
AGAIN = "run radget terms draft again"
PREVIEW = "(reviewer)"  # who accepts in a preview, which names nobody and writes nothing
# The lines of the patterns file that recording an acceptance changes, in tables with bare keys.
TABLE_HEADER = re.compile(r"\s*\[\s*([A-Za-z0-9_-]+)\s*\]\s*(?:#.*)?$")
ACCEPTANCE = re.compile(r"(\s*)(accepted_by|accepted_on)(\s*=\s*)")


# ----------------------------------------------------------------------
# The review file and its record
# ----------------------------------------------------------------------


def _reviewer(name: str | None) -> str:
    """The reviewer's name, checked: one line of text, not the name automatic rows record."""
    name = (name or "").strip()
    if not name or name == AUTOMATIC or not name.isprintable():
        raise RadgetError(
            "radget terms promote --execute needs --reviewer (Python: reviewer=), the name "
            f"recorded as who accepted the rows: one line of text, not {AUTOMATIC!r}"
        )
    return name


def _review(review: Path) -> list[tuple[int, dict[str, str]]]:
    """The review file's rows, each with its line number and every review column, as text."""
    if not review.is_file():
        raise RadgetError(f"{review}: no such review file")
    try:
        with open(review, newline="", encoding="utf-8-sig") as fh:
            reader = csv.DictReader(fh, delimiter="\t")
            rows = [(reader.line_num, row) for row in reader]
            fields = list(reader.fieldnames or [])
    except UnicodeDecodeError as e:
        raise RadgetError(
            f"{review} is not UTF-8 text (byte {e.start} is not): save it as tab-separated UTF-8 "
            "text, then run promote again"
        ) from e
    except (OSError, csv.Error) as e:
        raise RadgetError(f"cannot read {review}: {e}") from None
    if missing := [column for column in REVIEW_COLUMNS if column not in fields]:
        raise RadgetError(
            f"{review} lacks the review columns {', '.join(missing)}: is it a radget terms draft "
            "file?"
        )
    return [(line, _review_cells(row)) for line, row in rows]


def _review_cells(row: dict[str, str]) -> dict[str, str]:
    """A row's review columns as text, without a spreadsheet's formula guard."""
    return {column: catalog.as_written(row.get(column) or "") for column in REVIEW_COLUMNS}


def _record(review: Path) -> dict[str, Any]:
    """The provenance record draft wrote beside the review file."""
    path = review.with_suffix(".json")
    try:
        record = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise RadgetError(
            f"{path}: no provenance record beside the review file (draft writes it): {AGAIN}"
        ) from None
    except (OSError, ValueError) as e:
        raise RadgetError(f"cannot read {path}: {e}") from None
    complete = (
        isinstance(record, dict)
        and all(k in record for k in RECORD_KEYS)
        and isinstance(record["ncit"], dict)
    )
    if not complete or any(k not in record["ncit"] for k in vocabulary.NCIT_KEYS):
        raise RadgetError(
            f"{path} is not the provenance record of a radget terms draft review: {AGAIN}"
        )
    return dict(record)


def _concepts(review: Path, wanted: dict[str, Any]) -> dict[str, Concept]:
    """Fetch the review's NCI Thesaurus release again; refuse it unless the file is the same."""
    with tempfile.TemporaryDirectory(prefix="radget-ncit-") as tmp:
        fetched = ncit.fetch(wanted["version"], Path(tmp))
        if fetched["sha256"] != wanted["sha256"]:
            raise RadgetError(
                f"the NCI Thesaurus {wanted['version']} file differs from the one {review.name} "
                f"was drafted from: {AGAIN}"
            )
        return ncit.read(Path(tmp) / fetched["file"])


# ----------------------------------------------------------------------
# The table's order and the patterns
# ----------------------------------------------------------------------


def _table_order(row: vocabulary.Term) -> tuple[Any, ...]:
    """The written table's order: by source, then term."""
    return vocabulary.SOURCES.index(row.source), row.term.casefold(), row.term


def _accept_patterns(text: str, names: list[str], reviewer: str, today: str) -> str:
    """The patterns file's text with the named patterns' acceptance recorded.

    Only their accepted_by and accepted_on lines change.
    """
    values = {"accepted_by": reviewer, "accepted_on": today}
    lines, table = [], None
    for line in text.splitlines(keepends=True):
        if match := TABLE_HEADER.match(line):
            table = match.group(1)
        elif table in names and (match := ACCEPTANCE.match(line)):
            line = _acceptance_line(line, match, values)
        lines.append(line)
    edited = "".join(lines)
    if not _records(edited, names, values):
        raise RadgetError(
            f"cannot record the accepted patterns in {term_drafting.PATTERNS.name}: "
            "each needs its own accepted_by = ... and accepted_on = ... lines, "
            "in a table named by a bare key"
        )
    return edited


def _acceptance_line(line: str, match: re.Match[str], values: dict[str, str]) -> str:
    """An accepted_by or accepted_on line with its new value; match is ACCEPTANCE's."""
    indent, key, equals = match.groups()
    ending = line[len(line.rstrip("\r\n")) :]
    return f"{indent}{key}{equals}{json.dumps(values[key], ensure_ascii=False)}{ending}"


def _records(text: str, names: list[str], values: dict[str, str]) -> bool:
    """Whether the patterns file's text now gives each named pattern these values."""
    try:
        raw = tomllib.loads(text)
        return all(raw[name][key] == value for name in names for key, value in values.items())
    except (tomllib.TOMLDecodeError, KeyError, TypeError):
        return False


# ----------------------------------------------------------------------
# radget terms promote
# ----------------------------------------------------------------------


@dataclass(frozen=True)
class _Plan:
    """What promote would write from a review file, and what stands against it."""

    record: dict[str, Any]  # the review file's provenance record
    rows: int  # its term rows
    reviewed: Reviewed
    kept: int  # bundled rows the review does not name
    table: list[vocabulary.Term]
    synonyms: list[dict[str, str]]
    left_out: list[dict[str, Any]]
    problems: list[str]


def _plan(review: Path, reviewer: str) -> _Plan:
    """Read a review file and set it against IDC's terms, the NCI Thesaurus and the bundled table.

    The review must hold each term once, and only IDC's terms, from the tables it was drafted from.
    The provenance record beside it holds the sha256 of those tables and of the NCI Thesaurus file,
    which is fetched again. A term row replaces the bundled row with the same source and term.
    Bundled rows that the review does not name stay.
    """
    lines = _review(review)
    record = _record(review)
    term_patterns = {pattern.name: pattern for pattern in term_drafting.patterns()}
    found, pins = term_drafting.idc_terms()
    if pins != record["idc_tables"]:
        raise RadgetError(
            f"{review.name} was drafted against other IDC tables than the ones on this machine: "
            f"{AGAIN}"
        )
    version = record["ncit"]["version"]
    concepts = _concepts(review, record["ncit"])
    problems: Problems = []
    reviewed = Reviewed(
        patterns=term_patterns,
        accepted_patterns=patterns_accepted(lines, term_patterns, problems),
        known={(term["source"], term["term"]) for term in found},
        reviewer=reviewer,
        today=provenance.utc_date(),
        problems=problems,
    )
    term_lines = [(line, row) for line, row in lines if row["source"].strip() != PATTERN_ROW]
    for line, row in term_lines:
        reviewed.take(line, row)
    bundled = vocabulary.table() if vocabulary.TABLE.exists() else ()
    kept = [row for row in bundled if (row.source, row.term) not in reviewed.rows]
    table = sorted([*kept, *reviewed.rows.values()], key=_table_order)
    check_accepted(reviewed, table, concepts, version)
    elsewhere = lost_concepts(kept, concepts, version)  # problems of the bundled files
    added = term_synonyms.added_by_a_person(elsewhere)
    synonyms, left_out = term_synonyms.rebuild(table, concepts, added)
    in_file_order = sorted(problems, key=lambda problem: problem.line)
    return _Plan(
        record=record,
        rows=len(term_lines),
        reviewed=reviewed,
        kept=len(kept),
        table=table,
        synonyms=synonyms,
        left_out=left_out,
        problems=[problem.message for problem in in_file_order] + elsewhere,
    )


def _report(review: Path, plan: _Plan) -> dict[str, Any]:
    """What promote returns, before anything is written."""
    reviewed = plan.reviewed
    return {
        "review": str(review),
        "rows": plan.rows,
        "to_accept": reviewed.to_accept,
        "pending": reviewed.pending,
        "rejected": reviewed.rejected,
        "kept": plan.kept,
        "patterns_accepted": reviewed.accepted_patterns,
        "synonyms": len(plan.synonyms),
        "synonyms_left_out": plan.left_out,
        "problems": plan.problems,
        "applied": False,
    }


def _write(plan: _Plan, reviewer: str, log: Log) -> None:
    """Write the term table, its synonyms and its lock, and record the accepted patterns.

    The lock records the time, and from the provenance record the idc-index-data release, IDC's
    tables and the NCI Thesaurus file.
    """
    accepted, today = plan.reviewed.accepted_patterns, plan.reviewed.today
    patterns_text = term_drafting.PATTERNS.read_text(encoding="utf-8")
    edited = (
        _accept_patterns(patterns_text, accepted, reviewer, today) if accepted else patterns_text
    )
    lock = {
        "idc_index_data": plan.record["idc_index_data"],
        "idc_tables": plan.record["idc_tables"],
        "ncit": {k: plan.record["ncit"][k] for k in vocabulary.NCIT_KEYS},
        "built": provenance.utc_now(),
    }
    rows = [asdict(row) for row in plan.table]
    catalog.write_rows(vocabulary.TABLE, rows, vocabulary.TABLE_COLUMNS, delimiter="\t")
    catalog.write_rows(
        vocabulary.SYNONYMS, plan.synonyms, vocabulary.SYNONYM_COLUMNS, delimiter="\t"
    )
    if edited != patterns_text:
        provenance.write_text(term_drafting.PATTERNS, edited)
    provenance.write_json(vocabulary.LOCK, lock)
    for cached in (vocabulary.table, vocabulary.synonyms, vocabulary.lock):
        cached.cache_clear()
    log(
        f"wrote {len(plan.table)} rows to {vocabulary.TABLE.name}, "
        f"{len(plan.synonyms)} synonyms to {vocabulary.SYNONYMS.name}, the lock"
    )
    if accepted:
        log(f"recorded {', '.join(accepted)} as accepted in {term_drafting.PATTERNS.name}")


def promote(
    review: Path, reviewer: str | None = None, execute: bool = False, log: Log = print
) -> dict[str, Any]:
    """Check a review file and show what the term table would become; with execute, write it.

    Args:
        review: a review file written by radget terms draft (.tsv), with its provenance record
            (.json) beside it.
        reviewer: the name recorded as who accepted the rows (needed with execute).
        execute: write the term table, its synonyms and its lock, and record the accepted patterns.
        log: progress lines.

    Returns:
        The rows to accept (each with its line, source, structure, organ, kind and how it is
        accepted), the counts of term rows, pending, rejected and kept rows, the patterns accepted,
        the synonyms written and those left out, every problem by line, and whether the files were
        written.

    Raises:
        RadgetError: the review or its record cannot be read, or was drafted from other files. With
            execute, also when there is a problem, no usable reviewer name, or this copy of radget
            is installed.
    """
    review = Path(review)
    if execute or reviewer is not None:
        reviewer = _reviewer(reviewer)
    if execute:
        catalog.require_source_tree("terms promote")
    plan = _plan(review, reviewer or PREVIEW)
    result = _report(review, plan)
    listed, reviewed = plan.problems, plan.reviewed
    log(
        f"{review.name}: {len(reviewed.to_accept)} rows to accept, {reviewed.pending} pending, "
        f"{reviewed.rejected} rejected; {plan.kept} rows of the table kept; {len(listed)} problems"
    )
    if plan.left_out:
        log(
            f"{len(plan.left_out)} synonyms would name two structures and are left out "
            "(synonyms_left_out)"
        )
    if not execute:
        return result
    if listed:
        more = f" (and {len(listed) - 1} more)" if len(listed) > 1 else ""
        raise RadgetError(f"{review}: fix the review first, nothing was written: {listed[0]}{more}")
    assert reviewer is not None  # checked above
    _write(plan, reviewer, log)
    result["applied"] = True
    return result
