"""The files inside the IBM Aspera packages of a TCIA page, fetched with the user's ascli.

- Packages hold the images of a dataset that TCIA publishes only this way. They are also a
  companion source beside other images (radget tcia <name> --files --aspera).
- A manifest lists one row per file. Files are fetched in batches, one run of ascli each
  (radget.fetching.aspera), then checked against their listed size and hashed. Aspera
  gives no checksum, so the ledger's sha256 is the first record of one.
- A registry entry names packages by title, file count and bytes, never by file name,
  because names can hold subject ids. A page whose packages differ stops the build.
"""

from __future__ import annotations

import contextlib
import os
import shutil
import threading
import time
import uuid
from collections import Counter
from collections.abc import Sequence
from fnmatch import fnmatchcase
from pathlib import Path, PurePosixPath
from typing import Any

from radget.cohort import manifests
from radget.cohort.layout import companion_relpath, object_relpath
from radget.errors import AccessRefused, ConfigError, RadgetError, SourceError
from radget.fetching import aspera
from radget.fetching.placement import Placed, TransferFailed, stored_path
from radget.hashing import sha256
from radget.registry import Companion, Dataset, Package
from radget.sources import tcia_files, tcia_site
from radget.sources.common import (
    FileFetcher,
    manifest_row,
    safe_ext,
    summary,
    unique,
    url_object_id,
)
from radget.sources.tcia_site import Download

Row = dict[str, Any]

FETCHED = True
LINKS = False
PUBLIC_NAMES = False  # a package's files are often named by subject

# ascli puts files in a folder of its run under STAGING, and they are then moved into place.
STAGING = ".received"
# A folder unchanged for this many seconds is left over from a run that was killed.
ABANDONED = 86_400
# One run of ascli fetches at most this many files and bytes. A larger file comes alone. An
# interrupted run loses at most one batch.
BATCH_FILES, BATCH_BYTES = 100, 1_000_000_000

current_release = tcia_files.current_release


# ----------------------------------------------------------------------
# Packages and their files
# ----------------------------------------------------------------------


def packages(found: list[Download]) -> list[Download]:
    """The Aspera packages among the downloads of a page."""
    return [download for download in found if download.reason == tcia_site.ASPERA]


def files(link: str, patterns: tuple[str, ...]) -> list[aspera.PackageFile]:
    """The files of a package whose base name matches one of the names or glob patterns."""
    return [
        package_file
        for package_file in aspera.package_files(link)
        if any(fnmatchcase(PurePosixPath(package_file.path).name, pattern) for pattern in patterns)
    ]


def object_id(link: str, path: str) -> str:
    """The id of one file of a package: uuid5 of the package's id and the file's path in it.

    A new link to the same package gives the same id.
    """
    url = (
        f"https://{tcia_site.ASPERA_HOST}/aspera/faspex/packages/"
        f"{aspera.package_id(link)}/{path.lstrip('/')}"
    )
    return url_object_id(url)


def listing(rows: list[dict[str, Any]], patterns: tuple[str, ...]) -> list[dict[str, Any]]:
    """The rows of tcia_files.listing, with each package shown by what matches in it.

    A package row gets the number and bytes of its matching files. A package with no matching
    file is left out.
    """
    listed = []
    for row in rows:
        if row["reason"] != tcia_site.ASPERA:
            listed.append(row)
            continue
        found = files(row["link"], patterns)
        if found:
            size = sum(package_file.bytes for package_file in found)
            reason = f"IBM Aspera package: {len(found)} file(s), fetched with ascli"
            listed.append({**row, "bytes": size, "status": "fetched", "reason": reason})
    return listed


def pinned_release(ds: Dataset) -> str | None:
    """None: a package has no release, so the build date names a manifest."""
    return None


