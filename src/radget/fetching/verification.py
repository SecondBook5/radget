"""Check a download against its manifest, with one report schema for every source.

Every check compares the shard files with summary.json and looks for each object (a single file
must have its exact size). A deep check also counts the files and bytes of series folders (IDC,
TCIA) and compares single files with their checksum: md5 from the GDC, the PDC or Synapse, or the
sha256 pinned in the registry or recorded in the ledger at download (GEO). The results go to the
manifest folder as incomplete.csv (ids and statuses only) and verification_<UTC timestamp>.json
(schema radget.verification/1).
"""

from __future__ import annotations

import csv
import io
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import Any, NamedTuple

from radget import provenance
from radget.cohort import manifests
from radget.fetching.ledger import FAILED_SUFFIX, ledger_dir
from radget.hashing import folder_stats, git_blob_sha1, md5_and_sha256, sha256
from radget.output import Log
from radget.parallel import in_order

SCHEMA = "radget.verification/1"
VERIFY_WORKERS = 16  # object folders checked in parallel


# ----------------------------------------------------------------------
# What a folder must hold
# ----------------------------------------------------------------------


@dataclass(frozen=True)
class Expect:
    """What one object folder must hold."""

    files: int
    bytes: int
    stored_name: str = ""  # set for single-file objects: the file inside the folder
    md5: str = ""
    sha256: str = ""  # the manifest's pin, else what the ledger recorded
    recorded: str = ""  # what the ledger recorded at download
    git_sha1: str = ""  # the git blob id its publisher lists (hosted)


def _ledger_rows(manifest_dir: Path) -> Iterator[dict[str, str]]:
    """Every line of every shard ledger of a manifest. Failed lists are left out."""
    for path in sorted(ledger_dir(manifest_dir).glob("shard_*.tsv")):
        if path.name.endswith(FAILED_SUFFIX):
            continue
        with open(path, newline="", encoding="utf-8") as fh:
            yield from csv.DictReader(fh, delimiter="\t")


def ledger_checksums(mdir: Path) -> dict[str, str]:
    """object_id -> sha256, as the ledgers recorded it at download (single-file sources)."""
    checksums: dict[str, str] = {}
    for row in _ledger_rows(mdir):
        if row.get("sha256"):
            checksums[row["object_id"]] = row["sha256"]
    return checksums


def recorded_checksums(manifest_dir: Path, summary: dict[str, Any]) -> dict[str, str]:
    """The ledger checksums to check a manifest against: none for an IDC manifest."""
    return {} if manifests.is_idc(summary) else ledger_checksums(manifest_dir)


def last_completed(mdir: Path) -> str | None:
    """When a manifest's last object was placed (its latest completed_utc), or None."""
    latest: str | None = None
    for row in _ledger_rows(mdir):
        when = row.get("completed_utc") or ""
        if when and (latest is None or when > latest):
            latest = when
    return latest


def last_placed(manifest_dirs: list[Path]) -> str | None:
    """When the last object of any of these manifests was placed, or None."""
    times = (last_completed(manifest_dir) for manifest_dir in manifest_dirs)
    return max((time for time in times if time), default=None)


def expect(row: dict[str, str], idc: bool, recorded: dict[str, str]) -> Expect:
    """What the folder of a manifest row must hold."""
    if idc:
        from radget.sources.idc_transfers import expected_bytes

        return Expect(int(row["instanceCount"]), expected_bytes(row))
    return Expect(
        files=int(row["files"]),
        bytes=int(row["bytes"]),
        stored_name=row.get("stored_name", ""),
        md5=row.get("md5", ""),
        sha256=row.get("sha256") or recorded.get(row["object_id"], ""),
        recorded=recorded.get(row["object_id"], ""),
        git_sha1=row.get("git_sha1", ""),
    )


# ----------------------------------------------------------------------
# One object folder
# ----------------------------------------------------------------------


def check(folder: Path, exp: Expect, deep: bool) -> tuple[str, str]:
    """Check one object folder against what it must hold.

    Args:
        folder: the object folder.
        exp: what it must hold.
        deep: also compare the counts of a series folder, and the checksums of a single file.

    Returns:
        (status, note). The status is ok, missing or mismatch.
    """
    if not folder.is_dir():
        partial = folder.with_name(folder.name + ".partial").is_dir()
        return "missing", ("partial folder left over" if partial else "")
    if exp.stored_name:
        return _check_single_file(folder / exp.stored_name, exp, deep)
    return _check_series(folder, exp, deep)


def _check_series(folder: Path, expected: Expect, deep: bool) -> tuple[str, str]:
    """A folder of many files: when deep, its count and bytes, else that it is not empty."""
    if deep:
        files, size = folder_stats(folder)
        if files != expected.files or size != expected.bytes:
            return "mismatch", f"files={files}/{expected.files} bytes={size}/{expected.bytes}"
    elif not any(folder.iterdir()):
        return "missing", "empty folder"
    return "ok", ""


