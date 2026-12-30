"""`radget check`: a small real acquisition of a dataset, to show that it works today.

It builds the manifest of every group from the live source, downloads the smallest object of each
group and verifies it against the published checksum, all in a folder of its own. The companions
are tried the same way. So it shows in a minute or two what a full download would meet: a moved
repository, a closed bucket, a changed file. The full dataset is never fetched.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from radget.cohort import manifests, pipeline
from radget.cohort.dataset_manifests import (
    built_images_manifest,
    companion_manifests,
    source_module,
)
from radget.cohort.layout import Paths
from radget.errors import RadgetError
from radget.fetching import transfer
from radget.fetching.verification import Expect, expect, recorded_checksums
from radget.fetching.verification import check as check_object
from radget.output import Log
from radget.registry import Dataset
from radget.sources.idc_transfers import row_bytes

LARGEST = 100  # MB; a group whose smallest object is larger is listed and not downloaded


def check(
    ds: Dataset, paths: Paths, *, largest: int = LARGEST, companions: bool = False, log: Log = print
) -> list[dict[str, Any]]:
    """Build the manifests and download the smallest object of each group.

    Args:
        ds: the dataset. The caller has confirmed its terms.
        paths: its folders, under a root made for this check.
        largest: the most MB to download for one group.
        companions: also try each companion source that radget fetches.
        log: where progress lines go.

    Returns:
        A row per group: how many objects and MB the manifest lists, the MB of the object
        tried, and the result ("ok", "not tried" with the reason, or "failed").
    """
    built = pipeline.build_images(
        ds, paths, groups=list(ds.group_names), shards=1, release=None, force=True
    )
    found = _tried(ds.source, Path(built["manifest_dir"]), paths.images, largest, log)
    if companions and ds.companions:
        for made in pipeline.build_companions(ds, paths, force=True, log=log):
            source = made["source"]
            area = paths.companion_root(source)
            for row in _tried(source, Path(made["manifest_dir"]), area, largest, log):
                found.append(row | {"group": f"{source}: {row['group']}"})
    log(f"{ds.dataset_id}: {sum(row['result'] == 'ok' for row in found)} of {len(found)} groups ok")
    return [{"dataset": ds.dataset_id, **row} for row in found]


def _mb(size: int) -> float:
    """Bytes in MB (10^6 bytes), to the kB, and never 0 for a file that holds something."""
    return max(round(size / 1e6, 3), 0.001) if size else 0.0


def _tried(
    source: str, manifest_dir: Path, area: Path, largest: int, log: Log
) -> list[dict[str, Any]]:
    """Download the smallest object of each group of one manifest, and check it."""
    summary = manifests.read_summary(manifest_dir)
    by_group: dict[str, list[dict[str, str]]] = {}
    for row in manifests.rows(manifest_dir, summary):
        by_group.setdefault(row["group"], []).append(row)
    smallest = {group: min(rows, key=row_bytes) for group, rows in by_group.items()}
    chosen = {group: row for group, row in smallest.items() if row_bytes(row) <= largest * 1e6}
    column = manifests.id_column(summary)
    transfer.run_shard(
        manifest_dir / manifests.shard_name(0),
        area=area,
        fetcher=source_module(source).fetcher(manifests.release_of(summary), pipeline.Options()),
        workers=2,
        retries=2,
        log=log,
        only={row[column] for row in chosen.values()},
    )
    recorded = recorded_checksums(manifest_dir, summary)
    return [
        {
            "group": group,
            "objects": len(by_group[group]),
            "MB": _mb(sum(map(row_bytes, by_group[group]))),
            "tried_MB": _mb(row_bytes(row)) if group in chosen else None,
            **_result(
                area / row["relpath"],
                expect(row, idc=manifests.is_idc(summary), recorded=recorded),
                skipped="" if group in chosen else f"its smallest object is over {largest} MB",
            ),
        }
        for group, row in smallest.items()
    ]


def _result(folder: Path, expected: Expect, skipped: str) -> dict[str, str]:
    """What became of one object: skipped says why it was not downloaded, "" when it was."""
    if skipped:
        return {"result": "not tried", "note": skipped}
    status, note = check_object(folder, expected, deep=True)
    return {"result": "ok" if status == "ok" else "failed", "note": note}


def require_own_folder(ds: Dataset, paths: Paths) -> None:
    """Refuse a root where the dataset has a manifest, which the check's own would replace.

    Raises:
        RadgetError: it has one.
    """
    if built_images_manifest(ds, paths) is not None or companion_manifests(ds, paths):
        raise RadgetError(
            f"{paths.dataset_dir} already holds a manifest of {ds.dataset_id}, and a check builds "
            "one of its own: give --root another folder, or leave it out for a temporary one"
        )


def require_fetched(ds: Dataset) -> None:
    """Refuse a dataset that radget never downloads.

    Raises:
        RadgetError: only its owner gives it out.
    """
    if ds.access == "request":
        raise RadgetError(
            f"{ds.dataset_id} is not downloaded by radget, so there is nothing to check: "
            f"radget info {ds.dataset_id} says how to get it"
        )
