"""The on-disk layout: every registered dataset's folders follow data/layout.toml (docs/layout.md)."""

import re
import uuid
from pathlib import Path

import pytest

from radget import registry
from radget.cohort import layout
from radget.cohort.migration import plan as migrate_plan
from radget.errors import ConfigError, RadgetError
from tests import site_helpers

ROOT = Path("/cohorts")
SPEC = layout.spec()
ENTRIES = set(SPEC["rules"]["dataset_entries"])


def release_of(ds):
    return ds.release or "2026-01-02"


@pytest.mark.parametrize("did", sorted(registry.load()))
def test_every_registered_dataset_follows_the_spec(did):
    ds = registry.get(did)
    assert layout.rule("dataset_id").match(did)
    p = layout.paths_for(ds, root=ROOT)
    if ds.layout == "legacy_nlst":
        assert p.dataset_dir is None and p.companions is None and p.links is None
        assert p.clinical == ROOT / did / "clinical"
        assert p.as_dict()["clinical"] == str(ROOT / did / "clinical")
        assert p.images == ds.legacy["data_root"]
        assert (
            p.manifest_dir(ds.source, ds.release)
            == ds.legacy["manifest_root"] / f"idc_{ds.release}"
        )
        assert p.card == ds.legacy["manifest_root"] / "DATASET.json"
        return
    assert p.dataset_dir == ROOT / did
    for name, folder in (
        ("DATASET.json", p.card),
        ("images", p.images),
        ("companions", p.companions),
        ("manifests", p.manifests),
        ("links", p.links),
        ("clinical", p.clinical),
        ("logs", p.logs),
    ):
        assert folder == p.dataset_dir / name and name in ENTRIES
    assert p.as_dict()["clinical"] == str(p.clinical)
    m = p.manifest_dir(ds.source, release_of(ds))
    assert m == p.manifests / ds.source / release_of(ds)
    for c in ds.companions:
        assert layout.rule("accession").match(c.accession)
        assert p.companion_root(c.source) == p.companions / c.source
        assert p.link_table(c.source, c.accession) == p.links / f"{c.source}_{c.accession}.csv"
        assert p.manifest_dir(c.source, "dr46.0") == p.manifests / c.source / "dr46.0"


def test_only_nlst_uses_the_legacy_layout_and_only_where_a_site_file_says_so(site):
    assert {d.dataset_id for d in registry.load().values() if d.layout != "standard"} == {"nlst"}


def test_nlst_has_no_companion_where_its_older_layout_has_no_folder_for_one(request):
    assert [c.source for c in registry.get("nlst").companions] == ["hosted"]
    request.getfixturevalue("site")
    assert registry.get("nlst").companions == ()


def test_object_paths_follow_the_rules():
    u = str(uuid.uuid4())
    assert layout.bucket(u) == u[:2]
    assert re.fullmatch(SPEC["rules"]["uu"], layout.bucket("syn26722571"))
    assert layout.object_relpath("ct", u) == f"ct/{u[:2]}/{u}"
    assert (
        layout.object_relpath("expert", u, "lidc_annot_nlst501")
        == f"expert/lidc_annot_nlst501/{u[:2]}/{u}"
    )
    assert layout.companion_relpath("TCGA-LUAD", "gene_expression_quantification", u) == (
        f"TCGA-LUAD/gene_expression_quantification/{u[:2]}/{u}"
    )
    for source in ("idc", "tcia", "direct", "geo", "gdc", "pdc", "tcia_files"):
        layout.check_object_id(source, u)
    with pytest.raises(ConfigError):
        layout.check_object_id(
            "tcia_files", "features.xlsx"
        )  # a published file name never names a folder
    layout.check_object_id("synapse", "syn26722571")
    with pytest.raises(ConfigError):
        layout.check_object_id("synapse", "R01-001")  # an identifier never names a folder
    with pytest.raises(ConfigError):
        layout.check_object_id("tcia", "1.2.3.4.5")


