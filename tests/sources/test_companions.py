"""GEO, GDC and PDC companions and the imaging-to-molecular link tables (stand-in HTTP, made-up ids)."""

import csv
import hashlib
import json
import stat
import textwrap
import types

import pytest

from radget import api, cli
from radget.api import sources as source_api
from radget.cohort import links, manifests
from radget.errors import AccessRefused, ConfigError, HostNotAllowed, RadgetError, SourceError
from radget.fetching.placement import TransferFailed
from radget.registry import Companion
from radget.sources import common, gdc, geo, pdc
from tests import fake_index, registry_helpers
from tests.http_fakes import FakeHTTP

GEO_SELF = """^SERIES = GSE1234
!Series_title = A made-up series
!Series_type = Expression profiling by array
!Series_platform_id = GPL1
!Series_sample_id = GSM1
!Series_sample_id = GSM2
!Series_supplementary_file = ftp://ftp.ncbi.nlm.nih.gov/geo/series/GSE1nnn/GSE1234/suppl/GSE1234_RAW.tar
"""
GEO_GSM = """^SAMPLE = GSM1
!Sample_title = lung_1
!Sample_supplementary_file_1 = ftp://x/GSM1_FAKE-lungfake-001.CEL.gz
^SAMPLE = GSM2
!Sample_title = lung_2
!Sample_supplementary_file_1 = ftp://x/GSM2_FAKE-other-009.CEL.gz
"""
ACC = "https://www.ncbi.nlm.nih.gov/geo/query/acc.cgi?acc=GSE1234&targ={}&form=text&view=brief"
MATRIX = (
    "https://ftp.ncbi.nlm.nih.gov/geo/series/GSE1nnn/GSE1234/matrix/GSE1234_series_matrix.txt.gz"
)
RAW = "https://ftp.ncbi.nlm.nih.gov/geo/series/GSE1nnn/GSE1234/suppl/GSE1234_RAW.tar"


def test_safe_ext_and_slug():
    assert common.safe_ext("x.wxs.aliquot_ensemble_masked.maf.gz") == ".maf.gz"
    assert common.safe_ext("nationwidechildrens.org_clinical.TCGA-05-4244.xml") == ".xml"
    assert common.safe_ext("noext") == ""
    assert common.slug("Gene Expression Quantification") == "gene_expression_quantification"


def test_file_fetcher_checks_a_pinned_sha256_and_stays_on_the_named_hosts(tmp_path, monkeypatch):
    fake = FakeHTTP().install(monkeypatch)
    url = "https://files.example/f.csv"
    fake.files = {url: b"abc"}
    row = {
        "object_id": "o",
        "stored_name": "o.csv",
        "url": url,
        "bytes": "3",
        "md5": "",
        "group": "g",
    }
    with pytest.raises(TransferFailed, match="pinned") as e:
        common.FileFetcher("r").fetch({**row, "sha256": "0" * 64}, tmp_path)
    assert e.value.retry is False and not (tmp_path / "o.csv").exists()
    good = hashlib.sha256(b"abc").hexdigest()
    assert common.FileFetcher("r").fetch({**row, "sha256": good}, tmp_path).sha256 == good
    fake.off_host = {url}
    with pytest.raises(TransferFailed) as e:
        common.FileFetcher("r", hosts=("files.example",)).fetch({**row, "sha256": ""}, tmp_path)
    assert e.value.retry is False


def test_geo_series_folders():
    assert (
        geo.series_url("GSE103584") == "https://ftp.ncbi.nlm.nih.gov/geo/series/GSE103nnn/GSE103584"
    )
    assert geo.series_url("GSE58661").endswith("/GSE58nnn/GSE58661")
    assert geo.series_url("GSE12").endswith("/GSEnnn/GSE12")
    with pytest.raises(ConfigError):
        geo.series_url("GSM1")


@pytest.mark.parametrize("accession", ["GSM254625", "GDS1234", "GPL96", "gse103584", ""])
def test_geo_refuses_anything_but_a_series_before_asking_geo(monkeypatch, accession):
    fake = FakeHTTP().install(
        monkeypatch
    )  # holds no answers: any request would fail the test another way
    with pytest.raises(ConfigError, match="not a GEO series accession"):
        source_api.geo(accession, json=True, verbose=False)
    with pytest.raises(ConfigError, match="GSE followed by digits"):
        geo.listing(accession)
    assert not fake.text and not fake.files


