"""DATASET.json: counts only, and the configuration it was written under."""

import json
import re

import pytest

from radget import api, registry
from radget.api import datasets as api_datasets
from radget.cohort import card, dataset_manifests
from radget.cohort.layout import paths_for
from tests import fake_index, registry_helpers

SHA = re.compile(r"^[0-9a-f]{64}$")


def test_card_records_the_registry_and_dataset_digests(tmp_path):
    config = registry_helpers.write(
        tmp_path / "d.toml", tmp_path / "cohorts", registry_helpers.LUNGFAKE
    )
    ds = registry.get("lungfake", config)
    written = card.write(ds, paths_for(ds))
    on_disk = json.loads((tmp_path / "cohorts" / "lungfake" / "DATASET.json").read_text())
    assert on_disk == written and on_disk["schema"] == "radget.dataset/1"
    assert SHA.match(on_disk["registry_sha256"]) and SHA.match(on_disk["dataset_entry_sha256"])

    # another dataset added to the registry: the file's digest changes, this dataset's settings do not
    config.write_text(config.read_text() + "\n# a comment\n")
    again = registry.get("lungfake", config)
    assert again.registry_sha256 != ds.registry_sha256
    assert card.dataset_sha256(again) == card.dataset_sha256(ds)
    # a changed setting changes the dataset digest; the cohort root does not
    changed = registry.Dataset(**{**ds.__dict__, "download": ("ct",)})
    moved = registry.Dataset(**{**ds.__dict__, "default_root": tmp_path / "elsewhere"})
    assert card.dataset_sha256(changed) != card.dataset_sha256(ds) == card.dataset_sha256(moved)


# DATASET.json digests of entries as they were before the registry learned zenodo sources, manual companions
# and confirm (computed on v0.1, 2026-11-17; those of nsclc_radiogenomics and rider_lung_ct on 2026-12-01, before
# it learned not_fetched and tcia_files companions): an entry that does not use them keeps its digest. NLST is
# not listed: its digest covers the folders it lies in, which a site file now gives.
BEFORE = {
    "nsclc_radiogenomics": "860e68fe935a391dc3728e2a67fc349ebd33d0dcf0e9cd9345d73ca0a40a2421",
    "rider_lung_ct": "56fdfcfd37ae8d200dff7f0601d1737802f552811cada82fc67915cff1edbb2c",
    "coltea": "ca25a32b98fb5a4247e7dd42b555a7d154c5c63ef93cd429fcaee0b9d1bf8c43",
    "msk_mind": "810c718c36a9aebf3322ab01df2aa8f7acf680e97df1f5ec2e302f13066746fe",
}


def test_digests_of_unchanged_entries_are_stable():
    for did, digest in BEFORE.items():
        assert card.dataset_sha256(registry.get(did)) == digest, did
    ds = registry.get("nsclc_radiogenomics")
    confirmed = registry.Dataset(**{**ds.__dict__, "confirm": "non-commercial use only"})
    assert (
        card.dataset_sha256(confirmed) != BEFORE["nsclc_radiogenomics"]
    )  # a setting in use counts


LEFT_OUT = "Slides: only at TCIA, as an Aspera package."


def test_the_card_info_and_a_download_say_what_is_not_fetched(tmp_path, monkeypatch):
    said: list[str] = []
    monkeypatch.setattr(
        api_datasets, "log", said.append
    )  # the radget logger keeps the stderr of its first use
    download = 'download = ["ct", "pt", "mr", "rtstruct", "seg"]'
    table = registry_helpers.LUNGFAKE.replace(download, f'{download}\nnot_fetched = ["{LEFT_OUT}"]')
    config = registry_helpers.write(tmp_path / "d.toml", tmp_path / "cohorts", table)
    ds = registry.get("lungfake", config)
    assert card.write(ds, paths_for(ds))["not_fetched"] == [LEFT_OUT]
    assert api.info("lungfake", config=config, json=True, verbose=False)[0]["not_fetched"] == [
        LEFT_OUT
    ]
    assert api.download("lungfake", images=False, config=config)["not_fetched"] == [LEFT_OUT]
    assert said == [f"lungfake: not fetched: {LEFT_OUT}"]
    assert "not_fetched" not in api.download(
        "noncommercial", images=False, config=config, verbose=False
    )


