"""The Zenodo source, against recorded API answers (tests/fixtures/zenodo) and a stand-in HTTP layer.

The fixtures are the Zenodo API's answers for the registered records (GET /api/records/<id>, fetched
2026-11-17; WAW-TACE's on 2026-12-01), trimmed to the fields radget reads. Nothing is downloaded.
"""

import copy
import hashlib
import json
import uuid
from pathlib import Path

import pytest

from radget import api, registry
from radget.api import sources as source_api
from radget.cohort import card, manifests
from radget.cohort.layout import object_relpath, paths_for
from radget.errors import (
    AccessRefused,
    ConfigError,
    IntegrityError,
    LicenceNotAccepted,
    RadgetError,
)
from radget.fetching.placement import TransferFailed
from radget.sources import zenodo
from tests import fake_index
from tests.http_fakes import FakeHTTP

FIXTURES = Path(__file__).resolve().parent.parent / "fixtures" / "zenodo"
RECORDS = {p.stem: json.loads(p.read_text(encoding="utf-8")) for p in FIXTURES.glob("*.json")}
# Verified against the record pages and the API on 2026-11-17, WAW-TACE and CHAOS on 2026-12-01, BAMF-AIMI on
# 2026-12-08 (sizes in bytes, Zenodo's MD5s).
VERIFIED = {
    "waw_tace_2": {  # read from Zenodo on 2026-12-30
        "WAW-TACE-2_dataset_description.md": ("tables", 10407, "4eed4e7fa4958169d4c712e9781174f4"),
        "clinical_data_definitions_wawtace2.csv": (
            "tables",
            4840,
            "35acd85a03a7853bc7263ea96a7061de",
        ),
        "clinical_data_wawtace2.csv": ("tables", 22967, "97331a5d1f2c55712ef42742610a6d0c"),
        "follow_up_wawtace2.zip": ("tables", 38505, "df7f99b0efd46c5eba7daee95be68a68"),
        "mri_coregistered_1_wawtace2.zip": (
            "mri_coregistered",
            12375808638,
            "6c6d34d2fbf9dd1770c0f3a05764ecdf",
        ),
        "mri_coregistered_2_wawtace2.zip": (
            "mri_coregistered",
            12650998845,
            "559601a7cd40152ec03a29ea9a25e101",
        ),
        "mri_coregistered_3_wawtace2.zip": (
            "mri_coregistered",
            13318240320,
            "2875d0fd0785e74ea503fd05731cc157",
        ),
        "mri_coregistered_4_wawtace2.zip": (
            "mri_coregistered",
            16523117223,
            "7324ee16b91b029175c87219410cc680",
        ),
        "mri_coregistered_metadata.csv": ("tables", 365360, "925ba3d38d26d4b1cfe3062cf90ffc97"),
        "mri_raw_1_wawtace2.zip": ("mri_raw", 3973706589, "ffbf156dff9fe588b0cbb0ff649069dd"),
        "mri_raw_2_wawtace2.zip": ("mri_raw", 4637664557, "4f07742e12c7e5dac10ce08c8b5c65f1"),
        "mri_raw_3_wawtace2.zip": ("mri_raw", 5313792899, "7484f2bdfc0e588df3de816f73bd6a78"),
        "mri_raw_4_wawtace2.zip": ("mri_raw", 7263547384, "4a58f1a5dc8701409941605ade73e596"),
        "mri_raw_metadata.csv": ("tables", 513018, "a8d988c7d42cdefaef05d1d231d4881f"),
        "organ_masks_wawtace2.zip": ("organ_masks", 87103055, "ba835d6fb41478cb466db775d07ae0ba"),
        "tumor_masks_R1_R2_wawtace2.zip": (
            "tumor_masks",
            1505047,
            "62e013658e3ca1de8b91afb366462b26",
        ),
    },
    "bamf_aimi": {
        "brain-mr.zip": ("brain_mr", 40125460, "61ea0e3e3bca0ed181421b92c7d51a64"),
        "breast-fdg-pet-ct.zip": ("breast_fdg_pet_ct", 805071, "7a0e9dca5934f7c448bdfdd7e5fe5c3b"),
        "breast-mr.zip": ("breast_mr", 248590943, "5ec911c56465b33d5db65cafb87bd98b"),
        "kidney-ct.zip": ("kidney_ct", 11062563, "dcb82c33ff78a726d28808710842b419"),
        "liver-ct.zip": ("liver_ct", 4675291, "160b441da41631893e09ea3ee77d7688"),
        "liver2-ct.zip": ("liver2_ct", 31177969, "2826f1d85425e5245bde9005b3872c9c"),
        "liver-mr.zip": ("liver_mr", 1714642, "68762aac6c048b75cfd920dbfa494744"),
        "lung-ct.zip": ("lung_ct", 72738680, "54591ab911a8d41e328cd768b240dce9"),
        "lung2-ct.zip": ("lung2_ct", 258156089, "8cf4858149a1fbef0c6718e93b5c6b4a"),
        "lung-fdg-pet-ct.zip": ("lung_fdg_pet_ct", 9722829, "ca277d2723474c4842f4ca3ec89eac67"),
        "prostate-mr.zip": ("prostate_mr", 7529759, "753b6c7b5b281aece03724298bacbdb7"),
    },
    "chaos": {
        "CHAOS_Train_Sets.zip": ("train", 890771694, "df21053002a1cc86df918a87da3b2c19"),
        "CHAOS_Test_Sets.zip": ("test", 1091803676, "da6efc17118d7375654ab268473a5555"),
    },
    "waw_tace": {
        "ct_scans_1_4_wawtace_09_05_24.zip": (
            "ct",
            10358496494,
            "f099086c3b2f8f3c4c1397a9487da91f",
        ),
        "ct_scans_2_4_wawtace_09_05_24.zip": (
            "ct",
            10504420816,
            "011421e5ab94c40a86930fddfe869187",
        ),
        "ct_scans_3_4_wawtace_09_05_24.zip": (
            "ct",
            12800544288,
            "c1ce003a5b1a3a1c8fb2be82adc6d419",
        ),
        "ct_scans_4_4_wawtace_09_05_24.zip": (
            "ct",
            13487114834,
            "beffa045d5e81edc03b5c9fd9b27c687",
        ),
        "tumor_masks_wawtace_v1_08_05_2024.zip": (
            "tumor_masks",
            2295210,
            "4a835d7a90aa952284d02e16baf4beff",
        ),
        "organ_masks_wawtace_09_05_2024.zip": (
            "organ_masks",
            1040633161,
            "701218bd108621d81596132921da1ed6",
        ),
        "clinical_data_wawtace_v2_15_07_2024.xlsx": (
            "tables",
            49182,
            "fb7aa2803eae6d75745203602b6d385a",
        ),
        "ct_hcc_metadata_v2.csv": ("tables", 16240, "c23daef027541e77b3f1fb66c3d8d1f7"),
        "radiomics_data_wawtace_09_05_2024.xlsx": (
            "tables",
            22442351,
            "b65e8169d0f4fe1f4e112cdb058c8c5b",
        ),
        "supplementary_table_s1_definitions_v2.xlsx": (
            "tables",
            10579,
            "fd9fb1cd1c7279882ad7edf6563b1a8d",
        ),
    },
    "synthrad2025_train": {
        "synthRAD2025_Task1_Train.zip": ("mr_ct", 14846718591, "241d98a784fda1a94d376b9e9b49162d"),
        "synthRAD2025_Task2_Train.zip": (
            "cbct_ct",
            11978062547,
            "1a39969f6d6c95113189ab284c3e57e7",
        ),
    },
    "recist_ct": {
        "README.md": ("readme", 8148, "075dcf7f1a8eb7f4cf43770c8a1cb716"),
        "final-formatted.zip": ("archive", 4661273139, "627c8bfe6ee55fe21b10c64864ad3b36"),
    },
    "totalsegmentator_mri": {
        "TotalsegmentatorMRI_dataset_v300.zip": (
            "archive",
            15201570846,
            "33622489fbea62de33410031fd7cbf61",
        ),
    },
}


