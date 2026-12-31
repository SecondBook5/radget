"""The Cancer Imaging Archive: series manifests and downloads through the NBIA REST API (v1).

- Endpoints (TCIA's "NBIA Search REST API Guide"): getSeries, getImage (one series as a ZIP),
  getSeriesMetaData and getPatientStudy. Public data needs no login.
- A series folder is named uuid5(NAMESPACE_OID, SeriesInstanceUID), so no identifier appears in
  a path.
- A series is done when the ZIP's DICOM files match TCIA's image count and byte total exactly.
- tcia_series handles one series on disk. tcia_nlst fetches what IDC lacks of NLST.
"""

from __future__ import annotations

import zipfile
from pathlib import Path
from typing import Any

from radget.cohort import manifests
from radget.cohort.layout import object_relpath
from radget.errors import RadgetError, SourceError
from radget.fetching import http
from radget.fetching.placement import Placed, TransferFailed
from radget.registry import Dataset
from radget.sources.common import ObjectFetcher, capped_shards, image_summary, manifest_row
from radget.sources.tcia_series import extract_series, object_id

BASE = "https://services.cancerimagingarchive.net/nbia-api/services/v1"
COLUMNS = [
    *manifests.COLUMNS,
    "Modality",
    "BodyPartExamined",
    "PatientID",
    "StudyInstanceUID",
    "SeriesInstanceUID",
]
PUBLIC_NAMES = False  # published file names: those in a series' ZIP can carry DICOM UIDs


# ----------------------------------------------------------------------
# Series and manifests
# ----------------------------------------------------------------------


def series(collection: str, base: str = BASE) -> list[dict[str, Any]]:
    """TCIA's getSeries records of a collection. They hold identifiers: keep them private."""
    found = http.get_json(f"{base}/getSeries", {"Collection": collection})
    if not isinstance(found, list):
        raise SourceError(f"TCIA getSeries returned {type(found).__name__}, expected a list")
    return found


def exam_days(collection: str, base: str = BASE) -> list[dict[str, str]]:
    """The exams of a collection with their days from an event, where TCIA publishes them.

    It is the DICOM Longitudinal Temporal Offset from Event: below 0 when the exam came first.
    The records hold identifiers: keep them private.

    Raises:
        SourceError: TCIA answers with no exam that has its days.
    """
    found = http.get_json(f"{base}/getPatientStudy", {"Collection": collection})
    if not isinstance(found, list):
        raise SourceError(f"TCIA getPatientStudy returned {type(found).__name__}, expected a list")
    rows = [
        {
            "study_id": str(exam["StudyInstanceUID"]),
            "event": str(exam.get("LongitudinalTemporalEventType") or ""),
            "days": str(exam["LongitudinalTemporalOffsetFromEvent"]),
        }
        for exam in found
        if exam.get("LongitudinalTemporalOffsetFromEvent") not in (None, "")
    ]
    if not rows:
        raise SourceError(f"TCIA publishes no days for the exams of {collection}")
    return sorted(rows, key=lambda row: row["study_id"])


def no_series(collection: str) -> str:
    """The message for a name with no public series: restricted, or a page of files."""
    return (
        f"TCIA has no public series in collection {collection!r}; for the files of its TCIA page: "
        f'radget tcia "{collection}" --files'
    )


def public_series(collection: str) -> list[dict[str, Any]]:
    """The series records of a collection that has some. Keep them private."""
    found = series(collection)
    if not found:
        raise RadgetError(no_series(collection))
    return found


def listing(collection: str) -> list[dict[str, Any]]:
    """What TCIA holds for a collection, by modality. Counts only, no identifiers."""
    return counts(collection, public_series(collection))


