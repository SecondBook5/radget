"""Download every object of one manifest shard, the same way for every source.

Safe to rerun at any time:
  * each object downloads into <folder>.partial and is checked (file count and exact bytes, and the
    checksum where the source gives one). Only then is it renamed into place in one step and its write
    permission removed, so a finished object folder is never altered.
  * an object whose final folder exists is skipped; leftover .partial folders are redone, except that a
    fetcher that resumes (resumable = True: a single file from a server that serves byte ranges, such as
    Zenodo) keeps its partial file between attempts and runs, and asks only for the rest.
  * a source that asks radget to slow down (HTTP 429 or 503 with Retry-After) is waited for at least as
    long before the next attempt.
  * every completed object is appended to ledger/shard_NNN.tsv in the manifest folder (id, release,
    files, bytes, UTC time, Slurm job, and for single files their sha256) by the thread that placed it,
    right after the rename, so it can always be shown which release and run each object came from.
  * any error while fetching one object is recorded as that object's failure; an access refusal (HTTP
    401 or 403) stops the shard, since every other object would be refused too. SIGTERM (Slurm's time
    limit, scancel) and Ctrl-C let running objects finish and start no new one.
  * the shard's sha256 must match summary.json, so a rebuilt or edited manifest can't be mixed into a
    running download.
"""

from __future__ import annotations

import contextlib
import os
import shutil
import signal
import stat
import threading
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

from radget import http, manifests, provenance
from radget.errors import AccessRefused, RateLimited, Stopped
from radget.hashing import make_read_only, sha256

Log = Callable[[str], None]


class TransferFailed(Exception):
    """One attempt at one object failed; the message says how (no identifiers).

    retry=False marks a failure that another attempt would repeat (a checksum that differs from a pin);
    wait is the least time, in seconds, the source asked for before another attempt.
    """

    def __init__(self, message: str, *, retry: bool = True, wait: float = 0.0) -> None:
        super().__init__(message)
        self.retry = retry
        self.wait = wait

    @classmethod
    def of(cls, e: Exception) -> TransferFailed:
        """The failure of one attempt from a source's error (keeping the wait a rate limit asks for)."""
        return cls(str(e), wait=e.retry_after if isinstance(e, RateLimited) else 0.0)


def stored_path(row: dict[str, str], part: Path) -> Path:
    """Where a manifest row's file is written: part/<stored_name>.

    Raises:
        TransferFailed: the name is a path that leads out of part (or is empty), so nothing is written.
    """
    dest = part / row["stored_name"]
    if dest.resolve().parent != part.resolve():
        raise TransferFailed("the manifest's stored_name is not a plain file name", retry=False)
    return dest


@dataclass(frozen=True)
class Placed:
    """What a fetcher put into the .partial folder."""

    files: int
    bytes: int
    sha256: str = ""


class Fetcher(Protocol):
    """How one source fetches one manifest row into a folder.

    One that gets several objects in one transfer also has plan(rows, area, stop), called with the objects a
    run is about to fetch, and finish(), called when the run ends, however it ends.
    """

    release: str
    ledger_header: tuple[str, ...]
    failed_header: tuple[str, ...]

    def fetch(self, row: dict[str, str], part: Path) -> Placed:
        """Fill part (an empty folder) with the object; raise TransferFailed if it does not check out."""
        ...

    def ledger_row(self, row: dict[str, str], placed: Placed, now: str, job: str) -> tuple[str, ...]:
        """The ledger line for a completed object."""
        ...

    def failed_row(self, row: dict[str, str], error: str) -> tuple[str, ...]:
        """The failed-list line for an object that could not be fetched."""
        ...


def slurm_job() -> str:
    """<job>_<task> of the running Slurm array task, <job> of a plain job, or none."""
    job = os.environ.get("SLURM_ARRAY_JOB_ID", os.environ.get("SLURM_JOB_ID", "none"))
    return f"{job}_{os.environ.get('SLURM_ARRAY_TASK_ID', '')}".rstrip("_")


Record = Callable[[dict[str, str], Placed], None]


def place(
    row: dict[str, str], area: Path, fetcher: Fetcher, retries: int, stop: threading.Event, record: Record
) -> tuple[str, Placed | None, str]:
    """Fetch one object into area/<relpath>; returns (status, what was placed, error).

    record(row, placed) writes the ledger line; it is called right after the object is renamed into place.
    """
    final = area / row["relpath"]
    if final.is_dir():
        return "skipped", None, ""
    if stop.is_set():
        return "stopped", None, ""
    part = final.with_name(final.name + ".partial")
    resumes = bool(getattr(fetcher, "resumable", False))
    err = ""
    for attempt in range(1, retries + 1):
        prepare(part, row.get("stored_name", "") if resumes else "")
        wait = float(min(60, 5 * attempt))
        try:
            placed = fetcher.fetch(row, part)
        except Stopped:
            shutil.rmtree(part, ignore_errors=True)
            return "stopped", None, ""
        except AccessRefused as e:
            stop.set()  # the credentials or the access tier are wrong for every object, not just this one
            err = str(e)
            break
        except TransferFailed as e:
            err = str(e)
            wait = max(wait, e.wait)
            if not e.retry:
                break
        except Exception as e:  # any other error is this object's failure, never a lost ledger line
            err = f"{type(e).__name__}: {e}"
        else:
            os.rename(part, final)
            make_read_only(final)
            record(row, placed)
            return "ok", placed, ""
        if stop.is_set() or attempt == retries:
            break
        time.sleep(wait)
    if not resumes:
        shutil.rmtree(part, ignore_errors=True)
    return "failed", None, err


