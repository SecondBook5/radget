"""radget catalog mine: dataset papers in PubMed that the catalog lacks, written to a file for a person to review.

The PubMed half of radiology_dataset_db's pipeline (radget.pubmed): the same query, the same citation filter
(at least 25 citations, unless the paper is from this year or last), the same PubMed fields, the same refusal of
papers without a title or an abstract, and a check of the dataset link. What the upstream pipeline asks a
language model, reading only the title and abstract, is left to the reviewer: whether the paper creates a
dataset, the dataset's name, sizes, modalities, body regions and extra data, and whether it is public. Those
columns stay empty. radget proposes a dataset link instead: the URLs, DOIs, Synapse ids and GEO series an
abstract names, the first one radget can fetch from ahead of the rest.

The review file has the catalog's columns, then radget_source (of the proposed link), candidate_links and
abstract, in UTF-8 with a byte-order mark (without one, spreadsheets read it in another encoding); a provenance
record (query, counts, versions) is written next to it. Nothing reaches the catalog until `radget catalog
promote`. Papers a reviewer rejected before (data/radiology_db_rejected.csv) are not proposed again.
"""

from __future__ import annotations

import os
import re
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

from radget import catalog, http, provenance, pubmed
from radget.errors import RadgetError
from radget.sources import geo

REVIEW_COLUMNS = ("radget_source", "candidate_links", "abstract")
URL = re.compile(r"(?:https?://|www\.)[^\s<>\"'()\[\]{}]+", re.I)
DOI = re.compile(r"\b10\.\d{4,9}/[^\s<>\"'()\[\]{}]+")
SYNAPSE = re.compile(r"\bsyn\d{6,}\b")
GEO_SERIES = re.compile(rf"\b{geo.SERIES}\b")
TRAILING = ".,;:!?"
Log = Callable[[str], None]


def links(text: str, own_doi: str | None = None) -> list[str]:
    """The dataset links a text names: URLs, DOIs (other than the paper's own), Synapse ids and GEO series."""
    found = []
    for m in URL.finditer(text):
        url = m.group(0).rstrip(TRAILING)
        found.append(url if url.lower().startswith("http") else f"https://{url}")
    for m in DOI.finditer(text):
        doi = m.group(0).rstrip(TRAILING)
        if (own_doi and doi.lower() == own_doi.lower()) or any(doi in u for u in found):
            continue
        found.append(f"https://doi.org/{doi}")
    found += [f"https://www.synapse.org/Synapse:{m.group(0)}" for m in SYNAPSE.finditer(text)]
    found += [f"{geo.ACC}?acc={m.group(0)}" for m in GEO_SERIES.finditer(text)]
    return list(dict.fromkeys(found))


def _row(record: dict[str, Any], count: int | None, query: str, now: str) -> dict[str, str]:
    found = links(f"{record['title']} {record['abstract']}", record["doi"])
    fetchable = [u for u in found if catalog.source_of(u)]
    link = (fetchable or found or [""])[0]
    row = dict.fromkeys(catalog.COLUMNS, "")
    row |= pubmed.catalog_row(record, count, query)
    row |= {"dataset_link": link, "date_added": now}
    return row | {
        "radget_source": catalog.source_of(link) or "",
        "candidate_links": ";".join(found),
        "abstract": record["abstract"],
    }


def _ask(url: str) -> str:
    """TRUE or FALSE for a link radget may ask; empty for one it may not (not http(s), or not to a public host)."""
    if not http.public(url):
        return ""
    return "TRUE" if pubmed.link_works(url) else "FALSE"


def _check_links(rows: list[dict[str, str]], workers: int, log: Log) -> None:
    todo = [r for r in rows if r["dataset_link"]]
    log(f"checking {len(todo)} dataset links")
    with ThreadPoolExecutor(max(1, workers)) as pool:
        for r, answer in zip(todo, pool.map(lambda r: _ask(r["dataset_link"]), todo), strict=True):
            r["link_works"] = answer


