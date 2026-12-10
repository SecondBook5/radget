"""The Cancer Imaging Archive: the files inside the IBM Aspera packages of a page, fetched with the user's ascli.

TCIA serves some of a page's downloads (slides and NIfTI volumes, mostly) only as Aspera packages. A package is
listed as it is that day, one manifest row per file. Files are fetched in batches, one run of ascli each (see
radget.aspera), then checked one by one against their listed size and hashed. Aspera gives no checksum, so the
ledger's sha256 is the first record of one.

Packages are an image source, for a dataset that TCIA publishes only so (files land in
images/<group>/<uu>/<object id>/), and a companion source beside any other images, as in radget tcia <name>
--files --aspera (companions/tcia_aspera/<slug>/<download type>/<uu>/<object id>/). The accession is a page's slug;
the object id is uuid5(NAMESPACE_URL) of the package's id and the file's path in it, which a new link to the
package leaves unchanged. A registry entry names each package by its title, with the number of its files and their
bytes: names of files, which can hold subject ids, stay out of it. A page whose packages differ stops the build.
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

from radget import aspera, manifests
from radget.errors import AccessRefused, ConfigError, RadgetError, SourceError
from radget.hashing import sha256
from radget.layout import companion_relpath, object_relpath
from radget.registry import Companion, Dataset, Package
from radget.sources import tcia_files
from radget.sources.common import FileFetcher, safe_ext, summary, unique
from radget.sources.tcia_files import Download
from radget.transfer import Placed, TransferFailed, stored_path

Row = dict[str, Any]

FETCHED = True
LINKS = False
PUBLIC_NAMES = False  # a package's files are often named by subject

STAGING = ".received"  # where ascli puts files, beside the folders they are then moved to: a folder for each run
ABANDONED = 86_400  # seconds without a change after which such a folder is that of a run that was killed
# One run of ascli fetches at most this many files and bytes (a larger file comes alone): what an interruption
# can lose.
BATCH_FILES, BATCH_BYTES = 100, 1_000_000_000

current_release = tcia_files.current_release


def packages(found: list[Download]) -> list[Download]:
    """The Aspera packages among a page's downloads."""
    return [d for d in found if d.reason == tcia_files.ASPERA]


def files(link: str, patterns: tuple[str, ...]) -> list[aspera.PackageFile]:
    """The files of one package whose name (without its folders) matches one of the names or glob patterns."""
    return [
        f
        for f in aspera.package_files(link)
        if any(fnmatchcase(PurePosixPath(f.path).name, pattern) for pattern in patterns)
    ]


def object_id(link: str, path: str) -> str:
    """The id of one file of a package."""
    url = f"https://{tcia_files.ASPERA_HOST}/aspera/faspex/packages/{aspera.package_id(link)}/{path.lstrip('/')}"
    return str(uuid.uuid5(uuid.NAMESPACE_URL, url))


def listing(rows: list[dict[str, Any]], patterns: tuple[str, ...]) -> list[dict[str, Any]]:
    """tcia_files.listing's rows, its packages opened: each with the number and bytes of its matching files."""
    out = []
    for row in rows:
        if row["reason"] != tcia_files.ASPERA:
            out.append(row)
            continue
        found = files(row["link"], patterns)
        if found:
            reason = f"IBM Aspera package: {len(found)} file(s), fetched with ascli"
            out.append({**row, "bytes": sum(f.bytes for f in found), "status": "fetched", "reason": reason})
    return out


def pinned_release(ds: Dataset) -> str | None:
    """None: a package has no release, so manifests are named by the date they were built."""
    return None


def review(ds_id: str, page: tcia_files.Page, found: list[Download], pins: Sequence[Package], licence: str) -> None:
    """Raise unless a page's packages are exactly those a registry entry names, under the licence it states."""
    held, named = Counter(d.title for d in found), {p.title for p in pins}
    changes = [f"{title!r} is new on the page" for title in sorted(set(held) - named)]
    changes += [f"{title!r} is gone" for title in sorted(named - set(held))]
    changes += [f"{title!r} is there {n} times" for title, n in sorted(held.items()) if n > 1]
    if changes:
        raise RadgetError(
            f"the IBM Aspera packages of TCIA's page {page.slug} differ from the registry's: {'; '.join(changes)}; "
            f"review them, then update packages in [datasets.{ds_id}]"
        )
    tcia_files.check_licence(page.slug, found, licence)


def reviewed_files(ds_id: str, d: Download, pin: Package) -> list[aspera.PackageFile]:
    """The files of a package, as many and as large in all as a registry entry says."""
    found = files(d.link, ("*",))
    size = sum(f.bytes for f in found)
    if (len(found), size) != (pin.files, pin.bytes):
        raise RadgetError(
            f"TCIA's package {d.title!r} holds {len(found)} file(s), {size} bytes, not {pin.files} file(s), "
            f"{pin.bytes} bytes as when it was registered; review it, then update packages in [datasets.{ds_id}]"
        )
    return found


