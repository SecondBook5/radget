"""Move a dataset from an older layout into the standard one, verifying before and after.

data/layout.toml describes two older layouts: legacy_nlst (a registry entry with layout =
"legacy_nlst") and previous.nlst_download (<root>/source_dicom/<id> and folders beside it). The
move is careful:
  * Nothing moves unless execute is set. The default only returns the plan.
  * It only renames within one file system, so series folders stay byte-identical, and the
    manifest, whose paths are relative, stays valid.
  * Every pair is checked before anything moves. No rename replaces what is at its target. If one
    fails, the earlier ones are undone.
  * A record is written next to the manifest. For NLST, the registry entry is then switched to the
    standard layout by hand, as a recorded decision. Its TCIA extras (inputs/tcia/) are not moved.
"""

from __future__ import annotations

import os
import sys
from dataclasses import replace
from pathlib import Path
from typing import Any

from radget import provenance
from radget.cohort.layout import paths_for, spec
from radget.errors import RadgetError
from radget.fetching.verification import VERIFY_WORKERS, verify_manifest
from radget.registry import Dataset

PREVIOUS = "nlst_download"


# ----------------------------------------------------------------------
# The plan
# ----------------------------------------------------------------------


def _previous_folders(ds: Dataset, root: Path) -> dict[str, Path]:
    """The folders of the previous (nlst_download) layout for an IDC dataset."""
    values = {"root": str(root), "dataset_id": ds.dataset_id, "release": ds.release}
    return {k: Path(v.format(**values)) for k, v in spec()["previous"][PREVIOUS].items()}


def plan(ds: Dataset, root: Path | str | None = None) -> list[tuple[Path, Path]]:
    """The (from, to) moves that bring a dataset into the standard layout under root.

    The first is always the images folder and the second the manifest folder.

    Raises:
        RadgetError: nothing of the dataset is in an older layout, or the site keeps it in a cohort
            store (layout "cohort_store" or "cohort_store_files"), which migrate never moves.
    """
    if ds.layout in ("cohort_store", "cohort_store_files"):
        raise RadgetError(
            f"{ds.dataset_id}: this site keeps it in a cohort store; "
            "migrate moves only into the standard layout"
        )
    new = paths_for(replace(ds, layout="standard", legacy=None), root=root)
    if ds.layout == "legacy_nlst":
        old = paths_for(ds)
        return [
            (old.images, new.images),
            (old.manifest_dir(ds.source, ds.release), new.manifest_dir(ds.source, ds.release)),
            (old.logs, new.logs),
            (old.card, new.card),
        ]
    if ds.source == "idc":
        previous = _previous_folders(ds, Path(root) if root else ds.default_root)
        if previous["images"].exists() or previous["manifest_dir"].exists():
            return [
                (previous["images"], new.images),
                (previous["manifest_dir"], new.manifest_dir(ds.source, ds.release)),
                (previous["logs"], new.logs),
            ]
    raise RadgetError(f"{ds.dataset_id} already uses the {ds.layout} layout; nothing to move")


# ----------------------------------------------------------------------
# The move
# ----------------------------------------------------------------------


def _device(path: Path) -> int:
    """The device of path, or of its nearest parent that exists."""
    while not path.exists():
        path = path.parent
    return os.stat(path).st_dev


def check(pairs: list[tuple[Path, Path]]) -> None:
    """Refuse a plan if a target exists or a move would cross file systems."""
    for source, target in pairs:
        if target.exists():
            raise RadgetError(f"{target} exists already; nothing was moved")
        if source.exists() and _device(source) != _device(target.parent):
            raise RadgetError(
                f"{source} and {target.parent} are on different file systems; radget only renames"
            )


def _rename(source: Path, target: Path) -> None:
    """Rename source to target, which must not exist.

    On its own, os.rename replaces a file or an empty folder without asking, except on Windows,
    where it replaces nothing.
    """
    if sys.platform == "win32":
        os.rename(source, target)
        return
    folder = source.is_dir() and not source.is_symlink()
    if folder:
        target.mkdir()  # fails if target exists, so the rename replaces only this new folder
    else:
        target.touch(exist_ok=False)
    try:
        os.rename(source, target)
    except OSError:
        if folder:
            target.rmdir()
        else:
            target.unlink()
        raise


def move(pairs: list[tuple[Path, Path]]) -> None:
    """Rename every existing source to its target; if one rename fails, undo the earlier ones."""
    moved: list[tuple[Path, Path]] = []
    try:
        for source, target in pairs:
            if source.exists():
                target.parent.mkdir(parents=True, exist_ok=True)
                _rename(source, target)
                moved.append((source, target))
    except OSError as e:
        for source, target in reversed(moved):
            _rename(target, source)
        raise RadgetError(f"the move failed and was undone ({e}); nothing was moved") from e


def _next_step(ds: Dataset, passed: bool, new_manifest_dir: Path) -> str:
    """What the user does after the move."""
    if not passed:
        return (
            "the folders were moved, but the verification after the move did not pass: read "
            f"{new_manifest_dir / 'incomplete.csv'} before anything else"
        )
    if ds.layout == "legacy_nlst":
        return (
            f"set layout = 'standard' for [datasets.{ds.dataset_id}] in the registry "
            "(and remove [legacy])"
        )
    return (
        f"radget manifest {ds.dataset_id} --force rebuilds the manifest with the groups "
        "the registry now downloads by default (series already downloaded are kept and skipped)"
    )


def migrate(
    ds: Dataset,
    root: Path | str | None = None,
    execute: bool = False,
    deep: bool = False,
    workers: int = VERIFY_WORKERS,
) -> dict[str, Any]:
    """Plan, or with execute carry out, the move of a dataset into the standard layout.

    Args:
        ds: the dataset.
        root: the root of the standard layout (default: the dataset's).
        execute: move; otherwise only return the plan.
        deep: check counts, bytes or checksums in the verification before the move.
        workers: folders checked in parallel.

    Returns:
        The plan, or the record of the move.

    Raises:
        RadgetError: nothing to move, verification fails, a target exists, a pair is on different
            file systems, or a rename fails (then the earlier renames are undone).
    """
    pairs = plan(ds, root)
    out: dict[str, Any] = {
        "dataset": ds.dataset_id,
        "from_layout": ds.layout if ds.layout != "standard" else f"previous.{PREVIOUS}",
        "execute": execute,
        "moves": [
            {"from": str(source), "to": str(target), "exists": source.exists()}
            for source, target in pairs
        ],
    }
    check(pairs)
    if not execute:
        out["note"] = (
            "plan only: run again with --execute to move (verification runs before and after)"
        )
        return out
    (old_images, new_images), (old_manifest_dir, new_manifest_dir), *_ = pairs
    before = verify_manifest(
        old_manifest_dir, old_images, dataset=ds.dataset_id, deep=deep, workers=workers
    )
    if not before["passed"]:
        raise RadgetError("verification failed before the move; nothing was moved")
    check(pairs)  # again: the verification can take hours
    move(pairs)
    after = verify_manifest(
        new_manifest_dir, new_images, dataset=ds.dataset_id, deep=False, workers=workers
    )
    next_step = _next_step(ds, after["passed"], new_manifest_dir)
    record = {
        **out,
        "moved_utc": provenance.utc_now(),
        "verified_before": before["passed"],
        "verified_after": after["passed"],
        "passed": after["passed"],
        "radget_commit": provenance.repo_commit(),
        "next_step": next_step,
    }
    provenance.write_json(
        new_manifest_dir / f"migration_{provenance.utc_stamp(record['moved_utc'])}.json", record
    )
    return record
