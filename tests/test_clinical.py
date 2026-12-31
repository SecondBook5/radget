"""Which of a dataset's downloaded files are clinical, and whether each is there and checked (cohort/clinical.py).

Also how archives inside archives are opened (cohort/clinical_unpack.py).
"""

import dataclasses
import errno
import hashlib
import io
import json
import os
import shutil
import stat
import types
import unicodedata
import uuid
import zipfile
import zlib
from unittest import mock

import pytest

from radget import api, cli, registry
from radget.cohort import clinical, clinical_build, clinical_unpack, extract, manifests
from radget.cohort.dataset_manifests import resolve
from radget.errors import IntegrityError, RadgetError
from radget.registry import Companion, clinical_matches
from radget.sources import gdc, tcia_nlst
from tests import fake_index, site_helpers, stand_in
from tests.sources import test_manual
from tests.sources.test_tcia_files import (  # noqa: F401 - site is a fixture
    AML,
    companion,
    config_with,
    download,
    fetch,
    site,
)


def row(group="", name="x.csv"):
    """The columns of a manifest row that decide whether its file is clinical."""
    return {"group": group, "file_name": name, "stored_name": "0123.csv"}


def tcia_files(entries=None):
    """A tcia_files companion, with the registry's own rule (entries None) or its named files."""
    return Companion("tcia_files", AML, "t", "CC BY 4.0", "c", clinical=entries)


def gdc_project(entries=None):
    return Companion("gdc", "TCGA-LUAD", "t", "GDC open access", "c", clinical=entries)


# ----------------------------------------------------------------------
# The rule
# ----------------------------------------------------------------------


@pytest.mark.parametrize(
    "group",
    [
        "clinical_data",
        "clinical_data_image_annotations",
        "clinical_data_image_annotations_other",
        "clinical_data_other",
        "analysis_results_clinical_data",
    ],
)
def test_tcia_files_rows_are_clinical_by_their_type(group):
    assert clinical.is_clinical("tcia_files", None, row(group))


@pytest.mark.parametrize(
    "group",
    ["image_annotations", "image_annotations_other", "other", "nonclinical_data", "files", ""],
)
def test_tcia_files_rows_of_other_types_are_not(group):
    assert not clinical.is_clinical("tcia_files", None, row(group))


def test_only_gdc_project_tables_are_clinical():
    def is_clinical(name, group="clinical_supplement"):
        return clinical.is_clinical("gdc", None, row(group, name))

    assert is_clinical("nationwidechildrens.org_clinical_patient_luad.txt")
    assert is_clinical("nationwidechildrens.org_clinical_follow_up_v1.0_luad.txt")
    assert not is_clinical("nationwidechildrens.org_clinical.TCGA-00-0000.xml")
    assert not is_clinical("TCGA-00-0000.txt")
    assert not is_clinical("nationwidechildrens.org_clinical_patient_luad.xml")  # not a table
    assert not is_clinical(
        "nationwidechildrens.org_clinical_patient_luad.txt", "biospecimen_supplement"
    )


@pytest.mark.parametrize("source", ["geo", "pdc", "manual", "tcia_aspera", "idc", "zenodo"])
def test_other_sources_have_no_clinical_files_by_default(source):
    assert not clinical.is_clinical(source, None, row("clinical_data", "clinical.csv"))


@pytest.mark.parametrize("source", ["geo", "pdc", "manual", "tcia_aspera"])
def test_the_registry_can_name_the_clinical_files_of_any_companion(source):
    named = Companion(source, "acc", "t", "l", "c", clinical=("x.csv",))
    assert clinical.is_clinical(source, named, row("files", "x.csv"))
    assert not clinical.is_clinical(source, named, row("files", "y.csv"))


def test_an_override_never_brings_in_a_barcoded_gdc_name():
    barcoded = row("clinical_supplement", "nationwidechildrens.org_clinical.TCGA-00-0000.xml")
    assert not clinical.is_clinical("gdc", gdc_project(("*",)), barcoded)
    assert not clinical.is_clinical("gdc", gdc_project(("*.xml",)), barcoded)
    table = row("biospecimen_supplement", "nationwidechildrens.org_clinical_patient_luad.txt")
    assert clinical.is_clinical("gdc", gdc_project(("*",)), table)  # an explicit name is a choice


def test_an_override_decides_by_name_whatever_the_group():
    only_xlsx = tcia_files(("*.xlsx",))
    assert clinical.is_clinical("tcia_files", only_xlsx, row("other", "a.xlsx"))
    assert not clinical.is_clinical("tcia_files", only_xlsx, row("clinical_data", "b.csv"))
    assert not clinical.is_clinical("tcia_files", tcia_files(()), row("clinical_data", "a.xlsx"))
    assert clinical.is_clinical("tcia_files", tcia_files(None), row("clinical_data", "a.xlsx"))


def test_a_clinical_entry_matches_a_name_exactly_or_as_a_glob():
    assert clinical_matches("a.csv", "a.csv")
    assert clinical_matches("a.csv", "*.csv")
    assert clinical_matches("a[1].csv", "a[1].csv")  # the exact name, though a glob reads a class
    assert not clinical_matches("A.csv", "a.csv")  # case-sensitive
    assert not clinical_matches("b.csv", "a.csv")


def test_no_dataset_would_put_two_files_under_one_name():
    def stem(name):
        return (name[:-4] if name.lower().endswith(".zip") else name).casefold()

    clashes = {}
    for did, ds in registry.load().items():
        names = [f.name for c in ds.companions if c.source == "tcia_files" for f in c.files]
        names += [c.file_name for c in ds.companions if c.source == "manual" and c.file_name]
        names += [ds.extras["clinical"]] if "clinical" in ds.extras else []
        stems = [stem(name) for name in names]
        if len(set(stems)) != len(stems):
            clashes[did] = sorted(s for s in set(stems) if stems.count(s) > 1)
    assert clashes == {}


# ----------------------------------------------------------------------
# Listing what a download holds
# ----------------------------------------------------------------------

AML_FILE = "CPTAC-AML-Additional-Data-Elements_04142025.xlsx"


def downloaded_aml(tmp_path, site, extra=""):  # noqa: F811
    """A made-up dataset with CPTAC-AML's one clinical spreadsheet, downloaded.

    The download does not build the clinical folder here: the tests that follow build it themselves.
    """
    url = site.url_of(AML, 2)
    config = config_with(
        tmp_path, companion(site.pin(url), slug=AML, licence="CC BY 4.0", extra=extra)
    )
    with fake_index.fixed_provenance():
        api.manifest("lungfake", companions=True, images=False, config=config, verbose=False)
    with mock.patch.object(clinical, "after_download", return_value={}):
        download(config)
    return url, resolve("lungfake", config=config)


def test_a_downloaded_tcia_clinical_file_is_listed_and_checked(tmp_path, site):  # noqa: F811
    url, (ds, paths) = downloaded_aml(tmp_path, site)
    oid = str(uuid.uuid5(uuid.NAMESPACE_URL, url))
    (got,) = clinical.listed(ds, paths)
    assert (got.source, got.accession, got.name) == ("tcia_files", AML, AML_FILE)
    assert (got.object_id, got.licence, got.problem) == (oid, "CC BY 4.0", "")
    assert (
        got.origin == f"companions/tcia_files/{AML}/clinical_data_other/{oid[:2]}/{oid}/{oid}.xlsx"
    )
    assert got.path == paths.companion_root("tcia_files") / got.origin.split("tcia_files/", 1)[1]
    content = site.fake.files[url]
    assert (got.bytes, got.sha256, got.md5) == (
        len(content),
        hashlib.sha256(content).hexdigest(),
        "",
    )
    assert got.path.read_bytes() == content

    got.path.chmod(0o644)  # downloads are read-only
    got.path.write_bytes(b"not what TCIA served")
    (changed,) = clinical.listed(ds, paths)
    assert changed.problem.startswith("does not match its checksum (")
    assert "radget verify lungfake --deep" in changed.problem
    assert (
        "radget download lungfake --companions --no-images --refetch-mismatched" in changed.problem
    )
    assert AML_FILE not in changed.problem

    got.path.parent.chmod(0o755)
    shutil.rmtree(got.path.parent)
    (gone,) = clinical.listed(ds, paths)
    assert gone.problem == "not downloaded yet: radget download lungfake --companions --no-images"
    assert gone.name == AML_FILE  # still known: the manifest lists it


def test_a_companion_that_names_no_clinical_file_lists_none(tmp_path, site):  # noqa: F811
    _, (ds, paths) = downloaded_aml(tmp_path, site, extra="clinical = []\n")
    assert clinical.listed(ds, paths) == []


def test_a_companion_that_names_its_files_lists_them_whatever_their_type(tmp_path, site):  # noqa: F811
    _, (ds, paths) = downloaded_aml(tmp_path, site, extra='clinical = ["CPTAC-AML-*.xlsx"]\n')
    assert [f.name for f in clinical.listed(ds, paths)] == [AML_FILE]


