"""TCIA's plain files, published beside its DICOM series: the tcia_files companion source.

- radget.sources.tcia_site reads the pages and their downloads. An accession is a page's
  slug, and the build date names a manifest.
- TCIA publishes no checksums. So a registered companion pins each file by name, size and
  sha256. A new, missing or resized file stops the build. Another sha256 is refused at
  download.
- An ad hoc companion pins nothing and takes the page as it is. The ledger then records
  each sha256.
"""

from __future__ import annotations

from collections import Counter
from pathlib import Path
from typing import Any, NamedTuple

from radget import provenance
from radget.cohort import manifests
from radget.cohort.layout import companion_relpath
from radget.errors import ConfigError, RadgetError, SourceError
from radget.registry import Companion, Dataset
from radget.sources.common import (
    FileFetcher,
    licence_terms,
    manifest_row,
    safe_ext,
    summary,
    unique,
    url_object_id,
)
from radget.sources.tcia_site import (
    API,
    DOWNLOAD_FIELDS,
    HOST,
    KINDS,
    SERIES_LIST,
    Download,
    Page,
    download_kind,
    downloads,
    find,
    matches,
    pages,
    records,
    with_size,
)

COLUMNS = [*manifests.COLUMNS, "accession", "file_name", "title"]
EVERY_FILE = ("*",)  # the pattern that matches any file name

FETCHED = True  # radget lists and downloads this source's files
LINKS = False  # its manifests carry no cases.csv: these files are not keyed by patient
PUBLIC_NAMES = True  # published file names: a page of TCIA's site lists them


# ----------------------------------------------------------------------
# Terms and checks against the registry
# ----------------------------------------------------------------------


def current_release() -> str:
    """Today's UTC date, which names a manifest: TCIA has no numbered releases."""
    return provenance.utc_date()


def terms(found: list[Download]) -> str:
    """The terms of these downloads that a user has to confirm, or "" when there are none."""
    return licence_terms("TCIA", Counter(download.licence for download in found), "file(s)")


def nothing_to_fetch(
    page: Page, fetched: int, left: list[Download], patterns: tuple[str, ...]
) -> RadgetError:
    """The error for a page with no selected file: what it has, and how to get that.

    Args:
        page: the page.
        fetched: how many files radget could fetch from it, whatever the patterns.
        left: the downloads radget does not fetch.
        patterns: the names or glob patterns asked for.
    """
    if fetched:
        return RadgetError(
            f"no file of TCIA's {page.kind} {page.slug} matches {', '.join(patterns)}: "
            f"it has {fetched} fetched "
            f"file(s); radget tcia {page.slug} --files lists them"
        )
    counts = Counter(download.reason for download in left)
    listed = "; ".join(f"{count} x {reason}" for reason, count in sorted(counts.items()))
    has = listed or "no downloads"
    series = SERIES_LIST in counts and page.kind == "collection"
    hint = f'; for its series: radget tcia "{page.title}" --download' if series else ""
    return RadgetError(
        f"TCIA's {page.kind} {page.slug} has no file that radget fetches ({has}){hint}"
    )


def check_pins(ds_id: str, comp: Companion, found: list[tuple[Download, int]]) -> None:
    """Raise unless a companion's page holds exactly its pinned files and licences."""
    held = {download.file_name: size for download, size in found}
    pinned = {pin.name: pin.bytes for pin in comp.files}
    changes = [f"{name} is new on the page" for name in sorted(set(held) - set(pinned))]
    changes += [
        f"{name} is pinned but not among the page's fetched files"
        for name in sorted(set(pinned) - set(held))
    ]
    changes += [
        f"{name} is {held[name]} bytes, pinned at {pinned[name]}"
        for name in sorted(set(held) & set(pinned))
        if held[name] != pinned[name]
    ]
    if changes:
        raise RadgetError(
            f"TCIA's page {comp.accession} differs from its pins: {'; '.join(changes)}; "
            "review it, then update "
            f"files in [[datasets.{ds_id}.companions]]"
        )
    check_licence(comp.accession, [download for download, _ in found], comp.licence)