def serve(fake, records):
    """Answer GET /api/records/<id> from records (a dict of record id -> JSON)."""

    def get(url, params, headers):
        rid = url.rsplit("/", 1)[1]
        if rid not in records:
            raise RadgetError(f"{url}: HTTP 404")
        return copy.deepcopy(records[rid])

    fake.get = get
    return fake


@pytest.fixture
def zen(monkeypatch):
    return serve(FakeHTTP().install(monkeypatch), RECORDS)


def tiny_record(rid="900001", licence="cc-by-4.0", files=None):
    """A made-up open record with small files; returns (record JSON, {url: bytes})."""
    files = files or {"scans.zip": b"zip bytes", "README.md": b"# read me"}
    rec = {
        "id": int(rid),
        "conceptrecid": "900000",
        "doi": f"10.5281/zenodo.{rid}",
        "conceptdoi": "10.5281/zenodo.900000",
        "metadata": {
            "title": "A made-up record",
            "publication_date": "2026-01-02",
            "access_right": "open",
            "creators": [{"name": "Doe, Jane"}, {"name": "Roe, Richard"}],
            "version": "2.0",
            "license": {"id": licence},
            "relations": {"version": [{"index": 1, "is_last": True}]},
        },
        "files": [],
    }
    served = {}
    for name, data in files.items():
        url = f"https://zenodo.org/api/records/{rid}/files/{name}/content"
        rec["files"].append(
            {
                "key": name,
                "size": len(data),
                "checksum": f"md5:{hashlib.md5(data).hexdigest()}",
                "links": {"self": url},
            }
        )
        served[url] = data
    return rec, served