def test_a_dataset_without_a_manifest_or_companions_lists_nothing(tmp_path):
    ds, paths = resolve("lungfake", config=config_with(tmp_path))
    assert clinical.listed(ds, paths) == []


def test_an_imported_file_is_clinical_only_when_the_registry_names_it(tmp_path):
    archive = test_manual.make_zip(
        tmp_path / "Fake_Annotations.zip", {"case_a/labels.nii.gz": b"m"}
    )
    plain = test_manual.config_with(tmp_path)
    api.import_("lungfake", archive, config=plain, verbose=False)
    assert clinical.listed(*resolve("lungfake", config=plain)) == []  # no source rule for manual

    named = test_manual.config_with(tmp_path, extra='clinical = ["Fake_*.zip"]', name="named.toml")
    ds, paths = resolve("lungfake", config=named)
    (got,) = clinical.listed(ds, paths)
    assert (got.source, got.accession, got.name) == (
        "manual",
        "Fake_Annotations",
        "Fake_Annotations.zip",
    )
    assert got.problem == "" and got.sha256 == hashlib.sha256(archive.read_bytes()).hexdigest()

    got.path.chmod(0o644)
    got.path.write_bytes(b"x" * got.bytes)
    (changed,) = clinical.listed(ds, paths)
    assert changed.problem == (
        "does not match its checksum (md5 differs): radget import lungfake <file> with your copy of it"
    )
    got.path.parent.chmod(0o755)
    shutil.rmtree(got.path.parent)
    (gone,) = clinical.listed(ds, paths)
    assert gone.problem == "not imported yet: radget import lungfake <file>"


GDC = """
[[datasets.lungfake.companions]]
source = "gdc"
accession = "TCGA-LUAD"
title = "Made-up GDC project"
licence = "GDC open access"
citation = "Made up."
data_types = ["Clinical Supplement", "Biospecimen Supplement"]
"""
TABLE = b"a table"


def gdc_hit(k, name, data_type="Clinical Supplement"):
    return {
        "file_id": f"00000000-0000-4000-8000-{k:012d}",
        "file_name": name,
        "md5sum": hashlib.md5(TABLE).hexdigest(),
        "file_size": len(TABLE),
        "data_type": data_type,
        "access": "open",
        "cases": [],
    }


def test_a_gdc_projects_tables_are_listed_by_md5_and_its_patient_files_are_not(
    tmp_path, monkeypatch
):
    ds, paths = resolve("lungfake", config=config_with(tmp_path, GDC))
    hits = [
        gdc_hit(1, "nationwidechildrens.org_clinical_patient_luad.txt"),
        gdc_hit(2, "nationwidechildrens.org_clinical_drug_luad.txt"),
        gdc_hit(3, "nationwidechildrens.org_clinical.TCGA-00-0000.xml"),
        gdc_hit(4, "nationwidechildrens.org_biospecimen_slide_luad.txt", "Biospecimen Supplement"),
    ]
    monkeypatch.setattr(gdc, "search", lambda flt: hits)
    monkeypatch.setattr(gdc, "count", lambda flt: 0)
    mdir = paths.manifest_dir("gdc", "dr46.0")
    with fake_index.fixed_provenance():
        summary = gdc.build_manifest(ds, list(ds.companions), mdir, release="dr46.0")
    for each in manifests.rows(mdir, summary):
        folder = paths.companion_root("gdc") / each["relpath"]
        folder.mkdir(parents=True)
        (folder / each["stored_name"]).write_bytes(TABLE)

    got = clinical.listed(ds, paths)
    assert [f.name for f in got] == [
        "nationwidechildrens.org_clinical_drug_luad.txt",
        "nationwidechildrens.org_clinical_patient_luad.txt",
    ]
    assert {(f.source, f.accession, f.sha256, f.problem) for f in got} == {
        ("gdc", "TCGA-LUAD", "", "")
    }
    assert {f.md5 for f in got} == {hashlib.md5(TABLE).hexdigest()}
    assert all(f.origin.startswith("companions/gdc/TCGA-LUAD/clinical_supplement/") for f in got)
    assert "TCGA-00-0000" not in repr(got)

    got[0].path.chmod(0o644)
    got[0].path.write_bytes(b"another table")
    assert clinical.listed(ds, paths)[0].problem.startswith("does not match its checksum (bytes=")


# ----------------------------------------------------------------------
# NLST's clinical package
# ----------------------------------------------------------------------


def nlst_with_pin(tmp_path, monkeypatch, content):
    """NLST in its legacy folders under tmp_path, its table of pinned files naming the clinical package."""
    nlst, root = tmp_path / "nlst", tmp_path / "cohorts"
    text = f"""
[defaults]
root = "{root.as_posix()}"

[datasets.nlst]
layout = "legacy_nlst"

[datasets.nlst.legacy]
data_root = "{(nlst / "inputs" / "dicom").as_posix()}"
manifest_root = "{(nlst / "manifest").as_posix()}"
logs = "{(nlst / "logs").as_posix()}"
"""
    monkeypatch.setenv("RADGET_SITE", str(site_helpers.write(tmp_path / "site.toml", text)))
    ds, paths = resolve("nlst")
    name = ds.extras["clinical"]
    pins = tmp_path / "pins"
    pins.mkdir()
    digest = hashlib.sha256(content).hexdigest()
    (pins / ds.extras["tcia_pins"]).write_text(
        f"name\tbytes\tsha256\turl\tnote\n{name}\t{len(content)}\t{digest}\thttps://example.org/p\tmade up\n"
    )
    monkeypatch.setattr(tcia_nlst, "DATA", pins)
    return ds, paths, name, digest


def test_nlsts_clinical_package_is_listed_where_the_extras_put_it(tmp_path, monkeypatch):
    content = b"the clinical package"
    ds, paths, name, digest = nlst_with_pin(tmp_path, monkeypatch, content)
    (missing,) = clinical.listed(ds, paths)
    assert missing.problem == "not downloaded yet: radget download nlst --extras"
    assert (missing.source, missing.name, missing.origin) == (
        clinical.EXTRAS,
        name,
        f"tcia/files/{name}",
    )

    placed = paths.images.parent / "tcia" / "files"
    placed.mkdir(parents=True)
    (placed / name).write_bytes(content)
    (got,) = clinical.listed(ds, paths)
    assert got.problem == "" and got.path == placed / name
    assert (got.accession, got.object_id, got.licence) == (ds.accession, "", ds.licence)
    assert (got.bytes, got.sha256, got.md5) == (len(content), digest, "")

    (placed / name).write_bytes(b"the clinical packagE")  # the size is right, the content is not
    (changed,) = clinical.listed(ds, paths)
    assert changed.problem.startswith("does not match its checksum (sha256 differs)")
    assert "radget download nlst --extras" in changed.problem
    assert name not in changed.problem


def test_nlsts_package_is_not_listed_outside_the_legacy_layout(tmp_path):
    ds, paths = resolve("nlst", root=tmp_path)  # the standard layout: no TCIA extras beside it
    assert "clinical" in ds.extras and clinical.listed(ds, paths) == []


# ----------------------------------------------------------------------
# Archives inside archives
# ----------------------------------------------------------------------


def zipped(members):
    """The bytes of a ZIP archive holding these members (names to bytes)."""
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as z:
        for name, data in members.items():
            z.writestr(name, data)
    return buffer.getvalue()


def top_archive(tmp_path, members):
    return test_manual.make_zip(tmp_path / "package.zip", members)


def unpacked_files(root):
    """Every file under root, as POSIX paths relative to it."""
    return sorted(p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file())


def test_nlsts_three_levels_are_opened(tmp_path):
    delivery = zipped(
        {
            "canc.csv.zip": zipped({"canc.csv": b"id,x\n1,2\n"}),
            "prsn.csv.zip": zipped({"prsn.csv": b"id\n1\n"}),
            "dict_canc.rtf": b"{rtf}",
        }
    )
    package = top_archive(
        tmp_path, {"delivery.zip": delivery, "__MACOSX/._delivery.zip": b"resource fork"}
    )
    out = tmp_path / "out" / "package"
    got = clinical_unpack.unpack_nested(
        package, out, record={"file_name": "package.zip"}, label="the package"
    )
    assert (out / "delivery" / "canc.csv").read_bytes() == b"id,x\n1,2\n"
    assert (out / "delivery" / "prsn.csv").read_bytes() == b"id\n1\n"
    assert (out / "delivery" / "dict_canc.rtf").read_bytes() == b"{rtf}"
    assert (out / "delivery.zip").is_file() and (out / "delivery" / "canc.csv.zip").is_file()
    assert (out / "delivery" / "prsn.csv.zip").is_file()
    assert not (out / "delivery" / "canc.csv").is_dir()  # one file: the folder was replaced
    assert not any("__MACOSX" in str(p) for p in out.rglob("*"))
    assert (
        got
        == unpacked_files(out)
        == [
            "UNPACKED.json",
            "delivery.zip",
            "delivery/UNPACKED.json",
            "delivery/canc.csv",
            "delivery/canc.csv.zip",
            "delivery/dict_canc.rtf",
            "delivery/prsn.csv",
            "delivery/prsn.csv.zip",
        ]
    )
    for listing in (out / "UNPACKED.json", out / "delivery" / "UNPACKED.json"):
        assert stand_in.has_mode(listing, 0o600)


