"""NCI Imaging Data Commons: versioned manifests from idc-index's index, and s5cmd transfers.

- The data release is pinned. Nothing is written unless the installed idc-index-data is
  the expected release, by default the registry's [releases] idc.
- A manifest is summary.json and shard_NNN.csv files: one row per series, one shard per
  Slurm array task. tests/golden pins the format, so that old downloads still verify.
- A series lies in <group>/<uu>/<uuid>/, or in <group>/<analysis_result_id>/<uu>/<uuid>/
  for an analysis result. <uuid> is crdc_series_uuid and <uu> its first two characters.
  IDC gives a revised series a new uuid, so a folder never changes meaning.
- Every series of the collection must fit one of the dataset's groups. If one does not,
  the build stops until someone decides where it belongs.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any, NamedTuple

from radget import provenance
from radget.cohort.manifests import already_built, write_shards, write_summary
from radget.errors import ConfigError, RadgetError, SourceError
from radget.registry import Dataset
from radget.sources.idc_excerpt import HEADER_COLUMNS, QUERIED, Excerpt
from radget.sources.idc_tables import client
from radget.sources.idc_transfers import fetcher as fetcher  # part of the source interface
from radget.sources.idc_transfers import mb_bytes

UUID = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")
SAFE = re.compile(r"^[A-Za-z0-9._-]+$")
BUCKETS = ("idc-open-data", "idc-open-data-two", "idc-open-data-cr")  # IDC's public AWS buckets
BYTES_PER_TB = 10**12  # sizes are decimal, as IDC's are (series_size_MB counts 10^6 bytes)
COLUMNS = [
    "crdc_series_uuid",
    "series_aws_url",
    "relpath",
    "instanceCount",
    "series_size_MB",
    "group",
    "Modality",
    "analysis_result_id",
    "series_init_idc_version",
    "series_revised_idc_version",
    "source_DOI",
    "license_short_name",
    "PatientID",
    "StudyInstanceUID",
    "SeriesInstanceUID",
    "segmented_SeriesInstanceUID",
    "segmented_relpath",
]
PACKAGES = ("idc-index", "idc-index-data", "s5cmd")
PUBLIC_NAMES = False  # published file names: IDC's files have no published names


# ----------------------------------------------------------------------
# Folders, query and release
# ----------------------------------------------------------------------


def relpath(group: str, analysis_result_id: Any, u: str, analysis_groups: set[str]) -> str:
    """The folder of the series with crdc_series_uuid u, relative to the images folder.

    Raises:
        ValueError: an analysis group's analysis_result_id is not safe as a folder name.
    """
    if group in analysis_groups:
        if not SAFE.match(analysis_result_id):
            raise ValueError(f"unsafe analysis_result_id {analysis_result_id!r}")
        return f"{group}/{analysis_result_id}/{u[:2]}/{u}"
    return f"{group}/{u[:2]}/{u}"


def series_query(ds: Dataset) -> str:
    """SQL that lists the collection's series, each with its group (NULL if none)."""
    cases = " ".join(f"WHEN {group.condition()} THEN '{group.name}'" for group in ds.groups)
    return f"""
        SELECT {", ".join(QUERIED)},
               CASE {cases} END AS "group"
        FROM index WHERE collection_id = '{ds.accession}'"""


def urls_match_uuids(df: Any) -> bool:
    """Whether every series_aws_url is s3://<a bucket>/<crdc_series_uuid>/*."""
    bucket = df["series_aws_url"].str.extract(r"^s3://([^/]+)/", expand=False)
    return bool(
        (
            bucket.isin(BUCKETS)
            & (df["series_aws_url"] == "s3://" + bucket + "/" + df["crdc_series_uuid"] + "/*")
        ).all()
    )


def check_release(c: Any, expect: str) -> str:
    """The installed index's release, after checking that it is the expected one."""
    got = str(c.get_idc_version())
    if got != expect:
        raise RadgetError(
            f"installed index is IDC {got}, expected {expect}. Install the pinned requirements, "
            "or change [releases] idc in the registry on purpose."
        )
    return got


def pinned_release(ds: Dataset) -> str | None:
    """The IDC data release the registry pins, which names the manifest."""
    return ds.release


# ----------------------------------------------------------------------
# The manifest
# ----------------------------------------------------------------------


