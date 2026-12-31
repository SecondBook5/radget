"""config.sh and the Slurm wrappers: settings per dataset, NLST's old variable names, sbatch options.

Runs the real shell scripts with a stand-in env: its `python` runs this interpreter, except that the radget
modules that do the work (manifest, download, verify) only print the command they were given, and a
stand-in `sbatch` prints its arguments. Nothing is downloaded or submitted.
"""

import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from tests import site_helpers

REPO = Path(__file__).resolve().parent.parent
CONFIG = REPO / "src" / "radget" / "data" / "datasets.toml"
SPELLED = (f"{site_helpers.DRIVE}/cluster/lab/nlst", f"{site_helpers.DRIVE}/cluster/lab/cohorts")
assert (site_helpers.NLST, site_helpers.ROOT) == SPELLED  # as spelled below
NLST_BEFORE = {  # what config.sh set for NLST before the registry existed (the folders are the site file's)
    "COLL_DATA": "/cluster/lab/nlst/inputs/dicom",
    "COLL_MANIFEST_ROOT": "/cluster/lab/nlst/manifest",
    "COLL_MANIFEST": "/cluster/lab/nlst/manifest/idc_v25",
    "COLL_LOGS": "/cluster/lab/nlst/logs",
    "COLL_GROUPS": "ct,pathology,expert",
    "COLL_SHARDS": "40",
    "IDC_VERSION": "v25",
    "IDC_WORKERS": "32",
    "IDC_S5_WORKERS": "32",
    "IDC_TIMEOUT": "600",
    "IDC_LIMIT": "",
    "IDC_FORCE": "",
    "IDC_DEEP": "",
}
SHOW = " ".join(f'{k}="${k}"' for k in NLST_BEFORE)
COHORTS = "/cluster/lab/cohorts"
pytestmark = [
    pytest.mark.skipif(
        sys.platform == "win32",
        reason="the job scripts are bash wrappers for Slurm on a Linux cluster, which Windows is not",
    ),
    pytest.mark.skipif(not shutil.which("bash"), reason="bash not found"),
]