def test_a_nested_listing_says_where_the_archive_lay(tmp_path):
    delivery = zipped({"t.csv.zip": zipped({"a.csv": b"1", "b.csv": b"2"})})
    out = tmp_path / "out"
    clinical_unpack.unpack_nested(
        top_archive(tmp_path, {"d/delivery.zip": delivery}),
        out,
        record={"file_name": "package.zip", "dataset": "nlst"},
        label="the package",
    )
    top = json.loads((out / "UNPACKED.json").read_text())
    nested = json.loads((out / "d" / "delivery" / "t.csv" / "UNPACKED.json").read_text())
    assert top["file_name"] == "package.zip" and "nested_in" not in top
    assert (nested["file_name"], nested["dataset"]) == ("package.zip", "nlst")
    assert nested["nested_in"] == "d/delivery/t.csv.zip"
    assert stand_in.has_mode(out / "d" / "delivery" / "t.csv" / "UNPACKED.json", 0o600)


def test_a_fourth_level_is_refused(tmp_path):
    d = zipped({"x.txt": b"1"})
    c = zipped({"d.zip": d})
    b = zipped({"c.zip": c})
    package = top_archive(tmp_path, {"b.zip": b})
    out = tmp_path / "out"
    with pytest.raises(IntegrityError, match="deeper than 3") as caught:
        clinical_unpack.unpack_nested(package, out / "package", {}, label="the package")
    assert "nothing of it was placed" in str(caught.value)
    assert "d.zip" not in str(caught.value)
    assert not out.exists()  # the caller removes nothing: the call left nothing


def test_three_levels_are_the_most(tmp_path):
    c = zipped({"x.txt": b"1"})
    b = zipped({"c.zip": c})
    out = tmp_path / "out"
    clinical_unpack.unpack_nested(top_archive(tmp_path, {"b.zip": b}), out, {}, label="p")
    assert (out / "b" / "c" / "x.txt").read_bytes() == b"1"


def test_a_csv_zip_with_two_files_becomes_a_folder(tmp_path):
    package = top_archive(tmp_path, {"t.csv.zip": zipped({"a.csv": b"1", "b.csv": b"2"})})
    out = tmp_path / "out"
    got = clinical_unpack.unpack_nested(package, out, {}, label="the package")
    assert (out / "t.csv").is_dir()
    assert (out / "t.csv" / "a.csv").read_bytes() == b"1"
    assert (out / "t.csv" / "b.csv").read_bytes() == b"2"
    assert got == [
        "UNPACKED.json",
        "t.csv.zip",
        "t.csv/UNPACKED.json",
        "t.csv/a.csv",
        "t.csv/b.csv",
    ]


def test_a_single_file_is_named_after_its_zip_not_by_its_own_name(tmp_path):
    package = top_archive(tmp_path, {"t.csv.zip": zipped({"FAKE-PATIENT-0001/rows.csv": b"1"})})
    out = tmp_path / "out"
    got = clinical_unpack.unpack_nested(package, out, {}, label="the package")
    assert (out / "t.csv").read_bytes() == b"1"
    assert got == ["UNPACKED.json", "t.csv", "t.csv.zip"]


def test_a_zip_without_a_suffix_of_its_own_stays_a_folder_even_with_one_file(tmp_path):
    package = top_archive(tmp_path, {"tables.zip": zipped({"a.csv": b"1"})})
    out = tmp_path / "out"
    clinical_unpack.unpack_nested(package, out, {}, label="the package")
    assert (out / "tables" / "a.csv").read_bytes() == b"1"
    assert (out / "tables" / "UNPACKED.json").is_file()


def test_a_zip_inside_a_single_file_zip_keeps_the_folder(tmp_path):
    inner = zipped({"x.csv": b"1"})
    package = top_archive(tmp_path, {"t.csv.zip": zipped({"u.zip": inner})})
    out = tmp_path / "out"
    clinical_unpack.unpack_nested(package, out, {}, label="the package")
    assert (out / "t.csv").is_dir()
    assert (out / "t.csv" / "u" / "x.csv").read_bytes() == b"1"


def test_an_uppercase_zip_is_opened(tmp_path):
    package = top_archive(tmp_path, {"T.CSV.ZIP": zipped({"a.csv": b"1"})})
    out = tmp_path / "out"
    clinical_unpack.unpack_nested(package, out, {}, label="the package")
    assert (out / "T.CSV").read_bytes() == b"1"


@pytest.mark.parametrize(
    "members",
    [
        {"t.csv": b"1", "t.csv.zip": zipped({"a.csv": b"2"})},
        {"T.CSV": b"1", "t.csv.zip": zipped({"a.csv": b"2"})},  # one file on macOS and Windows
        {"t.csv/": b"", "t.csv/a.csv": b"1", "t.csv.zip": zipped({"a.csv": b"2"})},
        {"t.csv.unpacking": b"1", "t.csv.zip": zipped({"a.csv": b"2"})},
        {"X.zip": zipped({"a.csv": b"1"}), "x.zip": zipped({"a.csv": b"2"})},
    ],
)
def test_a_nested_name_clash_is_refused(tmp_path, members):
    out = tmp_path / "out"
    # X.zip and x.zip are one file on Windows and macOS, and the first archive is refused already
    why = "two members of the package would land under one|1 with a duplicate name"
    with pytest.raises(IntegrityError, match=why):
        clinical_unpack.unpack_nested(top_archive(tmp_path, members), out, {}, "the package")
    assert not out.exists()


@pytest.mark.parametrize("name", [".zip", "...zip", "d/.zip"])
def test_a_zip_with_no_name_to_unpack_under_is_refused(tmp_path, name):
    out = tmp_path / "out"
    with pytest.raises(IntegrityError, match="a name"):
        clinical_unpack.unpack_nested(
            top_archive(tmp_path, {name: zipped({"a.csv": b"1"})}), out, {}, "the package"
        )
    assert not out.exists()


def test_a_member_that_is_not_an_archive_stops_the_item_without_naming_it(tmp_path):
    package = top_archive(tmp_path, {"FAKE-PATIENT-0001.zip": b"this is not a zip"})
    out = tmp_path / "out"
    # its content decides it, as for any archive that is refused: the same again on every run
    with pytest.raises(IntegrityError, match="not a ZIP archive") as caught:
        clinical_unpack.unpack_nested(package, out, {}, label="the package")
    assert "FAKE-PATIENT" not in str(caught.value) and "the package" in str(caught.value)
    assert not out.exists()


def test_a_member_that_fails_deep_down_leaves_nothing_of_the_item(tmp_path):
    bad = zipped({"a.csv": b"1", "../evil": b"2"})
    package = top_archive(tmp_path, {"ok.zip": zipped({"b.csv": b"1"}), "p/zz.zip": bad})
    out = tmp_path / "out"
    with pytest.raises(IntegrityError) as caught:
        clinical_unpack.unpack_nested(package, out, {}, label="the package")
    assert "evil" not in str(caught.value) and "zz" not in str(caught.value)
    assert not out.exists()


def test_a_folder_the_caller_made_stays_but_is_emptied_on_failure(tmp_path):
    out = tmp_path / "out"
    out.mkdir()
    package = top_archive(tmp_path, {"a.zip": b"not a zip"})
    with pytest.raises(RadgetError):
        clinical_unpack.unpack_nested(package, out, {}, label="the package")
    assert out.is_dir() and list(out.iterdir()) == []


def test_a_destination_that_is_not_empty_is_left_as_it_was(tmp_path):
    out = tmp_path / "out"
    out.mkdir()
    (out / "mine.txt").write_text("keep")
    package = top_archive(tmp_path, {"a.csv": b"1"})
    with pytest.raises(RadgetError, match="not an empty folder"):
        clinical_unpack.unpack_nested(package, out, {}, label="the package")
    assert (out / "mine.txt").read_text() == "keep" and len(list(out.iterdir())) == 1


def test_names_that_differ_only_in_their_unicode_form_clash(tmp_path):
    """macOS takes the two forms of an accented name as one file."""
    nfc, nfd = unicodedata.normalize("NFC", "caf\u00e9"), unicodedata.normalize("NFD", "caf\u00e9")
    assert nfc != nfd
    members = {f"{nfc}.csv": b"1", f"{nfd}.csv.zip": zipped({"a.csv": b"2"})}
    out = tmp_path / "out"
    with pytest.raises(IntegrityError, match="would land under one name") as caught:
        clinical_unpack.unpack_nested(top_archive(tmp_path, members), out, {}, "the package")
    assert "caf" not in str(caught.value) and not out.exists()


