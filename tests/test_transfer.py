"""The transfer loop's failure paths: interruption, refusals, unexpected errors, lost ledger lines."""

import errno
import hashlib
import os
import signal
import sys
import threading
from pathlib import Path

import pytest

from radget import parallel, provenance
from radget.cohort import manifests, pipeline
from radget.errors import AccessRefused, Stopped
from radget.fetching import locking, placement, refetch, transfer
from radget.fetching.placement import Placed, TransferFailed
from radget.fetching.verification import ledger_checksums, verify_manifest
from tests import fake_index

PAYLOADS = [f"object {k}\n".encode() * (k + 1) for k in range(6)]


def row(k, payload):
    oid = f"00000000-0000-4000-8000-{k:012d}"
    return {
        "object_id": oid,
        "relpath": f"acc/files/{oid[:2]}/{oid}",
        "stored_name": oid + ".txt",
        "group": "files",
        "files": 1,
        "bytes": len(payload),
        "md5": "",  # like GEO: the only checksum is the sha256 recorded in the ledger
        "sha256": "",
        "url": f"https://example.invalid/{k}",
        "version": "r1",
        "licence": "CC0",
    }


class Fetcher:
    """Writes each payload; behaviour per row index: an exception to raise, or a callable to run first."""

    ledger_header = (
        "object_id",
        "release",
        "files",
        "bytes",
        "completed_utc",
        "slurm_job",
        "sha256",
    )
    failed_header = ("object_id", "group", "error")

    def __init__(self, rows, actions=None):
        self.release = "r1"
        self.index = {r["object_id"]: k for k, r in enumerate(rows)}
        self.actions = actions or {}
        self.calls: dict[int, int] = {}
        self.lock = threading.Lock()

    def fetch(self, r, part: Path) -> Placed:
        k = self.index[r["object_id"]]
        with self.lock:
            self.calls[k] = self.calls.get(k, 0) + 1
        action = self.actions.get(k)
        if isinstance(action, BaseException):
            raise action
        if callable(action):
            action()
        data = PAYLOADS[k]
        (part / r["stored_name"]).write_bytes(data)
        return Placed(1, len(data), hashlib.sha256(data).hexdigest())

    def ledger_row(self, r, placed, now, job):
        return (r["object_id"], self.release, "1", str(placed.bytes), now, job, placed.sha256)

    def failed_row(self, r, error):
        return (r["object_id"], r["group"], error)


@pytest.fixture
def shards(tmp_path, monkeypatch):
    """Six single-file objects in two shards; returns (manifest folder, rows, area)."""
    monkeypatch.setattr("time.sleep", lambda _: None)
    rows = [row(k, p) for k, p in enumerate(PAYLOADS)]
    with fake_index.fixed_provenance():
        manifests.build(
            tmp_path / "m",
            rows,
            shards=2,
            summary={
                "dataset": "toy",
                "source": "geo",
                "release": "r1",
                "created_utc": provenance.utc_now(),
                "repo_commit": "x",
            },
        )
    return tmp_path / "m", rows, tmp_path / "area"


def shard_rows(mdir, k):
    return manifests.read_csv(mdir / manifests.shard_name(k))


def run(mdir, area, fetcher, k=0, **kw):
    return transfer.run_shard(
        mdir / manifests.shard_name(k), area, fetcher, log=lambda _: None, **kw
    )


def ledger_ids(mdir, k=0):
    lines = (mdir / "ledger" / f"shard_{k:03d}.tsv").read_text().splitlines()[1:]
    return [line.split("\t")[0] for line in lines]


def test_an_access_refusal_stops_the_shard_and_keeps_the_ledger(shards):
    mdir, rows, area = shards
    mine = shard_rows(mdir, 0)
    second = rows.index(next(r for r in rows if r["object_id"] == mine[1]["object_id"]))
    fetcher = Fetcher(
        rows, {second: AccessRefused("https://example.invalid refused access (HTTP 403)")}
    )
    result = run(mdir, area, fetcher, workers=1, retries=3)
    assert (result["ok"], result["failed"], result["stopped"]) == (1, 1, len(mine) - 2)
    assert fetcher.calls[second] == 1  # not retried
    assert ledger_ids(mdir) == [mine[0]["object_id"]]
    assert "HTTP 403" in (mdir / "ledger" / "shard_000.failed.tsv").read_text()
    assert not list(area.glob("**/*.partial"))