@pytest.fixture
def geo_http(monkeypatch):
    fake = FakeHTTP().install(monkeypatch)
    fake.text = {ACC.format("self"): GEO_SELF, ACC.format("gsm"): GEO_GSM}
    fake.files = {MATRIX: b"matrix", RAW: b"raw tar"}
    return fake


def test_geo_links_samples_through_a_pattern(geo_http):
    comp = Companion(
        "geo",
        "GSE1234",
        "t",
        "l",
        "c",
        folders=("matrix", "suppl"),
        link_field="supplementary_file",
        link_pattern=r"_([A-Za-z0-9-]+)\.CEL\.gz$",
    )
    cases = geo.sample_cases(comp, geo.samples("GSE1234"))
    assert [c["patient_key"] for c in cases] == ["FAKE-lungfake-001", "FAKE-other-009"]
    by_title = geo.sample_cases(
        Companion("geo", "GSE1234", "t", "l", "c", link_field="title"), geo.samples("GSE1234")
    )
    assert [c["patient_key"] for c in by_title] == ["lung_1", "lung_2"]
    assert geo.series_files("GSE1234", ("matrix", "suppl")) == [("matrix", MATRIX), ("suppl", RAW)]


def test_geo_manifest_refuses_a_file_of_unknown_size(geo_http, tmp_path):
    comp = Companion(
        "geo", "GSE1234", "t", "l", "c", folders=("matrix", "suppl"), link_field="title"
    )
    del geo_http.files[RAW]  # HEAD gives no Content-Length
    with pytest.raises(SourceError, match=r"no size for GSE1234 suppl/[0-9a-f-]{36};"):
        geo.build_manifest(
            types.SimpleNamespace(dataset_id="toy"), [comp], tmp_path / "m", release="r"
        )
    assert not (tmp_path / "m").exists()


def test_geo_files_come_from_ncbi_only(geo_http, tmp_path):
    comp = Companion(
        "geo", "GSE1234", "t", "l", "c", folders=("matrix", "suppl"), link_field="title"
    )
    row = {
        "object_id": "x",
        "stored_name": "x.gz",
        "bytes": "6",
        "md5": "",
        "sha256": "",
        "url": MATRIX,
    }
    geo.fetcher("r", None).fetch(row, tmp_path)
    geo_http.off_host = {MATRIX}  # the file now redirects to another host
    with pytest.raises(TransferFailed, match="not allowed"):
        geo.fetcher("r", None).fetch(row, tmp_path)
    with pytest.raises(HostNotAllowed):
        geo.build_manifest(
            types.SimpleNamespace(dataset_id="toy"), [comp], tmp_path / "m", release="r"
        )


GEO_COMPANION = """
[[datasets.lungfake.companions]]
source = "geo"
accession = "GSE1234"
title = "Made-up arrays"
folders = ["matrix", "suppl"]
link = { field = "supplementary_file", pattern = '_([A-Za-z0-9-]+)\\.CEL\\.gz$' }
licence = "none stated"
citation = "Made up."
"""


@pytest.mark.skipif(fake_index.duckdb is None, reason="duckdb (an idc-index dependency) is missing")
def test_companions_end_to_end_with_link_tables(tmp_path, geo_http, monkeypatch):
    monkeypatch.setattr("time.sleep", lambda _: None)
    config = registry_helpers.write(
        tmp_path / "d.toml",
        tmp_path / "cohorts",
        registry_helpers.LUNGFAKE.replace(
            "[datasets.noncommercial]",
            textwrap.dedent(GEO_COMPANION) + "\n[datasets.noncommercial]",
        ),
    )
    fake_index.build("lungfake", fake_index.FakeClient(fake_index.standard()), config=config)
    with fake_index.fixed_provenance():
        built = api.manifest(
            "lungfake", companions=True, images=False, config=config, verbose=False
        )
        got = api.download("lungfake", companions=True, images=False, config=config, verbose=False)
        result = api.verify("lungfake", deep=True, config=config, verbose=False)
    assert built["companions"][0]["source"] == "geo"
    counts = got["companions"]["links"]["geo:GSE1234"]
    assert (counts["imaging_patients"], counts["companion_cases"], counts["matched"]) == (3, 2, 1)
    assert (counts["imaging_only"], counts["companion_only"]) == (2, 1)
    table = tmp_path / "cohorts" / "lungfake" / "links" / "geo_GSE1234.csv"
    assert (
        stat.S_IMODE(table.stat().st_mode) == 0o600
        and stat.S_IMODE(table.parent.stat().st_mode) == 0o700
    )
    rows = list(csv.DictReader(table.open()))
    assert {
        r["patient_id"] for r in rows if r["in_imaging"] == "1" and r["in_companion"] == "1"
    } == {"FAKE-lungfake-001"}
    geo_report = next(r for r in result["reports"] if r["source"] == "geo")
    assert geo_report["passed"] and geo_report["objects_expected"] == 2
    assert result["reports"][0]["links"]["geo:GSE1234"]["table_matches"] is True
    assert not any(
        "FAKE-" in json.dumps(r) for r in result["reports"]
    )  # counts only, no identifiers
    stored = list(
        (tmp_path / "cohorts" / "lungfake" / "companions" / "geo" / "GSE1234").glob("*/*/*/*")
    )
    assert sorted(p.suffix for p in stored) == [".gz", ".tar"]
    card = json.loads((tmp_path / "cohorts" / "lungfake" / "DATASET.json").read_text())
    assert [m["source"] for m in card["manifests"]] == ["geo", "idc"]