def test_no_exception_text_names_a_member_when_a_name_is_too_long(tmp_path):
    """The archive's own file fits, but the folder that extract works in for it does not."""
    member = "FAKE-PATIENT-0001-" + "x" * 228 + ".zip"
    assert len(member) == 250
    package = top_archive(tmp_path, {member: zipped({"a.csv": b"1"})})
    out = tmp_path / "out"
    with pytest.raises(RadgetError) as caught:
        clinical_unpack.unpack_nested(package, out, {}, label="the package")
    assert not isinstance(caught.value, OSError)
    assert "FAKE-PATIENT" not in str(caught.value) and "xxxx" not in str(caught.value)
    assert "the package" in str(caught.value)
    assert not out.exists()


def test_the_space_message_of_a_nested_archive_does_not_print_its_folder(tmp_path, monkeypatch):
    calls = []

    def usage(path):
        calls.append(path)
        return types.SimpleNamespace(free=10**12 if len(calls) == 1 else 10)

    monkeypatch.setattr(extract.shutil, "disk_usage", usage)
    package = top_archive(tmp_path, {"FAKE-PATIENT-0001/x.zip": zipped({"a.csv": b"1" * 100})})
    out = tmp_path / "out"
    with pytest.raises(RadgetError, match="only 10 are free under the destination of") as caught:
        clinical_unpack.unpack_nested(package, out, {}, label="the package")
    assert "FAKE-PATIENT" not in str(caught.value) and "the package" in str(caught.value)
    assert not out.exists()


def test_the_space_message_of_the_top_archive_still_says_where(tmp_path, monkeypatch):
    monkeypatch.setattr(extract.shutil, "disk_usage", lambda p: types.SimpleNamespace(free=10))
    package = top_archive(tmp_path, {"a.csv": b"1" * 100})
    out = tmp_path / "out"
    with pytest.raises(RadgetError, match="free under") as caught:
        clinical_unpack.unpack_nested(package, out, {}, label="the package")
    assert str(tmp_path) in str(caught.value)


def test_a_failure_of_the_system_is_reported_without_the_path_it_names(tmp_path, monkeypatch):
    def fails(folder):
        raise OSError(errno.EIO, "Input/output error", str(folder))

    monkeypatch.setattr(clinical_unpack, "_fold_a_lone_file", fails)
    package = top_archive(tmp_path, {"FAKE-PATIENT-0001.csv.zip": zipped({"a.csv": b"1"})})
    out = tmp_path / "out"
    with pytest.raises(RadgetError, match="Input/output error") as caught:
        clinical_unpack.unpack_nested(package, out, {}, label="the package")
    assert not isinstance(caught.value, OSError)
    assert "FAKE-PATIENT" not in str(caught.value) and "the package" in str(caught.value)
    assert caught.value.__cause__ is None and caught.value.__suppress_context__
    assert not out.exists()


@pytest.mark.parametrize(
    "name",
    [
        "__MACOSX/",
        "__MACOSX/._t.csv",
        "./__MACOSX/x",
        "d/__MACOSX/x",
        "d/./__MACOSX",
        ".DS_Store",
        ".DS_Store/",  # a folder member
        "./.DS_Store",
        "d/.DS_Store",
        "d//Thumbs.db",
        "Thumbs.db",
        "d/THUMBS.DB",
        "d/.ds_store",
        "__macosx/x",
        "._t.csv",  # an AppleDouble file, outside __MACOSX
        "d/._inner.zip",
        "./._T.CSV",
    ],
)
def test_archiver_leftovers_are_recognised(name):
    assert clinical_unpack.is_leftover(name)


@pytest.mark.parametrize(
    "name",
    [
        "t.csv",
        "d/",
        "d/t.csv",
        "DS_Store",
        "d/Thumbs.db.csv",
        "MACOSX/x",
        "d/_MACOSX",
        "",
        ".hidden.csv",
        "_.t.csv",
        "a._t.csv",
        "._d/t.csv",  # a file in a folder of that name is kept, as in a .DS_Store folder
    ],
)
def test_other_members_are_not_leftovers(name):
    assert not clinical_unpack.is_leftover(name)


def test_leftovers_are_not_written_at_any_level(tmp_path):
    inner = zipped(
        {
            "__MACOSX/": b"",
            "__MACOSX/._a.csv": b"x",
            "a.csv": b"1",
            "d/Thumbs.db": b"x",
            "d/b.csv": b"2",
        }
    )
    package = top_archive(
        tmp_path,
        {
            ".DS_Store/": b"",
            "./__MACOSX/x": b"x",
            "__MACOSX/._inner.zip": b"x",
            "inner.zip": inner,
            "t.csv": b"1",
        },
    )
    out = tmp_path / "out"
    got = clinical_unpack.unpack_nested(package, out, {}, label="the package")
    assert got == [
        "UNPACKED.json",
        "inner.zip",
        "inner/UNPACKED.json",
        "inner/a.csv",
        "inner/d/b.csv",
        "t.csv",
    ]
    assert sorted(p.name for p in out.iterdir()) == ["UNPACKED.json", "inner", "inner.zip", "t.csv"]


def test_an_appledouble_zip_outside_macosx_is_not_opened(tmp_path):
    package = top_archive(tmp_path, {"._inner.zip": b"resource fork", "t.csv": b"1"})
    out = tmp_path / "out"
    got = clinical_unpack.unpack_nested(package, out, {}, label="the package")
    assert got == ["UNPACKED.json", "t.csv"]


def test_the_listing_of_an_archive_does_not_name_a_leftover(tmp_path):
    package = top_archive(tmp_path, {"t.csv": b"1", "__MACOSX/._t.csv": b"x"})
    out = tmp_path / "out"
    clinical_unpack.unpack_nested(package, out, {}, label="the package")
    listing = json.loads((out / extract.LISTING).read_text())
    assert [m["name"] for m in listing["listing"]] == ["t.csv"] and listing["skipped"] == 1


# ----------------------------------------------------------------------
# Building the folder
# ----------------------------------------------------------------------

ARCHIVE_MEMBERS = {
    "case_a/": b"",
    "case_a/labels.nii.gz": b"mask a",
    "case_b/labels.nii.gz": b"mask b",
    "stations.csv": b"s",
    "__MACOSX/._stations.csv": b"resource fork",
}


def imported_archive(tmp_path):
    """A dataset whose manual companion holds a clinical ZIP archive, imported."""
    config = test_manual.config_with(tmp_path, extra='clinical = ["Fake_Annotations.zip"]')
    archive = test_manual.make_zip(tmp_path / "Fake_Annotations.zip", ARCHIVE_MEMBERS)
    api.import_("lungfake", archive, config=config, verbose=False)
    return resolve("lungfake", config=config)


def build(ds, paths, **kw):
    lines = []
    got = clinical.build(ds, paths, log=lines.append, **kw)
    return got, lines


def record_of(folder):
    return json.loads((folder / clinical.RECORD).read_text())


def mtimes(folder):
    return {p: p.stat().st_mtime_ns for p in [folder, *folder.rglob("*")]}


def writable(path):
    """Give back write permission to path and what is under it (the folder is read-only)."""
    for each in [path, *path.rglob("*")]:
        each.chmod(each.stat().st_mode | stat.S_IWUSR)


def test_a_plain_file_is_copied_read_only_and_recorded(tmp_path, site):  # noqa: F811
    _, (ds, paths) = downloaded_aml(tmp_path, site)
    (source,) = clinical.listed(ds, paths)
    got, lines = build(ds, paths)
    folder = paths.clinical
    assert got == {
        "dataset": "lungfake",
        "folder": str(folder),
        "state": "built",
        "placed": 1,
        "left_out": [],
        "passed": True,
    }
    copy = folder / AML_FILE
    assert copy.read_bytes() == source.path.read_bytes()
    assert not copy.is_symlink() and not os.access(copy, os.W_OK)
    assert stand_in.has_mode(folder / clinical.RECORD, 0o400)
    record = record_of(folder)
    assert record["schema"] == "radget.clinical/1" and record["dataset"] == "lungfake"
    (entry,) = record["placed"]
    assert entry == {
        "name": AML_FILE,
        "kind": "file",
        "source": "tcia_files",
        "accession": AML,
        "object_id": source.object_id,
        "origin": source.origin,
        "licence": "CC BY 4.0",
        "bytes": source.bytes,
        "sha256": source.sha256,
        "md5": "",
    }
    assert record["left_out"] == [] and record["files"] == sorted([clinical.README, AML_FILE])
    readme = (folder / clinical.README).read_text(encoding="utf-8")
    assert AML_FILE in readme and "CC BY 4.0" in readme and source.sha256 in readme
    assert "__MACOSX" in readme and str(tmp_path) not in readme
    assert all(name in readme.casefold() for name in clinical_unpack.LEFTOVER_FILES)
    assert lines == [f"lungfake: clinical folder {folder}: 1 placed, 0 left out"]
    assert not folder.with_name("clinical.building").exists()


