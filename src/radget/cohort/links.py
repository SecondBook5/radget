"""Link tables: each imaging PatientID next to its molecular case and sample identifiers.

links/<source>_<accession>.csv lists the union of the imaging patients and one accession's
molecular cases, with in_imaging and in_companion flags. The tables hold identifiers, so they are
written mode 600 in a mode 700 folder. Reports carry only the counts.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from radget import provenance
from radget.cohort import manifests
from radget.cohort.layout import Paths
from radget.errors import RadgetError
from radget.registry import Companion, Dataset


def imaging_patients(mdir: Path) -> set[str]:
    """The PatientIDs of an imaging manifest."""
    summary = manifests.read_summary(mdir)
    return {row["PatientID"] for row in manifests.rows(mdir, summary) if row.get("PatientID")}


def companion_cases(mdir: Path, accession: str) -> dict[str, dict[str, str]]:
    """{patient_key: {case_id, sample_ids}} of one accession, from the manifest's cases.csv."""
    path = mdir / "cases.csv"
    if not path.exists():
        raise RadgetError(f"{mdir} has no cases.csv; rebuild the companion manifest")
    cases: dict[str, dict[str, str]] = {}
    for row in manifests.read_csv(path):
        if row["accession"] == accession and row["patient_key"]:
            entry = cases.setdefault(
                row["patient_key"], {"case_id": row["case_id"], "sample_ids": ""}
            )
            listed = entry["sample_ids"].split(";") + row["sample_ids"].split(";")
            samples = {sample for sample in listed if sample}
            entry["sample_ids"] = ";".join(sorted(samples))
    return cases


def table(
    patients: set[str], cases: dict[str, dict[str, str]]
) -> tuple[list[dict[str, Any]], dict[str, int]]:
    """The rows of a link table, and their counts."""
    rows = []
    for key in sorted(patients | set(cases)):
        case = cases.get(key, {})
        rows.append(
            {
                "patient_id": key,
                "in_imaging": int(key in patients),
                "in_companion": int(key in cases),
                "molecular_case_id": case.get("case_id", ""),
                "molecular_sample_ids": case.get("sample_ids", ""),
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
    ds: Dataset,
    paths: Paths,
    images_mdir: Path,
    companion_mdirs: dict[str, Path],
    write: bool = False,
) -> dict[str, dict[str, Any]]:
    """Link counts for every companion with a manifest. With write, also rewrite the link tables.

    Args:
        ds: the dataset.
        paths: its folders.
        images_mdir: the images manifest.
        companion_mdirs: the manifests with a cases.csv, by source (link_counts_for picks them).
        write: write the tables.

    Returns:
        For each "<source>:<accession>": the counts, "table" (its path) and "table_matches" (whether
        the table on disk has these rows).
    """
    patients = imaging_patients(images_mdir)
    report: dict[str, dict[str, Any]] = {}
    for companion in ds.companions:
        manifest_dir = companion_mdirs.get(companion.source)
        if manifest_dir is None:
            continue
        rows, counts = table(patients, companion_cases(manifest_dir, companion.accession))
        path = paths.link_table(companion.source, companion.accession)
        if write:
            provenance.private_dir(path.parent)
            manifests.write_csv(path, rows, private=True)
        report[f"{companion.source}:{companion.accession}"] = {
            **counts,
            "table": str(path),
            "table_matches": _on_disk(path, rows),
        }
    return report


def _on_disk(path: Path, rows: list[dict[str, Any]]) -> bool:
    """Whether the table on disk has exactly these rows."""
    if not path.exists():
        return False
    written = [{k: str(v) for k, v in row.items()} for row in rows]
    return manifests.read_csv(path) == written


def link_key(comp: Companion, value: str) -> str:
    """The imaging PatientID in a field of a molecular record (GEO), by the companion's pattern.

    Returns "" when the pattern does not match.
    """
    if not comp.link_pattern:
        return value.strip()
    found = re.search(comp.link_pattern, value)
    return found.group(1) if found else ""