TINY = """
[datasets.tiny_zenodo]
title = "Tiny Zenodo"
summary = "A made-up record."
source = "zenodo"
accession = "900001"
modalities = ["MR"]
body_regions = []
licence = "{licence}"
citation = "Made up."
{confirm}
download = ["archive", "readme"]
[datasets.tiny_zenodo.groups]
archive = {{ files = ["*.zip"] }}
readme = {{ files = ["README.md"] }}
"""


def tiny_registry(tmp_path, licence="CC BY 4.0 (cc-by-4.0)", confirm=""):
    from tests import registry_helpers

    entry = TINY.format(licence=licence, confirm=f'confirm = "{confirm}"' if confirm else "")
    return registry_helpers.write(tmp_path / "d.toml", tmp_path / "cohorts", entry)


# --- the registered records -----------------------------------------------------------------------------


def test_registered_zenodo_datasets_and_their_terms():
    datasets = {d.dataset_id: d for d in registry.load().values() if d.source == "zenodo"}
    assert {d: datasets[d].accession for d in datasets} == {
        "synthrad2025_train": "15373853",
        "recist_ct": "17788162",
        "rad_chestct": "6406114",
        "totalsegmentator_mri": "22688334",
        "waw_tace": "12741586",
        "waw_tace_2": "24542854",
        "chaos": "3431873",
        "bamf_aimi": "13244892",
    }
    assert {d for d, ds in datasets.items() if ds.confirm} == {
        "synthrad2025_train",
        "rad_chestct",
        "chaos",
        "waw_tace_2",
    }
    assert (
        "cc-by-nc-sa-4.0" in datasets["chaos"].licence
        and "share alike" in datasets["chaos"].confirm
    )
    assert "cc-by-nc-4.0" in datasets["synthrad2025_train"].licence
    assert (
        "cc-by-4.0" in datasets["recist_ct"].licence
        and "cc-by-4.0" in datasets["totalsegmentator_mri"].licence
    )
    assert (
        "cc-by-4.0" in datasets["waw_tace"].licence and "cc-by-4.0" in datasets["bamf_aimi"].licence
    )
    assert "No licence in the Zenodo record" in datasets["rad_chestct"].licence
    for d in datasets.values():
        assert f"10.5281/zenodo.{d.accession}" in d.dois


@pytest.mark.parametrize("did", sorted(VERIFIED))
def test_manifest_of_a_registered_record_matches_the_verified_files(did, zen, tmp_path):
    ds = registry.get(did)
    with fake_index.fixed_provenance():
        s = zenodo.build_manifest(
            ds, tmp_path, groups=ds.group_names, shards=ds.shards, release=ds.accession
        )
    rows = {r["file_name"]: r for r in manifests.rows(tmp_path, s)}
    assert {n: (r["group"], int(r["bytes"]), r["md5"]) for n, r in rows.items()} == VERIFIED[did]
    for name, r in rows.items():
        assert r["object_id"] == str(uuid.uuid5(uuid.NAMESPACE_URL, r["url"]))
        assert r["relpath"] == object_relpath(r["group"], r["object_id"])
        assert name not in r["relpath"] and r["stored_name"].startswith(r["object_id"])
        assert r["url"] == f"https://zenodo.org/api/records/{ds.accession}/files/{name}/content"
    assert s["release"] == ds.accession and s["latest_version"] is True
    assert s["doi"] == f"10.5281/zenodo.{ds.accession}"
    assert s["record_licence"] in ds.licence
    assert s["shards"] == min(ds.shards, len(rows))


def test_synthrad_fetches_only_the_mr_task_by_default_and_is_found_by_region(zen, tmp_path):
    ds = registry.get("synthrad2025_train")
    assert ds.download == ("mr_ct",) and ds.group("mr_ct").files == (
        "synthRAD2025_Task1_Train.zip",
    )
    assert set(ds.body_regions) == {"head_neck", "chest", "abdomen"}
    with fake_index.fixed_provenance():
        s = zenodo.build_manifest(
            ds, tmp_path, groups=list(ds.download), shards=ds.shards, release=ds.accession
        )
    assert [r["file_name"] for r in manifests.rows(tmp_path, s)] == ["synthRAD2025_Task1_Train.zip"]
    assert (s["shards"], s["bytes"]) == (1, 14846718591)
    found = api.search(modality="MR", region="chest", json=True, verbose=False)
    assert "synthrad2025_train" in {r["radget_dataset"] for r in found if r["origin"] == "registry"}
    assert "recist_ct" in {
        r["radget_dataset"] for r in api.search(region="abdomen", json=True, verbose=False)
    }


