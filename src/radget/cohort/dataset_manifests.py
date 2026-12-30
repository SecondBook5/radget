"""Look up a dataset's source modules, folders and built manifests.

The pipeline, `radget import` and `radget unpack` all ask here which manifest a release stands for,
so that they agree on it.
"""

from __future__ import annotations

import importlib
from collections import defaultdict
from pathlib import Path
from types import ModuleType
from typing import Any

from radget import provenance
from radget.cohort import card, links, manifests
from radget.cohort.layout import Paths, paths_for
from radget.errors import RadgetError
from radget.registry import COMPANION_SOURCES, IMAGE_SOURCES, Companion, Dataset, get


def source_module(name: str) -> ModuleType:
    """The module of one source, imported on first use so that unused ones cost nothing."""
    if name not in IMAGE_SOURCES + COMPANION_SOURCES:
        raise RadgetError(f"unknown source {name!r}")
    return importlib.import_module(f"radget.sources.{name}")


def file_name_of(row: dict[str, str]) -> str:
    """A row's published file name, or the name it is stored under."""
    return row.get("file_name") or row["stored_name"]


def identity(source: str, row: dict[str, str]) -> dict[str, str]:
    """What results say about a row's file: its object id, and its name where public."""
    name = file_name_of(row)
    return {
        "object_id": row["object_id"],
        **({"file_name": name} if source_module(source).PUBLIC_NAMES else {}),
    }


def label(source: str, row: dict[str, str]) -> str:
    """What messages and logs call a row's file: its name where names are public, else its id."""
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
    """A dataset and its folders. dataset is a registered id or an ad-hoc Dataset."""
    ds = dataset if isinstance(dataset, Dataset) else get(dataset, config)
    return ds, paths_for(ds, root=root, data_root=data_root, manifest_root=manifest_root, logs=logs)


def images_release(ds: Dataset, release: str | None = None) -> str:
    """The release of a new images manifest: the one given, the pinned one, or today's date."""
    if release:
        return release
    pinned = pinned_release(ds)
    return provenance.utc_date() if pinned is None else pinned


def pinned_release(ds: Dataset) -> str | None:
    """The release the registry pins for the images, or None: manifests are named by date."""
    pinned: str | None = source_module(ds.source).pinned_release(ds)
    return pinned


def find_manifest(ds: Dataset, paths: Paths, source: str, release: str | None = None) -> Path:
    """The manifest folder to download or verify.

    That is the one of the given release, else of the release the registry pins (IDC, archives,
    Zenodo), else the newest one.

    Raises:
        RadgetError: no release is given or pinned, and no manifest is built.
    """
    if release:
        return paths.manifest_dir(source, release)
    pinned = pinned_release(ds) if source == ds.source else None
    if pinned is not None:
        return paths.manifest_dir(source, pinned)
    newest = manifests.latest(paths.manifests / source)
    if newest is None:
        raise RadgetError(
            f"no {source} manifest for {ds.dataset_id} under {paths.manifests}: build it first"
        )
    return newest


def reads_manifest(ds: Dataset) -> bool:
    """Whether a dataset's files are known only from a manifest that radget builds.

    IDC's are in its index, and those of a dataset that only its owner gives out are imported.
    """
    return ds.source != "idc" and ds.obtain is None


def built_images_manifest(ds: Dataset, paths: Paths, release: str | None = None) -> Path | None:
    """The images manifest folder if it has been built, else None."""
    if ds.source not in IMAGE_SOURCES:
        return None
    try:
        manifest_dir = find_manifest(ds, paths, source=ds.source, release=release)
    except RadgetError:
        return None
    return manifest_dir if manifests.is_built(manifest_dir) else None


def by_source(ds: Dataset) -> dict[str, list[Companion]]:
    """The dataset's companions by source, as each source has one manifest."""
    grouped: dict[str, list[Companion]] = defaultdict(list)
    for companion in ds.companions:
        grouped[companion.source].append(companion)
    return dict(grouped)


def not_built(ds: Dataset, mdirs: list[tuple[str, Path]]) -> list[str]:
    """The fetched companion sources with no manifest in mdirs, as when a build stopped."""
    wanted = {
        companion.source for companion in ds.companions if source_module(companion.source).FETCHED
    }
    return sorted(wanted - {source for source, _ in mdirs})


def companion_manifests(
    ds: Dataset, paths: Paths, release: str | None = None
) -> list[tuple[str, Path]]:
    """(source, manifest folder) of every companion manifest to download or verify.

    A source that radget fetches has one: its newest, or that of the given release. Imported files
    have one manifest each (see imports.py).
    """
    found = []
    for source, companions in by_source(ds).items():
        module = source_module(source)
        if module.FETCHED:
            manifest_dir = _built_companion_manifest(paths, source, release)
            if manifest_dir is not None:
                found.append((source, manifest_dir))
        else:
            found += [
                (source, manifest_dir)
                for companion in companions
                for manifest_dir in module.imported(paths.manifests / source, companion.accession)
            ]
    return found


def _built_companion_manifest(paths: Paths, source: str, release: str | None) -> Path | None:
    """The manifest of a fetched source, if built: that of the release, else the newest."""
    if release:
        manifest_dir: Path | None = paths.manifest_dir(source, release)
    else:
        manifest_dir = manifests.latest(paths.manifests / source)
    if manifest_dir is None or not manifests.is_built(manifest_dir):
        return None
    return manifest_dir


def companion_label(source: str, mdir: Path) -> str:
    """How results name a companion manifest: its source, or source:<release> if imported."""
    return source if source_module(source).FETCHED else f"{source}:{mdir.name}"


def write_card(ds: Dataset, paths: Paths, **recorded: Any) -> dict[str, Any]:
    """Rewrite the card, showing the images manifest that downloads use (see card.write)."""
    return card.write(ds, paths, images=built_images_manifest(ds, paths), **recorded)


def link_counts_for(
    ds: Dataset, paths: Paths, images: Path, mdirs: list[tuple[str, Path]], write: bool = False
) -> dict[str, dict[str, Any]]:
    """Link counts of the companions that have a cases.csv. With write, also the tables."""
    linked = {source: manifest_dir for source, manifest_dir in mdirs if source_module(source).LINKS}
    if not linked:
        return {}
    return links.counts_for(ds, paths, images_mdir=images, companion_mdirs=linked, write=write)