def test_companions_verify_without_an_images_manifest_and_the_card_records_retrieval(
    tmp_path, geo_http, monkeypatch
):
    monkeypatch.setattr("time.sleep", lambda _: None)
    config = registry_helpers.write(
        tmp_path / "d.toml",
        tmp_path / "cohorts",
        registry_helpers.LUNGFAKE.replace(
            "[datasets.noncommercial]",
            textwrap.dedent(GEO_COMPANION) + "\n[datasets.noncommercial]",
        ),
    )
    card_path = tmp_path / "cohorts" / "lungfake" / "DATASET.json"
    with fake_index.fixed_provenance():
        api.manifest("lungfake", companions=True, images=False, config=config, verbose=False)
        api.download("lungfake", companions=True, images=False, config=config, verbose=False)
        assert (
            json.loads(card_path.read_text())["retrieved_utc"] is None
        )  # downloaded, not yet verified
        result = api.verify("lungfake", deep=True, config=config, verbose=False)
    assert result["passed"] and [r["source"] for r in result["reports"]] == ["geo"]
    assert (
        json.loads(card_path.read_text())["retrieved_utc"] == fake_index.CREATED
    )  # the ledger's last object
    with pytest.raises(RadgetError, match="no manifest"):
        api.verify("lungfake", companions=False, config=config, verbose=False)
    with pytest.raises(RadgetError, match="nothing to verify"):
        api.verify("lungfake", images=False, companions=False, config=config, verbose=False)


@pytest.mark.skipif(fake_index.duckdb is None, reason="duckdb (an idc-index dependency) is missing")
def test_companions_nobody_asked_for_do_not_fail_a_verification(tmp_path):
    """No companion manifest was ever built: a plain verify is about the images."""
    config = registry_helpers.write(
        tmp_path / "d.toml",
        tmp_path / "cohorts",
        registry_helpers.LUNGFAKE.replace(
            "[datasets.noncommercial]",
            textwrap.dedent(GEO_COMPANION) + "\n[datasets.noncommercial]",
        ),
    )
    fake_index.build(
        "lungfake", fake_index.FakeClient(fake_index.standard()), config=config, shards=1
    )
    images = tmp_path / "cohorts" / "lungfake"
    for row in manifests.read_csv(images / "manifests" / "idc" / "v25" / "shard_000.csv"):
        (images / "images" / row["relpath"]).mkdir(parents=True)
        (images / "images" / row["relpath"] / "1.dcm").write_bytes(b"x")
    for companions in (True, False):
        result = api.verify("lungfake", companions=companions, config=config, verbose=False)
        assert result["passed"] is True and "not_built" not in result
    last = json.loads((images / "DATASET.json").read_text())["last_verification"]
    assert last["passed"] is True and "not_built" not in last


