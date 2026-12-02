"""PubMed search, PubMed records, citation counts and link checks: the deterministic half of radiology_dataset_db.

Adapted from https://github.com/pachterlab/radiology_dataset_db (commit 865cb16, 2026-03-29, which added the
bundled catalog; the functions ported here and the query are the same at its parent e998163, except that 865cb16
casts the ids to text in fetch_pubmed_details and adds _extract_keywords, which is not ported):
PUBMED_QUERY_RADIOLOGY of radiology_dataset_db/config.py; search_pubmed,
fetch_pubmed_details, fetch_pubmed_citation_counts, _extract_title, _extract_abstract, _extract_link,
_extract_year, _extract_authors, _extract_journal, _extract_mesh_terms, _extract_pmid, match_pubmed_query,
add_column_to_isolate_mesh_terms_from_pubmed_matches and check_url of radiology_dataset_db/pubmed_utils.py;
the citation filter and the assembly of a catalog row of scripts/build_db.py and
radiology_dataset_db/extract_radiology_dataset_information_llm.py. Under this licence:

    BSD 2-Clause License

    Copyright (c) 2026, Pachter Lab

    Redistribution and use in source and binary forms, with or without modification, are permitted
    provided that the following conditions are met:

    1. Redistributions of source code must retain the above copyright notice, this list of conditions
       and the following disclaimer.

    2. Redistributions in binary form must reproduce the above copyright notice, this list of conditions
       and the following disclaimer in the documentation and/or other materials provided with the
       distribution.

    THIS SOFTWARE IS PROVIDED BY THE COPYRIGHT HOLDERS AND CONTRIBUTORS "AS IS" AND ANY EXPRESS OR
    IMPLIED WARRANTIES, INCLUDING, BUT NOT LIMITED TO, THE IMPLIED WARRANTIES OF MERCHANTABILITY AND
    FITNESS FOR A PARTICULAR PURPOSE ARE DISCLAIMED. IN NO EVENT SHALL THE COPYRIGHT HOLDER OR
    CONTRIBUTORS BE LIABLE FOR ANY DIRECT, INDIRECT, INCIDENTAL, SPECIAL, EXEMPLARY, OR CONSEQUENTIAL
    DAMAGES (INCLUDING, BUT NOT LIMITED TO, PROCUREMENT OF SUBSTITUTE GOODS OR SERVICES; LOSS OF USE,
    DATA, OR PROFITS; OR BUSINESS INTERRUPTION) HOWEVER CAUSED AND ON ANY THEORY OF LIABILITY, WHETHER
    IN CONTRACT, STRICT LIABILITY, OR TORT (INCLUDING NEGLIGENCE OR OTHERWISE) ARISING IN ANY WAY OUT OF
    THE USE OF THIS SOFTWARE, EVEN IF ADVISED OF THE POSSIBILITY OF SUCH DAMAGE.

Changes from the original: the query, the record fields, the query matcher, the citation filter and the link
check behave as before. NCBI E-utilities (esearch, efetch) and NIH iCite are called through radget's HTTP
client instead of Biopython and requests, and records are read from efetch's XML with the standard library,
keeping nested markup (<i>, <sub>, MathML) as Biopython's Entrez parser keeps it.
Every E-utilities request names radget as the tool and sends no e-mail address (ENTREZ_EMAIL is not used),
and requests are spaced so that at most three a second reach NCBI, ten with an NCBI_API_KEY, which is read
from the environment and never stored or logged. A search matching more than 10,000 papers stops with a
message instead of a ValueError. An iCite request that fails stops the run instead of counting every paper
of the batch as uncited, and a paper iCite does not know has no citation count (empty, not 0). The year is
always read, so a grace period of 0 still applies the citation filter (upstream kept every paper then). Link
checks follow the same rule (HEAD, then GET, any status below 400) with a 30-second timeout instead of 120, and
ask only hosts whose addresses are all public, redirects included.
Full text (try_to_get_full_text) and the language-model steps are not ported.
"""

