"""List what a dataset holds, object by object, and which patient each object belongs to.

IDC's datasets are read from the bundled index, every group. Only the table that links masks to
their images is downloaded, once. The others are read from their manifest, which is built when it
is missing. An object that holds many patients (an
archive, a table) belongs to none, and a cohort takes it whole.
"""

from __future__ import annotations

import re
from collections.abc import Collection
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from radget import provenance
from radget.assembly.vocabulary import DERIVED, Harmonization
from radget.cohort import manifests, pipeline
from radget.cohort.dataset_manifests import built_images_manifest, reads_manifest
from radget.cohort.layout import Paths
from radget.discovery.facts_filter import facts_of
from radget.discovery.series_kinds import phase
from radget.errors import RadgetError
from radget.output import Log
from radget.registry import Dataset
from radget.sources import idc
from radget.sources.idc_excerpt import Excerpt
from radget.sources.idc_transfers import expected_bytes

NO_PHASE = ("unknown", "other", "scout")


@dataclass
class Holdings:
    """One dataset's objects, as rows of the cohort's files table plus what selection needs."""

    dataset: Dataset
    release: str
    objects: list[dict[str, Any]]
    headers: list[dict[str, str]] = field(default_factory=list)  # DICOM headers, for the maps
    _series: Any = None  # the IDC table behind the objects
    _rows: list[dict[str, str]] = field(default_factory=list)  # or the manifest's rows
    _mask_index: str | None = None

    def write_manifest(self, out: Path, group: str, ids: Collection[str]) -> dict[str, Any]:
        """Write an ordinary manifest of some objects of one group. Returns its summary."""
        if self._series is not None:
            chosen = self._series[self._series["crdc_series_uuid"].isin(set(ids))]
            return idc.write_series(
                self.dataset,
                out,
                chosen.copy(),
                groups=[group],
                shards=1,
                idc_version=self.release,
                mask_index_url=self._mask_index,
            )
        wanted = set(ids)
        rows = [row for row in self._rows if row["object_id"] in wanted]
        return manifests.build(
            out,
            [dict(row) for row in rows],
            shards=1,
            columns=list(rows[0]),
            force=True,
            summary={
                "dataset": self.dataset.dataset_id,
                "source": self.dataset.source,
                "accession": self.dataset.accession,
                "release": self.release,
                "packages": {"radget": provenance.radget_version()},
                "repo_commit": provenance.repo_commit(),
                "created_utc": provenance.utc_now(),
            },
        )


def read(
    ds: Dataset,
    paths: Paths,
    harmonization: Harmonization,
    *,
    offline: bool,
    log: Log,
    index: Excerpt | None = None,
) -> Holdings:
    """The holdings of a dataset.

    Args:
        ds: the dataset.
        paths: its folders.
        harmonization: says which groups hold one image per patient.
        offline: build nothing that needs the network.
        log: where progress lines go.
        index: IDC's rows of the datasets at hand (default: the whole index).

    Raises:
        RadgetError: there is no manifest and none can be built.
    """
    if ds.source == "idc":
        return _from_index(ds, index, offline=offline, log=log)
    if offline and built_images_manifest(ds, paths) is None:
        raise RadgetError(f"no manifest here yet: radget manifest {ds.dataset_id}")
    return _from_manifest(ds, listed(ds, paths, log), harmonization)


def listed(ds: Dataset, paths: Paths, log: Log) -> Path:
    """The folder of the dataset's images manifest, which is built when there is none.

    Raises:
        RadgetError: it cannot be built.
    """
    manifest_dir = built_images_manifest(ds, paths)
    if manifest_dir is not None:
        return manifest_dir
    log(f"{ds.dataset_id}: no images manifest yet; building it")
    built = pipeline.build_images(
        ds, paths, groups=ds.select_groups(None), shards=None, release=None, force=False
    )
    return Path(built["manifest_dir"])


def unlisted(ds: Dataset, paths: Paths) -> str:
    """What to say of a manifest here that was built for fewer groups than the default, else ""."""
    manifest_dir = built_images_manifest(ds, paths) if reads_manifest(ds) else None
    if manifest_dir is None:
        return ""
    has = list(manifests.read_summary(manifest_dir).get("groups") or ds.group_names)
    missing = [name for name in ds.select_groups(None) if name not in has]
    if not missing:
        return ""
    every = ",".join(name for name in ds.group_names if name in {*has, *missing})
    return (
        f"the manifest here lists only {', '.join(has)}, so the cohort knows nothing of "
        f"{', '.join(missing)}: radget manifest {ds.dataset_id} --force --groups {every}"
    )


# ----------------------------------------------------------------------
# IDC
# ----------------------------------------------------------------------


