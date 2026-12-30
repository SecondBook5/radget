"""A small real acquisition from every provider (opt-in: RADGET_LIVE_DOWNLOADS=1).

Each test builds a manifest from the live service, downloads the smallest file of each group and
checks it against what the provider published. They fetch about 200 MB in all, into pytest's
temporary folder. Synapse and MIDRC need an account of the user's own (see test_midrc_live.py),
and the archive of the `direct` source is too large to try, so none of the three is here.
"""

import os

import pytest

import radget
from radget import api
from radget.sources.hosts import s3
from tests import registry_helpers

pytestmark = pytest.mark.skipif(
    os.environ.get("RADGET_LIVE_DOWNLOADS") != "1",
    reason="set RADGET_LIVE_DOWNLOADS=1 to download small files from the live services",
)

# (what is tried, a dataset that uses it, with its companions)
PROVIDERS = [
    ("IDC", "c4kc_kits", True),  # and TCIA's own files
    ("Hugging Face and GitHub", "kits23", False),
    ("https", "plc_cect", False),
    ("Zenodo", "waw_tace_2", False),
    ("GDC, PDC and IDC's clinical tables", "cptac_ccrcc", True),
    ("GEO", "nsclc_radiogenomics", True),
]


@pytest.mark.parametrize(
    ("provider", "dataset", "companions"), PROVIDERS, ids=[p for p, _, _ in PROVIDERS]
)
def test_a_small_acquisition(provider, dataset, companions, tmp_path):
    rows = api.check(
        dataset,
        accept_licence=True,
        companions=companions,
        max_mb=30,
        root=tmp_path,
        json=True,
        verbose=False,
    )
    assert [f"{r['group']}: {r['note']}" for r in rows if r["result"] == "failed"] == []
    assert [r for r in rows if r["result"] == "ok"], f"{provider}: nothing was small enough to try"


BUCKET = "idc-open-metadata"
PREFIX = "bigquery_export/idc_v25_clinical/cptac_ccrcc_clinical/"
OPEN_BUCKET = """
[datasets.bucketfake]
title = "One table of an open bucket"
summary = "IDC's clinical table of CPTAC-CCRCC, to try the S3 host."
source = "hosted"
accession = "bucketfake"
modalities = ["CT"]
body_regions = ["abdomen"]
licence = "GDC open-access tier"
citation = "NCI Imaging Data Commons."
download = ["tables"]
[datasets.bucketfake.repositories]
bucket = {{ host = "s3", name = "{bucket}", region = "us-east-1", prefix = "{prefix}", revision = "{revision}" }}
[datasets.bucketfake.groups]
tables = {{ from = "bucket", files = ["**"] }}
"""


def test_an_open_bucket_without_an_account(tmp_path):
    listing = s3.current(BUCKET, "us-east-1", PREFIX)
    entry = OPEN_BUCKET.format(bucket=BUCKET, prefix=PREFIX, revision=listing.revision)
    config = registry_helpers.write(tmp_path / "r.toml", tmp_path / "root", entry)
    (row,) = api.check(
        "bucketfake", config=config, root=tmp_path / "kept", json=True, verbose=False
    )
    assert row["result"] == "ok" and row["objects"] == len(listing.files)


def test_one_tcia_series(tmp_path):
    """A presentation state, as these series are the smallest: about 2 kB each."""
    result = radget.tcia(
        "RIDER Lung CT", download=True, groups="pr", limit=1, root=tmp_path, verbose=False
    )
    assert result["verify"]["reports"][0]["complete"] == 1


def test_a_small_cohort(tmp_path):
    """Real clinical tables of two datasets with the same patients, and one real mask."""
    root = tmp_path / "root"
    made = api.cohort_create(
        "kits",
        datasets="kits23,knight",
        require_outcome="OS",
        accept_licence=True,
        root=root,
        verbose=False,
    )
    assert made["incomplete"] == [] and made["people"] > 400
    report = api.cohort_report("kits", root=root, verbose=False)
    assert report["people"]["in_several_datasets"] == 300  # KNIGHT's patients, all in KiTS23
    assert [o["time_origin"] for o in report["outcomes"]] == ["surgery"]
    got = api.cohort_download(
        "kits", groups="seg", limit=1, accept_licence=True, root=root, verbose=False
    )
    (run,) = got["cohort_objects"]["kits23"]["seg"]
    assert (run["ok"], run["failed"]) == (1, 0)
