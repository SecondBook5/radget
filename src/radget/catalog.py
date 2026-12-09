"""The catalog of public radiology datasets behind `radget search`, and how it is kept current.

Two files make the catalog. data/radiology_db.csv is data/radiology_db.csv of the Pachter Lab's
radiology_dataset_db (https://github.com/pachterlab/radiology_dataset_db, BSD 2-Clause, Copyright (c) 2026,
Pachter Lab; see NOTICE), unchanged, at the commit that data/radiology_db.lock.json records with the file's
sha256: datasets mined from the literature, with a `verified` flag set by the lab's manual review (1 verified,
0 rejected, empty not yet reviewed). data/radiology_db_additions.csv holds rows in the same columns that a
person reviewed and added with `radget catalog promote` (verified 1, set by that person). The papers a person
rejected are kept apart, by PubMed id, in data/radiology_db_rejected.csv: search never reads that file, and
`radget catalog mine` does not propose those papers again. radget adds
two fields to every row it returns: the registered radget dataset the row describes (from the registry's
catalog entries), and the source radget could fetch it from, judged from the dataset link (TCIA DOIs and pages,
Synapse, GEO, Zenodo).

`radget catalog update` and `radget catalog promote` change these files (radget.curate); `radget catalog mine`
finds candidate rows for review (radget.mine).
"""

from __future__ import annotations

import csv
import io
import re
from collections.abc import Iterable, Sequence
from functools import cache
from pathlib import Path
from typing import Any

from radget import provenance
from radget.registry import Dataset

DATA = Path(__file__).resolve().parent / "data"
CATALOG = DATA / "radiology_db.csv"
LOCK = DATA / "radiology_db.lock.json"
ADDITIONS = DATA / "radiology_db_additions.csv"
REJECTED = DATA / "radiology_db_rejected.csv"
# What a spreadsheet runs as a formula, after any ' that as_text put before it
FORMULA = re.compile(r"'*[=+\-@\t\r]")
REJECTED_COLUMNS = ("pmid", "paper_title", "reason", "date_rejected")
ATTRIBUTION = "radiology_dataset_db (Pachter Lab, BSD 2-Clause)"
# The upstream file's columns, in its order; promoted rows use the same ones.
COLUMNS = (
    "verified",
    "name",
    "num_images",
    "num_patients",
    "modalities",
    "body_regions",
    "additional_data",
    "dataset_link",
    "link_works",
    "paper_title",
    "paper_link",
    "paper_year",
    "paper_authors",
    "paper_journal",
    "pmid",
    "paper_citation_count",
    "mesh_terms",
    "pubmed_matches",
    "dataset_is_available",
    "mesh_terms_in_pubmed_matches",
    "date_added",
    "Comments",
)
# What search reads: an upstream file without one of these cannot replace the bundled one.
REQUIRED = (
    "verified",
    "name",
    "num_images",
    "num_patients",
    "modalities",
    "body_regions",
    "additional_data",
    "dataset_link",
    "paper_title",
    "paper_link",
    "paper_year",
    "pmid",
    "mesh_terms",
)
# The upstream extraction schema's values (RadiologyDataset in radiology_dataset_db, commit 865cb16).
VOCABULARY = {
    "modalities": {"CT", "MRI", "X-ray", "US", "PET"},
    "body_regions": {"brain", "chest", "abdomen", "pelvis", "limbs"},
    "additional_data": {"reports", "captions", "segmentation", "genomics", "histology", "VQA"},
}
MODALITY_ALIASES = {
    "CT": {"CT"},
    "MR": {"MR", "MRI"},
    "MRI": {"MR", "MRI"},
    "PT": {"PT", "PET"},
    "PET": {"PT", "PET"},
    "XRAY": {"X-RAY", "CR", "DX"},
    "X-RAY": {"X-RAY", "CR", "DX"},
    "CR": {"X-RAY", "CR", "DX"},
    "DX": {"X-RAY", "CR", "DX"},
    "US": {"US"},
    "NM": {"NM"},
    "SM": {"SM"},
    "SEG": {"SEG"},
    "RTSTRUCT": {"RTSTRUCT"},
}
SOURCE_RULES = (
    (re.compile(r"cancerimagingarchive\.net|10\.7937/|ncia\.nci\.nih\.gov", re.I), "tcia"),
    (re.compile(r"synapse\.org", re.I), "synapse"),
    (re.compile(r"ncbi\.nlm\.nih\.gov/geo", re.I), "geo"),
    (re.compile(r"zenodo\.org|10\.5281/zenodo", re.I), "zenodo"),
)


