"""The NLST pieces that TCIA has and IDC does not (`radget download nlst --extras`).

They are a few small files, pinned in data/nlst_tcia_files.tsv, and the CT series on TCIA's list
that the pinned IDC release lacks. NLST's NBIA server has a base URL of its own.
"""

from __future__ import annotations

import csv
import os
import shutil
import sys
import zipfile
from pathlib import Path
from typing import Any, NamedTuple

from radget import provenance
from radget.cohort import manifests
from radget.fetching import http
from radget.fetching.placement import TransferFailed
from radget.hashing import make_read_only, sha256
from radget.sources.tcia_series import extract_series, object_id

NLST_BASE = "https://nlst.cancerimagingarchive.net/nbia-api/services/v1"
DATA = Path(__file__).resolve().parents[1] / "data"


# ----------------------------------------------------------------------
# The pinned small files
# ----------------------------------------------------------------------


def tcia_manifest_uids(path: Path) -> list[str]:
    """The SeriesInstanceUIDs listed in a .tcia manifest file."""
    text = Path(path).read_text(encoding="utf-8")
    if "ListOfSeriesToDownload=" not in text:
        raise ValueError(f"{path} is not a TCIA manifest")
    listed = text.split("ListOfSeriesToDownload=", 1)[1].split()
    return [uid.strip() for uid in listed if uid.strip()]


def read_pins(path: Path) -> list[dict[str, str]]:
    """The rows of the table of pinned files: name, bytes, sha256, url and note."""
    with open(path, encoding="utf-8") as fh:
        return list(
            csv.DictReader((line for line in fh if not line.startswith("#")), delimiter="\t")
        )


class _ProvenanceRow(NamedTuple):
    """One line of PROVENANCE.tsv."""

    kind: str  # "file" or "series"
    name: str
    source_url: str
    sha256_or_count: str
    bytes: str
    fetched_utc: str


def get_files(
    pins: list[dict[str, str]], files_dir: Path, provenance_rows: list[tuple[str, ...]], log: Any
) -> list[str]:
    """Fetch the pinned files that are not there yet.

    A file that differs from its pin is kept as <name>.unexpected and reported.

    Args:
        pins: the rows of read_pins.
        files_dir: the folder for the files.
        provenance_rows: a row is added for each file fetched.
        log: called with each progress line.

    Returns:
        One message for each file that differs.
    """
    failures = []
    files_dir.mkdir(parents=True, exist_ok=True)
    for pin in pins:
        target = files_dir / pin["name"]
        if target.exists() and sha256(target) == pin["sha256"]:
            log(f"ok (already have)  {pin['name']}")
            continue
        got = http.download(pin["url"], target)
        if got.sha256 != pin["sha256"] or got.bytes != int(pin["bytes"]):
            bad = target.with_name(target.name + ".unexpected")
            os.replace(target, bad)
            failures.append(
                f"{pin['name']}: TCIA file changed (sha256 {got.sha256[:12]}..., {got.bytes} B; "
                f"pinned {pin['sha256'][:12]}..., {pin['bytes']} B). "
                "Review it, then update the pin."
            )
            continue
        row = _ProvenanceRow(
            kind="file",
            name=pin["name"],
            source_url=pin["url"],
            sha256_or_count=got.sha256,
            bytes=str(got.bytes),
            fetched_utc=provenance.utc_now(),
        )
        provenance_rows.append(row)
        log(f"ok (downloaded)    {pin['name']}")
    return failures


# ----------------------------------------------------------------------
# The series that IDC lacks
# ----------------------------------------------------------------------


def get_missing_series(
    files_dir: Path, dest: Path, expect_idc: str, provenance_rows: list[tuple[str, ...]], log: Any
) -> list[str]:
    """Download the NLST CT series that TCIA has and the pinned IDC release does not.

    Args:
        files_dir: the folder of the pinned files, which holds TCIA's list of CT series.
        dest: the folder that takes dicom/ct_tcia/ and tcia/tcia_only_series.csv.
        expect_idc: the IDC release that must be installed.
        provenance_rows: a row is added for each series fetched.
        log: called with each progress line.

    Returns:
        One message for each series that could not be fetched.
    """
    rows, failures = [], []
    for uid in _series_missing_from_idc(files_dir, expect_idc, log):
        row = _nlst_series_row(uid)
        rows.append(row)
        relpath = row["relpath"]
        if (dest / relpath).is_dir():
            log(f"ok (already have)  {relpath}")
            continue
        try:
            _place_nlst_series(uid, dest, row)
        except TransferFailed as e:
            failures.append(f"{relpath}: {e}")
            continue
        fetched = _ProvenanceRow(
            kind="series",
            name=row["id"],
            source_url=f"{NLST_BASE}/getImage",
            sha256_or_count=f"files={row['images']}",
            bytes=str(row["bytes"]),
            fetched_utc=provenance.utc_now(),
        )
        provenance_rows.append(fetched)
        log(f"ok (downloaded)    {relpath}  {row['images']} files, {row['bytes'] / 1e6:.1f} MB")
    mapping = dest / "tcia" / "tcia_only_series.csv"
    manifests.write_csv(mapping, rows, private=True)
    return failures


