"""radget terms promote: the rows a person reviewed in a `radget terms draft` review file, into find's term table.

Run as `radget catalog promote` is: without execute it reports what would change and every problem, by the review
file's line, and writes nothing; with execute, from a clone of radget only, it writes the term table, its synonyms
and its lock (radget.terms) and the acceptance of the accepted patterns, all or nothing: one problem refuses it.

The review file's `accept` cell is yes (the reviewer accepts the row as it stands), auto (draft accepted it as an
exact NCI Thesaurus name: recorded as accepted by ncit_exact), no (rejected: written unaccepted, its structure,
organ, kind and code cleared) or empty (pending: written unaccepted, its drafted mapping kept). yes on a pattern's
row accepts the pattern and every row it drafted, except a row whose own accept is no; such a row must keep the
pattern's structure, kind and code (yes on the row itself accepts it otherwise). Accepted rows record the reviewer
(or ncit_exact) and today's UTC date. Every term row of the review file is written, in place of the bundled row of
the same source and term; the bundled rows it does not name stay.

An accepted row needs a structure and a kind; its organ, when given, must be the structure of an accepted organ row
of the table as written; it names one NCI Thesaurus code at most, a concept of the release the review was drafted
from. Every row's term must appear once, and be one of IDC's, in the tables the review was drafted from: the
provenance record that draft writes beside the review file (`<review>.json`) holds their sha256, and that of the
NCI Thesaurus file, which is fetched again.

The synonyms are rebuilt: each accepted row's structure is named by its concept's display name, preferred name and
synonyms, and the synonyms a person added (origin radget) stay. A person's synonym wins: an NCI Thesaurus name that
would give it to another structure (ignoring the name's case, but not the structures') is left out, and listed. So is
an NCI Thesaurus name that two structures share. Two of a person's synonyms that give one name to two structures are
a problem, by the synonyms file's line, as are rows with an empty cell or an unknown origin.

The lock records the idc-index-data release, IDC's tables and the NCI Thesaurus file of the provenance record, and
the time.
"""

from __future__ import annotations

import csv
import json
import re
import tempfile
import tomllib
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from radget import catalog, curate, ncit, provenance, termdraft, terms
from radget.errors import RadgetError
from radget.ncit import Concept
from radget.termdraft import REVIEW_COLUMNS, Log, Pattern

ACCEPT = ("yes", "no", "auto", "")
AUTOMATIC = "ncit_exact"  # who accepted an automatic row, in its accepted_by
PATTERN_ROW = "pattern"
PATTERN_DRAFT = "pattern:"
RECORD_KEYS = ("idc_index_data", "idc_tables", "ncit")
AGAIN = "run radget terms draft again"
PREVIEW = "(reviewer)"  # who accepts in a preview, which names nobody and writes nothing
# The lines of the patterns file that recording an acceptance changes (in tables named by bare keys).
TABLE_HEADER = re.compile(r"\s*\[\s*([A-Za-z0-9_-]+)\s*\]\s*(?:#.*)?$")
ACCEPTANCE = re.compile(r"(\s*)(accepted_by|accepted_on)(\s*=\s*)")
Lines = list[tuple[int, dict[str, str]]]  # the review file's rows, each with its line number
Problems = list[tuple[int, str]]  # (the review file's line, the problem)


def _reviewer(name: str | None) -> str:
    """The reviewer's name, checked: one line of text, not the name automatic rows record."""
    name = (name or "").strip()
    if not name or name == AUTOMATIC or not name.isprintable():
        raise RadgetError(
            "radget terms promote --execute needs --reviewer (Python: reviewer=), the name recorded as who accepted "
            f"the rows: one line of text, not {AUTOMATIC!r}"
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
            f"{review} is not UTF-8 text (byte {e.start} is not): save it as tab-separated UTF-8 text, then run "
            "promote again"
        ) from e
    except (OSError, csv.Error) as e:
        raise RadgetError(f"cannot read {review}: {e}") from None
    if missing := [c for c in REVIEW_COLUMNS if c not in fields]:
        raise RadgetError(f"{review} lacks the review columns {', '.join(missing)}: is it a radget terms draft file?")
    return [(n, {c: catalog.as_written(row.get(c) or "") for c in REVIEW_COLUMNS}) for n, row in rows]