def test_chaos_fetches_both_zips_one_per_task_and_asks_for_its_terms(zen, tmp_path):
    ds = registry.get("chaos")
    assert set(ds.download) == set(ds.group_names) == {"train", "test"}
    assert (ds.modalities, ds.body_regions, ds.shards) == (("CT", "MR"), ("abdomen",), 2)
    with fake_index.fixed_provenance():
        s = zenodo.build_manifest(
            ds, tmp_path, groups=list(ds.download), shards=ds.shards, release=ds.accession
        )
    got = {
        r["file_name"]: (r["group"], int(r["bytes"]), r["md5"]) for r in manifests.rows(tmp_path, s)
    }
    assert got == VERIFIED["chaos"] and s["record_licence"] == "cc-by-nc-sa-4.0"
    assert [len(manifests.read_csv(tmp_path / manifests.shard_name(k))) for k in range(2)] == [1, 1]
    with pytest.raises(LicenceNotAccepted, match="non-commercial use only, share alike"):
        api.download("chaos", root=tmp_path / "cohorts", verbose=False)
    found = api.search(["chaos"], modality="MR", region="abdomen", json=True, verbose=False)
    assert "chaos" in {r["radget_dataset"] for r in found if r["origin"] == "registry"}


def test_bamf_aimi_fetches_every_task_zip_by_default(zen, tmp_path):
    ds = registry.get("bamf_aimi")
    assert list(ds.download) == list(ds.group_names) and len(ds.download) == 11
    assert (ds.modalities, ds.shards) == (("SEG",), 1) and not ds.confirm
    with fake_index.fixed_provenance():
        s = zenodo.build_manifest(
            ds, tmp_path, groups=list(ds.download), shards=ds.shards, release=ds.accession
        )
    got = {
        r["file_name"]: (r["group"], int(r["bytes"]), r["md5"]) for r in manifests.rows(tmp_path, s)
    }
    assert got == VERIFIED["bamf_aimi"] and s["record_licence"] == "cc-by-4.0"
    assert sum(b for _, b, _ in got.values()) == 686299296
    found = api.search(["segmentations"], modality="SEG", region="brain", json=True, verbose=False)
    assert "bamf_aimi" in {r["radget_dataset"] for r in found if r["origin"] == "registry"}


def test_waw_tace_fetches_every_file_by_default_one_ct_zip_per_task(zen, tmp_path):
    ds = registry.get("waw_tace")
    assert set(ds.download) == set(ds.group_names) == {"ct", "tumor_masks", "organ_masks", "tables"}
    assert (ds.modalities, ds.body_regions, ds.shards) == (("CT",), ("abdomen",), 5)
    with fake_index.fixed_provenance():
        s = zenodo.build_manifest(
            ds, tmp_path, groups=list(ds.download), shards=ds.shards, release=ds.accession
        )
    got = list(manifests.rows(tmp_path, s))
    assert len(got) == 10 and s["bytes"] == sum(
        size for _, size, _ in VERIFIED["waw_tace"].values()
    )
    ct_zips = [
        sum(r["group"] == "ct" for r in manifests.read_csv(tmp_path / manifests.shard_name(k)))
        for k in range(5)
    ]
    assert sorted(ct_zips) == [0, 1, 1, 1, 1]
    found = api.search(
        ["hepatocellular"], modality="CT", region="abdomen", json=True, verbose=False
    )
    assert "waw_tace" in {r["radget_dataset"] for r in found if r["origin"] == "registry"}


def test_restricted_record_is_refused_and_nothing_is_fetched(zen, tmp_path):
    ds = registry.get("rad_chestct")
    with pytest.raises(AccessRefused, match="restricted") as e:
        zenodo.build_manifest(ds, tmp_path, groups=["files"], shards=1, release="6406114")
    assert "zenodo.org/records/6406114" in str(e.value)
    assert not (tmp_path / "summary.json").exists()
    assert [c[0] for c in zen.calls] == ["GET"]


def test_listing_shows_files_licence_and_terms(zen):
    rows = zenodo.listing("15373853")
    assert [r["file"] for r in rows] == [
        "synthRAD2025_Task1_Train.zip",
        "synthRAD2025_Task2_Train.zip",
    ]
    assert rows[0]["licence"] == "cc-by-nc-4.0" and rows[0]["terms_to_confirm"].endswith(
        "non-commercial use only"
    )
    restricted = zenodo.listing("6406114")
    assert restricted == [{**restricted[0], "file": None, "bytes": None, "md5": None}]
    assert restricted[0]["access"] == "restricted" and restricted[0]["licence"] is None


