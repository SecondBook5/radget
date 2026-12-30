"""The catalog of public radiology datasets behind `radget search`.

It is kept in three files of data/, which `radget catalog update` and `promote` change:

- radiology_db.csv: the Pachter Lab's radiology_dataset_db, unchanged
  (https://github.com/pachterlab/radiology_dataset_db, BSD 2-Clause, Copyright (c) 2026, Pachter
  Lab; see NOTICE). radiology_db.lock.json records its commit and sha256. Its `verified` column is
  the lab's manual review: 1 verified, 0 rejected, empty not reviewed.
- radiology_db_additions.csv: rows that a person reviewed and added with `radget catalog promote`.
- radiology_db_rejected.csv: the PubMed ids of papers a person rejected. Search never reads it,
  and `radget catalog mine` does not propose those papers again.
"""

from __future__ import annotations

import csv
import io
import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from functools import cache
from pathlib import Path
from typing import Any, NamedTuple

from radget import provenance
from radget.discovery.search_options import MODALITY_ALIASES, check_andor, modality_key
from radget.errors import RadgetError
from radget.registry import Dataset

# ----------------------------------------------------------------------
# Files, columns and vocabulary
# ----------------------------------------------------------------------


DATA = Path(__file__).resolve().parents[1] / "data"
CATALOG = DATA / "radiology_db.csv"
LOCK = DATA / "radiology_db.lock.json"
ADDITIONS = DATA / "radiology_db_additions.csv"
REJECTED = DATA / "radiology_db_rejected.csv"
# a cell that a spreadsheet runs as a formula, with any ' that as_text put in front of it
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
# The columns search reads. A new upstream file without one of them is refused.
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
# What upstream's pipeline may put in these columns (RadiologyDataset, radiology_dataset_db
# 865cb16).
VOCABULARY = {
    "modalities": {"CT", "MRI", "X-ray", "US", "PET"},
    "body_regions": {"brain", "chest", "abdomen", "pelvis", "limbs"},
    "additional_data": {"reports", "captions", "segmentation", "genomics", "histology", "VQA"},
}
SOURCE_RULES = (
    (re.compile(r"cancerimagingarchive\.net|10\.7937/|ncia\.nci\.nih\.gov", re.I), "tcia"),
    (re.compile(r"synapse\.org", re.I), "synapse"),
    (re.compile(r"ncbi\.nlm\.nih\.gov/geo", re.I), "geo"),
    (re.compile(r"zenodo\.org|10\.5281/zenodo", re.I), "zenodo"),
)


# ----------------------------------------------------------------------
# The catalog's files
# ----------------------------------------------------------------------


@cache
def load() -> Any:
    """The catalog as a DataFrame: upstream's rows, then radget's promoted rows.

    The `catalog` column says which of the two a row is.
    """
    import pandas as pd

    frame = pd.read_csv(CATALOG).assign(catalog="radiology_dataset_db")
    promoted = additions()
    if len(promoted):
        frame = pd.concat([frame, promoted.assign(catalog="radget")], ignore_index=True)
    return frame


def additions() -> Any:
    """The promoted rows (radiology_db_additions.csv) as a DataFrame; empty when there are none."""
    import pandas as pd

    return pd.read_csv(ADDITIONS) if ADDITIONS.exists() else pd.DataFrame(columns=list(COLUMNS))


def rejected() -> set[int]:
    """The PubMed ids of the papers a person rejected (verified 0 in `radget catalog promote`)."""
    if not REJECTED.exists():
        return set()
    with open(REJECTED, newline="", encoding="utf-8") as fh:
        return {int(row["pmid"]) for row in csv.DictReader(fh)}


def source_tree() -> Path | None:
    """The source checkout this package runs from, or None when it is installed.

    A checkout has pyproject.toml and NOTICE.
    """
    root = DATA.parents[2]  # <checkout>/src/radget/data
    return root if (root / "pyproject.toml").is_file() and (root / "NOTICE").is_file() else None


def require_source_tree(command: str) -> None:
    """Refuse `radget <command> --execute` in an installed copy of radget.

    The command changes radget's data files, which the next upgrade would replace.

    Args:
        command: the radget command that would write, such as "catalog update".

    Raises:
        RadgetError: this copy of radget is not a source checkout.
    """
    if source_tree() is None:
        raise RadgetError(
            f"radget {command} --execute changes files in radget's source (src/radget/data/), and "
            "this copy of radget is installed, not run from a clone: clone the repository, install "
            "it with pip install -e ., and run it there"
        )


def lock() -> dict[str, Any]:
    """What the lock records of the bundled upstream file: its commit, sha256 and size.

    The lock is data/radiology_db.lock.json. Empty when there is none yet (`radget catalog update
    --execute` writes it).
    """
    import json

    return dict(json.loads(LOCK.read_text(encoding="utf-8"))) if LOCK.exists() else {}