def _record(review: Path) -> dict[str, Any]:
    """The provenance record draft wrote beside the review file."""
    path = review.with_suffix(".json")
    try:
        record = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise RadgetError(f"{path}: no provenance record beside the review file (draft writes it): {AGAIN}") from None
    except (OSError, ValueError) as e:
        raise RadgetError(f"cannot read {path}: {e}") from None
    whole = isinstance(record, dict) and all(k in record for k in RECORD_KEYS) and isinstance(record["ncit"], dict)
    if not whole or any(k not in record["ncit"] for k in terms.NCIT_KEYS):
        raise RadgetError(f"{path} is not the provenance record of a radget terms draft review: {AGAIN}")
    return dict(record)


def _concepts(review: Path, wanted: dict[str, Any]) -> dict[str, Concept]:
    """The NCI Thesaurus release the review was drafted from, fetched again; refused unless its file is the same."""
    with tempfile.TemporaryDirectory(prefix="radget-ncit-") as tmp:
        fetched = ncit.fetch(wanted["version"], Path(tmp))
        if fetched["sha256"] != wanted["sha256"]:
            raise RadgetError(
                f"the NCI Thesaurus {wanted['version']} file differs from the one {review.name} was drafted from: "
                f"{AGAIN}"
            )
        return ncit.read(Path(tmp) / fetched["file"])


def _order(t: terms.Term) -> tuple[Any, ...]:
    """The written table's order: by source, then term."""
    return terms.SOURCES.index(t.source), t.term.casefold(), t.term


def _synonyms(
    table: list[terms.Term], concepts: dict[str, Concept], added: list[tuple[str, str, str]]
) -> tuple[list[dict[str, str]], list[dict[str, Any]]]:
    """The synonyms file's rows, sorted, and the names left out, with the structures each names and the one kept.

    A person's synonym (origin radget) is kept: an NCI Thesaurus name that would give it to another structure is left
    out. An NCI Thesaurus name that two structures share is left out. Structures are compared as the table spells them.
    """
    mine: dict[str, dict[str, str]] = {}
    for structure, name, origin in added:
        mine.setdefault(name.casefold(), {"structure": structure, "synonym": name, "origin": origin})
    theirs: dict[str, list[tuple[str, str, str]]] = {}
    for t in table:
        if t.accepted and (c := concepts.get(t.ncit)) is not None:
            for name in dict.fromkeys((c.name, *c.synonyms)):
                theirs.setdefault(name.casefold(), []).append((t.structure, name, f"{terms.NCIT_ORIGIN}{c.code}"))
    rows = dict(mine)
    left_out: list[dict[str, Any]] = []
    for key, found in sorted(theirs.items()):
        structures = {structure for structure, _, _ in found}
        kept = mine[key]["structure"] if key in mine else ""  # a person's synonym, which stays
        clash = bool(structures - {kept}) if kept else len(structures) > 1
        if clash:
            named = sorted(structures | ({kept} if kept else set()))
            left_out.append({"synonym": key, "structures": named, "kept": kept})
        elif key not in rows:
            structure, name, origin = found[0]
            rows[key] = {"structure": structure, "synonym": name, "origin": origin}
    return sorted(rows.values(), key=lambda r: (r["structure"].casefold(), r["synonym"].casefold())), left_out


def _accept_patterns(text: str, names: list[str], reviewer: str, today: str) -> str:
    """The patterns file's text with the named patterns' accepted_by and accepted_on lines set; nothing else changes."""
    out, table = [], None
    for line in text.splitlines(keepends=True):
        if m := TABLE_HEADER.match(line):
            table = m.group(1)
        elif table in names and (m := ACCEPTANCE.match(line)):
            value = reviewer if m.group(2) == "accepted_by" else today
            ending = line[len(line.rstrip("\r\n")) :]
            line = f"{m.group(1)}{m.group(2)}{m.group(3)}{json.dumps(value, ensure_ascii=False)}{ending}"
        out.append(line)
    edited = "".join(out)
    try:
        raw = tomllib.loads(edited)
        recorded = all((raw[n]["accepted_by"], raw[n]["accepted_on"]) == (reviewer, today) for n in names)
    except (tomllib.TOMLDecodeError, KeyError, TypeError):
        recorded = False
    if not recorded:
        raise RadgetError(
            f"cannot record the accepted patterns in {termdraft.PATTERNS.name}: each needs its own "
            "accepted_by = ... and accepted_on = ... lines, in a table named by a bare key"
        )
    return edited