from __future__ import annotations

import os
import re
import threading
import time
import xml.etree.ElementTree as ET
from typing import Any

from radget import http
from radget.errors import RadgetError, SourceError

EUTILS = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils"
ICITE = "https://icite.od.nih.gov/api/pubs"
TOOL = "radget"
KEY_VAR = "NCBI_API_KEY"
MAX_SEARCH = 10_000  # esearch returns at most this many PubMed ids
FETCH_BATCH = 200
ICITE_BATCH = 100
QUERY = (  # PUBMED_QUERY_RADIOLOGY of radiology_dataset_db, its whitespace normalised
    '("Database Management Systems"[MeSH] OR dataset[ti] OR database[ti] OR "data collection"[ti] OR '
    '"information repository"[ti] OR benchmark[ti] OR "challenge data"[ti] OR "data commons"[ti] OR '
    '"data repository"[ti] OR "data sharing"[ti]) AND ("Radiology"[MeSH] OR "Radiography"[MeSH] OR '
    '"Radiology Information Systems"[MeSH] OR radiology[tiab] OR radiograph[tiab] OR radiographs[tiab] '
    'OR "Diagnostic Imaging"[tiab] OR "Medical Image"[tiab] OR "Medical Imaging"[tiab] OR '
    '"Biomedical Image"[tiab] OR "Biomedical Imaging"[tiab] OR XR[tiab] OR CT[tiab] OR MRI[tiab] OR '
    'PET[tiab] OR SPECT[tiab] OR "X-ray"[tiab] OR "Computed Tomography"[tiab] OR '
    '"Magnetic Resonance"[tiab] OR Ultrasound[tiab] OR "Positron Emission Tomography"[tiab] OR '
    '"Single Photon Emission Computed Tomography"[tiab]) NOT (("Nuclear Magnetic Resonance"[tiab] OR '
    'NMR[tiab]) OR ("X-ray crystallography"[tiab] OR crystallograph*[tiab] OR diffraction[tiab]) OR '
    "(mice[tiab] or mouse[tiab]))"
)
FIELD = re.compile(r"^(?P<term>.+?)\[(?P<field>MeSH|ti|tiab)\]$")
YEAR = re.compile(r"\b(19|20)\d{2}\b")
DATE = re.compile(r"^\d{4}(/\d{2}(/\d{2})?)?$")

_lock = threading.Lock()
_last = 0.0


def _pace() -> None:
    """Wait so that requests to NCBI stay under its limit (3 a second, 10 with an API key)."""
    global _last
    with _lock:
        gap = (0.11 if os.environ.get(KEY_VAR) else 0.34) - (time.monotonic() - _last)
        if gap > 0:
            time.sleep(gap)
        _last = time.monotonic()


def _params(extra: dict[str, str]) -> dict[str, str]:
    params = {"db": "pubmed", "tool": TOOL, **extra}
    key = os.environ.get(KEY_VAR)
    if key:
        params["api_key"] = key
    return params


def date_range(mindate: str | None = None, maxdate: str | None = None) -> tuple[str | None, str | None]:
    """The publication dates a search sends: both or neither, as E-utilities needs (1800 or today fills in)."""
    for date in (mindate, maxdate):
        if date and not DATE.match(date):
            raise RadgetError(f"{date!r} is not a date PubMed reads: use YYYY, YYYY/MM or YYYY/MM/DD")
    if not (mindate or maxdate):
        return None, None
    return mindate or "1800", maxdate or time.strftime("%Y/%m/%d", time.gmtime())


