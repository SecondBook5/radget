"""Manual companions: `radget import` of a file the user downloaded, and the registry entry for it."""

import hashlib
import json
import stat
import textwrap
import zipfile

import pytest

from radget import api, registry
from radget.cohort import dataset_manifests, links, pipeline
from radget.cohort.layout import paths_for
from radget.errors import ConfigError, IntegrityError, LicenceNotAccepted, RadgetError
from radget.fetching.placement import TransferFailed
from radget.sources import manual
from tests import registry_helpers

COMPANION = """
[datasets.lungfake]
title = "Lung fake"
summary = "A made-up collection."
source = "idc"
accession = "lungfake"
modalities = ["CT"]
body_regions = ["chest"]
licence = "CC BY 3.0"
citation = "Made up."
download = ["ct"]
[datasets.lungfake.groups]
ct = {{ modalities = ["CT"] }}
[[datasets.lungfake.companions]]
source = "manual"
accession = "Fake_Annotations"
title = "Made-up refined masks"
origin = "a made-up share, downloaded by the owner"
file_name = "Fake_Annotations.zip"
licence = "unverified - see notes"
citation = "Made up."
{extra}
"""


def config_with(tmp_path, extra="", name="d.toml"):
    return registry_helpers.write(
        tmp_path / name, tmp_path / "cohorts", COMPANION.format(extra=extra)
    )


def make_zip(path, members):
    with zipfile.ZipFile(path, "w") as z:
        for name, data in members.items():
            z.writestr(name, data)
    return path


@pytest.fixture
def local_zip(tmp_path):
    folder = tmp_path / "downloads"
    folder.mkdir()
    return make_zip(
        folder / "Fake_Annotations.zip", {"case_a/labels.nii.gz": b"mask a", "stations.csv": b"s"}
    )


def test_the_ct_lymph_nodes_companion_is_registered_as_manual():
    ds = registry.get("ct_lymph_nodes")
    (c,) = ds.companions
    assert (c.source, c.accession, c.file_name) == (
        "manual",
        "CT_NIH_Annotations",
        "CT_NIH_Annotations.zip",
    )
    assert "1iVCnZc1GHwtx9scyAXdANqz2HdQArTHn" in c.origin
    assert c.licence.startswith("unverified - see notes") and c.confirm
    assert c.dois == ("10.1080/21681163.2022.2043778",)
    # pinned from the owner's copy, so the HTML page Google Drive serves for some files is refused
    assert (c.sha256, c.bytes) == (
        "ab08c58627ee74e472d7075b400dc7bcc9bff3103960b33ffaae1f51de637d1c",
        1555532,
    )
    assert not ds.confirm  # the TCIA images keep their own, open licence


def test_import_copies_pins_records_and_verifies(tmp_path, local_zip):
    config = config_with(tmp_path)
    before = local_zip.read_bytes()
    out = api.import_("lungfake", local_zip, config=config, verbose=False)
    sha = hashlib.sha256(before).hexdigest()
    assert out["sha256"] == sha and out["verify"]["passed"] and out["import"]["ok"] == 1
    assert local_zip.read_bytes() == before  # the local file is read, never moved
    ds_dir = tmp_path / "cohorts" / "lungfake"
    (stored,) = (ds_dir / "companions" / "manual" / "Fake_Annotations" / "files").glob("*/*/*")
    oid = stored.parent.name
    assert stored.name == f"{oid}.zip" and stored.read_bytes() == before
    assert not stored.stat().st_mode & (stat.S_IWUSR | stat.S_IXUSR)  # read-only, never executable
    mdir = ds_dir / "manifests" / "manual" / f"Fake_Annotations-sha256-{sha[:12]}"
    assert out["zip_members"] == 2 and out["manifest_dir"] == str(mdir)
    summary = json.loads((mdir / "summary.json").read_text())
    assert (
        summary["acquisition"] == "manual"
        and summary["origin"] == "a made-up share, downloaded by the owner"
    )
    assert summary["sha256_expected_by_user"] is False
    assert "downloads" not in json.dumps(summary)  # no local paths in the record
    ledger = (mdir / "ledger" / "shard_000.tsv").read_text().splitlines()
    assert ledger[1].split("\t")[0] == oid and ledger[1].endswith(sha)
    card = json.loads((ds_dir / "DATASET.json").read_text(encoding="utf-8"))
    assert card["companions"][0]["origin"] == "a made-up share, downloaded by the owner"
    assert card["manifests"][0]["source"] == "manual"


def test_importing_the_same_file_again_changes_nothing_and_another_file_is_refused(
    tmp_path, local_zip
):
    config = config_with(tmp_path)
    api.import_("lungfake", local_zip, config=config, verbose=False)
    again = api.import_("lungfake", local_zip, config=config, verbose=False)
    assert again["import"]["skipped"] == 1 and again["verify"]["passed"]
    other = make_zip(tmp_path / "newer.zip", {"stations.csv": b"s2"})
    with pytest.raises(
        RadgetError, match=r"already holds another file .* a companion holds one file"
    ):
        api.import_("lungfake", other, config=config, verbose=False)
    releases = list((tmp_path / "cohorts" / "lungfake" / "manifests" / "manual").iterdir())
    assert len(releases) == 1  # the first file stays the only one, and verify and unpack see it