def build_manifest(
    ds: Dataset, out: Path, *, groups: list[str], shards: int, release: str, force: bool = False
) -> dict[str, Any]:
    """Write the IDC manifest of a dataset into out. See radget.sources for the arguments.

    Returns:
        summary.json as written.

    Raises:
        RadgetError: the installed release differs, a series fits no group, the collection or
            the groups hold no series, there are more shards than series, or a manifest is
            there already and force is not set.
        SourceError: the index has malformed or repeated ids or URLs.
    """
    if shards < 1:
        raise RadgetError("--shards must be at least 1")
    index = client()
    idc_version = check_release(index, release)
    if (out / "summary.json").exists() and not force:
        raise already_built(out, ds.dataset_id)
    table = _whole_collection(index, ds, idc_version)
    selected = _selected_series(ds, table, groups=groups, shards=shards)
    mask_index_url = _link_masks(index, table, selected)
    return write_series(
        ds,
        out,
        table[selected],
        groups=groups,
        shards=shards,
        idc_version=idc_version,
        mask_index_url=mask_index_url,
    )


def excerpt(datasets: list[Dataset]) -> Excerpt | None:
    """The index's rows of the IDC datasets among these, or None when none is IDC's."""
    accessions = [ds.accession for ds in datasets if ds.source == "idc"]
    return Excerpt(client(), accessions) if accessions else None


def whole_collection(ds: Dataset, release: str, index: Excerpt | None = None) -> Any:
    """Every series of the collection, each with its group and folder, from the bundled index.

    Args:
        ds: the dataset.
        release: the data release that the index must be of.
        index: an excerpt that has the collection (default: the whole index).

    Raises:
        RadgetError: the installed release differs, or a series fits no group.
        SourceError: the index has malformed or repeated ids or URLs.
    """
    index = index or client()
    return _whole_collection(index, ds, check_release(index, release))


def _whole_collection(index: Any, ds: Dataset, idc_version: str) -> Any:
    table = index.sql_query(series_query(ds))
    if not len(table):
        raise RadgetError(f"IDC {idc_version} has no series with collection_id {ds.accession!r}")
    _check_every_series_grouped(ds, table)
    _check_identifiers(table)
    table["relpath"] = _relpaths(ds, table)
    table["segmented_SeriesInstanceUID"] = None  # _link_masks fills these two
    table["segmented_relpath"] = None
    return table


def write_series(
    ds: Dataset,
    out: Path,
    series: Any,
    *,
    groups: list[str],
    shards: int,
    idc_version: str,
    mask_index_url: str | None = None,
) -> dict[str, Any]:
    """Write the manifest of some series of the collection: all of a group's, or a cohort's.

    Args:
        ds: the dataset.
        out: the manifest folder.
        series: rows of whole_collection().
        groups: the groups they are from.
        shards: number of shards.
        idc_version: the IDC data release.
        mask_index_url: the address of the table that linked the masks, or None.

    Returns:
        summary.json as written.
    """
    chosen = _with_whole_numbers(series)
    shard_hashes = write_shards(
        out,
        chosen.to_dict("records"),
        columns=COLUMNS,
        shards=shards,
        key="crdc_series_uuid",
    )
    chosen["bytes"] = chosen["series_size_MB"].map(mb_bytes)
    summary = {
        "collection": ds.accession,
        "idc_data_version": idc_version,
        "packages": provenance.package_versions(PACKAGES),
        "repo_commit": provenance.repo_commit(),
        "created_utc": provenance.utc_now(),
        "groups": groups,
        "selection": ds.selection(groups),
        "shards": shards,
        **_size_counts(chosen),
        "analysis_results": _analysis_result_counts(chosen),
        "seg_masks": _mask_counts(chosen, mask_index_url),
        **_series_origins(chosen),
        "query": " ".join(series_query(ds).split()),
        "shard_sha256": shard_hashes,
    }
    write_summary(out, summary)
    return summary


def headers(ds: Dataset, index: Excerpt | None = None) -> list[dict[str, Any]]:
    """What IDC's index says of each series beyond its manifest: exam date, scanner, description.

    Returns:
        One dict per series, by crdc_series_uuid.
    """
    columns = ", ".join(("crdc_series_uuid", *HEADER_COLUMNS))
    found = (index or client()).sql_query(
        f"SELECT {columns} FROM index WHERE collection_id = '{ds.accession}'"
    )
    rows: list[dict[str, Any]] = found.astype(object).where(found.notna(), None).to_dict("records")
    return rows


def link_masks(series: Any) -> str | None:
    """Record in some rows of whole_collection() the image series each mask was drawn on.

    Every series of the collection must be among them. See _link_masks.
    """
    return _link_masks(client(), series, series["group"].notna())


# ----------------------------------------------------------------------
# Checking and selecting the collection's series
# ----------------------------------------------------------------------


