"""Citations and licences of datasets, their companions and their archives, as text or BibTeX.

The publications are in data/references.toml. Each was checked against PubMed before it was
written there, or against Crossref for a paper PubMed does not index. The registry cites a paper
by its PubMed id, or by its DOI if it has none.
"""

from __future__ import annotations

import re
import tomllib
from dataclasses import dataclass
from typing import NamedTuple

from radget.discovery.catalog import DATA
from radget.errors import ConfigError
from radget.registry import Companion, Dataset

RECORDS = DATA / "references.toml"  # the publications REFERENCES holds
INITIALS = re.compile(r"^[A-Z](?:-?[A-Z])*$")  # PubMed's initials: AE, HJWL, N-C
SUFFIX = re.compile(r"^(?:Jr|Sr|\d+(?:st|nd|rd|th))$")  # Jr, 3rd
# characters LaTeX reads as commands ("Imaging & Visualization")
LATEX_SPECIAL = re.compile(r"([&%#$_])")
VERBATIM = ("doi", "url")  # fields bibliography styles print as given


# ----------------------------------------------------------------------
# BibTeX
# ----------------------------------------------------------------------


def bibtex_entry(kind: str, key: str, fields: dict[str, str]) -> str:
    """One BibTeX entry, without its empty fields.

    The title is braced, so that bibliography styles keep its capitals. LaTeX's special characters
    are escaped in every field but doi and url.
    """
    lines = []
    for name, value in fields.items():
        if not value:
            continue
        if name not in VERBATIM:
            value = LATEX_SPECIAL.sub(r"\\\1", value)
        if name == "title":
            value = "{" + value + "}"
        lines.append(f"  {name} = {{{value}}}")
    return f"@{kind}{{{key},\n" + ",\n".join(lines) + "\n}"


def bibtex_name(name: str) -> str:
    """One author as cited, in BibTeX's "Last, Jr, First" form.

    Args:
        name: a surname and initials as PubMed gives them ("Kavur AE", "Armato SG 3rd",
            "Ristea N-C"), or a group ("National Lung Screening Trial Research Team").

    Returns:
        "Kavur, A. E.", "Armato, 3rd, S. G.", "Ristea, N.-C.". A group has no initials and is braced
        as one name ("{National Lung Screening Trial Research Team}"), as BibTeX writes groups.
    """
    parts = name.split()
    suffix = parts.pop() if len(parts) > 2 and SUFFIX.match(parts[-1]) else ""
    if len(parts) < 2 or not INITIALS.match(parts[-1]):
        return "{" + name + "}"
    initials = parts.pop().split("-")
    first = "-".join(" ".join(f"{letter}." for letter in part) for part in initials)
    return ", ".join(filter(None, [" ".join(parts), suffix, first]))


def bibtex_authors(authors: str) -> str:
    """Authors as cited ("Fedorov A, et al.", "Luebbert L, Pachter L.") as a BibTeX author field.

    Args:
        authors: the authors as Reference.authors holds them, comma-separated, ending in
            "." or "et al.".

    Returns:
        The names joined by " and ", with "et al." as BibTeX's "others".
    """
    names = [name.strip() for name in authors.rstrip(".").split(", ")]
    return " and ".join("others" if name == "et al" else bibtex_name(name) for name in names)


# ----------------------------------------------------------------------
# The publications
# ----------------------------------------------------------------------


@dataclass(frozen=True)
class Reference:
    """One verified publication."""

    key: str
    authors: str  # "Fedorov A, et al." style, as cited
    title: str
    journal: str
    year: int
    doi: str
    volume: str = ""  # a preprint has no volume and no pages
    pages: str = ""
    pubmed: int | None = None
    issue: str = ""

    def text(self) -> str:
        """Vancouver-style citation."""
        issue = f"({self.issue})" if self.issue else ""
        pmid = f" PMID: {self.pubmed}." if self.pubmed else ""
        printed = f";{self.volume}{issue}:{self.pages}" if self.volume else ""
        where = f"{self.journal}. {self.year}{printed}"
        return f"{self.authors} {self.title} {where}. doi:{self.doi}.{pmid}"

    def bibtex(self) -> str:
        """A BibTeX @article entry."""
        fields = {
            "author": bibtex_authors(self.authors),
            "title": self.title.rstrip("."),
            "journal": self.journal,
            "year": str(self.year),
            "volume": self.volume,
            "number": self.issue,
            "pages": self.pages,
            "doi": self.doi,
            "pmid": str(self.pubmed or ""),
        }
        return bibtex_entry("article", self.key, fields)


