"""Downloading one IDC series with s5cmd, and counting its exact bytes."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from decimal import Decimal
from pathlib import Path
from typing import Any

from radget.errors import RadgetError
from radget.fetching.placement import Placed, TransferFailed
from radget.hashing import folder_stats


def mb_bytes(mb: object) -> int:
    """The exact bytes of an IDC series_size_MB. IDC states it to the byte, in 10^6 B."""
    return int((Decimal(str(mb)) * 1_000_000).to_integral_value())


def expected_bytes(row: dict[str, str]) -> int:
    """The exact bytes of the series of a manifest row."""
    return mb_bytes(row["series_size_MB"])


def row_bytes(row: dict[str, str]) -> int:
    """The bytes of any manifest row: as listed, or for an IDC series from its size in MB."""
    return int(row["bytes"] or 0) if "bytes" in row else expected_bytes(row)


def s5cmd_path() -> str | None:
    """The s5cmd program, on PATH or beside this Python (idc-index installs it), if there is one."""
    beside = Path(sys.executable).parent / ("s5cmd.exe" if os.name == "nt" else "s5cmd")
    for candidate in (shutil.which("s5cmd"), beside):
        if candidate and os.access(candidate, os.X_OK):
            return str(candidate)
    return None


def find_s5cmd() -> str:
    """The s5cmd program, or an error that says how to get it."""
    found = s5cmd_path()
    if found is None:
        raise RadgetError("s5cmd not found next to this python; run `radget setup idc`")
    return found


class Fetcher:
    """Copies one series from IDC's public bucket with s5cmd, then checks its files and bytes.

    timeout is the seconds one attempt may take.
    """

    ledger_header = (
        "crdc_series_uuid",
        "idc_data_version",
        "files",
        "bytes",
        "completed_utc",
        "slurm_job",
    )
    failed_header = ("crdc_series_uuid", "series_aws_url", "error")

    def __init__(self, release: str, s5_workers: int = 32, timeout: int = 600) -> None:
        self.release = release
        self.s5cmd = find_s5cmd()
        self.s5_workers = s5_workers
        self.timeout = timeout

    def fetch(self, row: dict[str, str], part: Path) -> Placed:
        """Copy the series into part and check it."""
        want_files, want_bytes = int(row["instanceCount"]), expected_bytes(row)
        command = [
            self.s5cmd,
            "--no-sign-request",
            "--numworkers",
            str(self.s5_workers),
            "cp",
            row["series_aws_url"],
            f"{part}/",
        ]
        try:
            result = subprocess.run(
                command,
                capture_output=True,
                encoding="utf-8",  # s5cmd's own, whatever the system's code page is
                errors="replace",
                timeout=self.timeout,
            )
        except subprocess.TimeoutExpired as e:
            raise TransferFailed(f"timeout after {self.timeout}s") from e
        files, size = folder_stats(part)
        if result.returncode == 0 and files == want_files and size == want_bytes:
            return Placed(files, size)
        tail = (result.stderr.strip().splitlines() or [""])[-1][:300]
        raise TransferFailed(
            f"exit={result.returncode} files={files}/{want_files} bytes={size}/{want_bytes} {tail}"
        )

    def ledger_row(
        self, row: dict[str, str], placed: Placed, now: str, job: str
    ) -> tuple[str, ...]:
        """The ledger line of a copied series, in the order of ledger_header."""
        return (
            row["crdc_series_uuid"],
            self.release,
            str(placed.files),
            str(placed.bytes),
            now,
            job,
        )

    def failed_row(self, row: dict[str, str], error: str) -> tuple[str, ...]:
        """The failed-list line of a series, in the order of failed_header."""
        return (row["crdc_series_uuid"], row["series_aws_url"], error)


def fetcher(release: str, opts: Any) -> Fetcher:
    """The downloader of a manifest of this release. opts is a pipeline.Options."""
    return Fetcher(release, s5_workers=opts.s5_workers, timeout=opts.timeout)
