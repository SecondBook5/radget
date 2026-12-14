"""NCI Genomic Data Commons: the open-access files of a project, with the GDC's MD5 checksums.

- Endpoints (https://docs.gdc.cancer.gov/API/Users_Guide/): GET /status, POST /files and
  GET /data/{file_id}.
- Only "open" files are listed. Controlled-access data needs dbGaP authorisation and is
  out of scope, so radget only counts it.
- Files are stored as <file_id><suffix>, because some GDC file names carry case barcodes.
  The private manifest keeps the names.
- cases.csv maps each case to its samples. A case is named by its submitter_id, which is
  the imaging PatientID for TCGA and CPTAC.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from radget.cohort import manifests
from radget.cohort.layout import companion_relpath
from radget.errors import AccessRefused, RadgetError
from radget.fetching import http
from radget.registry import Companion, Dataset
from radget.sources.common import (
    FileFetcher,
    by_accession,
    case_row,
    manifest_row,
    safe_ext,
    slug,
    summary,
    unique,
)

API = "https://api.gdc.cancer.gov"
FIELDS = (
    "file_id,file_name,md5sum,file_size,data_type,data_category,access,state,cases.case_id,"
    "cases.submitter_id,cases.samples.submitter_id"
)
COLUMNS = [*manifests.COLUMNS, "accession", "data_type", "file_name"]
PAGE = 500

FETCHED = True  # radget lists and downloads this source's files
LINKS = True  # its manifests carry cases.csv, the patient-to-case table behind the link tables
PUBLIC_NAMES = False  # published file names: they carry case barcodes


# ----------------------------------------------------------------------
# The GDC's API
# ----------------------------------------------------------------------


def current_release() -> str:
    """The GDC's data release, as drNN.N."""
    version = http.get_json(f"{API}/status")["data_release_version"]
    return f"dr{version['major']}.{version['minor']}"


def _one_of(field: str, values: list[str]) -> dict[str, Any]:
    """One clause of a GDC filter: the field has one of the values."""
    return {"op": "in", "content": {"field": field, "value": values}}


def filters(comp: Companion, access: str = "open") -> dict[str, Any]:
    """The /files filter of a companion.

    Args:
        comp: gives the project, the data types and the filters on cases.
        access: the access tier, "open" or "controlled".
    """
    clauses = [
        _one_of("cases.project.project_id", [comp.accession]),
        _one_of("access", [access]),
        _one_of("data_type", list(comp.data_types)),
    ]
    clauses += [_one_of(f"cases.{k}", list(v)) for k, v in comp.filters]
    return {"op": "and", "content": clauses}


def search(flt: dict[str, Any], fields: str = FIELDS) -> list[dict[str, Any]]:
    """The files that match a filter, from every page of /files."""
    hits: list[dict[str, Any]] = []
    start = 0
    while True:
        answer = http.post_json(
            f"{API}/files",
            {"filters": flt, "fields": fields, "size": str(PAGE), "from": str(start)},
        )["data"]
        hits.extend(answer["hits"])
        start += PAGE
        if start >= int(answer["pagination"]["total"]):
            return hits


def count(flt: dict[str, Any]) -> int:
    """The number of files that match a filter."""
    answer = http.post_json(f"{API}/files", {"filters": flt, "fields": "file_id", "size": "0"})
    return int(answer["data"]["pagination"]["total"])


# ----------------------------------------------------------------------
# Manifest, fetcher and listing
# ----------------------------------------------------------------------


def selection(comps: list[Companion]) -> dict[str, list[str]]:
    """What each companion selects: its data types and its filters on cases."""
    return by_accession(
        comps,
        lambda comp: (*comp.data_types, *(f"{k}={'|'.join(v)}" for k, v in comp.filters)),
    )


def build_manifest(
    ds: Dataset, comps: list[Companion], out: Path, *, release: str, force: bool = False
) -> dict[str, Any]:
    """Write the manifest of GDC companions, with their open-access files only.

    cases.csv is written beside it. See radget.sources for the arguments.

    Raises:
        RadgetError: the GDC has no open-access files of these data types.
        AccessRefused: the GDC answered an open-access query with a file that is not open.
    """
    rows, cases, skipped = [], [], {}
    for companion in comps:
        hits = search(filters(companion))
        skipped[companion.accession] = count(filters(companion, access="controlled"))
        for hit in hits:
            rows.append(_open_file_row(companion, hit, release))
            cases.extend(_case_rows(companion, hit))
    accessions = [companion.accession for companion in comps]
    if not rows:
        raise RadgetError(
            f"the GDC has no open-access files for {accessions} with these data types"
        )
    data_types = {data_type for companion in comps for data_type in companion.data_types}
    info = summary(
        ds_id=ds.dataset_id,
        source="gdc",
        accessions=accessions,
        release=release,
        api=API,
        data_types=sorted(data_types),
        controlled_access_files_left_out=skipped,
        selection=selection(comps),
    )
    return manifests.build(
        out,
        unique(rows),
        shards=1,
        summary=info,
        columns=COLUMNS,
        force=force,
        private_tables={"cases.csv": _sorted_distinct(cases)},
    )


def _sorted_distinct(rows: list[dict[str, str]]) -> list[dict[str, str]]:
    """The rows without repeats, sorted by their values."""
    return [dict(items) for items in sorted({tuple(row.items()) for row in rows})]


def _open_file_row(companion: Companion, hit: dict[str, Any], release: str) -> dict[str, Any]:
    """The manifest row of one file. A file that is not open access is refused."""
    if hit.get("access") != "open":
        raise AccessRefused(
            f"GDC returned a {hit.get('access')} file for an open-access query; refusing"
        )
    group = slug(hit["data_type"])
    return manifest_row(
        object_id=hit["file_id"],
        relpath=companion_relpath(companion.accession, group, hit["file_id"]),
        stored_name=hit["file_id"] + safe_ext(hit["file_name"]),
        group=group,
        size=int(hit["file_size"]),
        md5=hit["md5sum"],
        url=f"{API}/data/{hit['file_id']}",
        version=release,
        licence=companion.licence,
        accession=companion.accession,
        data_type=hit["data_type"],
        file_name=hit["file_name"],
    )


def _case_rows(companion: Companion, hit: dict[str, Any]) -> list[dict[str, str]]:
    """The rows of cases.csv for one file: each of its cases with its samples."""
    rows = []
    for case in hit.get("cases", []):
        samples = (
            sample["submitter_id"]
            for sample in case.get("samples", [])
            if sample.get("submitter_id")
        )
        patient_key, case_id = case.get("submitter_id", ""), case.get("case_id", "")
        rows.append(case_row(companion.accession, patient_key, case_id, samples))
    return rows


def fetcher(release: str, opts: Any) -> FileFetcher:
    """The downloader of GDC files. Open-access files need no token."""
    return FileFetcher(release)


def listing(project_id: str) -> list[dict[str, Any]]:
    """The number of open-access files of a project for each data type.

    Raises:
        RadgetError: the project has none.
    """
    clauses = [
        _one_of("cases.project.project_id", [project_id]),
        _one_of("access", ["open"]),
    ]
    request = {"filters": {"op": "and", "content": clauses}, "facets": "data_type", "size": "0"}
    answer = http.post_json(f"{API}/files", request)["data"]
    buckets = answer["aggregations"]["data_type"]["buckets"]
    if not buckets:
        raise RadgetError(f"the GDC has no open-access files for project {project_id!r}")
    return [
        {
            "project_id": project_id,
            "data_type": bucket["key"],
            "files": int(bucket["doc_count"]),
            "access": "open",
        }
        for bucket in buckets
    ]