def review(
    ds_id: str, page: tcia_site.Page, found: list[Download], pins: Sequence[Package], licence: str
) -> None:
    """Raise unless the packages of a page are those an entry names, under its licence.

    Args:
        ds_id: the dataset's id.
        page: the TCIA page.
        found: the page's packages.
        pins: the packages the registry entry names.
        licence: the entry's licence.

    Raises:
        RadgetError: a package is new, gone or listed twice, or has another licence.
    """
    held = Counter(download.title for download in found)
    named = {pin.title for pin in pins}
    changes = [f"{title!r} is new on the page" for title in sorted(set(held) - named)]
    changes += [f"{title!r} is gone" for title in sorted(named - set(held))]
    changes += [
        f"{title!r} is there {count} times" for title, count in sorted(held.items()) if count > 1
    ]
    if changes:
        raise RadgetError(
            f"the IBM Aspera packages of TCIA's page {page.slug} differ from the registry's: "
            f"{'; '.join(changes)}; "
            f"review them, then update packages in [datasets.{ds_id}]"
        )
    tcia_files.check_licence(page.slug, found, licence)


def reviewed_files(ds_id: str, d: Download, pin: Package) -> list[aspera.PackageFile]:
    """The files of a package, after checking their number and bytes against the entry.

    Raises:
        RadgetError: the package is not as large as when it was registered.
    """
    found = files(d.link, tcia_files.EVERY_FILE)
    size = sum(package_file.bytes for package_file in found)
    if (len(found), size) != (pin.files, pin.bytes):
        raise RadgetError(
            f"TCIA's package {d.title!r} holds {len(found)} file(s), {size} bytes, "
            f"not {pin.files} file(s), {pin.bytes} bytes as when it was registered; "
            f"review it, then update packages in [datasets.{ds_id}]"
        )
    return found


# ----------------------------------------------------------------------
# Manifests
# ----------------------------------------------------------------------


def _row(
    download: Download,
    package_file: aspera.PackageFile,
    *,
    file_id: str,
    accession: str,
    group: str,
    relpath: str,
    release: str,
) -> Row:
    """The manifest row of one file of a package. accession is the slug of its page."""
    return manifest_row(
        object_id=file_id,
        relpath=relpath,
        stored_name=file_id + safe_ext(package_file.path),
        group=group,
        size=package_file.bytes,
        url=download.link,
        version=release,
        licence=download.licence,
        accession=accession,
        file_name=package_file.path,
        title=download.title,
    )


def build_images(
    ds: Dataset, out: Path, *, groups: list[str], shards: int, release: str, force: bool = False
) -> dict[str, Any]:
    """Write the manifest of a dataset whose images are in a page's packages, one row per file.

    See radget.sources for the arguments.

    Raises:
        RadgetError: the page's packages are not those of the dataset's groups, or one has
            changed. Also when more than one shard is asked for: each shard would open its own
            connections, and TCIA's server takes few.
    """
    if shards != 1:
        raise RadgetError(
            f"{ds.dataset_id}: files of IBM Aspera packages are fetched as one shard, not {shards}"
        )
    page = tcia_site.find(ds.accession)
    found = packages(tcia_site.downloads(page))
    pins = {pin.title: (group.name, pin) for group in ds.groups for pin in group.packages}
    review(
        ds_id=ds.dataset_id,
        page=page,
        found=found,
        pins=[pin for _, pin in pins.values()],
        licence=ds.licence,
    )
    tcia_files.check_confirm(ds_id=ds.dataset_id, slug=page.slug, found=found, confirm=ds.confirm)
    rows = []
    for download in found:
        group_name, pin = pins[download.title]
        if group_name not in groups:
            continue
        for package_file in reviewed_files(ds.dataset_id, download, pin):
            file_id = object_id(download.link, package_file.path)
            row = _row(
                download,
                package_file,
                file_id=file_id,
                accession=page.slug,
                group=group_name,
                relpath=object_relpath(group_name, file_id),
                release=release,
            )
            rows.append(row)
    info = summary(
        ds_id=ds.dataset_id,
        source="tcia_aspera",
        accessions=[page.slug],
        release=release,
        api=tcia_site.API,
        pages={page.slug: tcia_files.describe(page)},
        groups=groups,
        selection=ds.selection(groups),
    )
    return manifests.build(
        out,
        unique(rows),
        shards=1,
        summary=info,
        columns=tcia_files.COLUMNS,
        force=force,
        companions=False,
    )


