"""Ad-hoc datasets: what a source function downloads, defined from what was asked for.

An ad-hoc dataset is not in the registry. It has the same folders, manifests, verification and
card as a registered one.
"""

from __future__ import annotations

import re
from dataclasses import replace
from fnmatch import fnmatchcase
from typing import Any, NamedTuple

from radget import registry
from radget.cohort import dataset_manifests, licences, manifests, pipeline
from radget.cohort.layout import Paths
from radget.errors import RadgetError
from radget.output import PathLike, log
from radget.registry import Dataset

# ----------------------------------------------------------------------
# Defining a dataset
# ----------------------------------------------------------------------


def slug(text: str) -> str:
    """The text in lower case letters and digits, with "_" between the runs of them.

    Unlike radget.sources.common.slug, a text with no letter or digit gives "", not "files".
    """
    return re.sub(r"[^a-z0-9]+", "_", text.lower()).strip("_")


def define(source: str, accession: str, dataset_id: str | None, **settings: Any) -> Dataset:
    """Define a dataset on the fly, with the same layout as a registered one.

    Args:
        source: the source, such as idc.
        accession: what is asked of the source.
        dataset_id: folder name under the root (default: <source>_<accession>).
        **settings: Dataset fields to set instead of the defaults.

    Returns:
        The new dataset. It is not added to the registry.

    Raises:
        RadgetError: the dataset id is not valid, or belongs to a registered dataset.
    """
    chosen_id = dataset_id or f"{source}_{slug(accession)}"
    if not registry.ID.match(chosen_id):
        raise RadgetError(f"dataset id {chosen_id!r}: use lower case letters, digits and _")
    # Using a registered dataset's folder would replace that dataset's manifest.
    if chosen_id in registry.load():
        raise RadgetError(
            f"{chosen_id} is a registered dataset: fetch it with radget manifest {chosen_id} "
            f"and radget download {chosen_id}, "
            f"or give this download another --dataset-id"
        )
    default_root, _ = registry.settings()
    base: dict[str, Any] = {
        "dataset_id": chosen_id,
        "title": f"{source}:{accession}",
        "summary": f"Fetched with radget {source}",
        "source": source,
        "accession": accession,
        "release": "",
        "modalities": (),
        "body_regions": (),
        "licence": "as recorded per object in the manifest",
        "citation": "see the source",
        "dois": (),
        "papers": (),
        "catalog": (),
        "layout": "standard",
        "legacy": None,
        "shards": 1,
        "default_root": default_root,
    }
    return Dataset(**{**base, **settings})


# ----------------------------------------------------------------------
# Checking what was asked for
# ----------------------------------------------------------------------


def _refuse_other_accession(ds: Dataset, paths: Paths, source: str, accession: str) -> None:
    """Refuse a folder that already holds another accession of the source.

    One folder would mix the two.
    """
    for path in sorted((paths.manifests / source).glob("*/summary.json")):
        held = manifests.accession(manifests.read_summary(path.parent))
        if held and held.casefold() != accession.casefold():
            raise RadgetError(
                f"{ds.dataset_id} holds {source}:{held}; "
                f"give another --dataset-id to fetch {source}:{accession}"
            )


def _rebuild_message(held: Any, wanted: Any) -> str:
    """Say why a manifest built for another selection is rebuilt."""
    built_for = f"for {held}" if held else "before radget recorded what a manifest selects"
    return (
        f"the manifest was built {built_for}; rebuilding it for {wanted} "
        "(files already downloaded stay)"
    )


def split_items(value: str | list[str] | None) -> tuple[str, ...]:
    """The items of a comma-separated option or of a list, without surrounding spaces.

    Empty items are dropped.
    """
    items = value.split(",") if isinstance(value, str) else value or ()
    return tuple(item.strip() for item in items if item.strip())