def prepare(part: Path, keep: str) -> None:
    """An empty .partial folder; with keep (a resumable file), only that file and the note of its version stay."""
    if not keep or not part.is_dir():
        shutil.rmtree(part, ignore_errors=True)
        part.mkdir(parents=True)
        return
    for entry in part.iterdir():
        if entry.name not in (keep, http.version_file(part / keep).name):
            if entry.is_dir() and not entry.is_symlink():
                shutil.rmtree(entry)
            else:
                entry.unlink()


def mismatched(mdir: Path) -> set[str]:
    """The object ids the manifest's last verification listed as mismatch (its incomplete.csv)."""
    path = mdir / "incomplete.csv"
    if not path.exists():
        return set()
    return {
        r.get("object_id") or r.get("crdc_series_uuid", "")
        for r in manifests.read_csv(path)
        if r["status"] == "mismatch"
    }


def clear_mismatched(
    mdir: Path, area: Path, candidates: set[str], *, shard: int | None = None, log: Log = print
) -> list[str]:
    """Remove placed objects among candidates that still do not match the manifest, so they are placed again.

    Each candidate (of one shard, or of all) is checked deep first; only a folder that still does not match
    is made writable and removed, and the removal is recorded in ledger/removed.tsv (object id, release,
    time, Slurm job, why). This is what `radget download --refetch-mismatched` and a repeated `radget import`
    do on request: a finished object is otherwise never altered.
    """
    from radget.verify import check, expect, ledger_checksums

    if not candidates:
        return []
    summary = manifests.read_summary(mdir)
    idc = manifests.is_idc(summary)
    id_col = "crdc_series_uuid" if idc else "object_id"
    release = summary["idc_data_version"] if idc else summary["release"]
    recorded = {} if idc else ledger_checksums(mdir)
    if shard is None:
        rows = list(manifests.rows(mdir, summary))
    else:
        path = mdir / manifests.shard_name(shard)
        manifests.check_shard(path, summary)
        rows = manifests.read_csv(path)
    removed = []
    for row in rows:
        oid = row[id_col]
        if oid not in candidates:
            continue
        folder = area / row["relpath"]
        status, note = check(folder, expect(row, idc, recorded), deep=True)
        if status != "mismatch":
            continue
        for entry in [folder, *folder.rglob("*")]:
            if not entry.is_symlink():
                os.chmod(entry, entry.stat().st_mode | stat.S_IWUSR)
        shutil.rmtree(folder)
        (mdir / "ledger").mkdir(exist_ok=True)
        record = mdir / "ledger" / "removed.tsv"
        new = not record.exists()
        with open(record, "a") as fh:
            if new:
                fh.write("object_id\trelease\tremoved_utc\tslurm_job\treason\n")
            fh.write(f"{oid}\t{release}\t{provenance.utc_now()}\t{slurm_job()}\tmismatch: {note}\n")
        log(f"removed {oid}: it does not match the manifest ({note}); it is placed again")
        removed.append(oid)
    return removed


