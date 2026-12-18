"""TCIA's site API: its collections and analysis results, and what each download of them is.

A download is fetched only if its access is Public and its attachment is a file in TCIA's
own uploads folder. A .tcia series list is not fetched: radget tcia <collection> and IDC
fetch those series. Every other download is named with its reason. Files are asked for on
TCIA's host only, redirects included.
"""

from __future__ import annotations

import difflib
import re
import urllib.parse
from dataclasses import dataclass, replace
from fnmatch import fnmatchcase
from typing import Any, NamedTuple

from radget.errors import (
    AccessRefused,
    ConfigError,
    HostNotAllowed,
    RateLimited,
    SourceError,
)
from radget.fetching import http
from radget.sources.common import slug as group_name

# The site's REST API (WordPress):
#   API/collections        slug, collection_short_title, collection_doi, collection_downloads (ids),
#                          version_number, ...
#   API/analysis-results   slug, result_short_title, result_doi, result_downloads (ids),
#                          version_number, ...
#   API/downloads          download_title, download_type, download_access, data_license,
#                          download_file (an attachment), download_url (IBM Aspera links),
#                          download_size
#   MEDIA/<id>             source_url: where an attachment's file is served
# Listings take slug, include (ids), _fields, per_page (at most 100) and page. The answer's
# X-WP-TotalPages header says how many pages there are.
SITE = "https://www.cancerimagingarchive.net"
HOST = "www.cancerimagingarchive.net"
API = f"{SITE}/api/v1"
MEDIA = f"{SITE}/api/wp/v2/media"
UPLOADS = f"{SITE}/wp-content/uploads/"
ASPERA_HOST = "faspex.cancerimagingarchive.net"
PER_PAGE = 100
LIMITED = "limited access: needs a TCIA licence agreement or NIH controlled-access approval"
# Licences under which TCIA serves nothing openly, whatever a record's download_access says: on
# 2026-12-17 TCIA marked the images of S0819, CALGB50303 and eight other NCTN trials "Public" under
# the first two. The TCIA ones are matched whole, so "TCIA No Commercial Limited" (one record,
# marked Public) is left to its marking.
CONTROLLED_LICENCE = re.compile(
    r"NIH Controlled Data Access|NCTN/NCORP Data Archive|^TCIA Restricted$|^TCIA Limited$"
)
ASPERA = "IBM Aspera package: fetched only with --aspera, through IBM's ascli"
SERIES_LIST = "DICOM series list: fetch its series with radget tcia <collection> or from IDC"
OFF_HOST = "attachment is not on TCIA's host"
REDIRECTED = "redirects to another host"
NO_FILE = "no file attached"
REFUSED = "TCIA refuses access to the file"


class _Kind(NamedTuple):
    """Where the pages of one kind are listed, and the fields of their records that differ."""

    route: str
    title_field: str  # the short title
    doi_field: str
    downloads_field: str  # the ids of the page's downloads


KINDS = {
    "collection": _Kind(
        route="collections",
        title_field="collection_short_title",
        doi_field="collection_doi",
        downloads_field="collection_downloads",
    ),
    "analysis result": _Kind(
        route="analysis-results",
        title_field="result_short_title",
        doi_field="result_doi",
        downloads_field="result_downloads",
    ),
}
DOWNLOAD_FIELDS = (
    "id,slug,download_title,download_type,download_access,data_license,download_file,download_url,"
    "download_size,download_size_unit,download_requirements,date_updated"
)


# ----------------------------------------------------------------------
# Pages
# ----------------------------------------------------------------------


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
    """One download of a page, with whether radget fetches it."""

    title: str
    types: tuple[str, ...]  # TCIA's download types, sorted
    group: str  # the types as a folder name: "clinical_data", "clinical_data_image_annotations"
    licence: str  # "" when TCIA states none
    access: str
    date_updated: str
    stated_size: str  # such as "36 kb", "" when TCIA states none
    file_name: str  # the last part of url, "" unless its attachment was looked up
    url: str  # the attachment's source_url, "" unless its attachment was looked up
    # where TCIA points for a download radget does not fetch (an Aspera package's link), else ""
    link: str
    fetched: bool
    reason: str  # "" when fetched, else why not