class Shell:
    def __init__(self, tmp: Path):
        self.tmp = tmp
        env_bin = tmp / "env" / "bin"
        env_bin.mkdir(parents=True)
        (env_bin / "python").write_text(
            "#!/usr/bin/env bash\n"
            'if [ "${3:-}" = "-c" ] && [[ "${4:-}" == *"from radget.cli import main"* ]]; then\n'
            '  case "${6:-}" in manifest|download|verify) shift 5; echo "RUN radget $*"; exit 0;; esac\n'
            "fi\n"
            f'exec "{sys.executable}" "$@"\n'
        )
        fake_bin = tmp / "bin"
        fake_bin.mkdir()
        (fake_bin / "sbatch").write_text('#!/usr/bin/env bash\necho "SBATCH $*"\n')
        (fake_bin / "scancel").write_text('#!/usr/bin/env bash\necho "SCANCEL $*"\n')
        for f in (env_bin / "python", fake_bin / "sbatch", fake_bin / "scancel"):
            f.chmod(0o755)
        keep = {
            k: v
            for k, v in os.environ.items()
            if not k.startswith(("NLST_", "IDC_", "COLL", "SLURM_", "RADGET_"))
        }
        self.env = {
            **keep,
            "PATH": f"{fake_bin}:{os.environ['PATH']}",
            "IDC_ENV": str(tmp / "env"),
            "IDC_REPO": str(REPO),
            "RADGET_SITE": str(
                site_helpers.write(tmp / "site.toml")
            ),  # a cluster that holds NLST in its older folders
        }

    @property
    def root(self):
        """A cohort root that can be written, for runs that make folders: pass RADGET_ROOT=sh.root."""
        return str(self.tmp / "cohorts")

    def bash(self, code, check=True, **env):
        r = subprocess.run(
            ["bash", "-c", code],
            capture_output=True,
            text=True,
            cwd=self.tmp,
            env={**self.env, **env},
        )
        if check and r.returncode:
            pytest.fail(f"exit {r.returncode}\n{r.stdout}\n{r.stderr}")
        return r

    def settings(self, **env):
        out = self.bash(
            f'REPO="{REPO}"; source "{REPO}/config.sh"; load_collection; for kv in {SHOW}; do echo "$kv"; done',
            **env,
        ).stdout
        return dict(line.split("=", 1) for line in out.splitlines())

    def nlst_workspace(self, shards=40):
        """A local NLST workspace with a stand-in summary.json and shard files."""
        mdir = self.tmp / "ws" / "manifest" / "idc_v25"
        mdir.mkdir(parents=True)
        (mdir / "summary.json").write_text(json.dumps({"shards": shards}))
        for k in range(shards):
            (mdir / f"shard_{k:03d}.csv").write_text("")
        return str(self.tmp / "ws")

    def one_shard_manifest(self, dataset="tcga_luad"):
        """A stand-in one-shard IDC manifest in the standard layout; returns its manifest root."""
        root = self.tmp / "m" / dataset
        (root / "idc" / "v25").mkdir(parents=True)
        (root / "idc" / "v25" / "summary.json").write_text(json.dumps({"shards": 1}))
        (root / "idc" / "v25" / "shard_000.csv").write_text("")
        return str(root)

    def registry_with_lungfake(self):
        """The real registry's header and NLST entry, plus a lung dataset; its runs set the cohort root (self.root)."""
        parts = CONFIG.read_text(encoding="utf-8").split("# ----")
        text = parts[0] + "# ----" + parts[1]
        text += (
            '\n[datasets.lungfake]\ntitle = "t"\nsummary = "s"\nsource = "idc"\naccession = "lungfake"\n'
            'modalities = ["CT"]\nbody_regions = ["chest"]\nlicence = "l"\ncitation = "c"\ndownload = ["ct"]\n'
            '[datasets.lungfake.groups]\nct = { modalities = ["CT"] }\n'
        )
        config = self.tmp / "datasets.toml"
        config.write_text(text)
        return config


@pytest.fixture
def sh(tmp_path):
    return Shell(tmp_path)


def test_nlst_settings_are_unchanged(sh):
    assert sh.settings() == NLST_BEFORE


def test_nlst_old_variable_names_still_work(sh):
    got = sh.settings(
        NLST_WORKSPACE="/w",
        NLST_DATA="/d",
        NLST_GROUPS="ct",
        NLST_SHARDS="7",
        NLST_IDC_VERSION="v26",
        NLST_LIMIT="20",
        NLST_FORCE="1",
        NLST_DEEP="1",
        NLST_WORKERS="8",
        NLST_S5_WORKERS="4",
        NLST_TIMEOUT="60",
    )
    assert got == {
        **NLST_BEFORE,
        "COLL_DATA": "/d",
        "COLL_MANIFEST_ROOT": "/w/manifest",
        "COLL_MANIFEST": "/w/manifest/idc_v26",
        "COLL_LOGS": "/w/logs",
        "COLL_GROUPS": "ct",
        "COLL_SHARDS": "7",
        "IDC_VERSION": "v26",
        "IDC_LIMIT": "20",
        "IDC_FORCE": "1",
        "IDC_DEEP": "1",
        "IDC_WORKERS": "8",
        "IDC_S5_WORKERS": "4",
        "IDC_TIMEOUT": "60",
    }


def test_new_names_win_over_old_ones(sh):
    got = sh.settings(
        NLST_DATA="/old", IDC_DATA="/new", NLST_MANIFEST_ROOT="/m1", IDC_MANIFEST_ROOT="/m2"
    )
    assert (got["COLL_DATA"], got["COLL_MANIFEST"]) == ("/new", "/m2/idc_v25")


