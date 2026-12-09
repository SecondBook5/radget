"""radget terms draft: what each IDC term may denote, drafted from the NCI Thesaurus for a person to review.

The maintainers' step behind radget find's term table (radget.terms), run at each IDC release as `radget catalog
mine` is for the catalog: it writes a new review file, and a provenance record beside it, and changes no bundled
data. `radget terms promote` turns the reviewed file into the table.

The terms are IDC's own, verbatim: the distinct SEG segment types and anatomic regions of seg_index and the
RTSTRUCT ROI names of rtstruct_index, at the installed idc-index-data release. Terms the bundled table accepts
already are left out. Each other term is drafted by the first of these that applies:

1. ncit_exact: the term, casefolded, is a name of an NCI Thesaurus concept. Of several such concepts, those it is
   the preferred name of win, then those it is a synonym of, then those whose display name it is; several left at
   that rank make it ambiguous (all their codes are listed, those of a known kind first, and the first drafted).
   The row is accepted automatically (accept "auto") when the concept, its kind and its organ are unambiguous: a
   structure of kind organ whose name holds no other organ name (the organ of a part is the reviewer's to
   check), or a lesion whose name holds at most one.
2. pattern:<name>: the term matches a pattern of data/idc_term_patterns.toml, which gives its structure, NCI
   Thesaurus code and kind, and the group holding its site. The review file starts with one row per pattern, which
   a reviewer accepts for all its rows.
3. fuzzy: RapidFuzz's best match (WRatio, FUZZY_CUTOFF or more) among the names of the concepts whose semantic
   types KIND_BY_SEMANTIC_TYPE knows.
4. sapbert (semantic=True only): the nearest of those names by the cosine of SapBERT's [CLS] embeddings, computed
   as its model card does.

Concepts below EXPERIMENTAL_ROOTS (other species' anatomy and diagnoses) are never drafted. A row's kind is its
concept's, through KIND_BY_SEMANTIC_TYPE (empty when its semantic types give none, or two). Its organ is the
longest organ name that the term (or a pattern's site) holds as whole words, other than a name of the drafted
concept: a name of a concept of kind organ, or a synonym in the bundled table of one of the table's organs, of
SHORTEST_ORGAN characters or more. Failing that, a structure of kind organ is its own organ. Two organs of that
length leave the cell empty.
"""

from __future__ import annotations

import re
import tempfile
import tomllib
from collections import Counter
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from radget import catalog, ncit, provenance, terms
from radget.errors import RadgetError
from radget.find import check_arrived
from radget.hashing import sha256
from radget.ncit import Concept
from radget.sources import idc