def records(route: str, **params: str) -> list[dict[str, Any]]:
    """Every record of a listing route, from all its pages.

    Raises:
        SourceError: TCIA answered with something other than a list, such as an error object,
            or gave no page count for a full page.
    """
    found: list[dict[str, Any]] = []
    number = 1
    while True:
        asked = {**params, "per_page": str(PER_PAGE), "page": str(number)}
        body, headers = http.get_json_headers(f"{API}/{route}", asked)
        if not isinstance(body, list):
            raise SourceError(
                f"TCIA's {route} listing answered with {type(body).__name__}, not a list"
            )
        found.extend(body)
        page_count = headers.get("x-wp-totalpages")
        # A full page and no count: more may follow, and radget will not guess.
        if page_count is None and len(body) >= PER_PAGE:
            raise SourceError(
                f"TCIA's {route} listing gave no page count (X-WP-TotalPages) for a full page"
            )
        if number >= int(page_count or 1):
            return found
        number += 1


def _pages(kind: str, **params: str) -> list[Page]:
    """The pages of one kind that match the parameters."""
    of_kind = KINDS[kind]
    wanted = (
        "id",
        "slug",
        of_kind.title_field,
        of_kind.doi_field,
        of_kind.downloads_field,
        "subjects",
        "date_updated",
        "version_number",
    )
    return [
        Page(
            kind=kind,
            slug=str(record["slug"]),
            title=str(record.get(of_kind.title_field) or record["slug"]),
            doi=str(record.get(of_kind.doi_field) or ""),
            version=str(record.get("version_number") or ""),
            date_updated=str(record.get("date_updated") or ""),
            subjects=str(record.get("subjects") or ""),
            download_ids=tuple(int(i) for i in (record.get(of_kind.downloads_field) or [])),
        )
        for record in records(of_kind.route, _fields=",".join(wanted), **params)
    ]


def pages() -> list[Page]:
    """Every collection and every analysis result of TCIA."""
    return [page for kind in KINDS for page in _pages(kind)]


def _as_slug(name: str) -> str:
    """A name in the form of a slug: lower case, with hyphens for spaces."""
    return name.strip().lower().replace(" ", "-")


def find(name: str) -> Page:
    """The page that a name means, by its slug or its short title.

    Case is ignored, and spaces count as hyphens.

    Raises:
        ConfigError: no page has the name (the message gives the closest slugs), or two pages
            have it.
    """
    key = _as_slug(name)
    if not key:
        raise ConfigError("name a TCIA collection or analysis result")
    found = [page for kind in KINDS for page in _pages(kind, slug=key)]
    listed: list[Page] = []
    if not found:
        listed = pages()
        found = [page for page in listed if _as_slug(page.title) == key]
    if len(found) > 1:
        raise ConfigError(
            f"TCIA has {key!r} as both a collection and an analysis result "
            f"({', '.join(page.kind for page in found)}); "
            "radget cannot tell which is meant"
        )
    if not found:
        close = difflib.get_close_matches(key, [page.slug for page in listed], n=5)
        hint = f"; closest: {', '.join(close)}" if close else "; radget tcia lists them all"
        raise ConfigError(f"TCIA has no collection or analysis result named {name!r}{hint}")
    return found[0]


# ----------------------------------------------------------------------
# Downloads
# ----------------------------------------------------------------------


def _attachment_url(attachment: dict[str, Any]) -> str:
    """The address of an attachment's file, "" when TCIA gives none."""
    answer = http.get_json(f"{MEDIA}/{attachment['ID']}", {"_fields": "id,source_url"})
    return str(answer.get("source_url") or "") if isinstance(answer, dict) else ""