@pytest.mark.parametrize(
    ("licence", "want"),
    [
        ("cc-by-4.0", ""),
        ("cc0-1.0", ""),
        ("cc-by-nc-4.0", "licence cc-by-nc-4.0: non-commercial use only"),
        ("cc-by-nc-nd-4.0", "licence cc-by-nc-nd-4.0: non-commercial use only, no derivatives"),
        ("", "Zenodo record 900001 states no licence"),
    ],
)
def test_terms_that_need_a_confirmation(licence, want):
    rec, _ = tiny_record(licence=licence)
    assert zenodo.terms(rec) == want


def test_a_changed_licence_stops_the_build(monkeypatch, tmp_path):
    rec, _ = tiny_record(licence="cc-by-nc-4.0")
    serve(FakeHTTP().install(monkeypatch), {"900001": rec})
    ds = registry.get("tiny_zenodo", tiny_registry(tmp_path))
    with pytest.raises(RadgetError, match=r"is under cc-by-nc-4\.0"):
        zenodo.build_manifest(ds, tmp_path / "m", groups=["archive"], shards=1, release="900001")


def test_terms_on_zenodo_without_a_confirm_in_the_registry_stop_the_build(monkeypatch, tmp_path):
    rec, _ = tiny_record(licence="cc-by-nc-4.0")
    serve(FakeHTTP().install(monkeypatch), {"900001": rec})
    ds = registry.get("tiny_zenodo", tiny_registry(tmp_path, licence="CC BY-NC 4.0 (cc-by-nc-4.0)"))
    with pytest.raises(
        ConfigError, match=r"non-commercial use only, but \[datasets.tiny_zenodo\] has no confirm"
    ):
        zenodo.build_manifest(ds, tmp_path / "m", groups=["archive"], shards=1, release="900001")
    assert not (tmp_path / "m").exists()
    unstated, _ = tiny_record(licence="")
    serve(FakeHTTP().install(monkeypatch), {"900001": unstated})
    with pytest.raises(ConfigError, match="states no licence"):
        zenodo.build_manifest(ds, tmp_path / "m", groups=["archive"], shards=1, release="900001")


def test_every_registered_record_with_terms_asks_for_a_confirmation(zen, tmp_path):
    for ds in registry.load().values():
        if (
            ds.source == "zenodo"
            and ds.accession in RECORDS
            and RECORDS[ds.accession]["metadata"]["access_right"] == "open"
        ):
            assert bool(zenodo.terms(RECORDS[ds.accession])) <= bool(ds.confirm), ds.dataset_id


def test_a_file_that_fits_no_group_is_named(monkeypatch, tmp_path):
    rec, _ = tiny_record(files={"scans.zip": b"z", "extra.csv": b"c", "README.md": b"r"})
    serve(FakeHTTP().install(monkeypatch), {"900001": rec})
    ds = registry.get("tiny_zenodo", tiny_registry(tmp_path))
    with pytest.raises(RadgetError, match=r"fit no group .*\['extra.csv'\]"):
        zenodo.build_manifest(
            ds, tmp_path / "m", groups=["archive", "readme"], shards=1, release="900001"
        )


def test_a_concept_record_must_be_pinned_to_a_version(monkeypatch, tmp_path):
    rec, _ = tiny_record(rid="900002")
    serve(
        FakeHTTP().install(monkeypatch), {"900001": rec}
    )  # 900001 answers as its latest version, 900002
    ds = registry.get("tiny_zenodo", tiny_registry(tmp_path))
    with pytest.raises(ConfigError, match="accession = '900002'"):
        zenodo.build_manifest(ds, tmp_path / "m", groups=["archive"], shards=1, release="900001")
    with pytest.raises(ConfigError, match="not a Zenodo record id"):
        zenodo.record("10.5281/zenodo.900001")


def test_a_file_without_an_md5_is_refused(monkeypatch):
    rec, _ = tiny_record()
    rec["files"][0]["checksum"] = "sha1:abc"
    serve(FakeHTTP().install(monkeypatch), {"900001": rec})
    with pytest.raises(RadgetError, match="without an MD5"):
        zenodo.listing("900001")


# --- download, end to end -------------------------------------------------------------------------------