REVIEW_COLUMNS = (
    "source",
    "term",
    "collections",
    "series",
    "structure",
    "organ",
    "kind",
    "ncit",
    "drafted_by",
    "score",
    "accept",
)
PATTERNS = catalog.DATA / "idc_term_patterns.toml"
PATTERN_KEYS = ("regex", "kind", "organ_group", "structure", "ncit", "accepted_by", "accepted_on")
SAPBERT = "cambridgeltl/SapBERT-from-PubMedBERT-fulltext"
SAPBERT_BATCH, SAPBERT_TOKENS = 128, 25  # as the model card's example
FUZZY_CUTOFF = 90
SHORTEST_NAME = 4  # WRatio scores a shorter name 90 inside any term that holds it ("0" in "cork_03")
SHORTEST_ORGAN = 3  # two-letter organ names are abbreviations that terms use otherwise: LT (Left Thigh), OS, US
# Experimental Organism Diagnosis and Experimental Organism Anatomical Concept (NCI Thesaurus 26.11e)
EXPERIMENTAL_ROOTS = ("C22187", "C22188")
# The kind each semantic type gives, spelled as the FLAT file spells them. Read from NCI Thesaurus 26.11e: these
# are the semantic types of the concepts that IDC v25's terms name exactly, apart from those that give no kind
# (Finding, Conceptual Entity, Intellectual Product, Quantitative Concept, Gene or Genome, Congenital
# Abnormality, Disease or Syndrome, Cell Component, ...): a Finding there is a mass as often as a sign.
KIND_BY_SEMANTIC_TYPE = {
    "Body Part, Organ, or Organ Component": "organ",
    "Anatomical Structure": "organ",
    "Tissue": "organ",
    "Body Location or Region": "organ",
    "Body Space or Junction": "organ",
    "Neoplastic Process": "lesion",
}
# Each term with the series that use it, and up to three collections, most series first.
TERMS_SQL = """
    WITH used AS (
        SELECT 'seg_type' AS source, unnest(SegmentedPropertyType_CodeMeanings) AS term, SeriesInstanceUID AS series
        FROM seg_index
        UNION ALL
        SELECT 'seg_region', unnest(AnatomicRegion_CodeMeanings), SeriesInstanceUID FROM seg_index
        UNION ALL
        SELECT 'rtstruct', unnest(ROINames), SeriesInstanceUID FROM rtstruct_index
    ),
    counted AS (
        SELECT u.source, u.term, i.collection_id, count(DISTINCT u.series) AS n
        FROM used u LEFT JOIN "index" i ON i.SeriesInstanceUID = u.series
        WHERE trim(coalesce(u.term, '')) <> ''
        GROUP BY u.source, u.term, i.collection_id
    )
    SELECT source, term, CAST(sum(n) AS BIGINT) AS series,
           coalesce(list(collection_id ORDER BY n DESC, collection_id) FILTER (WHERE collection_id IS NOT NULL),
                    []::VARCHAR[]) AS collections
    FROM counted GROUP BY source, term ORDER BY source, term"""
WORD = re.compile(r"[^\W_]+")
Log = Callable[[str], None]


@dataclass(frozen=True)
class Pattern:
    """A pattern of IDC terms (data/idc_term_patterns.toml); organ_group names the regex group of the site."""

    name: str
    regex: re.Pattern[str]
    kind: str
    organ_group: str
    structure: str
    ncit: str


def patterns(path: Path | None = None) -> list[Pattern]:
    """The patterns of a file (default: PATTERNS), in its order, each checked."""
    path = path or PATTERNS
    try:
        raw = tomllib.loads(path.read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError) as e:
        raise RadgetError(f"cannot read radget's term patterns {path}: {e}") from None
    out = []
    for name, p in raw.items():
        if not isinstance(p, dict) or set(p) != set(PATTERN_KEYS) or not all(isinstance(v, str) for v in p.values()):
            raise RadgetError(f"{path.name}: pattern {name} must hold exactly {', '.join(PATTERN_KEYS)}, as text")
        if p["kind"] not in terms.KINDS:
            raise RadgetError(f"{path.name}: pattern {name}: unknown kind {p['kind']!r}")
        if not p["structure"]:
            raise RadgetError(f"{path.name}: pattern {name}: the structure is empty")
        try:
            regex = re.compile(p["regex"])
        except re.error as e:
            raise RadgetError(f"{path.name}: pattern {name}: {e}") from None
        if p["organ_group"] and p["organ_group"] not in regex.groupindex:
            raise RadgetError(f"{path.name}: pattern {name} has no group {p['organ_group']!r}")
        out.append(Pattern(name, regex, p["kind"], p["organ_group"], p["structure"], p["ncit"]))
    return out


def kind_of(c: Concept) -> str:
    """The kind a concept's semantic types give; empty when they give none, or two."""
    kinds = {KIND_BY_SEMANTIC_TYPE.get(t) for t in c.semantic_types}
    return (kinds.pop() or "") if len(kinds) == 1 else ""


def _words(text: str) -> str:
    """Text as organ names are compared: its words (letters and digits), casefolded, one space apart."""
    return " ".join(WORD.findall(text.casefold()))