def counts(collection: str, rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The series records of a collection, counted by modality. No identifiers."""
    by_modality: dict[str, dict[str, Any]] = {}
    for record in rows:
        tally = by_modality.setdefault(
            str(record.get("Modality")),
            {
                "collection": collection,
                "modality": record.get("Modality"),
                "series": 0,
                "files": 0,
                "bytes": 0,
                "licences": set(),
            },
        )
        tally["series"] += 1
        tally["files"] += int(record.get("ImageCount") or 0)
        tally["bytes"] += int(record.get("FileSize") or 0)
        if record.get("LicenseName"):
            tally["licences"].add(record["LicenseName"])
    return [
        {**tally, "licences": sorted(tally["licences"])} for _, tally in sorted(by_modality.items())
    ]


def pinned_release(ds: Dataset) -> str | None:
    """None: TCIA has no numbered releases, so the build date names a manifest."""
    return None


def build_manifest(
    ds: Dataset, out: Path, *, groups: list[str], shards: int, release: str, force: bool = False
) -> dict[str, Any]:
    """Write the manifest of a TCIA collection, one row per series of the groups asked for.

    Every series of the collection must fit one of the dataset's modality groups. See
    radget.sources for the arguments.

    Raises:
        RadgetError: TCIA has no public series, or a modality fits no group.
    """
    found = public_series(ds.accession)
    group_of_modality = {
        modality: group.name for group in ds.groups for modality in group.modalities
    }
    unfit = sorted({str(record.get("Modality")) for record in found} - set(group_of_modality))
    if unfit:
        raise RadgetError(
            f"series of modalities {unfit} fit no group of [datasets.{ds.dataset_id}]; "
            "add them to a group"
        )
    filed = [(record, group_of_modality[str(record["Modality"])]) for record in found]
    rows = [_series_row(record, group) for record, group in filed if group in groups]
    summary = image_summary(ds, "tcia", release, groups=groups, api=BASE)
    return manifests.build(
        out,
        rows,
        shards=capped_shards(shards, rows),
        summary=summary,
        columns=COLUMNS,
        force=force,
    )


def _series_row(record: dict[str, Any], group: str) -> dict[str, Any]:
    """The manifest row of one getSeries record."""
    series_id = object_id(record["SeriesInstanceUID"])
    return manifest_row(
        object_id=series_id,
        relpath=object_relpath(group, series_id),
        stored_name="",
        group=group,
        files=int(record["ImageCount"]),
        size=int(record["FileSize"]),
        url=f"{BASE}/getImage?SeriesInstanceUID={record['SeriesInstanceUID']}",
        version="",
        licence=record.get("LicenseName", ""),
        Modality=record["Modality"],
        BodyPartExamined=record.get("BodyPartExamined", ""),
        PatientID=record.get("PatientID", ""),
        StudyInstanceUID=record.get("StudyInstanceUID", ""),
        SeriesInstanceUID=record["SeriesInstanceUID"],
    )


# ----------------------------------------------------------------------
# Transfers
# ----------------------------------------------------------------------


class Fetcher(ObjectFetcher):
    """Downloads one series ZIP with getImage, unpacks it and checks count and bytes."""

    def fetch(self, row: dict[str, str], part: Path) -> Placed:
        """Download, check and unpack the series into part."""
        zpath = part / "series.zip"
        try:
            http.download(row["url"], zpath, retries=1)
        except (SourceError, OSError) as e:
            raise TransferFailed.of(e) from e
        try:
            files, size = extract_series(zpath, part, int(row["files"]), int(row["bytes"]))
        except zipfile.BadZipFile as e:
            raise TransferFailed("not a ZIP file") from e
        except (OSError, RuntimeError) as e:  # the text of either can name a member
            why = (isinstance(e, OSError) and e.strerror) or type(e).__name__
            raise TransferFailed(f"the series ZIP could not be unpacked ({why})") from e
        finally:
            zpath.unlink(missing_ok=True)
        return Placed(files, size)

    def ledger_row(
        self, row: dict[str, str], placed: Placed, now: str, job: str
    ) -> tuple[str, ...]:
        """The ledger line of a series. Its sha256 is empty: bytes are checked."""
        return (row["object_id"], self.release, str(placed.files), str(placed.bytes), now, job, "")


def fetcher(release: str, opts: Any) -> Fetcher:
    """The downloader of a manifest of this release."""
    return Fetcher(release)