def test_any_other_error_fails_only_that_object(shards):
    mdir, rows, area = shards
    mine = shard_rows(mdir, 0)
    bad = rows.index(next(r for r in rows if r["object_id"] == mine[0]["object_id"]))
    fetcher = Fetcher(rows, {bad: OSError("disk hiccup")})
    result = run(mdir, area, fetcher, workers=2, retries=2)
    assert (result["ok"], result["failed"], result["stopped"]) == (len(mine) - 1, 1, 0)
    assert fetcher.calls[bad] == 2  # retried like any transfer failure
    assert sorted(ledger_ids(mdir)) == sorted(r["object_id"] for r in mine[1:])
    assert "OSError: disk hiccup" in (mdir / "ledger" / "shard_000.failed.tsv").read_text()
    report = verify_manifest(mdir, area, dataset="toy", deep=True, log=lambda _: None)
    done = len(mine) - 1  # shard 1 has not run yet
    assert (report["complete"], report["missing"], report["mismatch"]) == (
        done,
        len(rows) - done,
        0,
    )


def test_a_failure_that_would_repeat_is_not_retried(shards):
    mdir, rows, area = shards
    k = rows.index(next(r for r in rows if r["object_id"] == shard_rows(mdir, 0)[0]["object_id"]))
    fetcher = Fetcher(rows, {k: TransferFailed("sha256 differs from the pin", retry=False)})
    run(mdir, area, fetcher, workers=1, retries=3)
    assert fetcher.calls[k] == 1


def test_a_run_over_part_of_a_shard_keeps_the_rest_of_its_failed_list(shards):
    """A pilot, an import or a run that was stopped says nothing about the objects it did not try."""
    mdir, rows, area = shards
    mine = [r["object_id"] for r in shard_rows(mdir, 0)]
    index = {r["object_id"]: k for k, r in enumerate(rows)}
    path = mdir / "ledger" / "shard_000.failed.tsv"

    def failing(*which):
        return Fetcher(rows, {index[mine[k]]: OSError(f"try {k}") for k in which})

    def listed():
        return (
            [line.split("\t")[0] for line in path.read_text().splitlines()[1:]]
            if path.exists()
            else []
        )

    assert run(mdir, area, failing(0, 2), workers=1, retries=1)["failed"] == 2
    assert listed() == [mine[0], mine[2]]
    result = run(
        mdir, area, failing(1, 2), workers=1, retries=1, limit=1
    )  # a pilot of the first object, which works
    assert result["ok"] == 1 and listed() == [mine[2]] and result["failed_list"] == str(path)
    run(mdir, area, failing(), workers=1, retries=1, limit=2)  # nothing new to say about the third
    assert listed() == [mine[2]]
    stop = threading.Event()
    stop.set()
    run(mdir, area, failing(), workers=1, retries=1, stop=stop)  # stopped before it tried the third
    assert listed() == [mine[2]]
    (again,) = [r for r in shard_rows(mdir, 0) if r["object_id"] == mine[2]]
    run(
        mdir, area, failing(2), workers=1, retries=1, only={again["object_id"]}
    )  # as an import places one file
    assert listed() == [mine[2]]  # once, with this run's error
    path.write_text(
        path.read_text() + "not-in-this-shard\tfiles\told\n"
    )  # as after a rebuild of the manifest
    run(mdir, area, failing(), workers=1, retries=1, only={mine[2]})
    assert not path.exists()


