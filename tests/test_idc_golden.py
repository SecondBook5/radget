"""Golden tests of the IDC pipeline as it runs on IRIS: manifest, download, ledger and verification.

These pin the behaviour of the scripts that downloaded and verified NLST (commit 82905d7): the manifest
format, the ledger and failed-series files, read-only series folders, and refusal of an edited shard.
The verification record moved to the uniform radget.fetching.verification/1 schema on purpose (docs/verify.md
maps the old keys to the new ones); its golden file was rewritten then. Everything runs on a made-up
index and a made-up S3 bucket served by a stand-in s5cmd; nothing is downloaded.

To rewrite the golden files after a deliberate format change (never to make a failing test pass):
    WRITE_GOLDEN=1 python -m pytest tests/test_idc_golden.py
"""

import csv
import json
import os
import shutil
import stat
from pathlib import Path
from unittest import mock

import pytest

from radget import api
from radget.errors import IntegrityError, RadgetError
from tests import fake_index, registry_helpers, stand_in

GOLDEN = Path(__file__).resolve().parent / "golden"
pytestmark = pytest.mark.skipif(
    fake_index.duckdb is None, reason="duckdb (an idc-index dependency) is missing"
)

FAKE_S5CMD = """
import os, shutil, sys
url, dest = sys.argv[-2], sys.argv[-1]
bucket, uuid = url[len("s3://"):].split("/")[:2]
src = os.path.join(os.environ["FAKE_S3_ROOT"], bucket, uuid)
if os.environ.get("FAKE_S5CMD_FAIL") == uuid:
    sys.exit("simulated transfer error")
for name in sorted(os.listdir(src)):
    shutil.copy(os.path.join(src, name), dest)
"""


def tiny_index():
    """A collection of five tiny series (bytes, not megabytes) so that downloads stay small."""
    fx = fake_index.FakeIndex()
    ct = [
        fx.add(
            "tinyfake",
            "CT",
            patient=p,
            files=3,
            size_mb=round(0.000300 + p / 1e6, 6),
            doi="10.0000/fake.tiny",
            license="CC BY 4.0",
        )
        for p in (1, 2, 3)
    ]
    fx.add(
        "tinyfake",
        "SEG",
        patient=1,
        files=1,
        size_mb=0.000050,
        segmented=ct[0],
        doi="10.0000/fake.tiny",
    )
    fx.add(
        "tinyfake",
        "SEG",
        ar="tiny_expert_masks",
        patient=2,
        files=1,
        size_mb=0.000040,
        segmented=ct[1],
        doi="10.0000/fake.tiny-masks",
    )
    return fx


def compare_golden(got_dir, case, names):
    want = GOLDEN / case
    if os.environ.get("WRITE_GOLDEN") == "1":
        want.mkdir(parents=True, exist_ok=True)
        for name in names:
            shutil.copy(got_dir / name, want / name.replace("/", "__"))
    for name in names:
        assert (got_dir / name).read_bytes() == (want / name.replace("/", "__")).read_bytes(), (
            f"{case}/{name} differs"
        )