def _row(page: tcia_files.Page, d: Download, f: aspera.PackageFile, group: str, relpath: str, release: str) -> Row:
    oid = object_id(d.link, f.path)
    return {
        "object_id": oid,
        "relpath": relpath,
        "stored_name": oid + safe_ext(f.path),
        "group": group,
        "files": 1,
        "bytes": f.bytes,
        "md5": "",
        "sha256": "",
        "url": d.link,
        "version": release,
        "licence": d.licence,
        "accession": page.slug,
        "file_name": f.path,
        "title": d.title,
    }


def build_images(
    ds: Dataset, out: Path, *, groups: list[str], shards: int, release: str, force: bool = False
) -> dict[str, Any]:
    """The manifest of a dataset whose images are a page's packages: one row per file, filed into the groups.

    Raises:
        RadgetError: the page's packages are not those of the dataset's groups, one has changed, or more than one
            shard is asked for (each would open connections of its own, and TCIA's server takes few).
    """
    if shards != 1:
        raise RadgetError(f"{ds.dataset_id}: files of IBM Aspera packages are fetched as one shard, not {shards}")
    page = tcia_files.find(ds.accession)
    found = packages(tcia_files.downloads(page))
    pins = {p.title: (g.name, p) for g in ds.groups for p in g.packages}
    review(ds.dataset_id, page, found, [p for _, p in pins.values()], ds.licence)
    tcia_files.check_confirm(ds.dataset_id, page.slug, found, ds.confirm)
    rows = []
    for d in found:
        group, pin = pins[d.title]
        if group in groups:
            for f in reviewed_files(ds.dataset_id, d, pin):
                rows.append(_row(page, d, f, group, object_relpath(group, object_id(d.link, f.path)), release))
    info = summary(
        ds.dataset_id,
        "tcia_aspera",
        [page.slug],
        release,
        tcia_files.API,
        pages={page.slug: tcia_files.describe(page)},
        groups=groups,
        selection=ds.selection(groups),
    )
    return manifests.build(
        out, unique(rows), shards=1, summary=info, columns=tcia_files.COLUMNS, force=force, companions=False
    )


def build_manifest(
    ds: Dataset, comps: list[Companion], out: Path, *, release: str, force: bool = False
) -> dict[str, Any]:
    """The manifest of a dataset's tcia_aspera companions: one row per file of their pages' packages.

    Raises:
        RadgetError: no file of a page's packages matches the companion's patterns, or the packages of a
            registered companion are not those it names.
    """
    rows: list[Row] = []
    described = {}
    for comp in comps:
        page = tcia_files.find(comp.accession)
        found = packages(tcia_files.downloads(page))
        pins = {p.title: p for p in comp.packages}
        if pins:
            review(ds.dataset_id, page, found, comp.packages, comp.licence)
        tcia_files.check_confirm(ds.dataset_id, page.slug, found, comp.confirm)
        patterns = comp.patterns or ("*",)
        selected = [
            (d, f)
            for d in found
            for f in (reviewed_files(ds.dataset_id, d, pins[d.title]) if pins else files(d.link, patterns))
        ]
        if not selected:
            raise RadgetError(
                f"no file of the IBM Aspera packages of TCIA's {page.kind} {page.slug} matches {', '.join(patterns)}"
            )
        for d, f in selected:
            relpath = companion_relpath(page.slug, d.group, object_id(d.link, f.path))
            rows.append(_row(page, d, f, d.group, relpath, release))
        described[page.slug] = tcia_files.describe(page)
    info = summary(
        ds.dataset_id,
        "tcia_aspera",
        [c.accession for c in comps],
        release,
        tcia_files.API,
        pages=described,
        selection={c.accession: list(c.patterns) or ["*"] for c in comps},
    )
    return manifests.build(out, unique(rows), shards=1, summary=info, columns=tcia_files.COLUMNS, force=force)


def _name(row: dict[str, str]) -> str:
    return PurePosixPath(row["file_name"]).name