@dataclass
class _Reviewed:
    """The review file's term rows as the table would hold them, by (source, term), and what promote reports."""

    rows: dict[tuple[str, str], terms.Term] = field(default_factory=dict)
    line: dict[tuple[str, str], int] = field(default_factory=dict)
    to_accept: list[dict[str, Any]] = field(default_factory=list)
    pending: int = 0
    rejected: int = 0


def _patterns_accepted(lines: Lines, pats: dict[str, Pattern], problems: Problems) -> list[str]:
    """The patterns whose row says yes, in the file's order; a pattern's row is checked."""
    seen: dict[str, int] = {}
    accepted = []
    for n, row in lines:
        if row["source"].strip() != PATTERN_ROW:
            continue
        name, accept = row["term"].strip(), row["accept"].strip().casefold()
        if name not in pats:
            problems.append((n, f"line {n}: no pattern named {name!r} in {termdraft.PATTERNS.name}"))
        elif name in seen:
            problems.append((n, f"line {n}: the pattern {name} has another row (line {seen[name]})"))
        elif accept not in ("yes", "no", ""):
            problems.append((n, f"line {n}: a pattern's accept must be yes, no or empty, not {row['accept']!r}"))
        elif accept == "yes":
            accepted.append(name)
        seen.setdefault(name, n)
    return accepted


def _term_rows(
    lines: Lines,
    pats: dict[str, Pattern],
    accepted: list[str],
    known: set[tuple[str, str]],
    reviewer: str,
    today: str,
    problems: Problems,
) -> _Reviewed:
    """The term rows, each as the table would hold it (see the module doc), with the problems a row shows alone."""
    out = _Reviewed()
    for n, row in lines:
        source, term, accept = row["source"].strip(), row["term"], row["accept"].strip().casefold()
        cells = {c: row[c].strip() for c in ("structure", "organ", "kind", "ncit", "drafted_by")}
        if source == PATTERN_ROW:
            continue
        if source not in terms.SOURCES:
            allowed = ", ".join((*terms.SOURCES, PATTERN_ROW))
            problems.append((n, f"line {n}: unknown source {source!r} (one of {allowed})"))
            continue
        if not term:
            problems.append((n, f"line {n}: the term is empty"))
            continue
        if (key := (source, term)) in out.line:
            problems.append((n, f"line {n}: the same source and term as line {out.line[key]}"))
            continue
        out.line[key] = n
        if key not in known:
            problems.append((n, f"line {n}: IDC's tables hold no such {source} term (was it edited?)"))
        if accept not in ACCEPT:
            problems.append((n, f"line {n}: accept must be yes, no, auto or empty, not {row['accept']!r}"))
        elif accept == "auto" and cells["drafted_by"] != AUTOMATIC:
            problems.append((n, f"line {n}: accept auto is for rows drafted by {AUTOMATIC}; write yes to accept it"))
        if cells["kind"] and cells["kind"] not in terms.KINDS and accept != "no":  # a rejected row's is cleared
            problems.append((n, f"line {n}: unknown kind {cells['kind']!r} (one of {', '.join(terms.KINDS)})"))
        pattern = cells["drafted_by"].removeprefix(PATTERN_DRAFT)
        if accept in ("yes", "auto"):
            how = accept
        elif accept == "" and cells["drafted_by"].startswith(PATTERN_DRAFT) and pattern in accepted:
            how = cells["drafted_by"]
            p = pats[pattern]
            for column, value in (("structure", p.structure), ("kind", p.kind), ("ncit", p.ncit)):
                if cells[column] != value:
                    why = f"accepted with the pattern {pattern}, but its {column} is not the pattern's ({value!r})"
                    problems.append((n, f"line {n}: {why}: write yes on the row to accept it as it stands"))
        else:
            how = ""
            out.rejected += accept == "no"
            out.pending += accept != "no"
        if accept == "no":
            cells.update(structure="", organ="", kind="", ncit="")
        by = (AUTOMATIC if how == "auto" else reviewer) if how else ""
        out.rows[key] = terms.Term(source, term, **cells, accepted_by=by, accepted_on=today if how else "")
        if how:
            shown = {c: cells[c] for c in ("structure", "organ", "kind")}
            out.to_accept.append({"line": n, "source": source, **shown, "accept": how})
    return out


