"""NLST manifests must stay byte-identical to what the original NLST-only builder wrote.

The files under tests/golden/ were written by build_manifest.py at commit 3da237f (the builder that made
the manifest now on IRIS) from the made-up index in fake_index.py, with the build time, package versions
and repo commit fixed. Any change to NLST's shard CSVs or summary.json fails here.

To rewrite the golden files after a deliberate format change (never to make a failing test pass):
    WRITE_GOLDEN=1 python -m pytest tests/test_nlst_golden.py
"""

import os
import shutil
from pathlib import Path

import pytest

from radget.errors import RadgetError
from tests import fake_index, site_helpers

GOLDEN = Path(__file__).resolve().parent / "golden"
CASES = {
    "nlst_default": {"shards": 3},  # default groups: ct, pathology, expert
    "nlst_all": {"shards": 2, "groups": "all"},
}
pytestmark = pytest.mark.skipif(
    fake_index.duckdb is None, reason="duckdb (an idc-index dependency) is missing"
)


@pytest.fixture(autouse=True)
def older_folders(site):
    """These tests are about NLST as first downloaded: in the older layout, which a site file declares."""


def build(root, client=None, **kw):
    client = client or fake_index.FakeClient(fake_index.standard())
    fake_index.build("nlst", client, manifest_root=root, release="v25", **kw)
    return Path(root) / "idc_v25"


@pytest.mark.parametrize("case", sorted(CASES))
def test_manifests_match_golden(tmp_path, case):
    got = build(tmp_path / case, **CASES[case])
    want = GOLDEN / case
    if os.environ.get("WRITE_GOLDEN") == "1":
        shutil.rmtree(want, ignore_errors=True)
        shutil.copytree(got, want, ignore=shutil.ignore_patterns("DATASET.json"))
    got_files = sorted(p.name for p in got.iterdir())
    assert got_files == sorted(p.name for p in want.iterdir())
    for name in got_files:
        assert (got / name).read_bytes() == (want / name).read_bytes(), f"{case}/{name} differs"


def test_nlst_folders_are_the_ones_the_site_file_names():
    from radget import registry
    from radget.cohort import layout

    ds = registry.get("nlst")
    paths = layout.paths_for(ds)
    assert ds.layout == "legacy_nlst"
    assert paths.images.as_posix() == f"{site_helpers.NLST}/inputs/dicom"
    assert paths.manifest_dir("idc", "v25").as_posix() == f"{site_helpers.NLST}/manifest/idc_v25"
    assert paths.logs.as_posix() == f"{site_helpers.NLST}/logs"
    assert (ds.shards, ds.download) == (40, ("ct", "pathology", "expert"))


def test_unlisted_analysis_result_stops_the_build(tmp_path):
    fx = fake_index.standard()
    fx.add("nlst", "SEG", ar="brand_new_result", patient=1, segmented="1.2.3.4.1")
    with pytest.raises(RadgetError, match="brand_new_result"):
        build(tmp_path, fake_index.FakeClient(fx), shards=3)


def test_unlisted_modality_stops_the_build(tmp_path):
    fx = fake_index.standard()
    fx.add("nlst", "MR", patient=1, files=20, size_mb=3.0)
    with pytest.raises(RadgetError, match="MR"):
        build(tmp_path, fake_index.FakeClient(fx), shards=3)


def test_wrong_idc_release_stops_the_build(tmp_path):
    with pytest.raises(RadgetError, match="v24"):
        build(tmp_path, fake_index.FakeClient(fake_index.standard(), idc_version="v24"), shards=3)
