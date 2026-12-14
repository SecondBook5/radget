"""The PubMed half of radiology_dataset_db: search, records, citation counts and link checks.

Adapted from https://github.com/pachterlab/radiology_dataset_db (commit 865cb16):
PUBMED_QUERY_RADIOLOGY of radiology_dataset_db/config.py; search_pubmed, fetch_pubmed_details,
fetch_pubmed_citation_counts, _extract_title, _extract_abstract, _extract_link, _extract_year,
_extract_authors, _extract_journal, _extract_mesh_terms, _extract_pmid, match_pubmed_query,
add_column_to_isolate_mesh_terms_from_pubmed_matches and check_url of
radiology_dataset_db/pubmed_utils.py; the citation filter and the assembly of a catalog row of
scripts/build_db.py and radiology_dataset_db/extract_radiology_dataset_information_llm.py. Under
this licence:

    BSD 2-Clause License

    Copyright (c) 2026, Pachter Lab

    Redistribution and use in source and binary forms, with or without modification, are permitted
    provided that the following conditions are met:

    1. Redistributions of source code must retain the above copyright notice, this list of
       conditions and the following disclaimer.

    2. Redistributions in binary form must reproduce the above copyright notice, this list of
       conditions and the following disclaimer in the documentation and/or other materials provided
       with the distribution.

    THIS SOFTWARE IS PROVIDED BY THE COPYRIGHT HOLDERS AND CONTRIBUTORS "AS IS" AND ANY EXPRESS OR
    IMPLIED WARRANTIES, INCLUDING, BUT NOT LIMITED TO, THE IMPLIED WARRANTIES OF MERCHANTABILITY AND
    FITNESS FOR A PARTICULAR PURPOSE ARE DISCLAIMED. IN NO EVENT SHALL THE COPYRIGHT HOLDER OR
    CONTRIBUTORS BE LIABLE FOR ANY DIRECT, INDIRECT, INCIDENTAL, SPECIAL, EXEMPLARY, OR
    CONSEQUENTIAL DAMAGES (INCLUDING, BUT NOT LIMITED TO, PROCUREMENT OF SUBSTITUTE GOODS OR
    SERVICES; LOSS OF USE, DATA, OR PROFITS; OR BUSINESS INTERRUPTION) HOWEVER CAUSED AND ON ANY
    THEORY OF LIABILITY, WHETHER IN CONTRACT, STRICT LIABILITY, OR TORT (INCLUDING NEGLIGENCE OR
    OTHERWISE) ARISING IN ANY WAY OUT OF THE USE OF THIS SOFTWARE, EVEN IF ADVISED OF THE
    POSSIBILITY OF SUCH DAMAGE.

Changes from the original. The query, the record fields, the query matcher, the citation filter and
the link check behave as there.

- E-utilities and iCite are called through radget's HTTP client instead of Biopython and requests,
  and records are read from efetch's XML with the standard library, keeping nested markup (<i>,
  <sub>, MathML) as Biopython's Entrez parser keeps it.
- Every E-utilities request names radget as the tool and sends no e-mail address (ENTREZ_EMAIL is
  not used). At most three requests a second reach NCBI, ten with an NCBI_API_KEY, which is read
  from the environment and never stored or logged.
- A search matching more than 10,000 papers stops with a message instead of a ValueError.
- A failed iCite request stops the run instead of counting every paper of the batch as uncited, and
  a paper iCite does not know has no citation count (empty, not 0).
- The year is always read, so a grace period of 0 still applies the citation filter (upstream keeps
  every paper then).
- Link checks follow the same rule (HEAD, then GET, any status below 400) with a 30-second timeout
  instead of 120, and ask only hosts whose addresses are all public, redirects included.
- Full text (try_to_get_full_text) and the language-model steps are not ported.
"""

from __future__ import annotations

import os
import re
import threading
import time
import xml.etree.ElementTree as ET
from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from typing import Any, NamedTuple

from radget.errors import RadgetError, SourceError
from radget.fetching import http

EUTILS = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils"
ICITE = "https://icite.od.nih.gov/api/pubs"
TOOL = "radget"
KEY_VAR = "NCBI_API_KEY"
MAX_SEARCH = 10_000  # esearch returns at most this many PubMed ids
FETCH_BATCH = 200
ICITE_BATCH = 100

# ----------------------------------------------------------------------
# The query
# ----------------------------------------------------------------------


