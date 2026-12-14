"""The source modules' ad hoc downloads: a rerun that asks for something else fetches it (nothing is downloaded)."""

import contextlib
import hashlib
import io
import json
import os
import sys
import zipfile

import pytest

from radget import cli, provenance
from radget.api import sources as source_api
from radget.cohort import manifests
from radget.errors import LicenceNotAccepted, RadgetError
from tests import fake_index
from tests.http_fakes import FakeHTTP
from tests.test_idc_golden import FAKE_S5CMD

needs_duckdb = pytest.mark.skipif(
    fake_index.duckdb is None, reason="duckdb (an idc-index dependency) is missing"
)


@pytest.fixture(autouse=True)
def cohorts(tmp_path, monkeypatch):
    """The cohort root of every test, and one date for the manifests named by the day they were built."""
    monkeypatch.setenv("RADGET_ROOT", str(tmp_path / "cohorts"))
    monkeypatch.setattr(provenance, "utc_date", lambda: "2026-01-02")
    monkeypatch.setattr("time.sleep", lambda _: None)
    return tmp_path / "cohorts"


@pytest.fixture
def idc(tmp_path, monkeypatch):
    """A function that serves a FakeIndex: its index to radget, its series from a made-up bucket."""
    tools = tmp_path / "tools"
    tools.mkdir()
    (tools / "s5cmd").write_text(FAKE_S5CMD.format(python=sys.executable))
    (tools / "s5cmd").chmod(0o755)
    monkeypatch.setenv("PATH", f"{tools}:{os.environ['PATH']}")
    monkeypatch.setenv("FAKE_S3_ROOT", str(tmp_path / "s3"))

    def serve(fx):
        for row in fx.rows:
            folder = tmp_path / "s3" / row["aws_bucket"] / row["crdc_series_uuid"]
            folder.mkdir(parents=True)
            n, total = row["instanceCount"], round(row["series_size_MB"] * 1_000_000)
            for k in range(n):
                (folder / f"{k}.dcm").write_bytes(b"x" * (total // n))
        stack.enter_context(fake_index.installed(fake_index.FakeClient(fx)))

    with contextlib.ExitStack() as stack:
        yield serve


def ct_and_mr(**kw):
    """Two CT and two MR series of two files each."""
    fx = fake_index.FakeIndex()
    for patient in (1, 2):
        fx.add("madeup", "CT", patient=patient, files=2, size_mb=0.0002, **kw)
        fx.add("madeup", "MR", patient=patient, files=2, size_mb=0.0003, **kw)
    return fx


def only(root, pattern):
    """The one file of the cohort root that matches."""
    (found,) = root.glob(pattern)
    return found


# --- a rerun that selects something else --------------------------------------------------------------------


@needs_duckdb
def test_an_idc_rerun_with_other_groups_fetches_them(cohorts, idc):
    idc(ct_and_mr())
    first = source_api.idc("madeup", download=True, groups="ct", verbose=False)
    assert first["download"]["shards"][0]["ok"] == 2 and first["verify"]["passed"]
    second = source_api.idc("madeup", download=True, groups="mr", verbose=False)
    assert second["manifest"]["rebuilt_for_new_selection"] is True
    assert second["download"]["shards"][0]["ok"] == 2 and second["verify"]["passed"]
    images = cohorts / "idc_madeup" / "images"
    assert sorted(p.name for p in images.iterdir()) == ["ct", "mr"]  # the CT fetched first stays
    both = source_api.idc("madeup", download=True, groups="ct,mr", verbose=False)
    assert (both["download"]["shards"][0]["ok"], both["download"]["shards"][0]["skipped"]) == (0, 4)
    again = source_api.idc("madeup", download=True, groups="mr,ct", verbose=False)
    assert again["manifest"]["reused"] is True and again["download"]["shards"][0]["skipped"] == 4


@needs_duckdb
def test_a_manifest_that_does_not_say_what_it_selects_is_rebuilt(cohorts, idc):
    """As those written before every source recorded its selection: what they hold is not known."""
    idc(ct_and_mr())
    source_api.idc("madeup", download=True, groups="ct", verbose=False)
    path = only(cohorts, "idc_madeup/manifests/idc/v25/summary.json")
    old = json.loads(path.read_text())
    del old["selection"]
    path.write_text(json.dumps(old))
    again = source_api.idc("madeup", download=True, groups="ct", verbose=False)
    assert again["manifest"]["rebuilt_for_new_selection"] is True
    assert again["download"]["shards"][0]["skipped"] == 2 and again["verify"]["passed"]


def test_a_tcia_rerun_with_other_groups_fetches_them(cohorts, monkeypatch):
    from radget.sources import tcia

    fake = FakeHTTP().install(monkeypatch)
    found = []
    for k, modality in enumerate(("CT", "SEG")):
        packed = io.BytesIO()
        with zipfile.ZipFile(packed, "w") as z:
            z.writestr("1-1.dcm", b"12345")
        uid = f"1.2.3.4.{k}"
        fake.files[f"{tcia.BASE}/getImage?SeriesInstanceUID={uid}"] = packed.getvalue()
        series = {"SeriesInstanceUID": uid, "Modality": modality, "ImageCount": 1, "FileSize": 5}
        found.append({**series, "LicenseName": "CC BY 4.0", "PatientID": "FAKE-001"})
    fake.get = lambda url, params, headers: found
    assert (
        source_api.tcia("Toy", download=True, groups="ct", verbose=False)["download"]["shards"][0][
            "ok"
        ]
        == 1
    )
    second = source_api.tcia("Toy", download=True, groups="seg", verbose=False)
    assert second["download"]["shards"][0]["ok"] == 1 and second["verify"]["passed"]
    assert sorted(p.name for p in (cohorts / "tcia_toy" / "images").iterdir()) == ["ct", "seg"]


def test_a_synapse_rerun_with_other_extensions_fetches_them(cohorts, monkeypatch):
    monkeypatch.setenv("SYNAPSE_AUTH_TOKEN", "not-a-real-token")
    fake = FakeHTTP().install(monkeypatch)
    files = {"syn10": ("a.mha", b"mask"), "syn11": ("b.nii.gz", b"volume")}
    listed = ["syn10"]

    def post(url, payload, headers):
        if url.endswith("/children"):
            return {"page": [{"id": i, "type": "file", "name": files[i][0]} for i in listed]}
        wanted = payload["requestedFiles"][0]["associateObjectId"]
        return {"requestedFiles": [{"preSignedURL": f"https://s3.example.invalid/{wanted}"}]}

    def handle(url, params, headers):
        data = files[url.split("/entity/")[1].split("/")[0]][1]
        return {
            "list": [
                {"id": "fh", "contentSize": len(data), "contentMd5": hashlib.md5(data).hexdigest()}
            ]
        }

    fake.post, fake.get = post, handle
    fake.files = {f"https://s3.example.invalid/{i}": data for i, (_, data) in files.items()}
    assert source_api.synapse("syn1", download=True, extensions=".mha", verbose=False)["verify"][
        "passed"
    ]
    listed[:] = ["syn11"]
    second = source_api.synapse("syn1", download=True, extensions=".nii.gz", verbose=False)
    assert second["download"]["shards"][0]["ok"] == 1 and second["verify"]["passed"]


def test_a_gdc_rerun_with_other_data_types_fetches_them(cohorts, monkeypatch):
    fake = FakeHTTP().install(monkeypatch)
    hits = {}
    for k, kind in enumerate(("Clinical Supplement", "Masked Somatic Mutation")):
        oid, data = f"00000000-0000-4000-8000-{k:012d}", f"file {k}".encode()
        fake.files[f"https://api.gdc.cancer.gov/data/{oid}"] = data
        hits[kind] = {
            "file_id": oid,
            "file_name": f"f{k}.txt",
            "md5sum": hashlib.md5(data).hexdigest(),
        }
        hits[kind] |= {"file_size": len(data), "data_type": kind, "access": "open", "cases": []}
    fake.get = lambda url, params, headers: {"data_release_version": {"major": 46, "minor": 0}}

    def post(url, payload, headers):
        wanted = {
            c["content"]["field"]: c["content"]["value"] for c in payload["filters"]["content"]
        }
        found = [hits[t] for t in wanted["data_type"]] if wanted["access"] == ["open"] else []
        return {"data": {"hits": found, "pagination": {"total": len(found)}}}

    fake.post = post

    def fetch(types):
        got = source_api.gdc("TCGA-X", download=True, data_types=types, verbose=False)
        assert got["verify"]["passed"]
        (run,) = got["download"]["companions"]["gdc"]
        return run["ok"], run["skipped"]

    assert fetch("Clinical Supplement") == (1, 0)
    assert fetch("Masked Somatic Mutation") == (1, 0)
    assert fetch("Masked Somatic Mutation,Clinical Supplement") == (0, 2)
    summary = only(cohorts, "gdc_tcga_x/manifests/gdc/dr46.0/summary.json")
    built = json.loads(summary.read_text())["created_utc"], summary.stat().st_mtime_ns
    assert fetch("Clinical Supplement,Masked Somatic Mutation") == (
        0,
        2,
    )  # the same two: nothing to rebuild
    assert (json.loads(summary.read_text())["created_utc"], summary.stat().st_mtime_ns) == built


def test_a_pdc_rerun_with_other_categories_fetches_them(cohorts, monkeypatch):
    fake = FakeHTTP().install(monkeypatch)
    files = []
    for k, category in enumerate(("Protein Assembly", "Other Metadata")):
        url, data = f"https://signed.example.invalid/{k}", f"report {k}".encode()
        fake.files[url] = data
        entry = {
            "file_id": f"00000000-0000-4000-8000-{k:012d}",
            "file_name": f"r{k}.tsv",
            "file_size": str(len(data)),
        }
        entry |= {
            "md5sum": hashlib.md5(data).hexdigest(),
            "data_category": category,
            "signedUrl": {"url": url},
        }
        files.append(entry)

    def get(url, params, headers):
        q = params["query"]
        if "study (" in q:
            return {
                "data": {
                    "study": [{"study_id": "u", "pdc_study_id": "PDC000001", "study_name": "Toy"}]
                }
            }
        if "filesPerStudy" in q:
            hit = [f for f in files if f'"{f["data_category"]}"' in q or f'"{f["file_name"]}"' in q]
            return {"data": {"filesPerStudy": hit}}
        return {"data": {"paginatedCasesSamplesAliquots": {"total": 0, "casesSamplesAliquots": []}}}

    fake.get = get
    for category in ("Protein Assembly", "Other Metadata"):
        got = source_api.pdc("PDC000001", download=True, data_categories=category, verbose=False)
        assert got["download"]["companions"]["pdc"][0]["ok"] == 1 and got["verify"]["passed"], (
            category
        )


def test_a_geo_rerun_with_another_link_pattern_reads_the_patients_again(cohorts, monkeypatch):
    from tests.sources.test_companions import ACC, GEO_GSM, GEO_SELF, MATRIX, RAW

    fake = FakeHTTP().install(monkeypatch)
    fake.text = {ACC.format("self"): GEO_SELF, ACC.format("gsm"): GEO_GSM}
    fake.files = {MATRIX: b"matrix", RAW: b"raw tar"}

    def patients(**kw):
        got = source_api.geo("GSE1234", download=True, verbose=False, **kw)
        assert got["verify"]["passed"]
        return [
            r["patient_key"]
            for r in manifests.read_csv(only(cohorts, "geo_gse1234/manifests/geo/*/cases.csv"))
        ]

    assert patients() == ["lung_1", "lung_2"]
    pattern = r"_([A-Za-z0-9-]+)\.CEL\.gz$"
    linked = patients(link_field="supplementary_file", link_pattern=pattern)
    assert linked == ["FAKE-lungfake-001", "FAKE-other-009"]
    assert [c[0] for c in fake.calls].count(
        "DOWNLOAD"
    ) == 2  # the files themselves are fetched once


def test_a_direct_rerun_reuses_its_manifest(cohorts, tmp_path):
    data = tmp_path / "toy.csv"
    data.write_bytes(b"a,b\n")
    pinned = {"sha256": hashlib.sha256(b"a,b\n").hexdigest(), "size": 4, "file_name": "toy.csv"}
    source_api.direct(data.as_uri(), download=True, verbose=False, **pinned)
    again = source_api.direct(data.as_uri(), download=True, verbose=False, **pinned)
    assert again["manifest"]["reused"] is True and again["download"]["shards"][0]["skipped"] == 1


# --- a folder that holds something else ---------------------------------------------------------------------

MIDRC_ID = "dg.MD1R/00000000-0000-4000-8000-000000000001"


@needs_duckdb
@pytest.mark.parametrize(
    ("source", "args"),
    [
        ("idc", ("madeup",)),
        ("tcia", ("Toy",)),
        ("synapse", ("syn1", True, ".mha")),
        ("zenodo", ("900001",)),
        ("midrc", ("selection.csv",)),
        ("direct", ("https://example.invalid/a.zip", True, "0" * 64, 4, "a.zip")),
        ("geo", ("GSE1234",)),
        ("gdc", ("TCGA-X", True, "Clinical Supplement")),
        ("pdc", ("PDC000001",)),
    ],
)
def test_the_folder_of_a_registered_dataset_is_refused(
    cohorts, idc, tmp_path, monkeypatch, source, args
):
    from tests.sources.test_zenodo import tiny_record

    idc(ct_and_mr())
    tcia_collection(monkeypatch, ["CC BY 4.0"])
    monkeypatch.setenv("SYNAPSE_AUTH_TOKEN", "not-a-real-token")
    monkeypatch.chdir(tmp_path)
    (tmp_path / "selection.csv").write_text(f"object_id\n{MIDRC_ID}\n")
    if source == "zenodo":
        fake = FakeHTTP().install(monkeypatch)
        fake.get = lambda url, params, headers: tiny_record()[0]
    with pytest.raises(
        RadgetError, match=r"^nlst is a registered dataset: .*radget manifest nlst "
    ):
        getattr(source_api, source)(
            *args, **({} if len(args) > 1 else {"download": True}), dataset_id="nlst"
        )
    assert not cohorts.exists()  # refused before anything is written


def test_the_folder_of_a_registered_dataset_is_refused_for_the_files_of_a_page(
    cohorts, monkeypatch
):
    from tests.sources.test_tcia_files import RADIOGENOMICS, Site

    Site(FakeHTTP().install(monkeypatch))
    with pytest.raises(RadgetError, match="nlst is a registered dataset"):
        source_api.tcia(RADIOGENOMICS, files="*", download=True, dataset_id="nlst", verbose=False)
    assert not cohorts.exists()


@needs_duckdb
def test_the_folder_of_another_idc_collection_is_refused(cohorts, idc):
    """Its manifest is neither reused (nothing would be fetched) nor rebuilt (one folder would hold both)."""
    fx = ct_and_mr()
    for patient in (1, 2):
        fx.add("another", "CT", patient=patient, files=2, size_mb=0.0002)
    idc(fx)
    source_api.idc("madeup", download=True, groups="ct", dataset_id="mine", verbose=False)
    before = only(cohorts, "mine/manifests/idc/v25/summary.json").read_bytes()
    with pytest.raises(RadgetError, match=r"mine holds idc:madeup.*--dataset-id.*idc:another"):
        source_api.idc("another", download=True, groups="ct", dataset_id="mine", verbose=False)
    assert only(cohorts, "mine/manifests/idc/v25/summary.json").read_bytes() == before


def test_the_folder_of_another_tcia_collection_is_refused_on_another_day(cohorts, monkeypatch):
    tcia_collection(monkeypatch, ["CC BY 4.0"])
    source_api.tcia("Toy", download=True, dataset_id="mine", verbose=False)
    monkeypatch.setattr(
        provenance, "utc_date", lambda: "2026-01-03"
    )  # the next manifest has a folder of its own
    with pytest.raises(RadgetError, match="mine holds tcia:Toy"):
        source_api.tcia("Other Toy", download=True, dataset_id="mine", verbose=False)
    assert source_api.tcia("toy", download=True, dataset_id="mine", verbose=False)["verify"][
        "passed"
    ]


def test_the_folder_of_another_zenodo_record_is_refused(cohorts, monkeypatch):
    from tests.sources.test_zenodo import serve, tiny_record

    records, fake = {}, FakeHTTP().install(monkeypatch)
    for rid in ("900001", "900002"):
        records[rid], served = tiny_record(rid)
        fake.files.update(served)
    serve(fake, records)
    source_api.zenodo("900001", download=True, dataset_id="mine", verbose=False)
    with pytest.raises(RadgetError, match="mine holds zenodo:900001"):
        source_api.zenodo("900002", download=True, dataset_id="mine", verbose=False)


def test_the_folder_of_another_companion_is_refused(cohorts, monkeypatch):
    from tests.sources.test_companions import ACC, GEO_GSM, GEO_SELF, MATRIX, RAW

    fake = FakeHTTP().install(monkeypatch)
    fake.text = {ACC.format("self"): GEO_SELF, ACC.format("gsm"): GEO_GSM}
    fake.files = {MATRIX: b"matrix", RAW: b"raw tar"}
    source_api.geo("GSE1234", download=True, dataset_id="mine", verbose=False)
    with pytest.raises(RadgetError, match="mine holds geo:GSE1234"):
        source_api.geo("GSE99", download=True, dataset_id="mine", verbose=False)


# --- terms to confirm ---------------------------------------------------------------------------------------


def card(root, dataset_id):
    return json.loads((root / dataset_id / "DATASET.json").read_text())


@needs_duckdb
def test_an_idc_collection_that_is_not_cc_by_needs_a_confirmation(cohorts, idc):
    fx = ct_and_mr(license="CC BY-NC 3.0")
    fx.add("madeup", "SEG", files=1, size_mb=0.0001, license=None)
    idc(fx)
    assert source_api.idc("madeup", json=True, verbose=False)  # listing asks nothing
    with pytest.raises(LicenceNotAccepted) as e:
        source_api.idc("madeup", download=True, verbose=False)
    assert e.value.terms == "IDC states licence CC BY-NC 3.0; IDC states no licence for 1 series"
    assert not (cohorts / "idc_madeup").exists()  # asked before anything is written
    got = source_api.idc("madeup", download=True, accept_licence=True, verbose=False)
    assert got["verify"]["passed"]
    written = card(cohorts, "idc_madeup")
    assert written["licence_terms_to_confirm"] == e.value.terms
    assert written["licence_confirmations"]["idc_madeup"]["terms"] == e.value.terms


@needs_duckdb
def test_only_the_series_that_are_fetched_are_asked_about(cohorts, idc):
    """As NSCLC-Radiomics: the images are non-commercial, an analysis result of them is CC BY."""
    fx = fake_index.FakeIndex()
    fx.add("madeup", "CT", files=2, size_mb=0.0002, license="CC BY-NC 3.0")
    fx.add("madeup", "SEG", files=1, size_mb=0.0001, license="CC BY 4.0")
    fx.add("madeup", "SEG", ar="made_up_masks", files=1, size_mb=0.0001, license="CC BY-NC 4.0")
    idc(fx)
    assert source_api.idc("madeup", download=True, groups="seg", verbose=False)["verify"]["passed"]
    assert card(cohorts, "idc_madeup")["licence_terms_to_confirm"] is None
    for groups, licence in (("seg,ct", "CC BY-NC 3.0"), ("analysis", "CC BY-NC 4.0")):
        with pytest.raises(LicenceNotAccepted, match=f"IDC states licence {licence}"):
            source_api.idc("madeup", download=True, groups=groups, verbose=False)


def tcia_collection(monkeypatch, licences):
    """TCIA serving one CT series of one file under each licence."""
    from radget.sources import tcia

    fake = FakeHTTP().install(monkeypatch)
    found = []
    for k, licence in enumerate(licences):
        packed = io.BytesIO()
        with zipfile.ZipFile(packed, "w") as z:
            z.writestr("1-1.dcm", b"12345")
        fake.files[f"{tcia.BASE}/getImage?SeriesInstanceUID=1.2.3.4.{k}"] = packed.getvalue()
        series = {
            "SeriesInstanceUID": f"1.2.3.4.{k}",
            "Modality": "CT",
            "ImageCount": 1,
            "FileSize": 5,
        }
        found.append(series | ({"LicenseName": licence} if licence else {}))
    fake.get = lambda url, params, headers: found


def test_tcia_series_that_are_not_cc_by_need_a_confirmation(cohorts, monkeypatch):
    tcia_collection(monkeypatch, ["CC BY-NC 4.0", "CC BY 4.0", None])
    with pytest.raises(LicenceNotAccepted) as e:
        source_api.tcia("Toy", download=True, verbose=False)
    assert e.value.terms == "TCIA states licence CC BY-NC 4.0; TCIA states no licence for 1 series"
    assert not (cohorts / "tcia_toy").exists()
    assert source_api.tcia("Toy", download=True, accept_licence=True, verbose=False)["verify"][
        "passed"
    ]
    assert card(cohorts, "tcia_toy")["licence_confirmations"]["tcia_toy"]["terms"] == e.value.terms


@pytest.mark.parametrize(
    ("licence", "asks"),
    [
        ("CC BY 3.0", False),
        (
            "Creative Commons Attribution 3.0 Unported License",
            False,
        ),  # the same licence, by its full name
        ("Creative Commons Attribution 4.0 International License", False),
        ("Creative Commons Attribution-NonCommercial 4.0 International License", True),
        (
            "Creative Commons Attribution-NonCommercial 3.0 Unported License",
            True,
        ),  # as TCIA's series API spells it
        ("CC BY-SA 4.0", True),
        ("TCIA Restricted", True),
    ],
)
def test_only_cc_by_asks_nothing(licence, asks):
    from radget.sources import common

    assert bool(common.licence_terms("TCIA", {licence: 1}, "series")) is asks


@needs_duckdb
def test_the_command_line_takes_the_confirmation_for_idc(cohorts, idc, tmp_path, capsys):
    idc(ct_and_mr(license="CC BY-NC 3.0"))
    assert cli.main(["idc", "madeup", "--download", "-q"]) == 2
    assert "CC BY-NC 3.0" in capsys.readouterr().err
    assert (
        cli.main(
            [
                "idc",
                "madeup",
                "--download",
                "--accept-licence",
                "-q",
                "-o",
                str(tmp_path / "r.json"),
            ]
        )
        == 0
    )
