"""NCI Proteomic Data Commons: processed files of a PDC study, with the PDC's MD5 checksums.

Endpoint: the PDC GraphQL API (https://pdc.cancer.gov/graphql), queries as documented in the PDC public
API documentation: study (a study's id and name), filesPerStudy (files with md5sum, file_size and a signed
download URL), paginatedCasesSamplesAliquots (cases and samples of a study). Signed URLs expire, so each
file's URL is requested again at download time.

Files are stored as <file_id><suffix> under companions/pdc/<PDC study id>/<data_category>/<uu>/<file_id>/;
cases.csv maps each case (case_submitter_id, which equals the imaging PatientID for CPTAC) to its samples.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from radget import http, manifests, provenance
from radget.errors import AccessRefused, ConfigError, RadgetError, SourceError
from radget.layout import companion_relpath
from radget.registry import Companion, Dataset
from radget.sources.common import FileFetcher, by_accession, safe_ext, slug, summary, unique

API = "https://pdc.cancer.gov/graphql"
STUDY = re.compile(r"^PDC[0-9]{6}$")
COLUMNS = [*manifests.COLUMNS, "accession", "data_category", "file_name"]
PAGE = 100

FETCHED = True  # radget lists and downloads this source's files
LINKS = True  # its manifests carry cases.csv, the patient-to-case table behind the link tables
PUBLIC_NAMES = False  # published file names: they can carry case and sample ids


def current_release() -> str:
    """Manifests are named by the UTC date they were built (study versions are recorded in summary.json)."""
    return provenance.utc_date()


def query(q: str) -> dict[str, Any]:
    """Run a GraphQL query; returns its data."""
    answer = http.get_json(API, {"query": q})
    if answer.get("errors"):
        raise SourceError(f"PDC: {answer['errors'][0].get('message', 'query failed')}")
    data: dict[str, Any] = answer["data"]
    return data


def _check(study: str) -> str:
    if not STUDY.match(study):
        raise ConfigError(f"not a PDC study id: {study!r}")
    return study


def files(study: str, category: str | None = None, file_name: str | None = None) -> list[dict[str, Any]]:
    """FilesPerStudy for a study (all pages), optionally of one data category or one file name."""
    args = f'pdc_study_id: "{_check(study)}"'
    if category:
        args += f" data_category: {json.dumps(category)}"
    if file_name:
        args += f" file_name: {json.dumps(file_name)}"
    out: list[dict[str, Any]] = []
    offset = 0
    while True:
        page = query(
            f"{{ filesPerStudy ({args} offset: {offset} limit: {PAGE}) {{ pdc_study_id study_id file_id "
            "file_name file_type md5sum file_size data_category file_format signedUrl { url } } }"
        )["filesPerStudy"]
        out.extend(page)
        if len(page) < PAGE:
            return out
        offset += PAGE


def cases(study: str) -> list[dict[str, Any]]:
    """PaginatedCasesSamplesAliquots for a study (all pages)."""
    out: list[dict[str, Any]] = []
    offset = 0
    while True:
        page = query(
            f'{{ paginatedCasesSamplesAliquots(pdc_study_id: "{_check(study)}" offset: {offset} '
            f"limit: {PAGE}) {{ total casesSamplesAliquots {{ case_id case_submitter_id "
            "samples { sample_submitter_id } } } }"
        )["paginatedCasesSamplesAliquots"]
        out.extend(page["casesSamplesAliquots"])
        offset += PAGE
        if offset >= int(page["total"]):
            return out


def study(study_id: str) -> dict[str, Any]:
    """The version-specific study_id and the name of a PDC study (GraphQL query `study`)."""
    found = query(
        f'{{ study (pdc_study_id: "{_check(study_id)}") {{ study_id pdc_study_id study_name '
        "disease_type primary_site } }"
    )["study"]
    if not found:
        raise RadgetError(f"the PDC has no study {study_id}")
    return dict(found[0])


def selection(comps: list[Companion]) -> dict[str, list[str]]:
    """What each companion selects: its data categories."""
    return by_accession(comps, lambda c: c.data_categories)


def build_manifest(
    ds: Dataset, comps: list[Companion], out: Path, *, release: str, force: bool = False
) -> dict[str, Any]:
    """The PDC manifest of a dataset's PDC companions and its cases.csv."""
    rows, table, studies = [], [], {}
    for comp in comps:
        studies[comp.accession] = study(comp.accession)
        for category in comp.data_categories:
            for f in files(comp.accession, category):
                if not (f.get("signedUrl") or {}).get("url"):
                    raise AccessRefused(f"the PDC gives no open download for a file of {comp.accession}; refusing")
                group = slug(category)
                rows.append(
                    {
                        "object_id": f["file_id"],
                        "relpath": companion_relpath(comp.accession, group, f["file_id"]),
                        "stored_name": f["file_id"] + safe_ext(f["file_name"]),
                        "group": group,
                        "files": 1,
                        "bytes": int(f["file_size"]),
                        "md5": f["md5sum"],
                        "sha256": "",
                        "url": "",
                        "version": release,
                        "licence": comp.licence,
                        "accession": comp.accession,
                        "data_category": category,
                        "file_name": f["file_name"],
                    }
                )
        for c in cases(comp.accession):
            samples = sorted({s["sample_submitter_id"] for s in c.get("samples", []) if s.get("sample_submitter_id")})
            table.append(
                {
                    "accession": comp.accession,
                    "patient_key": c["case_submitter_id"],
                    "case_id": c["case_id"],
                    "sample_ids": ";".join(samples),
                }
            )
    if not rows:
        raise RadgetError(f"the PDC lists no files for {[c.accession for c in comps]} in these data categories")
    info = summary(
        ds.dataset_id,
        "pdc",
        [c.accession for c in comps],
        release,
        API,
        studies=studies,
        selection=selection(comps),
    )
    return manifests.build(
        out, unique(rows), shards=1, summary=info, columns=COLUMNS, force=force, private_tables={"cases.csv": table}
    )


def signed_url(row: dict[str, str]) -> str:
    """A fresh signed URL for one manifest row."""
    found = files(row["accession"], file_name=row["file_name"])
    hit = next((f for f in found if f["file_id"] == row["object_id"]), None)
    url = ((hit or {}).get("signedUrl") or {}).get("url")
    if not url:
        raise SourceError(f"the PDC gave no download URL for {row['object_id']}")
    return str(url)


def fetcher(release: str, opts: Any) -> FileFetcher:
    """PDC files download through signed URLs, requested afresh for each file."""
    return FileFetcher(release, resolve=signed_url)


def listing(study_id: str) -> list[dict[str, Any]]:
    """A PDC study: name, disease and its files by data category (counts and sizes)."""
    s = study(study_id)
    by_cat: dict[str, dict[str, Any]] = {}
    for f in files(study_id):
        c = by_cat.setdefault(f["data_category"], {"files": 0, "bytes": 0})
        c["files"] += 1
        c["bytes"] += int(f["file_size"] or 0)
    return [
        {"pdc_study_id": study_id, "study_name": s.get("study_name"), "data_category": k, **v}
        for k, v in sorted(by_cat.items())
    ]
