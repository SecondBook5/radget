"""Build, download and verify the manifests of registered datasets and their companions.

radget.api calls this module, and this module calls the sources. It keeps the dataset card and the
link tables up to date, and asks the user to confirm restrictive or unclear terms. What differs
between sources is declared by each source module (see radget.sources), not tested here by name.
"""

from __future__ import annotations

import threading
from dataclasses import dataclass, replace
from functools import partial
from pathlib import Path
from typing import Any

from radget.cohort import card, clinical, manifests, reuse
from radget.cohort.dataset_manifests import (
    built_images_manifest,
    by_source,
    companion_label,
    companion_manifests,
    find_manifest,
    images_release,
    link_counts_for,
    not_built,
    source_module,
    write_card,
)
from radget.cohort.layout import Paths
from radget.cohort.licences import companion_terms, confirm_all
from radget.errors import RadgetError
from radget.fetching import placement, refetch, transfer
from radget.fetching.verification import VERIFY_WORKERS, last_placed, verify_manifest
from radget.output import Log
from radget.registry import IMAGE_SOURCES, Dataset

__all__ = [
    "Options",
    "at_least",
    "build_companions",
    "build_images",
    "download_companions",
    "download_images",
    "run_manifest",
    "verify",
]


# ----------------------------------------------------------------------
# Settings
# ----------------------------------------------------------------------


def at_least(least: int, **counts: int | None) -> None:
    """Refuse a count below least, as the command line does. None means the default."""
    for name, value in counts.items():
        if value is not None and value < least:
            raise RadgetError(f"{name} must be {least} or more, not {value}")


@dataclass(frozen=True)
class Options:
    """Transfer settings, the same for every source. s5_workers is for IDC only.

    With refetch_mismatched, the objects that the last verification listed as mismatch are checked
    deep again. Those that still differ are removed and fetched again (refetch.clear_mismatched).
    """

    workers: int = transfer.WORKERS
    retries: int = transfer.RETRIES
    s5_workers: int = 32
    timeout: int = 600
    limit: int | None = None
    refetch_mismatched: bool = False

    def __post_init__(self) -> None:
        at_least(
            1,
            workers=self.workers,
            retries=self.retries,
            s5_workers=self.s5_workers,
            timeout=self.timeout,
            limit=self.limit,
        )


# ----------------------------------------------------------------------
# Build manifests
# ----------------------------------------------------------------------


def build_images(
    ds: Dataset,
    paths: Paths,
    *,
    groups: list[str],
    shards: int | None,
    release: str | None,
    force: bool,
    **source_args: Any,
) -> dict[str, Any]:
    """Build the images manifest of a dataset and refresh its card.

    Args:
        ds: the dataset.
        paths: its folders.
        groups: the groups to include.
        shards: the number of shards (default: the dataset's).
        release: the release to build (default: see images_release).
        force: replace an existing manifest.
        **source_args: passed on to the source that builds the manifest, such as a Zenodo record
            that the caller has just fetched.

    Returns:
        The manifest folder and the manifest's summary, without the shard hashes and the query.
    """
    built_release = images_release(ds, release)
    manifest_dir = paths.manifest_dir(ds.source, built_release)
    module = source_module(ds.source)
    build = module.build_images if hasattr(module, "build_images") else module.build_manifest
    summary: dict[str, Any] = build(
        ds,
        manifest_dir,
        groups=groups,
        shards=ds.shards if shards is None else shards,
        release=built_release,
        force=force,
        **source_args,
    )
    write_card(ds, paths)
    return {
        "manifest_dir": str(manifest_dir),
        **{k: v for k, v in summary.items() if k not in ("shard_sha256", "query")},
    }


def build_companions(
    ds: Dataset, paths: Paths, *, force: bool, release: str | None = None, log: Log = print
) -> list[dict[str, Any]]:
    """Build one manifest for each companion source that radget fetches, and refresh the card.

    A source whose files the owner imports is skipped: its manifest is written at import.

    Raises:
        RadgetError: the dataset has no companions.
    """
    if not ds.companions:
        raise RadgetError(f"{ds.dataset_id} has no companions in the registry")
    built = []
    for source, companions in by_source(ds).items():
        module = source_module(source)
        if not module.FETCHED:
            accessions = ", ".join(companion.accession for companion in companions)
            log(f"{accessions}: fetched by the owner; radget import {ds.dataset_id} <file>")
            continue
        built_release = release or module.current_release()
        manifest_dir = paths.manifest_dir(source, built_release)
        summary = module.build_manifest(
            ds, companions, manifest_dir, release=built_release, force=force
        )
        counts = {k: v for k, v in summary.items() if k != "shard_sha256"}
        built.append({"manifest_dir": str(manifest_dir), **counts})
    write_card(ds, paths)
    return built