def test_an_archive_is_extracted_and_its_members_stay_private(tmp_path):
    ds, paths = imported_archive(tmp_path)
    got, lines = build(ds, paths)
    folder = paths.clinical
    assert got["state"] == "built" and got["placed"] == 1 and got["passed"]
    assert (folder / "Fake_Annotations" / "case_b" / "labels.nii.gz").read_bytes() == b"mask b"
    assert not (folder / "Fake_Annotations" / "__MACOSX").exists()
    assert not os.access(folder / "Fake_Annotations" / "stations.csv", os.W_OK)
    readme = (folder / clinical.README).read_text(encoding="utf-8")
    for text in (readme, json.dumps(got), "\n".join(lines)):
        assert "case_a" not in text and "stations" not in text
    record = record_of(folder)
    assert record["placed"][0]["kind"] == "archive"
    assert "Fake_Annotations/case_a/labels.nii.gz" in record["files"]
    assert "Fake_Annotations/UNPACKED.json" in record["files"]
    listing = json.loads((folder / "Fake_Annotations" / extract.LISTING).read_text())
    assert listing["file_name"] == "Fake_Annotations.zip" and listing["dataset"] == "lungfake"


def test_a_second_build_is_current_and_writes_nothing(tmp_path, site):  # noqa: F811
    _, (ds, paths) = downloaded_aml(tmp_path, site)
    build(ds, paths)
    before = mtimes(paths.clinical)
    got, lines = build(ds, paths)
    assert got["state"] == "current" and (got["placed"], got["left_out"]) == (1, [])
    assert got["passed"] and mtimes(paths.clinical) == before
    assert lines == [f"lungfake: clinical folder {paths.clinical} is current: 1 placed, 0 left out"]


def test_force_rebuilds_and_a_changed_download_rebuilds(tmp_path, site):  # noqa: F811
    _, (ds, paths) = downloaded_aml(tmp_path, site)
    build(ds, paths)
    assert build(ds, paths, force=True)[0]["state"] == "built"
    assert (paths.clinical / AML_FILE).is_file()

    (source,) = clinical.listed(ds, paths)
    writable(source.path.parent)
    shutil.rmtree(source.path.parent)
    got, lines = build(ds, paths)
    assert got["state"] == "built" and got["placed"] == 0 and not got["passed"]
    assert got["left_out"] == [
        {
            "name": AML_FILE,
            "source": "tcia_files",
            "reason": "not downloaded yet: radget download lungfake --companions --no-images",
        }
    ]
    assert not (paths.clinical / AML_FILE).exists()
    assert not paths.clinical.with_name("clinical.replaced").exists()
    assert lines[1:] == [
        f"lungfake: left out {AML_FILE}: not downloaded yet: radget download lungfake --companions --no-images"
    ]
    assert AML_FILE in (paths.clinical / clinical.README).read_text(encoding="utf-8")
    assert build(ds, paths)[0]["state"] == "current"  # the same file still missing


def test_a_file_that_fails_its_checksum_is_left_out_and_the_rest_placed(tmp_path, site):  # noqa: F811
    first = site.url_of(AML, 2)
    like_first = {key: site.download_of(AML, 2)[key] for key in ("data_license", "download_type")}
    second = site.add_file(AML, "Second.csv", **like_first)
    pins = f"{site.pin(first)}, {site.pin(second)}"
    config = config_with(tmp_path, companion(pins, slug=AML, licence="CC BY 4.0"))
    download(config)
    ds, paths = resolve("lungfake", config=config)
    corrupted = next(f for f in clinical.listed(ds, paths) if f.name == "Second.csv")
    corrupted.path.chmod(0o644)
    corrupted.path.write_bytes(b"x" * corrupted.bytes)

    got, _ = build(ds, paths)
    assert got["placed"] == 1 and not got["passed"]
    (left,) = got["left_out"]
    assert left["name"] == "Second.csv" and "radget verify lungfake --deep" in left["reason"]
    assert (paths.clinical / AML_FILE).is_file()
    assert not (paths.clinical / "Second.csv").exists()


def test_a_folder_radget_did_not_make_is_never_removed(tmp_path, site):  # noqa: F811
    _, (ds, paths) = downloaded_aml(tmp_path, site)
    paths.clinical.mkdir(parents=True)
    (paths.clinical / "notes.txt").write_text("mine")
    for force in (False, True):
        with pytest.raises(RadgetError, match="not made by radget") as e:
            build(ds, paths, force=force)
        assert "move it away, then run radget clinical lungfake" in str(e.value)
        assert (paths.clinical / "notes.txt").read_text() == "mine"

    (paths.clinical / "notes.txt").unlink()
    paths.clinical.rmdir()
    build(ds, paths)
    writable(paths.clinical)
    (paths.clinical / "notes.txt").write_text("mine")
    with pytest.raises(RadgetError, match="not made by radget"):
        build(ds, paths, force=True)
    assert (paths.clinical / "notes.txt").read_text() == "mine"
    assert (paths.clinical / AML_FILE).is_file()


def test_a_record_of_another_schema_is_not_radgets(tmp_path, site):  # noqa: F811
    _, (ds, paths) = downloaded_aml(tmp_path, site)
    paths.clinical.mkdir(parents=True)
    (paths.clinical / clinical.RECORD).write_text(json.dumps({"schema": "other", "files": []}))
    with pytest.raises(RadgetError, match="not made by radget"):
        build(ds, paths)
    (paths.clinical / clinical.RECORD).write_text("{ not json")
    with pytest.raises(RadgetError, match="not made by radget"):
        build(ds, paths)
    assert (paths.clinical / clinical.RECORD).read_text() == "{ not json"


@pytest.mark.parametrize("leftover", ["clinical.building", "clinical.replaced"])
def test_leftovers_of_an_interrupted_build_are_refused(tmp_path, site, leftover):  # noqa: F811
    _, (ds, paths) = downloaded_aml(tmp_path, site)
    build(ds, paths)
    before = mtimes(paths.clinical)
    beside = paths.clinical.with_name(leftover)
    beside.mkdir()
    with pytest.raises(RadgetError, match=leftover) as e:
        build(ds, paths, force=True)
    assert "if no other radget is running on this dataset" in str(e.value)
    assert "remove it, then run radget clinical lungfake" in str(e.value)
    if leftover == "clinical.replaced":
        assert "move it back to clinical/ or remove it" in str(e.value)
    assert mtimes(paths.clinical) == before and beside.is_dir()


def clinical_file(path, name, **kw):
    """A ClinicalFile for a real file, checked by its sha256."""
    data = path.read_bytes()
    fields = {
        "source": "tcia_files",
        "accession": "acc",
        "name": name,
        "path": path,
        "origin": f"companions/tcia_files/acc/{name}",
        "object_id": f"oid-{name}",
        "licence": "CC BY 4.0",
        "bytes": len(data),
        "sha256": hashlib.sha256(data).hexdigest(),
        "md5": "",
        "problem": "",
    }
    return clinical.ClinicalFile(**{**fields, **kw})


def files_under(tmp_path, names):
    folder = tmp_path / "downloads"
    folder.mkdir(exist_ok=True)
    made = []
    for k, name in enumerate(names):
        path = folder / f"{k}.bin"
        path.write_bytes(f"file {k}".encode())
        made.append(clinical_file(path, name))
    return made


def test_names_that_clash_by_case_or_with_the_records_are_left_out(tmp_path, monkeypatch):
    ds, paths = resolve("lungfake", config=config_with(tmp_path))
    files = files_under(tmp_path, ["Clinical.csv", "clinical.csv", "readme.TXT"])
    monkeypatch.setattr(clinical, "listed", lambda ds, paths: files)
    got, _ = build(ds, paths)
    assert got["placed"] == 1 and (paths.clinical / "Clinical.csv").is_file()
    assert [(e["name"], e["reason"]) for e in got["left_out"]] == [
        ("clinical.csv", "clashes with Clinical.csv"),
        ("readme.TXT", "clashes with README.txt"),
    ]


def test_a_file_beside_an_archive_of_its_name_and_unsafe_names_are_left_out(tmp_path, monkeypatch):
    ds, paths = resolve("lungfake", config=config_with(tmp_path))
    files = files_under(tmp_path, ["t.csv", "T.csv.zip", "a/b.csv", "..", "x\\y.csv", ".zip"])
    monkeypatch.setattr(clinical, "listed", lambda ds, paths: files)
    got, _ = build(ds, paths)
    reasons = {e["name"]: e["reason"] for e in got["left_out"]}
    assert reasons.pop("T.csv.zip") == "clashes with t.csv"
    assert set(reasons) == {"a/b.csv", "..", "x\\y.csv", ".zip"}
    assert all(r.startswith("its name cannot be used here") for r in reasons.values())
    assert sorted(p.name for p in paths.clinical.iterdir()) == [
        clinical.RECORD,
        clinical.README,
        "t.csv",
    ]