@cache
def load() -> Any:
    """The catalog as a DataFrame: the upstream rows, then the promoted ones; `catalog` says which."""
    import pandas as pd

    df = pd.read_csv(CATALOG).assign(catalog="radiology_dataset_db")
    extra = additions()
    if len(extra):
        df = pd.concat([df, extra.assign(catalog="radget")], ignore_index=True)
    return df


def additions() -> Any:
    """The promoted rows (data/radiology_db_additions.csv) as a DataFrame; empty when there are none."""
    import pandas as pd

    return pd.read_csv(ADDITIONS) if ADDITIONS.exists() else pd.DataFrame(columns=list(COLUMNS))


def rejected() -> set[int]:
    """The PubMed ids of the papers a person rejected with `radget catalog promote` (verified 0)."""
    if not REJECTED.exists():
        return set()
    with open(REJECTED, newline="", encoding="utf-8") as fh:
        return {int(r["pmid"]) for r in csv.DictReader(fh)}


def source_tree() -> Path | None:
    """The radget source checkout this package runs from (with pyproject.toml and NOTICE), or None when installed."""
    root = DATA.parents[2]  # <checkout>/src/radget/data
    return root if (root / "pyproject.toml").is_file() and (root / "NOTICE").is_file() else None


def lock() -> dict[str, Any]:
    """The commit, sha256 and size of the bundled upstream file, as data/radiology_db.lock.json records them.

    Empty when there is no lock file yet (`radget catalog update --execute` writes one).
    """
    import json

    return dict(json.loads(LOCK.read_text())) if LOCK.exists() else {}


def credit(rows: list[dict[str, Any]]) -> str:
    """Where search results come from, counted: registered datasets, upstream's rows, rows promoted for radget."""
    counts = (
        (sum(r["origin"] == "registry" for r in rows), "registered"),
        (sum(r.get("catalog") == "radiology_dataset_db" for r in rows), f"from {ATTRIBUTION}"),
        (sum(r.get("catalog") == "radget" for r in rows), "reviewed for radget (radget catalog promote)"),
    )
    return "; ".join(f"{n} {what}" for n, what in counts if n)


def source_of(link: object) -> str | None:
    """The radget source that could fetch a dataset, judged from its link (None when none applies)."""
    if not isinstance(link, str):
        return None
    for pattern, source in SOURCE_RULES:
        if pattern.search(link):
            return source
    return None


def items(cell: object) -> list[str]:
    """The comma-separated values of a catalog cell, stripped (none for an empty or missing cell)."""
    return [t.strip() for t in cell.split(",") if t.strip()] if isinstance(cell, str) else []


def _tokens(cell: object) -> set[str]:
    return {t.upper() for t in items(cell)}


def as_text(cell: str) -> str:
    """A cell for a file a person opens in a spreadsheet: one that would run as a formula gets a leading '."""
    return f"'{cell}" if FORMULA.match(cell) else cell


def as_written(cell: str) -> str:
    """The cell that as_text was given, from what it returned."""
    return cell[1:] if cell.startswith("'") and FORMULA.match(cell) else cell


def write_rows(
    path: Path, rows: Iterable[dict[str, Any]], columns: Sequence[str], spreadsheet: bool = False, delimiter: str = ","
) -> None:
    """Write rows as a CSV file in the given columns (UTF-8, LF line ends); other keys are left out.

    With spreadsheet, the file is one a person opens there: it starts with a UTF-8 byte-order mark, by which
    spreadsheets know it is UTF-8, and no cell runs as a formula (as_text; read it back with as_written). A tab
    delimiter writes a tab-separated file.
    """
    if spreadsheet:
        rows = [{c: as_text(v) if isinstance(v, str) else v for c, v in row.items()} for row in rows]
    buf = io.StringIO()
    writer = csv.DictWriter(
        buf, fieldnames=list(columns), delimiter=delimiter, lineterminator="\n", extrasaction="ignore"
    )
    writer.writeheader()
    writer.writerows(rows)
    provenance.write_bytes(path, buf.getvalue().encode("utf-8-sig" if spreadsheet else "utf-8"))