def credit(rows: list[dict[str, Any]]) -> str:
    """Where the search results come from, with a count for each origin."""
    counts = (
        (sum(row["origin"] == "registry" for row in rows), "registered"),
        (sum(row.get("catalog") == "radiology_dataset_db" for row in rows), f"from {ATTRIBUTION}"),
        (
            sum(row.get("catalog") == "radget" for row in rows),
            "reviewed for radget (radget catalog promote)",
        ),
    )
    return "; ".join(f"{count} {what}" for count, what in counts if count)


def source_of(link: object) -> str | None:
    """The radget source that could fetch a dataset, judged from its link, or None."""
    if not isinstance(link, str):
        return None
    for pattern, source in SOURCE_RULES:
        if pattern.search(link):
            return source
    return None


# ----------------------------------------------------------------------
# Cells and CSV files
# ----------------------------------------------------------------------


def items(cell: object) -> list[str]:
    """The comma-separated values of a catalog cell, stripped; none for an empty cell."""
    if not isinstance(cell, str):
        return []
    return [value.strip() for value in cell.split(",") if value.strip()]


def _upper_items(cell: object) -> set[str]:
    """The values of a cell, upper-cased."""
    return {value.upper() for value in items(cell)}


def as_text(cell: str) -> str:
    """A cell made safe for a spreadsheet: one that would run as a formula gets a leading '."""
    return f"'{cell}" if FORMULA.match(cell) else cell


def as_written(cell: str) -> str:
    """Undo as_text: the cell as it was before."""
    return cell[1:] if cell.startswith("'") and FORMULA.match(cell) else cell


def write_rows(
    path: Path,
    rows: Iterable[dict[str, Any]],
    columns: Sequence[str],
    spreadsheet: bool = False,
    delimiter: str = ",",
) -> None:
    """Write rows as a CSV file (UTF-8, LF line ends).

    Args:
        path: the file to write.
        rows: the rows, as dicts by column name; keys not in columns are left out.
        columns: the columns to write, in order.
        spreadsheet: whether a person will open the file in a spreadsheet. It then starts with a
            UTF-8 byte-order mark, so that the spreadsheet reads it as UTF-8, and no cell runs as
            a formula (as_text; read it back with as_written).
        delimiter: what separates the cells; a tab writes a tab-separated file.
    """
    if spreadsheet:
        rows = [_guarded(row) for row in rows]
    buffer = io.StringIO()
    writer = csv.DictWriter(
        buffer,
        fieldnames=list(columns),
        delimiter=delimiter,
        lineterminator="\n",
        extrasaction="ignore",
    )
    writer.writeheader()
    writer.writerows(rows)
    encoding = "utf-8-sig" if spreadsheet else "utf-8"
    provenance.write_bytes(path, buffer.getvalue().encode(encoding))


def _guarded(row: dict[str, Any]) -> dict[str, Any]:
    """A row with as_text applied to its text cells."""
    return {
        column: as_text(value) if isinstance(value, str) else value for column, value in row.items()
    }


def refuse_overwrite(*paths: Path) -> None:
    """Refuse to write over a file that exists.

    Args:
        paths: the files about to be written.

    Raises:
        RadgetError: one of them exists; the first such is named.
    """
    for path in paths:
        if path.exists():
            raise RadgetError(
                f"{path} exists; radget does not overwrite it: choose another review file name"
            )


# ----------------------------------------------------------------------
# Search
# ----------------------------------------------------------------------


def _count_keywords(text: str, keywords: list[str], andor: str) -> int:
    """How many keywords the text holds, or 0 when it does not match.

    It matches with any of them, or with andor "and" only with all of them.
    """
    held = sum(keyword.lower() in text for keyword in keywords)
    if andor == "and" and held != len(keywords):
        return 0
    return held


def _verified(value: object) -> bool | None:
    """The verified cell as a bool; None when the row is not reviewed."""
    try:
        number = float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None
    return None if number != number else bool(number)  # NaN: not reviewed


class Match(NamedTuple):
    """One search result, with the two numbers that order it."""

    group: int  # 0 for a registered dataset, 1 for a catalog row
    missed: int  # minus the number of keywords held, so that more of them sort first
    row: dict[str, Any]


@dataclass(frozen=True)
class _CatalogEntry:
    """A catalog row, with what radget adds to it.

    That is the registered dataset the row describes (by the registry's catalog entries) and the
    source radget could fetch it from.
    """

    row: Any  # a row of load(), as DataFrame.itertuples gives it
    dataset: Dataset | None  # the registered dataset it describes, if any
    radget_source: str | None  # the source radget could fetch it from
    verified: bool | None