def build_manifest(
    ds: Dataset, comps: list[Companion], out: Path, *, release: str, force: bool = False
) -> dict[str, Any]:
    """Write the manifest of companions whose files are in packages, one row per file.

    A companion's accession is the slug of its page. See radget.sources for the arguments.

    Raises:
        RadgetError: no file matches a companion's patterns, or the packages of a registered
            companion are not those it names.
    """
    rows: list[Row] = []
    described = {}
    for companion in comps:
        page, selected = _companion_files(ds.dataset_id, companion)
        for download, package_file in selected:
            file_id = object_id(download.link, package_file.path)
            row = _row(
                download,
                package_file,
                file_id=file_id,
                accession=page.slug,
                group=download.group,
                relpath=companion_relpath(page.slug, download.group, file_id),
                release=release,
            )
            rows.append(row)
        described[page.slug] = tcia_files.describe(page)
    info = summary(
        ds_id=ds.dataset_id,
        source="tcia_aspera",
        accessions=[companion.accession for companion in comps],
        release=release,
        api=tcia_site.API,
        pages=described,
        selection={
            companion.accession: list(companion.patterns or tcia_files.EVERY_FILE)
            for companion in comps
        },
    )
    return manifests.build(
        out, unique(rows), shards=1, summary=info, columns=tcia_files.COLUMNS, force=force
    )


def _companion_files(
    ds_id: str, companion: Companion
) -> tuple[tcia_site.Page, list[tuple[Download, aspera.PackageFile]]]:
    """A companion's page, and each file it selects with the package that holds it.

    Raises:
        RadgetError: the packages are not those the companion names, or no file matches.
    """
    page = tcia_site.find(companion.accession)
    found = packages(tcia_site.downloads(page))
    pins = {pin.title: pin for pin in companion.packages}
    if pins:
        review(
            ds_id=ds_id,
            page=page,
            found=found,
            pins=companion.packages,
            licence=companion.licence,
        )
    tcia_files.check_confirm(ds_id=ds_id, slug=page.slug, found=found, confirm=companion.confirm)
    patterns = companion.patterns or tcia_files.EVERY_FILE
    selected: list[tuple[Download, aspera.PackageFile]] = []
    for download in found:
        if pins:
            package_files = reviewed_files(ds_id, download, pins[download.title])
        else:
            package_files = files(download.link, patterns)
        selected += [(download, package_file) for package_file in package_files]
    if not selected:
        raise RadgetError(
            f"no file of the IBM Aspera packages of TCIA's {page.kind} {page.slug} "
            f"matches {', '.join(patterns)}"
        )
    return page, selected


# ----------------------------------------------------------------------
# Transfers
# ----------------------------------------------------------------------


def _base_name(row: dict[str, str]) -> str:
    return PurePosixPath(row["file_name"]).name


class Batch:
    """Files of one package that one run of ascli fetches, into a folder of their own."""

    def __init__(self, link: str, folder: Path, stop: threading.Event) -> None:
        self.link = link
        self.folder = folder
        self.stop = stop
        self.paths: list[str] = []
        self.bytes = 0
        # ascli puts every file straight into the folder, so no two may share a name.
        self.names: set[str] = set()
        self.lock = threading.Lock()
        self.runs = 0
        self.tries: Counter[str] = Counter()
        self.error: RadgetError | None = None
        self.placed: dict[str, Path] = {}

    def add(self, row: dict[str, str]) -> bool:
        """Add a file, unless the batch is full or has its name. The first always fits."""
        size, name = int(row["bytes"]), _base_name(row).casefold()
        full = len(self.paths) >= BATCH_FILES or self.bytes + size > BATCH_BYTES
        if self.paths and (full or name in self.names):
            return False
        self.paths.append(row["file_name"])
        self.names.add(name)
        self.bytes += size
        return True

    def take(self, row: dict[str, str], dest: Path) -> bool:
        """Move one file of the batch to dest, after fetching them all if no run has yet.

        A run that fails leaves no file. ascp writes out of order, so an unfinished file can have
        its full size. Each file of the batch then has had one failed attempt. The first to try
        again runs the whole batch again.

        Returns:
            Whether the run placed the file. If not, it has to be asked for alone.
        """
        name = _base_name(row)
        with self.lock:
            self.tries[name] += 1
            if not self.runs or (self.error and self.tries[name] > self.runs):
                self._run()
            if self.error:
                raise self.error
            received = self.placed.pop(name, None)
            if received:
                os.replace(received, dest)
            if not self.placed:
                shutil.rmtree(self.folder, ignore_errors=True)
        return received is not None

    def _run(self) -> None:
        """Run ascli for the batch, and keep what it placed or the error it raised."""
        self.runs += 1
        shutil.rmtree(self.folder, ignore_errors=True)
        try:
            self.placed = aspera.receive(self.link, self.paths, self.folder, self.stop)
            self.error = None
        except aspera.FileFailed:
            # One bad file would fail the batch every time: ask for each alone.
            shutil.rmtree(self.folder, ignore_errors=True)
            self.placed, self.error = {}, None
        except RadgetError as e:
            shutil.rmtree(self.folder, ignore_errors=True)
            self.error = e


