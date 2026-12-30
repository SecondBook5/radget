"""The Python API's view of repositories and of radget itself: discover, capabilities and check."""

from __future__ import annotations

import tempfile
from pathlib import Path
from typing import Any

from radget import provenance, registry
from radget.api.lookup import as_list
from radget.cohort import check as acquisition
from radget.cohort import dataset_manifests, licences, pipeline
from radget.discovery import capabilities as matrix
from radget.discovery import collections
from radget.output import PathLike, configure, log, table
from radget.registry import Dataset


def discover(
    repository: str,
    words: str | list[str] | None = None,
    unregistered: bool = False,
    limit: int | None = None,
    config: PathLike = None,
    json: bool = False,
    out: PathLike = None,
    verbose: bool = True,
) -> Any:
    """List what a whole repository holds, and which of it radget registers.

    IDC, TCIA and the Registry of Open Data on AWS are listed whole; Hugging Face and Zenodo are
    searched. config, json, out and verbose are described in radget.api.

    Args:
        repository: idc, tcia, aws, huggingface or zenodo.
        words: only collections with all of these words. Hugging Face and Zenodo need one.
        unregistered: only what radget does not register.
        limit: at most this many rows.

    Returns:
        One row per collection, as the repository describes it. integration says whether radget
        registers it (curated, with its ids in radget_dataset) or not (discoverable).

    Raises:
        RadgetError: the repository is unknown, needs a word or does not answer.
    """
    configure(verbose)
    pipeline.at_least(1, limit=limit)
    rows = collections.discover(repository, as_list(words), registry.load(config).values())
    curated = sum(row["integration"] == "curated" for row in rows)
    log(f"{repository}: {len(rows)} collections, {curated} of them registered in radget")
    if unregistered:
        rows = [row for row in rows if row["integration"] != "curated"]
    return table(rows[:limit] if limit else rows, json, out)


def capabilities(
    datasets: str | list[str] | None = None,
    config: PathLike = None,
    json: bool = False,
    out: PathLike = None,
    verbose: bool = True,
) -> Any:
    """What radget supports for each registered dataset, computed from the registry.

    config, json, out and verbose are described in radget.api.

    Args:
        datasets: registered dataset ids (default: all).

    Returns:
        One row per dataset: access, groups, annotations, clinical files, endpoints, molecular
        data, overlaps, what its files are checked against and when an acquisition was last tried.
    """
    configure(verbose)
    ids = as_list(datasets)
    chosen = registry.get_all(ids, config) if ids else list(registry.load(config).values())
    return table([matrix.of(ds) for ds in chosen], json, out)


def check(
    datasets: str | list[str],
    accept_licence: bool = False,
    max_mb: int = acquisition.LARGEST,
    companions: bool = False,
    root: PathLike = None,
    config: PathLike = None,
    json: bool = False,
    out: PathLike = None,
    verbose: bool = True,
) -> Any:
    """Try a small real acquisition of each dataset: the manifest and one file of each group.

    config, json, out and verbose are described in radget.api.

    Args:
        datasets: registered dataset ids.
        accept_licence: confirm restrictive or unclear terms.
        max_mb: do not download a file larger than this for a group.
        companions: also try each companion source (terms of its own need accept_licence).
        root: keep what is fetched under this folder (default: a temporary one, removed after).
            It must hold no manifest of the datasets.

    Returns:
        One row per dataset and group: the objects and MB listed, the MB of the smallest
        object, which is the one downloaded, and the result.

    Raises:
        LicenceNotAccepted: a dataset's terms need accept_licence.
        RadgetError: only its owner gives a dataset out, its manifest cannot be built, or root
            has one already.
    """
    configure(verbose)
    pipeline.at_least(1, max_mb=max_mb)
    chosen = registry.get_all(as_list(datasets), config)
    for ds in chosen:
        acquisition.require_fetched(ds)
        licences.confirm(ds.dataset_id, ds.confirm, accept_licence)
        if companions:
            licences.confirm_all(ds.dataset_id, licences.companion_terms(ds), accept_licence)
    if root is not None:
        rows = _checked(chosen, Path(root).expanduser(), max_mb, companions)
    else:
        with tempfile.TemporaryDirectory(prefix="radget-check-", ignore_cleanup_errors=True) as tmp:
            rows = _checked(chosen, Path(tmp), max_mb, companions)
    return table(rows, json, out)


def _checked(
    chosen: list[Dataset], root: Path, max_mb: int, companions: bool
) -> list[dict[str, Any]]:
    today = provenance.utc_date()
    placed = [dataset_manifests.resolve(dataset, root=root) for dataset in chosen]
    for ds, paths in placed:
        acquisition.require_own_folder(ds, paths)
    rows = []
    for ds, paths in placed:
        rows += [
            row | {"date": today}
            for row in acquisition.check(ds, paths, largest=max_mb, companions=companions, log=log)
        ]
    return rows