def _check_every_series_grouped(ds: Dataset, table: Any) -> None:
    """Raise unless every series has a group, so none is left out."""
    ungrouped = table[table["group"].isna()]
    if len(ungrouped):
        new_results = sorted(ungrouped["analysis_result_id"].dropna().unique())
        raise RadgetError(
            f"{len(ungrouped)} series fit no group (new analysis results: {new_results or 'none'}; "
            f"modalities: {sorted(ungrouped['Modality'].unique())}). Read what they are, then add "
            f"them to a group of [datasets.{ds.dataset_id}] in the registry "
            "(analysis results under expert or ai)."
        )


def _check_identifiers(table: Any) -> None:
    """Check the ids and URLs that become folder names and copy sources."""
    if not table["crdc_series_uuid"].map(lambda value: bool(UUID.match(str(value)))).all():
        raise SourceError("unexpected crdc_series_uuid format")
    if not urls_match_uuids(table):
        raise SourceError(
            "series_aws_url does not match s3://<bucket>/<crdc_series_uuid>/* "
            f"with bucket in {BUCKETS} for every series"
        )
    uids = ("crdc_series_uuid", "SeriesInstanceUID")
    if any(table[column].duplicated().any() for column in uids):
        raise SourceError("duplicate series in the collection")


def _relpaths(ds: Dataset, table: Any) -> list[str]:
    analysis_groups = ds.analysis_groups
    columns = (table["group"], table["analysis_result_id"], table["crdc_series_uuid"])
    return [
        relpath(group, result_id, uuid, analysis_groups)
        for group, result_id, uuid in zip(*columns, strict=True)
    ]


def _selected_series(ds: Dataset, table: Any, *, groups: list[str], shards: int) -> Any:
    """Which series are in the groups asked for, as a column of booleans."""
    selected = table["group"].isin(groups)
    if not selected.any():
        raise RadgetError(f"groups {groups} hold no series in {ds.accession}")
    if selected.sum() < shards:
        raise RadgetError(
            f"{int(selected.sum())} series selected but {shards} shards asked for; "
            f"use at most {int(selected.sum())}"
        )
    return selected


def _link_masks(index: Any, table: Any, selected: Any) -> str | None:
    """Record for each mask the image series it was drawn on, and that series' folder.

    That series is looked for in the whole collection, even in groups that are not downloaded.

    Returns:
        The address the seg_index table comes from, or None.
    """
    if not (table.loc[selected, "Modality"] == "SEG").any():
        return None
    index.fetch_index("seg_index")  # pinned: same idc-index-data release as the main index
    url: str | None = index.indices_overview["seg_index"].get("url")
    seg = index.seg_index[["SeriesInstanceUID", "segmented_SeriesInstanceUID"]]
    if seg["SeriesInstanceUID"].duplicated().any():
        raise SourceError("seg_index has more than one row for a SEG series")
    source_of = dict(zip(seg["SeriesInstanceUID"], seg["segmented_SeriesInstanceUID"], strict=True))
    folder_of = dict(zip(table["SeriesInstanceUID"], table["relpath"], strict=True))
    is_mask = table["Modality"] == "SEG"
    sources = table.loc[is_mask, "SeriesInstanceUID"].map(source_of)
    table.loc[is_mask, "segmented_SeriesInstanceUID"] = sources
    table.loc[is_mask, "segmented_relpath"] = sources.map(folder_of)
    return url


# ----------------------------------------------------------------------
# Counting what the manifest holds
# ----------------------------------------------------------------------


def _with_whole_numbers(table: Any) -> Any:
    """A copy of the series table with counts and release numbers as int."""
    columns = ("instanceCount", "series_init_idc_version", "series_revised_idc_version")
    return table.astype(dict.fromkeys(columns, int))


def _size_counts(table: Any) -> dict[str, Any]:
    """The number of series, files and bytes, in all and by group."""
    total = int(table["bytes"].sum())
    by_group = table.groupby("group").agg(
        series=("crdc_series_uuid", "size"), files=("instanceCount", "sum"), bytes=("bytes", "sum")
    )
    by_group["size_TB"] = [round(int(size) / BYTES_PER_TB, 3) for size in by_group["bytes"]]
    folders = table["relpath"].str.rsplit("/", n=1).str[0]
    return {
        "series": len(table),
        "files": int(table["instanceCount"].sum()),
        "bytes": total,
        "size_TB": round(total / BYTES_PER_TB, 3),
        "max_series_per_folder": int(folders.value_counts().max()),
        "by_group": {
            group: {k: (float(v) if k == "size_TB" else int(v)) for k, v in counts.items()}
            for group, counts in by_group.to_dict("index").items()
        },
    }