def search(
    query: str = QUERY, mindate: str | None = None, maxdate: str | None = None, limit: int | None = None
) -> tuple[int, list[str]]:
    """PubMed ids matching a query (esearch), with publication dates between mindate and maxdate when given.

    Returns:
        How many papers match, and their ids (at most limit).

    Raises:
        RadgetError: a date PubMed does not read, a limit below 1, or more than 10,000 papers match and no limit
            was given.
    """
    if limit is not None and limit < 1:
        raise RadgetError(f"the limit must be 1 or more, not {limit}")
    mindate, maxdate = date_range(mindate, maxdate)
    retmax = MAX_SEARCH if limit is None else min(limit, MAX_SEARCH)
    params = {"term": " ".join(query.split()), "retmode": "json", "retmax": str(retmax)}
    if mindate and maxdate:
        params |= {"datetype": "pdat", "mindate": mindate, "maxdate": maxdate}
    _pace()
    found = http.get_json(f"{EUTILS}/esearch.fcgi", _params(params))
    result = found.get("esearchresult") if isinstance(found, dict) else None
    if not isinstance(result, dict) or "count" not in result:
        error = result.get("ERROR") if isinstance(result, dict) else None
        raise SourceError(f"PubMed did not search: {error or 'unexpected answer'}")
    count = int(result["count"])
    if count > MAX_SEARCH and limit is None:
        raise RadgetError(
            f"{count} papers match, and PubMed returns at most {MAX_SEARCH}: narrow the search with "
            "--mindate/--maxdate, or pass --limit"
        )
    return count, [str(i) for i in result.get("idlist", [])][:limit]


def citations(pmids: list[str]) -> dict[str, tuple[int | None, int | None]]:
    """Citation count and publication year of each PubMed id, from NIH iCite (absent when iCite has neither)."""
    out: dict[str, tuple[int | None, int | None]] = {}
    for i in range(0, len(pmids), ICITE_BATCH):
        part = pmids[i : i + ICITE_BATCH]
        found = http.get_json(ICITE, {"pmids": ",".join(part), "fl": "pmid,year,citation_count"}, timeout=60)
        if not isinstance(found, dict) or not isinstance(found.get("data"), list):
            raise SourceError("iCite answered without a data list")
        for r in found["data"]:
            if isinstance(r, dict) and r.get("pmid") is not None:
                out[str(r["pmid"])] = (r.get("citation_count"), r.get("year"))
    return out


def keep_cited(
    pmids: list[str],
    found: dict[str, tuple[int | None, int | None]],
    min_citations: int,
    grace_years: int,
    this_year: int,
) -> list[str]:
    """The papers that pass the citation filter: cited at least min_citations times, recent, or of unknown year."""
    if min_citations <= 0:
        return list(pmids)
    since = this_year - grace_years
    keep = []
    for p in pmids:
        count, year = found.get(p, (None, None))
        if year is None or year >= since or (count or 0) >= min_citations:
            keep.append(p)
    return keep


def fetch(pmids: list[str]) -> list[dict[str, Any]]:
    """PubMed records (efetch XML) of the given ids, read into dicts."""
    out = []
    for i in range(0, len(pmids), FETCH_BATCH):
        _pace()
        text = http.get_text(
            f"{EUTILS}/efetch.fcgi", params=_params({"id": ",".join(pmids[i : i + FETCH_BATCH]), "retmode": "xml"})
        )
        out += records(text)
    return out


def _text(el: ET.Element | None, namespaces: frozenset[str] = frozenset()) -> str:
    """An element's text with its nested elements kept as markup, as Biopython's Entrez parser keeps them.

    A nested element is written as <name attributes>text</name>, without its namespace prefix; the outermost
    element of a namespace (MathML's <math>) carries xmlns="<namespace>" instead of its attributes, and a
    namespaced attribute is named "<namespace> <name>", as Biopython 1.87 writes them.
    """
    if el is None:
        return ""
    out = [el.text or ""]
    for child in el:
        uri, _, name = child.tag[1:].rpartition("}") if child.tag.startswith("{") else ("", "", child.tag)
        attrs = {"xmlns": uri} if uri and uri not in namespaces else child.attrib
        inner = _text(child, namespaces | {uri} if uri else namespaces)
        written = "".join(f' {k[1:].replace("}", " ") if k.startswith("{") else k}="{v}"' for k, v in attrs.items())
        out.append(f"<{name}{written}>{inner}</{name}>")
        out.append(child.tail or "")
    return "".join(out)


