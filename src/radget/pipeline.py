"""Manifest, download and verify for registered datasets and their companions, for every source.

This is the orchestration layer between the public API (api.py) and the sources: it resolves a dataset's
folders, picks the manifest of the right release, runs the source's fetcher over the shards, asks for
confirmation of restrictive or unclear terms, and keeps the dataset card and link tables up to date. What
differs between sources is declared by the source modules (see radget.sources), not tested here by name.
`radget import` and `radget unpack` build on this module (imports.py, archives.py).
"""

from __future__ import annotations

import threading
from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass, replace
from pathlib import Path
from types import ModuleType
from typing import Any

from radget import card, links, manifests, provenance, transfer
from radget.errors import LicenceNotAccepted, RadgetError
from radget.layout import Paths, paths_for
from radget.registry import IMAGE_SOURCES, Companion, Dataset, get
from radget.verify import last_completed, verify_manifest

Log = Callable[[str], None]


def at_least(least: int, **counts: int | None) -> None:
    """Refuse a count that is too small to mean anything, as the command line does; None is the default."""
    for name, value in counts.items():
        if value is not None and value < least:
            raise RadgetError(f"{name} must be {least} or more, not {value}")


@dataclass(frozen=True)
class Options:
    """Transfer settings, the same for every source (s5_workers applies to IDC only).

    refetch_mismatched: first remove the objects the last verification listed as mismatch, if a deep check
    still finds them so, then fetch them again (transfer.clear_mismatched).
    """

    workers: int = 8
    retries: int = 3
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


def source_module(name: str) -> ModuleType:
    """The module of one source (imported on first use, so unused sources cost nothing)."""
    import importlib

    from radget.registry import COMPANION_SOURCES, IMAGE_SOURCES

    if name not in IMAGE_SOURCES + COMPANION_SOURCES:
        raise RadgetError(f"unknown source {name!r}")
    return importlib.import_module(f"radget.sources.{name}")


def identity(source: str, row: dict[str, str]) -> dict[str, str]:
    """What results say a manifest row's file is: its object id and, where the source's names are public, its name."""
    name = row.get("file_name") or row["stored_name"]
    return {"object_id": row["object_id"], **({"file_name": name} if source_module(source).PUBLIC_NAMES else {})}


def label(source: str, row: dict[str, str]) -> str:
    """What messages and logs call a manifest row's file: its name where the source's names are public, else its id."""
    said = identity(source, row)
    return said.get("file_name", said["object_id"])


def resolve(
    dataset: str | Dataset,
    *,
    config: str | Path | None = None,
    root: str | Path | None = None,
    data_root: str | Path | None = None,
    manifest_root: str | Path | None = None,
    logs: str | Path | None = None,
) -> tuple[Dataset, Paths]:
    """A dataset (registered id or ad-hoc Dataset) and its folders."""
    ds = dataset if isinstance(dataset, Dataset) else get(dataset, config)
    return ds, paths_for(ds, root=root, data_root=data_root, manifest_root=manifest_root, logs=logs)


def images_release(ds: Dataset, release: str | None = None) -> str:
    """The release a new images manifest is built for."""
    if release:
        return release
    pinned = pinned_release(ds)
    return provenance.utc_date() if pinned is None else pinned


def pinned_release(ds: Dataset) -> str | None:
    """The release the registry pins for the dataset's images (None: manifests are named by build date)."""
    pinned: str | None = source_module(ds.source).pinned_release(ds)
    return pinned


def find_manifest(ds: Dataset, paths: Paths, source: str, release: str | None = None) -> Path:
    """The manifest folder to download or verify.

    The given release, else the one the registry pins (IDC, archives, Zenodo), else the most recently built one.
    """
    if release:
        return paths.manifest_dir(source, release)
    pinned = pinned_release(ds) if source == ds.source else None
    if pinned is not None:
        return paths.manifest_dir(source, pinned)
    found = manifests.latest(paths.manifests / source)
    if found is None:
        raise RadgetError(f"no {source} manifest for {ds.dataset_id} under {paths.manifests}: build it first")
    return found


