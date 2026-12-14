"""The source functions of the Python API: idc, synapse, direct, zenodo and midrc.

Each lists what its source holds, or with download=True fetches it as an ad-hoc dataset (see
adhoc.py). tcia, geo, gdc and pdc can be imported from here too. The arguments and return
values they all share are described in radget.api.
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import replace
from pathlib import Path
from typing import Any

from radget import registry
from radget.api import adhoc
from radget.api.molecular import gdc, geo, pdc
from radget.api.tcia_sources import tcia
from radget.cohort import licences, pipeline
from radget.errors import AccessRefused, RadgetError
from radget.output import PathLike, configure, log, table
from radget.registry import Archive, Dataset, Group
from radget.sources.common import licence_terms

__all__ = ["direct", "gdc", "geo", "idc", "midrc", "pdc", "synapse", "tcia", "zenodo"]


# ----------------------------------------------------------------------
# IDC
# ----------------------------------------------------------------------


def _idc_groups(rows: list[dict[str, Any]]) -> tuple[Group, ...]:
    """One group per modality of the original series, and one for all analysis results."""
    modalities = sorted({row["modality"] for row in rows if not row["analysis_result_id"]})
    analyses = sorted({row["analysis_result_id"] for row in rows if row["analysis_result_id"]})
    groups = [Group(modality.lower(), modalities=(modality,)) for modality in modalities]
    if analyses:
        groups.append(Group("analysis", analysis_results=tuple(analyses)))
    return tuple(groups)


def _idc_licences(rows: list[dict[str, Any]], groups: list[Group]) -> Counter[str]:
    """The number of series under each licence, among those the groups hold."""
    stated: Counter[str] = Counter()
    for row in rows:
        if any(group.holds(row["modality"], row["analysis_result_id"]) for group in groups):
            stated[row["licence"] or ""] += row["series"]
    return stated


def idc(
    collection_id: str,
    download: bool = False,
    groups: str | list[str] | None = None,
    describe: bool = False,
    dataset_id: str | None = None,
    root: PathLike = None,
    limit: int | None = None,
    workers: int = pipeline.Options.workers,
    accept_licence: bool = False,
    json: bool = False,
    out: PathLike = None,
    verbose: bool = True,
) -> Any:
    """What IDC holds for a collection, by modality and analysis result.

    download, dataset_id, root, json, out, verbose and the return value are described in
    radget.api.

    Args:
        collection_id: IDC collection_id, such as tcga_luad.
        groups: with download, modality groups in lower case (default: all originals).
        describe: count the original series by body region, contrast phase and usability, read
            from series descriptions.
        limit: pilot: only the first N series.
        workers: series in parallel.
        accept_licence: confirm series under a licence other than CC BY, or under none.

    Raises:
        RadgetError: the request cannot be carried out, or terms need confirmation.
    """
    configure(verbose)
    from radget.sources import idc as idc_source

    if describe and not download:
        return table(idc_source.describe(collection_id), json, out)
    rows = idc_source.listing(collection_id)
    if not download:
        return table(rows, json, out)
    modality_groups = _idc_groups(rows)
    _, releases = registry.settings()
    ds = adhoc.define(
        "idc",
        collection_id,
        dataset_id=dataset_id,
        groups=modality_groups,
        release=releases.get("idc", ""),
        download=(),
    )
    originals = [group.name for group in modality_groups if not group.is_analysis]
    names = ds.select_groups(groups or originals)
    stated = _idc_licences(rows, [ds.group(name) for name in names])
    return adhoc.fetch_series(
        ds,
        groups=names,
        terms=licence_terms("IDC", stated, "series"),
        accept_licence=accept_licence,
        limit=limit,
        workers=workers,
        root=root,
    )


# ----------------------------------------------------------------------
# Synapse, a single URL, Zenodo and MIDRC
# ----------------------------------------------------------------------


def synapse(
    entity_id: str,
    download: bool = False,
    extensions: str | list[str] | None = None,
    dataset_id: str | None = None,
    root: PathLike = None,
    limit: int | None = None,
    workers: int = pipeline.Options.workers,
    json: bool = False,
    out: PathLike = None,
    verbose: bool = True,
) -> Any:
    """Files under a Synapse folder or project, by extension (needs SYNAPSE_AUTH_TOKEN).

    download, dataset_id, root, json, out, verbose and the return value are described in
    radget.api.

    Args:
        entity_id: Synapse id, such as syn26722571.
        extensions: the file extensions to fetch, such as .nii.gz,.mha. download needs them.
        limit: pilot: only the first N files.
        workers: files in parallel.
    """
    configure(verbose)
    from radget.sources import synapse as synapse_source

    if not download:
        return table(synapse_source.listing(entity_id), json, out)
    wanted_extensions = tuple(extension.lower() for extension in adhoc.split_items(extensions))
    if not wanted_extensions:
        raise RadgetError(
            "name the file extensions to fetch, for example --extensions .nii.gz,.mha"
        )
    ds = adhoc.define(
        "synapse",
        entity_id,
        dataset_id=dataset_id,
        groups=(
            Group("files", parent=entity_id, extensions=wanted_extensions),
            Group("other", parent=entity_id),
        ),
        download=("files",),
    )
    result = adhoc.fetch_images(ds, root=root, limit=limit, workers=workers)
    left_out = result["manifest"].get("files_left_out")
    if left_out:
        log(f"{left_out} file(s) under {entity_id} have another extension and are left out")
    return result


def _pinned_archive(
    url: str, *, sha256: str | None, size: int | None, file_name: str | None
) -> Archive:
    """The one file of a direct download. Its sha256, size and name must be given."""
    if not (sha256 and size and file_name):
        raise RadgetError("a direct download is pinned: give --sha256, --size and --file-name")
    sha256 = sha256.strip().lower()
    if not re.fullmatch("[0-9a-f]{64}", sha256):
        raise RadgetError("--sha256 takes the 64 hexadecimal characters of the file's checksum")
    pipeline.at_least(1, size=size)
    gdrive_id = url[len("gdrive:") :] if url.startswith("gdrive:") else ""
    return Archive(file_name, sha256, size, url="" if gdrive_id else url, gdrive_id=gdrive_id)


def direct(
    url: str,
    download: bool = False,
    sha256: str | None = None,
    size: int | None = None,
    file_name: str | None = None,
    dataset_id: str | None = None,
    root: PathLike = None,
    json: bool = False,
    out: PathLike = None,
    verbose: bool = True,
) -> Any:
    """The size of a file at a URL (or gdrive:<id>). With download, fetch it.

    A download is pinned: it needs the file's sha256, size and name.

    download, root, json, out, verbose and the return value are described in radget.api.

    Args:
        url: https URL, or gdrive:<file id>.
        sha256: the expected sha256.
        size: the expected size in bytes.
        file_name: the name to store it under.
        dataset_id: folder name under the root (default: direct_<file name>).
    """
    configure(verbose)
    from radget.sources import direct as direct_source

    if not download:
        return table(direct_source.listing(url), json, out)
    archive = _pinned_archive(url, sha256=sha256, size=size, file_name=file_name)
    name = adhoc.slug(archive.file_name)
    ds = adhoc.define(
        "direct",
        accession=dataset_id or name,
        dataset_id=dataset_id or f"direct_{name}",
        groups=(Group("archive"),),
        download=("archive",),
        archive=archive,
    )
    return adhoc.fetch_images(ds, root=root, limit=None, workers=1, any_accession=True)


def _zenodo_dataset(
    record: dict[str, Any], *, files: str | list[str] | None, dataset_id: str | None
) -> Dataset:
    """The ad-hoc dataset of one record version. Its group "files" holds the files asked for."""
    from radget.sources import zenodo as zenodo_source

    version_id = zenodo_source.record_id(record)
    patterns = adhoc.split_items(files) or ("*",)
    adhoc.require_matches(
        patterns,
        [file["name"] for file in zenodo_source.files(record)],
        f"Zenodo record {version_id}",
        f"radget zenodo {version_id}",
    )
    return adhoc.define(
        "zenodo",
        version_id,
        dataset_id=dataset_id,
        title=str(record["metadata"].get("title", f"zenodo:{version_id}")),
        licence=zenodo_source.licence_id(record) or "not stated in the Zenodo record",
        citation=zenodo_source.citation(record),
        dois=(str(record.get("doi", "")),) if record.get("doi") else (),
        groups=(Group("files", files=patterns), Group("other", files=("*",))),
        download=("files",),
        confirm=zenodo_source.terms(record),
    )


def zenodo(
    record_id: str,
    download: bool = False,
    files: str | list[str] | None = None,
    accept_licence: bool = False,
    dataset_id: str | None = None,
    root: PathLike = None,
    limit: int | None = None,
    workers: int = pipeline.Options.workers,
    json: bool = False,
    out: PathLike = None,
    verbose: bool = True,
) -> Any:
    """One version of a Zenodo record: title, version, licence, access, DOI and its files.

    Each file is listed with its size and MD5, and a download is checked against Zenodo's MD5.

    download, dataset_id, root, json, out, verbose and the return value are described in
    radget.api.

    Args:
        record_id: Zenodo record id, such as 22688334.
        files: with download, file names or glob patterns (default: all).
        accept_licence: confirm a non-commercial, no-derivatives or unstated licence.
        limit: pilot: only the first N files.
        workers: files in parallel.

    Raises:
        AccessRefused: the record is restricted.
        RadgetError: the request cannot be carried out, or terms need confirmation.
    """
    configure(verbose)
    from radget.sources import zenodo as zenodo_source

    if not download:
        return table(zenodo_source.listing(record_id), json, out)
    record = zenodo_source.record(record_id)
    if not zenodo_source.is_open(record):
        raise AccessRefused(zenodo_source.refusal(record))
    ds = _zenodo_dataset(record, files=files, dataset_id=dataset_id)
    confirmation = licences.confirm(ds.dataset_id, ds.confirm, accept_licence)
    return adhoc.fetch_images(
        ds, root=root, limit=limit, workers=workers, confirmation=confirmation, rec=record
    )


def _midrc_dataset(ids: list[str], *, digest: str, dataset_id: str | None) -> Dataset:
    """The ad-hoc dataset of a selection. It has no groups until the records are read."""
    from radget.sources import midrc as midrc_source

    chosen_id = dataset_id or midrc_source.default_dataset_id(ids)
    return adhoc.define(
        "midrc",
        digest[:12],
        dataset_id=chosen_id,
        title=f"MIDRC selection of {len(ids)} data file(s)",
        summary=f"Fetched with radget midrc from a selection of {len(ids)} object id(s)",
        licence=midrc_source.LICENCE,
        citation=midrc_source.CITATION,
        groups=(),
        download=(),
        confirm=midrc_source.TERMS,
    )


def _with_modality_groups(ds: Dataset, records: list[dict[str, Any]]) -> Dataset:
    """The dataset with one group per modality in the records, all of them to be downloaded."""
    from radget.sources import midrc as midrc_source

    modalities = sorted({str(record.get("modality") or "other") for record in records})
    groups = tuple(
        Group(midrc_source.group_of({"modality": modality}), modalities=(modality,))
        for modality in modalities
    )
    return replace(ds, groups=groups, download=tuple(group.name for group in groups))


def midrc(
    selection: str | Path,
    download: bool = False,
    accept_licence: bool = False,
    dataset_id: str | None = None,
    root: PathLike = None,
    limit: int | None = None,
    workers: int = pipeline.Options.workers,
    json: bool = False,
    out: PathLike = None,
    verbose: bool = True,
) -> Any:
    """MIDRC data files listed by object id in a selection CSV (needs MIDRC_CREDENTIALS).

    A listing gives each object's modality, series description, slice thickness, size, project
    and licence. A download is checked against MIDRC's size and MD5. An object id that MIDRC's
    index does not know, or that is not open access, is refused and named.

    download, root, json, out, verbose and the return value are described in radget.api.

    Args:
        selection: CSV file with an object_id column of MIDRC data_file object ids.
        accept_licence: confirm MIDRC's data use agreement.
        dataset_id: folder name under the root (default: midrc_<first 12 hex of the
            selection's sha256>).
        limit: pilot: only the first N files.
        workers: files in parallel.

    Raises:
        RadgetError: the request cannot be carried out, or terms need confirmation.
    """
    configure(verbose)
    from radget.sources import midrc as midrc_source

    if not download:
        return table(midrc_source.listing(selection), json, out)
    ids = midrc_source.read_selection(selection)
    digest = midrc_source.selection_sha256(ids)
    ds = _midrc_dataset(ids, digest=digest, dataset_id=dataset_id)
    confirmation = licences.confirm(ds.dataset_id, ds.confirm, accept_licence)  # before any request
    records = midrc_source.records(ids)
    return adhoc.fetch_images(
        _with_modality_groups(ds, records),
        root=root,
        limit=limit,
        workers=workers,
        confirmation=confirmation,
        selection={"object_ids_sha256": [digest]},
        any_accession=True,
        selection_file=selection,
        recs=records,
    )
