"""The Cancer Imaging Archive: the plain files TCIA publishes beside its DICOM series.

TCIA describes every collection and analysis result through its site's REST API (WordPress), checked live on
2026-12-01:

    https://www.cancerimagingarchive.net/api/v1/collections        slug, collection_short_title, collection_doi,
                                                                    collection_downloads (ids), version_number, ...
    https://www.cancerimagingarchive.net/api/v1/analysis-results   slug, result_short_title, result_doi,
                                                                    result_downloads (ids), version_number, ...
    https://www.cancerimagingarchive.net/api/v1/downloads          download_title, download_type, download_access,
                                                                    data_license, download_file (an attachment),
                                                                    download_url (IBM Aspera links), download_size
    https://www.cancerimagingarchive.net/api/wp/v2/media/<id>      source_url: where an attachment's file is served

Listings take slug, include (ids), _fields, per_page (at most 100) and page; the answer's X-WP-TotalPages header
says how many pages there are.

A download is fetched when its access is Public and its attachment is a file on TCIA's own uploads folder that is
not a .tcia series list (those name DICOM series, which `radget tcia <collection>` and IDC fetch). Everything
else is named with its reason and never fetched: Limited downloads, IBM Aspera packages, attachments on another
host. Files are asked for on TCIA's host only, redirects included.

As a companion source (see radget.sources): the accession is a page's slug, a manifest is named by the UTC date
it was built, and files land in companions/tcia_files/<slug>/<download type>/<uu>/<object id>/, stored as
<object id><suffix> with object id uuid5(NAMESPACE_URL, file URL). TCIA publishes no checksums for these files.
A registered companion pins each file by name, size and sha256: a file that is new on the page, gone or of
another size stops the build, and one whose sha256 differs is refused at download. An unpinned (ad hoc) one
takes the page as it is that day and records each sha256 in the ledger. What a build leaves out is listed, with
its reason, in summary.json (left_out); file names are kept in the private shards only.
"""

from __future__ import annotations

import difflib
import urllib.parse
import uuid
from collections import Counter
from dataclasses import dataclass, replace
from fnmatch import fnmatchcase
from pathlib import Path
from typing import Any

from radget import http, manifests, provenance
from radget.errors import AccessRefused, ConfigError, HostNotAllowed, RadgetError, RateLimited, SourceError
from radget.layout import companion_relpath
from radget.registry import Companion, Dataset
from radget.sources.common import FileFetcher, licence_terms, safe_ext, summary, unique
from radget.sources.common import slug as group_name

SITE = "https://www.cancerimagingarchive.net"
HOST = "www.cancerimagingarchive.net"
API = f"{SITE}/api/v1"
MEDIA = f"{SITE}/api/wp/v2/media"
UPLOADS = f"{SITE}/wp-content/uploads/"
ASPERA_HOST = "faspex.cancerimagingarchive.net"
PER_PAGE = 100
LIMITED = "limited access: needs a TCIA account and a signed licence agreement"
ASPERA = "IBM Aspera package: fetched only with --aspera, through IBM's ascli"
SERIES_LIST = "DICOM series list: fetch its series with radget tcia <collection> or from IDC"
OFF_HOST = "attachment is not on TCIA's host"
REDIRECTED = "redirects to another host"
NO_FILE = "no file attached"
REFUSED = "TCIA refuses access to the file"
# kind: its route, and the fields that hold its short title, its DOI and the ids of its downloads
KINDS = {
    "collection": ("collections", "collection_short_title", "collection_doi", "collection_downloads"),
    "analysis result": ("analysis-results", "result_short_title", "result_doi", "result_downloads"),
}
DOWNLOAD_FIELDS = (
    "id,slug,download_title,download_type,download_access,data_license,download_file,download_url,"
    "download_size,download_size_unit,download_requirements,date_updated"
)
COLUMNS = [*manifests.COLUMNS, "accession", "file_name", "title"]

FETCHED = True  # radget lists and downloads this source's files
LINKS = False  # its manifests carry no cases.csv: these files are not keyed by patient
PUBLIC_NAMES = True  # published file names: a page of TCIA's site lists them


@dataclass(frozen=True)
class Page:
    """One TCIA collection or analysis result."""

    kind: str  # "collection" or "analysis result"
    slug: str
    title: str  # the short title
    doi: str
    version: str
    date_updated: str
    subjects: str
    download_ids: tuple[int, ...]


