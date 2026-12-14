"""Remove placed objects that no longer match their manifest, so that they are placed again.

Nothing else removes the files of a finished object. This module does so only on request:
`radget download --refetch-mismatched`, or a repeated `radget import`.
"""

from __future__ import annotations

import os
import shutil
import stat
from pathlib import Path
from typing import Any

from radget.cohort import manifests
from radget.fetching.ledger import record_removal
from radget.fetching.verification import check, expect, recorded_checksums
from radget.output import Log


def mismatched(mdir: Path) -> set[str]:
    """The object ids that the last verification listed as mismatch, in incomplete.csv."""
    path = mdir / "incomplete.csv"
    if not path.exists():
        return set()
    return {
        row.get("object_id") or row.get("crdc_series_uuid", "")
        for row in manifests.read_csv(path)
        if row["status"] == "mismatch"
    }


def clear_mismatched(
    mdir: Path, area: Path, candidates: set[str], *, shard: int | None = None, log: Log = print
) -> list[str]:
    """Remove the candidates that still do not match the manifest, so that they are placed again.

    Each candidate is first checked deep. Only one that still does not match is made writable and
    removed. Each removal is recorded in ledger/removed.tsv.

    Args:
        mdir: the manifest folder.
        area: the folder relpaths start from.
        candidates: the object ids to check.
        shard: look in this shard only (default: in all).
        log: where a line per removal goes.

    Returns:
        The ids of the removed objects.
    """
    if not candidates:
        return []
    summary = manifests.read_summary(mdir)
    idc = manifests.is_idc(summary)
    id_column = manifests.id_column(summary)
    release = manifests.release_of(summary)
    recorded = recorded_checksums(mdir, summary)
    removed = []
    for row in _rows_of(mdir, summary, shard):
        object_id = row[id_column]
        if object_id not in candidates:
            continue
        folder = area / row["relpath"]
        expected = expect(row, idc=idc, recorded=recorded)
        status, note = check(folder, expected, deep=True)
        if status != "mismatch":
            continue
        _remove_read_only(folder)
        record_removal(mdir, object_id=object_id, release=release, note=note)
        log(f"removed {object_id}: it does not match the manifest ({note}); it is placed again")
        removed.append(object_id)
    return removed


def _rows_of(
    manifest_dir: Path, summary: dict[str, Any], shard: int | None
) -> list[dict[str, str]]:
    """The rows of one shard, or of all shards. The shard files are checked first."""
    if shard is None:
        return list(manifests.rows(manifest_dir, summary))
    path = manifest_dir / manifests.shard_name(shard)
    manifests.check_shard(path, summary)
    return manifests.read_csv(path)


def _remove_read_only(folder: Path) -> None:
    """Give back write permission inside a placed folder, then remove it."""
    for entry in [folder, *folder.rglob("*")]:
        if not entry.is_symlink():
            os.chmod(entry, entry.stat().st_mode | stat.S_IWUSR)
    shutil.rmtree(folder)
