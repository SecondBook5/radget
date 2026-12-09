"""The Cancer Imaging Archive: series manifests and downloads through TCIA's public NBIA REST API (v1).

Endpoints (https://services.cancerimagingarchive.net/nbia-api/services/v1, documented in TCIA's "NBIA
Search REST API Guide"): getSeries (series of a collection, with ImageCount and FileSize), getImage (one
series as a ZIP), getSeriesMetaData. NLST has its own base URL. No login is needed for public data.

Object folders are named uuid5(NAMESPACE_OID, SeriesInstanceUID), so no identifier appears in a path;
the manifest holds the mapping. A series counts as done when the ZIP's DICOM files match TCIA's image
count and byte total exactly.

Also here: the NLST pieces that IDC does not carry (`radget download nlst --extras`).
"""

from __future__ import annotations

import csv
import os
import shutil
import sys
import uuid
import zipfile
from pathlib import Path
from typing import Any

from radget import http, manifests, provenance
from radget.errors import RadgetError, SourceError
from radget.hashing import make_read_only, sha256
from radget.layout import object_relpath
from radget.registry import Dataset
from radget.transfer import Placed, TransferFailed

BASE = "https://services.cancerimagingarchive.net/nbia-api/services/v1"
NLST_BASE = "https://nlst.cancerimagingarchive.net/nbia-api/services/v1"
DATA = Path(__file__).resolve().parents[1] / "data"
COLUMNS = [*manifests.COLUMNS, "Modality", "BodyPartExamined", "PatientID", "StudyInstanceUID", "SeriesInstanceUID"]
PUBLIC_NAMES = False  # published file names: those in a series' ZIP can carry DICOM UIDs


def object_id(series_uid: str) -> str:
    """The folder name of a TCIA series: uuid5(NAMESPACE_OID, SeriesInstanceUID)."""
    return str(uuid.uuid5(uuid.NAMESPACE_OID, series_uid))


def series(collection: str, base: str = BASE) -> list[dict[str, Any]]:
    """GetSeries for one collection (TCIA's records, identifiers included: keep them private)."""
    found = http.get_json(f"{base}/getSeries", {"Collection": collection})
    if not isinstance(found, list):
        raise SourceError(f"TCIA getSeries returned {type(found).__name__}, expected a list")
    return found


def no_series(collection: str) -> str:
    """What to say when a name has no public series: it may be restricted, or a page that only has files."""
    return (
        f"TCIA has no public series in collection {collection!r}; for the files of its TCIA page: "
        f'radget tcia "{collection}" --files'
    )


def public_series(collection: str) -> list[dict[str, Any]]:
    """The series of a collection that has some (identifiers included: keep them private)."""
    found = series(collection)
    if not found:
        raise RadgetError(no_series(collection))
    return found


def listing(collection: str) -> list[dict[str, Any]]:
    """What TCIA holds for a collection, by modality (counts only, no identifiers)."""
    return counts(collection, public_series(collection))


