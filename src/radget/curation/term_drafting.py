"""radget terms draft: what IDC's unaccepted terms may denote, drafted for a person to review.

Maintainers run it at each IDC release, to keep the term table of `radget find`
(radget.discovery.vocabulary) up to date. It changes no bundled data. It writes a new review file
with a provenance record beside it, and `radget terms promote` turns the reviewed file into the
table. The terms are the SEG segment types and anatomic regions and the RTSTRUCT ROI names of the
installed idc-index-data release, as IDC writes them. radget.curation.term_matching drafts them.
"""

from __future__ import annotations

import re
import tempfile
import tomllib
from collections import Counter
from collections.abc import Callable
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from radget import provenance
from radget.curation import ncit
from radget.curation.ncit import Concept
from radget.curation.term_matching import Drafter, Pattern
from radget.discovery import catalog, vocabulary
from radget.discovery.annotation_search import fetch_annotation_tables
from radget.errors import RadgetError
from radget.hashing import sha256
from radget.sources import idc_tables

# ----------------------------------------------------------------------
# Settings and the query for IDC's terms
# ----------------------------------------------------------------------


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
# Each term, how many series use it, and its collections, those with the most series first.
TERMS_SQL = """
    WITH used AS (
        SELECT 'seg_type' AS source, unnest(SegmentedPropertyType_CodeMeanings) AS term,
               SeriesInstanceUID AS series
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
           coalesce(list(collection_id ORDER BY n DESC, collection_id)
                      FILTER (WHERE collection_id IS NOT NULL),
                    []::VARCHAR[]) AS collections
    FROM counted GROUP BY source, term ORDER BY source, term"""
Log = Callable[[str], None]


# ----------------------------------------------------------------------
# Patterns and optional libraries
# ----------------------------------------------------------------------


def patterns(path: Path | None = None) -> list[Pattern]:
    """The patterns of a file (default: PATTERNS), in its order, each checked."""
    path = path or PATTERNS
    try:
        raw = tomllib.loads(path.read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError) as e:
        raise RadgetError(f"cannot read radget's term patterns {path}: {e}") from None
    return [_pattern(path.name, name, table) for name, table in raw.items()]


def _pattern(file_name: str, name: str, table: Any) -> Pattern:
    """One pattern's table of the patterns file, checked."""
    if (
        not isinstance(table, dict)
        or set(table) != set(PATTERN_KEYS)
        or not all(isinstance(value, str) for value in table.values())
    ):
        raise RadgetError(
            f"{file_name}: pattern {name} must hold exactly {', '.join(PATTERN_KEYS)}, as text"
        )
    if table["kind"] not in vocabulary.KINDS:
        raise RadgetError(f"{file_name}: pattern {name}: unknown kind {table['kind']!r}")
    if not table["structure"]:
        raise RadgetError(f"{file_name}: pattern {name}: the structure is empty")
    try:
        regex = re.compile(table["regex"])
    except re.error as e:
        raise RadgetError(f"{file_name}: pattern {name}: {e}") from None
    group = table["organ_group"]
    if group and group not in regex.groupindex:
        raise RadgetError(f"{file_name}: pattern {name} has no group {group!r}")
    return Pattern(
        name=name,
        regex=regex,
        kind=table["kind"],
        organ_group=group,
        structure=table["structure"],
        ncit=table["ncit"],
    )


def _rapidfuzz() -> Any:
    """RapidFuzz's modules. When it is missing, refuse and name the extra that installs it."""
    try:
        from rapidfuzz import fuzz, process, utils
    except ImportError as e:
        raise RadgetError(
            "radget terms draft needs RapidFuzz: in a clone of radget, pip install -e '.[terms]'"
        ) from e
    return SimpleNamespace(fuzz=fuzz, process=process, utils=utils)