def _from_index(ds: Dataset, index: Excerpt | None, *, offline: bool, log: Log) -> Holdings:
    release = str(idc.pinned_release(ds))
    series = idc.whole_collection(ds, release, index)
    mask_index = None
    has_masks = bool((series["Modality"] == "SEG").any())
    if has_masks and offline:
        log(f"{ds.dataset_id}: offline, so the image that each mask was drawn on is left empty")
    elif has_masks:
        try:
            mask_index = idc.link_masks(series)
        except Exception as e:  # idc-index raises many kinds; the masks stay, without their image
            log(f"{ds.dataset_id}: which image each mask is of is not known: {type(e).__name__}")
    headers = {row["crdc_series_uuid"]: row for row in idc.headers(ds, index)}
    made = _made_by_group(ds)
    objects = [
        _series_object(ds, row, headers[row["crdc_series_uuid"]], made)
        for row in series.astype(object).where(series.notna(), None).to_dict("records")
    ]
    return Holdings(
        dataset=ds,
        release=release,
        objects=objects,
        headers=[
            {"PatientID": o["patient_id"], **_headers_of(headers[o["object_id"]])} for o in objects
        ],
        _series=series,
        _mask_index=mask_index,
    )


def _headers_of(row: dict[str, Any]) -> dict[str, str]:
    """The header values that the harmonization maps read, as text."""
    return {name: str(row[name] or "") for name in ("PatientSex", "PatientAge")}


def _series_object(
    ds: Dataset, row: dict[str, Any], header: dict[str, Any], made: dict[str, str]
) -> dict[str, Any]:
    modality = str(row["Modality"])
    found = phase(header["SeriesDescription"]) if modality in ("CT", "MR") else ""
    return {
        "object_id": row["crdc_series_uuid"],
        "source": ds.source,
        "group_name": row["group"],
        "relpath": row["relpath"],
        "files": int(row["instanceCount"]),
        "bytes": expected_bytes(row),
        "checksum": "",
        "patient_id": row["PatientID"],
        "study_id": row["StudyInstanceUID"],
        "series_id": row["SeriesInstanceUID"],
        "modality": modality,
        "study_date": str(header["StudyDate"] or ""),
        "description": header["SeriesDescription"] or "",
        "manufacturer": header["Manufacturer"] or "",
        "scanner": header["ManufacturerModelName"] or "",
        "contrast_phase": "" if found in NO_PHASE else found,
        "analysis_result": row["analysis_result_id"] or "",
        "annotates": row.get("segmented_SeriesInstanceUID") or "",
        "made": made.get(row["group"], "unstated"),
        "kind": DERIVED.get(modality, "image"),
        "licence": row["license_short_name"] or "",
    }


def _made_by_group(ds: Dataset) -> dict[str, str]:
    """How the annotations of each group were made, where the entry says one way for the group.

    The registry files analysis results made by software under a group named ai.
    """
    ways: dict[str, set[str]] = {}
    for annotation in facts_of(ds).annotations:
        if annotation.group:
            ways.setdefault(annotation.group, set()).add(annotation.made)
    made = {
        group: next(iter(found)) if len(found) == 1 else "mixed" for group, found in ways.items()
    }
    return {"ai": "automatic", **made}


# ----------------------------------------------------------------------
# Every other source
# ----------------------------------------------------------------------


def _from_manifest(ds: Dataset, manifest_dir: Path, harmonization: Harmonization) -> Holdings:
    summary = manifests.read_summary(manifest_dir)
    rows = list(manifests.rows(manifest_dir, summary))
    annotated = {a.group: a.kind for a in facts_of(ds).annotations if a.group}
    made = _made_by_group(ds)
    patients = re.compile(ds.subjects.patient) if ds.subjects else None
    exams = re.compile(ds.subjects.exam) if ds.subjects and ds.subjects.exam else None
    objects = []
    for row in rows:
        path = row.get("path") or row.get("file_name") or ""
        patient = row.get("PatientID") or _found(patients, path)
        modality = row.get("Modality") or harmonization.modality_of(ds.dataset_id, row["group"])
        kind = DERIVED.get(modality) or ("image" if modality else annotated.get(row["group"], ""))
        objects.append(
            {
                "object_id": row["object_id"],
                "source": ds.source,
                "group_name": row["group"],
                "relpath": row["relpath"],
                "files": int(row["files"]),
                "bytes": int(row["bytes"] or 0),
                "checksum": manifests.published_checksum(row),
                "patient_id": patient,
                "study_id": row.get("StudyInstanceUID") or _found(exams, path),
                "series_id": row.get("SeriesInstanceUID") or row["object_id"],
                "modality": modality,
                "study_date": "",
                "description": "",
                "manufacturer": "",
                "scanner": "",
                "contrast_phase": "",
                "analysis_result": "",
                "annotates": "",
                "made": made.get(row["group"], "unstated"),
                "kind": kind,
                "licence": row.get("licence", ""),
            }
        )
    return Holdings(dataset=ds, release=manifests.release_of(summary), objects=objects, _rows=rows)


def _found(pattern: re.Pattern[str] | None, text: str) -> str:
    fits = pattern.search(text) if pattern else None
    return fits.group(1) if fits else ""