@pytest.mark.parametrize("bad", ["../etc", "a/b", ".hidden", "", "x..y"])
def test_path_components_cannot_escape(bad):
    with pytest.raises(ConfigError):
        layout.companion_relpath("TCGA-LUAD", "files", bad)
    with pytest.raises(ConfigError):
        layout.object_relpath(bad, "00000000-0000-4000-8000-000000000001")


def test_overrides_for_one_run(site):
    ds = registry.get("nlst")
    p = layout.paths_for(ds, data_root="/d", manifest_root="/m")
    assert tuple(f.as_posix() for f in (p.images, p.manifest_dir("idc", "v26"), p.card)) == (
        "/d",
        "/m/idc_v26",
        "/m/DATASET.json",
    )
    p = layout.paths_for(registry.get("tcga_luad"), root="/r", manifest_root="/m")
    assert p.manifest_dir("idc", "v25").as_posix() == "/m/idc/v25"
    assert p.card.as_posix() == "/r/tcga_luad/DATASET.json"


def test_malformed_release_is_refused():
    with pytest.raises(ConfigError):
        layout.paths_for(registry.get("tcga_luad")).manifest_dir("idc", "../../etc")


def test_manifest_folder_entries_match_the_spec():
    rules = [re.compile(r) for r in SPEC["rules"]["manifest_entries"]]
    for name in (
        "shard_000.csv",
        "summary.json",
        "cases.csv",
        "incomplete.csv",
        "ledger",
        "verification_2026-01-02T030405Z.json",
        "migration_2026-01-02T030405Z.json",
    ):
        assert any(r.match(name) for r in rules), name
    assert not any(r.match("PatientID_map.csv") for r in rules)


def test_folder_options_expand_the_home_folder():
    ds = registry.get("tcga_luad")
    p = layout.paths_for(ds, root="~/cohorts", data_root="~/staging/images")
    assert p.dataset_dir == Path.home() / "cohorts" / "tcga_luad"
    assert p.images == Path.home() / "staging" / "images"


def test_a_site_can_keep_a_dataset_in_a_cohort_store(tmp_path, monkeypatch):
    text = site_helpers.SITE + '\n[datasets.lidc_idri]\nlayout = "cohort_store"\n'
    monkeypatch.setenv("RADGET_SITE", str(site_helpers.write(tmp_path / "site.toml", text)))
    ds = registry.get("lidc_idri")
    assert ds.layout == "cohort_store"
    p = layout.paths_for(ds)
    folder = Path(site_helpers.ROOT) / "lidc_idri" / "dicoms"
    assert (p.dataset_dir, p.card, p.images, p.manifests, p.logs) == (
        folder,
        folder / "DATASET.json",
        folder / "images",
        folder / "manifests",
        folder / "logs",
    )
    assert p.manifest_dir("idc", "v25") == folder / "manifests" / "idc" / "v25"
    assert p.clinical == Path(site_helpers.ROOT) / "lidc_idri" / "clinical"  # beside dicoms/
    assert (
        layout.paths_for(registry.get("rider_lung_ct")).dataset_dir
        == Path(site_helpers.ROOT) / "rider_lung_ct"
    )
    with pytest.raises(RadgetError, match="cohort store"):
        migrate_plan(ds)


def test_a_dataset_of_files_sits_in_a_cohort_stores_original_files_folder(tmp_path, monkeypatch):
    text = site_helpers.SITE + '\n[datasets.synthrad2025_train]\nlayout = "cohort_store_files"\n'
    monkeypatch.setenv("RADGET_SITE", str(site_helpers.write(tmp_path / "site.toml", text)))
    ds = registry.get("synthrad2025_train")
    assert ds.layout == "cohort_store_files"
    p = layout.paths_for(ds)
    folder = Path(site_helpers.ROOT) / "synthrad2025_train" / "original_files"
    assert (p.dataset_dir, p.card, p.images, p.manifests, p.logs) == (
        folder,
        folder / "DATASET.json",
        folder / "images",
        folder / "manifests",
        folder / "logs",
    )
    assert p.clinical == Path(site_helpers.ROOT) / "synthrad2025_train" / "clinical"
    with pytest.raises(RadgetError, match="cohort store"):
        migrate_plan(ds)
