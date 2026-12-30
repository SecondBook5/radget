"""The Python API for files that are here: import, unpack and clinical.

Each function is the command of the same name (import_ is radget import). Arguments that all of
them take, such as root and out, are described in radget.api.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from radget.cohort import archives, dataset_manifests, folder_import, imports
from radget.cohort import clinical as clinical_folder
from radget.errors import RadgetError
from radget.output import PathLike, configure, log, save_result
from radget.registry import Dataset

__all__ = ["clinical", "import_", "unpack"]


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
    """Copy a file, or a folder of an authorized dataset, into a dataset (radget import).

    A dataset that only its owner gives out (`radget info` shows access: request) takes the whole
    folder you were given, or one file of it. Every file goes to a group by its path, is hashed,
    copied and checked, and a later import adds the files that are new.

    Without companion, a file the size of one in the built images manifest is taken for that
    file (a Zenodo zip fetched elsewhere, say). Its checksum must match, and it is placed so
    that the download skips it. Any other file goes to the dataset's manual companion.

    A file is refused if its sha256 differs from expect_sha256 or the registry's pin, or if it
    is named .zip and is not a ZIP archive. It is copied, never moved, unpacked or run. It gets
    a manifest or ledger line and a deep check, as a download does.

    root, data_root, manifest_root, config, out and verbose are described in radget.api.

    Args:
        dataset: the registered dataset.
        file: the local file, or the folder of an authorized dataset.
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
    if ds.obtain is not None and companion is None and expect_sha256 is None:
        imported = folder_import.import_folder(
            ds, paths, Path(file).expanduser(), accept_licence=accept_licence, log=log
        )
        return save_result(imported, out)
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
