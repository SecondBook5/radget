"""NCI Genomic Data Commons: open-access files of a project, with the GDC's MD5 checksums.

Endpoints (https://docs.gdc.cancer.gov/API/Users_Guide/): GET /status (data release), POST /files (search
with filters), GET /data/{file_id} (download). Only files with access "open" are listed: controlled-access
data needs dbGaP authorisation and is out of scope, so radget counts it and leaves it out.

Files are stored as <file_id><suffix> under companions/gdc/<project>/<data_type>/<uu>/<file_id>/, because
some GDC file names carry case barcodes; the private manifest keeps the original names, and cases.csv
maps each case (submitter_id, which equals the imaging PatientID for TCGA and CPTAC) to its samples.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from radget import http, manifests
from radget.errors import AccessRefused, RadgetError
from radget.layout import companion_relpath
from radget.registry import Companion, Dataset
from radget.sources.common import FileFetcher, by_accession, safe_ext, slug, summary, unique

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


def current_release() -> str:
    """The GDC data release, as drNN.N (from /status)."""
    v = http.get_json(f"{API}/status")["data_release_version"]
    return f"dr{v['major']}.{v['minor']}"


def filters(comp: Companion, access: str = "open") -> dict[str, Any]:
    """The /files filter of a companion: its project, access tier, data types and case filters."""
    content = [
        {"op": "in", "content": {"field": "cases.project.project_id", "value": [comp.accession]}},
        {"op": "in", "content": {"field": "access", "value": [access]}},
        {"op": "in", "content": {"field": "data_type", "value": list(comp.data_types)}},
    ]
    content += [{"op": "in", "content": {"field": f"cases.{k}", "value": list(v)}} for k, v in comp.filters]
    return {"op": "and", "content": content}


def search(flt: dict[str, Any], fields: str = FIELDS) -> list[dict[str, Any]]:
    """Every /files hit for a filter (all pages)."""
    hits: list[dict[str, Any]] = []
    start = 0
    while True:
        answer = http.post_json(
            f"{API}/files", {"filters": flt, "fields": fields, "size": str(PAGE), "from": str(start)}
        )["data"]
        hits.extend(answer["hits"])
        start += PAGE
        if start >= int(answer["pagination"]["total"]):
            return hits


def count(flt: dict[str, Any]) -> int:
    """Number of /files hits for a filter."""
    answer = http.post_json(f"{API}/files", {"filters": flt, "fields": "file_id", "size": "0"})
    return int(answer["data"]["pagination"]["total"])


def selection(comps: list[Companion]) -> dict[str, list[str]]:
    """What each companion selects: its data types and case filters."""
    return by_accession(comps, lambda c: (*c.data_types, *(f"{k}={'|'.join(v)}" for k, v in c.filters)))


def build_manifest(
    ds: Dataset, comps: list[Companion], out: Path, *, release: str, force: bool = False
) -> dict[str, Any]:
    """The GDC manifest of a dataset's GDC companions (open-access files only) and its cases.csv."""
    rows, cases, skipped = [], [], {}
    for comp in comps:
        hits = search(filters(comp))
        skipped[comp.accession] = count(filters(comp, access="controlled"))
        for h in hits:
            if h.get("access") != "open":
                raise AccessRefused(f"GDC returned a {h.get('access')} file for an open-access query; refusing")
            group = slug(h["data_type"])
            rows.append(
                {
                    "object_id": h["file_id"],
                    "relpath": companion_relpath(comp.accession, group, h["file_id"]),
                    "stored_name": h["file_id"] + safe_ext(h["file_name"]),
                    "group": group,
                    "files": 1,
                    "bytes": int(h["file_size"]),
                    "md5": h["md5sum"],
                    "sha256": "",
                    "url": f"{API}/data/{h['file_id']}",
                    "version": release,
                    "licence": comp.licence,
                    "accession": comp.accession,
                    "data_type": h["data_type"],
                    "file_name": h["file_name"],
                }
            )
            for c in h.get("cases", []):
                samples = sorted({s["submitter_id"] for s in c.get("samples", []) if s.get("submitter_id")})
                cases.append(
                    {
                        "accession": comp.accession,
                        "patient_key": c.get("submitter_id", ""),
                        "case_id": c.get("case_id", ""),
                        "sample_ids": ";".join(samples),
                    }
                )
    if not rows:
        raise RadgetError(f"the GDC has no open-access files for {[c.accession for c in comps]} with these data types")
    rows = unique(rows)
    cases = [dict(t) for t in sorted({tuple(c.items()) for c in cases})]
    info = summary(
        ds.dataset_id,
        "gdc",
        [c.accession for c in comps],
        release,
        API,
        data_types=sorted({t for c in comps for t in c.data_types}),
        controlled_access_files_left_out=skipped,
        selection=selection(comps),
    )
    return manifests.build(
        out, rows, shards=1, summary=info, columns=COLUMNS, force=force, private_tables={"cases.csv": cases}
    )


def fetcher(release: str, opts: Any) -> FileFetcher:
    """GDC files download from /data/{file_id} (open access needs no token)."""
    return FileFetcher(release)


def listing(project_id: str) -> list[dict[str, Any]]:
    """Open-access files of a GDC project by data type (counts only)."""
    flt = {
        "op": "and",
        "content": [
            {"op": "in", "content": {"field": "cases.project.project_id", "value": [project_id]}},
            {"op": "in", "content": {"field": "access", "value": ["open"]}},
        ],
    }
    answer = http.post_json(f"{API}/files", {"filters": flt, "facets": "data_type", "size": "0"})["data"]
    buckets = answer["aggregations"]["data_type"]["buckets"]
    if not buckets:
        raise RadgetError(f"the GDC has no open-access files for project {project_id!r}")
    return [
        {"project_id": project_id, "data_type": b["key"], "files": int(b["doc_count"]), "access": "open"}
        for b in buckets
    ]