class Env:
    """A registry, manifest and data folders in tmp_path, plus a made-up bucket and s5cmd."""

    def __init__(self, tmp: Path):
        self.tmp = tmp
        self.config = registry_helpers.write(
            tmp / "datasets.toml",
            tmp / "cohorts",
            registry_helpers.TINYFAKE,
            registry_helpers.LUNGFAKE,
        )
        self.mroot = tmp / "m"
        self.mdir = self.mroot / "idc" / "v25"
        self.dest = tmp / "data"
        self.client = fake_index.FakeClient(tiny_index())
        self.env = {}

    def where(self):
        return {"config": self.config, "manifest_root": self.mroot, "data_root": self.dest}

    def build(self, **kw):
        return fake_index.build("tinyfake", self.client, **self.where(), **kw)

    def bucket(self):
        bucket = self.tmp / "s3"
        for shard in sorted(self.mdir.glob("shard_*.csv")):
            with open(shard, encoding="utf-8", newline="") as fh:
                for row in csv.DictReader(fh):
                    b, u = row["series_aws_url"][len("s3://") :].split("/")[:2]
                    folder = bucket / b / u
                    folder.mkdir(parents=True)
                    n, total = (
                        int(row["instanceCount"]),
                        round(float(row["series_size_MB"]) * 1_000_000),
                    )
                    sizes = [total // n] * n
                    sizes[-1] += total - sum(sizes)
                    for k, size in enumerate(sizes):
                        (folder / f"{k:04d}.dcm").write_bytes(b"x" * size)
        tools = self.tmp / "tools"
        tools.mkdir()
        stand_in.program(tools, "s5cmd", FAKE_S5CMD)
        self.env = {
            "PATH": f"{tools}{os.pathsep}{os.environ['PATH']}",
            "FAKE_S3_ROOT": str(bucket),
            "SLURM_ARRAY_JOB_ID": "777",
        }

    def download(self, shard, **env):
        with (
            mock.patch.dict(os.environ, {**self.env, "SLURM_ARRAY_TASK_ID": str(shard), **env}),
            mock.patch("time.sleep"),
            fake_index.installed(self.client),
            fake_index.fixed_provenance(),
        ):
            return api.download(
                "tinyfake", shard=shard, workers=1, retries=1, verbose=False, **self.where()
            )

    def verify(self, deep=False):
        with fake_index.installed(self.client), fake_index.fixed_provenance():
            return api.verify("tinyfake", deep=deep, workers=2, verbose=False, **self.where())


@pytest.fixture
def env(tmp_path):
    return Env(tmp_path)


def test_manifest_of_another_collection_matches_golden(env):
    fake_index.build(
        "lungfake",
        fake_index.FakeClient(fake_index.standard()),
        config=env.config,
        manifest_root=env.tmp / "lung",
    )
    compare_golden(
        env.tmp / "lung" / "idc" / "v25",
        "lungfake_default",
        ["shard_000.csv", "shard_001.csv", "summary.json"],
    )


def test_tiny_manifest_matches_golden(env):
    env.build()
    compare_golden(
        env.mdir, "tinyfake_manifest", ["shard_000.csv", "shard_001.csv", "summary.json"]
    )
    assert stand_in.has_mode(env.mdir / "shard_000.csv", 0o600)


def test_download_ledger_layout_and_verification(env):
    env.build(groups="all")
    env.bucket()
    for shard in (0, 1):
        result = env.download(shard)
        assert result["images"]["shards"][0]["failed"] == 0
    compare_golden(env.mdir, "tinyfake_download", ["ledger/shard_000.tsv", "ledger/shard_001.tsv"])
    folders = sorted(
        p.relative_to(env.dest).as_posix() for p in env.dest.glob("**/*-*-*-*-*") if p.is_dir()
    )
    assert len(folders) == 5
    assert any(f.startswith("expert/tiny_expert_masks/") for f in folders)
    for f in folders:
        assert not (env.dest / f).stat().st_mode & (stat.S_IWUSR | stat.S_IWGRP | stat.S_IWOTH), (
            f"{f} is writable"
        )
    again = env.download(0)  # a rerun skips finished series and keeps the ledger
    assert again["images"]["shards"][0]["skipped"] > 0
    compare_golden(env.mdir, "tinyfake_download", ["ledger/shard_000.tsv"])

    result = env.verify(deep=True)
    assert result["passed"]
    record = sorted(env.mdir.glob("verification_*.json"))[-1]
    assert record.name == "verification_2026-01-02T030405Z.json"
    got = json.loads(record.read_text())
    got["manifest_dir"], got["data_root"] = "<manifest_dir>", "<data_root>"
    normalised = json.dumps(got, indent=2) + "\n"
    (env.mdir / "verification_normalised.json").write_text(normalised, newline="\n")
    compare_golden(env.mdir, "tinyfake_verify", ["verification_normalised.json", "incomplete.csv"])
    card = json.loads(
        (env.tmp / "cohorts" / "tinyfake" / "DATASET.json").read_text(encoding="utf-8")
    )
    assert card["last_verification"]["passed"] is True
    assert card["groups"]["ct"]["objects"] == 3


def test_failed_series_are_listed_and_retried(env):
    env.build()
    env.bucket()
    with open(env.mdir / "shard_000.csv", encoding="utf-8", newline="") as fh:
        first = next(csv.DictReader(fh))["crdc_series_uuid"]
    result = env.download(0, FAKE_S5CMD_FAIL=first)
    assert result["images"]["shards"][0]["failed"] == 1
    failed = (env.mdir / "ledger" / "shard_000.failed.tsv").read_text().splitlines()
    assert failed[0] == "crdc_series_uuid\tseries_aws_url\terror"
    assert failed[1].startswith(first + "\t")
    assert not list(env.dest.glob("**/*.partial"))
    assert env.download(0)["images"]["shards"][0]["failed"] == 0
    assert not (env.mdir / "ledger" / "shard_000.failed.tsv").exists()


def test_edited_shard_is_refused(env):
    env.build()
    env.bucket()
    with open(env.mdir / "shard_000.csv", "a", encoding="utf-8") as fh:
        fh.write("\n")
    with pytest.raises(IntegrityError, match="sha256"):
        env.download(0)
    assert not env.dest.exists()


def test_verify_reports_missing_series(env):
    env.build()
    env.bucket()
    env.download(0)
    result = env.verify()
    report = result["reports"][0]
    assert not result["passed"]
    assert report["check"] == "folders exist"
    assert report["missing"] == report["objects_expected"] - report["complete"] > 0
    lines = (env.mdir / "incomplete.csv").read_text().splitlines()
    assert lines[0] == "crdc_series_uuid,relpath,status,note"
    assert len(lines) - 1 == report["missing"]


def test_existing_manifest_needs_force(env):
    env.build()
    first = (env.mdir / "shard_000.csv").read_bytes()
    with pytest.raises(
        RadgetError, match=r"`radget download \w+` fetches what it lists; --force REPLACES it"
    ):
        env.build()
    env.build(force=True)
    assert (env.mdir / "shard_000.csv").read_bytes() == first