def mine(
    review: Path,
    *,
    query: str | None = None,
    mindate: str | None = None,
    maxdate: str | None = None,
    min_citations: int = 25,
    grace_years: int = 1,
    limit: int | None = None,
    check_links: bool = True,
    workers: int = 8,
    log: Log = print,
) -> dict[str, Any]:
    """Search PubMed, keep the cited papers the catalog lacks, and write them to a new review file.

    Args:
        review: the review file to write (.csv); it, and the provenance record next to it, must not exist.
        query: a PubMed query (default: the one radiology_dataset_db built the catalog with).
        mindate: earliest publication date, YYYY, YYYY/MM or YYYY/MM/DD.
        maxdate: latest publication date (default with mindate: today).
        min_citations: papers older than the grace period need at least this many citations (iCite).
        grace_years: papers from this many years back, and this year, need none.
        limit: only the first N papers PubMed returns (a pilot).
        check_links: ask each proposed dataset link whether it answers.
        workers: links checked in parallel.
        log: progress lines.

    Returns:
        The run's counts and provenance (also written next to the review file).
    """
    for name, value, least in (("min_citations", min_citations, 0), ("grace_years", grace_years, 0)):
        if value < least:
            raise RadgetError(f"{name} must be {least} or more, not {value}")
    if workers < 1 or (limit is not None and limit < 1):
        raise RadgetError(f"workers and limit must be 1 or more, not {workers} and {limit}")
    review = Path(review)
    record_path = review.with_suffix(".json")
    if review.suffix.lower() != ".csv":
        raise RadgetError(f"{review}: the review file is a CSV file; name it <something>.csv")
    for path in (review, record_path):
        if path.exists():
            raise RadgetError(f"{path} exists; radget does not overwrite it: choose another review file name")
    query = " ".join((query or pubmed.QUERY).split())
    mindate, maxdate = pubmed.date_range(mindate, maxdate)
    count, pmids = pubmed.search(query, mindate, maxdate, limit)
    log(f"PubMed: {count} papers match the query; {len(pmids)} returned")
    df = catalog.load()
    known, rejected = {str(p) for p in df["pmid"]}, {str(p) for p in catalog.rejected()}
    in_catalog = [p for p in pmids if p in known]
    new = [p for p in pmids if p not in known and p not in rejected]
    log(f"{len(in_catalog)} are in the catalog already, {len(pmids) - len(in_catalog) - len(new)} were rejected before")
    cited = pubmed.citations(new)
    now = provenance.utc_now()
    kept = pubmed.keep_cited(new, cited, min_citations, grace_years, int(now[:4]))
    log(f"{len(new) - len(kept)} have fewer than {min_citations} citations and are older than the grace period")
    titles = {str(t).casefold() for t in df["paper_title"]}  # upstream compared titles exactly; case is ignored here
    fetched = pubmed.fetch(kept)
    fresh = [r for r in fetched if r["title"].casefold() not in titles]
    records = [r for r in fresh if r["title"] and r["abstract"]]  # upstream skipped these before its first step
    rows = [_row(r, cited.get(str(r["pmid"]), (None, None))[0], query, now) for r in records]
    rows.sort(key=lambda r: (-int(r["paper_citation_count"] or -1), r["pmid"]))
    if check_links:
        _check_links(rows, workers, log)
    catalog.write_rows(review, rows, (*catalog.COLUMNS, *REVIEW_COLUMNS), bom=True)  # for spreadsheets
    result = {
        "review": str(review),
        "provenance": str(record_path),
        "query": query,
        "mindate": mindate,
        "maxdate": maxdate,
        "matched": count,
        "returned": len(pmids),
        "in_catalog": len(in_catalog),
        "rejected_before": len(pmids) - len(in_catalog) - len(new),
        "below_citations": len(new) - len(kept),
        "same_title_in_catalog": len(fetched) - len(fresh),
        "no_title_or_abstract": len(fresh) - len(records),
        "candidates": len(rows),
        "with_link": sum(1 for r in rows if r["dataset_link"]),
        "links_working": sum(1 for r in rows if r["link_works"] == "TRUE"),
        "links_not_working": sum(1 for r in rows if r["link_works"] == "FALSE"),
        "min_citations": min_citations,
        "grace_years": grace_years,
        "ncbi_api_key": bool(os.environ.get(pubmed.KEY_VAR)),
        "catalog_commit": catalog.lock().get("commit"),
        "radget": provenance.radget_version(),
        "repo_commit": provenance.repo_commit(),
        "created_utc": now,
    }
    provenance.write_json(record_path, result)
    log(f"{len(rows)} candidates written to {review}: fill in the empty columns, set verified, then promote")
    return result