# ----------------------------------------------------------------------
# Run a manifest's shards
# ----------------------------------------------------------------------


def run_manifest(
    manifest_dir: Path,
    area: Path,
    fetcher: placement.Fetcher,
    options: Options,
    shard: int | None,
    log: Log,
    only: set[str] | None = None,
) -> list[Any]:
    """Run a manifest's shards, or only one of them. After a stop, no further shard starts.

    With only, just these objects are placed, and the shards that hold none of them are passed over.
    """
    summary = manifests.read_summary(manifest_dir)
    shards = int(summary["shards"])
    if shard is not None and shard >= shards:
        log(f"{manifest_dir} has {shards} shard(s); shard {shard} has nothing to do")
        return []
    if options.refetch_mismatched:
        listed = refetch.mismatched(manifest_dir)
        if not listed:
            log(
                f"{manifest_dir.name}: the last verification lists no damaged object, so none is "
                "fetched again (verify --deep looks for them)"
            )
        refetch.clear_mismatched(
            manifest_dir, area, listed, shard=shard, limit=options.limit, log=log
        )
    # one event for all the shards of this run
    stop = threading.Event()
    key = manifests.id_column(summary)
    results = []
    for number in [shard] if shard is not None else range(shards):
        path = manifest_dir / manifests.shard_name(number)
        if only is not None and not any(row[key] in only for row in manifests.read_csv(path)):
            continue
        results.append(
            transfer.run_shard(
                path,
                area=area,
                fetcher=fetcher,
                workers=options.workers,
                retries=options.retries,
                limit=options.limit,
                log=log,
                stop=stop,
                only=only,
            )
        )
        if stop.is_set():
            break
    return results


# ----------------------------------------------------------------------
# Download
# ----------------------------------------------------------------------


def download_images(
    ds: Dataset,
    paths: Paths,
    opts: Options,
    *,
    shard: int | None = None,
    release: str | None = None,
    log: Log = print,
    confirmation: tuple[str, dict[str, str]] | None = None,
    held_by: list[reuse.Place] | None = None,
) -> dict[str, Any]:
    """Download the images, one shard or all of them, and refresh the card.

    confirmation is the user's confirmation of the dataset's terms (see confirm), recorded on the
    card. The card's retrieval time is not set here, because one finished download says nothing
    about the other shards. The first verification that passes sets it (see verify).

    held_by says where other datasets would hold the same files (see reuse.places). Each file that
    is there is checked and shared instead of downloaded again. A dataset whose own files include
    clinical tables gets its clinical folder at the end, except from a run of one shard.
    """
    manifest_dir = find_manifest(ds, paths, source=ds.source, release=release)
    summary = manifests.read_summary(manifest_dir)
    fetcher = source_module(ds.source).fetcher(manifests.release_of(summary), opts)
    sharing = reuse.SharingFetcher(fetcher, held_by) if held_by else None
    fetcher = sharing or fetcher
    if confirmation is not None:
        write_card(ds, paths, confirmation=confirmation)
    results = run_manifest(
        manifest_dir, area=paths.images, fetcher=fetcher, options=opts, shard=shard, log=log
    )
    own: dict[str, Any] = {}
    if sharing is not None:
        own["reused"] = sharing.shared
    if own.get("reused"):
        log(f"{ds.dataset_id}: {own['reused']} object(s) shared with datasets already here")
    if ds.clinical and shard is None:
        own["clinical"] = clinical.after_download(ds, paths, log)
    write_card(ds, paths)
    return {
        "dataset": ds.dataset_id,
        "manifest_dir": str(manifest_dir),
        "data_root": str(paths.images),
        "shards": results,
        **own,
    }