def test_a_copy_that_does_not_match_its_checksum_is_left_out(tmp_path, monkeypatch):
    ds, paths = resolve("lungfake", config=config_with(tmp_path))
    (good,) = files_under(tmp_path, ["t.csv"])
    files = [dataclasses.replace(good, sha256="0" * 64)]
    monkeypatch.setattr(clinical, "listed", lambda ds, paths: files)
    got, _ = build(ds, paths)
    (left,) = got["left_out"]
    assert "does not match its checksum" in left["reason"]
    assert not (paths.clinical / "t.csv").exists()

    by_md5 = [dataclasses.replace(good, sha256="", md5=hashlib.md5(b"file 0").hexdigest())]
    monkeypatch.setattr(clinical, "listed", lambda ds, paths: by_md5)
    got, _ = build(ds, paths)
    assert got["placed"] == 1 and got["passed"]


@pytest.mark.parametrize(
    ("error", "reason"),
    [
        (OSError(errno.ENOSPC, "No space left on device", "/site/case_a/x.csv"), "No space left"),
        (OSError("/site/case_a/x.csv"), "OSError"),
        (zlib.error("/site/case_a/x.csv"), "could not be read (error)"),
        (RadgetError("the archive is odd"), "the archive is odd"),
    ],
)
def test_a_failure_of_one_file_is_reported_without_a_path_or_member(
    tmp_path, monkeypatch, error, reason
):
    ds, paths = imported_archive(tmp_path)

    def fail(archive, dest, record, label):
        dest.mkdir()
        raise error

    monkeypatch.setattr(clinical_build, "unpack_nested", fail)
    got, lines = build(ds, paths)
    (left,) = got["left_out"]
    assert reason in left["reason"]
    readme = (paths.clinical / clinical.README).read_text(encoding="utf-8")
    for text in (json.dumps(got), readme, "\n".join(lines)):
        assert "/site/" not in text and "case_a" not in text
    assert not (paths.clinical / "Fake_Annotations").exists()


def test_a_message_that_names_the_building_folder_is_rewritten(tmp_path, monkeypatch):
    ds, paths = imported_archive(tmp_path)
    building = paths.clinical.with_name("clinical.building")

    def fail(archive, dest, record, label):
        raise RadgetError(f"only 3 bytes are free under {building}")

    monkeypatch.setattr(clinical_build, "unpack_nested", fail)
    got, _ = build(ds, paths)
    assert got["left_out"][0]["reason"] == "only 3 bytes are free under clinical.building"


def test_no_clinical_files_writes_nothing(tmp_path):
    ds, paths = resolve("lungfake", config=config_with(tmp_path))
    got, _ = build(ds, paths)
    assert (got["state"], got["placed"], got["left_out"], got["passed"]) == ("none", 0, [], True)
    assert not paths.clinical.exists()


def test_a_folder_left_from_clinical_files_the_dataset_no_longer_has_is_called_stale(
    tmp_path, monkeypatch
):
    ds, paths = resolve("lungfake", config=config_with(tmp_path))
    files = files_under(tmp_path, ["t.csv"])
    monkeypatch.setattr(clinical, "listed", lambda ds, paths: files)
    build(ds, paths)
    before = mtimes(paths.clinical)
    files.clear()  # the registry no longer names a clinical file, say
    got, lines = build(ds, paths)
    assert (got["state"], got["placed"], got["left_out"]) == ("none", 0, [])
    (line,) = lines
    assert line.startswith(f"lungfake: no clinical files, but the clinical folder {paths.clinical}")
    assert "is stale" in line and "no longer matches" in line and "left as it is" in line
    assert mtimes(paths.clinical) == before  # never removed


def test_a_failure_while_building_leaves_the_old_folder_and_no_leftover(
    tmp_path,
    site,  # noqa: F811
    monkeypatch,
):
    _, (ds, paths) = downloaded_aml(tmp_path, site)
    build(ds, paths)
    before = mtimes(paths.clinical)

    def broken(*args, **kw):
        raise OSError(errno.EIO, "I/O error")

    monkeypatch.setattr(clinical_build, "_write_records", broken)
    with pytest.raises(RadgetError, match=r"could not be made \(I/O error\)"):
        build(ds, paths, force=True)
    assert mtimes(paths.clinical) == before
    assert not paths.clinical.with_name("clinical.building").exists()


def test_a_folder_with_a_clash_left_out_is_current_the_second_time(tmp_path, monkeypatch):
    ds, paths = resolve("lungfake", config=config_with(tmp_path))
    files = files_under(tmp_path, ["Clinical.csv", "clinical.csv"])
    monkeypatch.setattr(clinical, "listed", lambda ds, paths: files)
    assert build(ds, paths)[0]["state"] == "built"
    before = mtimes(paths.clinical)
    got, _ = build(ds, paths)
    assert got["state"] == "current" and got["placed"] == 1 and not got["passed"]
    assert got["left_out"] == [
        {"name": "clinical.csv", "source": "tcia_files", "reason": "clashes with Clinical.csv"}
    ]
    assert mtimes(paths.clinical) == before


def archive_file(tmp_path, name, members):
    path = tmp_path / "downloads" / f"{len(list(tmp_path.glob('downloads/*')))}.zip"
    path.parent.mkdir(exist_ok=True)
    path.write_bytes(zipped(members))
    return clinical_file(path, name, object_id="oid-package")


def test_an_archive_that_will_not_open_is_tried_again_only_when_it_changes(tmp_path, monkeypatch):
    ds, paths = resolve("lungfake", config=config_with(tmp_path))
    deep = zipped({"c.zip": zipped({"d.zip": zipped({"x.txt": b"1"})})})
    bad = archive_file(tmp_path, "package.zip", {"b.zip": deep})
    files = [bad]
    monkeypatch.setattr(clinical, "listed", lambda ds, paths: files)
    got, _ = build(ds, paths)
    (left,) = got["left_out"]
    assert "deeper than 3" in left["reason"] and got["placed"] == 0
    (recorded,) = record_of(paths.clinical)["left_out"]
    assert (recorded["stage"], recorded["object_id"], recorded["sha256"]) == (
        "content",
        "oid-package",
        bad.sha256,
    )
    readme = (paths.clinical / clinical.README).read_text(encoding="utf-8")
    assert bad.sha256 not in readme and "content" not in readme

    before = mtimes(paths.clinical)
    assert build(ds, paths)[0]["state"] == "current"
    assert mtimes(paths.clinical) == before

    forced, _ = build(ds, paths, force=True)  # force tries it again
    assert forced["state"] == "built" and forced["left_out"] == got["left_out"]

    files[:] = [archive_file(tmp_path, "package.zip", {"t.csv": b"1"})]  # a new release
    got, _ = build(ds, paths)
    assert (got["state"], got["placed"], got["left_out"]) == ("built", 1, [])
    assert (paths.clinical / "package" / "t.csv").read_bytes() == b"1"


def test_a_copy_that_differs_from_its_checksum_is_tried_again(tmp_path, monkeypatch):
    ds, paths = resolve("lungfake", config=config_with(tmp_path))
    files = files_under(tmp_path, ["t.csv"])
    monkeypatch.setattr(clinical, "listed", lambda ds, paths: files)
    checksums = clinical_build.md5_and_sha256
    calls = []

    def changed_once(path):
        calls.append(path)
        return ("0" * 32, "0" * 64) if len(calls) == 1 else checksums(path)

    monkeypatch.setattr(clinical_build, "md5_and_sha256", changed_once)
    got, _ = build(ds, paths)
    (left,) = got["left_out"]
    assert "does not match its checksum" in left["reason"]
    assert "radget clinical lungfake" in left["reason"]
    assert record_of(paths.clinical)["left_out"][0]["stage"] == "placing"
    got, _ = build(ds, paths)  # as the message says: the copy is made again
    assert (got["state"], got["placed"], got["left_out"]) == ("built", 1, [])
    assert (paths.clinical / "t.csv").read_bytes() == b"file 0"


def test_an_archive_the_system_cannot_read_is_tried_again(tmp_path, monkeypatch):
    ds, paths = resolve("lungfake", config=config_with(tmp_path))
    files = [archive_file(tmp_path, "package.zip", {"t.csv": b"1"})]
    monkeypatch.setattr(clinical, "listed", lambda ds, paths: files)
    real = zipfile.ZipFile
    calls = []

    def unreadable_once(*args, **kw):
        calls.append(args)
        if len(calls) == 1:
            raise OSError(errno.EIO, "Input/output error", "/site/case_a/x.csv")
        return real(*args, **kw)

    monkeypatch.setattr(zipfile, "ZipFile", unreadable_once)
    got, lines = build(ds, paths)
    (left,) = got["left_out"]
    assert "Input/output error" in left["reason"]
    assert "/site/" not in left["reason"] and "case_a" not in "\n".join(lines)
    assert record_of(paths.clinical)["left_out"][0]["stage"] == "placing"
    got, _ = build(ds, paths)
    assert (got["state"], got["placed"], got["left_out"]) == ("built", 1, [])