def test_other_datasets_use_the_standard_layout_and_ignore_nlst_names(sh):
    got = sh.settings(
        COLLECTION="tcga_luad", NLST_DATA="/nlst", NLST_GROUPS="ct", NLST_WORKSPACE="/w"
    )
    assert got["COLL_DATA"] == f"{COHORTS}/tcga_luad/images"
    assert got["COLL_MANIFEST"] == f"{COHORTS}/tcga_luad/manifests/idc/v25"
    assert got["COLL_LOGS"] == f"{COHORTS}/tcga_luad/logs"
    assert (got["COLL_GROUPS"], got["COLL_SHARDS"]) == ("ct,pt,nm,pathology", "3")
    got = sh.settings(COLLECTION="tcga_luad", IDC_DATA="/d", IDC_GROUPS="ct,pathology")
    assert (got["COLL_DATA"], got["COLL_GROUPS"]) == ("/d", "ct,pathology")


def test_http_sources_download_fewer_objects_at_once(sh):
    assert sh.settings(COLLECTION="coltea")["IDC_WORKERS"] == "8"
    assert sh.settings(COLLECTION="msk_mind")["IDC_WORKERS"] == "8"
    assert sh.settings(COLLECTION="tcga_luad")["IDC_WORKERS"] == "32"
    assert sh.settings(COLLECTION="coltea", IDC_WORKERS="2")["IDC_WORKERS"] == "2"
    assert sh.settings(COLLECTION="msk_mind", NLST_WORKERS="3")["IDC_WORKERS"] == "3"


def test_the_manifest_folder_comes_from_radget_for_every_layout(sh):
    got = sh.settings(COLLECTION="coltea", IDC_MANIFEST_ROOT="/m")
    assert got["COLL_MANIFEST"].startswith("/m/direct/sha256-")
    got = sh.settings(COLLECTION="nlst", NLST_MANIFEST_ROOT="/m", NLST_IDC_VERSION="v30")
    assert got["COLL_MANIFEST"] == "/m/idc_v30"
    assert (
        sh.settings(COLLECTION="tcga_luad", IDC_MANIFEST_ROOT="/m")["COLL_MANIFEST"] == "/m/idc/v25"
    )
    assert "idc_$" not in (REPO / "config.sh").read_text(
        encoding="utf-8"
    )  # no layout rules in bash


def test_unknown_dataset_fails(sh):
    r = sh.bash(
        f'set -e; REPO="{REPO}"; source "{REPO}/config.sh"; load_collection; echo reached',
        check=False,
        COLLECTION="tcga_nope",
    )
    assert r.returncode != 0
    assert "reached" not in r.stdout
    assert "'tcga_nope' is not in" in r.stderr


def test_build_manifest_job_passes_the_dataset_settings(sh):
    out = sh.bash(f'bash "{REPO}/slurm/build_manifest.sbatch"', NLST_FORCE="1").stdout
    assert (
        f"RUN radget manifest nlst --config {CONFIG} --manifest-root /cluster/lab/nlst/manifest "
        "--release v25 --shards 40 --groups ct,pathology,expert --force"
    ) in out


def test_download_job_runs_its_shard(sh):
    ws = sh.nlst_workspace(shards=40)
    out = sh.bash(
        f'bash "{REPO}/slurm/download.sbatch"',
        NLST_WORKSPACE=ws,
        NLST_LIMIT="20",
        SLURM_ARRAY_TASK_ID="7",
    ).stdout
    assert (
        f"RUN radget download nlst --config {CONFIG} --data-root /cluster/lab/nlst/inputs/dicom "
        f"--manifest-root {ws}/manifest --release v25 --shard 7 --timeout 600 --workers 32 --s5-workers 32 "
        "--limit 20"
    ) in out