def _series_missing_from_idc(files_dir: Path, expect_idc: str, log: Any) -> list[str]:
    """The series on TCIA's NLST CT list that IDC's index lacks, sorted."""
    from radget.sources.idc import check_release
    from radget.sources.idc_tables import client

    index_client = client()
    check_release(index_client, expect_idc)
    index = index_client.index
    idc_uids = set(
        index.loc[
            (index.collection_id == "nlst")
            & (index.Modality == "CT")
            & index.analysis_result_id.isna(),
            "SeriesInstanceUID",
        ]
    )
    tcia_uids = tcia_manifest_uids(files_dir / "manifest-NLST_allCT.tcia")
    missing = sorted(set(tcia_uids) - idc_uids)
    log(
        f"TCIA CT series {len(tcia_uids)}, IDC {expect_idc} CT series {len(idc_uids)}: "
        f"{len(missing)} only in TCIA, {len(idc_uids - set(tcia_uids))} only in IDC"
    )
    return missing


def _nlst_series_row(uid: str) -> dict[str, Any]:
    """The private mapping row of one NLST series, from getSeriesMetaData."""
    metadata = http.get_json(f"{NLST_BASE}/getSeriesMetaData", {"SeriesInstanceUID": uid})[0]
    series_id = object_id(uid)
    images, size = int(metadata["Number of Images"]), int(metadata["File Size"])
    return {
        "id": series_id,
        "relpath": f"dicom/ct_tcia/{series_id[:2]}/{series_id}",
        "SeriesInstanceUID": uid,
        "StudyInstanceUID": metadata["Study UID"],
        "PatientID": metadata["Subject ID"],
        "Modality": metadata["Modality"],
        "images": images,
        "bytes": size,
        "SeriesDescription": metadata.get("Series Description", ""),
        "license": metadata.get("License Name", ""),
    }


def _place_nlst_series(uid: str, dest: Path, row: dict[str, Any]) -> None:
    """Download and check one series, then put it in place, read-only.

    It is built in a .partial folder and renamed when complete.

    Raises:
        TransferFailed: the ZIP does not hold what getSeriesMetaData states. Nothing is left
            behind.
    """
    final = dest / row["relpath"]
    part = final.with_name(final.name + ".partial")
    shutil.rmtree(part, ignore_errors=True)
    part.mkdir(parents=True)
    zpath = part / "series.zip"
    url = f"{NLST_BASE}/getImage?SeriesInstanceUID={uid}"
    http.download(url, zpath)
    try:
        extract_series(zpath, part, row["images"], row["bytes"])
        _keep_tcia_licence(zpath, dest / "tcia" / "LICENSE_TCIA.txt")
    except TransferFailed:
        shutil.rmtree(part, ignore_errors=True)
        raise
    zpath.unlink()
    os.rename(part, final)
    make_read_only(final)


def _keep_tcia_licence(zpath: Path, target: Path) -> None:
    """Save the LICENSE file of a series ZIP at target, if none is there yet."""
    with zipfile.ZipFile(zpath) as archive:
        found = [
            member
            for member in archive.infolist()
            if os.path.basename(member.filename) == "LICENSE"
        ]
        if found and not target.exists():
            target.write_bytes(archive.read(found[0]))


# ----------------------------------------------------------------------
# The whole fetch
# ----------------------------------------------------------------------


def fetch_nlst_extras(
    dest: Path,
    expect_idc: str,
    pins: Path | None = None,
    skip_series: bool = False,
    log: Any = print,
) -> dict[str, Any]:
    """Fetch the NLST pieces IDC does not carry into dest. It is safe to run again.

    It writes the pinned small files to dest/tcia/files/ and the series only TCIA has to
    dest/dicom/ct_tcia/<uu>/<id>/. Their private mapping goes to
    dest/tcia/tcia_only_series.csv, and a record of what was fetched to
    dest/tcia/PROVENANCE.tsv.

    Args:
        dest: NLST's inputs/ folder, or a staging folder.
        expect_idc: the IDC release that must be installed.
        pins: the table of pinned files (default: the bundled one).
        skip_series: fetch the small files only.
        log: called with each progress line.

    Returns:
        dest, the numbers of items fetched and failed, and whether all passed.
    """
    pins = pins or DATA / "nlst_tcia_files.tsv"
    (dest / "tcia").mkdir(parents=True, exist_ok=True)
    provenance_rows: list[tuple[str, ...]] = []
    files_dir = dest / "tcia" / "files"
    failures = get_files(read_pins(pins), files_dir, provenance_rows=provenance_rows, log=log)
    if not skip_series:
        if any(failure.startswith("manifest-NLST_allCT.tcia") for failure in failures):
            failures.append("skipped TCIA-only series: the CT series list did not match its pin")
        else:
            failures += get_missing_series(
                files_dir,
                dest,
                expect_idc=expect_idc,
                provenance_rows=provenance_rows,
                log=log,
            )
    _append_provenance(dest / "tcia" / "PROVENANCE.tsv", provenance_rows)
    for failure in failures:
        print("FAILED", failure, file=sys.stderr)
    return {
        "dest": str(dest),
        "fetched": len(provenance_rows),
        "failures": len(failures),
        "passed": not failures,
    }


def _append_provenance(path: Path, rows: list[tuple[str, ...]]) -> None:
    """Add rows to PROVENANCE.tsv, with its header first when it is new."""
    is_new = not path.exists()
    with open(path, "a", encoding="utf-8", newline="\n") as fh:
        if is_new:
            fh.write("kind\tname\tsource_url\tsha256_or_count\tbytes\tfetched_utc\n")
        fh.writelines("\t".join(row) + "\n" for row in rows)
