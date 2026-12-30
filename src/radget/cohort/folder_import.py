"""`radget import` for an authorized dataset: file a folder that the user was given.

Every regular file under the folder is hashed and put in the first group whose paths take it. A
file that fits no group stops the import, so nothing is left behind unnoticed. Links are not
followed, because one could lead anywhere, and they are counted. The files are copied, never moved
or opened, with the manifest, ledger and deep check of a download. A later import of the same
version adds what is new. Messages give counts and file types only, as the names can carry
identifiers.
"""

from __future__ import annotations

import errno
import os
import stat
from collections import Counter
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from radget.cohort import clinical, manifests, pipeline
from radget.cohort.clinical_unpack import is_leftover
from radget.cohort.dataset_manifests import write_card
from radget.cohort.layout import Paths
from radget.cohort.licences import confirm
from radget.errors import IntegrityError, RadgetError
from radget.fetching import refetch
from radget.fetching.placement import free_space
from radget.fetching.verification import verify_manifest
from radget.output import Log
from radget.parallel import in_order
from radget.registry import Dataset
from radget.sources import authorized, hosted
from radget.sources.common import capped_shards, image_summary, safe_ext
from radget.sources.manual import Local, inspect

WORKERS = 4  # files hashed or copied at once, from one disk
# What an operating system leaves in a folder, which is no part of a dataset


@dataclass
class _Found:
    """The files under the folder, by path relative to it, and what was passed over."""

    files: dict[str, Path] = field(default_factory=dict)
    links: int = 0
    leftovers: int = 0


def import_folder(
    ds: Dataset, paths: Paths, source: Path, *, accept_licence: bool, log: Log = print
) -> dict[str, Any]:
    """File the folder (or the one file) that the user got from the dataset's owner.

    Args:
        ds: an authorized dataset.
        paths: its folders.
        source: the folder or file, outside the dataset's own folders.
        accept_licence: confirm that the use complies with the dataset's terms.
        log: where progress lines go.

    Returns:
        What was filed, by group, what was passed over, and the verification.

    Raises:
        RadgetError: there is nothing to import, a file fits no group or the disk is too small.
        IntegrityError: a file differs from the one imported earlier under the same path.
        LicenceNotAccepted: the terms were not accepted.
    """
    confirmation = confirm(ds.dataset_id, ds.confirm, accept_licence)
    found = _walk(paths, source)
    grouped = _grouped(ds, found)
    log(f"{ds.dataset_id}: hashing {len(grouped)} file(s)")
    hashed = _hashed(found.files)
    release = authorized.pinned_release(ds)
    manifest_dir = paths.manifest_dir(ds.source, release)
    new = authorized.rows(ds, ((path, grouped[path], local) for path, local in hashed.items()))
    sources = {row["object_id"]: hashed[row["path"]] for row in new}
    held = _earlier(manifest_dir)
    _warn_of_copies(ds, held, new, log)
    _require_space(paths, new)
    added = _write_manifest(ds, manifest_dir, held, new, release)
    run = _copy(manifest_dir, paths, authorized.Fetcher(release, sources), set(sources), log)
    report = verify_manifest(manifest_dir, paths.images, dataset=ds.dataset_id, deep=True, log=log)
    folder = {"clinical": clinical.after_download(ds, paths, log)} if ds.clinical else {}
    write_card(ds, paths, confirmation=confirmation)
    summary = manifests.read_summary(manifest_dir)
    return {
        "dataset": ds.dataset_id,
        "release": release,
        "manifest_dir": str(manifest_dir),
        "files": len(new),
        "new_files": added,
        "links_passed_over": found.links,
        "system_files_passed_over": found.leftovers,
        "by_group": summary["by_group"],
        "cases": summary["cases"],
        "import": run,
        "verify": {key: report[key] for key in ("passed", "check", "complete", "objects_expected")},
        **folder,
    }


# ----------------------------------------------------------------------
# The files
# ----------------------------------------------------------------------


def _walk(paths: Paths, source: Path) -> _Found:
    """Every regular file of the folder, or the one file."""
    if source.is_file() and not source.is_symlink():
        return _Found(files={source.name: source})
    if not source.is_dir():
        raise RadgetError(f"{source} is neither a file nor a folder")
    if paths.dataset_dir is not None and source.resolve().is_relative_to(
        paths.dataset_dir.resolve()
    ):
        raise RadgetError("import from a folder outside the dataset's own folders")
    found = _Found()
    for path in _regular_files(source, found):
        found.files[_name_of(path.relative_to(source))] = path
    if not found.files:
        raise RadgetError(f"{source} holds no file to import")
    return found


def _name_of(path: Path) -> str:
    """A path inside the folder as the manifest writes it.

    Raises:
        RadgetError: its name is not text, so that no manifest could hold it.
    """
    name = path.as_posix()
    try:
        name.encode("utf-8")
    except UnicodeEncodeError as e:
        raise RadgetError("a file or folder name is not UTF-8 text: rename it, then import") from e
    return name


def _regular_files(folder: Path, found: _Found) -> Iterator[Path]:
    """The files under a folder in a fixed order. Links and system files are only counted."""
    unread: Counter[str] = Counter()
    for here, folders, names in os.walk(folder, onerror=lambda e: unread.update([_why(e)])):
        found.links += sum(os.path.islink(os.path.join(here, name)) for name in folders)
        folders.sort()
        for name in sorted(names):
            path = Path(here, name)
            if is_leftover(name):
                found.leftovers += 1
                continue
            try:
                ordinary = stat.S_ISREG(path.lstat().st_mode)  # neither a link nor a device
            except OSError as e:
                unread.update([_why(e)])
                continue
            if ordinary:
                yield path
            else:
                found.links += 1
    if unread:
        raise RadgetError(_unreadable("file(s) or folder", unread))