def test_a_member_named_as_an_archive_that_is_not_one_is_left_out_for_its_content(
    tmp_path, monkeypatch
):
    ds, paths = resolve("lungfake", config=config_with(tmp_path))
    files = [archive_file(tmp_path, "package.zip", {"FAKE-PATIENT-0001.zip": b"not a zip"})]
    monkeypatch.setattr(clinical, "listed", lambda ds, paths: files)
    got, lines = build(ds, paths)
    (left,) = got["left_out"]
    assert "not a ZIP archive" in left["reason"] and "FAKE-PATIENT" not in "\n".join(lines)
    assert record_of(paths.clinical)["left_out"][0]["stage"] == "content"
    before = mtimes(paths.clinical)
    assert build(ds, paths)[0]["state"] == "current"  # not rebuilt on every run
    assert mtimes(paths.clinical) == before


@pytest.mark.parametrize(
    "error",
    [
        OSError(errno.ENOSPC, "No space left on device"),
        RadgetError("only 3 bytes are free"),
        zlib.error("Error -3 while decompressing data"),
    ],
)
def test_a_failure_that_may_not_happen_again_is_tried_again(tmp_path, monkeypatch, error):
    ds, paths = resolve("lungfake", config=config_with(tmp_path))
    files = files_under(tmp_path, ["t.csv"])
    monkeypatch.setattr(clinical, "listed", lambda ds, paths: files)
    copy = clinical_build._copy_checked
    calls = []

    def once(*args):
        calls.append(args)
        if len(calls) == 1:
            raise error
        copy(*args)

    monkeypatch.setattr(clinical_build, "_copy_checked", once)
    got, _ = build(ds, paths)
    assert got["placed"] == 0 and not got["passed"]
    assert record_of(paths.clinical)["left_out"][0]["stage"] == "placing"
    got, _ = build(ds, paths)
    assert (got["state"], got["placed"], got["left_out"]) == ("built", 1, [])
    assert (paths.clinical / "t.csv").read_bytes() == b"file 0"


# ----------------------------------------------------------------------
# At the end of a download, and on request
# ----------------------------------------------------------------------


def aml_config(tmp_path, site, *, clash=False):  # noqa: F811
    """A made-up dataset with CPTAC-AML's clinical spreadsheet pinned, and a second file when clash.

    The second file is called Readme.txt, which README.txt of the clinical folder has taken: it
    downloads well and is left out of the folder.
    """
    first = site.url_of(AML, 2)
    pins = site.pin(first)
    if clash:
        like_first = {k: site.download_of(AML, 2)[k] for k in ("data_license", "download_type")}
        pins += f", {site.pin(site.add_file(AML, 'Readme.txt', **like_first))}"
    return config_with(tmp_path, companion(pins, slug=AML, licence="CC BY 4.0"))


def result_of(tmp_path, *argv):
    """(exit status, result) of a radget command run with -q and its result saved."""
    out = tmp_path / "result.json"
    with fake_index.fixed_provenance():
        status = cli.main([*argv, "-q", "-o", str(out)])
    return status, json.loads(out.read_text()) if out.exists() else None


def cohort_dir(tmp_path):
    return tmp_path / "cohorts" / "lungfake"


def test_a_companion_download_ends_with_the_clinical_folder(tmp_path, site):  # noqa: F811
    config = aml_config(tmp_path, site)
    got = download(config)
    ended = got["companions"]["clinical"]
    assert (ended["state"], ended["placed"], ended["left_out"], ended["passed"]) == (
        "built",
        1,
        [],
        True,
    )
    folder = cohort_dir(tmp_path) / "clinical"
    assert ended["folder"] == str(folder) and (folder / AML_FILE).is_file()
    card = json.loads((cohort_dir(tmp_path) / "DATASET.json").read_text(encoding="utf-8"))
    record = folder / clinical.RECORD
    assert card["clinical"] == {
        "path": "clinical",
        "files": len(record_of(folder)["files"]),
        "clinical_json_sha256": hashlib.sha256(record.read_bytes()).hexdigest(),
    }
    assert card["clinical"]["files"] == 2  # README.txt and the spreadsheet
    again = download(config)["companions"]["clinical"]
    assert (again["state"], again["placed"]) == ("current", 1)


def test_an_images_only_download_does_not_touch_the_clinical_folder(tmp_path, site):  # noqa: F811
    config = aml_config(tmp_path, site)
    got = api.download("lungfake", images=False, config=config, verbose=False)
    assert "clinical" not in got and not (cohort_dir(tmp_path) / "clinical").exists()


def test_a_failed_transfer_leaves_the_file_out_and_the_exit_status_alone(
    tmp_path,
    site,  # noqa: F811
):
    url = site.url_of(AML, 2)
    config = config_with(
        tmp_path, companion(site.pin(url, sha256="0" * 64), slug=AML, licence="CC BY 4.0")
    )
    status, got = result_of(
        tmp_path, "download", "lungfake", "--companions", "--no-images", "--config", str(config)
    )
    assert status == 1  # the transfer failed, as it did before the clinical step
    (shard,) = got["companions"]["companions"]["tcia_files"]
    assert (shard["ok"], shard["failed"]) == (0, 1)
    ended = got["companions"]["clinical"]
    assert (ended["state"], ended["placed"], ended["passed"]) == ("built", 0, False)
    assert ended["left_out"] == [
        {
            "name": AML_FILE,
            "source": "tcia_files",
            "reason": "not downloaded yet: radget download lungfake --companions --no-images",
        }
    ]


def test_a_file_left_out_of_the_folder_does_not_change_a_good_downloads_exit_status(
    tmp_path,
    site,  # noqa: F811
):
    config = aml_config(tmp_path, site, clash=True)
    argv = ("download", "lungfake", "--companions", "--no-images", "--config", str(config))
    status, got = result_of(tmp_path, *argv)
    assert status == 0
    ended = got["companions"]["clinical"]
    assert (ended["placed"], ended["passed"]) == (1, False)
    assert [left["name"] for left in ended["left_out"]] == ["Readme.txt"]
    assert "passed" not in got["companions"]


def test_a_failure_of_the_clinical_step_is_reported_and_the_download_still_exits_0(
    tmp_path,
    site,  # noqa: F811
    monkeypatch,
):
    config = aml_config(tmp_path, site)

    def broken(*args, **kw):
        raise RadgetError("x")

    monkeypatch.setattr(clinical, "build", broken)
    status, got = result_of(
        tmp_path, "download", "lungfake", "--companions", "--no-images", "--config", str(config)
    )
    assert status == 0 and got["companions"]["clinical"] == {"error": "x"}
    assert not (cohort_dir(tmp_path) / "clinical").exists()


def test_the_clinical_step_logs_one_line_and_returns_the_error(tmp_path, monkeypatch):
    ds, paths = resolve("lungfake", config=config_with(tmp_path))
    lines = []

    def fail(error):
        def broken(*args, **kw):
            raise error

        monkeypatch.setattr(clinical, "build", broken)
        return clinical.after_download(ds, paths, lines.append)

    assert fail(IntegrityError("the folder was changed")) == {"error": "the folder was changed"}
    assert lines == ["lungfake: clinical folder not built: the folder was changed"]

    lines.clear()
    secret = "/site/secret-patient-1234/clinical"
    got = fail(OSError(errno.ENOSPC, "No space left on device", secret))
    assert got == {"error": "No space left on device"}
    (line,) = lines
    assert "No space left on device" in line and "radget clinical lungfake" in line
    assert "secret" not in line

    lines.clear()
    assert fail(OSError("odd")) == {"error": "OSError"}  # no strerror: the type, never the text
    assert "odd" not in lines[0]


def test_a_bug_in_the_clinical_step_is_named_by_its_type_and_does_not_undo_the_download(
    tmp_path,
    site,  # noqa: F811
    monkeypatch,
):
    config = aml_config(tmp_path, site)

    def broken(*args, **kw):
        raise KeyError("a-member-name")

    monkeypatch.setattr(clinical, "build", broken)
    status, got = result_of(
        tmp_path, "download", "lungfake", "--companions", "--no-images", "--config", str(config)
    )
    assert status == 0 and got["companions"]["clinical"] == {"error": "unexpected KeyError"}
    ds, paths = resolve("lungfake", config=config)
    lines = []
    clinical.after_download(ds, paths, lines.append)
    assert lines == [
        "lungfake: clinical folder not built: unexpected KeyError: "
        "this is a bug in radget, please report it"
    ]