QUERY = (  # PUBMED_QUERY_RADIOLOGY of radiology_dataset_db, its whitespace normalised
    '("Database Management Systems"[MeSH] OR dataset[ti] OR database[ti] OR "data '
    'collection"[ti] OR "information repository"[ti] OR benchmark[ti] OR "challenge data"[ti] OR '
    '"data commons"[ti] OR "data repository"[ti] OR "data sharing"[ti]) AND ("Radiology"[MeSH] '
    'OR "Radiography"[MeSH] OR "Radiology Information Systems"[MeSH] OR radiology[tiab] OR '
    'radiograph[tiab] OR radiographs[tiab] OR "Diagnostic Imaging"[tiab] OR "Medical '
    'Image"[tiab] OR "Medical Imaging"[tiab] OR "Biomedical Image"[tiab] OR "Biomedical '
    'Imaging"[tiab] OR XR[tiab] OR CT[tiab] OR MRI[tiab] OR PET[tiab] OR SPECT[tiab] OR '
    '"X-ray"[tiab] OR "Computed Tomography"[tiab] OR "Magnetic Resonance"[tiab] OR '
    'Ultrasound[tiab] OR "Positron Emission Tomography"[tiab] OR "Single Photon Emission '
    'Computed Tomography"[tiab]) NOT (("Nuclear Magnetic Resonance"[tiab] OR NMR[tiab]) OR '
    '("X-ray crystallography"[tiab] OR crystallograph*[tiab] OR diffraction[tiab]) OR '
    "(mice[tiab] or mouse[tiab]))"
)
FIELD = re.compile(r"^(?P<term>.+?)\[(?P<field>MeSH|ti|tiab)\]$")
YEAR = re.compile(r"\b(19|20)\d{2}\b")
DATE = re.compile(r"^\d{4}(/\d{2}(/\d{2})?)?$")

_lock = threading.Lock()
_last = 0.0  # when the last request to NCBI was sent


# ----------------------------------------------------------------------
# E-utilities and iCite
# ----------------------------------------------------------------------


def _pace() -> None:
    """Wait until NCBI's limit allows another request: 3 a second, 10 with an API key."""
    global _last
    with _lock:
        interval = 0.11 if os.environ.get(KEY_VAR) else 0.34
        wait = interval - (time.monotonic() - _last)
        if wait > 0:
            time.sleep(wait)
        _last = time.monotonic()


def _params(extra: dict[str, str]) -> dict[str, str]:
    """The parameters of an E-utilities request, with NCBI_API_KEY when it is set."""
    params = {"db": "pubmed", "tool": TOOL, **extra}
    key = os.environ.get(KEY_VAR)
    if key:
        params["api_key"] = key
    return params


def date_range(
    mindate: str | None = None, maxdate: str | None = None
) -> tuple[str | None, str | None]:
    """The two publication dates a search sends, as E-utilities needs both or neither.

    With only one given, the other is 1800 or today.
    """
    for date in (mindate, maxdate):
        if date and not DATE.match(date):
            raise RadgetError(
                f"{date!r} is not a date PubMed reads: use YYYY, YYYY/MM or YYYY/MM/DD"
            )
    if not (mindate or maxdate):
        return None, None
    return mindate or "1800", maxdate or time.strftime("%Y/%m/%d", time.gmtime())


def search(
    query: str = QUERY,
    mindate: str | None = None,
    maxdate: str | None = None,
    limit: int | None = None,
) -> tuple[int, list[str]]:
    """PubMed ids matching a query (esearch).

    Args:
        query: a PubMed query.
        mindate: earliest publication date, when given.
        maxdate: latest publication date, when given.
        limit: at most this many ids.

    Returns:
        How many papers match, and their ids.

    Raises:
        RadgetError: a date PubMed does not read, a limit below 1, or more than 10,000 papers match
            and no limit was given.
        SourceError: PubMed did not search.
    """
    if limit is not None and limit < 1:
        raise RadgetError(f"the limit must be 1 or more, not {limit}")
    mindate, maxdate = date_range(mindate, maxdate)
    retmax = MAX_SEARCH if limit is None else min(limit, MAX_SEARCH)
    params = {"term": " ".join(query.split()), "retmode": "json", "retmax": str(retmax)}
    if mindate and maxdate:
        params |= {"datetype": "pdat", "mindate": mindate, "maxdate": maxdate}
    _pace()
    answer = http.get_json(f"{EUTILS}/esearch.fcgi", _params(params))
    result = answer.get("esearchresult") if isinstance(answer, dict) else None
    if not isinstance(result, dict) or "count" not in result:
        error = result.get("ERROR") if isinstance(result, dict) else None
        raise SourceError(f"PubMed did not search: {error or 'unexpected answer'}")
    count = int(result["count"])
    if count > MAX_SEARCH and limit is None:
        raise RadgetError(
            f"{count} papers match, and PubMed returns at most {MAX_SEARCH}: narrow the search "
            "with --mindate/--maxdate, or pass --limit"
        )
    return count, [str(pmid) for pmid in result.get("idlist", [])][:limit]


