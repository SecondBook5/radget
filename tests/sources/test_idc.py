"""IDC manifests for collections other than NLST, built from the made-up index in fake_index.py."""

import csv
import hashlib
import json
import os

import pytest

from radget.errors import RadgetError
from radget.sources import idc, idc_tables, idc_transfers
from tests import fake_index, registry_helpers

UU_UUID = r"[0-9a-f]{2}/[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}"
pytestmark = pytest.mark.skipif(
    fake_index.duckdb is None, reason="duckdb (an idc-index dependency) is missing"
)


def rows(mdir):
    out = []
    for shard in sorted(mdir.glob("shard_*.csv")):
        with open(shard, encoding="utf-8", newline="") as fh:
            out.extend(csv.DictReader(fh))
    return out


@pytest.fixture
def lung(tmp_path):
    config = registry_helpers.write(
        tmp_path / "datasets.toml", tmp_path / "cohorts", registry_helpers.LUNGFAKE
    )
    fx = fake_index.standard()

    def build(*, dataset="lungfake", **kw):
        fake_index.build(dataset, fake_index.FakeClient(fx), config=config, **kw)
        return tmp_path / "cohorts" / dataset / "manifests" / "idc" / "v25"

    build.fx = fx
    build.root = tmp_path / "cohorts"
    return build


def test_default_download_is_every_modality_except_slides(lung):
    mdir = lung()
    got = rows(mdir)
    assert sorted({r["Modality"] for r in got}) == ["CT", "MR", "PT", "RTSTRUCT", "SEG"]
    assert len(got) == 10
    assert not [r for r in got if r["analysis_result_id"]]
    for r in got:
        assert r["group"] == r["Modality"].lower()
        assert __import__("re").match(rf"^{r['group']}/{UU_UUID}$", r["relpath"])
        assert r["relpath"].endswith("/" + r["crdc_series_uuid"])
    assert all(r["PatientID"].startswith("FAKE-lungfake-") for r in got)
    pt = next(r for r in got if r["Modality"] == "PT")
    assert pt["series_aws_url"].startswith("s3://idc-open-data-two/")
    card = json.loads((lung.root / "lungfake" / "DATASET.json").read_text(encoding="utf-8"))
    assert card["groups"]["ct"]["objects"] == 6 and card["release"] == "v25"


def test_mask_points_at_the_folder_of_its_image(lung):
    got = {r["SeriesInstanceUID"]: r for r in rows(lung())}
    seg = next(r for r in got.values() if r["Modality"] == "SEG")
    assert seg["segmented_relpath"] == got[seg["segmented_SeriesInstanceUID"]]["relpath"]
    assert seg["segmented_relpath"].startswith("ct/")


def test_summary(lung):
    mdir = lung()
    s = json.loads((mdir / "summary.json").read_text())
    assert (s["collection"], s["idc_data_version"], s["shards"]) == ("lungfake", "v25", 2)
    assert s["packages"] == fake_index.PACKAGES and s["repo_commit"] == fake_index.COMMIT
    assert s["created_utc"] == "2026-01-02T03:04:05Z"
    assert s["groups"] == ["ct", "pt", "mr", "rtstruct", "seg"]
    got = rows(mdir)
    assert s["series"] == len(got) and s["files"] == sum(int(r["instanceCount"]) for r in got)
    assert s["by_group"]["ct"]["series"] == 6
    assert (s["licenses"], s["source_DOIs"], s["analysis_results"]) == (
        ["CC BY 3.0"],
        ["10.0000/fake.lungfake"],
        {},
    )
    assert s["seg_masks"]["series"] == 1 and s["seg_masks"]["source_series_in_this_download"] == 1
    assert "FROM index WHERE collection_id = 'lungfake'" in s["query"]
    shards = sorted(mdir.glob("shard_*.csv"))
    assert s["shard_sha256"] == {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in shards}


def test_sizes_are_exact_bytes_and_decimal_terabytes(lung):
    """IDC's series_size_MB counts 10^6 bytes: a summary gives the exact bytes, and TB of 10^12 bytes."""
    lung.fx.add("lungfake", "CT", patient=1, files=2, size_mb=750_000.000001)
    lung.fx.add("lungfake", "CT", patient=2, files=3, size_mb=250_000.000002)
    mdir = lung()
    s = json.loads((mdir / "summary.json").read_text())
    got = rows(mdir)
    exact = sum(idc_transfers.expected_bytes(r) for r in got)
    ct = sum(idc_transfers.expected_bytes(r) for r in got if r["group"] == "ct")
    assert (s["bytes"], s["by_group"]["ct"]["bytes"]) == (exact, ct)
    assert s["size_TB"] == round(exact / 10**12, 3) == 1.001  # MB taken as 1024^2 bytes gave 0.954
    assert s["by_group"]["ct"]["size_TB"] == round(ct / 10**12, 3)
    card = json.loads((lung.root / "lungfake" / "DATASET.json").read_text(encoding="utf-8"))
    assert card["groups"]["ct"]["bytes"] == ct