@dataclass(frozen=True)
class Download:
    """One download of a page, classified."""

    title: str
    types: tuple[str, ...]  # TCIA's download types, sorted
    group: str  # the types as a folder name: "clinical_data", "clinical_data_image_annotations"
    licence: str  # "" when TCIA states none
    access: str
    date_updated: str
    stated_size: str  # "36 kb"; "" when TCIA states none
    file_name: str  # last path component of url; "" unless its attachment was looked up
    url: str  # the attachment's source_url; "" unless its attachment was looked up
    link: str  # where TCIA points for a download radget does not fetch (an Aspera package's link); else ""
    fetched: bool
    reason: str  # "" when fetched, else why not


def records(route: str, **params: str) -> list[dict[str, Any]]:
    """Every record of a listing route, all pages.

    Raises:
        SourceError: TCIA answered with something that is not a list (an error object).
    """
    out: list[dict[str, Any]] = []
    page = 1
    while True:
        asked = {**params, "per_page": str(PER_PAGE), "page": str(page)}
        body, headers = http.get_json_headers(f"{API}/{route}", asked)
        if not isinstance(body, list):
            raise SourceError(f"TCIA's {route} listing answered with {type(body).__name__}, not a list")
        out.extend(body)
        total = headers.get("x-wp-totalpages")
        if (
            total is None and len(body) >= PER_PAGE
        ):  # a full page and no count: more may follow, and radget will not guess
            raise SourceError(f"TCIA's {route} listing gave no page count (X-WP-TotalPages) for a full page")
        if page >= int(total or 1):
            return out
        page += 1


def _pages(kind: str, **params: str) -> list[Page]:
    route, title, doi, ids = KINDS[kind]
    fields = ",".join(("id", "slug", title, doi, ids, "subjects", "date_updated", "version_number"))
    return [
        Page(
            kind=kind,
            slug=str(r["slug"]),
            title=str(r.get(title) or r["slug"]),
            doi=str(r.get(doi) or ""),
            version=str(r.get("version_number") or ""),
            date_updated=str(r.get("date_updated") or ""),
            subjects=str(r.get("subjects") or ""),
            download_ids=tuple(int(i) for i in (r.get(ids) or [])),
        )
        for r in records(route, _fields=fields, **params)
    ]


def pages() -> list[Page]:
    """Every collection and every analysis result of TCIA."""
    return [p for kind in KINDS for p in _pages(kind)]


def _key(name: str) -> str:
    return name.strip().lower().replace(" ", "-")


def find(name: str) -> Page:
    """The one page a name means: its slug, or its short title, ignoring case and with spaces as hyphens.

    Raises:
        ConfigError: no page has that name (the message gives the closest slugs), or two have.
    """
    key = _key(name)
    if not key:
        raise ConfigError("name a TCIA collection or analysis result")
    found = [p for kind in KINDS for p in _pages(kind, slug=key)]
    listed: list[Page] = []
    if not found:
        listed = pages()
        found = [p for p in listed if _key(p.title) == key]
    if len(found) > 1:
        raise ConfigError(
            f"TCIA has {key!r} as both a collection and an analysis result ({', '.join(p.kind for p in found)}); "
            "radget cannot tell which is meant"
        )
    if not found:
        close = difflib.get_close_matches(key, [p.slug for p in listed], n=5)
        hint = f"; closest: {', '.join(close)}" if close else "; radget tcia lists them all"
        raise ConfigError(f"TCIA has no collection or analysis result named {name!r}{hint}")
    return found[0]


def _attachment_url(attachment: dict[str, Any]) -> str:
    """Where an attachment's file is served: the media record's source_url ("" when it gives none)."""
    answer = http.get_json(f"{MEDIA}/{attachment['ID']}", {"_fields": "id,source_url"})
    return str(answer.get("source_url") or "") if isinstance(answer, dict) else ""