def _no_companion_manifests(ds: Dataset) -> RadgetError:
    """The error that says why there is nothing to download."""
    imported_only = [
        companion for companion in ds.companions if not source_module(companion.source).FETCHED
    ]
    if ds.companions and len(imported_only) == len(ds.companions):
        names = ", ".join(companion.file_name or companion.accession for companion in imported_only)
        return RadgetError(
            f"{ds.dataset_id}'s companions are files radget does not fetch: "
            f"download {names} yourself, then radget import {ds.dataset_id} <file>"
        )
    return RadgetError(
        f"no companion manifests for {ds.dataset_id}: "
        f"run radget manifest {ds.dataset_id} --companions --no-images"
    )


def _confirm_companion_terms(
    ds: Dataset,
    paths: Paths,
    manifest_dirs: list[tuple[str, Path]],
    *,
    accept_licence: bool,
    log: Log,
) -> None:
    """Record on the card the user's confirmation of the terms of the companions to fetch."""
    fetched = {source for source, _ in manifest_dirs if source_module(source).FETCHED}
    terms = companion_terms(ds, fetched)
    for subject, record in confirm_all(ds.dataset_id, terms, accept_licence):
        write_card(ds, paths, confirmation=(subject, record))
        log(f"{subject}: terms confirmed ({record['terms']})")


def _download_companion(
    paths: Paths, *, source: str, manifest_dir: Path, options: Options, log: Log
) -> list[Any]:
    """Run the shards of one companion manifest."""
    summary = manifests.read_summary(manifest_dir)
    module = source_module(source)
    fetcher = module.fetcher(summary["release"], options)
    # an imported file cannot be fetched again, so it is never removed to be refetched
    if not module.FETCHED:
        options = replace(options, refetch_mismatched=False)
    area = paths.companion_root(source)
    return run_manifest(
        manifest_dir, area=area, fetcher=fetcher, options=options, shard=None, log=log
    )


def _write_link_tables(
    ds: Dataset, paths: Paths, manifest_dirs: list[tuple[str, Path]]
) -> dict[str, dict[str, Any]]:
    """Rewrite the link tables, if the images manifest is built, and return their counts."""
    images = built_images_manifest(ds, paths)
    if images is None:
        return {}
    return link_counts_for(ds, paths, images, manifest_dirs, write=True)


def download_companions(
    ds: Dataset,
    paths: Paths,
    opts: Options,
    *,
    release: str | None = None,
    log: Log = print,
    accept_licence: bool = False,
) -> dict[str, Any]:
    """Download every companion manifest, then rewrite the link tables.

    A companion under terms that need a confirmation is downloaded only with accept_licence. Without
    it, the run stops before any companion is fetched, and the error names every set of terms. A
    companion source without a manifest (its build stopped) is named in the log and under
    "not_built", so that it is never skipped in silence. The link tables are written once the images
    manifest is built. The clinical folder is then built from the files that are placed and match
    their checksums (see clinical.after_download); that never changes what this returns otherwise.

    Args:
        ds: the dataset.
        paths: its folders.
        opts: transfer settings.
        release: the manifests' release (default: each source's latest).
        log: where progress lines go.
        accept_licence: confirm the companions' terms.

    Returns:
        The counts for each manifest, the link counts, the clinical folder's result (or its error)
        and any sources not built.

    Raises:
        RadgetError: there is no companion manifest.
        LicenceNotAccepted: terms need a confirmation that was not given.
    """
    manifest_dirs = companion_manifests(ds, paths, release)
    if not manifest_dirs:
        raise _no_companion_manifests(ds)
    _confirm_companion_terms(ds, paths, manifest_dirs, accept_licence=accept_licence, log=log)
    missing = not_built(ds, manifest_dirs)
    for source in missing:
        log(
            f"{ds.dataset_id}: no {source} manifest, so its files are NOT fetched: "
            f"run radget manifest {ds.dataset_id} --companions --no-images --force, "
            "then download again"
        )
    results = {}
    for source, manifest_dir in manifest_dirs:
        results[companion_label(source, manifest_dir)] = _download_companion(
            paths, source=source, manifest_dir=manifest_dir, options=opts, log=log
        )
    link_counts = _write_link_tables(ds, paths, manifest_dirs)
    folder = clinical.after_download(ds, paths, log)
    write_card(ds, paths)
    left = {"not_built": missing} if missing else {}
    return {
        "dataset": ds.dataset_id,
        "companions": results,
        "links": link_counts,
        "clinical": folder,
        **left,
    }