def _ranked(
    concepts: Iterable[Concept], key: Callable[[str], str], only: set[str] | None = None
) -> dict[str, list[str]]:
    """Each name (as key gives it; only those in only) with the sorted codes of the concepts that rank best for it.

    A concept ranks first for its preferred name, then for its other synonyms, then for its display name.
    """
    ranks: dict[str, dict[str, int]] = {}
    for c in concepts:
        for rank, names in enumerate((c.synonyms[:1], c.synonyms[1:], (c.name,))):
            for name in names:
                k = key(name)
                if k and (only is None or k in only):
                    codes = ranks.setdefault(k, {})
                    codes[c.code] = min(codes.get(c.code, rank), rank)
    return {k: sorted(c for c, r in codes.items() if r == min(codes.values())) for k, codes in ranks.items()}


class _Drafter:
    """Drafts rows from the concepts, the patterns and the bundled table's organ synonyms (see the module doc)."""

    def __init__(self, concepts: dict[str, Concept], wanted: set[str], organ_synonyms: dict[str, str], rf: Any):
        gone = ncit.descendants(concepts, EXPERIMENTAL_ROOTS)
        self.concepts = {code: c for code, c in concepts.items() if code not in gone}
        self.exact = _ranked(self.concepts.values(), str.casefold, wanted)
        known = [c for c in self.concepts.values() if kind_of(c)]
        organs = _ranked((c for c in known if kind_of(c) == "organ"), _words)
        self.organs = {k: {self.concepts[code].name for code in codes} for k, codes in organs.items()}
        for synonym, organ in organ_synonyms.items():
            self.organs.setdefault(_words(synonym), set()).add(organ)
        self.organs = {k: v for k, v in self.organs.items() if len(k) >= SHORTEST_ORGAN}
        merged: dict[str, set[str]] = {}
        for name, codes in _ranked(known, str.casefold).items():
            if len(processed := rf.utils.default_process(name)) >= SHORTEST_NAME:
                merged.setdefault(processed, set()).update(codes)
        self.names = sorted(merged)
        self.codes = [sorted(merged[n]) for n in self.names]
        self.rf = rf

    def organ(self, text: str, own: set[str]) -> tuple[str, int]:
        """The organ text names (see the module doc; empty on a tie), and how many organs it names in all."""
        words = _words(text).split()
        found = {}
        for i in range(len(words)):
            for j in range(i + 1, len(words) + 1):
                k = " ".join(words[i:j])
                if k in self.organs and k not in own:
                    found[k] = self.organs[k]
        if not found:
            return "", 0
        longest = max(len(k) for k in found)
        organs = set().union(*(v for k, v in found.items() if len(k) == longest))
        return (organs.pop() if len(organs) == 1 else ""), len(set().union(*found.values()))

    def concept(self, row: dict[str, Any], codes: list[str], how: str, score: float | str = "") -> None:
        """Fill a row from the concepts drafted for it (several: ambiguous; the first is drafted)."""
        codes = sorted(codes, key=lambda code: (not kind_of(self.concepts[code]), code))
        c = self.concepts[codes[0]]
        kind = kind_of(c)
        organ, named = self.organ(row["term"], {_words(n) for n in (c.name, *c.synonyms)})
        if kind == "organ" and not named:
            organ = c.name
        sure = named <= (0 if kind == "organ" else 1)
        auto = how == "ncit_exact" and kind and len(codes) == 1 and sure
        row.update(structure=c.name, organ=organ, kind=kind, ncit="|".join(codes), drafted_by=how, score=score)
        row["accept"] = "auto" if auto else ""

    def draft(self, row: dict[str, Any], pats: list[Pattern]) -> bool:
        """Fill a row by an exact name, a pattern or a near name; False (organ alone filled) when none applies."""
        term = row["term"]
        if codes := self.exact.get(term.casefold()):
            self.concept(row, codes, "ncit_exact")
            return True
        for p in pats:
            if m := p.regex.fullmatch(term):
                site = m.group(p.organ_group) if p.organ_group else None
                organ = self.organ(site, set())[0] if site else ""
                row.update(structure=p.structure, organ=organ, kind=p.kind, ncit=p.ncit, drafted_by=f"pattern:{p.name}")
                return True
        rf = self.rf
        hit = rf.process.extractOne(
            rf.utils.default_process(term), self.names, scorer=rf.fuzz.WRatio, score_cutoff=FUZZY_CUTOFF
        )
        if hit is not None:
            self.concept(row, self.codes[hit[2]], "fuzzy", round(float(hit[1]), 1))
            return True
        row["organ"] = self.organ(term, set())[0]
        return False

    def semantic(self, rows: list[dict[str, Any]], embed: Callable[[list[str]], Any]) -> None:
        """Draft each row from the name nearest its term by the cosine of their embeddings."""
        import numpy as np

        found = embed([r["term"] for r in rows])
        names = embed(self.names)
        names = names / np.linalg.norm(names, axis=1, keepdims=True)
        for row, vector in zip(rows, found, strict=True):
            cosines = names @ (vector / np.linalg.norm(vector))
            best = int(cosines.argmax())
            self.concept(row, self.codes[best], "sapbert", round(float(cosines[best]), 3))