def require_matches(patterns: tuple[str, ...], names: list[str], where: str, lists: str) -> None:
    """Refuse a file name or glob pattern that matches nothing.

    The whole request is refused, so the other files are not fetched without that one.

    Args:
        patterns: the names and glob patterns asked for ("*" always passes).
        names: the file names there are.
        where: what holds the files, for the error message.
        lists: the command that lists them, for the error message.

    Raises:
        RadgetError: a pattern matches no name.
    """
    unmatched = [
        pattern
        for pattern in patterns
        if pattern != "*" and not any(fnmatchcase(name, pattern) for name in names)
    ]
    if unmatched:
        raise RadgetError(f"no file of {where} matches {', '.join(unmatched)}: {lists} lists them")


class NamesAsked(NamedTuple):
    """Names a caller asked for. Each must be held by some file."""

    column: str  # the manifest column that holds them
    what: str  # what they are called, in the error message
    asked: tuple[str, ...]


def require_listed(
    ds: Dataset, paths: Paths, column: str, what: str, asked: tuple[str, ...]
) -> None:
    """Refuse a data type or category that no file in the built manifests has.

    Such a name is most likely mistyped.

    Args:
        ds: the ad-hoc dataset.
        paths: its folders.
        column: the manifest column that holds the name.
        what: what the names are called, in the error message.
        asked: the names asked for.

    Raises:
        RadgetError: a name has no file.
    """
    held = {
        row[column]
        for _, manifest_dir in dataset_manifests.companion_manifests(ds, paths)
        for row in manifests.rows(manifest_dir, manifests.read_summary(manifest_dir))
    }
    unmatched = [name for name in asked if name not in held]
    if unmatched:
        raise RadgetError(
            f"no open file of these {what}: {', '.join(unmatched)}; "
            f"there are: {', '.join(sorted(held))}"
        )


# ----------------------------------------------------------------------
# Fetching
# ----------------------------------------------------------------------


def _open_run(
    ds: Dataset,
    *,
    root: PathLike,
    limit: int | None,
    workers: int,
    any_accession: bool = False,
) -> tuple[Paths, pipeline.Options]:
    """The folders and transfer settings of a run.

    A folder that holds another accession of the source is refused. With any_accession it is
    not: the accession then stands for one request (a selection file or a pinned file), not for
    a collection.
    """
    _, paths = dataset_manifests.resolve(ds, root=root)
    if not any_accession:
        requested = [(companion.source, companion.accession) for companion in ds.companions]
        for source, accession in requested or [(ds.source, ds.accession)]:
            _refuse_other_accession(ds, paths, source, accession)
    return paths, pipeline.Options(workers=workers, limit=limit)


def _verified(ds: Dataset, paths: Paths, *, built: Any, downloaded: Any) -> dict[str, Any]:
    """Verify the download and return the results of all three steps."""
    return {
        "dataset": ds.dataset_id,
        "manifest": built,
        "download": downloaded,
        "verify": pipeline.verify(ds, paths, log=log),
    }


def _build_or_reuse_companions(ds: Dataset, paths: Paths, selection: dict[str, list[str]]) -> Any:
    """The companion manifests for this selection, built if needed.

    Manifests on disk are reused, so a rerun resumes. They are rebuilt if a source has none
    yet, or if they were built for another selection or do not say for which. Files already
    downloaded stay.
    """
    existing = dataset_manifests.companion_manifests(ds, paths)
    # Asked for now, but not by the run that built the others.
    missing = dataset_manifests.not_built(ds, existing)
    built_for = [manifests.read_summary(path).get("selection") for _, path in existing]
    changed = any(earlier != selection for earlier in built_for)
    if changed:
        log(_rebuild_message(built_for[0], selection))
    if existing and not changed and not missing:
        return {
            dataset_manifests.companion_label(source, path): str(path) for source, path in existing
        }
    return pipeline.build_companions(ds, paths, force=bool(existing))