class PackageFetcher(FileFetcher):
    """Fetches the files of packages in batches and checks the size of each."""

    def __init__(self, release: str) -> None:
        super().__init__(release)
        self.batches: dict[str, Batch] = {}
        self.staging: Path | None = None  # no folder until a run is planned
        self.stop = threading.Event()

    def plan(self, rows: list[dict[str, str]], area: Path, stop: threading.Event) -> None:
        """Put the files that a run is about to fetch into batches (see placement.Fetcher).

        The files arrive in a folder of this run alone. So another run of the same download, at
        the same time, never takes or removes a file that is still being written.
        """
        _remove_abandoned(area / STAGING)
        self.staging, self.stop = area / STAGING / uuid.uuid4().hex, stop
        self.batches = {}
        filling: dict[str, Batch] = {}  # the batch being filled, by package link
        for i, row in enumerate(rows):
            batch = filling.get(row["url"])
            if batch is None or not batch.add(row):
                batch = filling[row["url"]] = Batch(row["url"], self.staging / str(i), stop)
                batch.add(row)
            self.batches[row["object_id"]] = batch

    def finish(self) -> None:
        """Remove what this run received and did not put in place."""
        if self.staging is None:
            return
        shutil.rmtree(self.staging, ignore_errors=True)
        with contextlib.suppress(OSError):  # another run's folder is there
            self.staging.parent.rmdir()

    def fetch(self, row: dict[str, str], part: Path) -> Placed:
        """Fetch into part/<stored_name> and check it."""
        dest = stored_path(row, part)
        batch = self.batches.get(row["object_id"])
        try:
            if batch is None or not batch.take(row, dest):
                self._fetch_alone(row, dest)
            size = dest.stat().st_size
        except ConfigError as e:
            # No ascli, or no ascp: every other file would fail the same way, so stop.
            raise AccessRefused(str(e)) from e
        except SourceError as e:
            raise TransferFailed.of(e) from e
        except OSError as e:  # its own text names the files
            why = e.strerror or type(e).__name__
            raise TransferFailed(f"the file was not placed: {why}") from None
        if size != int(row["bytes"]):
            raise TransferFailed(f"bytes={size}/{row['bytes']}")
        return Placed(1, size, sha256(dest))

    def _fetch_alone(self, row: dict[str, str], dest: Path) -> None:
        """Fetch one file with a run of ascli of its own."""
        folder = (self.staging or dest.parent) / row["object_id"]
        shutil.rmtree(folder, ignore_errors=True)  # what a failed attempt left
        placed = aspera.receive(row["url"], [row["file_name"]], folder, self.stop)
        received = placed.get(_base_name(row))
        if received is None:
            raise SourceError("ascli did not place the file")
        os.replace(received, dest)
        shutil.rmtree(folder, ignore_errors=True)


def _remove_abandoned(staging: Path) -> None:
    """Remove the folders of runs that were killed.

    In a run that is still going, something in its folder changes all the time.
    """
    for folder in staging.glob("*"):
        # Files come and go in a run that is still going, so reading its folder may fail.
        with contextlib.suppress(OSError):
            statuses = [path.lstat() for path in (folder, *folder.rglob("*"))]
            last_change = max(max(status.st_mtime, status.st_ctime) for status in statuses)
            if last_change < time.time() - ABANDONED:
                shutil.rmtree(folder, ignore_errors=True)


def fetcher(release: str, opts: Any) -> PackageFetcher:
    """The downloader of the files of TCIA's packages. A cut-off file starts over."""
    return PackageFetcher(release)