def test_download_task_beyond_the_shards_does_nothing(sh):
    ws = sh.nlst_workspace(shards=2)
    r = sh.bash(f'bash "{REPO}/slurm/download.sbatch"', NLST_WORKSPACE=ws, SLURM_ARRAY_TASK_ID="5")
    assert "nlst has 2 shard(s); array task 5 has nothing to do" in r.stdout
    assert "RUN" not in r.stdout


def test_download_without_a_manifest_fails(sh):
    r = sh.bash(
        f'bash "{REPO}/slurm/download.sbatch"',
        check=False,
        NLST_WORKSPACE=str(sh.tmp / "none"),
        SLURM_ARRAY_TASK_ID="0",
    )
    assert r.returncode == 1
    assert "build the nlst manifest first" in r.stdout


def test_verify_job(sh):
    out = sh.bash(
        f'bash "{REPO}/slurm/verify.sbatch"', NLST_DEEP="1", SLURM_CPUS_PER_TASK="32"
    ).stdout
    assert (
        f"RUN radget verify nlst --config {CONFIG} --data-root /cluster/lab/nlst/inputs/dicom "
        "--manifest-root /cluster/lab/nlst/manifest --release v25 --workers 32 --deep"
    ) in out


def test_submit_sizes_the_array_from_the_manifest(sh):
    ws = sh.nlst_workspace(shards=40)
    out = sh.bash(f'bash "{REPO}/slurm/submit.sh" nlst download', NLST_WORKSPACE=ws).stdout
    assert (
        f"SBATCH --job-name=nlst_download --output={ws}/logs/%x_%A_%a.out --array=0-39%20 {REPO}/slurm/download.sbatch"
    ) in out
    assert (Path(ws) / "logs").is_dir()
    out = sh.bash(
        f'bash "{REPO}/slurm/submit.sh" nlst download --array=3,17', NLST_WORKSPACE=ws
    ).stdout
    assert (
        f"SBATCH --job-name=nlst_download --output={ws}/logs/%x_%A_%a.out --array=3,17 {REPO}/slurm/download.sbatch"
    ) in out


@pytest.mark.parametrize("shards", ["IDC_THROTTLE[$(touch marker)]", "40", 0, -1, 2.0, True, None])
def test_a_shard_count_that_is_not_one_is_refused_and_never_evaluated(sh, shards):
    """Bash runs a $(command) in the subscript of a name it evaluates as arithmetic."""
    ws = sh.nlst_workspace(shards=1)
    summary = sh.tmp / "ws" / "manifest" / "idc_v25" / "summary.json"
    summary.write_text(json.dumps({"shards": shards}))
    r = sh.bash(f'bash "{REPO}/slurm/submit.sh" nlst download', check=False, NLST_WORKSPACE=ws)
    assert r.returncode == 1 and "gives no shard count" in r.stderr and "SBATCH" not in r.stdout
    page = (REPO / "skills" / "radget" / "references" / "slurm.md").read_text(encoding="utf-8")
    (lines,) = re.findall(r"^N=.*\n\[\[.*\n", page, re.M)
    mine = f'MDIR="{summary.parent}"; python() {{ "{sys.executable}" "$@"; }}; {lines}echo "0-$((N-1))"'
    assert sh.bash(mine).stdout.strip() == "0--1"  # an array sbatch refuses
    assert not list(sh.tmp.rglob("marker"))


def test_submit_a_one_shard_dataset(sh):
    root = sh.one_shard_manifest()
    logs = sh.tmp / "logs"
    out = sh.bash(
        f'bash "{REPO}/slurm/submit.sh" tcga_luad download',
        IDC_MANIFEST_ROOT=root,
        IDC_LOGS=str(logs),
    ).stdout
    assert (
        f"SBATCH --job-name=tcga_luad_download --output={logs}/%x_%A_%a.out --array=0-0%20 {REPO}/slurm/download.sbatch"
    ) in out
    assert logs.is_dir()
    assert (
        sh.bash(
            f'bash "{REPO}/slurm/submit.sh" all manifest', check=False, IDC_LOGS=str(logs)
        ).returncode
        == 2
    )