def write_card(ds: Dataset, paths: Paths, **recorded: Any) -> dict[str, Any]:
    """Rewrite the dataset's card, with the release and groups of the images manifest downloads use (see card.write)."""
    return card.write(ds, paths, images=built_images_manifest(ds, paths), **recorded)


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

    source_args go to the source's build_manifest (such as the Zenodo record a caller has just fetched).
    """
    rel = images_release(ds, release)
    out = paths.manifest_dir(ds.source, rel)
    mod = source_module(ds.source)
    build = getattr(mod, "build_images", mod.build_manifest)
    summary: dict[str, Any] = build(
        ds, out, groups=groups, shards=ds.shards if shards is None else shards, release=rel, force=force, **source_args
    )
    write_card(ds, paths)
    return {"manifest_dir": str(out), **{k: v for k, v in summary.items() if k not in ("shard_sha256", "query")}}


def by_source(ds: Dataset) -> dict[str, list[Companion]]:
    """The dataset's companions grouped by source (one manifest per source)."""
    out: dict[str, list[Companion]] = defaultdict(list)
    for c in ds.companions:
        out[c.source].append(c)
    return dict(out)


def build_companions(
    ds: Dataset, paths: Paths, *, force: bool, release: str | None = None, log: Log = print
) -> list[dict[str, Any]]:
    """Build one manifest per companion source (GEO, GDC, PDC) and refresh the card.

    Manual companions are skipped: their manifest is written when the owner imports the file.
    """
    if not ds.companions:
        raise RadgetError(f"{ds.dataset_id} has no companions in the registry")
    out = []
    for source, comps in by_source(ds).items():
        mod = source_module(source)
        if not mod.FETCHED:
            log(f"{', '.join(c.accession for c in comps)}: fetched by the owner; radget import {ds.dataset_id} <file>")
            continue
        rel = release or mod.current_release()
        mdir = paths.manifest_dir(source, rel)
        summary = mod.build_manifest(ds, comps, mdir, release=rel, force=force)
        out.append({"manifest_dir": str(mdir), **{k: v for k, v in summary.items() if k != "shard_sha256"}})
    write_card(ds, paths)
    return out


def _run(mdir: Path, area: Path, fetcher: transfer.Fetcher, opts: Options, shard: int | None, log: Log) -> list[Any]:
    summary = manifests.read_summary(mdir)
    n = int(summary["shards"])
    if shard is not None and shard >= n:
        log(f"{mdir} has {n} shard(s); shard {shard} has nothing to do")
        return []
    if opts.refetch_mismatched:
        transfer.clear_mismatched(mdir, area, transfer.mismatched(mdir), shard=shard, log=log)
    stop = threading.Event()  # one for the whole run: after SIGTERM or a refusal, no further shard starts
    results = []
    for k in [shard] if shard is not None else range(n):
        results.append(
            transfer.run_shard(
                mdir / manifests.shard_name(k),
                area,
                fetcher,
                workers=opts.workers,
                retries=opts.retries,
                limit=opts.limit,
                log=log,
                stop=stop,
            )
        )
        if stop.is_set():
            break
    return results


def confirm(subject: str, terms: str, accepted: bool) -> tuple[str, dict[str, str]] | None:
    """The record of a confirmation of terms (None when there are none to confirm).

    Raises:
        LicenceNotAccepted: there are terms, and they were not accepted.
    """
    if not terms:
        return None
    if not accepted:
        raise LicenceNotAccepted(subject, terms)
    return subject, {"terms": terms, "confirmed_utc": provenance.utc_now()}


def confirm_all(dataset_id: str, pending: list[tuple[str, str]], accepted: bool) -> list[tuple[str, dict[str, str]]]:
    """The records of a confirmation of several sets of terms, given as (subject, terms); empty terms ask nothing.

    Raises:
        LicenceNotAccepted: some terms are not accepted. The error names every subject with its terms, so that
            one confirmation never covers terms the user was not shown.
    """
    asked = [(subject, terms) for subject, terms in pending if terms]
    if asked and not accepted:
        if len(asked) == 1:
            raise LicenceNotAccepted(*asked[0])
        raise LicenceNotAccepted(f"{dataset_id} ({len(asked)} of its parts)", "; ".join(f"{s}: {t}" for s, t in asked))
    now = provenance.utc_now()
    return [(subject, {"terms": terms, "confirmed_utc": now}) for subject, terms in asked]