def test_companions_of_a_dataset_whose_images_have_no_release_yet(tmp_path, geo_http, monkeypatch):
    """TCIA images are named by the date they were listed, so before that there is no manifest to look in."""
    monkeypatch.setattr("time.sleep", lambda _: None)
    config = registry_helpers.write(
        tmp_path / "d.toml",
        tmp_path / "cohorts",
        textwrap.dedent("""
            [datasets.lungfake]
            title = "Lung fake"
            summary = "A made-up collection."
            source = "tcia"
            accession = "Lung-Fake"
            modalities = ["CT"]
            body_regions = ["chest"]
            licence = "CC BY 3.0"
            citation = "Made up."
            download = ["ct"]
            [datasets.lungfake.groups]
            ct = { modalities = ["CT"] }
            """)
        + textwrap.dedent(GEO_COMPANION),
    )
    api.manifest("lungfake", companions=True, images=False, config=config, verbose=False)
    result = api.download("lungfake", companions=True, images=False, config=config, verbose=False)
    assert result["companions"]["links"] == {} and cli._status(result) == 0
    (run,) = result["companions"]["companions"].values()
    assert [shard["ok"] for shard in run] == [2]
    assert api.verify("lungfake", deep=True, config=config, verbose=False)["passed"]


# --- GDC ----------------------------------------------------------------------------------------------


def gdc_hit(k, access="open", case="FAKE-001"):
    return {
        "file_id": f"00000000-0000-4000-8000-{k:012d}",
        "file_name": f"{case}.clinical.{k}.xml",
        "md5sum": hashlib.md5(b"d").hexdigest(),
        "file_size": 1,
        "data_type": "Clinical Supplement",
        "access": access,
        "cases": [
            {
                "case_id": f"c-{case}",
                "submitter_id": case,
                "samples": [{"submitter_id": f"{case}-01A"}],
            }
        ],
    }


def test_gdc_filters_open_access_and_case_filters():
    comp = Companion(
        "gdc",
        "CPTAC-3",
        "t",
        "l",
        "c",
        data_types=("Masked Somatic Mutation",),
        filters=(("primary_site", ("Bronchus and lung",)),),
    )
    f = gdc.filters(comp)
    fields = {c["content"]["field"]: c["content"]["value"] for c in f["content"]}
    assert fields == {
        "cases.project.project_id": ["CPTAC-3"],
        "access": ["open"],
        "data_type": ["Masked Somatic Mutation"],
        "cases.primary_site": ["Bronchus and lung"],
    }
    assert {
        c["content"]["field"]: c["content"]["value"]
        for c in gdc.filters(comp, "controlled")["content"]
    }["access"] == ["controlled"]


def test_gdc_manifest_pages_counts_controlled_and_writes_cases(tmp_path, monkeypatch):
    fake = FakeHTTP().install(monkeypatch)
    monkeypatch.setattr(gdc, "PAGE", 2)
    hits = [gdc_hit(k) for k in range(3)]

    def post(url, payload, headers):
        access = next(
            c["content"]["value"][0]
            for c in payload["filters"]["content"]
            if c["content"]["field"] == "access"
        )
        if access == "controlled":
            return {"data": {"hits": [], "pagination": {"total": 7}}}
        start = int(payload["from"])
        return {"data": {"hits": hits[start : start + 2], "pagination": {"total": 3}}}

    fake.post = post
    comp = Companion(
        "gdc", "TCGA-LUAD", "t", "GDC open access", "c", data_types=("Clinical Supplement",)
    )
    ds = type("D", (), {"dataset_id": "toy"})()
    with fake_index.fixed_provenance():
        s = gdc.build_manifest(ds, [comp], tmp_path, release="dr46.0")
    assert s["objects"] == 3 and s["controlled_access_files_left_out"] == {"TCGA-LUAD": 7}
    rows = list(manifests.rows(tmp_path, s))
    assert all(r["stored_name"].endswith(".xml") and "FAKE" not in r["stored_name"] for r in rows)
    assert all(r["url"] == f"{gdc.API}/data/{r['object_id']}" for r in rows)
    cases = list(csv.DictReader((tmp_path / "cases.csv").open()))
    assert cases == [
        {
            "accession": "TCGA-LUAD",
            "patient_key": "FAKE-001",
            "case_id": "c-FAKE-001",
            "sample_ids": "FAKE-001-01A",
        }
    ]
    hits.append(gdc_hit(9, access="controlled"))
    with pytest.raises(AccessRefused):
        gdc.build_manifest(ds, [comp], tmp_path / "n", release="dr46.0")


def test_gdc_release_name(monkeypatch):
    fake = FakeHTTP().install(monkeypatch)
    fake.get = lambda url, params, headers: {"data_release_version": {"major": 46, "minor": 0}}
    assert gdc.current_release() == "dr46.0"