def test_a_zip_that_is_not_a_zip_archive_is_refused_before_anything_is_written(tmp_path):
    page = tmp_path / "Fake_Annotations.zip"  # what a share serves instead of a large file
    page.write_bytes(
        b"<!DOCTYPE html><html><body>Google Drive can't scan this file for viruses.</body></html>"
    )
    with pytest.raises(RadgetError, match=r"not a ZIP archive .* compare its size"):
        api.import_("lungfake", page, config=config_with(tmp_path), verbose=False)
    assert not (tmp_path / "cohorts" / "lungfake").exists()


TWO = """
[[datasets.lungfake.companions]]
source = "manual"
accession = "Other_Masks"
title = "Other made-up masks"
origin = "another made-up share"
licence = "unverified - see notes"
citation = "Made up."
"""


def test_each_manual_companion_keeps_its_manifests_and_all_are_verified(tmp_path, local_zip):
    config = config_with(tmp_path, TWO)
    with pytest.raises(RadgetError, match="several manual companions"):
        api.import_("lungfake", local_zip, config=config, verbose=False)
    first = api.import_(
        "lungfake", local_zip, companion="Fake_Annotations", config=config, verbose=False
    )
    same = api.import_("lungfake", local_zip, companion="Other_Masks", config=config, verbose=False)
    assert first["manifest_dir"] != same["manifest_dir"] and same["import"]["ok"] == 1
    ds, paths = dataset_manifests.resolve("lungfake", config=config)
    assert len(dataset_manifests.companion_manifests(ds, paths)) == 2
    report = api.verify("lungfake", deep=True, images=False, config=config, verbose=False)
    assert report["passed"] and len(report["reports"]) == 2
    assert {r["release"].split("-sha256-")[0] for r in report["reports"]} == {
        "Fake_Annotations",
        "Other_Masks",
    }


def test_download_of_companions_that_are_only_imported_points_to_radget_import(tmp_path):
    config = config_with(tmp_path)
    with pytest.raises(
        RadgetError, match=r"download Fake_Annotations\.zip yourself, then radget import lungfake"
    ):
        api.download("lungfake", companions=True, images=False, config=config, verbose=False)


def test_a_file_that_is_not_the_expected_one_is_refused_before_anything_is_written(
    tmp_path, local_zip
):
    config = config_with(tmp_path)
    with pytest.raises(IntegrityError, match="differs from the expected"):
        api.import_("lungfake", local_zip, expect_sha256="0" * 64, config=config, verbose=False)
    pinned = config_with(tmp_path, f'sha256 = "{"1" * 64}"', name="pinned.toml")
    with pytest.raises(IntegrityError, match="registry's pin"):
        api.import_("lungfake", local_zip, config=pinned, verbose=False)
    assert not (tmp_path / "cohorts" / "lungfake").exists()
    sha = hashlib.sha256(local_zip.read_bytes()).hexdigest()
    ok = api.import_("lungfake", local_zip, expect_sha256=sha.upper(), config=config, verbose=False)
    assert ok["verify"]["passed"]


def test_terms_to_confirm_are_asked_for_before_the_import(tmp_path, local_zip):
    config = config_with(tmp_path, 'confirm = "no licence stated"')
    with pytest.raises(LicenceNotAccepted, match="lungfake manual:Fake_Annotations"):
        api.import_("lungfake", local_zip, config=config, verbose=False)
    assert not (tmp_path / "cohorts" / "lungfake").exists()
    api.import_("lungfake", local_zip, accept_licence=True, config=config, verbose=False)
    card = json.loads(
        (tmp_path / "cohorts" / "lungfake" / "DATASET.json").read_text(encoding="utf-8")
    )
    assert (
        card["licence_confirmations"]["lungfake manual:Fake_Annotations"]["terms"]
        == "no licence stated"
    )


def test_import_needs_a_manual_companion_and_a_file(tmp_path, local_zip):
    config = registry_helpers.write(
        tmp_path / "plain.toml", tmp_path / "cohorts", registry_helpers.LUNGFAKE
    )
    with pytest.raises(RadgetError, match="has no manual companion"):
        api.import_("lungfake", local_zip, config=config, verbose=False)
    with pytest.raises(RadgetError, match="is not a file"):
        api.import_("lungfake", tmp_path, config=config_with(tmp_path), verbose=False)