def download_kind(record: dict[str, Any]) -> str:
    """What a download record says it is: limited, aspera, nothing, series_list or file.

    Limited when TCIA marks it so or its licence is a controlled-access one (CONTROLLED_LICENCE).

    For an attachment only the record is read: its guid, or "Requires TCIA Data Retriever".
    The attachment's own URL, which _classify asks for, settles it.
    """
    if str(record.get("download_access") or "") != "Public":
        return "limited"
    if CONTROLLED_LICENCE.search(str(record.get("data_license") or "")):
        return "limited"
    attachment = record.get("download_file")
    if not isinstance(attachment, dict):
        host = urllib.parse.urlsplit(str(record.get("download_url") or "")).hostname
        return "aspera" if host == ASPERA_HOST else "nothing"
    retriever = "data retriever" in str(record.get("download_requirements") or "").lower()
    if retriever or str(attachment.get("guid") or "").lower().endswith(".tcia"):
        return "series_list"
    return "file"


def _types(record: dict[str, Any]) -> tuple[str, ...]:
    """The download types of a record, sorted. TCIA gives one as text, several as a list."""
    stated = record.get("download_type")
    listed = stated if isinstance(stated, list) else [stated]
    return tuple(sorted(str(kind) for kind in listed if kind))


def _stated_size(record: dict[str, Any]) -> str:
    """The size TCIA states, such as "36 kb", or "" when it states none."""
    size = record.get("download_size")
    if isinstance(size, str) and size:
        return f"{size} {record.get('download_size_unit') or ''}".strip()
    return ""


def _classify(record: dict[str, Any]) -> Download:
    """A record as a Download. Asks for the URL of an attachment that may be fetched."""
    types = _types(record)
    url = ""
    reason = {"limited": LIMITED, "aspera": ASPERA, "nothing": NO_FILE}.get(
        download_kind(record), ""
    )
    if not reason:
        url = _attachment_url(record["download_file"])
        if url.lower().endswith(".tcia"):
            reason = SERIES_LIST
        elif not url.startswith(UPLOADS):
            reason = OFF_HOST
    return Download(
        title=str(record.get("download_title") or ""),
        types=types,
        group=group_name(" ".join(types)),
        licence=str(record["data_license"]) if isinstance(record.get("data_license"), str) else "",
        access=str(record.get("download_access") or ""),
        date_updated=str(record.get("date_updated") or ""),
        stated_size=_stated_size(record),
        file_name=url.rsplit("/", 1)[-1],
        url=url,
        link=str(record.get("download_url") or "") if reason == ASPERA else "",
        fetched=not reason,
        reason=reason,
    )


def downloads(page: Page) -> list[Download]:
    """A page's downloads in TCIA's order. Each public attachment costs one request."""
    ids = list(page.download_ids)
    found: dict[int, dict[str, Any]] = {}
    for start in range(0, len(ids), PER_PAGE):
        asked = ",".join(str(i) for i in ids[start : start + PER_PAGE])
        batch = records("downloads", include=asked, _fields=DOWNLOAD_FIELDS)
        found.update({int(record["id"]): record for record in batch})
    return [_classify(found[i]) for i in ids if i in found]


def with_size(d: Download) -> tuple[Download, int | None]:
    """A download and the size of its file, from a HEAD request to TCIA's host only.

    Returns:
        The download and its size, None when TCIA gives none. The download comes back as not
        fetched, with the reason, when its file redirects to another host, or TCIA answers
        with a refusal or a client error.

    Raises:
        SourceError: the error is no definite answer, so it may pass.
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


def matches(d: Download, patterns: tuple[str, ...]) -> bool:
    """Whether the download's file name matches one of the names or glob patterns."""
    return any(fnmatchcase(d.file_name, pattern) for pattern in patterns)