def test_info_shows_the_terms_of_a_tcia_files_companion(tmp_path):
    companion = (
        '[[datasets.lungfake.companions]]\nsource = "tcia_files"\naccession = "lungfake-page"\ntitle = "t"\n'
        'licence = "CC BY-NC 4.0"\ncitation = "c"\nconfirm = "non-commercial use only"\n'
        f'files = [{{ name = "a.csv", bytes = 3, sha256 = "{"ab" * 32}" }}]\n\n[datasets.noncommercial]'
    )
    table = registry_helpers.LUNGFAKE.replace("[datasets.noncommercial]", companion)
    config = registry_helpers.write(tmp_path / "d.toml", tmp_path / "cohorts", table)
    shown = api.info("lungfake", config=config, json=True, verbose=False)[0]["companions"]
    assert shown == [
        {
            "source": "tcia_files",
            "accession": "lungfake-page",
            "title": "t",
            "licence": "CC BY-NC 4.0",
            "terms_to_confirm": "non-commercial use only",
        }
    ]


@pytest.mark.skipif(fake_index.duckdb is None, reason="duckdb (an idc-index dependency) is missing")
def test_release_and_groups_are_those_of_the_manifest_downloads_use(tmp_path):
    """After the registry moves from IDC v25 to v26, and back: both manifests are on disk."""
    fx = fake_index.FakeIndex()
    fx.add("tinyfake", "CT", files=2, size_mb=0.0002)
    fx.add("tinyfake", "SEG", files=1, size_mb=0.0001)
    v25 = registry_helpers.write(
        tmp_path / "v25.toml", tmp_path / "cohorts", registry_helpers.TINYFAKE
    )
    v26 = tmp_path / "v26.toml"
    v26.write_text(v25.read_text().replace('idc = "v25"', 'idc = "v26"'))

    def shown():
        written = json.loads((tmp_path / "cohorts" / "tinyfake" / "DATASET.json").read_text())
        assert len(written["manifests"]) == len(
            list((tmp_path / "cohorts").glob("tinyfake/manifests/idc/*"))
        )
        return written["release"], sorted(written["groups"])

    def build(release, config, **kw):
        fake_index.build(
            "tinyfake", fake_index.FakeClient(fx, release), config=config, shards=1, **kw
        )

    build("v25", v25)
    assert shown() == ("v25", ["ct", "seg"])
    ds = registry.get("tinyfake", v26)
    dataset_manifests.write_card(ds, paths_for(ds))
    assert shown() == ("v25", ["ct", "seg"])  # the registry moved on, but v25 is all there is
    build("v26", v26, groups="ct")
    assert shown() == ("v26", ["ct"])
    build("v25", v25, force=True)  # the registry pins v25 again: downloads use it, newest or not
    assert shown() == ("v25", ["ct", "seg"])


def test_the_card_names_a_manifest_folder_with_forward_slashes(tmp_path):
    """The same on every system, so that a card still reads right where a dataset was copied to."""
    fx = fake_index.FakeIndex()
    fx.add("tinyfake", "CT", files=2, size_mb=0.0002)
    config = registry_helpers.write(
        tmp_path / "d.toml", tmp_path / "cohorts", registry_helpers.TINYFAKE
    )
    fake_index.build("tinyfake", fake_index.FakeClient(fx), config=config, shards=1)
    written = json.loads((tmp_path / "cohorts" / "tinyfake" / "DATASET.json").read_text())
    assert [m["path"] for m in written["manifests"]] == ["manifests/idc/v25"]