def test_manifest_download_verify_end_to_end(monkeypatch, tmp_path):
    rec, served = tiny_record()
    fake = serve(FakeHTTP().install(monkeypatch), {"900001": rec})
    fake.files.update(served)
    config = tiny_registry(tmp_path)
    built = api.manifest("tiny_zenodo", config=config, verbose=False)
    built_in = Path(built["images"]["manifest_dir"])
    assert built_in.as_posix().endswith("tiny_zenodo/manifests/zenodo/900001")
    got = api.download("tiny_zenodo", config=config, verbose=False)
    assert got["images"]["shards"][0]["ok"] == 2
    report = api.verify("tiny_zenodo", deep=True, config=config, verbose=False)
    assert report["passed"]
    stored = sorted((tmp_path / "cohorts" / "tiny_zenodo" / "images").glob("*/*/*/*"))
    assert sorted(p.read_bytes() for p in stored) == sorted(served.values())
    assert not any(
        n in str(p) for p in stored for n in ("scans", "README")
    )  # stored under object ids
    again = api.download("tiny_zenodo", config=config, verbose=False)
    assert again["images"]["shards"][0]["skipped"] == 2


def test_terms_are_confirmed_before_anything_is_fetched_and_recorded(monkeypatch, tmp_path):
    rec, served = tiny_record(licence="cc-by-nc-4.0")
    fake = serve(FakeHTTP().install(monkeypatch), {"900001": rec})
    fake.files.update(served)
    config = tiny_registry(
        tmp_path, licence="CC BY-NC 4.0 (cc-by-nc-4.0)", confirm="non-commercial use only"
    )
    api.manifest("tiny_zenodo", config=config, verbose=False)
    calls = len(fake.calls)
    with pytest.raises(LicenceNotAccepted, match="--accept-licence"):
        api.download("tiny_zenodo", config=config, verbose=False)
    assert len(fake.calls) == calls  # refused before any request
    api.download("tiny_zenodo", accept_licence=True, config=config, verbose=False)
    ds = registry.get("tiny_zenodo", config)
    written = card.read(paths_for(ds))
    assert written["licence_terms_to_confirm"] == "non-commercial use only"
    assert written["licence_confirmations"]["tiny_zenodo"]["terms"] == "non-commercial use only"


def test_a_file_whose_md5_differs_is_not_placed(monkeypatch, tmp_path):
    rec, served = tiny_record()
    fake = serve(FakeHTTP().install(monkeypatch), {"900001": rec})
    fake.files.update(
        {u: b"tampered!" if u.endswith("scans.zip/content") else d for u, d in served.items()}
    )
    row = {
        "object_id": "o",
        "url": rec["files"][0]["links"]["self"],
        "stored_name": "o.zip",
        "group": "archive",
    }
    part = tmp_path / "p"
    part.mkdir()
    with pytest.raises(TransferFailed, match="md5 differs"):
        zenodo.fetcher("900001", None).fetch(
            {**row, "bytes": "9", "md5": rec["files"][0]["checksum"][4:]}, part
        )


def test_source_module_lists_and_downloads_a_record_on_the_fly(monkeypatch, tmp_path):
    rec, served = tiny_record(licence="cc-by-nc-4.0")
    fake = serve(FakeHTTP().install(monkeypatch), {"900001": rec})
    fake.files.update(served)
    rows = source_api.zenodo("900001", json=True, verbose=False)
    assert {r["file"] for r in rows} == {"scans.zip", "README.md"}
    with pytest.raises(LicenceNotAccepted):
        source_api.zenodo("900001", download=True, root=tmp_path / "c", verbose=False)
    out = source_api.zenodo(
        "900001",
        download=True,
        files="*.zip",
        accept_licence=True,
        root=tmp_path / "c",
        verbose=False,
    )
    assert out["verify"]["passed"] and out["download"]["shards"][0]["ok"] == 1
    written = json.loads(
        (tmp_path / "c" / "zenodo_900001" / "DATASET.json").read_text(encoding="utf-8")
    )
    assert written["citation"].startswith(
        "Doe, Jane; Roe, Richard. A made-up record (version 2.0) [Data set]"
    )
    assert written["licence"] == "cc-by-nc-4.0"


def test_an_ad_hoc_rerun_with_other_files_rebuilds_the_manifest(monkeypatch, tmp_path):
    rec, served = tiny_record()
    fake = serve(FakeHTTP().install(monkeypatch), {"900001": rec})
    fake.files.update(served)
    first = source_api.zenodo(
        "900001", download=True, files="README.md", root=tmp_path, verbose=False
    )
    assert first["download"]["shards"][0]["ok"] == 1
    assert [c[0] for c in fake.calls].count("GET") == 1  # the record is fetched once per run
    second = source_api.zenodo("900001", download=True, files="*.zip", root=tmp_path, verbose=False)
    assert second["manifest"]["rebuilt_for_new_selection"] is True
    assert second["download"]["shards"][0]["ok"] == 1 and second["verify"]["passed"]
    summary = json.loads(
        (
            tmp_path / "zenodo_900001" / "manifests" / "zenodo" / "900001" / "summary.json"
        ).read_text()
    )
    assert summary["selection"] == {"files": ["*.zip"]} and summary["objects"] == 1
    third = source_api.zenodo("900001", download=True, files="*.zip", root=tmp_path, verbose=False)
    assert third["manifest"]["reused"] is True and third["download"]["shards"][0]["skipped"] == 1
    stored = sorted(p.read_bytes() for p in (tmp_path / "zenodo_900001" / "images").glob("*/*/*/*"))
    assert stored == sorted(served.values())  # the README fetched first stays