def _check_single_file(file: Path, expected: Expect, deep: bool) -> tuple[str, str]:
    """A folder of one file: it is there, its size is exact and its content is right."""
    if not file.is_file():
        return "missing", "file missing in its folder"
    size = file.stat().st_size
    if size != expected.bytes:
        return "mismatch", f"bytes={size}/{expected.bytes}"
    difference = _content_difference(file, expected, deep)
    return ("mismatch", difference) if difference else ("ok", "")


def _content_difference(file: Path, expected: Expect, deep: bool) -> str:
    """Why a file of the right size is still not the expected one, or "" if nothing shows it."""
    # downloaded for another pin than the one this manifest has
    if expected.recorded and expected.recorded != expected.sha256:
        return "the sha256 recorded at download differs from the pin"
    if deep:
        return _checksum_difference(file, expected)
    # This ledger has no line for the pinned file, so another manifest placed it.
    # Only its content shows whether it matches the pin.
    if expected.sha256 and not expected.recorded and sha256(file) != expected.sha256:
        return "sha256 differs from the pin"
    return ""


def _checksum_difference(file: Path, expected: Expect) -> str:
    """Hash the file and name an expected checksum it misses, or "" when all match."""
    if not expected.md5 and not expected.sha256 and not expected.git_sha1:
        return "no checksum recorded (download ledger missing)"
    md5, digest = md5_and_sha256(file) if expected.md5 else ("", sha256(file))
    if expected.md5 and md5 != expected.md5:
        return "md5 differs"
    if expected.sha256 and digest != expected.sha256:
        return "sha256 differs"
    if expected.git_sha1 and git_blob_sha1(file) != expected.git_sha1:
        return "git blob id differs"
    return ""


# ----------------------------------------------------------------------
# A whole manifest
# ----------------------------------------------------------------------


class _Problem(NamedTuple):
    """A manifest row whose object is missing or does not match."""

    row: dict[str, str]
    status: str  # missing or mismatch
    note: str


def verify_manifest(
    mdir: Path,
    area: Path,
    *,
    dataset: str,
    deep: bool = False,
    workers: int = VERIFY_WORKERS,
    links: dict[str, Any] | None = None,
    log: Log = print,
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
    recorded = recorded_checksums(mdir, summary)
    problems = _problems(rows, area, idc=idc, recorded=recorded, deep=deep, workers=workers)
    _write_incomplete(mdir / "incomplete.csv", manifests.id_column(summary), problems)
    method = _method(rows, deep)
    expected = int(summary["series"] if idc else summary["objects"])
    now = provenance.utc_now()
    report: dict[str, Any] = {
        "schema": SCHEMA,
        "dataset": dataset,
        "source": manifests.source_of(summary),
        "release": manifests.release_of(summary),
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
        "complete": len(rows) - len(problems),
        "missing": sum(problem.status == "missing" for problem in problems),
        "mismatch": sum(problem.status == "mismatch" for problem in problems),
        "links": links or {},
        "radget_version": provenance.radget_version(),
        "radget_commit": provenance.repo_commit(),
    }
    report["passed"] = not problems and len(rows) == expected
    out = mdir / f"verification_{provenance.utc_stamp(now)}.json"
    provenance.write_json(out, report)
    log(
        f"{dataset} {report['source']} {report['release']}: "
        f"{report['complete']}/{expected} complete, "
        f"{'passed' if report['passed'] else 'NOT passed'}; "
        f"details: {mdir / 'incomplete.csv'}  record: {out}"
    )
    return report


def _problems(
    rows: list[dict[str, str]],
    area: Path,
    *,
    idc: bool,
    recorded: dict[str, str],
    deep: bool,
    workers: int,
) -> list[_Problem]:
    """Check every row's folder in parallel and return those that are not ok."""

    def one(row: dict[str, str]) -> tuple[str, str]:
        return check(area / row["relpath"], expect(row, idc=idc, recorded=recorded), deep)

    with ThreadPoolExecutor(max_workers=workers) as pool:
        results = list(in_order(pool, one, rows))
    return [
        _Problem(row, status, note)
        for row, (status, note) in zip(rows, results, strict=True)
        if status != "ok"
    ]


def _write_incomplete(path: Path, id_column: str, problems: list[_Problem]) -> None:
    """Write the objects that are not ok to a CSV file of mode 600."""
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow([id_column, "relpath", "status", "note"])
    writer.writerows(
        (problem.row[id_column], problem.row["relpath"], problem.status, problem.note)
        for problem in problems
    )
    provenance.write_text(path, buffer.getvalue(), private=True)


def _method(rows: list[dict[str, str]], deep: bool) -> str:
    """What the report says was checked."""
    if any(row.get("stored_name") for row in rows):
        return "deep (files, sizes and checksums)" if deep else "files and sizes"
    return "deep (files + bytes)" if deep else "folders exist"