def check_licence(slug: str, found: list[Download], licence: str) -> None:
    """Raise when TCIA states a licence that the registry entry does not name."""
    unnamed = sorted(
        {
            download.licence
            for download in found
            if download.licence and download.licence.lower() not in licence.lower()
        }
    )
    if unnamed:
        raise RadgetError(
            f"TCIA states licence {', '.join(unnamed)} for files of {slug}, "
            f"but the registry says {licence!r}; "
            "review the entry before fetching"
        )


def check_confirm(ds_id: str, slug: str, found: list[Download], confirm: str) -> None:
    """Raise when downloads need a confirmation that their entry does not ask for."""
    asks = terms(found)
    if asks and not confirm:
        raise ConfigError(
            f"TCIA's page {slug}: {asks}, but its entry in [datasets.{ds_id}] has no confirm; "
            "add the terms to confirm, so a download asks for them"
        )


def describe(page: Page) -> dict[str, str]:
    """What a manifest records of a page: kind, DOI, version and date of last change."""
    return {
        "kind": page.kind,
        "doi": page.doi,
        "version": page.version,
        "date_updated": page.date_updated,
    }


# ----------------------------------------------------------------------
# Manifest and fetcher
# ----------------------------------------------------------------------


class PageFiles(NamedTuple):
    """A companion's page, the files it takes from it and the downloads that are not fetched."""

    page: Page
    found: list[tuple[Download, int]]  # each selected download with the size of its file
    left_out: list[Download]


def page_files(ds_id: str, comp: Companion) -> PageFiles:
    """A companion's page, the files it selects with their sizes, and the downloads left out.

    Raises:
        ConfigError: the accession is not the page's slug.
        SourceError: TCIA gives no size for a file.
        RadgetError: two files share a name, a pinned page has changed, or no file is selected.
    """
    page = find(comp.accession)
    if page.slug != comp.accession:
        raise ConfigError(
            f"TCIA's page for {comp.accession!r} has the slug {page.slug!r}: name it by that slug"
        )
    found, left = _sized_downloads(page)
    _require_distinct_names(page, found)
    fetched = len(found)
    if comp.patterns:
        found = [(download, size) for download, size in found if matches(download, comp.patterns)]
    if comp.files:
        check_pins(ds_id, comp, found)
    if not found:
        raise nothing_to_fetch(page, fetched=fetched, left=left, patterns=comp.patterns)
    return PageFiles(page, found, left)


def _sized_downloads(page: Page) -> tuple[list[tuple[Download, int]], list[Download]]:
    """The fetched files of a page with their sizes, and the downloads left out."""
    by_url: dict[str, tuple[Download, int]] = {}
    left = []
    for listed in downloads(page):
        if listed.fetched and listed.url in by_url:
            continue  # the same file attached to two downloads is one file
        download, size = with_size(listed)
        if not download.fetched:
            left.append(download)
        elif not size:  # verification compares sizes, so a file of unknown size could never pass
            raise SourceError(
                f"TCIA gave no size for {page.slug} {download.file_name}; try again later"
            )
        else:
            by_url[download.url] = (download, size)
    return list(by_url.values()), left


def _require_distinct_names(page: Page, found: list[tuple[Download, int]]) -> None:
    """Raise when two files share a name, because pins name files."""
    names = [download.file_name for download, _ in found]
    twice = sorted({name for name in names if names.count(name) > 1})
    if twice:
        raise RadgetError(
            f"TCIA's page {page.slug} holds two files named {', '.join(twice)}; "
            "radget cannot pin them"
        )


