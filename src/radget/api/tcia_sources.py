"""The TCIA source of the Python API.

It shows what TCIA holds, and fetches a collection's DICOM series or a page's plain files (the
spreadsheets, annotations and other downloads beside the series). radget.tcia is also
importable from radget.api.sources.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, NamedTuple

from radget.api import adhoc
from radget.cohort import licences, pipeline
from radget.errors import RadgetError
from radget.output import PathLike, configure, table
from radget.registry import Companion, Group
from radget.sources import tcia_site
from radget.sources.common import licence_terms

if TYPE_CHECKING:
    from radget.sources.tcia_site import Download, Page


@dataclass(frozen=True)
class _Request:
    """How a TCIA download was asked for, whether of series or of plain files."""

    dataset_id: str | None
    root: PathLike
    limit: int | None
    workers: int
    accept_licence: bool


# ----------------------------------------------------------------------
# A page's plain files
# ----------------------------------------------------------------------


class _Choice(NamedTuple):
    """What a choice of a TCIA page's plain files fetches."""

    page: Page
    files: list[Download]  # the plain files the patterns select
    packages: list[Download]  # the page's IBM Aspera packages, only with --aspera


def _choose_downloads(name: str, patterns: tuple[str, ...], aspera: bool) -> _Choice:
    """A TCIA page, the plain files the patterns select and, with aspera, its packages.

    A choice that would fetch nothing, or a pattern that matches no file, is refused.
    """
    from radget.fetching.aspera import tool
    from radget.sources import tcia_aspera, tcia_files

    page = tcia_site.find(name)
    downloads = tcia_site.downloads(page)
    wanted = [item for item in downloads if item.fetched and tcia_site.matches(item, patterns)]
    packages = tcia_aspera.packages(downloads) if aspera else []
    if aspera and not packages:
        raise RadgetError(
            f"TCIA's {page.kind} {page.slug} has no IBM Aspera package: leave --aspera out"
        )
    if packages:
        tool()  # before any write
    elif not wanted:
        raise tcia_files.nothing_to_fetch(
            page,
            sum(item.fetched for item in downloads),
            [item for item in downloads if not item.fetched],
            patterns,
        )
    if not aspera:  # a package's file names are known only once it is listed
        named = [item.file_name for item in downloads if item.fetched]
        adhoc.require_matches(
            patterns, named, f"TCIA's {page.kind} {page.slug}", f"radget tcia {page.slug} --files"
        )
    return _Choice(page, wanted, packages)


def _page_companion(
    source: str, page: Page, asked: list[Download], patterns: tuple[str, ...]
) -> Companion:
    """The companion that stands for a page's files, or for its packages."""
    from radget.sources import tcia_files

    return Companion(
        source=source,
        accession=page.slug,
        title=f"{page.title} (TCIA {page.kind})",
        licence="as TCIA states per file",
        citation=f"https://doi.org/{page.doi}" if page.doi else "see the source",
        dois=(page.doi,) if page.doi else (),
        patterns=patterns,
        confirm=tcia_files.terms(asked),
    )


def _fetch_plain_files(
    name: str, patterns: tuple[str, ...], *, aspera: bool, request: _Request
) -> dict[str, Any]:
    """Fetch a page's plain files, with aspera its packages' files too, as an ad-hoc dataset."""
    choice = _choose_downloads(name, patterns, aspera)
    page = choice.page
    companions = tuple(
        _page_companion(source, page, asked, patterns)
        for source, asked in (("tcia_files", choice.files), ("tcia_aspera", choice.packages))
        if asked
    )
    ds = adhoc.define(
        "tcia_files",
        page.slug,
        dataset_id=request.dataset_id,
        groups=(),
        download=(),
        companions=companions,
    )
    # Confirm before any write.
    licences.confirm_all(ds.dataset_id, licences.companion_terms(ds), request.accept_licence)
    return adhoc.fetch_companions(
        ds,
        root=request.root,
        limit=request.limit,
        workers=request.workers,
        accept_licence=request.accept_licence,
        selection={page.slug: list(patterns)},
    )


# ----------------------------------------------------------------------
# DICOM series
# ----------------------------------------------------------------------


def _fetch_dicom_series(
    collection: str,
    series: list[dict[str, Any]],
    rows: list[dict[str, Any]],
    *,
    groups: str | list[str] | None,
    request: _Request,
) -> dict[str, Any]:
    """Fetch a collection's series in the named modality groups (default: all).

    series is TCIA's list of them, and rows is the same series counted by modality.
    """
    modality_groups = tuple(
        Group(str(row["modality"]).lower(), modalities=(str(row["modality"]),)) for row in rows
    )
    ds = adhoc.define(
        "tcia", collection, dataset_id=request.dataset_id, groups=modality_groups, download=()
    )
    names = ds.select_groups(groups or [group.name for group in modality_groups])
    chosen = [ds.group(name) for name in names]
    stated = Counter(
        str(record.get("LicenseName") or "")
        for record in series
        if any(group.holds(str(record.get("Modality")), None) for group in chosen)
    )
    return adhoc.fetch_series(
        ds,
        groups=names,
        terms=licence_terms("TCIA", stated, "series"),
        accept_licence=request.accept_licence,
        limit=request.limit,
        workers=request.workers,
        root=request.root,
    )


# ----------------------------------------------------------------------
# The source function
# ----------------------------------------------------------------------


def tcia(
    collection: str | None = None,
    download: bool = False,
    groups: str | list[str] | None = None,
    dataset_id: str | None = None,
    root: PathLike = None,
    limit: int | None = None,
    workers: int = pipeline.Options.workers,
    files: str | list[str] | None = None,
    accept_licence: bool = False,
    aspera: bool = False,
    json: bool = False,
    out: PathLike = None,
    verbose: bool = True,
) -> Any:
    """What TCIA holds: all of it, a collection's DICOM series, or one page's plain files.

    download, dataset_id, root, json, out, verbose and the return value are described in
    radget.api. download fetches the series, or with files the plain files.

    Args:
        collection: a collection name, or with files also an analysis result (slug or short
            title). None lists every TCIA collection and analysis result.
        groups: with download, modality groups in lower case (default: all).
        limit: pilot: only the first N series or files.
        workers: downloads in parallel.
        files: the page's other downloads instead of its series: "*", or names and glob
            patterns.
        accept_licence: confirm a licence other than CC BY, or none.
        aspera: with files, also the files in the page's IBM Aspera packages, through the ascli
            you installed.

    Raises:
        RadgetError: the request cannot be carried out, or terms need confirmation.
    """
    configure(verbose)
    from radget.sources import tcia as tcia_source
    from radget.sources import tcia_aspera, tcia_files

    if aspera and files is None:
        raise RadgetError(
            "--aspera goes with --files: it adds the files in the page's IBM Aspera packages"
        )
    if collection is None:
        if download or files is not None:
            raise RadgetError("name a TCIA collection or analysis result")
        return table(tcia_files.catalog(), json, out)
    request = _Request(
        dataset_id=dataset_id,
        root=root,
        limit=limit,
        workers=workers,
        accept_licence=accept_licence,
    )
    if files is not None:
        patterns = adhoc.split_items(files) or ("*",)
        if not download:
            listed = tcia_files.listing(collection, patterns)
            if aspera:
                listed = tcia_aspera.listing(listed, patterns)
            return table(listed, json, out)
        return _fetch_plain_files(collection, patterns, aspera=aspera, request=request)
    series = tcia_source.public_series(collection)
    rows = tcia_source.counts(collection, series)
    if not download:
        return table(rows, json, out)
    return _fetch_dicom_series(collection, series, rows, groups=groups, request=request)