def test_a_download_of_a_dataset_that_is_not_registered_builds_its_folder_too(
    tmp_path,
    site,  # noqa: F811
    monkeypatch,
):
    checksums = clinical_build.md5_and_sha256
    calls = []

    def changed_once(path):
        calls.append(path)
        return ("0" * 32, "0" * 64) if len(calls) == 1 else checksums(path)

    monkeypatch.setattr(clinical_build, "md5_and_sha256", changed_once)
    got = fetch("CPTAC-AML", "*", tmp_path)
    folder = tmp_path / "tcia_files_cptac_aml" / "clinical"
    ended = got["download"]["clinical"]
    assert (ended["state"], ended["folder"], ended["placed"]) == ("built", str(folder), 0)
    (left,) = ended["left_out"]
    assert left["name"] == AML_FILE and "does not match its checksum" in left["reason"]
    # radget clinical knows only registered datasets: the advice is the download that made it
    again = "run the radget command that downloaded tcia_files_cptac_aml"
    assert again in left["reason"] and "radget clinical" not in left["reason"]
    readme = (folder / clinical.README).read_text(encoding="utf-8")
    assert "the radget command that downloaded tcia_files_cptac_aml" in readme
    assert "radget clinical" not in readme

    got = fetch("CPTAC-AML", "*", tmp_path)  # as the advice says
    ended = got["download"]["clinical"]
    assert (ended["state"], ended["placed"], ended["left_out"]) == ("built", 1, [])
    assert (folder / AML_FILE).is_file()

    folder.with_name("clinical.building").mkdir()
    refused = fetch("CPTAC-AML", "*", tmp_path)["download"]["clinical"]["error"]
    assert "then run the radget command that downloaded tcia_files_cptac_aml" in refused
    assert "radget clinical" not in refused


def test_radget_clinical_builds_then_says_current(tmp_path, site):  # noqa: F811
    config = aml_config(tmp_path, site)
    with mock.patch.object(clinical, "after_download", return_value={}):
        download(config)  # the step at the end of the download is off: nothing is built yet
    folder = cohort_dir(tmp_path) / "clinical"
    assert not folder.exists()

    def card_sha256():
        card = json.loads((cohort_dir(tmp_path) / "DATASET.json").read_text(encoding="utf-8"))
        return card["clinical"]["clinical_json_sha256"]

    got = api.clinical("lungfake", config=config, verbose=False)
    assert got == {
        "dataset": "lungfake",
        "folder": str(folder),
        "state": "built",
        "placed": 1,
        "left_out": [],
        "passed": True,
    }
    record = folder / clinical.RECORD
    assert card_sha256() == hashlib.sha256(record.read_bytes()).hexdigest()  # the card follows
    assert api.clinical("lungfake", config=config, verbose=False)["state"] == "current"
    forced = api.clinical("lungfake", force=True, config=config, verbose=False)
    assert forced["state"] == "built"
    assert card_sha256() == hashlib.sha256(record.read_bytes()).hexdigest()


def test_the_clinical_command_exits_1_when_a_file_is_left_out(tmp_path, site):  # noqa: F811
    config = aml_config(tmp_path, site, clash=True)
    download(config)
    status, got = result_of(tmp_path, "clinical", "lungfake", "--config", str(config))
    assert status == 1 and got["state"] == "current" and got["passed"] is False
    assert [left["name"] for left in got["left_out"]] == ["Readme.txt"]
    status, forced = result_of(tmp_path, "clinical", "lungfake", "--force", "--config", str(config))
    assert status == 1 and forced["state"] == "built" and forced["placed"] == 1


def test_the_clinical_command_exits_0_when_none_is_left_out(tmp_path, site):  # noqa: F811
    config = aml_config(tmp_path, site)
    download(config)
    status, got = result_of(tmp_path, "clinical", "lungfake", "--config", str(config))
    assert (status, got["state"], got["left_out"]) == (0, "current", [])


def test_the_clinical_command_says_so_when_there_is_nothing_to_build(tmp_path):
    config = config_with(tmp_path)
    status, got = result_of(tmp_path, "clinical", "lungfake", "--config", str(config))
    assert (status, got["state"], got["placed"]) == (0, "none", 0)
    assert not (cohort_dir(tmp_path) / "clinical").exists()


def test_a_folder_radget_did_not_make_stops_the_command_and_is_reported_by_a_download(
    tmp_path,
    site,  # noqa: F811
    capsys,
):
    config = aml_config(tmp_path, site)
    foreign = cohort_dir(tmp_path) / "clinical"
    foreign.mkdir(parents=True)
    (foreign / "notes.txt").write_text("mine")
    got = download(config)
    assert "not made by radget" in got["companions"]["clinical"]["error"]
    assert (foreign / "notes.txt").read_text() == "mine"

    status = cli.main(["clinical", "lungfake", "--config", str(config), "-q"])
    assert status == 2 and "not made by radget" in capsys.readouterr().err


def test_a_failure_of_the_system_stops_the_command_without_naming_a_member(
    tmp_path,
    site,  # noqa: F811
    monkeypatch,
    capsys,
):
    config = aml_config(tmp_path, site)
    with mock.patch.object(clinical, "after_download", return_value={}):
        download(config)

    def denied(path):
        raise OSError(errno.EACCES, "Permission denied", "/site/clinical.building/case_a/x.csv")

    monkeypatch.setattr(clinical_build, "make_read_only", denied)
    status = cli.main(["clinical", "lungfake", "--config", str(config), "-q"])
    err = capsys.readouterr().err
    assert status == 2 and "Permission denied" in err
    assert "run radget clinical lungfake to try again" in err
    assert "case_a" not in err and "/site/" not in err
    folder = cohort_dir(tmp_path) / "clinical"
    assert not folder.exists() and not folder.with_name("clinical.building").exists()


def test_the_clinical_command_refuses_a_release_and_builds_nothing(tmp_path, site, capsys):  # noqa: F811
    config = aml_config(tmp_path, site)
    with mock.patch.object(clinical, "after_download", return_value={}):
        download(config)
    (mdir,) = (cohort_dir(tmp_path) / "manifests" / "tcia_files").iterdir()
    for release in (mdir.name, "2020-01-01"):
        with pytest.raises(RadgetError, match="newest companion manifests"):
            api.clinical("lungfake", release=release, config=config, verbose=False)
        status = cli.main(["clinical", "lungfake", "--release", release, "--config", str(config)])
        assert status == 2
        assert "--release is not used by it" in capsys.readouterr().err
    assert not (cohort_dir(tmp_path) / "clinical").exists()


def test_a_card_that_cannot_be_written_does_not_undo_the_extras(tmp_path, monkeypatch, caplog):
    package = zipped({"t.csv": b"1"})
    _, paths, name, _ = nlst_with_pin(tmp_path, monkeypatch, package)

    def fetch(dest, expect_idc, pins=None, skip_series=False, log=print):
        files = dest / "tcia" / "files"
        files.mkdir(parents=True)
        (files / name).write_bytes(package)
        return {"dest": str(dest), "fetched": 1, "failures": 0, "passed": True}

    def broken(*args, **kw):
        raise OSError(errno.EACCES, "Permission denied", "/site/secret-patient-1234/DATASET.json")

    monkeypatch.setattr(tcia_nlst, "fetch_nlst_extras", fetch)
    monkeypatch.setattr("radget.cohort.dataset_manifests.write_card", broken)
    status = cli.main(
        ["download", "nlst", "--no-images", "--extras", "-o", str(tmp_path / "r.json")]
    )
    assert status == 0 and "the card was not updated: Permission denied" in caplog.text
    assert "secret" not in caplog.text
    got = json.loads((tmp_path / "r.json").read_text())
    assert got["extras"]["passed"] is True and got["extras"]["clinical"]["placed"] == 1
    assert (paths.clinical / name.removesuffix(".zip") / "t.csv").is_file()


def test_the_extras_of_nlst_end_with_the_clinical_folder(tmp_path, monkeypatch):
    package = zipped({"t.csv": b"1"})
    _, paths, name, _ = nlst_with_pin(tmp_path, monkeypatch, package)
    calls = []

    def fetch(dest, expect_idc, pins=None, skip_series=False, log=print):
        calls.append(dest)
        files = dest / "tcia" / "files"
        files.mkdir(parents=True)
        (files / name).write_bytes(package)
        return {"dest": str(dest), "fetched": 1, "failures": 0, "passed": True}

    monkeypatch.setattr(tcia_nlst, "fetch_nlst_extras", fetch)
    got = api.download("nlst", images=False, extras=True, verbose=False)
    assert calls == [paths.images.parent]
    assert got["extras"]["passed"] is True
    ended = got["extras"]["clinical"]
    assert (ended["state"], ended["placed"], ended["passed"]) == ("built", 1, True)
    assert (paths.clinical / name.removesuffix(".zip") / "t.csv").read_bytes() == b"1"
    assert paths.clinical == tmp_path / "cohorts" / "nlst" / "clinical"
    assert json.loads(paths.card.read_text())["clinical"]["path"] == "../../cohorts/nlst/clinical"
    assert cli._status(got) == 0