def test_submit_manifest_verify_and_companions(sh):
    ws = str(sh.tmp / "ws")
    out = sh.bash(
        f'bash "{REPO}/slurm/submit.sh" nlst manifest --partition=cpu', NLST_WORKSPACE=ws
    ).stdout
    assert (
        f"SBATCH --job-name=nlst_manifest --output={ws}/logs/%x_%j.out --partition=cpu "
        f"{REPO}/slurm/build_manifest.sbatch"
    ) in out
    out = sh.bash(f'bash "{REPO}/slurm/submit.sh" nlst verify', NLST_WORKSPACE=ws).stdout
    assert (
        f"SBATCH --job-name=nlst_verify --output={ws}/logs/%x_%j.out {REPO}/slurm/verify.sbatch"
        in out
    )
    logs = sh.tmp / "l"
    out = sh.bash(f'bash "{REPO}/slurm/submit.sh" tcga_luad companions', IDC_LOGS=str(logs)).stdout
    assert (
        f"SBATCH --job-name=tcga_luad_companions --output={logs}/%x_%j.out {REPO}/slurm/companions.sbatch"
        in out
    )


def test_the_env_holds_the_hashed_versions_and_this_checkout(sh):
    python = sh.tmp / "env" / "bin" / "python"
    radget_itself = python.read_text()
    python.write_text(  # pip is not run; idc-index, whose release and seg_index the script asks for, is stood in for
        radget_itself.replace(
            "exec ",
            'if [ "${1:-}" = -m ]; then echo "PIP $*"; exit 0; fi\n'
            'case "$*" in *idc_index*) echo v25; exit 0;; "-I -") exit 0;; esac\nexec ',
        )
    )
    out = sh.bash(
        f'bash "{REPO}/slurm/setup_env.sh"', COLLECTION="tcga_luad", RADGET_ROOT=sh.root
    ).stdout
    assert [line for line in out.splitlines() if line.startswith("PIP")] == [
        f"PIP -m pip install --no-cache-dir --require-hashes -r {REPO}/requirements.lock",
        f"PIP -m pip install --no-deps -e {REPO}",
    ]
    assert "ready: env" in out


def test_companions_job_builds_then_downloads(sh):
    # nsclc_radiogenomics has a GEO companion only, so the gdc and pdc patterns match nothing.
    root = sh.tmp / "m"

    def job(**env):
        script = f'bash "{REPO}/slurm/companions.sbatch"'
        return sh.bash(
            script, COLLECTION="nsclc_radiogenomics", IDC_MANIFEST_ROOT=str(root), **env
        ).stdout

    out, confirmed, wider = job(), job(IDC_ACCEPT_LICENCE="1"), job(IDC_WORKERS="16")
    assert (
        f"RUN radget manifest nsclc_radiogenomics --config {CONFIG} --manifest-root {root} --companions --no-images"
    ) in out
    assert f"RUN radget download nsclc_radiogenomics --config {CONFIG} --data-root " in out
    assert "--companions --no-images --workers 8" in out
    assert "end_utc=" in out and "--accept-licence" not in out
    assert (
        confirmed.split("RUN radget download")[1]
        .split("\n")[0]
        .endswith("--workers 8 --accept-licence")
    )
    assert "--accept-licence" not in confirmed.split("RUN radget manifest")[1].split("\n")[0]
    assert (
        "--companions --no-images --workers 16" in wider
    )  # IDC_WORKERS, when given, sets the companions' too