def _check_accepted(
    reviewed: _Reviewed,
    table: list[terms.Term],
    kept: list[terms.Term],
    concepts: dict[str, Concept],
    version: str,
    problems: Problems,
    elsewhere: list[str],
) -> None:
    """The problems of the accepted rows against the table as written and the NCI Thesaurus release."""
    organs = {t.structure for t in table if t.accepted and t.kind == "organ"}
    for key, t in reviewed.rows.items():
        n = reviewed.line[key]
        if not t.accepted:
            continue
        if not t.structure:
            problems.append((n, f"line {n}: an accepted row needs a structure"))
        if not t.kind:
            problems.append((n, f"line {n}: an accepted row needs a kind (one of {', '.join(terms.KINDS)})"))
        if t.organ and t.organ not in organs:
            problems.append((n, f"line {n}: the organ {t.organ!r} is not the structure of an accepted organ row"))
        if len(codes := [c for c in t.ncit.split("|") if c]) > 1:
            problems.append((n, f"line {n}: an accepted row names one NCI Thesaurus code at most, not {len(codes)}"))
        elif codes and codes[0] not in concepts:
            problems.append((n, f"line {n}: NCI Thesaurus {version} has no concept {codes[0]}"))
    for t in kept:  # a structure whose concept is gone would lose its synonyms
        if t.accepted and t.ncit and t.ncit not in concepts:
            why = f"NCI Thesaurus {version} has no concept {t.ncit}, the code of the accepted structure {t.structure!r}"
            elsewhere.append(f"{terms.TABLE.name}: {why}")


def _added_synonyms(elsewhere: list[str]) -> list[tuple[str, str, str]]:
    """The bundled synonyms a person added (origin radget), as (structure, synonym, origin).

    The others are rebuilt from the NCI Thesaurus. A row with an empty cell or an unknown origin, and a person's
    synonym that a row above gives to another structure, are problems, by the file's line.
    """
    if not terms.SYNONYMS.exists():  # before the first promote
        return []
    out: list[tuple[str, str, str]] = []
    first: dict[str, tuple[int, str]] = {}  # each synonym of a person's, casefolded: its line and structure
    name = terms.SYNONYMS.name
    for n, (structure, synonym, origin) in terms.read_rows(terms.SYNONYMS, terms.SYNONYM_COLUMNS, "term synonyms"):
        if not structure or not synonym:
            elsewhere.append(f"{name} line {n}: the structure and the synonym must not be empty")
        elif not terms.known_origin(origin):
            elsewhere.append(f"{name} line {n}: the origin {origin!r} is neither 'ncit:<code>' nor 'radget'")
        elif origin == terms.RADGET_ORIGIN:
            m, other = first.setdefault(synonym.casefold(), (n, structure))
            if other != structure:
                why = f"the synonym {synonym.casefold()!r} names two structures, {other!r} (line {m}) and {structure!r}"
                elsewhere.append(f"{name} line {n}: {why}")
            else:
                out.append((structure, synonym, origin))
    return out