def _rapidfuzz() -> Any:
    """RapidFuzz's modules; refused, with the extra that installs them, when it is missing."""
    try:
        from rapidfuzz import fuzz, process, utils
    except ImportError as e:
        raise RadgetError("radget terms draft needs RapidFuzz: in a clone of radget, pip install -e '.[terms]'") from e
    return SimpleNamespace(fuzz=fuzz, process=process, utils=utils)


def _embedder() -> Callable[[list[str]], Any]:
    """SapBERT's embedding of names: the last layer's [CLS] vector, as its model card computes it (on the CPU).

    The model is downloaded from Hugging Face on the first call.
    """
    try:
        import torch
        from transformers import AutoModel, AutoTokenizer
    except ImportError as e:
        raise RadgetError(
            "--semantic needs SapBERT's libraries: in a clone of radget, pip install -e '.[semantic]'"
        ) from e
    loaded: list[Any] = []

    def embed(names: list[str]) -> Any:
        import numpy as np

        if not loaded:
            loaded.extend([AutoTokenizer.from_pretrained(SAPBERT), AutoModel.from_pretrained(SAPBERT).eval()])
        tokenizer, model = loaded
        out = []
        with torch.no_grad():
            for i in range(0, len(names), SAPBERT_BATCH):
                toks = tokenizer(
                    names[i : i + SAPBERT_BATCH],
                    padding="max_length",
                    max_length=SAPBERT_TOKENS,
                    truncation=True,
                    return_tensors="pt",
                )
                out.append(model(**toks)[0][:, 0, :].numpy())
        return np.concatenate(out)

    return embed


def idc_terms() -> tuple[list[dict[str, Any]], dict[str, dict[str, Any]]]:
    """IDC's terms with their collections and series (TERMS_SQL), and the sha256 and size of the tables read."""
    c = idc.client()
    for name in idc.ANNOTATION_TABLES:
        c.fetch_index(name)
    check_arrived(c)
    pins = {}
    for name, path in idc.table_files(c, idc.ANNOTATION_TABLES).items():
        if path is None:
            raise RadgetError(f"IDC's {name} has no file on this machine: which release was read cannot be recorded")
        pins[name] = {"sha256": sha256(path), "bytes": path.stat().st_size}
    found = [
        {
            "source": str(r["source"]),
            "term": str(r["term"]),
            "collections": ", ".join([str(x) for x in r["collections"]][:3]),
            "series": int(r["series"]),
        }
        for r in c.sql_query(TERMS_SQL).to_dict("records")
    ]
    return found, pins


def _order(row: dict[str, Any]) -> tuple[Any, ...]:
    """Rows by drafted kind (in terms.KINDS order, none last), organ and term."""
    kind = terms.KINDS.index(row["kind"]) if row["kind"] else len(terms.KINDS)
    return kind, row["organ"].casefold(), row["term"].casefold(), row["source"]