def key(ref: int | str) -> str:
    """The REFERENCES key of a PubMed id (int) or a DOI (str)."""
    return f"pubmed:{ref}" if isinstance(ref, int) else ref


def _references() -> dict[str, Reference]:
    """The records of RECORDS in order, each under its PubMed id, or its DOI when it has none."""
    tables = tomllib.loads(RECORDS.read_text(encoding="utf-8"))
    records = (Reference(key=name, **fields) for name, fields in tables.items())
    return {key(record.pubmed or record.doi): record for record in records}


REFERENCES: dict[str, Reference] = _references()
IDC = "pubmed:37999984"
GGET = "pubmed:36610989"
TCIA = "pubmed:23884657"
GEO = "pubmed:23193258"
GDC = "pubmed:27653561"
TCIA_DOI = "10.7937/"
# the archive a companion source cites
COMPANION_ARCHIVES = {"geo": GEO, "gdc": GDC, "tcia_files": TCIA, "tcia_aspera": TCIA}


# ----------------------------------------------------------------------
# Citations of datasets
# ----------------------------------------------------------------------


def archives(ds: Dataset) -> list[Reference]:
    """The archives a dataset comes from, which are cited with it.

    These are IDC, and TCIA for collections with TCIA DOIs.
    """
    cited = []
    if ds.source == "idc":
        cited.append(REFERENCES[IDC])
    has_tcia_doi = any(doi.lower().startswith(TCIA_DOI) for doi in ds.dois)
    if ds.source in ("tcia", "tcia_aspera") or has_tcia_doi:
        cited.append(REFERENCES[TCIA])
    return cited


def papers(refs: tuple[int | str, ...]) -> list[Reference]:
    """The verified records of these PubMed ids or DOIs; those radget lacks are skipped."""
    return [REFERENCES[key(ref)] for ref in refs if key(ref) in REFERENCES]


def companion_refs(c: Companion) -> list[Reference]:
    """A companion's papers, plus the reference of its archive (GEO, GDC or TCIA)."""
    refs = papers((*c.papers, *c.dois))
    archive = COMPANION_ARCHIVES.get(c.source)
    if archive and REFERENCES[archive] not in refs:
        refs.append(REFERENCES[archive])
    return refs


def text(ds: Dataset) -> str:
    """Plain-text citation block for one dataset."""
    lines = [f"{ds.title} ({ds.dataset_id})", f"  Licence: {ds.licence}", f"  Cite: {ds.citation}"]
    lines += [f"  DOI: https://doi.org/{doi}" for doi in ds.dois]
    for paper in papers((*ds.papers, *ds.dois)):
        cited = paper.text()
        if cited.split(" doi:")[0] not in ds.citation:  # else the Cite line says it already
            lines.append(f"  Paper: {cited}")
    lines += [f"  Archive: {archive.text()}" for archive in archives(ds)]
    for companion in ds.companions:
        lines += _companion_lines(companion)
    return "\n".join(lines)


def _companion_lines(companion: Companion) -> list[str]:
    """The lines of a citation block for one companion."""
    lines = [f"  Companion {companion.source}:{companion.accession} ({companion.title})"]
    if companion.origin:
        lines.append(f"    Origin: {companion.origin}")
    lines += [f"    Licence: {companion.licence}", f"    Cite: {companion.citation}"]
    lines += [f"    DOI: https://doi.org/{doi}" for doi in companion.dois]
    archive = REFERENCES.get(COMPANION_ARCHIVES.get(companion.source, ""))
    lines += [f"    Archive: {ref.text()}" for ref in companion_refs(companion) if ref == archive]
    return lines


