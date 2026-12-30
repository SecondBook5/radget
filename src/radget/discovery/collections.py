"""List what whole repositories hold, and mark what radget registers.

A registered dataset is curated: its groups, licence, clinical files and overlaps were read and
its files are pinned. Everything else in a repository is discoverable: radget lists it as the
repository describes it, and says which command fetches it when one does. IDC, TCIA and the
Registry of Open Data on AWS publish their whole catalogue. Hugging Face and Zenodo hold every
kind of data, so they are searched by words. Nothing here judges a dataset's quality or licence.
"""

from __future__ import annotations

import html
import json
import re
from collections.abc import Callable, Iterable
from pathlib import Path
from typing import Any

from radget.errors import RadgetError, SourceError
from radget.fetching import http
from radget.registry import Dataset

AWS_INDEX = "https://s3.amazonaws.com/registry.opendata.aws/roda/ndjson/index.ndjson"
AWS_PAGE = "https://registry.opendata.aws"
# The tags of medical images. "imaging" alone also marks satellites and microscopes.
AWS_TAGS = {
    "computed tomography",
    "dicom",
    "digital pathology",
    "magnetic resonance imaging",
    "mammography",
    "medical imaging",
    "radiology",
    "x-ray",
}
MOST = 100  # how many results of a word search are asked for
ZENODO_PAGE = 25  # the most Zenodo gives on one page without an account
TCIA_PAGE = re.compile(r"cancerimagingarchive\.net/collection/([\w-]+)")
S3_BUCKET = re.compile(r"arn:aws[a-z-]*:s3:::([A-Za-z0-9.-]+)")

type Row = dict[str, Any]
# What a word is looked for in. The addresses themselves have "cancer" and "imaging" in them
DESCRIBES = ("accession", "title", "diseases", "locations", "modalities", "description")


def _row(repository: str, accession: str, title: str, **more: Any) -> Row:
    """One collection. Every repository fills the same columns; None means it does not say."""
    row: Row = {
        "repository": repository,
        "accession": accession,
        "title": title,
        "integration": "discoverable",
        "radget_dataset": [],
        "diseases": None,
        "locations": None,
        "modalities": None,
        "patients": None,
        "licence": None,
        "access": None,
        "url": None,
        "fetch": None,
    }
    row.update(more)
    return row


def _plain(text: object) -> str:
    """Text without its HTML tags and entities, on one line."""
    return " ".join(html.unescape(re.sub(r"<[^>]*>", " ", str(text or ""))).split())


def _listed(value: object) -> list[str]:
    """The items of a list, or of text with commas."""
    items: Iterable[Any] = ()
    if isinstance(value, str):
        items = value.split(",")
    elif isinstance(value, Iterable):
        items = value
    return [text for text in map(_plain, items) if text]


def _number(value: object) -> int | None:
    text = str(value if value is not None else "").replace(",", "").strip()
    return int(float(text)) if re.fullmatch(r"\d+(\.0+)?", text) else None


# ----------------------------------------------------------------------
# Whole catalogues
# ----------------------------------------------------------------------


def idc() -> list[Row]:
    """Every collection of the installed IDC index, which needs no request.

    Raises:
        RadgetError: idc-index-data is not installed.
    """
    table = _idc_collections()
    return [
        _row(
            "idc",
            str(entry["collection_id"]),
            str(entry["collection_name"]),
            diseases=_listed(entry["cancer_types"]),
            locations=_listed(entry["tumor_locations"]),
            patients=_number(entry["subjects"]),
            access="open",
            url="https://portal.imaging.datacommons.cancer.gov/explore/filters/"
            f"?collection_id={entry['collection_id']}",
            fetch=f"radget idc {entry['collection_id']} --download",
        )
        for entry in table.to_dict("records")
    ]


