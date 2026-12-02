"""Manifests of single-file sources, the generic transfer loop and their verification."""

import hashlib
import json
import stat
from pathlib import Path

import pytest

from radget import manifests, provenance, transfer
from radget.errors import IntegrityError, RadgetError
from radget.transfer import Placed, TransferFailed
from radget.verify import verify_manifest
from tests import fake_index


def row(k, payload, group="files", md5=True, sha=False):
    oid = f"00000000-0000-4000-8000-{k:012d}"
    return {
        "object_id": oid,
        "relpath": f"acc/{group}/{oid[:2]}/{oid}",
        "stored_name": oid + ".txt",
        "group": group,
        "files": 1,
        "bytes": len(payload),
        "md5": hashlib.md5(payload).hexdigest() if md5 else "",
        "sha256": hashlib.sha256(payload).hexdigest() if sha else "",
        "url": f"https://example.invalid/{k}",
        "version": "r1",
        "licence": "CC0",
    }


PAYLOADS = [b"alpha\n", b"bravo bravo\n", b"charlie\n"]


class FakeFetcher:
    """Writes the expected payload; fails for ids listed in bad."""

    ledger_header = ("object_id", "release", "files", "bytes", "completed_utc", "slurm_job", "sha256")
    failed_header = ("object_id", "group", "error")

    def __init__(self, payloads, bad=()):
        self.release = "r1"
        self.payloads = payloads
        self.bad = set(bad)
        self.calls = 0

    def fetch(self, r, part: Path) -> Placed:
        self.calls += 1
        if r["object_id"] in self.bad:
            raise TransferFailed("simulated")
        data = self.payloads[r["object_id"]]
        (part / r["stored_name"]).write_bytes(data)
        return Placed(1, len(data), hashlib.sha256(data).hexdigest())

    def ledger_row(self, r, placed, now, job):
        return (r["object_id"], self.release, "1", str(placed.bytes), now, job, placed.sha256)

    def failed_row(self, r, error):
        return (r["object_id"], r["group"], error)


@pytest.fixture
def built(tmp_path):
    rows = [row(k, p, md5=k != 2) for k, p in enumerate(PAYLOADS)]
    with fake_index.fixed_provenance():
        summary = manifests.build(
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
            private_tables={
                "cases.csv": [{"accession": "acc", "patient_key": "P1", "case_id": "c1", "sample_ids": "s1"}]
            },
        )
    return tmp_path, rows, summary


def test_build_writes_private_shards_and_counts(built):
    tmp, rows, summary = built
    mdir = tmp / "m"
    assert sorted(p.name for p in mdir.iterdir()) == ["cases.csv", "shard_000.csv", "shard_001.csv", "summary.json"]
    for name in ("shard_000.csv", "shard_001.csv", "cases.csv"):
        assert stat.S_IMODE((mdir / name).stat().st_mode) == 0o600
    assert summary["schema"] == "radget.manifest/1"
    assert (summary["objects"], summary["files"], summary["bytes"]) == (3, 3, sum(map(len, PAYLOADS)))
    assert summary["by_group"] == {"files": {"objects": 3, "files": 3, "bytes": sum(map(len, PAYLOADS))}}
    assert len(list(manifests.rows(mdir, summary))) == 3
    with pytest.raises(RadgetError, match="--force"):
        manifests.build(mdir, rows, shards=1, summary={})
    with pytest.raises(RadgetError, match="duplicate"):
        manifests.build(tmp / "n", rows + rows[:1], shards=1, summary={})
    with pytest.raises(RadgetError, match="shards"):
        manifests.build(tmp / "n", rows, shards=4, summary={})


def test_changed_or_extra_shards_are_refused(built):
    tmp, _, summary = built
    mdir = tmp / "m"
    (mdir / "shard_002.csv").write_text("")
    with pytest.raises(IntegrityError, match="differ"):
        manifests.check_shards(mdir, summary)
    (mdir / "shard_002.csv").unlink()
    with open(mdir / "shard_001.csv", "a") as fh:
        fh.write("x\n")
    with pytest.raises(IntegrityError, match="changed"):
        manifests.check_shards(mdir, summary)


