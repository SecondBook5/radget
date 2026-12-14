"""The term table behind `radget find`: what each term in IDC's annotation tables denotes.

Three files in data/ make it up. `radget terms` writes them, never a person by hand. The .tsv
files are tab-separated UTF-8 with a header row.

- idc_terms.tsv: one row per IDC term, as IDC writes it (a SEG segment type or anatomic region, or
  an RTSTRUCT ROI name). It gives the structure, organ, kind and NCI Thesaurus code, how the
  mapping was drafted, and who accepted it and when. A row nobody accepted is reached only by its
  own text (`radget find --exact`), and may leave structure, organ and kind empty.
- idc_term_synonyms.tsv: the words that name each structure, and where each came from
  (`ncit:<code>` for an NCI Thesaurus name, `radget` for one a reviewer added).
- idc_terms.lock.json: what the table was built from, and when.
"""

from __future__ import annotations

import csv
import functools
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from radget.discovery.catalog import DATA
from radget.errors import RadgetError
from radget.hashing import sha256

# ----------------------------------------------------------------------
# The files and their values
# ----------------------------------------------------------------------


TABLE = DATA / "idc_terms.tsv"
SYNONYMS = DATA / "idc_term_synonyms.tsv"
LOCK = DATA / "idc_terms.lock.json"

TABLE_COLUMNS = (
    "source",
    "term",
    "structure",
    "organ",
    "kind",
    "ncit",
    "drafted_by",
    "accepted_by",
    "accepted_on",
)
SYNONYM_COLUMNS = ("structure", "synonym", "origin")
SOURCES = ("seg_type", "seg_region", "rtstruct")
# "organ" covers organs, their parts and tissues.
KINDS = ("organ", "lesion", "target", "point", "phantom", "other")

NCIT_ORIGIN = "ncit:"
RADGET_ORIGIN = "radget"
PIN_KEYS = ("sha256", "bytes")
LOCK_KEYS = ("idc_index_data", "idc_tables", "ncit", "built")
NCIT_KEYS = ("version", "file", *PIN_KEYS)


# ----------------------------------------------------------------------
# The table and its synonyms
# ----------------------------------------------------------------------


@dataclass(frozen=True)
class Term:
    """One IDC term and what it denotes. Every cell is text, empty where the table has nothing."""

    source: str
    term: str
    structure: str
    organ: str
    kind: str
    ncit: str
    drafted_by: str
    accepted_by: str
    accepted_on: str

    @property
    def accepted(self) -> bool:
        """Whether a person, or an exact NCI Thesaurus name, vouches for the row."""
        return self.accepted_by != ""


def read_rows(path: Path, columns: tuple[str, ...], what: str) -> list[tuple[int, list[str]]]:
    """The rows below the header of a tab-separated file, each with its line number.

    Blank lines are skipped.

    Raises:
        RadgetError: the file is missing or unreadable, or its columns are not the ones given.
    """
    try:
        with open(path, newline="", encoding="utf-8") as fh:
            reader = csv.reader(fh, delimiter="\t")
            lines = [(reader.line_num, cells) for cells in reader if cells]
    except FileNotFoundError:
        raise RadgetError(f"radget's {what} {path} is missing; reinstall radget") from None
    except (OSError, UnicodeDecodeError, csv.Error) as err:
        raise RadgetError(f"cannot read radget's {what} {path}: {err}") from None
    _, header = lines[0] if lines else (0, [])
    if header != list(columns):
        raise RadgetError(
            f"{path.name} must start with the columns {', '.join(columns)} (tab-separated)"
        )
    for line, cells in lines[1:]:
        if len(cells) != len(columns):
            raise RadgetError(
                f"{path.name} line {line}: expected {len(columns)} columns, found {len(cells)}"
            )
    return lines[1:]


@functools.cache
def table() -> tuple[Term, ...]:
    """Every row of the term table, in file order; do not modify.

    A row nobody accepted may leave its structure and kind empty.

    Raises:
        RadgetError: a row with an unknown source or kind, or no term; an accepted row with no
            structure or kind; or a term listed twice.
    """
    seen: dict[tuple[str, str], int] = {}
    rows = []
    for line, cells in read_rows(TABLE, TABLE_COLUMNS, "term table"):
        row = Term(*cells)
        if problem := _row_problem(row):
            raise RadgetError(f"{TABLE.name} line {line}: {problem}")
        if (key := (row.source, row.term)) in seen:
            raise RadgetError(
                f"{TABLE.name} line {line}: {row.source} term {row.term!r} appears twice (line "
                f"{seen[key]})"
            )
        seen[key] = line
        rows.append(row)
    return tuple(rows)


