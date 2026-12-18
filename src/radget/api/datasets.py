"""The Python API for datasets: manifest, download, verify, import, unpack and clinical.

migrate and setup are here too. Each function is the command of the same name (import_ is radget
import). Arguments that many of them take, such as root and out, are described in radget.api.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from radget import deps, registry
from radget.cohort import archives, dataset_manifests, imports, licences, pipeline
from radget.cohort import clinical as clinical_folder
from radget.cohort.layout import Paths
from radget.cohort.migration import migrate as run_migration
from radget.errors import RadgetError
from radget.output import PathLike, configure, log, save_result
from radget.registry import Dataset

__all__ = ["clinical", "download", "import_", "manifest", "migrate", "setup", "unpack", "verify"]

# Folders checked in parallel, unless the caller says otherwise.
CHECK_WORKERS = 16


# ----------------------------------------------------------------------
# Manifest
# ----------------------------------------------------------------------


def manifest(
    dataset: str | Dataset,
    groups: str | list[str] | None = None,
    shards: int | None = None,
    companions: bool = False,
    images: bool = True,
    release: str | None = None,
    force: bool = False,
    root: PathLike = None,
    data_root: PathLike = None,
    manifest_root: PathLike = None,
    config: PathLike = None,
    out: PathLike = None,
    verbose: bool = True,
) -> dict[str, Any]:
    """Build the versioned manifest of a dataset.

    root, data_root, manifest_root, config, out and verbose are described in radget.api.

    Args:
        dataset: a registered dataset id, or a Dataset.
        groups: groups to list, comma-separated or a list, or "all" (default: the registry's
            download).
        shards: number of shards (default: the registry's).
        companions: also build the manifests of the molecular companions.
        images: False builds only the companions' manifests.
        release: manifest release (default: the registry's).
        force: rebuild an existing manifest. Downloaded files stay.

    Returns:
        The dataset id, with a summary of each manifest that was built.

    Raises:
        RadgetError: the manifest cannot be built.
    """
    configure(verbose)
    pipeline.at_least(1, shards=shards)
    ds, paths = dataset_manifests.resolve(
        dataset, config=config, root=root, data_root=data_root, manifest_root=manifest_root
    )
    result: dict[str, Any] = {"dataset": ds.dataset_id}
    if images and ds.source in registry.IMAGE_SOURCES:
        result["images"] = pipeline.build_images(
            ds, paths, groups=ds.select_groups(groups), shards=shards, release=release, force=force
        )
        log(f"{ds.dataset_id}: images manifest written to {result['images']['manifest_dir']}")
    if companions:
        result["companions"] = pipeline.build_companions(ds, paths, force=force, log=log)
    return save_result(result, out)


# ----------------------------------------------------------------------
# Download
# ----------------------------------------------------------------------


def _build_missing(ds: Dataset, paths: Paths) -> None:
    """Build the images manifest, and log its size before anything is fetched."""
    log(f"{ds.dataset_id}: no images manifest yet; building it")
    built = pipeline.build_images(
        ds, paths, groups=ds.select_groups(None), shards=None, release=None, force=False
    )
    _log_size(ds.dataset_id, built)


def _log_size(subject: str, built: dict[str, Any]) -> None:
    """Log how much a new manifest lists, before any of it is fetched."""
    count = built.get("series", built.get("objects"))
    log(
        f"{subject}: {count} objects, {built['bytes'] / 1e9:,.1f} GB, "
        f"listed in {built['manifest_dir']}"
    )


def _confirm_terms(
    ds: Dataset, *, images: bool, companions: bool, accept_licence: bool
) -> dict[str, dict[str, str]]:
    """Ask for every set of terms this run needs, before anything is fetched.

    They are asked together, so one confirmation covers only what was shown.

    Returns:
        The record of each confirmation, by what it covers.
    """
    pending = []
    if images:
        pending.append((ds.dataset_id, ds.confirm))
    if companions:
        pending += licences.companion_terms(ds)
    return dict(licences.confirm_all(ds.dataset_id, pending, accept_licence))


def _download_images(
    ds: Dataset,
    paths: Paths,
    options: pipeline.Options,
    *,
    shard: int | None,
    release: str | None,
    confirmed: dict[str, dict[str, str]],
) -> Any:
    """Fetch one shard of the images or all of them."""
    # Build a missing manifest here, with two exceptions. The tasks of a Slurm array start
    # together and would write the same files, so a shard never builds. A release asked for by name
    # is never built either, because today's listing is not that release.
    if (
        shard is None
        and release is None
        and dataset_manifests.built_images_manifest(ds, paths) is None
    ):
        _build_missing(ds, paths)
    confirmation = (ds.dataset_id, confirmed[ds.dataset_id]) if ds.dataset_id in confirmed else None
    return pipeline.download_images(
        ds, paths, options, shard=shard, release=release, log=log, confirmation=confirmation
    )


def _download_companions(
    ds: Dataset, paths: Paths, options: pipeline.Options, *, accept_licence: bool
) -> dict[str, Any]:
    """Fetch the molecular companions, building their manifests first if there are none."""
    fetched = any(
        dataset_manifests.source_module(companion.source).FETCHED for companion in ds.companions
    )
    if fetched and not dataset_manifests.companion_manifests(ds, paths):
        log(f"{ds.dataset_id}: no companion manifests yet; building them")
        for built in pipeline.build_companions(ds, paths, force=False, log=log):
            _log_size(f"{ds.dataset_id}: {built['source']}", built)
    return pipeline.download_companions(ds, paths, options, log=log, accept_licence=accept_licence)


def _download_extras(ds: Dataset, paths: Paths) -> Any:
    """Fetch NLST's TCIA extras: what TCIA has and IDC lacks, then build the clinical folder."""
    if "tcia_pins" not in ds.extras:
        raise RadgetError(f"{ds.dataset_id} has no extras")
    # The extras are written beside the legacy folders: inputs/tcia, dicom/ct_tcia.
    if ds.layout != "legacy_nlst":
        raise RadgetError(
            f"{ds.dataset_id}'s TCIA extras are only written next to its legacy folders"
        )
    from radget.sources.tcia_nlst import DATA, fetch_nlst_extras

    fetched = fetch_nlst_extras(
        paths.images.parent, ds.release, DATA / ds.extras["tcia_pins"], log=log
    )
    # The folder's result is kept apart from the fetch's own "passed", which the exit status reads.
    folder = clinical_folder.after_download(ds, paths, log)
    try:  # the extras are fetched: a card that cannot be written does not undo them
        dataset_manifests.write_card(ds, paths)
    except RadgetError as e:
        log(f"{ds.dataset_id}: the card was not updated: {e}")
    except OSError as e:
        log(f"{ds.dataset_id}: the card was not updated: {e.strerror or type(e).__name__}")
    return {**fetched, "clinical": folder}


def download(
    dataset: str | Dataset,
    shard: int | None = None,
    limit: int | None = None,
    workers: int = pipeline.Options.workers,
    retries: int = pipeline.Options.retries,
    s5_workers: int = pipeline.Options.s5_workers,
    timeout: int = pipeline.Options.timeout,
    images: bool = True,
    companions: bool = False,
    extras: bool = False,
    accept_licence: bool = False,
    refetch_mismatched: bool = False,
    release: str | None = None,
    root: PathLike = None,
    data_root: PathLike = None,
    manifest_root: PathLike = None,
    config: PathLike = None,
    out: PathLike = None,
    verbose: bool = True,
) -> dict[str, Any]:
    """Download a dataset from its manifest. A rerun resumes.

    A missing manifest is built first, unless a shard or a release is named. A dataset or a
    fetched companion under restrictive or unclear terms is downloaded only with
    accept_licence=True, which the dataset card records.

    root, data_root, manifest_root, config, out and verbose are described in radget.api.

    Args:
        dataset: a registered dataset id, or a Dataset.
        shard: fetch only this shard, as one task of a Slurm array does (default: all).
        limit: pilot: only the first N objects of each shard.
        workers: objects in parallel.
        retries: attempts per object.
        s5_workers: IDC only: s5cmd workers per series.
        timeout: IDC only: seconds per series attempt.
        images: False skips the images.
        companions: also fetch the molecular companions and link tables.
        extras: NLST only: also fetch what TCIA has and IDC lacks.
        accept_licence: confirm the terms (the confirm of the registry entry).
        refetch_mismatched: first remove the objects that the last verification listed as
            mismatch and a deep check still finds so, then fetch them again. Removals are
            recorded in ledger/removed.tsv.
        release: manifest release (default: the registry's, or the latest built).

    Returns:
        The dataset id and the results of what was fetched. What the registry says a download
        leaves out is logged and listed under not_fetched. After the companions, or the extras, the
        clinical folder is built (see clinical); its result, or its error, is under their
        "clinical" key and never changes the others or the exit status.

    Raises:
        RadgetError: the request cannot be carried out.
    """
    configure(verbose)
    ds, paths = dataset_manifests.resolve(
        dataset, config=config, root=root, data_root=data_root, manifest_root=manifest_root
    )
    if shard is not None and (companions or extras):
        raise RadgetError(
            "--shard is for the images of one array task; "
            "fetch companions and extras in their own run"
        )
    pipeline.at_least(0, shard=shard)
    options = pipeline.Options(
        workers=workers,
        retries=retries,
        s5_workers=s5_workers,
        timeout=timeout,
        limit=limit,
        refetch_mismatched=refetch_mismatched,
    )
    result: dict[str, Any] = {"dataset": ds.dataset_id}
    if ds.not_fetched:  # logged before anything is fetched, and kept in the result
        result["not_fetched"] = list(ds.not_fetched)
        for sentence in ds.not_fetched:
            log(f"{ds.dataset_id}: not fetched: {sentence}")
    with_images = images and ds.source in registry.IMAGE_SOURCES
    confirmed = _confirm_terms(
        ds, images=with_images, companions=companions, accept_licence=accept_licence
    )
    if with_images:
        result["images"] = _download_images(
            ds, paths, options, shard=shard, release=release, confirmed=confirmed
        )
    if companions:
        result["companions"] = _download_companions(
            ds, paths, options, accept_licence=accept_licence
        )
    if extras:
        result["extras"] = _download_extras(ds, paths)
    return save_result(result, out)


# ----------------------------------------------------------------------
# Verify, import, unpack and clinical
# ----------------------------------------------------------------------


def verify(
    dataset: str | Dataset,
    deep: bool = False,
    workers: int = CHECK_WORKERS,
    companions: bool = True,
    images: bool = True,
    release: str | None = None,
    root: PathLike = None,
    data_root: PathLike = None,
    manifest_root: PathLike = None,
    config: PathLike = None,
    out: PathLike = None,
    verbose: bool = True,
) -> dict[str, Any]:
    """Check a download against its manifests.

    The report gives counts, never identifiers, and link counts. Once any companion has been
    built, a companion whose manifest is missing fails the verification.

    root, data_root, manifest_root, config, out and verbose are described in radget.api.

    Args:
        dataset: a registered dataset id, or a Dataset.
        deep: also check file counts and exact bytes, or checksums.
        workers: folders checked in parallel.
        companions: False checks only the images.
        images: False checks only the companions.
        release: images manifest release (default: the registry's, or the latest built).

    Returns:
        The reports and link counts. passed is False if something is missing or wrong.
        not_built names any companion source without a manifest.

    Raises:
        RadgetError: there is nothing to verify.
    """
    configure(verbose)
    ds, paths = dataset_manifests.resolve(
        dataset, config=config, root=root, data_root=data_root, manifest_root=manifest_root
    )
    pipeline.at_least(1, workers=workers)
    result = pipeline.verify(
        ds,
        paths,
        deep=deep,
        workers=workers,
        release=release,
        companions=companions,
        images=images,
        log=log,
    )
    return save_result(result, out)


def import_(
    dataset: str | Dataset,
    file: str | Path,
    companion: str | None = None,
    expect_sha256: str | None = None,
    accept_licence: bool = False,
    release: str | None = None,
    root: PathLike = None,
    data_root: PathLike = None,
    manifest_root: PathLike = None,
    config: PathLike = None,
    out: PathLike = None,
    verbose: bool = True,
) -> dict[str, Any]:
    """Copy a file you have into a dataset. On the command line this is radget import.

    Without companion, a file the size of one in the built images manifest is taken for that
    file (a Zenodo zip fetched elsewhere, say). Its checksum must match, and it is placed so
    that the download skips it. Any other file goes to the dataset's manual companion.

    A file is refused if its sha256 differs from expect_sha256 or the registry's pin, or if it
    is named .zip and is not a ZIP archive. It is copied, never moved, unpacked or run. It gets
    a manifest or ledger line and a deep check, as a download does.

    root, data_root, manifest_root, config, out and verbose are described in radget.api.

    Args:
        dataset: the registered dataset.
        file: the local file.
        companion: the manual companion's accession. The file then goes to it.
        expect_sha256: refuse the file unless its sha256 is this.
        accept_licence: confirm restrictive or unclear terms of the dataset or companion.
        release: images manifest to match the file against (default: the registry's, or the
            latest built).

    Returns:
        What was placed, and its verification.

    Raises:
        RadgetError: the file is refused, or terms need confirmation.
    """
    configure(verbose)
    ds, paths = dataset_manifests.resolve(
        dataset, config=config, root=root, data_root=data_root, manifest_root=manifest_root
    )
    result = imports.import_file(
        ds,
        paths,
        file,
        companion=companion,
        expect_sha256=expect_sha256,
        accept_licence=accept_licence,
        release=release,
        log=log,
    )
    return save_result(result, out)


def unpack(
    dataset: str | Dataset,
    dest: str | Path,
    file_name: str | None = None,
    release: str | None = None,
    root: PathLike = None,
    data_root: PathLike = None,
    manifest_root: PathLike = None,
    config: PathLike = None,
    out: PathLike = None,
    verbose: bool = True,
) -> dict[str, Any]:
    """Check a dataset's ZIP archive against its checksum, then extract it into a new folder.

    Nothing is written if any member of the archive has an absolute path, a ".." part or a
    backslash, is a symbolic link, a duplicate or encrypted, or is packed with a method Python
    cannot read. The member listing and the archive's published name go to
    <dest>/UNPACKED.json (mode 600).

    root, data_root, manifest_root, config, out and verbose are described in radget.api.

    Args:
        dataset: the registered dataset.
        dest: a new or empty folder outside the dataset's folders.
        file_name: which archive, by published name or object id, when the dataset holds
            several.
        release: images manifest that lists the archive (default: the registry's, or the latest
            built).

    Returns:
        Counts and the archive's object id. Its published name is given only where the source's
        names are public.

    Raises:
        RadgetError: the archive or the destination is refused.
    """
    configure(verbose)
    ds, paths = dataset_manifests.resolve(
        dataset, config=config, root=root, data_root=data_root, manifest_root=manifest_root
    )
    result = archives.unpack(ds, paths, dest, file_name=file_name, release=release, log=log)
    return save_result(result, out)


def clinical(
    dataset: str | Dataset,
    force: bool = False,
    release: str | None = None,
    root: PathLike = None,
    data_root: PathLike = None,
    manifest_root: PathLike = None,
    config: PathLike = None,
    out: PathLike = None,
    verbose: bool = True,
) -> dict[str, Any]:
    """Make a dataset's clinical folder from its downloaded clinical files, or check it.

    A download of the companions ends with this. The folder holds each clinical file that matches
    its checksum under its published name (an archive extracted, one inside another too), with a
    README.txt and a CLINICAL.json. A file that is not downloaded or does not match is left out and
    reported, with what to run. A folder that is there and holds what a build would make now is
    left alone. One that radget did not make is never removed.

    root, data_root, manifest_root, config, out and verbose are described in radget.api.

    Args:
        dataset: the registered dataset.
        force: build the folder again even when it is current.
        release: not used. The folder is always built from the newest companion manifests, and
            a release is refused so that no folder is built from some sources' files only. It
            is a parameter so that this function takes the options of radget clinical.

    Returns:
        The dataset, the folder, its state ("built", "current", or "none" when the dataset has no
        clinical file), how many files were placed, those left out (name, source, reason) and
        passed, which is False when any was left out.

    Raises:
        RadgetError: a release is given, the folder was not made by radget, a leftover of an
            interrupted build lies beside it, a manifest was changed, or the system failed as the
            folder was written (the message gives its reason, never a path).
    """
    configure(verbose)
    if release is not None:
        raise RadgetError(
            "radget clinical builds from the newest companion manifests; "
            "--release is not used by it"
        )
    ds, paths = dataset_manifests.resolve(
        dataset, config=config, root=root, data_root=data_root, manifest_root=manifest_root
    )
    result = clinical_folder.build(ds, paths, force=force, log=log)
    if result["state"] == "built":  # the card names the folder and the checksum of its record
        dataset_manifests.write_card(ds, paths)
    return save_result(result, out)


# ----------------------------------------------------------------------
# Setup and migrate
# ----------------------------------------------------------------------


def setup(
    source: str,
    check: bool = False,
    reach: bool = False,
    out: PathLike = None,
    verbose: bool = True,
) -> dict[str, Any]:
    """Install what one source needs, or with check only report it.

    out and verbose are described in radget.api.

    Args:
        source: idc, tcia, synapse, direct, zenodo, midrc, geo, gdc or pdc.
        check: only report, and install nothing.
        reach: also try the source's public endpoint.

    Returns:
        The source's status: its packages, what is missing and whether it is ready.

    Raises:
        RadgetError: the source is unknown, or installing failed.
    """
    configure(verbose)
    return save_result(deps.setup(source, check=check, reach=reach), out)


def migrate(
    dataset: str = "nlst",
    execute: bool = False,
    deep: bool = False,
    workers: int = CHECK_WORKERS,
    root: PathLike = None,
    config: PathLike = None,
    out: PathLike = None,
    verbose: bool = True,
) -> dict[str, Any]:
    """Move a dataset from an older layout into the standard layout. Without execute, only plan.

    The older layouts are NLST's legacy folders, and the folders that nlst_download used for
    other IDC collections.

    config, out and verbose are described in radget.api.

    Args:
        dataset: a registered dataset id.
        execute: carry out the move.
        deep: verify deeply before the move.
        workers: folders checked in parallel.
        root: cohort root of the standard layout.

    Returns:
        The planned moves. With execute, also the verification results and the next step.

    Raises:
        RadgetError: there is nothing to move, verification fails or a move cannot be made.
    """
    configure(verbose)
    pipeline.at_least(1, workers=workers)
    result = run_migration(
        registry.get(dataset, config), root=root, execute=execute, deep=deep, workers=workers
    )
    return save_result(result, out)