class Batch:
    """Files of one package that one run of ascli fetches, into a folder of their own."""

    def __init__(self, link: str, folder: Path, stop: threading.Event) -> None:
        """An empty batch."""
        self.link = link
        self.folder = folder
        self.stop = stop
        self.paths: list[str] = []
        self.bytes = 0
        self.names: set[str] = set()  # ascli puts every file straight into the folder: no two may share a name
        self.lock = threading.Lock()
        self.runs = 0
        self.tries: Counter[str] = Counter()
        self.error: RadgetError | None = None
        self.placed: dict[str, Path] = {}

    def add(self, row: dict[str, str]) -> bool:
        """Take one more file, unless the batch is full (the first file always fits)."""
        size, name = int(row["bytes"]), _name(row).casefold()
        full = len(self.paths) >= BATCH_FILES or self.bytes + size > BATCH_BYTES
        if self.paths and (full or name in self.names):
            return False
        self.paths.append(row["file_name"])
        self.names.add(name)
        self.bytes += size
        return True

    def take(self, row: dict[str, str], dest: Path) -> bool:
        """Move one of the files to dest, fetching them all first if no run has yet.

        A run that fails leaves no file (ascp writes a file out of order, so one it did not finish can have its
        full size): each file then has that failed attempt, and the first to try again runs the batch again.

        Returns:
            Whether the run placed the file; if not, it has to be asked for alone.
        """
        with self.lock:
            self.tries[_name(row)] += 1
            if not self.runs or (self.error and self.tries[_name(row)] > self.runs):
                self._run()
            if self.error:
                raise self.error
            got = self.placed.pop(_name(row), None)
            if got:
                os.replace(got, dest)
            if not self.placed:
                shutil.rmtree(self.folder, ignore_errors=True)
        return got is not None

    def _run(self) -> None:
        self.runs += 1
        shutil.rmtree(self.folder, ignore_errors=True)
        try:
            self.placed, self.error = aspera.receive(self.link, self.paths, self.folder, self.stop), None
        except aspera.FileFailed:  # one bad file would fail the batch every time: ask for each alone
            shutil.rmtree(self.folder, ignore_errors=True)
            self.placed, self.error = {}, None
        except RadgetError as e:
            shutil.rmtree(self.folder, ignore_errors=True)
            self.error = e


class PackageFetcher(FileFetcher):
    """Fetches the files of packages, in batches; checks each one's size."""

    def __init__(self, release: str) -> None:
        """Set up for one release."""
        super().__init__(release)
        self.batches: dict[str, Batch] = {}
        self.staging: Path | None = None  # no folder until a run is planned
        self.stop = threading.Event()

    def plan(self, rows: list[dict[str, str]], area: Path, stop: threading.Event) -> None:
        """Put the files a run is about to fetch into batches (see transfer.Fetcher).

        The files arrive in a folder of this run alone: another run of the same download, at the same time, may
        neither take up a file that is still being written nor remove it.
        """
        _remove_abandoned(area / STAGING)
        self.staging, self.stop = area / STAGING / uuid.uuid4().hex, stop
        self.batches = {}
        filling: dict[str, Batch] = {}  # by package
        for n, row in enumerate(rows):
            batch = filling.get(row["url"])
            if batch is None or not batch.add(row):
                batch = filling[row["url"]] = Batch(row["url"], self.staging / str(n), stop)
                batch.add(row)
            self.batches[row["object_id"]] = batch

    def finish(self) -> None:
        """Remove what this run received and did not place."""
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
                self._alone(row, dest)
            size = dest.stat().st_size
        except ConfigError as e:  # no ascli, or no ascp: every other file would fail the same way, so stop
            raise AccessRefused(str(e)) from e
        except SourceError as e:
            raise TransferFailed.of(e) from e
        except OSError as e:  # its own text names the files
            raise TransferFailed(f"the file was not placed: {e.strerror or type(e).__name__}") from None
        if size != int(row["bytes"]):
            raise TransferFailed(f"bytes={size}/{row['bytes']}")
        return Placed(1, size, sha256(dest))

    def _alone(self, row: dict[str, str], dest: Path) -> None:
        folder = (self.staging or dest.parent) / row["object_id"]
        shutil.rmtree(folder, ignore_errors=True)  # what a failed attempt left
        got = aspera.receive(row["url"], [row["file_name"]], folder, self.stop).get(_name(row))
        if got is None:
            raise SourceError("ascli did not place the file")
        os.replace(got, dest)
        shutil.rmtree(folder, ignore_errors=True)


def _remove_abandoned(staging: Path) -> None:
    """Remove the folders of runs that were killed; in one that is still running, something changes all the time."""
    for folder in staging.glob("*"):
        with contextlib.suppress(OSError):  # files come and go in a run that is running: then it is
            stats = [p.lstat() for p in (folder, *folder.rglob("*"))]
            if max(max(s.st_mtime, s.st_ctime) for s in stats) < time.time() - ABANDONED:
                shutil.rmtree(folder, ignore_errors=True)


def fetcher(release: str, opts: Any) -> PackageFetcher:
    """The files of TCIA's packages download through ascli; a file cut off starts over."""
    return PackageFetcher(release)
