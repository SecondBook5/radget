"""radget catalog mine: PubMed's dataset papers that the catalog lacks, for a person to review.

This is the PubMed half of radiology_dataset_db's pipeline (radget.curation.pubmed). The other
half asks a language model whether a paper creates a dataset, and for its name, sizes,
modalities, body regions, extra data and availability. Here the reviewer answers that, and those
columns stay empty. radget only proposes a dataset link, from the URLs, DOIs, Synapse ids and GEO
series that an abstract names. Nothing reaches the catalog until `radget catalog promote`.
"""

from __future__ import annotations

import os
import re
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from radget import provenance
from radget.curation import pubmed
from radget.discovery import catalog
from radget.errors import RadgetError
from radget.fetching import http
from radget.sources import geo

REVIEW_COLUMNS = ("radget_source", "candidate_links", "abstract")
URL = re.compile(r"(?:https?://|www\.)[^\s<>\"'()\[\]{}]+", re.I)
DOI = re.compile(r"\b10\.\d{4,9}/[^\s<>\"'()\[\]{}]+")
SYNAPSE = re.compile(r"\bsyn\d{6,}\b")
GEO_SERIES = re.compile(rf"\b{geo.SERIES}\b")
TRAILING = ".,;:!?"
Log = Callable[[str], None]


# ----------------------------------------------------------------------
# Links named in a paper
# ----------------------------------------------------------------------


def links(text: str, own_doi: str | None = None) -> list[str]:
    """The dataset links a text names: URLs, DOIs other than own_doi, Synapse ids and GEO series."""
    found = []
    for match in URL.finditer(text):
        url = match.group(0).rstrip(TRAILING)
        found.append(url if url.lower().startswith("http") else f"https://{url}")
    for match in DOI.finditer(text):
        doi = match.group(0).rstrip(TRAILING)
        if (own_doi and doi.lower() == own_doi.lower()) or any(doi in url for url in found):
            continue
        found.append(f"https://doi.org/{doi}")
    found += [
        f"https://www.synapse.org/Synapse:{match.group(0)}" for match in SYNAPSE.finditer(text)
    ]
    found += [f"{geo.ACC}?acc={match.group(0)}" for match in GEO_SERIES.finditer(text)]
    return list(dict.fromkeys(found))


# ----------------------------------------------------------------------
# Review rows
# ----------------------------------------------------------------------


def _review_row(
    record: dict[str, Any], *, citation_count: int | None, query: str, now: str
) -> dict[str, str]:
    """A row to review: the PubMed half of a catalog row, a dataset link and the abstract."""
    found = links(f"{record['title']} {record['abstract']}", record["doi"])
    fetchable = [url for url in found if catalog.source_of(url)]
    link = (fetchable or found or [""])[0]
    row = dict.fromkeys(catalog.COLUMNS, "")
    row |= pubmed.catalog_row(record, citation_count, query)
    row |= {"dataset_link": link, "date_added": now}
    return row | {
        "radget_source": catalog.source_of(link) or "",
        "candidate_links": ";".join(found),
        "abstract": record["abstract"],
    }


def _ask_link(url: str) -> str:
    """TRUE or FALSE for a link that radget may ask.

    Empty for one that it may not: not http(s), or not on a public host.
    """
    if not http.public(url):
        return ""
    return "TRUE" if pubmed.link_works(url) else "FALSE"


def _check_links(rows: list[dict[str, str]], workers: int, log: Log) -> None:
    """Fill link_works for the rows that propose a dataset link."""
    proposed = [row for row in rows if row["dataset_link"]]
    log(f"checking {len(proposed)} dataset links")
    with ThreadPoolExecutor(max(1, workers)) as pool:
        answers = pool.map(lambda row: _ask_link(row["dataset_link"]), proposed)
        for row, answer in zip(proposed, answers, strict=True):
            row["link_works"] = answer


# ----------------------------------------------------------------------
# radget catalog mine
# ----------------------------------------------------------------------


def _new_review_paths(review: Path) -> tuple[Path, Path]:
    """The review file and its provenance record, neither of which may exist yet."""
    review = Path(review)
    record_path = review.with_suffix(".json")
    if review.suffix.lower() != ".csv":
        raise RadgetError(f"{review}: the review file is a CSV file; name it <something>.csv")
    catalog.refuse_overwrite(review, record_path)
    return review, record_path


def _check_numbers(
    *, min_citations: int, grace_years: int, limit: int | None, workers: int
) -> None:
    """Refuse a count that is too small."""
    for name, value, least in (
        ("min_citations", min_citations, 0),
        ("grace_years", grace_years, 0),
    ):
        if value < least:
            raise RadgetError(f"{name} must be {least} or more, not {value}")
    if workers < 1 or (limit is not None and limit < 1):
        raise RadgetError(f"workers and limit must be 1 or more, not {workers} and {limit}")