class Citation(NamedTuple):
    """What NIH iCite has for one paper."""

    times_cited: int | None
    year: int | None


NOT_CITED = Citation(None, None)  # a paper iCite does not know


def citations(pmids: list[str]) -> dict[str, Citation]:
    """The citation count and publication year of each PubMed id, from NIH iCite.

    A paper iCite does not know is left out.
    """
    known: dict[str, Citation] = {}
    for i in range(0, len(pmids), ICITE_BATCH):
        batch = pmids[i : i + ICITE_BATCH]
        answer = http.get_json(
            ICITE, {"pmids": ",".join(batch), "fl": "pmid,year,citation_count"}, timeout=60
        )
        if not isinstance(answer, dict) or not isinstance(answer.get("data"), list):
            raise SourceError("iCite answered without a data list")
        for paper in answer["data"]:
            if isinstance(paper, dict) and paper.get("pmid") is not None:
                citation = Citation(paper.get("citation_count"), paper.get("year"))
                known[str(paper["pmid"])] = citation
    return known


def keep_cited(
    pmids: list[str],
    found: Mapping[str, tuple[int | None, int | None]],
    min_citations: int,
    grace_years: int,
    this_year: int,
) -> list[str]:
    """The papers that pass the citation filter.

    A paper passes when it is cited at least min_citations times, is recent, or has no known year.
    """
    if min_citations <= 0:
        return list(pmids)
    since = this_year - grace_years
    kept = []
    for pmid in pmids:
        count, year = found.get(pmid, NOT_CITED)
        if year is None or year >= since or (count or 0) >= min_citations:
            kept.append(pmid)
    return kept


def fetch(pmids: list[str]) -> list[dict[str, Any]]:
    """PubMed records (efetch XML) of the given ids, read into dicts."""
    found = []
    for i in range(0, len(pmids), FETCH_BATCH):
        batch = ",".join(pmids[i : i + FETCH_BATCH])
        _pace()
        xml = http.get_text(
            f"{EUTILS}/efetch.fcgi", params=_params({"id": batch, "retmode": "xml"})
        )
        found += records(xml)
    return found


# ----------------------------------------------------------------------
# PubMed records
# ----------------------------------------------------------------------


def _markup_text(element: ET.Element | None, namespaces: frozenset[str] = frozenset()) -> str:
    """An element's text with its nested elements kept as markup, as Biopython's Entrez parser does.

    A nested element is written as <name attributes>text</name>, without its namespace prefix. The
    outermost element of a namespace (MathML's <math>) carries xmlns="<namespace>" instead of its
    attributes, and a namespaced attribute is named "<namespace> <name>", as Biopython 1.87 writes
    them.
    """
    if element is None:
        return ""
    pieces = [element.text or ""]
    for child in element:
        pieces.append(_markup(child, namespaces))
        pieces.append(child.tail or "")
    return "".join(pieces)


def _markup(element: ET.Element, namespaces: frozenset[str]) -> str:
    """One nested element written back as markup; namespaces are those declared around it."""
    uri, name = "", element.tag
    if element.tag.startswith("{"):
        uri, _, name = element.tag[1:].rpartition("}")
    attributes = {"xmlns": uri} if uri and uri not in namespaces else element.attrib
    inner = _markup_text(element, namespaces | {uri} if uri else namespaces)
    written = "".join(
        f' {k[1:].replace("}", " ") if k.startswith("{") else k}="{v}"'
        for k, v in attributes.items()
    )
    return f"<{name}{written}>{inner}</{name}>"


def _year(article: ET.Element) -> int | None:
    """The publication year of a PubmedArticle; None when it names none."""
    date = "MedlineCitation/Article/Journal/JournalIssue/PubDate"
    for path in (f"{date}/Year", f"{date}/MedlineDate", "MedlineCitation/Article/ArticleDate/Year"):
        match = YEAR.search(article.findtext(path) or "")
        if match:
            return int(match.group(0))
    return None