def draft(review: Path, ncit_version: str = "latest", semantic: bool = False, log: Log = print) -> dict[str, Any]:
    """Draft what each IDC term not yet accepted denotes, and write the drafts to a new review file.

    Args:
        review: the review file to write (.tsv); it, and the provenance record next to it (.json), must not exist.
        ncit_version: the NCI Thesaurus release to draft from, such as 26.11e, or "latest".
        semantic: also draft with SapBERT what the other methods leave unmatched (the semantic extra).
        log: progress lines.

    Returns:
        The rows' counts by drafted_by and by kind, and the provenance (also written next to the review file).
    """
    review = Path(review)
    record_path = review.with_suffix(".json")
    if review.suffix.lower() != ".tsv":
        raise RadgetError(f"{review}: the review file is tab-separated; name it <something>.tsv")
    for path in (review, record_path):
        if path.exists():
            raise RadgetError(f"{path} exists; radget does not overwrite it: choose another review file name")
    rf = _rapidfuzz()
    embed = _embedder() if semantic else None
    pats = patterns()
    found, pins = idc_terms()
    # before the first promote there is no bundled table: its absence reads as empty
    table = terms.table() if terms.TABLE.exists() else ()
    synonyms = terms.synonyms() if terms.SYNONYMS.exists() else {}
    accepted = {(t.source, t.term) for t in table if t.accepted}
    todo = [r for r in found if (r["source"], r["term"]) not in accepted]
    log(f"IDC: {len(found):,} terms, {len(found) - len(todo):,} of them accepted already; {len(todo):,} to draft")
    with tempfile.TemporaryDirectory(prefix="radget-ncit-") as tmp:
        fetched = ncit.fetch(ncit_version, Path(tmp))
        concepts = ncit.read(Path(tmp) / fetched["file"])
    log(f"NCI Thesaurus {fetched['version']}: {len(concepts):,} concepts")
    organs = {t.organ for t in table if t.organ}
    organ_synonyms = {s: o for s, o in synonyms.items() if o in organs}
    drafter = _Drafter(concepts, {r["term"].casefold() for r in todo}, organ_synonyms, rf)
    rows = [dict.fromkeys(REVIEW_COLUMNS, "") | r for r in todo]
    unmatched = [row for row in rows if not drafter.draft(row, pats)]
    if embed is not None and unmatched:
        log(f"SapBERT: {len(unmatched):,} terms against {len(drafter.names):,} names")
        drafter.semantic(unmatched, embed)
    rows.sort(key=_order)
    head = [
        dict.fromkeys(REVIEW_COLUMNS, "")
        | {"source": "pattern", "term": p.name, "structure": p.structure, "organ": p.organ_group}
        | {"kind": p.kind, "ncit": p.ncit}
        for p in pats
    ]
    how = Counter(r["drafted_by"] or "none" for r in rows)
    kinds = Counter(r["kind"] or "none" for r in rows)
    result = {
        "review": str(review),
        "provenance": str(record_path),
        "terms": len(rows),
        "already_accepted": len(found) - len(todo),
        "drafted_by": dict(sorted(how.items())),
        "kind": {k: kinds[k] for k in (*terms.KINDS, "none") if kinds[k]},
        "accepted_automatically": sum(r["accept"] == "auto" for r in rows),
        "semantic": semantic,
        "idc_index_data": provenance.package_versions(("idc-index-data",))["idc-index-data"],
        "idc_tables": pins,
        "ncit": fetched,
        "radget": provenance.radget_version(),
        "repo_commit": provenance.repo_commit(),
        "created_utc": provenance.utc_now(),
    }
    catalog.write_rows(review, [*head, *rows], REVIEW_COLUMNS, spreadsheet=True, delimiter="\t")
    provenance.write_json(record_path, result)
    log(f"{len(rows)} terms written to {review}: review the drafts and the patterns, then radget terms promote")
    return result