def test_restricted_record_is_refused_by_the_source_module(zen, tmp_path):
    with pytest.raises(AccessRefused):
        source_api.zenodo(
            "6406114", download=True, accept_licence=True, root=tmp_path, verbose=False
        )


# --- a copy the owner already has -----------------------------------------------------------------------


def test_a_copy_you_already_have_is_imported_as_the_published_file(monkeypatch, tmp_path):
    rec, served = tiny_record(licence="cc-by-nc-4.0")
    fake = serve(FakeHTTP().install(monkeypatch), {"900001": rec})
    fake.files.update(served)
    config = tiny_registry(
        tmp_path, licence="CC BY-NC 4.0 (cc-by-nc-4.0)", confirm="non-commercial use only"
    )
    copy_ = tmp_path / "laptop" / "scans.zip"
    copy_.parent.mkdir()
    copy_.write_bytes(served[rec["files"][0]["links"]["self"]])
    with pytest.raises(RadgetError, match="images manifest is not built"):
        api.import_("tiny_zenodo", copy_, accept_licence=True, config=config, verbose=False)
    api.manifest("tiny_zenodo", config=config, verbose=False)
    with pytest.raises(LicenceNotAccepted):
        api.import_("tiny_zenodo", copy_, config=config, verbose=False)
    got = api.import_("tiny_zenodo", copy_, accept_licence=True, config=config, verbose=False)
    assert (got["file_name"], got["group"], got["release"]) == ("scans.zip", "archive", "900001")
    assert got["import"]["ok"] == 1 and got["verify"]["passed"]
    assert copy_.read_bytes() == served[rec["files"][0]["links"]["self"]]  # read, never moved
    downloads = len([c for c in fake.calls if c[0] == "DOWNLOAD"])
    run = api.download("tiny_zenodo", accept_licence=True, config=config, verbose=False)["images"][
        "shards"
    ][0]
    assert (run["skipped"], run["ok"]) == (1, 1)
    assert (
        len([c for c in fake.calls if c[0] == "DOWNLOAD"]) == downloads + 1
    )  # only the README was fetched
    assert api.verify("tiny_zenodo", deep=True, config=config, verbose=False)["passed"]
    again = api.import_("tiny_zenodo", copy_, accept_licence=True, config=config, verbose=False)
    assert again["import"]["skipped"] == 1 and again["verify"]["passed"]


def test_a_copy_that_is_not_the_published_file_is_refused(monkeypatch, tmp_path):
    rec, served = tiny_record(files={"scans.zip": b"zip bytes, longer", "README.md": b"# read me"})
    serve(FakeHTTP().install(monkeypatch), {"900001": rec})
    config = tiny_registry(tmp_path)
    api.manifest("tiny_zenodo", config=config, verbose=False)
    altered = tmp_path / "scans.zip"
    altered.write_bytes(
        b"x" * len(served[rec["files"][0]["links"]["self"]])
    )  # same size, other bytes
    with pytest.raises(
        IntegrityError, match=r"has the size of \['scans.zip'\] but not its checksum"
    ):
        api.import_("tiny_zenodo", altered, config=config, verbose=False)
    other = tmp_path / "other.bin"
    other.write_bytes(b"no file of the record has this size")
    with pytest.raises(RadgetError, match="is none of tiny_zenodo's files"):
        api.import_("tiny_zenodo", other, config=config, verbose=False)
    assert not (tmp_path / "cohorts" / "tiny_zenodo" / "images").exists()


def test_import_and_unpack_take_the_folders_a_download_used(monkeypatch, tmp_path):
    import io
    import zipfile

    from radget import cli

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("case_1/mr.mha", b"made-up volume")
    rec, served = tiny_record(files={"scans.zip": buf.getvalue(), "README.md": b"# read me"})
    fake = serve(FakeHTTP().install(monkeypatch), {"900001": rec})
    fake.files.update(served)
    config = tiny_registry(tmp_path)
    where = [
        "--data-root",
        str(tmp_path / "staging" / "images"),
        "--manifest-root",
        str(tmp_path / "staging" / "m"),
    ]
    assert cli.main(["manifest", "tiny_zenodo", "--config", str(config), "-q", *where]) == 0
    assert cli.main(["download", "tiny_zenodo", "--config", str(config), "-q", *where]) == 0
    assert not (tmp_path / "cohorts" / "tiny_zenodo" / "images").exists()
    dest = tmp_path / "work" / "scans"
    code = cli.main(
        [
            "unpack",
            "tiny_zenodo",
            str(dest),
            "--config",
            str(config),
            "--release",
            "900001",
            "-q",
            *where,
        ]
    )
    assert code == 0 and (dest / "case_1" / "mr.mha").read_bytes() == b"made-up volume"
    copy_ = tmp_path / "scans.zip"
    copy_.write_bytes(buf.getvalue())
    assert (
        cli.main(["import", "tiny_zenodo", str(copy_), "--config", str(config), "-q", *where]) == 0
    )