def _kind(r: dict[str, Any]) -> str:
    """What a download record is, as far as the record alone tells: limited, aspera, nothing, series_list or file.

    For an attachment this is a reading of the listing (its guid, or "Requires TCIA Data Retriever"); the
    attachment's own URL, which _classify asks for, settles it.
    """
    if str(r.get("download_access") or "") != "Public":
        return "limited"
    attachment = r.get("download_file")
    if not isinstance(attachment, dict):
        aspera = urllib.parse.urlsplit(str(r.get("download_url") or "")).hostname == ASPERA_HOST
        return "aspera" if aspera else "nothing"
    retriever = "data retriever" in str(r.get("download_requirements") or "").lower()
    return "series_list" if retriever or str(attachment.get("guid") or "").lower().endswith(".tcia") else "file"


def _classify(r: dict[str, Any]) -> Download:
    kinds = r.get("download_type")
    types = tuple(sorted(str(t) for t in (kinds if isinstance(kinds, list) else [kinds]) if t))
    size = r.get("download_size")
    url = ""
    reason = {"limited": LIMITED, "aspera": ASPERA, "nothing": NO_FILE}.get(_kind(r), "")
    if not reason:
        url = _attachment_url(r["download_file"])
        if url.lower().endswith(".tcia"):
            reason = SERIES_LIST
        elif not url.startswith(UPLOADS):
            reason = OFF_HOST
    return Download(
        title=str(r.get("download_title") or ""),
        types=types,
        group=group_name(" ".join(types)),
        licence=str(r["data_license"]) if isinstance(r.get("data_license"), str) else "",
        access=str(r.get("download_access") or ""),
        date_updated=str(r.get("date_updated") or ""),
        stated_size=f"{size} {r.get('download_size_unit') or ''}".strip() if isinstance(size, str) and size else "",
        file_name=url.rsplit("/", 1)[-1],
        url=url,
        link=str(r.get("download_url") or "") if reason == ASPERA else "",
        fetched=not reason,
        reason=reason,
    )


def downloads(page: Page) -> list[Download]:
    """A page's downloads in TCIA's order, each classified (one request per public attachment, no file asked)."""
    ids = list(page.download_ids)
    found: dict[int, dict[str, Any]] = {}
    for k in range(0, len(ids), PER_PAGE):
        chunk = ",".join(str(i) for i in ids[k : k + PER_PAGE])
        found.update({int(r["id"]): r for r in records("downloads", include=chunk, _fields=DOWNLOAD_FIELDS)})
    return [_classify(found[i]) for i in ids if i in found]


def with_size(d: Download) -> tuple[Download, int | None]:
    """A download and the size of its file (a HEAD request to TCIA's host only; None when TCIA gives none).

    A file that redirects to another host, or that TCIA answers for with a client error (HTTP 404, say) or a
    refusal, comes back not fetched, with that reason; an error that is no definite answer is raised.
    """
    if not d.fetched:
        return d, None
    try:
        return d, http.content_length(d.url, hosts=(HOST,))
    except HostNotAllowed:
        return replace(d, fetched=False, reason=REDIRECTED), None
    except AccessRefused:
        return replace(d, fetched=False, reason=REFUSED), None
    except SourceError as e:
        if isinstance(e, RateLimited) or e.code is None or not 400 <= e.code < 500:
            raise
        return replace(d, fetched=False, reason=f"TCIA answers HTTP {e.code} for the file"), None


def current_release() -> str:
    """TCIA has no numbered releases: manifests are named by the UTC date they were built."""
    return provenance.utc_date()


def terms(found: list[Download]) -> str:
    """The terms of some downloads that need an explicit confirmation before a download, or "" for none."""
    return licence_terms("TCIA", Counter(d.licence for d in found), "file(s)")


def nothing_to_fetch(page: Page, fetched: int, left: list[Download], patterns: tuple[str, ...]) -> RadgetError:
    """The error for a page none of whose files is selected: what it has instead, and how to get that."""
    if fetched:
        return RadgetError(
            f"no file of TCIA's {page.kind} {page.slug} matches {', '.join(patterns)}: it has {fetched} fetched "
            f"file(s); radget tcia {page.slug} --files lists them"
        )
    counts = Counter(d.reason for d in left)
    has = "; ".join(f"{n} x {reason}" for reason, n in sorted(counts.items())) or "no downloads"
    series = SERIES_LIST in counts and page.kind == "collection"
    hint = f'; for its series: radget tcia "{page.title}" --download' if series else ""
    return RadgetError(f"TCIA's {page.kind} {page.slug} has no file that radget fetches ({has}){hint}")


