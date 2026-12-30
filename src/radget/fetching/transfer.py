"""Download every object of one manifest shard, the same way for every source.

placement.py places single objects. This module runs a whole shard of them:
  * The shard must match its sha256 in summary.json, so an edited manifest is never mixed in.
  * The thread that places an object writes its ledger line right after the rename. So it can
    always be shown which release and run each object came from.
  * An access refusal (HTTP 401 or 403) stops the shard, as every other object would be refused.
  * After SIGTERM or Ctrl-C the running objects finish and no new one starts.
"""

from __future__ import annotations

import contextlib
import signal
import threading
import time
from collections.abc import Iterable, Iterator
from concurrent.futures import FIRST_COMPLETED, Future, ThreadPoolExecutor, wait
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from radget.cohort import manifests
from radget.errors import long_path_hint
from radget.fetching.ledger import FAILED_SUFFIX, Ledger, ledger_dir, write_failed_list
from radget.fetching.placement import (
    Fetcher,
    Outcome,
    Placed,
    place,
)
from radget.fetching.verification import ledger_checksums
from radget.hashing import sha256
from radget.output import Log

WORKERS = 8  # objects downloaded in parallel
RETRIES = 3  # attempts per object
WAKE_SECONDS = 1.0  # how often a waiting run looks for Ctrl-C

__all__ = ["RETRIES", "WORKERS", "run_shard"]


# ----------------------------------------------------------------------
# The rows of a run
# ----------------------------------------------------------------------


def _as_they_end(futures: Iterable[Future[Outcome]]) -> Iterator[Future[Outcome]]:
    """The futures as each one ends, those that end together in their order.

    It wakes now and then while none ends.

    Before Python 3.14, Windows delivers no Ctrl-C to a thread that waits on others without a time
    limit, so a download could not be interrupted until an object finished.
    """
    order = {future: place for place, future in enumerate(futures)}
    pending = set(order)
    while pending:
        ended, pending = wait(pending, timeout=WAKE_SECONDS, return_when=FIRST_COMPLETED)
        yield from sorted(ended, key=order.__getitem__)


def _listed_id(fetcher: Fetcher, row: dict[str, str]) -> str:
    """The id that the failed list uses for a row."""
    return fetcher.failed_row(row, "")[0]


def _chosen(
    rows: list[dict[str, str]], only: set[str] | None, limit: int | None
) -> list[dict[str, str]]:
    """The rows a run places: those with an id in only (if given), up to the first limit."""
    if only is not None:
        rows = [row for row in rows if (row.get("object_id") or row["crdc_series_uuid"]) in only]
    return rows[:limit] if limit else rows


def _plan(fetcher: Fetcher, rows: list[dict[str, str]], area: Path, stop: threading.Event) -> None:
    """Tell a fetcher that gets several objects at once which ones this run will fetch."""
    plan = getattr(fetcher, "plan", None)
    if plan is not None:
        plan([row for row in rows if not (area / row["relpath"]).is_dir()], area, stop)


# ----------------------------------------------------------------------
# What a run has done
# ----------------------------------------------------------------------


@dataclass
class _ShardRun:
    """One run over the chosen rows of a shard, and what it has done so far."""

    area: Path
    fetcher: Fetcher
    stop: threading.Event
    log: Log
    total: int
    untried: set[str]  # ids of the shard's objects that this run has not tried
    recorded: set[str]  # ids of the objects whose sha256 a ledger already holds
    started: float
    placed_bytes: int = 0
    counts: dict[str, int] = field(
        default_factory=lambda: {"ok": 0, "skipped": 0, "failed": 0, "stopped": 0}
    )
    failures: list[tuple[str, ...]] = field(default_factory=list)

    def place_all(
        self, rows: list[dict[str, str]], ledger: Ledger, *, workers: int, retries: int
    ) -> None:
        """Place the rows in parallel and count each one as it ends.

        Returns once every thread has ended.
        """
        with ThreadPoolExecutor(max_workers=workers) as pool:
            try:
                futures = {
                    pool.submit(
                        place,
                        row=row,
                        area=self.area,
                        fetcher=self.fetcher,
                        retries=retries,
                        stop=self.stop,
                        record=ledger.record,
                    ): row
                    for row in rows
                }
                for done, future in enumerate(_as_they_end(futures), 1):
                    self._count(futures[future], self._outcome(future), ledger)
                    self._report(done)
            except KeyboardInterrupt:
                self.stop.set()
                self.log(
                    "interrupted: objects being fetched finish first, and no new one starts; "
                    "rerun to continue"
                )
                raise

    def _outcome(self, future: Future[Outcome]) -> Outcome:
        """What place returned.

        An error raised by place (rename, permissions, ledger) fails the object and stops the run.
        """
        try:
            return future.result()
        except Exception as e:  # placing failed after the fetch
            self.stop.set()
            return Outcome("failed", error=f"{type(e).__name__}: {e}{long_path_hint(e)}")

    def _count(self, row: dict[str, str], outcome: Outcome, ledger: Ledger) -> None:
        """Count one finished object.

        A skipped object may get its missing ledger line. A failed one is kept for the failed list.
        """
        status, placed, error = outcome
        self.counts[status] += 1
        if status != "stopped":
            self.untried.discard(_listed_id(self.fetcher, row))
        if status == "ok" and placed is not None:
            self.placed_bytes += placed.bytes
        elif status == "skipped":
            self._record_late(row, ledger)
        elif status == "failed":
            listed = self.fetcher.failed_row(row, error)
            self.failures.append(listed)
            self.log(f"FAILED {listed[0]}: {error}")

    def _record_late(self, row: dict[str, str], ledger: Ledger) -> None:
        """Write the ledger line a placed file lost, if only the ledger can hold its sha256.

        The line is missing when a process was killed between the rename and the ledger write. The
        file is hashed now and the line is marked recorded_late, so that a deep verification has a
        checksum to compare with.
        """
        if (
            "sha256" not in self.fetcher.ledger_header
            or not row.get("stored_name")
            or row["object_id"] in self.recorded
        ):
            return
        if row.get("md5") or row.get("sha256"):
            return
        file = self.area / row["relpath"] / row["stored_name"]
        if file.is_file():
            ledger.record(row, Placed(1, file.stat().st_size, sha256(file)), late=True)

    def _report(self, done: int) -> None:
        """Log a progress line every 200 objects and after the last one."""
        if done % 200 == 0 or done == self.total:
            elapsed = time.time() - self.started
            counts = self.counts
            self.log(
                f"[{done}/{self.total}] ok={counts['ok']} skipped={counts['skipped']} "
                f"failed={counts['failed']} stopped={counts['stopped']} "
                f"{self.placed_bytes / 1e9:.1f} GB in {elapsed / 3600:.2f} h "
                f"({self.placed_bytes / 1e6 / max(elapsed, 1):.1f} MB/s)"
            )

    def result(self, shard: Path, failed_list: Path | None) -> dict[str, Any]:
        """What run_shard returns."""
        return {
            "shard": shard.name,
            "release": self.fetcher.release,
            "objects": self.total,
            **self.counts,
            "bytes": self.placed_bytes,
            "seconds": round(time.time() - self.started, 1),
            "failed_list": str(failed_list) if failed_list is not None else None,
        }


