"""NCI Proteomic Data Commons: the processed files of a study, with the PDC's MD5 checksums.

- Queries go to the GraphQL API (https://pdc.cancer.gov/graphql): study, filesPerStudy and
  paginatedCasesSamplesAliquots.
- Download URLs are signed and expire, so each file's URL is asked for again at download.
- Files are stored as <file_id><suffix>.
- cases.csv maps each case to its samples. A case is named by its case_submitter_id,
  which is the imaging PatientID for CPTAC.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from radget import provenance
from radget.cohort import manifests
from radget.cohort.layout import companion_relpath
from radget.errors import AccessRefused, ConfigError, RadgetError, SourceError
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

API = "https://pdc.cancer.gov/graphql"
STUDY = re.compile(r"^PDC[0-9]{6}$")
COLUMNS = [*manifests.COLUMNS, "accession", "data_category", "file_name"]
PAGE = 100
# What a filesPerStudy query asks of each file.
FILE_FIELDS = (
    "pdc_study_id study_id file_id file_name file_type md5sum file_size data_category file_format "
    "signedUrl { url }"
)

FETCHED = True  # radget lists and downloads this source's files
LINKS = True  # its manifests carry cases.csv, the patient-to-case table behind the link tables
PUBLIC_NAMES = False  # published file names: they can carry case and sample ids


# ----------------------------------------------------------------------
# The PDC's API
# ----------------------------------------------------------------------


def current_release() -> str:
    """Today's UTC date, which names a manifest. Study versions are in summary.json."""
    return provenance.utc_date()


def query(q: str) -> dict[str, Any]:
    """Run a GraphQL query and return its data."""
    answer = http.get_json(API, {"query": q})
    if answer.get("errors"):
        raise SourceError(f"PDC: {answer['errors'][0].get('message', 'query failed')}")
    data: dict[str, Any] = answer["data"]
    return data


def _checked(study_id: str) -> str:
    """The study id, after checking its form, so that only such an id goes into a query."""
    if not STUDY.match(study_id):
        raise ConfigError(f"not a PDC study id: {study_id!r}")
    return study_id


def files(
    study: str, category: str | None = None, file_name: str | None = None
) -> list[dict[str, Any]]:
    """The files of a study, from every page of filesPerStudy.

    Args:
        study: the PDC study id: PDC and six digits.
        category: only the files of this data category.
        file_name: only the files of this name.
    """
    arguments = f'pdc_study_id: "{_checked(study)}"'
    if category:
        arguments += f" data_category: {json.dumps(category)}"
    if file_name:
        arguments += f" file_name: {json.dumps(file_name)}"
    found: list[dict[str, Any]] = []
    offset = 0
    while True:
        page = query(
            f"{{ filesPerStudy ({arguments} offset: {offset} limit: {PAGE}) {{ {FILE_FIELDS} }} }}"
        )["filesPerStudy"]
        found.extend(page)
        if len(page) < PAGE:
            return found
        offset += PAGE


def cases(study: str) -> list[dict[str, Any]]:
    """The cases of a study with their samples, from every page of the query."""
    found: list[dict[str, Any]] = []
    offset = 0
    while True:
        page = query(
            f'{{ paginatedCasesSamplesAliquots(pdc_study_id: "{_checked(study)}" offset: {offset} '
            f"limit: {PAGE}) {{ total casesSamplesAliquots {{ case_id case_submitter_id "
            "samples { sample_submitter_id } } } }"
        )["paginatedCasesSamplesAliquots"]
        found.extend(page["casesSamplesAliquots"])
        offset += PAGE
        if offset >= int(page["total"]):
            return found


def study(study_id: str) -> dict[str, Any]:
    """The record of a PDC study: its name, and the study_id of its version.

    Raises:
        RadgetError: the PDC has no such study.
    """
    found = query(
        f'{{ study (pdc_study_id: "{_checked(study_id)}") {{ study_id pdc_study_id study_name '
        "disease_type primary_site } }"
    )["study"]
    if not found:
        raise RadgetError(f"the PDC has no study {study_id}")
    return dict(found[0])