def bibtex(ds: Dataset) -> list[str]:
    """BibTeX entries of one dataset: its DOIs as @misc, then every verified paper and archive."""
    entries = []
    paper_dois = {record.doi for record in REFERENCES.values()}
    dataset_dois = (doi for doi in ds.dois if doi not in paper_dois)
    for i, doi in enumerate(dataset_dois):
        entry_key = ds.dataset_id + ("" if i == 0 else str(i + 1))
        fields = {"title": ds.title, "doi": doi, "note": f"Licence: {ds.licence}"}
        entries.append(bibtex_entry("misc", entry_key, fields))
    refs = papers((*ds.papers, *ds.dois)) + archives(ds)
    refs += [ref for companion in ds.companions for ref in companion_refs(companion)]
    return entries + [ref.bibtex() for ref in refs]


def unique(entries: list[str]) -> list[str]:
    """BibTeX entries with one entry per key, as BibTeX requires.

    An entry that several datasets share is kept once. A different entry under a key already used
    gets a new key: a dataset's second DOI is keyed <id>2, which may be another dataset's id.
    """
    by_key: dict[str, str] = {}
    for entry in dict.fromkeys(entries):
        kind, rest = entry.split("{", 1)
        first, fields = rest.split(",", 1)
        entry_key, number = first, 2
        while entry_key in by_key:
            entry_key, number = f"{first}_{number}", number + 1
        by_key[entry_key] = f"{kind}{{{entry_key},{fields}"
    return list(by_key.values())


# ----------------------------------------------------------------------
# radget's own citation
# ----------------------------------------------------------------------


class Author(NamedTuple):
    """radget's author."""

    family: str
    given: str
    cited: str  # as a text citation writes the name


# radget itself, as in CITATION.cff (a test checks that the two agree).
AUTHOR = Author("Book", "Abraham J.", "Book AJ.")
TITLE = "radget: efficient retrieval of public medical imaging datasets"
AFFILIATION = "Memorial Sloan Kettering Cancer Center, Advanced Computing and Oncology Lab"
URL = "https://github.com/SecondBook5/radget"
YEAR = "2026"  # of the version's release


def software_text() -> str:
    """Radget's own citation, in the style of the others."""
    from radget import __version__

    return f"{AUTHOR.cited} {TITLE} (version {__version__}). {AFFILIATION}. {YEAR}. {URL}"


def software(fmt: str = "text", acknowledge: bool = False) -> str:
    """The citation block of radget itself.

    With acknowledge, it also names gget, the tool whose design radget follows.
    """
    from radget import __version__

    gget = REFERENCES[GGET]
    if fmt == "bibtex":
        entry = bibtex_entry(
            "software",
            "radget",
            {
                "author": f"{AUTHOR.family}, {AUTHOR.given}",
                "title": TITLE,
                "year": YEAR,
                "version": __version__,
                "organization": AFFILIATION,
                "url": URL,
            },
        )
        return entry + (f"\n\n{gget.bibtex()}" if acknowledge else "")
    lines = ["radget (the software)", f"  Cite: {software_text()}"]
    if acknowledge:
        lines.append(f"  Acknowledgment: radget's design follows gget. {gget.text()}")
    return "\n".join(lines)


# ----------------------------------------------------------------------
# Everything radget cite prints
# ----------------------------------------------------------------------


def cite(datasets: list[Dataset], fmt: str = "text") -> str:
    """Citations of several datasets, separated by blank lines, then radget's own.

    Args:
        datasets: the datasets to cite. With none: radget's citation and the acknowledgement of
            gget, whose design it follows.
        fmt: "text" or "bibtex".

    Returns:
        The citations as one text that ends in a newline.

    Raises:
        ConfigError: fmt is neither "text" nor "bibtex".
    """
    if fmt not in ("text", "bibtex"):
        raise ConfigError("format must be text or bibtex")
    if fmt == "text":
        blocks = [text(ds) for ds in datasets]
    else:
        blocks = unique([entry for ds in datasets for entry in bibtex(ds)])
    return "\n\n".join([*blocks, software(fmt, acknowledge=not datasets)]) + "\n"