# ----------------------------------------------------------------------
# One shard
# ----------------------------------------------------------------------


def run_shard(
    shard: Path,
    area: Path,
    fetcher: Fetcher,
    *,
    workers: int = WORKERS,
    retries: int = RETRIES,
    limit: int | None = None,
    log: Log = print,
    stop: threading.Event | None = None,
    only: set[str] | None = None,
) -> dict[str, Any]:
    """Download one shard into area (images/ or companions/<source>/).

    Args:
        shard: <manifest>/shard_NNN.csv.
        area: the folder relpaths start from.
        fetcher: the source's fetcher.
        workers: objects downloaded in parallel.
        retries: attempts per object.
        limit: place only the first N objects of the shard, for a pilot run.
        log: where progress lines go.
        stop: an event that the shards of one run share. Once it is set (by SIGTERM or an access
            refusal), no new object starts.
        only: place only these object ids. `radget import` uses it to place one file.

    Returns:
        The counts (ok, skipped, failed, stopped), the bytes, the seconds and the path of the
        failed list, if there is one. The list also keeps the objects that an earlier run failed
        and this one did not try.
    """
    summary = manifests.read_summary(shard.parent)
    manifests.check_shard(shard, summary)
    stop = stop or threading.Event()
    previous = None
    # Slurm sends SIGTERM at the time limit and on scancel
    with contextlib.suppress(ValueError):  # ValueError: not the main thread
        previous = signal.signal(signal.SIGTERM, lambda *_: stop.set())
    try:
        return _run(
            shard=shard,
            area=area,
            fetcher=fetcher,
            summary=summary,
            stop=stop,
            workers=workers,
            retries=retries,
            limit=limit,
            log=log,
            only=only,
        )
    finally:
        finish = getattr(fetcher, "finish", None)
        if finish is not None:
            finish()
        if previous is not None:
            signal.signal(signal.SIGTERM, previous)


def _run(
    shard: Path,
    area: Path,
    fetcher: Fetcher,
    summary: dict[str, Any],
    stop: threading.Event,
    *,
    workers: int,
    retries: int,
    limit: int | None,
    log: Log,
    only: set[str] | None,
) -> dict[str, Any]:
    """Place the chosen rows of a checked shard, and write the ledger and the failed list."""
    manifest_dir = shard.parent
    rows = manifests.read_csv(shard)
    untried = {_listed_id(fetcher, row) for row in rows}
    rows = _chosen(rows, only, limit)
    _plan(fetcher, rows, area, stop)
    folder = ledger_dir(manifest_dir)
    folder.mkdir(exist_ok=True)
    ledger_path = folder / shard.with_suffix(".tsv").name
    failed_path = folder / shard.with_suffix(FAILED_SUFFIX).name
    new_ledger = not ledger_path.exists()
    recorded: set[str] = set()
    if "sha256" in fetcher.ledger_header:
        recorded = set(ledger_checksums(manifest_dir))
    run = _ShardRun(
        area=area,
        fetcher=fetcher,
        stop=stop,
        log=log,
        total=len(rows),
        untried=untried,
        recorded=recorded,
        started=time.time(),
    )
    log(
        f"{shard.name}: {run.total} objects, release {fetcher.release}, manifest commit "
        f"{summary.get('repo_commit', 'unknown')}, -> {area}"
    )
    with open(ledger_path, "a", encoding="utf-8", newline="\n") as fh:
        ledger = Ledger(fh, fetcher)
        if new_ledger:
            ledger.write(fetcher.ledger_header)
        run.place_all(rows, ledger, workers=workers, retries=retries)
    listed = write_failed_list(
        failed_path, header=fetcher.failed_header, failures=run.failures, untried=run.untried
    )
    if listed:
        log(f"{listed} failed objects listed in {failed_path}; rerun this shard to retry them")
    if stop.is_set():
        log(
            "stopped early (SIGTERM, or access was refused): rerun to continue; "
            "finished objects are kept"
        )
    log(f"done: {run.counts}")
    return run.result(shard, failed_path if listed else None)