def run_shard(
    shard: Path,
    area: Path,
    fetcher: Fetcher,
    *,
    workers: int = 8,
    retries: int = 3,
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
        limit: only the first N objects of the shard (pilot).
        log: where progress lines go.
        stop: an event shared by the shards of one run; once set (SIGTERM, an access refusal), no new
            object starts.
        only: only these object ids (radget import places one file of a manifest).

    Returns:
        Counts (ok, skipped, failed, stopped), bytes, seconds and the failed-list path if any. The list keeps
        the objects an earlier run failed and this one did not try (limit, only, or a stop).
    """
    mdir = shard.parent
    summary = manifests.read_summary(mdir)
    manifests.check_shard(shard, summary)
    stop = stop or threading.Event()
    previous = None
    with contextlib.suppress(ValueError):  # ValueError: not the main thread
        previous = signal.signal(signal.SIGTERM, lambda *_: stop.set())  # Slurm time limit / scancel
    try:
        return _run(
            shard, area, fetcher, summary, stop, workers=workers, retries=retries, limit=limit, log=log, only=only
        )
    finally:
        finish = getattr(fetcher, "finish", None)
        if finish is not None:
            finish()
        if previous is not None:
            signal.signal(signal.SIGTERM, previous)


def _late_checksum(row: dict[str, str], area: Path, fetcher: Fetcher, recorded: set[str]) -> Placed | None:
    """The checksum of a placed file whose only checksum would be the ledger's, if its line is missing.

    That happens only when a process was killed between the rename and the ledger write. The file is hashed
    now and its ledger line marked recorded_late, so deep verification has a checksum to compare.
    """
    if "sha256" not in fetcher.ledger_header or not row.get("stored_name") or row["object_id"] in recorded:
        return None
    if row.get("md5") or row.get("sha256"):
        return None
    f = area / row["relpath"] / row["stored_name"]
    return Placed(1, f.stat().st_size, sha256(f)) if f.is_file() else None


def _still_failed(path: Path, untried: set[str]) -> list[str]:
    """The lines of an earlier run's failed list about objects that this run did not try."""
    if not path.exists():
        return []
    return [line for line in path.read_text().splitlines()[1:] if line.split("\t")[0] in untried]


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
    only: set[str] | None = None,
) -> dict[str, Any]:
    from radget.verify import ledger_checksums

    mdir = shard.parent
    rows = manifests.read_csv(shard)

    def object_id(row: dict[str, str]) -> str:
        return fetcher.failed_row(row, "")[0]

    untried = {object_id(r) for r in rows}
    if only is not None:
        rows = [r for r in rows if r["object_id"] in only]
    rows = rows[:limit] if limit else rows
    plan = getattr(fetcher, "plan", None)
    if plan is not None:
        plan([r for r in rows if not (area / r["relpath"]).is_dir()], area, stop)
    (mdir / "ledger").mkdir(exist_ok=True)
    ledger_path = mdir / "ledger" / shard.with_suffix(".tsv").name
    failed_path = mdir / "ledger" / shard.with_suffix(".failed.tsv").name
    new_ledger = not ledger_path.exists()
    recorded = set(ledger_checksums(mdir)) if "sha256" in fetcher.ledger_header else set()
    job = slurm_job()
    total = len(rows)
    counts = {"ok": 0, "skipped": 0, "failed": 0, "stopped": 0}
    got = 0
    failures: list[tuple[str, ...]] = []
    t0 = time.time()
    lock = threading.Lock()
    log(
        f"{shard.name}: {total} objects, release {fetcher.release}, manifest commit "
        f"{summary.get('repo_commit', 'unknown')}, -> {area}"
    )
    with open(ledger_path, "a") as ledger:
        if new_ledger:
            ledger.write("\t".join(fetcher.ledger_header) + "\n")
            ledger.flush()

        def record(row: dict[str, str], placed: Placed, late: bool = False) -> None:
            line = fetcher.ledger_row(row, placed, provenance.utc_now(), f"{job}:recorded_late" if late else job)
            with lock:
                ledger.write("\t".join(line) + "\n")
                ledger.flush()

        with ThreadPoolExecutor(max_workers=workers) as pool:
            try:
                futs = {pool.submit(place, r, area, fetcher, retries, stop, record): r for r in rows}
                for i, fut in enumerate(as_completed(futs), 1):
                    row = futs[fut]
                    try:
                        status, placed, err = fut.result()
                    except Exception as e:  # placing failed after the fetch (rename, permissions, ledger)
                        stop.set()
                        status, placed, err = "failed", None, f"{type(e).__name__}: {e}"
                    counts[status] += 1
                    if status != "stopped":
                        untried.discard(object_id(row))
                    if status == "ok" and placed is not None:
                        got += placed.bytes
                    elif status == "skipped":
                        late = _late_checksum(row, area, fetcher, recorded)
                        if late is not None:
                            record(row, late, late=True)
                    elif status == "failed":
                        failures.append(fetcher.failed_row(row, err))
                        log(f"FAILED {failures[-1][0]}: {err}")
                    if i % 200 == 0 or i == total:
                        el = time.time() - t0
                        log(
                            f"[{i}/{total}] ok={counts['ok']} skipped={counts['skipped']} failed={counts['failed']} "
                            f"stopped={counts['stopped']} {got / 1e9:.1f} GB in {el / 3600:.2f} h "
                            f"({got / 1e6 / max(el, 1):.1f} MB/s)"
                        )
            except KeyboardInterrupt:
                stop.set()
                log("interrupted: objects being fetched finish first, and no new one starts; rerun to continue")
                raise
    listed = _still_failed(failed_path, untried) + ["\t".join(f) for f in failures]
    if listed:
        with open(failed_path, "w") as fh:
            fh.writelines(line + "\n" for line in ["\t".join(fetcher.failed_header), *listed])
        log(f"{len(listed)} failed objects listed in {failed_path}; rerun this shard to retry them")
    elif failed_path.exists():
        failed_path.unlink()
    if stop.is_set():
        log("stopped early (SIGTERM, or access was refused): rerun to continue; finished objects are kept")
    log(f"done: {counts}")
    return {
        "shard": shard.name,
        "release": fetcher.release,
        "objects": total,
        **counts,
        "bytes": got,
        "seconds": round(time.time() - t0, 1),
        "failed_list": str(failed_path) if listed else None,
    }