def test_companions_job_reuses_built_manifests(sh):
    root = sh.tmp / "m"
    (root / "geo" / "2026-11-16").mkdir(parents=True)
    (root / "geo" / "2026-11-16" / "summary.json").write_text("{}")
    out = sh.bash(
        f'bash "{REPO}/slurm/companions.sbatch"',
        COLLECTION="nsclc_radiogenomics",
        IDC_MANIFEST_ROOT=str(root),
    ).stdout
    assert "companion manifests exist (1)" in out
    assert "RUN radget manifest" not in out
    (root / "tcia_files" / "2026-12-01").mkdir(
        parents=True
    )  # the files of a TCIA page count as built too
    (root / "tcia_files" / "2026-12-01" / "summary.json").write_text("{}")
    counted = sh.bash(
        f'bash "{REPO}/slurm/companions.sbatch"',
        COLLECTION="nsclc_radiogenomics",
        IDC_MANIFEST_ROOT=str(root),
    ).stdout
    assert "companion manifests exist (2)" in counted
    assert "RUN radget download nsclc_radiogenomics" in out
    out = sh.bash(
        f'bash "{REPO}/slurm/companions.sbatch"',
        COLLECTION="nsclc_radiogenomics",
        IDC_MANIFEST_ROOT=str(root),
        IDC_FORCE="1",
    ).stdout
    assert "--companions --no-images --force" in out


def test_submit_all_skips_built_manifests_and_refuses_force(sh):
    ws = sh.nlst_workspace(shards=40)
    config = sh.registry_with_lungfake()
    out = sh.bash(
        f'bash "{REPO}/slurm/submit.sh" all manifest',
        NLST_WORKSPACE=ws,
        IDC_CONFIG=str(config),
        RADGET_ROOT=sh.root,
    ).stdout
    assert "nlst: manifest exists" in out
    assert "SBATCH --job-name=nlst_manifest" not in out
    assert (
        f"SBATCH --job-name=lungfake_manifest --output={sh.tmp}/cohorts/lungfake/logs/%x_%j.out "
        f"{REPO}/slurm/build_manifest.sbatch"
    ) in out
    assert (
        sh.bash(
            f'bash "{REPO}/slurm/submit.sh" all manifest', check=False, IDC_FORCE="1"
        ).returncode
        == 2
    )
    assert sh.bash(f'bash "{REPO}/slurm/submit.sh" all download', check=False).returncode == 2


def test_submit_list(sh):
    out = sh.bash(f'bash "{REPO}/slurm/submit.sh" list').stdout.split()
    assert out[0] == "nlst" and "coltea" in out and "msk_mind" in out


def test_another_dataset_under_nlst_header_stops(sh):
    # Plain sbatch keeps NLST's #SBATCH header: job name nlst_<step>, logs in NLST's folder.
    root = sh.one_shard_manifest()
    for script, job in (
        ("build_manifest", "nlst_manifest"),
        ("download", "nlst_download"),
        ("verify", "nlst_verify"),
    ):
        r = sh.bash(
            f'bash "{REPO}/slurm/{script}.sbatch"',
            check=False,
            COLLECTION="tcga_luad",
            SLURM_JOB_NAME=job,
            SLURM_ARRAY_TASK_ID="0",
            SLURM_CPUS_PER_TASK="4",
            IDC_MANIFEST_ROOT=root,
        )
        assert r.returncode == 1, r.stdout + r.stderr
        assert "NLST's #SBATCH header" in r.stdout
        assert "bash slurm/submit.sh tcga_luad" in r.stdout
        assert "RUN" not in r.stdout and "SCANCEL" not in r.stdout  # not an array job


def test_download_array_under_nlst_header_cancels_its_other_tasks(sh):
    r = sh.bash(
        f'bash "{REPO}/slurm/download.sbatch"',
        check=False,
        COLLECTION="tcga_luad",
        SLURM_JOB_NAME="nlst_download",
        SLURM_ARRAY_JOB_ID="4242",
        SLURM_ARRAY_TASK_ID="3",
        IDC_MANIFEST_ROOT=sh.one_shard_manifest(),
    )
    assert r.returncode == 1
    assert "SCANCEL 4242" in r.stdout
    assert "RUN" not in r.stdout


