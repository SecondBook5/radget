"""Move a dataset from an older layout into the standard layout, with verification before and after.

Two older layouts exist, both written down in data/layout.toml:
  * legacy_nlst: NLST as downloaded and verified on IRIS (its registry entry says layout = "legacy_nlst");
  * previous.nlst_download: where the code radget grew from put the other IDC collections
    (<root>/source_dicom/<id>, <root>/manifests/idc/<id>/idc_<release>, <root>/logs/idc/<id>).

Nothing moves unless execute is set: the default returns the plan. The move renames folders on the same
file system (it never copies and deletes), so it is quick and leaves every series folder byte-identical;
relpaths in the manifest are relative, so the manifest and its sha256s stay valid. Every pair is checked
before anything moves, no rename replaces what is at its target, and if one fails the earlier ones are undone.
A record of the move is written next to the manifest. For NLST the registry entry must then be switched to the
standard layout by hand (a recorded decision); NLST's TCIA extras (inputs/tcia/) are not part of the move.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from radget import provenance
from radget.errors import RadgetError
from radget.layout import paths_for, spec
from radget.registry import Dataset
from radget.verify import verify_manifest

PREVIOUS = "nlst_download"


def _previous(ds: Dataset, root: Path) -> dict[str, Path]:
    """The folders of the previous (nlst_download) layout for an IDC dataset."""
    values = {"root": str(root), "dataset_id": ds.dataset_id, "release": ds.release}
    return {k: Path(v.format(**values)) for k, v in spec()["previous"][PREVIOUS].items()}


def plan(ds: Dataset, root: Path | str | None = None) -> list[tuple[Path, Path]]:
    """(from, to) pairs that move a dataset into the standard layout under root.

    The first pair is always the images folder and the second the manifest folder.

    Raises:
        RadgetError: the dataset is already in the standard layout and nothing of it is in the previous one,
            or the site keeps it in a cohort store (layout = "cohort_store" or "cohort_store_files"), which migrate
            never moves.
    """
    if ds.layout in ("cohort_store", "cohort_store_files"):
        raise RadgetError(
            f"{ds.dataset_id}: this site keeps it in a cohort store; migrate moves only into the standard layout"
        )
    new = paths_for(Dataset(**{**ds.__dict__, "layout": "standard", "legacy": None}), root=root)
    if ds.layout == "legacy_nlst":
        old = paths_for(ds)
        return [
            (old.images, new.images),
            (old.manifest_dir(ds.source, ds.release), new.manifest_dir(ds.source, ds.release)),
            (old.logs, new.logs),
            (old.card, new.card),
        ]
    if ds.source == "idc":
        prev = _previous(ds, Path(root) if root else ds.default_root)
        if prev["images"].exists() or prev["manifest_dir"].exists():
            return [
                (prev["images"], new.images),
                (prev["manifest_dir"], new.manifest_dir(ds.source, ds.release)),
                (prev["logs"], new.logs),
            ]
    raise RadgetError(f"{ds.dataset_id} already uses the {ds.layout} layout; nothing to move")


def _device(path: Path) -> int:
    """st_dev of path, or of its nearest existing parent (where the folder would be created)."""
    while not path.exists():
        path = path.parent
    return os.stat(path).st_dev


def check(pairs: list[tuple[Path, Path]]) -> None:
    """Refuse a plan whose target exists or that would cross file systems; nothing has moved yet."""
    for a, b in pairs:
        if b.exists():
            raise RadgetError(f"{b} exists already; nothing was moved")
        if a.exists() and _device(a) != _device(b.parent):
            raise RadgetError(f"{a} and {b.parent} are on different file systems; radget only renames")


def _rename(a: Path, b: Path) -> None:
    """Rename a to b, which must not exist: os.rename alone replaces a file or an empty folder without asking."""
    folder = a.is_dir() and not a.is_symlink()
    if folder:
        b.mkdir()  # fails if b exists; from here on b is ours to replace
    else:
        b.touch(exist_ok=False)
    try:
        os.rename(a, b)
    except OSError:
        b.rmdir() if folder else b.unlink()
        raise


def move(pairs: list[tuple[Path, Path]]) -> None:
    """Rename every existing source to its target; if one rename fails, undo the earlier ones."""
    done: list[tuple[Path, Path]] = []
    try:
        for a, b in pairs:
            if a.exists():
                b.parent.mkdir(parents=True, exist_ok=True)
                _rename(a, b)
                done.append((a, b))
    except OSError as e:
        for a, b in reversed(done):
            _rename(b, a)
        raise RadgetError(f"the move failed and was undone ({e}); nothing was moved") from e


def migrate(
    ds: Dataset, root: Path | str | None = None, execute: bool = False, deep: bool = False, workers: int = 16
) -> dict[str, Any]:
    """Plan, or with execute carry out, the move of a dataset into the standard layout.

    Raises:
        RadgetError: nothing to move, verification fails, a target exists, a pair is on different file
            systems, or a rename fails (then the earlier renames are undone).
    """
    pairs = plan(ds, root)
    out: dict[str, Any] = {
        "dataset": ds.dataset_id,
        "from_layout": ds.layout if ds.layout != "standard" else f"previous.{PREVIOUS}",
        "execute": execute,
        "moves": [{"from": str(a), "to": str(b), "exists": a.exists()} for a, b in pairs],
    }
    check(pairs)
    if not execute:
        out["note"] = "plan only: run again with --execute to move (verification runs before and after)"
        return out
    (old_images, new_images), (old_mdir, new_mdir) = pairs[0], pairs[1]
    before = verify_manifest(old_mdir, old_images, dataset=ds.dataset_id, deep=deep, workers=workers)
    if not before["passed"]:
        raise RadgetError("verification failed before the move; nothing was moved")
    check(pairs)  # again: the verification can take hours
    move(pairs)
    after = verify_manifest(new_mdir, new_images, dataset=ds.dataset_id, deep=False, workers=workers)
    if not after["passed"]:
        next_step = (
            "the folders were moved, but the verification after the move did not pass: read "
            f"{new_mdir / 'incomplete.csv'} before anything else"
        )
    elif ds.layout == "legacy_nlst":
        next_step = f"set layout = 'standard' for [datasets.{ds.dataset_id}] in the registry (and remove [legacy])"
    else:
        next_step = (
            f"radget manifest {ds.dataset_id} --force rebuilds the manifest with the groups the registry now "
            "downloads by default (series already downloaded are kept and skipped)"
        )
    record = {
        **out,
        "moved_utc": provenance.utc_now(),
        "verified_before": before["passed"],
        "verified_after": after["passed"],
        "passed": after["passed"],
        "radget_commit": provenance.repo_commit(),
        "next_step": next_step,
    }
    provenance.write_json(new_mdir / f"migration_{provenance.utc_stamp(record['moved_utc'])}.json", record)
    return record