def test_unpack_before_the_download_says_to_download(monkeypatch, tmp_path):
    rec, _ = tiny_record()
    serve(FakeHTTP().install(monkeypatch), {"900001": rec})
    config = tiny_registry(tmp_path)
    api.manifest("tiny_zenodo", config=config, verbose=False)
    with pytest.raises(
        RadgetError, match=r"scans\.zip is not downloaded yet: radget download tiny_zenodo"
    ):
        api.unpack("tiny_zenodo", tmp_path / "out", config=config, verbose=False)
    with pytest.raises(RadgetError, match=r"scans\.zip is not downloaded yet"):
        api.unpack(
            "tiny_zenodo", tmp_path / "out", file_name="scans.zip", config=config, verbose=False
        )


def test_a_damaged_download_is_found_by_deep_verify_and_refetched_on_request(monkeypatch, tmp_path):
    rec, served = tiny_record()
    fake = serve(FakeHTTP().install(monkeypatch), {"900001": rec})
    fake.files.update(served)
    config = tiny_registry(tmp_path)
    api.manifest("tiny_zenodo", config=config, verbose=False)
    api.download("tiny_zenodo", config=config, verbose=False)
    (stored,) = (tmp_path / "cohorts" / "tiny_zenodo" / "images" / "archive").glob("*/*/*.zip")
    stored.parent.chmod(0o755)
    stored.chmod(0o644)
    data = bytearray(stored.read_bytes())
    data[0] ^= 0xFF  # same size, other content
    stored.write_bytes(bytes(data))
    stored.chmod(0o444)
    stored.parent.chmod(0o555)
    assert api.verify("tiny_zenodo", config=config, verbose=False)["passed"]  # sizes only
    assert not api.verify("tiny_zenodo", deep=True, config=config, verbose=False)["passed"]
    with pytest.raises(IntegrityError, match="--refetch-mismatched"):
        api.unpack("tiny_zenodo", tmp_path / "out", config=config, verbose=False)
    again = api.download("tiny_zenodo", config=config, verbose=False)["images"]["shards"][0]
    assert (again["skipped"], again["ok"]) == (2, 0)  # a plain rerun never alters a finished object
    fixed = api.download("tiny_zenodo", refetch_mismatched=True, config=config, verbose=False)
    assert (fixed["images"]["shards"][0]["ok"], fixed["images"]["shards"][0]["skipped"]) == (1, 1)
    assert api.verify("tiny_zenodo", deep=True, config=config, verbose=False)["passed"]
    mdir = tmp_path / "cohorts" / "tiny_zenodo" / "manifests" / "zenodo" / "900001"
    removed = (mdir / "ledger" / "removed.tsv").read_text().splitlines()
    assert len(removed) == 2 and removed[1].endswith("mismatch: md5 differs")
    assert (
        api.download("tiny_zenodo", refetch_mismatched=True, config=config, verbose=False)[
            "images"
        ]["shards"][0]["skipped"]
        == 2
    )  # nothing listed any more: nothing removed


def test_refetch_removes_only_objects_that_still_do_not_check_out(monkeypatch, tmp_path):
    rec, served = tiny_record()
    fake = serve(FakeHTTP().install(monkeypatch), {"900001": rec})
    fake.files.update(served)
    config = tiny_registry(tmp_path)
    api.manifest("tiny_zenodo", config=config, verbose=False)
    api.download("tiny_zenodo", config=config, verbose=False)
    mdir = tmp_path / "cohorts" / "tiny_zenodo" / "manifests" / "zenodo" / "900001"
    oid = manifests.read_csv(mdir / "shard_000.csv")[0]["object_id"]
    (mdir / "incomplete.csv").write_text(
        f"object_id,relpath,status,note\n{oid},x,mismatch,md5 differs\n"
    )
    run = api.download("tiny_zenodo", refetch_mismatched=True, config=config, verbose=False)[
        "images"
    ]["shards"][0]
    assert run["skipped"] == 2 and not (mdir / "ledger" / "removed.tsv").exists()