def test_latest_manifest(tmp_path):
    for rel, when in (("2026-01-01", "2026-01-01T00:00:00Z"), ("2026-02-01", "2026-02-01T00:00:00Z")):
        (tmp_path / rel).mkdir()
        (tmp_path / rel / "summary.json").write_text(json.dumps({"created_utc": when}))
    assert manifests.latest(tmp_path).name == "2026-02-01"
    assert manifests.latest(tmp_path / "none") is None


def run_all(tmp, fetcher, **kw):
    area = tmp / "area"
    return area, [
        transfer.run_shard(
            tmp / "m" / f"shard_{k:03d}.csv", area, fetcher, workers=2, retries=2, log=lambda _: None, **kw
        )
        for k in (0, 1)
    ]


def test_transfer_verify_and_ledger_checksums(built, monkeypatch):
    tmp, rows, _ = built
    monkeypatch.setattr("time.sleep", lambda _: None)
    by_id = {r["object_id"]: p for r, p in zip(rows, PAYLOADS, strict=True)}
    area, results = run_all(tmp, FakeFetcher(by_id))
    assert sum(r["ok"] for r in results) == 3
    for r in rows:
        folder = area / r["relpath"]
        assert (folder / r["stored_name"]).read_bytes() == by_id[r["object_id"]]
        assert not folder.stat().st_mode & stat.S_IWUSR
    ledger = (tmp / "m" / "ledger" / "shard_000.tsv").read_text().splitlines()
    assert ledger[0] == "object_id\trelease\tfiles\tbytes\tcompleted_utc\tslurm_job\tsha256"
    report = verify_manifest(tmp / "m", area, dataset="toy", deep=True, log=lambda _: None)
    assert report["passed"] and report["check"] == "deep (files, sizes and checksums)"
    assert report["schema"] == "radget.verification/1" and report["source"] == "geo"

    no_md5 = next(r for r in rows if not r["md5"])  # its sha256 comes from the ledger
    target = area / no_md5["relpath"] / no_md5["stored_name"]
    target.parent.chmod(0o755)
    target.chmod(0o644)
    target.write_bytes(b"X" * len(by_id[no_md5["object_id"]]))
    report = verify_manifest(tmp / "m", area, dataset="toy", deep=True, log=lambda _: None)
    assert (report["passed"], report["mismatch"]) == (False, 1)
    assert "sha256 differs" in (tmp / "m" / "incomplete.csv").read_text()
    assert verify_manifest(tmp / "m", area, dataset="toy", log=lambda _: None)["passed"]  # sizes still match


def test_failed_objects_are_listed_cleaned_and_retried(built, monkeypatch):
    tmp, rows, _ = built
    monkeypatch.setattr("time.sleep", lambda _: None)
    by_id = {r["object_id"]: p for r, p in zip(rows, PAYLOADS, strict=True)}
    bad = rows[0]["object_id"]
    fetcher = FakeFetcher(by_id, bad=[bad])
    area, results = run_all(tmp, fetcher)
    assert sum(r["failed"] for r in results) == 1
    failed = next((tmp / "m" / "ledger").glob("*.failed.tsv")).read_text().splitlines()
    assert failed[0] == "object_id\tgroup\terror" and failed[1].startswith(bad)
    assert not list(area.glob("**/*.partial"))
    report = verify_manifest(tmp / "m", area, dataset="toy", log=lambda _: None)
    assert (report["passed"], report["missing"]) == (False, 1)
    area, results = run_all(tmp, FakeFetcher(by_id))  # a rerun skips the finished ones
    assert sum(r["skipped"] for r in results) == 2 and sum(r["ok"] for r in results) == 1
    assert not list((tmp / "m" / "ledger").glob("*.failed.tsv"))


def test_limit_only_fetches_the_first_objects(built):
    tmp, rows, _ = built
    by_id = {r["object_id"]: p for r, p in zip(rows, PAYLOADS, strict=True)}
    _, results = run_all(tmp, FakeFetcher(by_id), limit=1)
    assert sum(r["objects"] for r in results) == 2


def test_partial_folder_is_reported(built):
    tmp, rows, _ = built
    area = tmp / "area"
    (area / (rows[0]["relpath"] + ".partial")).mkdir(parents=True)
    verify_manifest(tmp / "m", area, dataset="toy", log=lambda _: None)
    assert "partial folder left over" in (tmp / "m" / "incomplete.csv").read_text()
