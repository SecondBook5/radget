"""Manifests of single-file sources, the generic transfer loop and their verification."""

import hashlib
import json
import os
import shutil
import stat
import subprocess
import sys
from pathlib import Path
from unittest import mock

import pytest

from radget import provenance
from radget.cohort import manifests
from radget.errors import IntegrityError, RadgetError
from radget.fetching import transfer
from radget.fetching.placement import Placed, TransferFailed
from radget.fetching.verification import verify_manifest
from tests import fake_index, registry_helpers, stand_in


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
                "cases.csv": [
                    {"accession": "acc", "patient_key": "P1", "case_id": "c1", "sample_ids": "s1"}
                ]
            },
        )
    return tmp_path, rows, summary


def test_build_writes_private_shards_and_counts(built):
    tmp, rows, summary = built
    mdir = tmp / "m"
    assert sorted(p.name for p in mdir.iterdir()) == [
        "cases.csv",
        "shard_000.csv",
        "shard_001.csv",
        "summary.json",
    ]
    for name in ("shard_000.csv", "shard_001.csv", "cases.csv"):
        assert stand_in.has_mode(mdir / name, 0o600)
    assert summary["schema"] == "radget.manifest/1"
    assert (summary["objects"], summary["files"], summary["bytes"]) == (
        3,
        3,
        sum(map(len, PAYLOADS)),
    )
    assert summary["by_group"] == {
        "files": {"objects": 3, "files": 3, "bytes": sum(map(len, PAYLOADS))}
    }
    assert len(list(manifests.rows(mdir, summary))) == 3
    with pytest.raises(RadgetError, match="duplicate"):
        manifests.build(tmp / "n", rows + rows[:1], shards=1, summary={})
    with pytest.raises(RadgetError, match="shards"):
        manifests.build(tmp / "n", rows, shards=4, summary={})


def test_private_files_are_private_from_the_start(tmp_path, monkeypatch):
    """Whoever opens a file while it is written keeps it open; and some mounts ignore chmod, as here."""
    monkeypatch.setattr(os, "chmod", lambda *args, **kwargs: None)
    before = os.umask(0o022)
    try:
        mdir = tmp_path / "manifests" / "geo" / "r1"
        cases = [{"accession": "acc", "patient_key": "P1", "case_id": "c1", "sample_ids": "s1"}]
        manifests.build(
            mdir,
            [row(k, p) for k, p in enumerate(PAYLOADS)],
            shards=2,
            summary=dict.fromkeys(("dataset", "release", "created_utc", "repo_commit"), "x")
            | {"source": "geo"},
            private_tables={"cases.csv": cases},
        )
        verify_manifest(mdir, tmp_path / "area", dataset="toy", log=lambda line: None)
        idc_dir = tmp_path / "manifests" / "idc" / "v25"
        fake = fake_index.FakeClient(fake_index.standard())
        config = registry_helpers.write(
            tmp_path / "datasets.toml", tmp_path / "cohorts", registry_helpers.LUNGFAKE
        )
        fake_index.build("lungfake", fake, config=config, manifest_root=tmp_path / "manifests")
    finally:
        os.umask(before)
    private = [*mdir.glob("*.csv"), *idc_dir.glob("*.csv")]
    assert {p.name for p in private} == {
        "cases.csv",
        "incomplete.csv",
        "shard_000.csv",
        "shard_001.csv",
    }
    assert all(stand_in.has_mode(p, 0o600) for p in private)
    # The folder stays open: it also holds summary.json and the verification reports, which are counts to share.
    assert stand_in.has_mode(mdir, 0o755) and stand_in.has_mode(idc_dir, 0o755)
    assert stand_in.has_mode(mdir / "summary.json", 0o644)


def test_a_file_is_written_whole_or_not_at_all_and_through_no_planted_link(tmp_path, monkeypatch):
    path, theirs = tmp_path / "record.json", tmp_path / "theirs"
    path.write_text("old")
    theirs.write_text("theirs")
    for name in ("temporary", str(os.getpid())):  # the name of the temporary file, guessed
        (tmp_path / f"record.json.{name}.tmp").symlink_to(theirs)
    monkeypatch.setattr("secrets.token_hex", lambda n: "temporary")
    with pytest.raises(FileExistsError):
        provenance.write_text(path, "new")
    monkeypatch.undo()
    monkeypatch.setattr(os, "replace", mock.Mock(side_effect=OSError("full")))
    with pytest.raises(OSError, match="full"):
        provenance.write_text(path, "new")
    assert (
        path.read_text() == "old"
        and theirs.read_text() == "theirs"
        and len(list(tmp_path.iterdir())) == 4
    )