def _embedder() -> Callable[[list[str]], Any]:
    """SapBERT's embedding of names, computed on the CPU as its model card does.

    A name's embedding is the last layer's [CLS] vector. The model is downloaded from Hugging Face
    on the first call.
    """
    try:
        import torch
        from transformers import AutoModel, AutoTokenizer
    except ImportError as e:
        raise RadgetError(
            "--semantic needs SapBERT's libraries: in a clone of radget, pip install -e "
            "'.[semantic]'"
        ) from e
    loaded: list[Any] = []

    def embed(names: list[str]) -> Any:
        import numpy as np

        if not loaded:
            loaded.extend(
                [AutoTokenizer.from_pretrained(SAPBERT), AutoModel.from_pretrained(SAPBERT).eval()]
            )
        tokenizer, model = loaded
        embeddings = []
        with torch.no_grad():
            for i in range(0, len(names), SAPBERT_BATCH):
                tokens = tokenizer(
                    names[i : i + SAPBERT_BATCH],
                    padding="max_length",
                    max_length=SAPBERT_TOKENS,
                    truncation=True,
                    return_tensors="pt",
                )
                embeddings.append(model(**tokens)[0][:, 0, :].numpy())
        return np.concatenate(embeddings)

    return embed


# ----------------------------------------------------------------------
# IDC's terms
# ----------------------------------------------------------------------


def idc_terms() -> tuple[list[dict[str, Any]], dict[str, dict[str, Any]]]:
    """IDC's terms (TERMS_SQL), and the sha256 and size of the tables they came from."""
    client = idc_tables.client()
    fetch_annotation_tables(client)
    pins = _table_pins(client)
    found = [
        {
            "source": str(record["source"]),
            "term": str(record["term"]),
            "collections": ", ".join([str(used) for used in record["collections"]][:3]),
            "series": int(record["series"]),
        }
        for record in client.sql_query(TERMS_SQL).to_dict("records")
    ]
    return found, pins


def _table_pins(client: Any) -> dict[str, dict[str, Any]]:
    """The sha256 and size of each of IDC's annotation tables, by name."""
    pins = {}
    for name, path in idc_tables.table_files(client, idc_tables.ANNOTATION_TABLES).items():
        if path is None:
            raise RadgetError(
                f"IDC's {name} has no file on this machine: which release was read cannot be "
                "recorded"
            )
        pins[name] = {"sha256": sha256(path), "bytes": path.stat().st_size}
    return pins


def _review_order(row: dict[str, Any]) -> tuple[Any, ...]:
    """The review file's order: by drafted kind (as in KINDS, none last), organ and term."""
    kind = vocabulary.KINDS.index(row["kind"]) if row["kind"] else len(vocabulary.KINDS)
    return kind, row["organ"].casefold(), row["term"].casefold(), row["source"]


# ----------------------------------------------------------------------
# radget terms draft
# ----------------------------------------------------------------------


def _organ_synonyms(table: tuple[vocabulary.Term, ...], synonyms: dict[str, str]) -> dict[str, str]:
    """The bundled synonyms of the structures that the bundled table names as organs."""
    organs = {row.organ for row in table if row.organ}
    return {synonym: organ for synonym, organ in synonyms.items() if organ in organs}