def check_pins(ds_id: str, comp: Companion, found: list[tuple[Download, int]]) -> None:
    """Raise unless a registered companion's page holds exactly its pinned files, under the licences it names."""
    held = {d.file_name: size for d, size in found}
    pinned = {f.name: f.bytes for f in comp.files}
    changes = [f"{name} is new on the page" for name in sorted(set(held) - set(pinned))]
    changes += [f"{name} is pinned but not among the page's fetched files" for name in sorted(set(pinned) - set(held))]
    changes += [
        f"{name} is {held[name]} bytes, pinned at {pinned[name]}"
        for name in sorted(set(held) & set(pinned))
        if held[name] != pinned[name]
    ]
    if changes:
        raise RadgetError(
            f"TCIA's page {comp.accession} differs from its pins: {'; '.join(changes)}; review it, then update "
            f"files in [[datasets.{ds_id}.companions]]"
        )
    check_licence(comp.accession, [d for d, _ in found], comp.licence)


def check_licence(slug: str, found: list[Download], licence: str) -> None:
    """Raise when TCIA states a licence, for some downloads of a page, that their registry entry does not name."""
    unnamed = sorted({d.licence for d in found if d.licence and d.licence.lower() not in licence.lower()})
    if unnamed:
        raise RadgetError(
            f"TCIA states licence {', '.join(unnamed)} for files of {slug}, but the registry says {licence!r}; "
            "review the entry before fetching"
        )


def check_confirm(ds_id: str, slug: str, found: list[Download], confirm: str) -> None:
    """Raise when downloads of a page are under terms to confirm, and the entry that names them has no confirm."""
    asks = terms(found)
    if asks and not confirm:
        raise ConfigError(
            f"TCIA's page {slug}: {asks}, but its entry in [datasets.{ds_id}] has no confirm; "
            "add the terms to confirm, so a download asks for them"
        )


def describe(page: Page) -> dict[str, str]:
    """What a manifest records of a page: what it is, its DOI, its version and when it last changed."""
    return {"kind": page.kind, "doi": page.doi, "version": page.version, "date_updated": page.date_updated}


def page_files(ds_id: str, comp: Companion) -> tuple[Page, list[tuple[Download, int]], list[Download]]:
    """A companion's page, its selected files with their sizes, and the downloads left out.

    Raises:
        ConfigError: the accession is not the page's slug.
        SourceError: TCIA gives no size for a file.
        RadgetError: two files share a name, a pinned page changed, or no file is selected.
    """
    page = find(comp.accession)
    if page.slug != comp.accession:
        raise ConfigError(f"TCIA's page for {comp.accession!r} has the slug {page.slug!r}: name it by that slug")
    by_url: dict[str, tuple[Download, int]] = {}
    left = []
    for listed in downloads(page):
        if listed.fetched and listed.url in by_url:
            continue  # the same file attached to two downloads is one file
        d, size = with_size(listed)
        if not d.fetched:
            left.append(d)
        elif not size:  # verification compares sizes, so a file of unknown size could never pass
            raise SourceError(f"TCIA gave no size for {page.slug} {d.file_name}; try again later")
        else:
            by_url[d.url] = (d, size)
    found = list(by_url.values())
    names = [d.file_name for d, _ in found]
    twice = sorted({n for n in names if names.count(n) > 1})
    if twice:
        raise RadgetError(f"TCIA's page {page.slug} holds two files named {', '.join(twice)}; radget cannot pin them")
    fetched = len(found)
    if comp.patterns:
        found = [(d, size) for d, size in found if matches(d, comp.patterns)]
    if comp.files:
        check_pins(ds_id, comp, found)
    if not found:
        raise nothing_to_fetch(page, fetched, left, comp.patterns)
    return page, found, left