def test_slides_and_analysis_results_only_when_asked_for(lung):
    got = rows(lung(groups="ct,pathology"))
    assert len([r for r in got if r["Modality"] == "SM"]) == 2
    got = rows(lung(groups="all", force=True))
    assert len(got) == 15
    ar = {r["relpath"].rsplit("/", 2)[0] for r in got if r["analysis_result_id"]}
    assert ar == {"expert/dicom_fake_nodules", "ai/bamf_aimi_annotations"}


def test_non_commercial_licence_is_recorded(lung):
    s = json.loads((lung(dataset="noncommercial") / "summary.json").read_text())
    assert (s["licenses"], s["series"]) == (["CC BY-NC 3.0"], 2)


@pytest.mark.parametrize(
    ("add", "fragment"),
    [
        ({"modality": "SEG", "ar": "new_fake_result"}, "new_fake_result"),
        ({"modality": "DX"}, "'DX'"),
        ({"modality": "CT", "bucket": "someone-elses-bucket"}, "series_aws_url"),
    ],
)
def test_unexpected_content_stops_the_build(lung, add, fragment):
    modality = add.pop("modality")
    lung.fx.add("lungfake", modality, patient=1, **add)
    with pytest.raises(RadgetError, match=fragment):
        lung()
    assert not (lung.root / "lungfake" / "manifests").exists()


def test_more_shards_than_series_stops_the_build(lung):
    with pytest.raises(RadgetError, match="at most 2"):
        lung(dataset="noncommercial", shards=3)


def test_collection_missing_from_the_index(tmp_path):
    config = registry_helpers.write(
        tmp_path / "d.toml",
        tmp_path,
        registry_helpers.LUNGFAKE.replace(
            'accession = "noncommercial"', 'accession = "not_in_idc"'
        ),
    )
    with pytest.raises(RadgetError, match="no series"):
        fake_index.build(
            "noncommercial", fake_index.FakeClient(fake_index.standard()), config=config
        )


def test_listing_counts_without_identifiers():
    with fake_index.installed(fake_index.FakeClient(fake_index.standard())):
        got = idc.listing("lungfake")
    assert {r["modality"] for r in got} >= {"CT", "SM", "SEG"}
    assert not any("PatientID" in r or "SeriesInstanceUID" in r for r in got)
    assert sum(r["series"] for r in got) == 15


def test_describe_counts_series_by_region_and_phase():
    fx = fake_index.FakeIndex()
    fx.add("descfake", "CT", files=120)
    fx.add("descfake", "CT", files=2)
    client = fake_index.FakeClient(fx)
    client.index["SeriesDescription"] = ["CHEST W/O CONTRAST", "Topogram"]
    client.index["BodyPartExamined"] = ["CHEST", "CHEST"]
    with fake_index.installed(client):
        got = idc.describe("descfake")
    assert {(r["region"], r["phase"], r["viable"]) for r in got} == {
        ("chest", "non_contrast", True),
        ("chest", "scout", False),
    }
    assert not any("SeriesDescription" in r for r in got)


def test_describe_applies_the_cohorts_region_rules():
    fx = fake_index.FakeIndex()
    fx.add("tcga_brca", "MG", files=120)
    client = fake_index.FakeClient(fx)
    client.index["SeriesDescription"] = ["MAMMO BILATERAL"]
    client.index["BodyPartExamined"] = ["BREAST"]
    with fake_index.installed(client):
        got = idc.describe("tcga_brca")
    assert [r["region"] for r in got] == ["chest_breast"]


def test_listing_rejects_unsafe_ids():
    with pytest.raises(RadgetError):
        idc.listing("x'; DROP")


@pytest.mark.skipif(
    os.environ.get("IDC_REAL_INDEX") != "1", reason="set IDC_REAL_INDEX=1 with idc-index installed"
)
def test_every_series_of_every_registered_collection_fits_a_group():
    """Against the installed index (loads ~3 GB): every series of every IDC dataset fits one of its groups."""
    from radget import registry

    c = idc_tables.client()
    for ds in registry.load().values():
        if ds.source != "idc":
            continue
        assert c.get_idc_version() == ds.release
        df = c.sql_query(idc.series_query(ds))
        assert len(df), f"{ds.dataset_id} is not in the installed index"
        ungrouped = df[df["group"].isna()]
        assert not len(ungrouped), (ds.dataset_id, ungrouped.groupby("Modality").size().to_dict())
        for g in ds.download:
            assert (df["group"] == g).any(), f"{ds.dataset_id}: download group {g} holds no series"