def companion_terms(ds: Dataset, sources: set[str] | None = None) -> list[tuple[str, str]]:
    """(subject, terms) of the dataset's fetched companions (all of them, or those of some sources)."""
    return [
        (f"{ds.dataset_id} {c.source}:{c.accession}", c.confirm)
        for c in ds.companions
        if source_module(c.source).FETCHED and (sources is None or c.source in sources)
    ]


def not_built(ds: Dataset, mdirs: list[tuple[str, Path]]) -> list[str]:
    """The fetched companion sources of a dataset that have no manifest among mdirs (a build that stopped)."""
    wanted = {c.source for c in ds.companions if source_module(c.source).FETCHED}
    return sorted(wanted - {source for source, _ in mdirs})


def download_images(
    ds: Dataset,
    paths: Paths,
    opts: Options,
    *,
    shard: int | None = None,
    release: str | None = None,
    log: Log = print,
    confirmation: tuple[str, dict[str, str]] | None = None,
) -> dict[str, Any]:
    """Download the images (one shard, or all of them) and refresh the card.

    The card's retrieval time is set by the first verification that passes (see verify), because one
    download task finishing says nothing about the dataset's other shards. A confirmation of the
    dataset's terms (see confirm) is recorded on the card.
    """
    mdir = find_manifest(ds, paths, ds.source, release)
    summary = manifests.read_summary(mdir)
    rel = summary["idc_data_version"] if manifests.is_idc(summary) else summary["release"]
    fetcher = source_module(ds.source).fetcher(rel, opts)
    if confirmation is not None:
        write_card(ds, paths, confirmation=confirmation)
    results = _run(mdir, paths.images, fetcher, opts, shard, log)
    write_card(ds, paths)
    return {"dataset": ds.dataset_id, "manifest_dir": str(mdir), "data_root": str(paths.images), "shards": results}


def companion_label(source: str, mdir: Path) -> str:
    """How results name one companion manifest: its source, or source:<release> for an imported file."""
    return source if source_module(source).FETCHED else f"{source}:{mdir.name}"


def companion_manifests(ds: Dataset, paths: Paths, release: str | None = None) -> list[tuple[str, Path]]:
    """(source, manifest folder) of every companion manifest to download or verify.

    For a source radget fetches: its latest manifest (or that of the given release). For imported files:
    every manifest of every manual companion (see imports.py: one file per companion).
    """
    found = []
    for source, comps in by_source(ds).items():
        mod = source_module(source)
        if mod.FETCHED:
            mdir = paths.manifest_dir(source, release) if release else manifests.latest(paths.manifests / source)
            if mdir is not None and (mdir / "summary.json").exists():
                found.append((source, mdir))
        else:
            found += [(source, mdir) for c in comps for mdir in mod.imported(paths.manifests / source, c.accession)]
    return found


def link_counts_for(
    ds: Dataset, paths: Paths, images: Path, mdirs: list[tuple[str, Path]], write: bool = False
) -> dict[str, dict[str, Any]]:
    """Link counts (and with write, the link tables) of the companions whose source carries cases.csv."""
    linked = {source: mdir for source, mdir in mdirs if source_module(source).LINKS}
    return links.counts_for(ds, paths, images, linked, write=write) if linked else {}