def _hits(text: str, keywords: list[str], andor: str) -> int:
    """How many keywords the text holds; 0 when it does not match (any keyword, or all with "and")."""
    hits = sum(k.lower() in text for k in keywords)
    return hits if hits == len(keywords) or (hits and andor != "and") else 0


def _verified(value: object) -> bool | None:
    try:
        f = float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None
    return None if f != f else bool(f)  # NaN: not reviewed


def search(
    datasets: dict[str, Dataset],
    keywords: list[str] | None = None,
    modality: str | None = None,
    region: str | None = None,
    source: str | None = None,
    verified: bool = False,
    andor: str = "or",
    limit: int | None = None,
) -> list[dict[str, Any]]:
    """Catalog rows and registered datasets matching every filter given.

    Args:
        datasets: the registry.
        keywords: words matched (case-insensitive) in names, titles, summaries and MeSH terms.
        modality: a modality (CT, MR/MRI, PT/PET, X-ray/CR/DX, US, NM, SM, SEG, RTSTRUCT).
        region: a body region (chest, brain, abdomen, pelvis, limbs, ...).
        source: only rows radget can fetch from this source (idc, tcia, synapse, direct, geo, ...).
        verified: only catalog rows their curators verified, and registered datasets.
        andor: "or" (any keyword) or "and" (all keywords).
        limit: at most this many rows.

    Returns:
        One dict per match: registered datasets first, then catalog rows; within each, rows that hold
        more of the keywords come first.
    """
    want_mod = MODALITY_ALIASES.get((modality or "").upper().replace(" ", ""), {(modality or "").upper()})
    by_catalog = {(name, pmid): d for d in datasets.values() for name, pmid in d.catalog}
    found: list[tuple[int, int, dict[str, Any]]] = []  # (0 registry or 1 catalog, minus the keywords held, row)
    for d in datasets.values():
        text = " ".join([d.dataset_id, d.title, d.summary, d.accession, " ".join(d.modalities)]).lower()
        hits = _hits(text, keywords or [], andor)
        if keywords and not hits:
            continue
        if modality and not (set(d.modalities) & want_mod):
            continue
        if region and region.lower() not in d.body_regions:
            continue
        if source and source != d.source and source not in {c.source for c in d.companions}:
            continue
        row: dict[str, Any] = {
            "name": d.title,
            "radget_dataset": d.dataset_id,
            "radget_source": d.source,
            "origin": "registry",
            "verified": None,
            "modalities": list(d.modalities),
            "body_regions": list(d.body_regions),
            "companions": [f"{c.source}:{c.accession}" for c in d.companions],
            "licence": d.licence,
            "dois": list(d.dois),
            "pubmed": list(d.papers),
        }
        found.append((0, -hits, row))
    df = load()
    for r in df.itertuples(index=False):
        ds = by_catalog.get((r.name, int(r.pmid)))
        rsrc = ds.source if ds else source_of(r.dataset_link)
        flag = _verified(r.verified)
        text = " ".join(str(x) for x in (r.name, r.paper_title, r.mesh_terms, r.additional_data) if isinstance(x, str))
        hits = _hits(text.lower(), keywords or [], andor)
        if keywords and not hits:
            continue
        if modality and not (_tokens(r.modalities) & want_mod):
            continue
        if region and region.upper() not in _tokens(r.body_regions):
            continue
        if source and rsrc != source:
            continue
        if verified and flag is not True:
            continue
        row = {
            "name": r.name,
            "radget_dataset": ds.dataset_id if ds else None,
            "radget_source": rsrc,
            "origin": "catalog",
            "verified": flag,
            "catalog": r.catalog,
            "modalities": sorted(_tokens(r.modalities)),
            "body_regions": sorted(t.lower() for t in _tokens(r.body_regions)),
            "num_patients": None if r.num_patients != r.num_patients else int(r.num_patients),
            "num_images": None if r.num_images != r.num_images else int(r.num_images),
            "paper_title": r.paper_title,
            "paper_year": int(r.paper_year),
            "paper_link": r.paper_link,
            "pubmed": [int(r.pmid)],
            "dataset_link": r.dataset_link if isinstance(r.dataset_link, str) else None,
        }
        found.append((1, -hits, row))
    out = [row for *_, row in sorted(found, key=lambda f: f[:2])]  # stable: ties keep their order
    return out[:limit] if limit else out