# ----------------------------------------------------------------------
# Manifest, fetcher and listing
# ----------------------------------------------------------------------


def selection(comps: list[Companion]) -> dict[str, list[str]]:
    """What each companion selects: its data categories."""
    return by_accession(comps, lambda comp: comp.data_categories)


def build_manifest(
    ds: Dataset, comps: list[Companion], out: Path, *, release: str, force: bool = False
) -> dict[str, Any]:
    """Write the manifest of PDC companions.

    cases.csv is written beside it. See radget.sources for the arguments.

    Raises:
        RadgetError: the PDC has no such study, or lists no files in the data categories.
        AccessRefused: the PDC gives no open download for a file.
    """
    rows, studies = [], {}
    case_rows: list[dict[str, str]] = []
    for companion in comps:
        studies[companion.accession] = study(companion.accession)
        for category in companion.data_categories:
            for record in files(companion.accession, category):
                row = _file_row(companion, category=category, record=record, release=release)
                rows.append(row)
        case_rows.extend(_study_case_row(companion, case) for case in cases(companion.accession))
    accessions = [companion.accession for companion in comps]
    if not rows:
        raise RadgetError(f"the PDC lists no files for {accessions} in these data categories")
    info = summary(
        ds_id=ds.dataset_id,
        source="pdc",
        accessions=accessions,
        release=release,
        api=API,
        studies=studies,
        selection=selection(comps),
    )
    return manifests.build(
        out,
        unique(rows),
        shards=1,
        summary=info,
        columns=COLUMNS,
        force=force,
        private_tables={"cases.csv": case_rows},
    )


def _download_url(record: dict[str, Any]) -> str | None:
    """The signed URL of a file record, or None when the PDC gives none."""
    url: str | None = (record.get("signedUrl") or {}).get("url")
    return url


def _file_row(
    companion: Companion, *, category: str, record: dict[str, Any], release: str
) -> dict[str, Any]:
    """The manifest row of one file. A file without a download URL is refused."""
    if not _download_url(record):
        raise AccessRefused(
            f"the PDC gives no open download for a file of {companion.accession}; refusing"
        )
    group = slug(category)
    return manifest_row(
        object_id=record["file_id"],
        relpath=companion_relpath(companion.accession, group, record["file_id"]),
        stored_name=record["file_id"] + safe_ext(record["file_name"]),
        group=group,
        size=int(record["file_size"]),
        md5=record["md5sum"],
        version=release,
        licence=companion.licence,
        accession=companion.accession,
        data_category=category,
        file_name=record["file_name"],
    )


def _study_case_row(companion: Companion, case: dict[str, Any]) -> dict[str, str]:
    """The row of cases.csv for one case and its samples."""
    samples = (
        sample["sample_submitter_id"]
        for sample in case.get("samples", [])
        if sample.get("sample_submitter_id")
    )
    return case_row(companion.accession, case["case_submitter_id"], case["case_id"], samples)


def signed_url(row: dict[str, str]) -> str:
    """A fresh signed URL for the file of a manifest row."""
    found = files(row["accession"], file_name=row["file_name"])
    record = next((entry for entry in found if entry["file_id"] == row["object_id"]), None)
    url = _download_url(record or {})
    if not url:
        raise SourceError(f"the PDC gave no download URL for {row['object_id']}")
    return str(url)


def fetcher(release: str, opts: Any) -> FileFetcher:
    """The downloader of PDC files, which asks for a fresh signed URL for each one."""
    return FileFetcher(release, resolve=signed_url)


def listing(study_id: str) -> list[dict[str, Any]]:
    """A study's name and, for each data category, its number of files and bytes."""
    found_study = study(study_id)
    by_category: dict[str, dict[str, Any]] = {}
    for record in files(study_id):
        tally = by_category.setdefault(record["data_category"], {"files": 0, "bytes": 0})
        tally["files"] += 1
        tally["bytes"] += int(record["file_size"] or 0)
    name = found_study.get("study_name")
    return [
        {"pdc_study_id": study_id, "study_name": name, "data_category": k, **v}
        for k, v in sorted(by_category.items())
    ]