def test_jobs_named_by_submit_sh_or_for_nlst_run(sh):
    root = sh.one_shard_manifest()
    out = sh.bash(
        f'bash "{REPO}/slurm/download.sbatch"',
        COLLECTION="tcga_luad",
        SLURM_JOB_NAME="tcga_luad_download",
        SLURM_ARRAY_TASK_ID="0",
        IDC_MANIFEST_ROOT=root,
    ).stdout
    assert (
        f"RUN radget download tcga_luad --config {CONFIG} --data-root {COHORTS}/tcga_luad/images --manifest-root {root}"
        in out
    )
    ws = sh.nlst_workspace(shards=40)
    out = sh.bash(
        f'bash "{REPO}/slurm/download.sbatch"',
        SLURM_JOB_NAME="nlst_download",
        SLURM_ARRAY_JOB_ID="4242",
        SLURM_ARRAY_TASK_ID="0",
        NLST_WORKSPACE=ws,
    ).stdout
    assert f"--manifest-root {ws}/manifest --release v25 --shard 0" in out
    assert "SCANCEL" not in out


def test_job_logs_name_the_folders_used(sh):
    ws = sh.nlst_workspace(shards=40)
    out = sh.bash(
        f'bash "{REPO}/slurm/download.sbatch"', NLST_WORKSPACE=ws, SLURM_ARRAY_TASK_ID="0"
    ).stdout
    assert f"data=/cluster/lab/nlst/inputs/dicom manifest={ws}/manifest/idc_v25" in out
    out = sh.bash(
        f'bash "{REPO}/slurm/verify.sbatch"', IDC_DATA="/stale", SLURM_CPUS_PER_TASK="4"
    ).stdout
    assert "data=/stale manifest=/cluster/lab/nlst/manifest/idc_v25" in out
    out = sh.bash(f'bash "{REPO}/slurm/build_manifest.sbatch"').stdout
    assert "manifest=/cluster/lab/nlst/manifest/idc_v25" in out


def test_nlst_release_override_does_not_carry_over_to_the_next_dataset(sh):
    two = (
        f'REPO="{REPO}"; source "{REPO}/config.sh"; load_collection; echo "$COLL_MANIFEST"; '
        'COLLECTION=tcga_luad; load_collection; echo "$COLL_MANIFEST"'
    )
    assert sh.bash(two, NLST_IDC_VERSION="v26").stdout.split() == [
        "/cluster/lab/nlst/manifest/idc_v26",
        f"{COHORTS}/tcga_luad/manifests/idc/v25",
    ]
    assert sh.bash(
        two, IDC_VERSION="v26"
    ).stdout.split() == [  # IDC_VERSION is for every IDC dataset
        "/cluster/lab/nlst/manifest/idc_v26",
        f"{COHORTS}/tcga_luad/manifests/idc/v26",
    ]


def test_submit_all_with_nlst_release_override_checks_each_datasets_own_folder(sh):
    ws = Path(sh.nlst_workspace(shards=40))
    (ws / "manifest" / "idc_v26").mkdir()
    (ws / "manifest" / "idc_v26" / "summary.json").write_text(json.dumps({"shards": 40}))
    lung = sh.tmp / "cohorts" / "lungfake" / "manifests" / "idc" / "v25"
    lung.mkdir(parents=True)
    (lung / "summary.json").write_text(json.dumps({"shards": 1}))
    config = sh.registry_with_lungfake()
    out = sh.bash(
        f'bash "{REPO}/slurm/submit.sh" all manifest',
        NLST_WORKSPACE=str(ws),
        NLST_IDC_VERSION="v26",
        IDC_CONFIG=str(config),
        RADGET_ROOT=sh.root,
    ).stdout
    assert "nlst: manifest exists" in out
    assert f"lungfake: manifest exists ({lung})" in out
    assert "SBATCH" not in out