@pytest.mark.skipif(
    sys.platform == "win32",
    reason="Windows delivers no SIGTERM to a running program: os.kill, Task Manager and taskkill /F "
    "end it at once",
)
def test_sigterm_finishes_running_objects_starts_no_new_one_and_a_rerun_resumes(shards):
    mdir, rows, area = shards
    mine = shard_rows(mdir, 0)
    first = rows.index(next(r for r in rows if r["object_id"] == mine[0]["object_id"]))

    stop = threading.Event()

    def term():  # as Slurm does at the time limit; the handler runs in the main thread
        os.kill(os.getpid(), signal.SIGTERM)
        # Wait for the handler itself (time.sleep is stubbed out here): only it sets the run's stop event.
        assert stop.wait(10), "the SIGTERM handler did not run"

    marker = signal.getsignal(signal.SIGTERM)
    result = run(mdir, area, Fetcher(rows, {first: term}), workers=1, retries=1, stop=stop)
    assert signal.getsignal(signal.SIGTERM) is marker  # the previous handler is back
    assert (result["ok"], result["stopped"], result["failed"]) == (1, len(mine) - 1, 0)
    assert ledger_ids(mdir) == [mine[0]["object_id"]]
    assert not list(area.glob("**/*.partial"))
    result = run(mdir, area, Fetcher(rows), workers=2, retries=1)
    assert (result["skipped"], result["ok"], result["stopped"]) == (1, len(mine) - 1, 0)
    assert sorted(ledger_ids(mdir)) == sorted(r["object_id"] for r in mine)


def test_ctrl_c_finishes_running_objects_and_starts_no_new_one(shards, monkeypatch):
    mdir, rows, area = shards
    mine = shard_rows(mdir, 0)
    first = rows.index(next(r for r in rows if r["object_id"] == mine[0]["object_id"]))
    stop = threading.Event()
    waiting = threading.Event()
    wait = parallel.wait

    def wait_after_the_threads_start(*args, **kwargs):
        waiting.set()
        return wait(*args, **kwargs)

    monkeypatch.setattr(parallel, "wait", wait_after_the_threads_start)

    def interrupt():
        # A person's Ctrl-C arrives while objects download, not while their threads are starting.
        assert waiting.wait(10), "the run never waited for its objects"
        if sys.platform == "win32":  # there os.kill ends the process; raising it runs the handler
            signal.raise_signal(signal.SIGINT)
        else:
            os.kill(os.getpid(), signal.SIGINT)
        assert stop.wait(10), "the run was not told to stop"

    with pytest.raises(KeyboardInterrupt):
        run(mdir, area, Fetcher(rows, {first: interrupt}), workers=1, retries=1, stop=stop)
    assert ledger_ids(mdir) == [mine[0]["object_id"]]  # the one in flight is whole, and recorded
    assert not list(area.glob("**/*.partial"))
    result = run(mdir, area, Fetcher(rows), workers=2, retries=1)
    assert (result["skipped"], result["ok"]) == (1, len(mine) - 1)


def test_an_object_its_fetcher_did_not_start_is_stopped_and_not_failed(shards):
    mdir, rows, area = shards
    mine = shard_rows(mdir, 0)
    k = rows.index(next(r for r in rows if r["object_id"] == mine[0]["object_id"]))
    fetcher = Fetcher(rows, {k: Stopped()})
    result = run(mdir, area, fetcher, workers=1)
    assert (result["stopped"], result["failed"], result["ok"]) == (1, 0, len(mine) - 1)
    assert fetcher.calls[k] == 1 and not list(area.glob("**/*.partial"))


def test_a_fetcher_is_told_of_the_run_and_of_its_end(shards):
    mdir, rows, area = shards
    said = []

    class Planner(Fetcher):
        def plan(self, planned, where, stop):
            said.append((len(planned), where, stop.is_set()))

        def finish(self):
            said.append("finished")

    run(mdir, area, Planner(rows), workers=1)
    assert said == [(len(shard_rows(mdir, 0)), area, False), "finished"]


def test_a_stopped_shard_ends_the_run(shards, monkeypatch):
    mdir, rows, area = shards
    k = rows.index(next(r for r in rows if r["object_id"] == shard_rows(mdir, 0)[0]["object_id"]))
    fetcher = Fetcher(rows, {k: AccessRefused("refused (HTTP 401)")})
    results = pipeline.run_manifest(
        mdir, area, fetcher, pipeline.Options(workers=1, retries=1), None, lambda _: None
    )
    assert len(results) == 1  # shard 1 never started
    assert not (mdir / "ledger" / "shard_001.tsv").exists()