def counts(collection: str, rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The series of a collection counted by modality (no identifiers)."""
    out: dict[str, dict[str, Any]] = {}
    for r in rows:
        m = out.setdefault(
            str(r.get("Modality")),
            {
                "collection": collection,
                "modality": r.get("Modality"),
                "series": 0,
                "files": 0,
                "bytes": 0,
                "licences": set(),
            },
        )
        m["series"] += 1
        m["files"] += int(r.get("ImageCount") or 0)
        m["bytes"] += int(r.get("FileSize") or 0)
        if r.get("LicenseName"):
            m["licences"].add(r["LicenseName"])
    return [{**v, "licences": sorted(v["licences"])} for _, v in sorted(out.items())]


def pinned_release(ds: Dataset) -> str | None:
    """None: TCIA has no numbered releases, so a manifest is named by the date it was built."""
    return None


def build_manifest(
    ds: Dataset, out: Path, *, groups: list[str], shards: int, release: str, force: bool = False
) -> dict[str, Any]:
    """Build the manifest of a TCIA collection: one row per series of the selected groups.

    Every series must fit one of the dataset's modality groups, as for IDC.
    """
    found = public_series(ds.accession)
    by_modality = {m: g.name for g in ds.groups for m in g.modalities}
    unfit = sorted({str(r.get("Modality")) for r in found} - set(by_modality))
    if unfit:
        raise RadgetError(
            f"series of modalities {unfit} fit no group of [datasets.{ds.dataset_id}]; add them to a group"
        )
    rows = []
    for r in found:
        group = by_modality[str(r["Modality"])]
        if group not in groups:
            continue
        oid = object_id(r["SeriesInstanceUID"])
        rows.append(
            {
                "object_id": oid,
                "relpath": object_relpath(group, oid),
                "stored_name": "",
                "group": group,
                "files": int(r["ImageCount"]),
                "bytes": int(r["FileSize"]),
                "md5": "",
                "sha256": "",
                "url": f"{BASE}/getImage?SeriesInstanceUID={r['SeriesInstanceUID']}",
                "version": "",
                "licence": r.get("LicenseName", ""),
                "Modality": r["Modality"],
                "BodyPartExamined": r.get("BodyPartExamined", ""),
                "PatientID": r.get("PatientID", ""),
                "StudyInstanceUID": r.get("StudyInstanceUID", ""),
                "SeriesInstanceUID": r["SeriesInstanceUID"],
            }
        )
    summary = {
        "dataset": ds.dataset_id,
        "source": "tcia",
        "accession": ds.accession,
        "release": release,
        "api": BASE,
        "packages": provenance.package_versions(("radget",)),
        "repo_commit": provenance.repo_commit(),
        "created_utc": provenance.utc_now(),
        "groups": groups,
        "selection": ds.selection(groups),
    }
    return manifests.build(
        out, rows, shards=min(shards, max(len(rows), 1)), summary=summary, columns=COLUMNS, force=force
    )


def extract_series(zpath: Path, part: Path, want_n: int, want_b: int) -> tuple[int, int]:
    """Unpack the DICOM files of a TCIA series ZIP into part (flat), checking count and bytes before and after.

    Returns the files and bytes on disk: two members of the same name, in two folders of the ZIP, leave one.
    """
    with zipfile.ZipFile(zpath) as z:
        dcm = [m for m in z.infolist() if not m.is_dir() and m.filename.lower().endswith(".dcm")]
        total = sum(m.file_size for m in dcm)
        if len(dcm) != want_n or total != want_b:
            raise TransferFailed(f"zip has {len(dcm)} files / {total} B, TCIA says {want_n} / {want_b}")
        for m in dcm:
            name = os.path.basename(m.filename)
            if not name or name.startswith("."):
                raise TransferFailed(f"unexpected zip member name in series ZIP ({len(name)} characters)")
            with z.open(m) as src, open(part / name, "wb") as out:
                shutil.copyfileobj(src, out, 1 << 20)
    sizes = [f.stat().st_size for f in part.iterdir() if f != zpath]
    if len(sizes) != want_n or sum(sizes) != want_b:  # another attempt would unpack the same ZIP
        raise TransferFailed(
            f"unpacking left {len(sizes)} files / {sum(sizes)} B on disk, TCIA says {want_n} / {want_b} "
            "(members of the same name?)",
            retry=False,
        )
    return len(sizes), sum(sizes)


class Fetcher:
    """Downloads one series ZIP with getImage and unpacks it; checks image count and exact bytes."""

    ledger_header = ("object_id", "release", "files", "bytes", "completed_utc", "slurm_job", "sha256")
    failed_header = ("object_id", "group", "error")

    def __init__(self, release: str) -> None:
        """Set up for one manifest release."""
        self.release = release

    def fetch(self, row: dict[str, str], part: Path) -> Placed:
        """Download, check and unpack the series into part."""
        zpath = part / "series.zip"
        try:
            http.download(row["url"], zpath, retries=1)
        except (SourceError, OSError) as e:
            raise TransferFailed.of(e) from e
        try:
            n, b = extract_series(zpath, part, int(row["files"]), int(row["bytes"]))
        except zipfile.BadZipFile as e:
            raise TransferFailed("not a ZIP file") from e
        except (OSError, RuntimeError) as e:  # the text of either can name a member
            why = (isinstance(e, OSError) and e.strerror) or type(e).__name__
            raise TransferFailed(f"the series ZIP could not be unpacked ({why})") from e
        finally:
            zpath.unlink(missing_ok=True)
        return Placed(n, b)

    def ledger_row(self, row: dict[str, str], placed: Placed, now: str, job: str) -> tuple[str, ...]:
        """object_id, release, files, bytes, time, job, sha256 (empty: series are checked by bytes)."""
        return (row["object_id"], self.release, str(placed.files), str(placed.bytes), now, job, "")

    def failed_row(self, row: dict[str, str], error: str) -> tuple[str, ...]:
        """object_id, group, error."""
        return (row["object_id"], row["group"], error)


def fetcher(release: str, opts: Any) -> Fetcher:
    """The fetcher for a manifest of this release."""
    return Fetcher(release)


# --- NLST: what TCIA has and IDC does not -------------------------------------------------------------


def tcia_manifest_uids(path: Path) -> list[str]:
    """SeriesInstanceUIDs listed in a TCIA .tcia manifest."""
    text = Path(path).read_text()
    if "ListOfSeriesToDownload=" not in text:
        raise ValueError(f"{path} is not a TCIA manifest")
    return [u.strip() for u in text.split("ListOfSeriesToDownload=", 1)[1].split() if u.strip()]


def read_pins(path: Path) -> list[dict[str, str]]:
    """The pinned small files (name, bytes, sha256, url, note)."""
    with open(path) as fh:
        return list(csv.DictReader((line for line in fh if not line.startswith("#")), delimiter="\t"))


def get_files(
    pins: list[dict[str, str]], files_dir: Path, provenance_rows: list[tuple[str, ...]], log: Any
) -> list[str]:
    """Fetch the pinned files; a changed file is kept as <name>.unexpected and reported."""
    failures = []
    files_dir.mkdir(parents=True, exist_ok=True)
    for p in pins:
        target = files_dir / p["name"]
        if target.exists() and sha256(target) == p["sha256"]:
            log(f"ok (already have)  {p['name']}")
            continue
        got = http.download(p["url"], target)
        if got.sha256 != p["sha256"] or got.bytes != int(p["bytes"]):
            bad = target.with_name(target.name + ".unexpected")
            os.replace(target, bad)
            failures.append(
                f"{p['name']}: TCIA file changed (sha256 {got.sha256[:12]}..., {got.bytes} B; "
                f"pinned {p['sha256'][:12]}..., {p['bytes']} B). Review it, then update the pin."
            )
            continue
        provenance_rows.append(("file", p["name"], p["url"], got.sha256, str(got.bytes), provenance.utc_now()))
        log(f"ok (downloaded)    {p['name']}")
    return failures


def get_missing_series(
    files_dir: Path, dest: Path, expect_idc: str, provenance_rows: list[tuple[str, ...]], log: Any
) -> list[str]:
    """Download the NLST CT series that TCIA has and the pinned IDC release does not."""
    from radget.sources.idc import check_release, client

    c = client()
    check_release(c, expect_idc)
    ix = c.index
    idc_ct = set(
        ix.loc[(ix.collection_id == "nlst") & (ix.Modality == "CT") & ix.analysis_result_id.isna(), "SeriesInstanceUID"]
    )
    tcia = tcia_manifest_uids(files_dir / "manifest-NLST_allCT.tcia")
    missing = sorted(set(tcia) - idc_ct)
    log(
        f"TCIA CT series {len(tcia)}, IDC {expect_idc} CT series {len(idc_ct)}: {len(missing)} only in TCIA, "
        f"{len(idc_ct - set(tcia))} only in IDC"
    )
    rows, failures = [], []
    for uid in missing:
        meta = http.get_json(f"{NLST_BASE}/getSeriesMetaData", {"SeriesInstanceUID": uid})[0]
        sid = object_id(uid)
        rel = f"dicom/ct_tcia/{sid[:2]}/{sid}"
        final = dest / rel
        want_n, want_b = int(meta["Number of Images"]), int(meta["File Size"])
        rows.append(
            {
                "id": sid,
                "relpath": rel,
                "SeriesInstanceUID": uid,
                "StudyInstanceUID": meta["Study UID"],
                "PatientID": meta["Subject ID"],
                "Modality": meta["Modality"],
                "images": want_n,
                "bytes": want_b,
                "SeriesDescription": meta.get("Series Description", ""),
                "license": meta.get("License Name", ""),
            }
        )
        if final.is_dir():
            log(f"ok (already have)  {rel}")
            continue
        part = final.with_name(final.name + ".partial")
        shutil.rmtree(part, ignore_errors=True)
        part.mkdir(parents=True)
        zpath = part / "series.zip"
        url = f"{NLST_BASE}/getImage?SeriesInstanceUID={uid}"
        http.download(url, zpath)
        try:
            extract_series(zpath, part, want_n, want_b)
            with zipfile.ZipFile(zpath) as z:
                lic = [m for m in z.infolist() if os.path.basename(m.filename) == "LICENSE"]
                lic_path = dest / "tcia" / "LICENSE_TCIA.txt"
                if lic and not lic_path.exists():
                    lic_path.write_bytes(z.read(lic[0]))
        except TransferFailed as e:
            failures.append(f"{rel}: {e}")
            shutil.rmtree(part, ignore_errors=True)
            continue
        zpath.unlink()
        os.rename(part, final)
        make_read_only(final)
        provenance_rows.append(
            ("series", sid, f"{NLST_BASE}/getImage", f"files={want_n}", str(want_b), provenance.utc_now())
        )
        log(f"ok (downloaded)    {rel}  {want_n} files, {want_b / 1e6:.1f} MB")
    mapping = dest / "tcia" / "tcia_only_series.csv"
    manifests.write_csv(mapping, rows, private=True)
    return failures


def fetch_nlst_extras(
    dest: Path, expect_idc: str, pins: Path | None = None, skip_series: bool = False, log: Any = print
) -> dict[str, Any]:
    """Fetch the NLST pieces IDC does not carry into dest (NLST's inputs/ folder, or a staging folder).

    Writes dest/tcia/files/<name> (pinned small files), dest/tcia/tcia_only_series.csv (private mapping),
    dest/tcia/PROVENANCE.tsv, and dest/dicom/ct_tcia/<uu>/<id>/ (the TCIA-only series). Safe to rerun.
    """
    pins = pins or DATA / "nlst_tcia_files.tsv"
    (dest / "tcia").mkdir(parents=True, exist_ok=True)
    prov: list[tuple[str, ...]] = []
    failures = get_files(read_pins(pins), dest / "tcia" / "files", prov, log)
    if not skip_series:
        if any(f.startswith("manifest-NLST_allCT.tcia") for f in failures):
            failures.append("skipped TCIA-only series: the CT series list did not match its pin")
        else:
            failures += get_missing_series(dest / "tcia" / "files", dest, expect_idc, prov, log)
    path = dest / "tcia" / "PROVENANCE.tsv"
    new = not path.exists()
    with open(path, "a") as fh:
        if new:
            fh.write("kind\tname\tsource_url\tsha256_or_count\tbytes\tfetched_utc\n")
        fh.writelines("\t".join(r) + "\n" for r in prov)
    for f in failures:
        print("FAILED", f, file=sys.stderr)
    return {"dest": str(dest), "fetched": len(prov), "failures": len(failures), "passed": not failures}