def _authors(article: ET.Element) -> list[str]:
    """A PubmedArticle's authors, as surname and initials or a collective name."""
    authors = []
    for author in article.findall("MedlineCitation/Article/AuthorList/Author"):
        collective = author.findtext("CollectiveName")
        last = author.findtext("LastName")
        initials = author.findtext("Initials")
        fore = author.findtext("ForeName")
        if collective:
            authors.append(_markup_text(author.find("CollectiveName")))
        elif last and initials:
            authors.append(f"{last} {initials}")
        elif fore and last:
            authors.append(f"{fore} {last}")
        elif last:
            authors.append(last)
    return authors


def records(xml: str) -> list[dict[str, Any]]:
    """The fields radget reads from each PubmedArticle of an efetch answer."""
    try:
        root = ET.fromstring(xml)
    except ET.ParseError as e:
        raise SourceError(f"PubMed answered with XML that cannot be read: {e}") from e
    return [_record(article) for article in root.iter("PubmedArticle")]


def _record(article: ET.Element) -> dict[str, Any]:
    """The fields of one PubmedArticle."""
    dois = [
        _markup_text(doi)
        for doi in article.findall("PubmedData/ArticleIdList/ArticleId[@IdType='doi']")
    ]
    pmid = article.findtext("MedlineCitation/PMID") or article.findtext(
        "PubmedData/ArticleIdList/ArticleId[@IdType='pubmed']"
    )
    abstract = article.findall("MedlineCitation/Article/Abstract/AbstractText")
    mesh = article.findall("MedlineCitation/MeshHeadingList/MeshHeading/DescriptorName")
    return {
        "pmid": pmid or None,
        "title": _markup_text(article.find("MedlineCitation/Article/ArticleTitle")),
        "abstract": " ".join(_markup_text(part) for part in abstract),
        "doi": dois[-1] if dois else None,
        "year": _year(article),
        "authors": _authors(article),
        "journal": article.findtext("MedlineCitation/Article/Journal/Title") or None,
        "mesh_terms": [_markup_text(descriptor) for descriptor in mesh],
    }


# ----------------------------------------------------------------------
# The query matcher
# ----------------------------------------------------------------------


def _top_level(expr: str) -> Iterator[int]:
    """The positions in expr that are outside quotes and parentheses.

    Raises ValueError when the quotes or parentheses are unbalanced.
    """
    depth, quoted = 0, False
    for i, character in enumerate(expr):
        if character == '"':
            quoted = not quoted
        elif not quoted:
            if character == "(":
                depth += 1
            elif character == ")":
                depth -= 1
                if depth < 0:
                    raise ValueError("Unbalanced parentheses in query.")
            elif depth == 0:
                yield i
    if depth != 0:
        raise ValueError("Unbalanced parentheses in query.")
    if quoted:
        raise ValueError("Unbalanced double quotes in query.")


def _split(expr: str, operator: str) -> list[str]:
    """The parts of expr joined by a top-level operator (outside quotes and parentheses)."""
    parts, start, separator = [], 0, f" {operator} "
    for i in _top_level(expr):
        if i >= start and expr.startswith(separator, i):
            if not (part := expr[start:i].strip()):
                raise ValueError(f"Empty section around top-level {operator}.")
            parts.append(part)
            start = i + len(separator)
    if not (tail := expr[start:].strip()):
        raise ValueError(f"Empty trailing section after top-level {operator}.")
    return [*parts, tail]


def _positive(expr: str) -> str:
    """The query without its last top-level NOT clause."""
    last = None
    for i in _top_level(expr):
        if expr.startswith(" NOT ", i):
            last = i
    if last is None:
        return expr.strip()
    positive, clause = expr[:last].strip(), expr[last + len(" NOT ") :].strip()
    if not positive:
        raise ValueError("Query cannot start with a top-level NOT clause.")
    if not clause:
        raise ValueError("Trailing top-level NOT clause is empty.")
    if not (clause.startswith("(") and clause.endswith(")")):
        raise ValueError("Trailing top-level NOT clause must be parenthesized.")
    return positive


@dataclass(frozen=True)
class _Paper:
    """The parts of a paper that a query is matched against, casefolded."""

    title: str
    abstract: str
    title_words: set[str]
    abstract_words: set[str]
    mesh: set[str]

    def holds(self, term: str) -> bool:
        """Whether the paper matches one term of an OR block; ValueError for a bad term."""
        if len(term.split()) > 1 and "'" not in term and '"' not in term:
            raise ValueError(f"Term '{term}' has multiple words and does not contain quotes.")
        match = FIELD.match(term)
        if not match:
            raise ValueError(
                f"Invalid term '{term}'. Each term must end with [MeSH], [ti], or [tiab]."
            )
        text = match.group("term").strip()
        phrase = len(text) >= 2 and text[0] == '"' and text[-1] == '"'
        needle = (text[1:-1] if phrase else text).strip().casefold()
        if not needle:
            raise ValueError(f"Empty term before field suffix in '{term}'.")
        field = match.group("field")
        if field == "MeSH":
            return needle in self.mesh
        if phrase:
            return needle in self.title or (field == "tiab" and needle in self.abstract)
        return needle in self.title_words or (field == "tiab" and needle in self.abstract_words)