def _year(article: ET.Element) -> int | None:
    date = "MedlineCitation/Article/Journal/JournalIssue/PubDate"
    for path in (f"{date}/Year", f"{date}/MedlineDate", "MedlineCitation/Article/ArticleDate/Year"):
        m = YEAR.search(article.findtext(path) or "")
        if m:
            return int(m.group(0))
    return None


def _authors(article: ET.Element) -> list[str]:
    out = []
    for a in article.findall("MedlineCitation/Article/AuthorList/Author"):
        collective, last = a.findtext("CollectiveName"), a.findtext("LastName")
        initials, fore = a.findtext("Initials"), a.findtext("ForeName")
        if collective:
            out.append(_text(a.find("CollectiveName")))
        elif last and initials:
            out.append(f"{last} {initials}")
        elif fore and last:
            out.append(f"{fore} {last}")
        elif last:
            out.append(last)
    return out


def records(xml: str) -> list[dict[str, Any]]:
    """The fields radget reads from each PubmedArticle of an efetch answer."""
    try:
        root = ET.fromstring(xml)
    except ET.ParseError as e:
        raise SourceError(f"PubMed answered with XML that cannot be read: {e}") from e
    out = []
    for a in root.iter("PubmedArticle"):
        dois = [_text(d) for d in a.findall("PubmedData/ArticleIdList/ArticleId[@IdType='doi']")]
        pmid = a.findtext("MedlineCitation/PMID") or a.findtext("PubmedData/ArticleIdList/ArticleId[@IdType='pubmed']")
        out.append(
            {
                "pmid": pmid or None,
                "title": _text(a.find("MedlineCitation/Article/ArticleTitle")),
                "abstract": " ".join(_text(t) for t in a.findall("MedlineCitation/Article/Abstract/AbstractText")),
                "doi": dois[-1] if dois else None,
                "year": _year(a),
                "authors": _authors(a),
                "journal": a.findtext("MedlineCitation/Article/Journal/Title") or None,
                "mesh_terms": [
                    _text(d) for d in a.findall("MedlineCitation/MeshHeadingList/MeshHeading/DescriptorName")
                ],
            }
        )
    return out


# ----------------------------------------------------------------------------- the query matcher


def _split(expr: str, op: str) -> list[str]:
    """The parts of expr joined by a top-level op (outside quotes and parentheses)."""
    parts, depth, quoted, start, i, sep = [], 0, False, 0, 0, f" {op} "
    while i < len(expr):
        ch = expr[i]
        if ch == '"':
            quoted = not quoted
        elif not quoted:
            if ch == "(":
                depth += 1
            elif ch == ")":
                depth -= 1
                if depth < 0:
                    raise ValueError("Unbalanced parentheses in query.")
            elif depth == 0 and expr.startswith(sep, i):
                if not (part := expr[start:i].strip()):
                    raise ValueError(f"Empty section around top-level {op}.")
                parts.append(part)
                i += len(sep)
                start = i
                continue
        i += 1
    if depth != 0:
        raise ValueError("Unbalanced parentheses in query.")
    if quoted:
        raise ValueError("Unbalanced double quotes in query.")
    if not (tail := expr[start:].strip()):
        raise ValueError(f"Empty trailing section after top-level {op}.")
    return [*parts, tail]