def test_a_lost_ledger_line_is_recorded_late(shards):
    mdir, rows, area = shards
    run(mdir, area, Fetcher(rows), workers=2, retries=1)
    path = mdir / "ledger" / "shard_000.tsv"
    lines = path.read_text().splitlines()
    path.write_text(
        "\n".join(lines[:-1]) + "\n"
    )  # as if killed between the rename and the ledger write
    lost = lines[-1].split("\t")[0]
    assert lost not in ledger_checksums(mdir)
    result = run(mdir, area, Fetcher(rows), workers=2, retries=1)
    assert result["skipped"] == len(shard_rows(mdir, 0))
    last = path.read_text().splitlines()[-1].split("\t")
    assert last[0] == lost and last[5].endswith(":recorded_late")
    assert ledger_checksums(mdir)[lost] == lines[-1].split("\t")[6]


class Resumable:
    """A fetcher of one file that serves byte ranges: each attempt adds one chunk and fails until it is whole."""

    ledger_header = (
        "object_id",
        "release",
        "files",
        "bytes",
        "completed_utc",
        "slurm_job",
        "sha256",
    )
    failed_header = ("object_id", "group", "error")
    resumable = True

    def __init__(self, data, chunk):
        self.release, self.data, self.chunk, self.seen = "r1", data, chunk, []

    def fetch(self, r, part: Path) -> Placed:
        f = part / r["stored_name"]
        held = f.read_bytes() if f.exists() else b""
        self.seen.append((len(held), sorted(p.name for p in part.iterdir())))
        f.write_bytes(self.data[: len(held) + self.chunk])
        if f.stat().st_size < len(self.data):
            raise TransferFailed("cut off", wait=60)
        return Placed(1, len(self.data), hashlib.sha256(self.data).hexdigest())

    def ledger_row(self, r, placed, now, job):
        return (r["object_id"], self.release, "1", str(placed.bytes), now, job, placed.sha256)

    def failed_row(self, r, error):
        return (r["object_id"], r["group"], error)


def test_a_resumable_file_is_kept_between_attempts_and_runs_and_waits_are_honoured(
    tmp_path, monkeypatch
):
    waits = []
    monkeypatch.setattr(transfer.time, "sleep", waits.append)
    r = row(0, PAYLOADS[5])
    fetcher = Resumable(PAYLOADS[5], 20)
    status, _, err = placement.place(r, tmp_path, fetcher, 2, threading.Event(), lambda *_: None)
    assert (status, err, waits) == (
        "failed",
        "cut off",
        [60.0],
    )  # the source's wait, not 5 s; none after the last
    part = tmp_path / (r["relpath"] + ".partial")
    assert (part / r["stored_name"]).stat().st_size == 40  # kept for the next run
    (part / "stray.tmp").write_bytes(b"not ours")
    status, _, _ = placement.place(r, tmp_path, fetcher, 3, threading.Event(), lambda *_: None)
    assert (
        status == "ok" and (tmp_path / r["relpath"] / r["stored_name"]).read_bytes() == PAYLOADS[5]
    )
    assert fetcher.seen[2] == (
        40,
        [r["stored_name"]],
    )  # resumed at 40 bytes, the stray file removed
    assert not part.exists()


def test_an_object_another_run_is_fetching_is_left_alone(shards):
    """Two runs writing one .partial can join their bytes, and each would check only what it had received."""
    mdir, rows, area = shards
    first = shard_rows(mdir, 0)[0]
    final = area / first["relpath"]
    part = final.with_name(final.name + ".partial")
    part.mkdir(parents=True)
    (part / "theirs").write_text("half a file")
    fetcher = Fetcher(rows)
    with locking.held(final.with_name(final.name + ".lock")) as ours:
        assert ours
        result = run(mdir, area, fetcher)
    assert (
        result["failed"] == 1
        and (part / "theirs").read_text() == "half a file"
        and not final.exists()
    )
    assert fetcher.index[first["object_id"]] not in fetcher.calls
    assert (
        run(mdir, area, fetcher)["failed"] == 0 and final.is_dir()
    )  # once the other run has ended
    assert not list(area.rglob("*.lock"))


