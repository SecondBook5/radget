"""The records a download keeps in <manifest>/ledger/.

shard_NNN.tsv has a line for each placed object. shard_NNN.failed.tsv lists what could not be
fetched. removed.tsv has a line for each object that was removed to be placed again.
"""

from __future__ import annotations

import os
import threading
from pathlib import Path
from typing import TYPE_CHECKING, TextIO

from radget import provenance

if TYPE_CHECKING:  # for type hints only
    from radget.fetching.placement import Fetcher, Placed

FAILED_SUFFIX = ".failed.tsv"  # shard_NNN.failed.tsv, beside the ledger shard_NNN.tsv


def ledger_dir(manifest_dir: Path) -> Path:
    """<manifest>/ledger, the folder of the records that a download keeps."""
    return manifest_dir / "ledger"


def slurm_job() -> str:
    """<job>_<task> of a Slurm array task, <job> of a plain job, or none."""
    job = os.environ.get("SLURM_ARRAY_JOB_ID", os.environ.get("SLURM_JOB_ID", "none"))
    return f"{job}_{os.environ.get('SLURM_ARRAY_TASK_ID', '')}".rstrip("_")


class Ledger:
    """A shard's open ledger.

    Download threads call record, so each line is written under a lock.
    """

    def __init__(self, fh: TextIO, fetcher: Fetcher) -> None:
        self.fh = fh
        self.fetcher = fetcher
        self.job = slurm_job()
        self.lock = threading.Lock()

    def write(self, fields: tuple[str, ...]) -> None:
        """Write one tab-separated line and flush it."""
        self.fh.write("\t".join(fields) + "\n")
        self.fh.flush()

    def record(self, row: dict[str, str], placed: Placed, late: bool = False) -> None:
        """Write the line of one placed object. late marks a line that a later run writes."""
        job = f"{self.job}:recorded_late" if late else self.job
        line = self.fetcher.ledger_row(row, placed, provenance.utc_now(), job)
        with self.lock:
            self.write(line)


def write_failed_list(
    path: Path, header: tuple[str, ...], failures: list[tuple[str, ...]], untried: set[str]
) -> int:
    """Rewrite a shard's failed list, or remove it when it would be empty.

    Earlier lines about objects that are still untried are kept. Returns how many lines it now has.
    """
    listed = _still_failed(path, untried) + ["\t".join(fields) for fields in failures]
    if listed:
        with open(path, "w", encoding="utf-8", newline="\n") as fh:
            fh.writelines(line + "\n" for line in ["\t".join(header), *listed])
    elif path.exists():
        path.unlink()
    return len(listed)


def _still_failed(path: Path, untried: set[str]) -> list[str]:
    """Lines of the earlier failed list about objects that this run did not try."""
    if not path.exists():
        return []
    lines = path.read_text(encoding="utf-8").splitlines()[1:]
    return [line for line in lines if line.split("\t")[0] in untried]


def record_removal(mdir: Path, object_id: str, release: str, note: str) -> None:
    """Add one line to ledger/removed.tsv. A new file gets a header first."""
    ledger_dir(mdir).mkdir(exist_ok=True)
    removals = ledger_dir(mdir) / "removed.tsv"
    is_new = not removals.exists()
    with open(removals, "a", encoding="utf-8", newline="\n") as fh:
        if is_new:
            fh.write("object_id\trelease\tremoved_utc\tslurm_job\treason\n")
        now = provenance.utc_now()
        fh.write(f"{object_id}\t{release}\t{now}\t{slurm_job()}\tmismatch: {note}\n")