@dataclass(frozen=True)
class _Wanted:
    """What one search asks of a row. A filter that is empty or None passes every row."""

    keywords: list[str]
    andor: str
    modality: str | None
    modalities: set[str]  # what `modality` stands for
    region: str | None
    source: str | None
    verified: bool

    def keywords_held(self, text: str) -> int | None:
        """How many keywords the text holds; None when it does not match them."""
        held = _count_keywords(text, self.keywords, self.andor)
        return None if self.keywords and not held else held

    def takes_dataset(self, ds: Dataset) -> bool:
        """Whether a registered dataset passes the filters. `verified` does not apply to it."""
        if self.modality and not (set(ds.modalities) & self.modalities):
            return False
        if self.region and self.region.lower() not in ds.body_regions:
            return False
        return (
            not self.source
            or self.source == ds.source
            or self.source in {companion.source for companion in ds.companions}
        )

    def takes_entry(self, entry: _CatalogEntry) -> bool:
        """Whether a catalog row passes the filters."""
        if self.modality and not (_upper_items(entry.row.modalities) & self.modalities):
            return False
        if self.region and self.region.upper() not in _upper_items(entry.row.body_regions):
            return False
        if self.source and entry.radget_source != self.source:
            return False
        return not self.verified or entry.verified is True


def _registry_row(ds: Dataset) -> dict[str, Any]:
    """The search result for a registered dataset."""
    return {
        "name": ds.title,
        "radget_dataset": ds.dataset_id,
        "radget_source": ds.source,
        "origin": "registry",
        "verified": None,
        "modalities": list(ds.modalities),
        "body_regions": list(ds.body_regions),
        "companions": [f"{companion.source}:{companion.accession}" for companion in ds.companions],
        "licence": ds.licence,
        "dois": list(ds.dois),
        "pubmed": list(ds.papers),
    }


def _whole(cell: Any) -> int | None:
    """A numeric catalog cell as a whole number; None when it is empty (NaN)."""
    return None if cell != cell else int(cell)


def _catalog_row(entry: _CatalogEntry) -> dict[str, Any]:
    """The search result for a catalog row."""
    row, ds = entry.row, entry.dataset
    return {
        "name": row.name,
        "radget_dataset": ds.dataset_id if ds else None,
        "radget_source": entry.radget_source,
        "origin": "catalog",
        "verified": entry.verified,
        "catalog": row.catalog,
        "modalities": sorted(_upper_items(row.modalities)),
        "body_regions": sorted(region.lower() for region in _upper_items(row.body_regions)),
        "num_patients": _whole(row.num_patients),
        "num_images": _whole(row.num_images),
        "paper_title": row.paper_title,
        "paper_year": int(row.paper_year),
        "paper_link": row.paper_link,
        "pubmed": [int(row.pmid)],
        "dataset_link": row.dataset_link if isinstance(row.dataset_link, str) else None,
    }


def _registry_matches(datasets: dict[str, Dataset], wanted: _Wanted) -> list[Match]:
    """The registered datasets that match, in registry order."""
    found: list[Match] = []
    for ds in datasets.values():
        text = " ".join(
            [ds.dataset_id, ds.title, ds.summary, ds.accession, " ".join(ds.modalities)]
        ).lower()
        if (held := wanted.keywords_held(text)) is not None and wanted.takes_dataset(ds):
            found.append(Match(0, -held, _registry_row(ds)))
    return found


def _catalog_matches(datasets: dict[str, Dataset], wanted: _Wanted) -> list[Match]:
    """The catalog rows that match, in the catalog's order."""
    by_catalog = {(name, pmid): ds for ds in datasets.values() for name, pmid in ds.catalog}
    found: list[Match] = []
    for row in load().itertuples(index=False):
        ds = by_catalog.get((row.name, int(row.pmid)))
        entry = _CatalogEntry(
            row=row,
            dataset=ds,
            radget_source=ds.source if ds else source_of(row.dataset_link),
            verified=_verified(row.verified),
        )
        text = " ".join(
            str(cell)
            for cell in (row.name, row.paper_title, row.mesh_terms, row.additional_data)
            if isinstance(cell, str)
        )
        if (held := wanted.keywords_held(text.lower())) is None:
            continue
        if wanted.takes_entry(entry):
            found.append(Match(1, -held, _catalog_row(entry)))
    return found


def search(
    datasets: dict[str, Dataset],
    keywords: list[str] | None = None,
    modality: str | None = None,
    region: str | None = None,
    source: str | None = None,
    verified: bool = False,
    andor: str = "or",
    limit: int | None = None,
    registered_only: bool = False,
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
        registered_only: leave the catalog's rows out.

    Returns:
        One dict per match: registered datasets first, then catalog rows; within each, rows that
        hold more of the keywords come first.
    """
    check_andor(andor)
    stands_for = MODALITY_ALIASES.get(modality_key(modality or ""), {(modality or "").upper()})
    wanted = _Wanted(
        keywords=keywords or [],
        andor=andor,
        modality=modality,
        modalities=stands_for,
        region=region,
        source=source,
        verified=verified,
    )
    found = _registry_matches(datasets, wanted)
    if not registered_only:
        found += _catalog_matches(datasets, wanted)
    # a stable sort: ties keep their order
    ordered = sorted(found, key=lambda match: (match.group, match.missed))
    rows = [match.row for match in ordered]
    return rows[:limit] if limit else rows