def _paper(title: str, abstract: str, mesh_terms: list[str]) -> _Paper:
    """The parts of a paper a query is matched against."""
    title_folded, abstract_folded = title.casefold(), abstract.casefold()
    return _Paper(
        title=title_folded,
        abstract=abstract_folded,
        title_words=set(re.findall(r"\b\w+\b", title_folded)),
        abstract_words=set(re.findall(r"\b\w+\b", abstract_folded)),
        mesh={term.casefold() for term in mesh_terms},
    )


def match_query(
    query: str, title: str = "", abstract: str = "", mesh_terms: list[str] | None = None
) -> list[list[str]]:
    """Which terms of each AND block of a query a paper matches (the catalog's pubmed_matches).

    The query must be parenthesized OR blocks joined by AND. A trailing NOT clause is allowed and
    ignored. Each term ends in [MeSH], [ti] or [tiab]:

    - A quoted phrase matches as text inside the title (and, for [tiab], inside the abstract).
    - A single word must equal a whole word there.
    - A MeSH term must equal one of the paper's descriptors. The MeSH tree is not expanded.

    Case is ignored.

    Args:
        query: the query.
        title: the paper's title.
        abstract: its abstract.
        mesh_terms: its MeSH descriptors.

    Returns:
        The matched terms of each block, in the query's order.

    Raises:
        ValueError: the query does not have that structure, or the paper has no title, abstract or
            MeSH terms.
    """
    if not query.strip():
        raise ValueError("Query must be a non-empty string.")
    if not title and not abstract and not mesh_terms:
        raise ValueError(
            "At least one of title, abstract, or mesh_terms must be provided for matching."
        )
    query = " ".join(query.split())
    paper = _paper(title, abstract, mesh_terms or [])
    matched = []
    for section in _split(_positive(query.strip()), "AND"):
        section = section.strip()
        if len(section) < 2 or section[0] != "(" or section[-1] != ")":
            raise ValueError("Query must be grouped as parenthesized OR blocks joined by AND.")
        terms = [raw.strip() for raw in _split(section[1:-1].strip(), "OR")]
        matched.append([term for term in terms if paper.holds(term)])
    return matched


# ----------------------------------------------------------------------
# Catalog rows and links
# ----------------------------------------------------------------------


def catalog_row(record: dict[str, Any], citation_count: int | None, query: str) -> dict[str, str]:
    """The PubMed half of a catalog row: the paper's fields, MeSH terms and the query terms matched.

    Upstream asks a language model for the other fields (the dataset's name, sizes, modalities,
    body regions, extra data, link and availability). They are left empty here.
    """
    try:
        matches = match_query(query, record["title"], record["abstract"], record["mesh_terms"])
    except ValueError:  # a query without the structure the matcher reads: no matches recorded
        matches = []
    return {
        "paper_title": record["title"],
        "paper_link": f"https://doi.org/{record['doi']}" if record["doi"] else "",
        "paper_year": str(record["year"] or ""),
        "paper_authors": ",".join(record["authors"]),
        "paper_journal": record["journal"] or "",
        "pmid": str(record["pmid"] or ""),
        "paper_citation_count": "" if citation_count is None else str(citation_count),
        "mesh_terms": ",".join(record["mesh_terms"]),
        "pubmed_matches": str(matches) if matches else "",
        "mesh_terms_in_pubmed_matches": ",".join(
            term for block in matches for term in block if term.endswith("[MeSH]")
        ),
    }


def link_works(url: str, timeout: float = 30) -> bool:
    """Whether a link answers with a status below 400.

    It is asked with HEAD (redirects followed), and else with GET. No answer is False. Only a public
    host is asked, and a redirect is followed only to a public host (http.status, public_only).
    """
    try:
        if http.status(url, "HEAD", timeout=timeout, public_only=True) < 400:
            return True
        # Some servers refuse HEAD.
        return http.status(url, "GET", timeout=timeout, public_only=True) < 400
    except SourceError:
        return False