def _idc_collections() -> Any:
    """The collections table that comes with idc-index-data, as a DataFrame."""
    try:
        import idc_index_data
        import pandas as pd
    except ImportError as e:
        raise RadgetError("IDC's index is not installed: run radget setup idc") from e
    return pd.read_parquet(Path(idc_index_data.__file__).parent / "collections_index.parquet")


def tcia() -> list[Row]:
    """Every collection of TCIA's site."""
    from radget.sources import tcia_site

    found = []
    for entry in tcia_site.records("collections"):
        slug = str(entry.get("slug", ""))
        found.append(
            _row(
                "tcia",
                slug,
                _plain(entry.get("collection_title") or slug),
                diseases=_listed(entry.get("cancer_types")),
                locations=_listed(entry.get("cancer_locations")),
                modalities=_listed(entry.get("data_types")),
                patients=_number(entry.get("subjects")),
                url=f"https://www.cancerimagingarchive.net/collection/{slug}/",
                fetch=f"radget tcia {slug} --files",
            )
        )
    return found


def _json_lines(text: str) -> list[dict[str, Any]]:
    """The records of a JSON lines file.

    Raises:
        SourceError: a line is not one, as when a page of another kind came back.
    """
    try:
        found = [json.loads(line) for line in text.splitlines() if line.strip()]
    except ValueError as e:
        raise SourceError("the AWS registry's index is not JSON lines (a changed page?)") from e
    if not all(isinstance(entry, dict) for entry in found):
        raise SourceError("the AWS registry's index does not hold records")
    return found


def aws() -> list[Row]:
    """The imaging datasets of the Registry of Open Data on AWS.

    An entry says nothing of whether its bucket can be listed without an account, so access is
    left empty: `radget` finds out when a bucket is read.
    """
    found = []
    for entry in _json_lines(http.get_text(AWS_INDEX, timeout=120)):
        tags = [str(tag).lower() for tag in entry.get("Tags") or []]
        if entry.get("Deprecated") or not AWS_TAGS & set(tags):
            continue
        slug = str(entry.get("Slug", ""))
        buckets = S3_BUCKET.findall(json.dumps(entry.get("Resources") or []))
        found.append(
            _row(
                "aws",
                slug,
                _plain(entry.get("Name")),
                modalities=[tag for tag in tags if tag in AWS_TAGS],
                licence=_plain(entry.get("License"))[:200] or None,
                url=f"{AWS_PAGE}/{slug}/",
                buckets=list(dict.fromkeys(buckets)),
                description=_plain(entry.get("Description"))[:300],
            )
        )
    return found


# ----------------------------------------------------------------------
# Word searches
# ----------------------------------------------------------------------


def huggingface(words: list[str]) -> list[Row]:
    """The Hub's dataset repositories that match the words."""
    from radget.sources.hosts.huggingface import API, SITE

    answer = http.get_json(API, {"search": " ".join(words), "limit": str(MOST), "full": "true"})
    if not isinstance(answer, list):
        raise SourceError("Hugging Face did not answer the search with a list")
    return [
        _row(
            "huggingface",
            str(entry.get("id", "")),
            str(entry.get("id", "")),
            licence=(entry.get("cardData") or {}).get("license"),
            access="request" if entry.get("gated") else "open",
            url=f"{SITE}/datasets/{entry.get('id', '')}",
            revision=entry.get("sha"),
            description=_plain(entry.get("description"))[:300],
        )
        for entry in answer
    ]