def _why(error: OSError) -> str:
    """The reason of an error of the file system, without the file's name."""
    return error.strerror or type(error).__name__


def _unreadable(what: str, reasons: Counter[str]) -> str:
    """What to say of files or folders that cannot be read: how many and why, never which."""
    why = ", ".join(sorted(reasons))
    return (
        f"{sum(reasons.values())} {what}(s) of what you were given cannot be read ({why}): "
        "nothing was imported. Make them readable, or copy them again"
    )


def _grouped(ds: Dataset, found: _Found) -> dict[str, str]:
    """The group of each path. Every file must have one."""
    groups = {path: hosted.group_of(ds, path) for path in found.files}
    unfit = Counter(
        safe_ext(path) or "no file type" for path, group in groups.items() if group is None
    )
    if unfit:
        kinds = ", ".join(f"{count} x {kind}" for kind, count in sorted(unfit.items()))
        raise RadgetError(
            f"{sum(unfit.values())} file(s) fit no group of {ds.dataset_id} ({kinds}): give the "
            "dataset's top folder as its owner published it, without other files in it"
        )
    return {path: group for path, group in groups.items() if group is not None}


def _hashed(files: dict[str, Path]) -> dict[str, Local]:
    """The size and checksums of every file.

    Raises:
        RadgetError: some cannot be read.
    """

    def read(path: str) -> Local | OSError:
        try:
            return inspect(files[path])
        except OSError as e:
            return e
        except RadgetError:  # it names the file
            return OSError(errno.ENOENT, os.strerror(errno.ENOENT))

    with ThreadPoolExecutor(max_workers=WORKERS) as pool:
        got = dict(zip(files, in_order(pool, read, files), strict=True))
    if unread := Counter(_why(one) for one in got.values() if isinstance(one, OSError)):
        raise RadgetError(_unreadable("file", unread))
    return {path: one for path, one in got.items() if isinstance(one, Local)}


def _require_space(paths: Paths, rows: list[dict[str, Any]]) -> None:
    """Refuse an import that the disk cannot hold, before anything is written."""
    needed = sum(int(row["bytes"]) for row in rows if not (paths.images / row["relpath"]).is_dir())
    free, place = free_space(paths.images)
    if needed > free:
        raise RadgetError(
            f"the copy needs {needed / 1e9:,.1f} GB and {place} has {free / 1e9:,.1f} GB free"
        )


# ----------------------------------------------------------------------
# The manifest and the copies
# ----------------------------------------------------------------------


def _earlier(manifest_dir: Path) -> list[dict[str, Any]]:
    """The rows of the files imported before."""
    if not manifests.is_built(manifest_dir):
        return []
    return [dict(row) for row in manifests.rows(manifest_dir, manifests.read_summary(manifest_dir))]


def _warn_of_copies(
    ds: Dataset, held: list[dict[str, Any]], new: list[dict[str, Any]], log: Log
) -> None:
    """Say so when new paths hold files imported before, as when another top folder is given."""
    paths, known = {row["path"] for row in held}, {row["sha256"] for row in held}
    copies = sum(row["path"] not in paths and row["sha256"] in known for row in new)
    if copies:
        log(
            f"{ds.dataset_id}: {copies} file(s) have the content of one imported before under "
            "another path. If you gave another top folder this time, they are now in it twice"
        )


def _write_manifest(
    ds: Dataset,
    manifest_dir: Path,
    held: list[dict[str, Any]],
    new: list[dict[str, Any]],
    release: str,
) -> int:
    """Write the manifest, or add the new files to it. Returns how many were added."""
    by_path = {row["path"]: row["object_id"] for row in held}
    changed = sum(by_path.get(row["path"], row["object_id"]) != row["object_id"] for row in new)
    if changed:
        raise IntegrityError(
            f"{changed} file(s) differ from those imported earlier under the same path: a new "
            "version of the dataset needs its own registry entry"
        )
    ids = {row["object_id"] for row in held}
    added = [row for row in new if row["object_id"] not in ids]
    if not added:
        return 0
    rows = [*held, *added]
    groups = [name for name in ds.group_names if name in {row["group"] for row in rows}]
    manifests.build(
        manifest_dir,
        rows,
        shards=capped_shards(ds.shards, rows),
        summary=image_summary(
            ds,
            ds.source,
            release,
            groups=groups,
            api="none: imported from the user's copy with radget import",
            acquisition="authorized",
            obtained_from=ds.obtain.url if ds.obtain else None,
            cases=hosted.case_counts(ds, rows),
        ),
        columns=authorized.COLUMNS,
        force=bool(held),
        companions=False,
    )
    return len(added)


def _copy(
    manifest_dir: Path, paths: Paths, fetcher: authorized.Fetcher, ids: set[str], log: Log
) -> dict[str, int]:
    """Place the files, replacing an earlier copy that is damaged. Returns the counts."""
    refetch.clear_mismatched(manifest_dir, paths.images, ids, log=log)
    totals: Counter[str] = Counter()
    options = pipeline.Options(workers=WORKERS, retries=1)
    for run in pipeline.run_manifest(
        manifest_dir, paths.images, fetcher, options, None, log, only=ids
    ):
        totals.update({key: run[key] for key in ("ok", "skipped", "failed", "stopped")})
    return dict(totals)