def _row_problem(row: Term) -> str | None:
    """What is wrong with one row of the term table on its own, or None."""
    if row.source not in SOURCES:
        return f"unknown source {row.source!r} (one of {', '.join(SOURCES)})"
    # An empty kind means not mapped, which only a row nobody accepted may be.
    if row.kind and row.kind not in KINDS:
        return f"unknown kind {row.kind!r} (one of {', '.join(KINDS)})"
    if not row.term:
        return "the term is empty"
    for column in ("structure", "kind"):
        if row.accepted and not getattr(row, column):
            return f"an accepted row's {column} is empty"
    return None


@functools.cache
def synonyms() -> dict[str, str]:
    """Each synonym, casefolded, with the structure it names; do not modify.

    Raises:
        RadgetError: a synonym without a structure or a known origin, or one that names two
            structures.
    """
    structures: dict[str, str] = {}
    rows = read_rows(SYNONYMS, SYNONYM_COLUMNS, "term synonyms")
    for line, (structure, synonym, origin) in rows:
        if problem := synonym_row_problem(structure, synonym, origin):
            raise RadgetError(f"{SYNONYMS.name} line {line}: {problem}")
        key = synonym.casefold()
        if structures.setdefault(key, structure) != structure:
            raise RadgetError(
                f"{SYNONYMS.name} line {line}: the synonym {key!r} names two structures: "
                f"{structures[key]!r}, {structure!r}"
            )
    return structures


def synonym_row_problem(structure: str, synonym: str, origin: str) -> str | None:
    """What is wrong with one row of the synonyms file on its own, or None."""
    if not structure or not synonym:
        return "the structure and the synonym must not be empty"
    if not known_origin(origin):
        return f"the origin {origin!r} is neither 'ncit:<code>' nor 'radget'"
    return None


def known_origin(origin: str) -> bool:
    """Whether a synonym's origin is one the synonyms file allows: 'ncit:<code>' or 'radget'."""
    return origin == RADGET_ORIGIN or (
        origin.startswith(NCIT_ORIGIN) and len(origin) > len(NCIT_ORIGIN)
    )


# ----------------------------------------------------------------------
# What the table was built from
# ----------------------------------------------------------------------


@functools.cache
def lock() -> dict[str, Any]:
    """What the term table was built from; do not modify.

    It records the idc-index-data release, the sha256 and size of IDC's annotation tables, the NCI
    Thesaurus release and file, and when the table was built.
    """
    what = f"the term table's lock {LOCK.name}"
    try:
        raw = json.loads(LOCK.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise RadgetError(f"radget's term table lock {LOCK} is missing; reinstall radget") from None
    except (OSError, ValueError) as err:  # UnicodeDecodeError and JSONDecodeError are ValueErrors
        raise RadgetError(f"cannot read {what}: {err}") from None
    if not isinstance(raw, dict) or any(key not in raw for key in LOCK_KEYS):
        raise RadgetError(f"{what} must be a JSON object with {', '.join(LOCK_KEYS)}")
    pins = raw["idc_tables"]
    pinned = isinstance(pins, dict) and bool(pins)
    if not (pinned and all(_has_keys(pin, PIN_KEYS) for pin in pins.values())):
        raise RadgetError(
            f"{what}: idc_tables must name each table with its {' and '.join(PIN_KEYS)}"
        )
    if not _has_keys(raw["ncit"], NCIT_KEYS):
        raise RadgetError(f"{what}: ncit must hold {', '.join(NCIT_KEYS)}")
    return dict(raw)


def _has_keys(value: Any, keys: tuple[str, ...]) -> bool:
    """Whether value is an object with all the keys."""
    return isinstance(value, dict) and all(key in value for key in keys)


def check_idc_tables(paths: dict[str, Path | None]) -> None:
    """Refuse IDC tables other than the ones the term table was built from.

    Another release may hold terms the table has never seen, or lack the ones it maps.

    Args:
        paths: the file of each table, by name; a table with no file (None) is skipped.

    Raises:
        RadgetError: a table the lock does not pin, or one whose size or sha256 differ.
    """
    built = lock()
    for name, path in paths.items():
        if path is None:
            continue
        pin = built["idc_tables"].get(name)
        if pin is None:
            known = ", ".join(sorted(built["idc_tables"]))
            raise RadgetError(
                f"IDC's {name} is not one of the tables radget's term table was built from "
                f"({known})"
            )
        size = path.stat().st_size
        if size != pin["bytes"]:
            why = f"{size} bytes, not {pin['bytes']}"
        elif (digest := sha256(path)) != pin["sha256"]:
            why = f"sha256 {digest[:12]}, not {pin['sha256'][:12]}"
        else:
            continue
        raise RadgetError(
            f"IDC's {name} differs from the one radget's term table was built from ({why}); "
            f"the table was built from idc-index-data {built['idc_index_data']}"
        )