# ----------------------------------------------------------------------
# Verify
# ----------------------------------------------------------------------


def _unbuilt_companions(ds: Dataset, manifest_dirs: list[tuple[str, Path]], log: Log) -> list[str]:
    """The companion sources that have no manifest although the companions were asked for.

    The companions count as asked for once one fetched source's manifest is built. Each missing
    source is named in the log.
    """
    asked_for = any(source_module(source).FETCHED for source, _ in manifest_dirs)
    missing = not_built(ds, manifest_dirs) if asked_for else []
    for source in missing:
        log(f"{ds.dataset_id}: no {source} manifest: its files are neither fetched nor verified")
    return missing


def _images_manifest_to_verify(
    ds: Dataset, paths: Paths, release: str | None, companions_built: bool, log: Log
) -> Path | None:
    """The images manifest to verify, or None (logged) when only the companions can be verified.

    Raises:
        RadgetError: there is no images manifest, and either a release was asked for or there are no
            companion manifests.
    """
    manifest_dir = built_images_manifest(ds, paths, release)
    # a release asked for by name must exist
    if manifest_dir is None and (release or not companions_built):
        # raises: build it first
        manifests.read_summary(find_manifest(ds, paths, source=ds.source, release=release))
    if manifest_dir is None:
        log(f"{ds.dataset_id}: no images manifest; verifying the companions only")
    return manifest_dir


def verify(
    ds: Dataset,
    paths: Paths,
    *,
    deep: bool = False,
    workers: int = VERIFY_WORKERS,
    release: str | None = None,
    companions: bool = True,
    images: bool = True,
    log: Log = print,
) -> dict[str, Any]:
    """Verify the images manifest and every companion manifest, and update the card.

    Without an images manifest, only the companions are verified. When one fetched companion source
    has a manifest, the companions count as asked for. A source without one then fails the
    verification, as it fails the download, and is named under "not_built". The first verification
    that passes sets the card's retrieval time to when the last object was placed.

    Args:
        ds: the dataset.
        paths: its folders.
        deep: check counts and bytes, or checksums, and not only presence.
        workers: folders checked in parallel.
        release: the images manifest's release.
        companions: verify the companion manifests.
        images: verify the images manifest.
        log: where progress lines go.

    Returns:
        The dataset, whether everything passed, the reports and the link counts.

    Raises:
        RadgetError: there is nothing to verify, or the release asked for is not built.
    """
    manifest_dirs = companion_manifests(ds, paths) if companions else []
    missing = _unbuilt_companions(ds, manifest_dirs, log)
    left = {"not_built": missing} if missing else {}
    images_manifest_dir = None
    if images and ds.source in IMAGE_SOURCES:
        images_manifest_dir = _images_manifest_to_verify(
            ds, paths, release=release, companions_built=bool(manifest_dirs), log=log
        )
    check_one = partial(verify_manifest, dataset=ds.dataset_id, deep=deep, workers=workers, log=log)
    reports, checked = [], []
    link_counts: dict[str, dict[str, Any]] = {}
    if images_manifest_dir is not None:
        link_counts = link_counts_for(ds, paths, images_manifest_dir, manifest_dirs)
        reports.append(check_one(images_manifest_dir, paths.images, links=link_counts))
        checked.append(images_manifest_dir)
    for source, manifest_dir in manifest_dirs:
        reports.append(check_one(manifest_dir, paths.companion_root(source)))
        checked.append(manifest_dir)
    if not reports:
        raise RadgetError(
            f"nothing to verify for {ds.dataset_id}: build and download a manifest first"
        )
    passed = all(report["passed"] for report in reports) and not missing
    last = card.verification_record(reports, deep=deep, passed=passed, left=left)
    retrieved = last_placed(checked) if passed else None
    write_card(ds, paths, retrieved_utc=retrieved, verification=last)
    return {
        "dataset": ds.dataset_id,
        "passed": passed,
        "reports": reports,
        "links": link_counts,
        **left,
    }