def build_manifest(
    ds: Dataset, comps: list[Companion], out: Path, *, release: str, force: bool = False
) -> dict[str, Any]:
    """Write the manifest of companions, one row per fetched file of their pages.

    Sizes come from HEAD requests. summary.json lists the downloads left out, with the reason.
    File names stay in the private shards. See radget.sources for the arguments.

    Raises:
        ConfigError: some files need a confirmation and their companion has no confirm.
        RadgetError: as page_files raises it.
    """
    rows: list[dict[str, Any]] = []
    described: dict[str, dict[str, str]] = {}
    left_out: dict[str, list[dict[str, str]]] = {}
    dates: dict[str, dict[str, str]] = {}
    for companion in comps:
        page, found, left = page_files(ds.dataset_id, companion)
        downloads_taken = [download for download, _ in found]
        check_confirm(
            ds_id=ds.dataset_id,
            slug=page.slug,
            found=downloads_taken,
            confirm=companion.confirm,
        )
        pinned_sha256 = {pin.name: pin.sha256 for pin in companion.files}
        for download, size in found:
            pinned = pinned_sha256.get(download.file_name, "")
            rows.append(_row(page, download, size=size, sha256=pinned, release=release))
        described[page.slug] = describe(page)
        left_out[page.slug] = [_left_out_record(download) for download in left]
        # Keyed by object id, so that published file names stay in the private shards.
        dates[page.slug] = {
            url_object_id(download.url): download.date_updated for download in downloads_taken
        }
    info = summary(
        ds_id=ds.dataset_id,
        source="tcia_files",
        accessions=[companion.accession for companion in comps],
        release=release,
        api=API,
        pages=described,
        left_out=left_out,
        download_dates=dates,
        selection={
            companion.accession: list(companion.patterns or EVERY_FILE) for companion in comps
        },
    )
    return manifests.build(out, unique(rows), shards=1, summary=info, columns=COLUMNS, force=force)


def _row(page: Page, download: Download, *, size: int, sha256: str, release: str) -> dict[str, Any]:
    """The manifest row of one file of a page. sha256 is the pinned one, or ""."""
    file_id = url_object_id(download.url)
    return manifest_row(
        object_id=file_id,
        relpath=companion_relpath(page.slug, download.group, file_id),
        stored_name=file_id + safe_ext(download.file_name),
        group=download.group,
        size=size,
        sha256=sha256,
        url=download.url,
        version=release,
        licence=download.licence,
        accession=page.slug,
        file_name=download.file_name,
        title=download.title,
    )


def _left_out_record(download: Download) -> dict[str, str]:
    """What summary.json says of a download that is not fetched."""
    record = {
        "title": download.title,
        "reason": download.reason,
        "stated_size": download.stated_size,
        "date_updated": download.date_updated,
    }
    if download.link:
        record["link"] = download.link
    return record


def fetcher(release: str, opts: Any) -> FileFetcher:
    """The downloader of TCIA's files: from TCIA's host only, checked by size and pinned sha256.

    TCIA's uploads serve byte ranges, so a cut-off file is resumed. A server that ignores the
    range sends the whole file, and http.download then starts over.
    """
    return FileFetcher(release, resumable=True, hosts=(HOST,))


# ----------------------------------------------------------------------
# Listings
# ----------------------------------------------------------------------


def catalog() -> list[dict[str, Any]]:
    """Every collection and analysis result of TCIA, with its number of downloads of each kind.

    Only TCIA's listings are read: three requests for the pages and one per hundred downloads,
    none per attachment. So a series list is recognised by its name, or by "Requires TCIA Data
    Retriever". listing(name) gives the exact status of each download of one page.
    """
    by_id = {int(record["id"]): record for record in records("downloads", _fields=DOWNLOAD_FIELDS)}
    rows = []
    for page in sorted(pages(), key=lambda page: (list(KINDS).index(page.kind), page.slug)):
        counts = Counter(download_kind(by_id[i]) for i in page.download_ids if i in by_id)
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


def listing(name: str, patterns: tuple[str, ...] = EVERY_FILE) -> list[dict[str, Any]]:
    """Every download of one page: file, size, licence, access, and why it is not fetched.

    patterns narrow the fetched files by name. The others are always listed.
    """
    page = find(name)
    rows = []
    for listed in downloads(page):
        download, size = with_size(listed)
        if download.fetched and not matches(download, patterns):
            continue
        rows.append(
            {
                "page": page.slug,
                "kind": page.kind,
                "title": download.title,
                "type": "; ".join(download.types),
                "file": download.file_name or None,
                "bytes": size,
                "stated_size": download.stated_size or None,
                "licence": download.licence or None,
                "access": download.access or None,
                "date_updated": download.date_updated or None,
                "link": download.link or None,
                "status": "fetched" if download.fetched else "not fetched",
                "reason": download.reason or None,
            }
        )
    return rows