@dataclass(frozen=True)
class _Candidates:
    """The review rows, and how many of PubMed's papers were left out for each reason."""

    rows: list[dict[str, str]]
    in_catalog: int
    rejected_before: int
    below_citations: int
    same_title_in_catalog: int
    no_title_or_abstract: int
    now: str  # when the rows were made


def _candidates(
    pmids: list[str], *, query: str, min_citations: int, grace_years: int, log: Log
) -> _Candidates:
    """The cited papers among pmids that the catalog lacks, as review rows, most cited first."""
    frame = catalog.load()
    known = {str(pmid) for pmid in frame["pmid"]}
    rejected = {str(pmid) for pmid in catalog.rejected()}
    in_catalog = [pmid for pmid in pmids if pmid in known]
    new = [pmid for pmid in pmids if pmid not in known and pmid not in rejected]
    rejected_before = len(pmids) - len(in_catalog) - len(new)
    log(f"{len(in_catalog)} are in the catalog already, {rejected_before} were rejected before")
    cited = pubmed.citations(new)
    now = provenance.utc_now()
    kept = pubmed.keep_cited(new, cited, min_citations, grace_years, int(now[:4]))
    log(
        f"{len(new) - len(kept)} have fewer than {min_citations} citations and are older than the "
        "grace period"
    )
    # Titles are compared ignoring case (upstream compares them exactly).
    titles = {str(title).casefold() for title in frame["paper_title"]}
    fetched = pubmed.fetch(kept)
    fresh = [record for record in fetched if record["title"].casefold() not in titles]
    # As upstream, a paper without a title or an abstract is not proposed.
    records = [record for record in fresh if record["title"] and record["abstract"]]
    rows = []
    for record in records:
        citation_count, _ = cited.get(str(record["pmid"]), pubmed.NOT_CITED)
        rows.append(_review_row(record, citation_count=citation_count, query=query, now=now))
    rows.sort(key=lambda row: (-int(row["paper_citation_count"] or -1), row["pmid"]))
    return _Candidates(
        rows,
        in_catalog=len(in_catalog),
        rejected_before=rejected_before,
        below_citations=len(new) - len(kept),
        same_title_in_catalog=len(fetched) - len(fresh),
        no_title_or_abstract=len(fresh) - len(records),
        now=now,
    )


def _counts(found: _Candidates) -> dict[str, int]:
    """The counts that the run's record holds."""
    rows = found.rows
    return {
        "in_catalog": found.in_catalog,
        "rejected_before": found.rejected_before,
        "below_citations": found.below_citations,
        "same_title_in_catalog": found.same_title_in_catalog,
        "no_title_or_abstract": found.no_title_or_abstract,
        "candidates": len(rows),
        "with_link": sum(1 for row in rows if row["dataset_link"]),
        "links_working": sum(1 for row in rows if row["link_works"] == "TRUE"),
        "links_not_working": sum(1 for row in rows if row["link_works"] == "FALSE"),
    }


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
    """Search PubMed and write the cited papers that the catalog lacks to a new review file.

    The file has the catalog's columns, then REVIEW_COLUMNS. It is UTF-8 with a byte-order mark,
    without which spreadsheets read it as another encoding. A provenance record (query, counts,
    versions) is written next to it. Papers a reviewer rejected before are not proposed again.

    Args:
        review: the review file to write (.csv); neither it nor its record may exist.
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

    Raises:
        RadgetError: a count is too small, a date or the file name is not usable, or a file exists.
        SourceError: PubMed or iCite did not answer as expected.
    """
    _check_numbers(
        min_citations=min_citations, grace_years=grace_years, limit=limit, workers=workers
    )
    review, record_path = _new_review_paths(review)
    query = " ".join((query or pubmed.QUERY).split())
    mindate, maxdate = pubmed.date_range(mindate, maxdate)
    count, pmids = pubmed.search(query, mindate, maxdate, limit)
    log(f"PubMed: {count} papers match the query; {len(pmids)} returned")
    found = _candidates(
        pmids, query=query, min_citations=min_citations, grace_years=grace_years, log=log
    )
    rows = found.rows
    if check_links:
        _check_links(rows, workers, log)
    catalog.write_rows(review, rows, (*catalog.COLUMNS, *REVIEW_COLUMNS), spreadsheet=True)
    result = {
        "review": str(review),
        "provenance": str(record_path),
        "query": query,
        "mindate": mindate,
        "maxdate": maxdate,
        "matched": count,
        "returned": len(pmids),
        **_counts(found),
        "min_citations": min_citations,
        "grace_years": grace_years,
        "ncbi_api_key": bool(os.environ.get(pubmed.KEY_VAR)),
        "catalog_commit": catalog.lock().get("commit"),
        "radget": provenance.radget_version(),
        "repo_commit": provenance.repo_commit(),
        "created_utc": found.now,
    }
    provenance.write_json(record_path, result)
    log(
        f"{len(rows)} candidates written to {review}: fill in the empty columns, set verified, "
        "then promote"
    )
    return result