def promote(review: Path, reviewer: str | None = None, execute: bool = False, log: Log = print) -> dict[str, Any]:
    """Check the reviewed rows of a review file and show what the term table would become; write it on execute.

    Args:
        review: a review file written by radget terms draft (.tsv), with its provenance record (.json) beside it.
        reviewer: the name recorded as who accepted the rows (needed with execute).
        execute: write the term table, its synonyms and its lock, and record the accepted patterns.
        log: progress lines.

    Returns:
        The rows to accept (each with its line, source, structure, organ, kind and how it is accepted), the counts of
        term rows, pending, rejected and kept rows, the patterns accepted, the synonyms written and those left out,
        every problem by line, and whether the files were written.
    """
    review = Path(review)
    if execute or reviewer is not None:
        reviewer = _reviewer(reviewer)
    if execute:
        curate._require_source_tree("terms promote")
    lines = _review(review)
    record = _record(review)
    pats = {p.name: p for p in termdraft.patterns()}
    found, pins = termdraft.idc_terms()
    if pins != record["idc_tables"]:
        raise RadgetError(f"{review.name} was drafted against other IDC tables than the ones on this machine: {AGAIN}")
    version = record["ncit"]["version"]
    concepts = _concepts(review, record["ncit"])
    problems: Problems = []
    elsewhere: list[str] = []  # the problems of the bundled files, listed after the review's
    accepted = _patterns_accepted(lines, pats, problems)
    known = {(r["source"], r["term"]) for r in found}
    today = provenance.utc_date()
    reviewed = _term_rows(lines, pats, accepted, known, reviewer or PREVIEW, today, problems)
    bundled = terms.table() if terms.TABLE.exists() else ()
    kept = [t for t in bundled if (t.source, t.term) not in reviewed.rows]
    table = sorted([*kept, *reviewed.rows.values()], key=_order)
    _check_accepted(reviewed, table, kept, concepts, version, problems, elsewhere)
    synonyms, left_out = _synonyms(table, concepts, _added_synonyms(elsewhere))
    listed = [text for _, text in sorted(problems, key=lambda p: p[0])] + elsewhere
    result: dict[str, Any] = {
        "review": str(review),
        "rows": sum(r["source"].strip() != PATTERN_ROW for _, r in lines),
        "to_accept": reviewed.to_accept,
        "pending": reviewed.pending,
        "rejected": reviewed.rejected,
        "kept": len(kept),
        "patterns_accepted": accepted,
        "synonyms": len(synonyms),
        "synonyms_left_out": left_out,
        "problems": listed,
        "applied": False,
    }
    log(
        f"{review.name}: {len(reviewed.to_accept)} rows to accept, {reviewed.pending} pending, {reviewed.rejected} "
        f"rejected; {len(kept)} rows of the table kept; {len(listed)} problems"
    )
    if left_out:
        log(f"{len(left_out)} synonyms would name two structures and are left out (synonyms_left_out)")
    if not execute:
        return result
    if listed:
        more = f" (and {len(listed) - 1} more)" if len(listed) > 1 else ""
        raise RadgetError(f"{review}: fix the review first, nothing was written: {listed[0]}{more}")
    assert reviewer is not None  # checked above
    patterns_text = termdraft.PATTERNS.read_text(encoding="utf-8")
    edited = _accept_patterns(patterns_text, accepted, reviewer, today) if accepted else patterns_text
    lock = {
        "idc_index_data": record["idc_index_data"],
        "idc_tables": record["idc_tables"],
        "ncit": {k: record["ncit"][k] for k in terms.NCIT_KEYS},
        "built": provenance.utc_now(),
    }
    catalog.write_rows(terms.TABLE, [asdict(t) for t in table], terms.TABLE_COLUMNS, delimiter="\t")
    catalog.write_rows(terms.SYNONYMS, synonyms, terms.SYNONYM_COLUMNS, delimiter="\t")
    if edited != patterns_text:
        provenance.write_text(termdraft.PATTERNS, edited)
    provenance.write_json(terms.LOCK, lock)
    for read in (terms.table, terms.synonyms, terms.lock):
        read.cache_clear()
    log(f"wrote {len(table)} rows to {terms.TABLE.name}, {len(synonyms)} synonyms to {terms.SYNONYMS.name}, the lock")
    if accepted:
        log(f"recorded {', '.join(accepted)} as accepted in {termdraft.PATTERNS.name}")
    result["applied"] = True
    return result