def _analysis_result_counts(table: Any) -> dict[str, Any]:
    """The number of series and the source DOI of each analysis result."""
    from_results = table.dropna(subset=["analysis_result_id"])
    counted = from_results.groupby(["analysis_result_id", "source_DOI"]).size()
    return {
        result_id: {"series": int(count), "source_DOI": doi}
        for (result_id, doi), count in counted.items()
    }


def _mask_counts(table: Any, mask_index_url: str | None) -> dict[str, Any]:
    """The number of masks, and of those whose image series is known or selected."""
    masks = table[table["Modality"] == "SEG"]
    selected_paths = set(table["relpath"])
    return {
        "series": len(masks),
        "with_known_source_series": int(masks["segmented_SeriesInstanceUID"].notna().sum()),
        "source_series_in_this_download": int(
            masks["segmented_relpath"].isin(selected_paths).sum()
        ),
        "seg_index_url": mask_index_url,
    }


def _series_origins(table: Any) -> dict[str, Any]:
    """The source DOIs, licences and range of last-revision releases."""
    return {
        "source_DOIs": sorted(table["source_DOI"].dropna().unique().tolist()),
        "licenses": sorted(table["license_short_name"].dropna().unique().tolist()),
        "series_revised_idc_version_range": [
            int(table["series_revised_idc_version"].min()),
            int(table["series_revised_idc_version"].max()),
        ],
    }


# ----------------------------------------------------------------------
# Listings
# ----------------------------------------------------------------------


class _SeriesKind(NamedTuple):
    """The values that describe() counts series by."""

    modality: str
    region: str
    phase: str
    viable: bool


def _check_collection_id(collection_id: str) -> None:
    """Raise unless the id is safe to put into a query."""
    if not SAFE.match(collection_id):
        raise ConfigError(f"malformed IDC collection_id {collection_id!r}")


def _text_or_none(value: Any) -> str | None:
    """The value if it is text, else None (pandas marks a missing text as None or NaN)."""
    return value if isinstance(value, str) else None


def describe(collection_id: str) -> list[dict[str, Any]]:
    """A collection's series counted by modality, body region, contrast phase and usability.

    Only original series count, not analysis results. radget.discovery.series_kinds reads
    region, phase and usability from the series descriptions. tcga_brca, tcga_kirc, tcga_ov
    and tcga_blca have region rules of their own. Counts only, no identifiers.
    """
    from radget.discovery import series_kinds

    _check_collection_id(collection_id)
    index = client()
    table = index.sql_query(f"""
        SELECT Modality, SeriesDescription, BodyPartExamined, instanceCount, series_size_MB
        FROM index WHERE collection_id = '{collection_id}' AND analysis_result_id IS NULL""")
    project = series_kinds.project_of(collection_id)
    counts: dict[_SeriesKind, dict[str, int]] = {}
    for series in table.itertuples():
        description = _text_or_none(series.SeriesDescription)
        body_part = _text_or_none(series.BodyPartExamined)
        kind = _SeriesKind(
            modality=str(series.Modality),
            region=series_kinds.region(description, body_part, project),
            phase=series_kinds.phase(description),
            viable=series_kinds.viable(description, int(series.instanceCount))[0],
        )
        tally = counts.setdefault(kind, {"series": 0, "files": 0, "bytes": 0})
        tally["series"] += 1
        tally["files"] += int(series.instanceCount)
        tally["bytes"] += mb_bytes(series.series_size_MB)
    return [
        {"collection_id": collection_id, **kind._asdict(), **tally}
        for kind, tally in sorted(counts.items())
    ]


def _listing_query(collection_id: str) -> str:
    """SQL that counts a collection's series by modality and analysis result."""
    return (
        f"""
        SELECT Modality, analysis_result_id, license_short_name, source_DOI, count(*) AS series,
               sum(instanceCount) AS files, sum(series_size_MB) AS mb
        FROM index WHERE collection_id = '{collection_id}' GROUP BY ALL """
        "ORDER BY analysis_result_id NULLS FIRST,\n        Modality"
    )


def listing(collection_id: str) -> list[dict[str, Any]]:
    """A collection's series, files and bytes by modality and analysis result."""
    _check_collection_id(collection_id)
    index = client()
    table = index.sql_query(_listing_query(collection_id))
    if not len(table):
        raise RadgetError(f"IDC {index.get_idc_version()} has no collection {collection_id!r}")
    release = str(index.get_idc_version())
    return [
        {
            "collection_id": collection_id,
            "idc_release": release,
            "modality": row.Modality,
            "analysis_result_id": _text_or_none(row.analysis_result_id),
            "series": int(row.series),
            "files": int(row.files),
            "bytes": mb_bytes(row.mb),
            "licence": _text_or_none(row.license_short_name),
            "doi": row.source_DOI,
        }
        for row in table.itertuples()
    ]