def _row_counts(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """The drafted rows counted by drafted_by, by kind, and those accepted automatically."""
    drafted_by = Counter(row["drafted_by"] or "none" for row in rows)
    kinds = Counter(row["kind"] or "none" for row in rows)
    return {
        "drafted_by": dict(sorted(drafted_by.items())),
        "kind": {k: kinds[k] for k in (*vocabulary.KINDS, "none") if kinds[k]},
        "accepted_automatically": sum(row["accept"] == "auto" for row in rows),
    }


def _new_review_paths(review: Path) -> tuple[Path, Path]:
    """The review file and its provenance record, neither of which may exist yet."""
    review = Path(review)
    record_path = review.with_suffix(".json")
    if review.suffix.lower() != ".tsv":
        raise RadgetError(f"{review}: the review file is tab-separated; name it <something>.tsv")
    catalog.refuse_overwrite(review, record_path)
    return review, record_path


def _bundled() -> tuple[tuple[vocabulary.Term, ...], dict[str, str]]:
    """The bundled term table and synonyms; empty before the first promote writes them."""
    table = vocabulary.table() if vocabulary.TABLE.exists() else ()
    synonyms = vocabulary.synonyms() if vocabulary.SYNONYMS.exists() else {}
    return table, synonyms


def _concepts(version: str) -> tuple[dict[str, Any], dict[str, Concept]]:
    """Fetch and read an NCI Thesaurus release: what ncit.fetch says of it, and its concepts."""
    with tempfile.TemporaryDirectory(prefix="radget-ncit-") as tmp:
        fetched = ncit.fetch(version, Path(tmp))
        return fetched, ncit.read(Path(tmp) / fetched["file"])


def _draft_rows(
    drafter: Drafter,
    *,
    terms: list[dict[str, Any]],
    term_patterns: list[Pattern],
    embed: Callable[[list[str]], Any] | None,
    log: Log,
) -> list[dict[str, Any]]:
    """A review row per term to draft, drafted, in the review file's order."""
    rows = [dict.fromkeys(REVIEW_COLUMNS, "") | term for term in terms]
    unmatched = [row for row in rows if not drafter.draft(row, term_patterns)]
    if embed is not None and unmatched:
        log(f"SapBERT: {len(unmatched):,} terms against {len(drafter.names):,} names")
        drafter.semantic(unmatched, embed)
    rows.sort(key=_review_order)
    return rows


def _pattern_rows(term_patterns: list[Pattern]) -> list[dict[str, Any]]:
    """The rows that open a review file, one per pattern.

    A reviewer accepts a pattern's row for all the rows it drafted.
    """
    rows = []
    for pattern in term_patterns:
        row = dict.fromkeys(REVIEW_COLUMNS, "")
        row |= {"source": "pattern", "term": pattern.name, "structure": pattern.structure}
        row |= {"organ": pattern.organ_group, "kind": pattern.kind, "ncit": pattern.ncit}
        rows.append(row)
    return rows


def draft(
    review: Path, ncit_version: str = "latest", semantic: bool = False, log: Log = print
) -> dict[str, Any]:
    """Draft what each IDC term not yet accepted denotes, and write the drafts to a new review file.

    Args:
        review: the review file to write (.tsv); neither it nor its provenance record (.json, next
            to it) may exist.
        ncit_version: the NCI Thesaurus release to draft from, such as 26.11e, or "latest".
        semantic: also draft with SapBERT what the other methods leave unmatched (the semantic
            extra).
        log: progress lines.

    Returns:
        The rows' counts by drafted_by and by kind, and the provenance (also written next to the
        review file).

    Raises:
        RadgetError: the file name is not usable or a file exists, a library or an IDC table is
            missing, or the NCI Thesaurus release cannot be fetched.
    """
    review, record_path = _new_review_paths(review)
    rapidfuzz = _rapidfuzz()
    embed = _embedder() if semantic else None
    term_patterns = patterns()
    found, pins = idc_terms()
    table, synonyms = _bundled()
    accepted = {(row.source, row.term) for row in table if row.accepted}
    todo = [term for term in found if (term["source"], term["term"]) not in accepted]
    log(
        f"IDC: {len(found):,} terms, {len(found) - len(todo):,} of them accepted already; "
        f"{len(todo):,} to draft"
    )
    fetched, concepts = _concepts(ncit_version)
    log(f"NCI Thesaurus {fetched['version']}: {len(concepts):,} concepts")
    drafter = Drafter(
        concepts,
        wanted={term["term"].casefold() for term in todo},
        organ_synonyms=_organ_synonyms(table, synonyms),
        rapidfuzz=rapidfuzz,
    )
    rows = _draft_rows(drafter, terms=todo, term_patterns=term_patterns, embed=embed, log=log)
    result = {
        "review": str(review),
        "provenance": str(record_path),
        "terms": len(rows),
        "already_accepted": len(found) - len(todo),
        **_row_counts(rows),
        "semantic": semantic,
        "idc_index_data": provenance.package_versions(("idc-index-data",))["idc-index-data"],
        "idc_tables": pins,
        "ncit": fetched,
        "radget": provenance.radget_version(),
        "repo_commit": provenance.repo_commit(),
        "created_utc": provenance.utc_now(),
    }
    review_rows = [*_pattern_rows(term_patterns), *rows]
    catalog.write_rows(review, review_rows, REVIEW_COLUMNS, spreadsheet=True, delimiter="\t")
    provenance.write_json(record_path, result)
    log(
        f"{len(rows)} terms written to {review}: review the drafts and the patterns, then radget "
        "terms promote"
    )
    return result