def download_companions(
    ds: Dataset,
    paths: Paths,
    opts: Options,
    *,
    release: str | None = None,
    log: Log = print,
    accept_licence: bool = False,
) -> dict[str, Any]:
    """Download every companion manifest, then (re)write the link tables (once the images manifest is built).

    A fetched companion under terms that need a confirmation (its confirm) is downloaded only with
    accept_licence; a missing confirmation stops the run before any companion is fetched and names every set
    of terms, and a given one is recorded on the card. A companion source whose manifest is not built (its
    build stopped) is named in the log and under "not_built", never skipped in silence.
    """
    mdirs = companion_manifests(ds, paths, release)
    if not mdirs:
        imported_only = [c for c in ds.companions if not source_module(c.source).FETCHED]
        if ds.companions and len(imported_only) == len(ds.companions):
            names = ", ".join(c.file_name or c.accession for c in imported_only)
            raise RadgetError(
                f"{ds.dataset_id}'s companions are files radget does not fetch: download {names} yourself, "
                f"then radget import {ds.dataset_id} <file>"
            )
        raise RadgetError(
            f"no companion manifests for {ds.dataset_id}: run radget manifest {ds.dataset_id} --companions --no-images"
        )
    fetched = {source for source, _ in mdirs if source_module(source).FETCHED}
    for subject, record in confirm_all(ds.dataset_id, companion_terms(ds, fetched), accept_licence):
        write_card(ds, paths, confirmation=(subject, record))
        log(f"{subject}: terms confirmed ({record['terms']})")
    missing = not_built(ds, mdirs)
    for source in missing:
        log(
            f"{ds.dataset_id}: no {source} manifest, so its files are NOT fetched: run radget manifest "
            f"{ds.dataset_id} --companions --no-images --force, then download again"
        )
    results = {}
    for source, mdir in mdirs:
        summary = manifests.read_summary(mdir)
        mod = source_module(source)
        fetcher = mod.fetcher(summary["release"], opts)
        own = opts if mod.FETCHED else replace(opts, refetch_mismatched=False)  # an import cannot be fetched again
        results[companion_label(source, mdir)] = _run(mdir, paths.companion_root(source), fetcher, own, None, log)
    link_counts = {}
    images = built_images_manifest(ds, paths)
    if images is not None:
        link_counts = link_counts_for(ds, paths, images, mdirs, write=True)
    write_card(ds, paths)
    left = {"not_built": missing} if missing else {}
    return {"dataset": ds.dataset_id, "companions": results, "links": link_counts, **left}


def built_images_manifest(ds: Dataset, paths: Paths, release: str | None = None) -> Path | None:
    """The images manifest folder if it has been built, else None."""
    if ds.source not in IMAGE_SOURCES:
        return None
    try:
        mdir = find_manifest(ds, paths, ds.source, release)
    except RadgetError:
        return None
    return mdir if (mdir / "summary.json").exists() else None


def verify(
    ds: Dataset,
    paths: Paths,
    *,
    deep: bool = False,
    workers: int = 16,
    release: str | None = None,
    companions: bool = True,
    images: bool = True,
    log: Log = print,
) -> dict[str, Any]:
    """Verify the images manifest and every companion manifest; report link counts; update the card.

    Without an images manifest, the companions are verified alone. Once the manifest of a companion source
    radget fetches is built, the companions have been asked for: a source without one (its build stopped)
    then fails the verification, as it does the download, and is named under "not_built". The first
    verification that passes sets the card's retrieval time: the time the last object was placed, read from
    the ledgers.
    """
    mdirs = companion_manifests(ds, paths) if companions else []
    asked_for = any(source_module(source).FETCHED for source, _ in mdirs)
    missing = not_built(ds, mdirs) if asked_for else []
    left = {"not_built": missing} if missing else {}
    for source in missing:
        log(f"{ds.dataset_id}: no {source} manifest: its files are neither fetched nor verified")
    reports, link_counts, checked = [], {}, []
    if images and ds.source in IMAGE_SOURCES:
        mdir = built_images_manifest(ds, paths, release)
        if mdir is None and not mdirs:
            manifests.read_summary(find_manifest(ds, paths, ds.source, release))  # raises: build it first
        if mdir is None:
            log(f"{ds.dataset_id}: no images manifest; verifying the companions only")
        else:
            link_counts = link_counts_for(ds, paths, mdir, mdirs)
            reports.append(
                verify_manifest(
                    mdir, paths.images, dataset=ds.dataset_id, deep=deep, workers=workers, links=link_counts, log=log
                )
            )
            checked.append(mdir)
    for source, mdir in mdirs:
        reports.append(
            verify_manifest(
                mdir, paths.companion_root(source), dataset=ds.dataset_id, deep=deep, workers=workers, log=log
            )
        )
        checked.append(mdir)
    if not reports:
        raise RadgetError(f"nothing to verify for {ds.dataset_id}: build and download a manifest first")
    passed = all(r["passed"] for r in reports) and not missing
    last = {
        "checked_utc": reports[0]["checked_utc"],
        "deep": deep,
        "passed": passed,
        "objects": {f"{r['source']}:{r['release']}": f"{r['complete']}/{r['objects_expected']}" for r in reports},
        **left,
    }
    retrieved = max((t for t in map(last_completed, checked) if t), default=None) if passed else None
    write_card(ds, paths, retrieved_utc=retrieved, verification=last)
    return {"dataset": ds.dataset_id, "passed": passed, "reports": reports, "links": link_counts, **left}