def _zenodo_hits(query: str) -> list[dict[str, Any]]:
    """The first MOST records of a Zenodo search, from as many pages as they take."""
    from radget.sources.zenodo import API

    found: list[dict[str, Any]] = []
    for page in range(1, MOST // ZENODO_PAGE + 1):
        asked = {"q": query, "type": "dataset", "size": str(ZENODO_PAGE), "page": str(page)}
        answer = http.get_json(API, asked)
        hits = (answer.get("hits") or {}).get("hits") if isinstance(answer, dict) else None
        if not isinstance(hits, list):
            raise SourceError("Zenodo did not answer the search with a list")
        found += hits
        if len(hits) < ZENODO_PAGE:
            break
    return found


def zenodo(words: list[str]) -> list[Row]:
    """The dataset records of Zenodo that match all the words, the best matches first."""
    found = []
    for entry in _zenodo_hits(" AND ".join(f'"{word}"' for word in words)):
        described = entry.get("metadata") or {}
        number = str(entry.get("id", ""))
        is_open = described.get("access_right") == "open"
        found.append(
            _row(
                "zenodo",
                number,
                _plain(described.get("title")),
                licence=(described.get("license") or {}).get("id"),
                access="open" if is_open else "request",
                url=f"https://zenodo.org/records/{number}",
                fetch=f"radget zenodo {number} --download" if is_open else None,
                description=_plain(described.get("description"))[:300],
            )
        )
    return found


CATALOGUES: dict[str, Callable[[], list[Row]]] = {"idc": idc, "tcia": tcia, "aws": aws}
SEARCHES: dict[str, Callable[[list[str]], list[Row]]] = {
    "huggingface": huggingface,
    "zenodo": zenodo,
}
REPOSITORIES = (*CATALOGUES, *SEARCHES)


# ----------------------------------------------------------------------
# What radget registers of them
# ----------------------------------------------------------------------


def registered(datasets: Iterable[Dataset]) -> dict[tuple[str, str], list[str]]:
    """The registered dataset ids of each (repository, accession)."""
    found: dict[tuple[str, str], list[str]] = {}
    for ds in datasets:
        keys = [(ds.source, ds.accession)]
        keys += [(r.host, r.name) for r in ds.repositories if r.name]
        keys += [
            ("tcia", companion.accession)
            for companion in ds.companions
            if companion.source in ("tcia_files", "tcia_aspera")
        ]
        if ds.source == "idc":  # IDC names a collection as TCIA's page does, with underscores
            keys.append(("tcia", ds.accession.replace("_", "-")))
        if ds.obtain is not None:  # AWS lists some of them under the same name
            keys.append(("aws", ds.accession.replace("_", "-")))
            page = TCIA_PAGE.search(ds.obtain.url)
            keys += [("tcia", page.group(1))] if page else []
        for repository, accession in keys:
            ids = found.setdefault((repository, accession.lower()), [])
            if ds.dataset_id not in ids:
                ids.append(ds.dataset_id)
    return found


def _command(ds: Dataset) -> str:
    """How to get a registered dataset: its download, or what says how to ask its owner."""
    return f"radget {'download' if ds.obtain is None else 'info'} {ds.dataset_id}"


def _holds(row: Row, words: list[str]) -> bool:
    """Whether what describes a collection has every word. Its address and the like do not count."""
    text = json.dumps([row.get(name) for name in DESCRIBES], ensure_ascii=False).lower()
    return all(word.lower() in text for word in words)


def discover(repository: str, words: list[str], datasets: Iterable[Dataset]) -> list[Row]:
    """The collections of a repository that match the words, those radget registers marked.

    Raises:
        RadgetError: the repository is unknown, or can only be searched and no word is given.
    """
    if repository not in REPOSITORIES:
        raise RadgetError(f"unknown repository {repository!r}; choose from {REPOSITORIES}")
    if repository in CATALOGUES:
        rows = [row for row in CATALOGUES[repository]() if _holds(row, words)]
    elif words:
        rows = SEARCHES[repository](words)
    else:
        raise RadgetError(f"{repository} holds every kind of data: give at least one word")
    known = {ds.dataset_id: ds for ds in datasets}
    ids = registered(known.values())
    for row in rows:
        row["radget_dataset"] = ids.get((repository, row["accession"].lower()), [])
        if row["radget_dataset"]:
            row["integration"] = "curated"
            row["fetch"] = _command(known[row["radget_dataset"][0]])
    return rows