def build_manifest(
    ds: Dataset, comps: list[Companion], out: Path, *, release: str, force: bool = False
) -> dict[str, Any]:
    """The manifest of a dataset's tcia_files companions: one row per fetched file, sizes from HEAD requests.

    Raises:
        ConfigError: files under terms that need a confirmation, in a companion that has no confirm.
    """
    rows: list[dict[str, Any]] = []
    described: dict[str, dict[str, str]] = {}
    left_out: dict[str, list[dict[str, str]]] = {}
    dates: dict[str, dict[str, str]] = {}
    for comp in comps:
        page, found, left = page_files(ds.dataset_id, comp)
        check_confirm(ds.dataset_id, page.slug, [d for d, _ in found], comp.confirm)
        pins = {f.name: f.sha256 for f in comp.files}
        for d, size in found:
            oid = str(uuid.uuid5(uuid.NAMESPACE_URL, d.url))
            rows.append(
                {
                    "object_id": oid,
                    "relpath": companion_relpath(page.slug, d.group, oid),
                    "stored_name": oid + safe_ext(d.file_name),
                    "group": d.group,
                    "files": 1,
                    "bytes": size,
                    "md5": "",
                    "sha256": pins.get(d.file_name, ""),
                    "url": d.url,
                    "version": release,
                    "licence": d.licence,
                    "accession": page.slug,
                    "file_name": d.file_name,
                    "title": d.title,
                }
            )
        described[page.slug] = describe(page)
        left_out[page.slug] = [
            {
                "title": d.title,
                "reason": d.reason,
                "stated_size": d.stated_size,
                "date_updated": d.date_updated,
                **({"link": d.link} if d.link else {}),
            }
            for d in left
        ]
        # by object id: a file's published name stays in the private shards, as for the other single-file sources
        dates[page.slug] = {str(uuid.uuid5(uuid.NAMESPACE_URL, d.url)): d.date_updated for d, _ in found}
    info = summary(
        ds.dataset_id,
        "tcia_files",
        [c.accession for c in comps],
        release,
        API,
        pages=described,
        left_out=left_out,
        download_dates=dates,
        selection={c.accession: list(c.patterns) or ["*"] for c in comps},
    )
    return manifests.build(out, unique(rows), shards=1, summary=info, columns=COLUMNS, force=force)


def fetcher(release: str, opts: Any) -> FileFetcher:
    """TCIA's files download over HTTPS from TCIA's host only, checked by size and, when pinned, by sha256.

    TCIA's uploads answer HEAD with Accept-Ranges: bytes (seen on 2026-12-01), so a cut-off file is resumed; a
    server that ignores the range sends the whole file, which http.download handles by starting over.
    """
    return FileFetcher(release, resumable=True, hosts=(HOST,))


def catalog() -> list[dict[str, Any]]:
    """Every collection and analysis result of TCIA, with what kinds of downloads each has.

    The four counts are read from TCIA's listings alone (three requests for the pages, one per hundred
    downloads, none per attachment), so a series list is told by its name or by "Requires TCIA Data
    Retriever"; listing(name) gives the exact status of each download of one page.
    """
    by_id = {int(r["id"]): r for r in records("downloads", _fields=DOWNLOAD_FIELDS)}
    rows = []
    for page in sorted(pages(), key=lambda p: (list(KINDS).index(p.kind), p.slug)):
        counts = Counter(_kind(by_id[i]) for i in page.download_ids if i in by_id)
        rows.append(
            {
                "name": page.title,
                "slug": page.slug,
                "kind": page.kind,
                "doi": page.doi or None,
                "subjects": page.subjects or None,
                "date_updated": page.date_updated or None,
                "series_lists": counts["series_list"],
                "files": counts["file"],
                "aspera_packages": counts["aspera"],
                "limited": counts["limited"],
            }
        )
    return rows


def matches(d: Download, patterns: tuple[str, ...]) -> bool:
    """Whether a fetched download's file name matches one of the names or glob patterns."""
    return any(fnmatchcase(d.file_name, p) for p in patterns)


def listing(name: str, patterns: tuple[str, ...] = ("*",)) -> list[dict[str, Any]]:
    """Every download of one page: what it is, its file and size, its licence and access, fetched or why not.

    patterns narrow the fetched files by name; what is not fetched is always listed.
    """
    page = find(name)
    rows = []
    for listed in downloads(page):
        d, size = with_size(listed)
        if d.fetched and not matches(d, patterns):
            continue
        rows.append(
            {
                "page": page.slug,
                "kind": page.kind,
                "title": d.title,
                "type": "; ".join(d.types),
                "file": d.file_name or None,
                "bytes": size,
                "stated_size": d.stated_size or None,
                "licence": d.licence or None,
                "access": d.access or None,
                "date_updated": d.date_updated or None,
                "link": d.link or None,
                "status": "fetched" if d.fetched else "not fetched",
                "reason": d.reason or None,
            }
        )
    return rows
