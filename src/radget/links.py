"""Link tables: each imaging PatientID next to its molecular case and sample identifiers.

For every companion accession, links/<source>_<accession>.csv lists the union of imaging patients and
molecular cases with in_imaging / in_companion flags. The tables hold identifiers, so they are written
mode 600 in a mode 700 folder; reports carry only the counts.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from radget import manifests, provenance
from radget.errors import RadgetError
from radget.layout import Paths
from radget.registry import Companion, Dataset


def imaging_patients(mdir: Path) -> set[str]:
    """PatientIDs in an imaging manifest."""
    summary = manifests.read_summary(mdir)
    return {r["PatientID"] for r in manifests.rows(mdir, summary) if r.get("PatientID")}


def companion_cases(mdir: Path, accession: str) -> dict[str, dict[str, str]]:
    """patient_key -> {case_id, sample_ids} for one accession, from the companion manifest's cases.csv."""
    path = mdir / "cases.csv"
    if not path.exists():
        raise RadgetError(f"{mdir} has no cases.csv; rebuild the companion manifest")
    out: dict[str, dict[str, str]] = {}
    for r in manifests.read_csv(path):
        if r["accession"] == accession and r["patient_key"]:
            entry = out.setdefault(r["patient_key"], {"case_id": r["case_id"], "sample_ids": ""})
            samples = {s for s in (entry["sample_ids"].split(";") + r["sample_ids"].split(";")) if s}
            entry["sample_ids"] = ";".join(sorted(samples))
    return out


def table(patients: set[str], cases: dict[str, dict[str, str]]) -> tuple[list[dict[str, Any]], dict[str, int]]:
    """Link rows and their counts (matched, imaging_only, companion_only)."""
    rows = []
    for key in sorted(patients | set(cases)):
        c = cases.get(key, {})
        rows.append(
            {
                "patient_id": key,
                "in_imaging": int(key in patients),
                "in_companion": int(key in cases),
                "molecular_case_id": c.get("case_id", ""),
                "molecular_sample_ids": c.get("sample_ids", ""),
            }
        )
    counts = {
        "imaging_patients": len(patients),
        "companion_cases": len(cases),
        "matched": len(patients & set(cases)),
        "imaging_only": len(patients - set(cases)),
        "companion_only": len(set(cases) - patients),
    }
    return rows, counts


def counts_for(
    ds: Dataset, paths: Paths, images_mdir: Path, companion_mdirs: dict[str, Path], write: bool = False
) -> dict[str, dict[str, Any]]:
    """Link counts for every companion with a manifest; with write, also (re)write the link tables.

    companion_mdirs holds the manifests of sources that carry cases.csv (pipeline.link_counts_for picks them).

    Returns:
        {"<source>:<accession>": counts}, plus "table" (its path) and "table_matches" (whether the table
        on disk has the same rows).
    """
    patients = imaging_patients(images_mdir)
    out: dict[str, dict[str, Any]] = {}
    for comp in ds.companions:
        mdir = companion_mdirs.get(comp.source)
        if mdir is None:
            continue
        rows, counts = table(patients, companion_cases(mdir, comp.accession))
        path = paths.link_table(comp.source, comp.accession)
        if write:
            provenance.private_dir(path.parent)
            manifests.write_csv(path, rows, private=True)
        on_disk = manifests.read_csv(path) if path.exists() else None
        same = on_disk is not None and [dict(r) for r in on_disk] == [{k: str(v) for k, v in r.items()} for r in rows]
        out[f"{comp.source}:{comp.accession}"] = {**counts, "table": str(path), "table_matches": same}
    return out


def link_key(comp: Companion, value: str) -> str:
    """The imaging PatientID carried by a molecular record field (GEO), using the companion's pattern."""
    if not comp.link_pattern:
        return value.strip()
    import re

    m = re.search(comp.link_pattern, value)
    return m.group(1) if m else ""