def test_a_folder_that_holds_other_than_was_fetched_is_not_placed(shards):
    mdir, rows, area = shards
    fetcher = Fetcher(rows)
    fetch = fetcher.fetch

    def and_then_something_else_writes(r, part):
        placed = fetch(r, part)
        with open(part / r["stored_name"], "ab") as fh:
            fh.write(b"more")
        return placed

    fetcher.fetch = and_then_something_else_writes
    result = run(mdir, area, fetcher)
    assert result["ok"] == 0 and result["failed"] == len(shard_rows(mdir, 0))
    assert not list(area.rglob("*.txt"))


def test_an_empty_object_folder_is_not_taken_for_the_object(shards):
    """A scratch purge removes files and leaves folders."""
    mdir, rows, area = shards
    fetcher = Fetcher(rows)
    run(mdir, area, fetcher)
    first = shard_rows(mdir, 0)[0]
    folder = area / first["relpath"]
    os.chmod(folder, 0o755)
    os.chmod(folder / first["stored_name"], 0o644)  # Windows removes no read-only file
    (folder / first["stored_name"]).unlink()
    os.chmod(folder, 0o555)
    again = run(mdir, area, fetcher)
    assert again["ok"] == 1 and (folder / first["stored_name"]).is_file()


def test_a_filesystem_without_locks_is_still_downloaded_to(shards, monkeypatch):
    mdir, rows, area = shards

    def no_locks(fd):
        raise OSError(errno.ENOSYS, "Function not implemented")

    monkeypatch.setattr(locking, "_lock", no_locks)
    assert run(mdir, area, Fetcher(rows))["failed"] == 0


def test_an_error_in_any_script_is_listed(shards):
    """A system's messages and folder names need not fit the code page that Windows writes text in."""
    mdir, rows, area = shards
    first = rows.index(
        next(r for r in rows if r["object_id"] == shard_rows(mdir, 0)[0]["object_id"])
    )
    said = "no access to C:/Users/\u0141ukasz/\u7814\u7a76"
    fetcher = Fetcher(rows, {first: TransferFailed(said, retry=False)})
    for _ in range(2):  # the second run reads the list of the first
        result = run(mdir, area, fetcher)
        assert result["failed"] == 1
        assert said in Path(result["failed_list"]).read_text(encoding="utf-8")


def test_a_path_longer_than_windows_allows_is_said_and_not_tried_again(shards):
    """Windows calls such a file not found, which says nothing about what to change."""
    mdir, rows, area = shards
    mine = shard_rows(mdir, 0)
    first = rows.index(next(r for r in rows if r["object_id"] == mine[0]["object_id"]))
    too_long = FileNotFoundError(errno.ENOENT, "No such file or directory", "C:/" + "x" * 300)
    fetcher = Fetcher(rows, {first: too_long})
    result = run(mdir, area, fetcher)
    said = Path(result["failed_list"]).read_text(encoding="utf-8")
    assert result["failed"] == 1
    if sys.platform == "win32":
        assert "use a shorter data root" in said and fetcher.calls[first] == 1
    else:
        assert "data root" not in said and fetcher.calls[first] == 3


def test_a_folder_path_longer_than_windows_allows_is_said(shards, monkeypatch):
    """The folder an object downloads into cannot be made: that stops the run."""
    mdir, rows, area = shards

    def cannot(part, keep):
        raise FileNotFoundError(errno.ENOENT, "No such file or directory", "C:/" + "x" * 300)

    monkeypatch.setattr(placement, "prepare", cannot)
    result = run(mdir, area, Fetcher(rows), workers=1)
    said = Path(result["failed_list"]).read_text(encoding="utf-8")
    assert ("use a shorter data root" in said) is (sys.platform == "win32")


def test_an_interrupted_refetch_removes_nothing_and_says_so(shards, monkeypatch):
    mdir, rows, area = shards
    placed = area / rows[0]["relpath"]
    placed.mkdir(parents=True)

    def interrupted(*_, **__):
        raise KeyboardInterrupt

    monkeypatch.setattr(refetch, "check", interrupted)
    said = []
    with pytest.raises(KeyboardInterrupt):
        refetch.clear_mismatched(mdir, area, {rows[0]["object_id"]}, log=said.append)
    assert placed.is_dir() and "nothing was removed" in said[0]