def test_companion_runs_skip_manual_files_and_link_tables(tmp_path, local_zip, monkeypatch):
    config = config_with(tmp_path)
    monkeypatch.setattr(links, "imaging_patients", lambda mdir: {"FAKE-001"})
    ds, paths = dataset_manifests.resolve("lungfake", config=config)
    logged = []
    assert pipeline.build_companions(ds, paths, force=False, log=logged.append) == []
    assert "radget import lungfake <file>" in logged[0]
    api.import_("lungfake", local_zip, config=config, verbose=False)
    got = api.download("lungfake", companions=True, images=False, config=config, verbose=False)
    ((label, runs),) = got["companions"]["companions"].items()
    assert label.startswith("manual:Fake_Annotations-sha256-") and runs[0]["skipped"] == 1
    assert (
        dataset_manifests.link_counts_for(
            ds, paths, tmp_path, dataset_manifests.companion_manifests(ds, paths)
        )
        == {}
    )
    report = api.verify("lungfake", deep=True, images=False, config=config, verbose=False)
    assert report["passed"]


def test_a_manual_file_that_went_missing_is_never_fetched(tmp_path):
    with pytest.raises(TransferFailed, match="radget import") as e:
        manual.fetcher("r", None).fetch({"stored_name": "x.zip"}, tmp_path)
    assert not e.value.retry
    with pytest.raises(RadgetError, match="radget does not fetch manual companions"):
        manual.build_manifest(registry.get("ct_lymph_nodes"), [], tmp_path, release="r")


@pytest.mark.parametrize(
    ("extra", "fragment"),
    [
        ('origin = ""', "needs origin"),
        ('sha256 = "abc"', "64 lower-case hex"),
        ("bytes = -1", "size in bytes"),
    ],
)
def test_registry_checks_manual_companions(tmp_path, extra, fragment):
    text = COMPANION.format(extra=extra)
    if extra.startswith("origin"):
        text = text.replace('origin = "a made-up share, downloaded by the owner"\n', "")
    path = registry_helpers.write(tmp_path / "bad.toml", tmp_path, text)
    with pytest.raises(ConfigError, match=fragment):
        registry.load(path)


def test_manual_keys_only_go_with_manual_companions(tmp_path):
    gdc = textwrap.dedent(
        """
        [[datasets.lungfake.companions]]
        source = "gdc"
        accession = "TCGA-X"
        title = "t"
        licence = "l"
        citation = "c"
        data_types = ["Clinical Supplement"]
        origin = "somewhere"
        """
    )
    path = registry_helpers.write(
        tmp_path / "bad.toml",
        tmp_path,
        registry_helpers.LUNGFAKE.split("\n[datasets.noncommercial]")[0],
        gdc,
    )
    with pytest.raises(ConfigError, match="only go with source = 'manual'"):
        registry.load(path)
    path.write_text(path.read_text().replace('origin = "somewhere"', 'confirm = "terms"'))
    with pytest.raises(ConfigError, match="confirm only goes with"):
        registry.load(path)


def test_paths_of_the_manual_companion_follow_the_layout(tmp_path):
    p = paths_for(registry.get("ct_lymph_nodes"), root=tmp_path)
    assert p.companion_root("manual") == tmp_path / "ct_lymph_nodes" / "companions" / "manual"


def test_importing_the_file_again_replaces_a_damaged_copy(tmp_path, local_zip):
    config = config_with(tmp_path)
    api.import_("lungfake", local_zip, config=config, verbose=False)
    (stored,) = (tmp_path / "cohorts" / "lungfake" / "companions" / "manual").glob("*/*/*/*/*.zip")
    stored.parent.chmod(0o755)
    stored.chmod(0o644)
    stored.write_bytes(b"x" * stored.stat().st_size)
    assert not api.verify("lungfake", deep=True, images=False, config=config, verbose=False)[
        "passed"
    ]
    again = api.import_("lungfake", local_zip, config=config, verbose=False)
    assert again["import"]["ok"] == 1 and again["verify"]["passed"]
    assert stored.read_bytes() == local_zip.read_bytes()
    removed = next(
        (tmp_path / "cohorts" / "lungfake" / "manifests" / "manual").glob("*/ledger/removed.tsv")
    )
    assert removed.read_text().splitlines()[1].endswith("mismatch: md5 differs")


def test_refetching_companions_never_removes_an_imported_file(tmp_path, local_zip):
    config = config_with(tmp_path)
    api.import_("lungfake", local_zip, config=config, verbose=False)
    (stored,) = (tmp_path / "cohorts" / "lungfake" / "companions" / "manual").glob("*/*/*/*/*.zip")
    stored.parent.chmod(0o755)
    stored.chmod(0o644)
    stored.write_bytes(b"x" * stored.stat().st_size)
    assert not api.verify("lungfake", deep=True, images=False, config=config, verbose=False)[
        "passed"
    ]
    api.download(
        "lungfake",
        companions=True,
        images=False,
        refetch_mismatched=True,
        config=config,
        verbose=False,
    )
    assert (
        stored.exists()
    )  # radget cannot fetch it again, so it is left for radget import to replace
