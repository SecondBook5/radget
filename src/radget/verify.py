"""Check a download against its manifest; one report schema for every source.

Always: the shard files match the sha256s in summary.json, and every object folder exists (for single
files also: the file is there with the exact size).
Deep:   series folders hold exactly the expected number of files and bytes (IDC, TCIA); single files
        match their checksum (md5 from the GDC, the PDC or Synapse; sha256 pinned in the registry for
        direct archives, or recorded in the ledger at download time for GEO).

Writes, in the manifest folder:
  incomplete.csv                        objects that are missing or don't match (ids and statuses only)
  verification_<UTC timestamp>.json     the report (schema radget.verification/1)
"""

from __future__ import annotations

import csv
import os
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from radget import manifests, provenance
from radget.hashing import folder_stats, md5_and_sha256, sha256

SCHEMA = "radget.verification/1"


@dataclass(frozen=True)
class Expect:
    """What one object folder must hold."""

    files: int
    bytes: int
    stored_name: str = ""  # set for single-file objects: the file inside the folder
    md5: str = ""
    sha256: str = ""


def ledger_checksums(mdir: Path) -> dict[str, str]:
    """object_id -> sha256 recorded in the ledgers at download time (single-file sources)."""
    out: dict[str, str] = {}
    for path in sorted((mdir / "ledger").glob("shard_*.tsv")):
        if path.name.endswith(".failed.tsv"):
            continue
        with open(path, newline="") as fh:
            for row in csv.DictReader(fh, delimiter="\t"):
                if row.get("sha256"):
                    out[row["object_id"]] = row["sha256"]
    return out


def last_completed(mdir: Path) -> str | None:
    """The latest completed_utc in a manifest's ledgers: when its last object was placed (None if none)."""
    latest: str | None = None
    for path in sorted((mdir / "ledger").glob("shard_*.tsv")):
        if path.name.endswith(".failed.tsv"):
            continue
        with open(path, newline="") as fh:
            for row in csv.DictReader(fh, delimiter="\t"):
                when = row.get("completed_utc") or ""
                if when and (latest is None or when > latest):
                    latest = when
    return latest


def expect(row: dict[str, str], idc: bool, recorded: dict[str, str]) -> Expect:
    """The expectation for one manifest row."""
    if idc:
        from radget.sources.idc import expected_bytes

        return Expect(int(row["instanceCount"]), expected_bytes(row))
    return Expect(
        files=int(row["files"]),
        bytes=int(row["bytes"]),
        stored_name=row.get("stored_name", ""),
        md5=row.get("md5", ""),
        sha256=row.get("sha256") or recorded.get(row["object_id"], ""),
    )


def check(folder: Path, exp: Expect, deep: bool) -> tuple[str, str]:
    """(status, note) for one object folder: ok, missing or mismatch."""
    if not folder.is_dir():
        partial = folder.with_name(folder.name + ".partial").is_dir()
        return "missing", ("partial folder left over" if partial else "")
    if exp.stored_name:
        f = folder / exp.stored_name
        if not f.is_file():
            return "missing", "file missing in its folder"
        size = f.stat().st_size
        if size != exp.bytes:
            return "mismatch", f"bytes={size}/{exp.bytes}"
        if deep:
            if not exp.md5 and not exp.sha256:
                return "mismatch", "no checksum recorded (download ledger missing)"
            md5, sha = md5_and_sha256(f) if exp.md5 else ("", sha256(f))
            if exp.md5 and md5 != exp.md5:
                return "mismatch", "md5 differs"
            if exp.sha256 and sha != exp.sha256:
                return "mismatch", "sha256 differs"
        return "ok", ""
    if deep:
        n, size = folder_stats(folder)
        if n != exp.files or size != exp.bytes:
            return "mismatch", f"files={n}/{exp.files} bytes={size}/{exp.bytes}"
    return "ok", ""


def verify_manifest(
    mdir: Path,
    area: Path,
    *,
    dataset: str,
    deep: bool = False,
    workers: int = 16,
    links: dict[str, Any] | None = None,
    log: Callable[[str], None] = print,
) -> dict[str, Any]:
    """Check one manifest's objects under area; write incomplete.csv and verification_<UTC>.json.

    Args:
        mdir: the manifest folder.
        area: the folder relpaths start from (images/ or companions/<source>/).
        dataset: dataset id, for the report.
        deep: check counts and bytes, or checksums, not only presence.
        workers: folders checked in parallel.
        links: imaging-to-molecular link counts to include in the report.
        log: where the closing line goes.

    Returns:
        The report.
    """
    summary = manifests.read_summary(mdir)
    idc = manifests.is_idc(summary)
    rows = list(manifests.rows(mdir, summary))
    recorded = {} if idc else ledger_checksums(mdir)
    id_col = "crdc_series_uuid" if idc else "object_id"

    def one(row: dict[str, str]) -> tuple[str, str]:
        return check(area / row["relpath"], expect(row, idc, recorded), deep)

    with ThreadPoolExecutor(max_workers=workers) as pool:
        results = list(pool.map(one, rows, chunksize=256))
    bad = [(r, st, note) for r, (st, note) in zip(rows, results, strict=True) if st != "ok"]
    with open(mdir / "incomplete.csv", "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow([id_col, "relpath", "status", "note"])
        w.writerows((r[id_col], r["relpath"], st, note) for r, st, note in bad)
    os.chmod(mdir / "incomplete.csv", provenance.PRIVATE_FILE)

    single = any(r.get("stored_name") for r in rows)
    if single:
        method = "deep (files, sizes and checksums)" if deep else "files and sizes"
    else:
        method = "deep (files + bytes)" if deep else "folders exist"
    expected = int(summary["series"] if idc else summary["objects"])
    now = provenance.utc_now()
    report: dict[str, Any] = {
        "schema": SCHEMA,
        "dataset": dataset,
        "source": "idc" if idc else summary["source"],
        "release": summary["idc_data_version"] if idc else summary["release"],
        "checked_utc": now,
        "check": method,
        "deep": deep,
        "manifest_dir": str(mdir),
        "data_root": str(area),
        "manifest_created_utc": summary["created_utc"],
        "manifest_repo_commit": summary["repo_commit"],
        "summary_sha256": sha256(mdir / "summary.json"),
        "objects_in_manifest": len(rows),
        "objects_expected": expected,
        "complete": len(rows) - len(bad),
        "missing": sum(st == "missing" for _, st, _ in bad),
        "mismatch": sum(st == "mismatch" for _, st, _ in bad),
        "links": links or {},
        "radget_version": provenance.radget_version(),
        "radget_commit": provenance.repo_commit(),
    }
    report["passed"] = not bad and len(rows) == expected
    out = mdir / f"verification_{provenance.utc_stamp(now)}.json"
    provenance.write_json(out, report)
    log(
        f"{dataset} {report['source']} {report['release']}: {report['complete']}/{expected} complete, "
        f"{'passed' if report['passed'] else 'NOT passed'}; details: {mdir / 'incomplete.csv'}  record: {out}"
    )
    return report