@pytest.mark.parametrize(
    ("source", "fetches", "replaces"),
    [
        ("tcia", "`radget download toy` fetches", "with one of only the groups now asked for"),
        ("geo", "`radget download toy --companions` fetches", "with a new one"),
    ],
)
def test_an_existing_manifest_is_kept_and_its_refusal_says_what_fetches_it(
    built, source, fetches, replaces
):
    tmp, rows, _ = built
    before = (tmp / "m" / "summary.json").read_bytes()
    with pytest.raises(RadgetError) as refused:
        manifests.build(tmp / "m", rows, shards=1, summary={"dataset": "toy", "source": source})
    text = str(refused.value)
    assert fetches in text and "--force REPLACES it" in text and replaces in text
    assert (tmp / "m" / "summary.json").read_bytes() == before


def test_changed_or_extra_shards_are_refused(built):
    tmp, _, summary = built
    mdir = tmp / "m"
    (mdir / "shard_002.csv").write_text("")
    with pytest.raises(IntegrityError, match="differ"):
        manifests.check_shards(mdir, summary)
    (mdir / "shard_002.csv").unlink()
    with open(mdir / "shard_001.csv", "a", encoding="utf-8") as fh:
        fh.write("x\n")
    with pytest.raises(IntegrityError, match="changed"):
        manifests.check_shards(mdir, summary)


def test_latest_manifest(tmp_path):
    for rel, when in (
        ("2026-01-01", "2026-01-01T00:00:00Z"),
        ("2026-02-01", "2026-02-01T00:00:00Z"),
    ):
        (tmp_path / rel).mkdir()
        (tmp_path / rel / "summary.json").write_text(json.dumps({"created_utc": when}))
    assert manifests.latest(tmp_path).name == "2026-02-01"
    assert manifests.latest(tmp_path / "none") is None


def run_all(tmp, fetcher, **kw):
    area = tmp / "area"
    return area, [
        transfer.run_shard(
            tmp / "m" / f"shard_{k:03d}.csv",
            area,
            fetcher,
            workers=2,
            retries=2,
            log=lambda _: None,
            **kw,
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
    assert verify_manifest(tmp / "m", area, dataset="toy", log=lambda _: None)[
        "passed"
    ]  # sizes still match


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


@pytest.mark.skipif(not shutil.which("git"), reason="git not found")
@pytest.mark.parametrize("name", ["project", "\u00c1d\u00e1m"])  # git writes paths in UTF-8
def test_the_commit_recorded_is_radgets_own_never_that_of_a_project_it_is_installed_in(
    tmp_path, name
):
    """git finds the repository a folder is in, which for an installed radget is whatever project holds its venv."""
    project, code = tmp_path / name, Path(provenance.__file__).parent

    def git(*args):
        env = {**os.environ, "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_SYSTEM": os.devnull}
        out = [
            "git",
            "-C",
            str(project),
            "-c",
            "user.name=x",
            "-c",
            "user.email=x@example.invalid",
            *args,
        ]
        return subprocess.run(
            out, check=True, capture_output=True, text=True, env=env
        ).stdout.strip()

    def recorded(where):
        ask = "from radget import provenance; print(provenance.repo_commit())"
        env = {**os.environ, "PYTHONPATH": str(where), "PYTHONDONTWRITEBYTECODE": "1"}
        run = subprocess.run(
            [sys.executable, "-c", ask], check=True, capture_output=True, text=True, env=env
        )
        return run.stdout.strip()

    for where in (project / ".venv" / "site-packages", project / "src"):
        shutil.copytree(code, where / "radget", ignore=shutil.ignore_patterns("__pycache__"))
    assert recorded(project / "src") == "unknown (installed package)"  # no repository at all
    git("init", "-q")
    git("add", "src")
    git("commit", "-q", "-m", "x")
    assert recorded(project / ".venv" / "site-packages") == "unknown (installed package)"
    assert (
        recorded(project / "src") == git("rev-parse", "HEAD") + "-dirty"
    )  # .venv is not committed


def test_a_manifest_is_read_back_as_written_whatever_the_systems_encoding(tmp_path):
    """Shards are UTF-8; Windows would otherwise read them in its own code page."""
    licence = "CC BY 4.0 (\u0141\u00f3d\u017a, 3 \u00b5m)"
    manifests.build(
        tmp_path / "m",
        [row(0, PAYLOADS[0]) | {"licence": licence}],
        shards=1,
        summary={"dataset": "toy", "source": "geo", "release": "r1"},
    )
    assert manifests.read_csv(tmp_path / "m" / "shard_000.csv")[0]["licence"] == licence
    assert manifests.read_summary(tmp_path / "m")["licences"] == [licence]