def test_a_zenodo_dataset_and_the_licence_confirmation(sh):
    got = sh.settings(COLLECTION="synthrad2025_train")
    assert got["COLL_MANIFEST"] == f"{COHORTS}/synthrad2025_train/manifests/zenodo/15373853"
    assert (got["IDC_WORKERS"], got["COLL_GROUPS"], got["COLL_SHARDS"]) == ("8", "mr_ct", "2")
    ws = sh.nlst_workspace(shards=1)
    run = f'bash "{REPO}/slurm/download.sbatch"'
    assert "--accept-licence" not in sh.bash(run, NLST_WORKSPACE=ws, SLURM_ARRAY_TASK_ID="0").stdout
    out = sh.bash(run, NLST_WORKSPACE=ws, SLURM_ARRAY_TASK_ID="0", IDC_ACCEPT_LICENCE="1").stdout
    assert "--limit" not in out and out.split("RUN radget download")[1].split("\n")[0].endswith(
        "--accept-licence"
    )
    assert "--refetch-mismatched" not in out
    out = sh.bash(
        run, NLST_WORKSPACE=ws, SLURM_ARRAY_TASK_ID="0", IDC_REFETCH_MISMATCHED="1"
    ).stdout
    assert out.split("RUN radget download")[1].split("\n")[0].endswith("--refetch-mismatched")


def test_config_sh_reads_a_sites_own_settings_from_local(sh):
    checkout = sh.tmp / "checkout"
    (checkout / "local").mkdir(parents=True)
    (checkout / "local" / "site.sh").write_text(': "${IDC_ENV:=/site/envs/radget}"\n')
    (checkout / "local" / "site.toml").write_text("")
    show = f'REPO="{checkout}"; source "{REPO}/config.sh"; echo "$IDC_ENV|${{RADGET_SITE:-}}"; env | grep -c ^RADGET_SITE='
    env = {k: v for k, v in sh.env.items() if k not in ("IDC_ENV", "RADGET_SITE")}
    got = subprocess.run(
        ["bash", "-c", show], capture_output=True, text=True, env=env
    ).stdout.split()
    assert got == [
        f"/site/envs/radget|{checkout}/local/site.toml",
        "1",
    ]  # found, and exported for radget
    kept = subprocess.run(
        ["bash", "-c", show], capture_output=True, text=True, env=sh.env
    ).stdout.split()
    assert kept[0] == f"{sh.env['IDC_ENV']}|{sh.env['RADGET_SITE']}"  # what a run sets still wins
    bare = sh.tmp / "bare"
    bare.mkdir()
    none = subprocess.run(
        ["bash", "-c", show.replace(str(checkout), str(bare))],
        capture_output=True,
        text=True,
        env=env,
    ).stdout.split()
    assert none == [f"{Path.home()}/radget_env|", "0"]  # no local/: nothing of any site


@pytest.mark.parametrize("name", ["build_manifest", "download", "verify"])
@pytest.mark.parametrize(("status", "timed"), [(0, True), (1, False)], ids=["GNU", "BSD"])
def test_a_job_times_itself_only_where_time_takes_v(tmp_path, name, status, timed):
    """macOS has /usr/bin/time without -v, and a job run there must still do its work."""
    time = tmp_path / "time"
    time.write_text(f"#!/bin/sh\nexit {status}\n")
    time.chmod(0o755)
    wrapper = (REPO / "slurm" / f"{name}.sbatch").read_text(encoding="utf-8")
    line = next(line for line in wrapper.splitlines() if line.startswith('TIMER=""'))
    script = line.replace("/usr/bin/time", str(time)) + '\necho "[$TIMER]"'
    done = subprocess.run(["bash", "-ec", script], capture_output=True, text=True, check=True)
    assert done.stdout.strip() == (f"[{time} -v]" if timed else "[]")
