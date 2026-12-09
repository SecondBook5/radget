"""The term table behind `radget find`: what each term in IDC's annotation tables denotes.

Three files under data/ make it, each read once and checked as it is read:

- idc_terms.tsv: one row per IDC term, verbatim (a SEG segment type, a SEG anatomic region, or an RTSTRUCT ROI
  name), with the standard structure it denotes, that structure's organ and its kind (organ or part of one,
  lesion, target volume, point, phantom, other), the NCI Thesaurus code, how the mapping was drafted, and who
  accepted it and when. A row nobody accepted is reached only by its own text (`radget find --exact`), and may
  leave its structure, organ and kind empty.
- idc_term_synonyms.tsv: the words that name each standard structure, with where each came from (`ncit:<code>`
  for an NCI Thesaurus name or synonym, `radget` for one a reviewer added).
- idc_terms.lock.json: what the table was built from (the idc-index-data release, the sha256 and size of IDC's
  annotation tables, the NCI Thesaurus version and file) and when, like data/radiology_db.lock.json.
  `check_idc_tables` compares IDC's tables on this machine with it.

Tab-separated, UTF-8, with a header row; written and reviewed with `radget terms`, never by hand.
"""

from __future__ import annotations

import csv
import functools
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from radget.catalog import DATA
from radget.errors import RadgetError
from radget.hashing import sha256

TABLE = DATA / "idc_terms.tsv"
SYNONYMS = DATA / "idc_term_synonyms.tsv"
LOCK = DATA / "idc_terms.lock.json"

TABLE_COLUMNS = ("source", "term", "structure", "organ", "kind", "ncit", "drafted_by", "accepted_by", "accepted_on")
SYNONYM_COLUMNS = ("structure", "synonym", "origin")
SOURCES = ("seg_type", "seg_region", "rtstruct")
# "organ" covers organs, their parts and tissues.
KINDS = ("organ", "lesion", "target", "point", "phantom", "other")

NCIT_ORIGIN = "ncit:"
RADGET_ORIGIN = "radget"
PIN_KEYS = ("sha256", "bytes")
LOCK_KEYS = ("idc_index_data", "idc_tables", "ncit", "built")
NCIT_KEYS = ("version", "file", *PIN_KEYS)


@dataclass(frozen=True)
class Term:
    """One IDC term and what it denotes; every cell is text, empty when the table has nothing there."""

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
    """The rows of a tab-separated file below its header, each with its line number; blank lines are skipped."""
    try:
        with open(path, newline="", encoding="utf-8") as fh:
            reader = csv.reader(fh, delimiter="\t")
            lines = [(reader.line_num, cells) for cells in reader if cells]
    except FileNotFoundError:
        raise RadgetError(f"radget's {what} {path} is missing; reinstall radget") from None
    except (OSError, UnicodeDecodeError, csv.Error) as err:
        raise RadgetError(f"cannot read radget's {what} {path}: {err}") from None
    if not lines or lines[0][1] != list(columns):
        raise RadgetError(f"{path.name} must start with the columns {', '.join(columns)} (tab-separated)")
    for n, cells in lines[1:]:
        if len(cells) != len(columns):
            raise RadgetError(f"{path.name} line {n}: expected {len(columns)} columns, found {len(cells)}")
    return lines[1:]


@functools.cache
def table() -> tuple[Term, ...]:
    """Every row of the term table, in file order; do not modify.

    Refuses an unknown source or kind, a row without its term, an accepted row without its structure or kind, and
    a term that appears twice. A row nobody accepted may leave its structure and kind empty: radget find reads only
    its term (with --exact).
    """
    seen: dict[tuple[str, str], int] = {}
    rows = []
    for n, cells in read_rows(TABLE, TABLE_COLUMNS, "term table"):
        row = Term(*cells)
        if row.source not in SOURCES:
            raise RadgetError(f"{TABLE.name} line {n}: unknown source {row.source!r} (one of {', '.join(SOURCES)})")
        if row.kind and row.kind not in KINDS:  # empty: not mapped, which only a row nobody accepted may be
            raise RadgetError(f"{TABLE.name} line {n}: unknown kind {row.kind!r} (one of {', '.join(KINDS)})")
        if not row.term:
            raise RadgetError(f"{TABLE.name} line {n}: the term is empty")
        for column in ("structure", "kind"):
            if row.accepted and not getattr(row, column):
                raise RadgetError(f"{TABLE.name} line {n}: an accepted row's {column} is empty")
        if (key := (row.source, row.term)) in seen:
            raise RadgetError(f"{TABLE.name} line {n}: {row.source} term {row.term!r} appears twice (line {seen[key]})")
        seen[key] = n
        rows.append(row)
    return tuple(rows)


@functools.cache
def synonyms() -> dict[str, str]:
    """Each synonym, casefolded, with the standard structure it names; do not modify.

    Refuses a synonym without a structure or a known origin, and one that names two structures.
    """
    out: dict[str, str] = {}
    for n, (structure, synonym, origin) in read_rows(SYNONYMS, SYNONYM_COLUMNS, "term synonyms"):
        if not structure or not synonym:
            raise RadgetError(f"{SYNONYMS.name} line {n}: the structure and the synonym must not be empty")
        if not known_origin(origin):
            raise RadgetError(f"{SYNONYMS.name} line {n}: the origin {origin!r} is neither 'ncit:<code>' nor 'radget'")
        key = synonym.casefold()
        if out.setdefault(key, structure) != structure:
            raise RadgetError(
                f"{SYNONYMS.name} line {n}: the synonym {key!r} names two structures: {out[key]!r}, {structure!r}"
            )
    return out


def known_origin(origin: str) -> bool:
    """Whether a synonym's origin is one the synonyms file allows: 'ncit:<code>' or 'radget'."""
    return origin == RADGET_ORIGIN or (origin.startswith(NCIT_ORIGIN) and len(origin) > len(NCIT_ORIGIN))


@functools.cache
def lock() -> dict[str, Any]:
    """What the term table was built from (see the module docstring); do not modify."""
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
    if not isinstance(pins, dict) or not pins or not all(_has(pin, PIN_KEYS) for pin in pins.values()):
        raise RadgetError(f"{what}: idc_tables must name each table with its {' and '.join(PIN_KEYS)}")
    if not _has(raw["ncit"], NCIT_KEYS):
        raise RadgetError(f"{what}: ncit must hold {', '.join(NCIT_KEYS)}")
    return dict(raw)


def _has(value: Any, keys: tuple[str, ...]) -> bool:
    return isinstance(value, dict) and all(key in value for key in keys)


def check_idc_tables(paths: dict[str, Path | None]) -> None:
    """Refuse IDC tables (name to file; None is skipped) that are not the ones the term table was built from.

    Another release of the tables may hold terms the table has never seen, or none of the ones it maps.
    """
    built = lock()
    for name, path in paths.items():
        if path is None:
            continue
        pin = built["idc_tables"].get(name)
        if pin is None:
            known = ", ".join(sorted(built["idc_tables"]))
            raise RadgetError(f"IDC's {name} is not one of the tables radget's term table was built from ({known})")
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