def _positive(expr: str) -> str:
    """The query without its trailing top-level NOT clause."""
    depth, quoted, last = 0, False, None
    for i, ch in enumerate(expr):
        if ch == '"':
            quoted = not quoted
        elif not quoted:
            if ch == "(":
                depth += 1
            elif ch == ")":
                depth -= 1
                if depth < 0:
                    raise ValueError("Unbalanced parentheses in query.")
            elif depth == 0 and expr.startswith(" NOT ", i):
                last = i
    if depth != 0:
        raise ValueError("Unbalanced parentheses in query.")
    if quoted:
        raise ValueError("Unbalanced double quotes in query.")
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


def match_query(
    query: str, title: str = "", abstract: str = "", mesh_terms: list[str] | None = None
) -> list[list[str]]:
    """Which terms of each AND block of a query a paper matches (the catalog's pubmed_matches).

    The query must be parenthesized OR blocks joined by AND, with an optional trailing NOT clause (ignored);
    each term ends in [MeSH], [ti] or [tiab]. A quoted phrase matches as a substring of the title (and the
    abstract for [tiab]); a single word must equal a whole word; a MeSH term must equal one of the paper's
    descriptors. Case is ignored, and the MeSH tree is not expanded.

    Raises:
        ValueError: the query does not have that structure, or the paper has no title, abstract or MeSH terms.
    """
    if not query.strip():
        raise ValueError("Query must be a non-empty string.")
    if not title and not abstract and not mesh_terms:
        raise ValueError("At least one of title, abstract, or mesh_terms must be provided for matching.")
    query = " ".join(query.split())
    title_l, abstract_l = title.casefold(), abstract.casefold()
    mesh = {m.casefold() for m in mesh_terms or []}
    title_words = set(re.findall(r"\b\w+\b", title_l))
    abstract_words = set(re.findall(r"\b\w+\b", abstract_l))
    out = []
    for section in _split(_positive(query.strip()), "AND"):
        section = section.strip()
        if len(section) < 2 or section[0] != "(" or section[-1] != ")":
            raise ValueError("Query must be grouped as parenthesized OR blocks joined by AND.")
        matched = []
        for raw in _split(section[1:-1].strip(), "OR"):
            term = raw.strip()
            if len(term.split()) > 1 and "'" not in term and '"' not in term:
                raise ValueError(f"Term '{term}' has multiple words and does not contain quotes.")
            m = FIELD.match(term)
            if not m:
                raise ValueError(f"Invalid term '{term}'. Each term must end with [MeSH], [ti], or [tiab].")
            text = m.group("term").strip()
            phrase = len(text) >= 2 and text[0] == '"' and text[-1] == '"'
            needle = (text[1:-1] if phrase else text).strip().casefold()
            if not needle:
                raise ValueError(f"Empty term before field suffix in '{term}'.")
            field = m.group("field")
            if field == "MeSH":
                hit = needle in mesh
            elif phrase:
                hit = needle in title_l or (field == "tiab" and needle in abstract_l)
            else:
                hit = needle in title_words or (field == "tiab" and needle in abstract_words)
            if hit:
                matched.append(term)
        out.append(matched)
    return out


def catalog_row(record: dict[str, Any], citation_count: int | None, query: str) -> dict[str, str]:
    """The PubMed half of a catalog row: paper fields, MeSH terms and the query terms the paper matches.

    The other fields (the dataset's name, sizes, modalities, body regions, extra data and link, and whether
    it is available) are the ones the upstream pipeline asks a language model for; they are left empty here.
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
        "mesh_terms_in_pubmed_matches": ",".join(t for block in matches for t in block if t.endswith("[MeSH]")),
    }


def link_works(url: str, timeout: float = 30) -> bool:
    """Whether a link answers: HEAD (redirects followed) below 400, else GET below 400; no answer is False.

    Only a public host is asked, and a redirect is followed only to a public host (http.status, public_only).
    """
    try:
        if http.status(url, "HEAD", timeout=timeout, public_only=True) < 400:
            return True
        return http.status(url, "GET", timeout=timeout, public_only=True) < 400  # some servers refuse HEAD
    except SourceError:
        return False
