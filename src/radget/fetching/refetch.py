"""Remove placed objects that no longer match their manifest, so that they are placed again.

Nothing else removes the files of a finished object. This module does so only on request:
`radget download --refetch-mismatched`, or a repeated `radget import`.
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

from radget.cohort import manifests
from radget.fetching.ledger import record_removal
from radget.fetching.verification import check, expect, recorded_checksums
from radget.hashing import remove_read_only
from radget.output import Log
from radget.parallel import in_order

CHECKED_AT_ONCE = 8  # objects read in full in parallel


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
    mdir: Path,
    area: Path,
    candidates: set[str],
    *,
    shard: int | None = None,
    limit: int | None = None,
    log: Log = print,
) -> list[str]:
    """Remove the candidates that still do not match the manifest, so that they are placed again.

    Each candidate is first checked deep. Only one that still does not match is made writable and
    removed. Each removal is recorded in ledger/removed.tsv.

    Args:
        mdir: the manifest folder.
        area: the folder relpaths start from.
        candidates: the object ids to check.
        shard: look in this shard only (default: in all).
        limit: look at the first objects of a shard only, those that a pilot run places again.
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
    rows = [row for row in _rows_of(mdir, summary, shard, limit) if row[id_column] in candidates]

    def checked(row: dict[str, str]) -> tuple[str, str]:
        return check(area / row["relpath"], expect(row, idc=idc, recorded=recorded), deep=True)

    with ThreadPoolExecutor(max_workers=CHECKED_AT_ONCE) as pool:
        try:
            found = list(in_order(pool, checked, rows))
        except KeyboardInterrupt:
            log("interrupted: the objects being read finish first; nothing was removed")
            raise
    removed = []
    for row, (status, note) in zip(rows, found, strict=True):
        object_id, folder = row[id_column], area / row["relpath"]
        if status != "mismatch":
            continue
        remove_read_only(folder)
        record_removal(mdir, object_id=object_id, release=release, note=note)
        log(f"removed {object_id}: it does not match the manifest ({note}); it is placed again")
        removed.append(object_id)
    return removed


def _rows_of(
    manifest_dir: Path, summary: dict[str, Any], shard: int | None, limit: int | None
) -> list[dict[str, str]]:
    """The first rows of one shard, or of each. The shard files are checked first."""
    rows = []
    for number in range(int(summary["shards"])) if shard is None else [shard]:
        path = manifest_dir / manifests.shard_name(number)
        manifests.check_shard(path, summary)
        rows += manifests.read_csv(path)[:limit]
    return rows