def fetch_companions(
    ds: Dataset,
    *,
    root: PathLike,
    selection: dict[str, list[str]],
    limit: int | None = None,
    workers: int = pipeline.Options.workers,
    accept_licence: bool = False,
    named: NamesAsked | None = None,
) -> dict[str, Any]:
    """Download the companions of an ad-hoc dataset and verify them. A rerun resumes.

    Args:
        ds: the ad-hoc dataset.
        root: cohort root.
        selection: what the caller selects (--files, data types), as the source records it in
            summary.json.
        limit: pilot: only the first N files.
        workers: files in parallel.
        accept_licence: confirm a companion's terms.
        named: names that some file must have.

    Returns:
        The dataset id and the results of manifest, download and verify.
    """
    paths, options = _open_run(ds, root=root, limit=limit, workers=workers)
    built = _build_or_reuse_companions(ds, paths, selection)
    if named:
        require_listed(ds, paths, column=named.column, what=named.what, asked=named.asked)
    downloaded = pipeline.download_companions(
        ds, paths, options, log=log, accept_licence=accept_licence
    )
    return _verified(ds, paths, built=built, downloaded=downloaded)


def _build_or_reuse_images(
    ds: Dataset,
    paths: Paths,
    *,
    selection: dict[str, list[str]] | None,
    source_args: dict[str, Any],
) -> dict[str, Any]:
    """The images manifest for this selection, built if needed.

    A manifest on disk is reused, so a rerun resumes. It is rebuilt if it was built for another
    selection (other groups or extensions), or does not say for which. Files already downloaded
    stay.
    """
    manifest_dir = paths.manifest_dir(ds.source, dataset_manifests.images_release(ds))
    exists = (manifest_dir / "summary.json").exists()
    held = manifests.read_summary(manifest_dir).get("selection") if exists else None
    wanted = selection if selection is not None else ds.selection(ds.download)
    if exists and held == wanted:
        return {"manifest_dir": str(manifest_dir), "reused": True}
    if exists:
        log(_rebuild_message(held, wanted))
    built = pipeline.build_images(
        ds,
        paths,
        groups=list(ds.download),
        shards=1,
        release=None,
        force=exists,
        **source_args,
    )
    built["rebuilt_for_new_selection"] = exists
    return built


def fetch_images(
    ds: Dataset,
    *,
    root: PathLike,
    limit: int | None,
    workers: int,
    confirmation: tuple[str, dict[str, str]] | None = None,
    selection: dict[str, list[str]] | None = None,
    any_accession: bool = False,
    **source_args: Any,
) -> dict[str, Any]:
    """Download the images of an ad-hoc dataset and verify them. A rerun resumes.

    Args:
        ds: the ad-hoc dataset.
        root: cohort root.
        limit: pilot: only the first N objects.
        workers: objects in parallel.
        confirmation: the user's confirmation of the terms, for the dataset card.
        selection: what the caller selects, when the dataset's groups do not say all of it (a
            MIDRC selection file).
        any_accession: allow a folder that holds another accession of the source.
        **source_args: passed on to the source's manifest build.

    Returns:
        The dataset id and the results of manifest, download and verify.
    """
    paths, options = _open_run(
        ds, root=root, limit=limit, workers=workers, any_accession=any_accession
    )
    built = _build_or_reuse_images(ds, paths, selection=selection, source_args=source_args)
    downloaded = pipeline.download_images(ds, paths, options, log=log, confirmation=confirmation)
    return _verified(ds, paths, built=built, downloaded=downloaded)


def fetch_series(
    ds: Dataset,
    groups: list[str],
    terms: str,
    accept_licence: bool,
    limit: int | None,
    workers: int,
    root: PathLike,
) -> dict[str, Any]:
    """Fetch some groups of an ad-hoc collection, once their terms are confirmed."""
    ds = replace(ds, download=tuple(groups), confirm=terms)
    confirmation = licences.confirm(ds.dataset_id, ds.confirm, accept_licence)  # before any write
    return fetch_images(ds, root=root, limit=limit, workers=workers, confirmation=confirmation)