# --- PDC ----------------------------------------------------------------------------------------------


def test_pdc_manifest_and_fresh_signed_urls(tmp_path, monkeypatch):
    fake = FakeHTTP().install(monkeypatch)
    files = [
        {
            "file_id": f"00000000-0000-4000-8000-{k:012d}",
            "file_name": f"study.peptides{k}.tsv",
            "md5sum": hashlib.md5(b"p").hexdigest(),
            "file_size": "1",
            "data_category": "Protein Assembly",
            "signedUrl": {"url": f"https://signed.example.invalid/{k}"},
        }
        for k in range(2)
    ]

    def get(url, params, headers):
        q = params["query"]
        if "study (" in q:
            return {
                "data": {
                    "study": [
                        {"study_id": "uuid-v1", "pdc_study_id": "PDC000001", "study_name": "Toy"}
                    ]
                }
            }
        if "filesPerStudy" in q:
            hit = (
                [f for f in files if f'file_name: "{f["file_name"]}"' in q]
                if "file_name:" in q
                else files
            )
            return {"data": {"filesPerStudy": hit}}
        if "paginatedCasesSamplesAliquots" in q:
            return {
                "data": {
                    "paginatedCasesSamplesAliquots": {
                        "total": 1,
                        "casesSamplesAliquots": [
                            {
                                "case_id": "c1",
                                "case_submitter_id": "FAKE-001",
                                "samples": [{"sample_submitter_id": "S1"}],
                            }
                        ],
                    }
                }
            }
        raise AssertionError(q)

    fake.get = get
    comp = Companion("pdc", "PDC000001", "t", "l", "c", data_categories=("Protein Assembly",))
    ds = type("D", (), {"dataset_id": "toy"})()
    with fake_index.fixed_provenance():
        s = pdc.build_manifest(ds, [comp], tmp_path, release="2026-01-02")
    assert s["objects"] == 2 and s["studies"]["PDC000001"]["study_id"] == "uuid-v1"
    rows = list(manifests.rows(tmp_path, s))
    assert all(r["url"] == "" for r in rows)  # signed URLs expire: requested again at download time
    assert pdc.signed_url(rows[0]).startswith("https://signed.example.invalid/")
    assert links.companion_cases(tmp_path, "PDC000001") == {
        "FAKE-001": {"case_id": "c1", "sample_ids": "S1"}
    }
    files[0]["signedUrl"] = None
    with pytest.raises(AccessRefused):
        pdc.build_manifest(ds, [comp], tmp_path / "n", release="r")
    with pytest.raises(ConfigError):
        pdc.files("PDC1")


def test_companion_sources_need_their_settings():
    with pytest.raises(RadgetError, match="data types"):
        source_api.gdc("TCGA-LUAD", download=True, verbose=False)


def test_download_builds_the_companion_manifests_it_lacks(tmp_path, geo_http, monkeypatch):
    monkeypatch.setattr("time.sleep", lambda _: None)
    config = registry_helpers.write(
        tmp_path / "d.toml",
        tmp_path / "cohorts",
        registry_helpers.LUNGFAKE.replace(
            "[datasets.noncommercial]",
            textwrap.dedent(GEO_COMPANION) + "\n[datasets.noncommercial]",
        ),
    )
    with fake_index.fixed_provenance():
        api.download("lungfake", companions=True, images=False, config=config, verbose=False)
        result = api.verify("lungfake", images=False, deep=True, config=config, verbose=False)
    assert result["passed"] and [r["source"] for r in result["reports"]] == ["geo"]


def test_the_size_of_the_companions_is_said_before_they_are_fetched(
    tmp_path, geo_http, monkeypatch, caplog
):
    monkeypatch.setattr("time.sleep", lambda _: None)
    config = registry_helpers.write(
        tmp_path / "d.toml",
        tmp_path / "cohorts",
        registry_helpers.LUNGFAKE.replace(
            "[datasets.noncommercial]",
            textwrap.dedent(GEO_COMPANION) + "\n[datasets.noncommercial]",
        ),
    )
    with fake_index.fixed_provenance():
        api.download("lungfake", companions=True, images=False, config=config)
    said = caplog.messages
    size = next(i for i, message in enumerate(said) if "geo: " in message and " GB" in message)
    fetched = next(i for i, message in enumerate(said) if message.startswith("done:"))
    assert "2 objects, " in said[size] and size < fetched
