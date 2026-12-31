"""TCIA's plain files (sources/tcia_files.py) against recorded answers of TCIA's site API (tests/fixtures/tcia)."""

import dataclasses
import hashlib
import json
import re
import types
import uuid
from pathlib import Path

import pytest

from radget import api, cli
from radget.api import datasets as api_datasets
from radget.api import sources as source_api
from radget.cohort import licences
from radget.errors import ConfigError, LicenceNotAccepted, RadgetError, SourceError
from radget.registry import Companion
from radget.sources import tcia_files as tf
from radget.sources import tcia_site
from tests import fake_index, registry_helpers
from tests.http_fakes import FakeHTTP
from tests.sources.test_companions import ACC, GEO_COMPANION, GEO_GSM, GEO_SELF, MATRIX, RAW

FIX = Path(__file__).resolve().parent.parent / "fixtures" / "tcia"
SLUGS = (
    "cptac-aml",
    "cptac-gbm",
    "tcga-kirc",
    "cptac-ccrcc-tumor-annotations",
    "tcga-kirc-radiogenomics",
)
RADIOGENOMICS = "tcga-kirc-radiogenomics"


def load(name):
    return json.loads((FIX / f"{name}.json").read_text())


class Site:
    """TCIA's site API, answered from the fixture files through FakeHTTP; a test may change the records first."""

    def __init__(self, fake):
        self.fake = fake
        self.collections = load("collections")
        self.results = load("analysis_results")
        self.downloads = load("downloads")
        self.media = load("media")
        self.total_pages = 1
        fake.get = self.get
        fake.headers = lambda url, params: {"x-wp-totalpages": str(self.total_pages)}
        fake.files = {
            url: f"content of {url.rsplit('/', 1)[-1]}".encode() for url in self.media.values()
        }

    def get(self, url, params, headers):
        if url.startswith(tcia_site.MEDIA + "/"):
            return {"source_url": self.media[url.rsplit("/", 1)[-1]]}
        routes = {
            "collections": self.collections,
            "analysis-results": self.results,
            "downloads": self.downloads,
        }
        rows = routes[url[len(tcia_site.API) + 1 :]]
        if "slug" in params:
            rows = [r for r in rows if r["slug"] == params["slug"]]
        if "include" in params:
            wanted = {int(i) for i in params["include"].split(",")}
            rows = [r for r in rows if r["id"] in wanted]
        per, page = int(params["per_page"]), int(params["page"])
        self.total_pages = max(1, -(-len(rows) // per))
        return rows[(page - 1) * per : page * per]

    def download_of(self, slug, k=0):
        """The k-th download record of a page (to change before radget asks)."""
        page = next(p for p in self.collections + self.results if p["slug"] == slug)
        ids = page.get("collection_downloads") or page.get("result_downloads")
        return next(r for r in self.downloads if r["id"] == ids[k])

    def requests(self, part):
        return [c for c in self.fake.calls if c[0] == "GET" and part in c[1]]

    def url_of(self, slug, k=0):
        """Where the file attached to the k-th download of a page is served."""
        return self.media[self.download_of(slug, k)["download_file"]["ID"]]

    def add_file(self, slug, name, **changes):
        """One more public download on a page, attaching uploads/<name>; returns the file's URL."""
        page = next(p for p in self.collections + self.results if p["slug"] == slug)
        ids = page.get("collection_downloads") or page.get("result_downloads")
        new = max(r["id"] for r in self.downloads) + 1
        url = tcia_site.UPLOADS + name
        self.media[str(new)] = url
        self.fake.files.setdefault(url, f"content of {name}".encode())
        record = {
            **self.download_of(RADIOGENOMICS),
            "id": new,
            "download_title": f"Made-up {name}",
            **changes,
        }
        self.downloads.append({**record, "download_file": {"ID": str(new), "guid": url}})
        ids.append(new)
        return url

    def downloaded(self):
        return [c[1] for c in self.fake.calls if c[0] == "DOWNLOAD"]

    def pin(self, url, sha256=None):
        """The registry's pin of a file as the fake site serves it now."""
        data = self.fake.files[url]
        digest = sha256 or hashlib.sha256(data).hexdigest()
        return f'{{ name = "{url.rsplit("/", 1)[-1]}", bytes = {len(data)}, sha256 = "{digest}" }}'


@pytest.fixture
def site(monkeypatch):
    return Site(FakeHTTP().install(monkeypatch))


def every_download(slugs=SLUGS):
    return [d for slug in slugs for d in tcia_site.downloads(tcia_site.find(slug))]


def test_a_public_attached_file_is_fetched_from_tcias_uploads(site):
    found = tcia_site.downloads(tcia_site.find(RADIOGENOMICS))
    assert [d.fetched for d in found] == [True]
    d = found[0]
    assert (
        d.url.startswith(tcia_site.UPLOADS)
        and d.reason == ""
        and d.file_name == "FullDataforAnalysis071714.csv"
    )
    assert (d.licence, d.access, d.stated_size, d.date_updated) == (
        "CC BY 3.0",
        "Public",
        "17.04 kb",
        "2023-11-20",
    )
    assert tcia_site.with_size(d) == (d, len(site.fake.files[d.url]))


def test_limited_aspera_and_series_lists_are_named_and_not_fetched(site):
    found = every_download()
    assert {d.reason for d in found} == {
        "",
        tcia_site.LIMITED,
        tcia_site.ASPERA,
        tcia_site.SERIES_LIST,
    }
    assert all(d.fetched == (d.reason == "") for d in found)
    assert sorted(d.file_name for d in found if d.fetched) == [
        "CPTAC-AML-Additional-Data-Elements_04142025.xlsx",
        "FullDataforAnalysis071714.csv",
        "Metadata_Report_CPTAC_CCRCC_2025_10_20-1.csv",
    ]
    limited = next(d for d in found if d.reason == tcia_site.LIMITED)
    assert (limited.url, limited.licence) == (
        "",
        "TCIA Restricted",
    )  # its attachment is never asked for
    assert all(tcia_site.with_size(d) == (d, None) for d in found if not d.fetched)


@pytest.mark.parametrize(
    "licence",
    [
        "NIH Controlled Data Access Policy",  # S0819's images, marked Public (2026-12-17)
        "NIH Controlled Data Access Policy with No Commercial Use",
        "NCTN/NCORP Data Archive License (Without Collaborative Agreement)",  # CALGB50303's
        "NCTN/NCORP Data Archive License (With Collaborative Agreement)",
        "TCIA Restricted",
        "TCIA Limited",
    ],
)
def test_a_download_marked_public_under_a_controlled_licence_is_limited(licence):
    record = {"download_access": "Public", "data_license": licence}
    assert tcia_site.download_kind(record) == "limited"


@pytest.mark.parametrize(
    "licence", ["CC BY 3.0", "CC BY 4.0", "CC BY-NC 4.0", "TCIA No Commercial Limited", False]
)
def test_a_public_download_under_an_open_or_unstated_licence_is_not_limited(licence):
    record = {"download_access": "Public", "data_license": licence}
    assert tcia_site.download_kind(record) != "limited"


def test_an_attachment_on_another_host_is_not_fetched(site):
    attachment = site.download_of(RADIOGENOMICS)["download_file"]["ID"]
    site.media[attachment] = "https://files.example/x.csv"
    (d,) = tcia_site.downloads(tcia_site.find(RADIOGENOMICS))
    assert (d.fetched, d.reason, d.url) == (
        False,
        tcia_site.OFF_HOST,
        "https://files.example/x.csv",
    )


def test_a_file_that_redirects_to_another_host_is_not_fetched(site):
    (d,) = tcia_site.downloads(tcia_site.find(RADIOGENOMICS))
    site.fake.off_host = {d.url}
    moved, size = tcia_site.with_size(d)
    assert (moved.fetched, moved.reason, size) == (False, tcia_site.REDIRECTED, None)


def test_types_licences_and_sizes_of_any_shape_are_read(site):
    record = site.download_of(RADIOGENOMICS)
    record.update(
        download_type=["Image Annotations", "Clinical Data"], data_license=False, download_size=[]
    )
    (d,) = tcia_site.downloads(tcia_site.find(RADIOGENOMICS))
    assert (d.types, d.group) == (
        ("Clinical Data", "Image Annotations"),
        "clinical_data_image_annotations",
    )
    assert (d.licence, d.stated_size, d.fetched) == ("", "", True)
    record.update(download_type=False)
    assert tcia_site.downloads(tcia_site.find(RADIOGENOMICS))[0].group == "files"


def test_a_name_matches_by_slug_or_short_title(site):
    page = tcia_site.find(RADIOGENOMICS)
    assert (page.kind, page.title, page.doi) == (
        "analysis result",
        "TCGA-KIRC-Radiogenomics",
        "10.7937/K9/TCIA.2014.K6M61GDW",
    )
    assert (page.version, page.date_updated, page.subjects, len(page.download_ids)) == (
        "1",
        "2015-05-28",
        "103",
        1,
    )
    assert (
        tcia_site.find("TCGA-KIRC-Radiogenomics") == page
        and tcia_site.find(" tcga kirc radiogenomics ") == page
    )
    assert tcia_site.find("TCGA-KIRC").kind == "collection"
    site.results[1]["result_short_title"] = (
        "KIRC Radiogenomics"  # a short title that is not the slug
    )
    assert tcia_site.find("kirc radiogenomics").slug == RADIOGENOMICS


def test_a_name_that_matches_nothing_names_the_closest(site):
    with pytest.raises(
        ConfigError, match=r"no collection or analysis result .*closest: tcga-kirc-radiogenomics"
    ):
        tcia_site.find("tcga-kirc-radiogenomic")


def test_a_slug_that_is_a_collection_and_an_analysis_result_is_refused(site):
    site.results.append({**site.results[0], "id": 1, "slug": "tcga-kirc"})
    with pytest.raises(ConfigError, match="both a collection and an analysis result"):
        tcia_site.find("tcga-kirc")


def test_records_reads_every_page_and_refuses_an_answer_that_is_no_list(site):
    site.collections[:] = [{"id": k, "slug": f"made-up-{k}"} for k in range(250)]
    assert [r["id"] for r in tcia_site.records("collections")] == list(range(250))
    assert [c[2]["page"] for c in site.requests("/collections")] == ["1", "2", "3"]
    site.fake.get = lambda url, params, headers: {"code": "rest_no_route", "data": {"status": 404}}
    with pytest.raises(SourceError, match="collections"):
        tcia_site.records("collections")


# --- manifests, pins, terms and downloads ----------------------------------------------------------------

AML = "cptac-aml"
SUBJECT = f"lungfake tcia_files:{RADIOGENOMICS}"


def companion(pins, slug=RADIOGENOMICS, licence="CC BY 3.0", extra=""):
    return (
        f'\n[[datasets.lungfake.companions]]\nsource = "tcia_files"\naccession = "{slug}"\n'
        f'title = "Made-up title"\nlicence = "{licence}"\ncitation = "Made up."\nfiles = [{pins}]\n{extra}\n'
    )


def config_with(tmp_path, *companions):
    """A registry whose lungfake dataset carries the given companions."""
    tables = registry_helpers.LUNGFAKE.replace(
        "[datasets.noncommercial]", "".join(companions) + "\n[datasets.noncommercial]"
    )
    return registry_helpers.write(tmp_path / "d.toml", tmp_path / "cohorts", tables)


def manifest(config):
    with fake_index.fixed_provenance():
        return api.manifest("lungfake", companions=True, images=False, config=config, verbose=False)


def download(config, **kw):
    with fake_index.fixed_provenance():
        return api.download(
            "lungfake", companions=True, images=False, config=config, verbose=False, **kw
        )


def built(tmp_path):
    return list((tmp_path / "cohorts" / "lungfake" / "manifests").glob("tcia_files/*/summary.json"))


def stored(tmp_path):
    return list((tmp_path / "cohorts" / "lungfake" / "companions").glob("tcia_files/*/*/*/*/*"))


def test_a_pinned_companion_is_listed_downloaded_and_verified(tmp_path, site):
    url = site.url_of(AML, 2)  # CPTAC-AML: a series list, an Aspera package and one spreadsheet
    config = config_with(tmp_path, companion(site.pin(url), slug=AML, licence="CC BY 4.0"))
    summary = manifest(config)["companions"][0]
    got = download(config)
    with fake_index.fixed_provenance():
        result = api.verify("lungfake", deep=True, config=config, verbose=False)
    assert (summary["source"], summary["objects"], summary["api"]) == (
        "tcia_files",
        1,
        tcia_site.API,
    )
    assert summary["pages"] == {
        AML: {
            "kind": "collection",
            "doi": "10.7937/TCIA.2019.B6FOE619",
            "version": "5",
            "date_updated": "2025-04-15",
        }
    }
    assert [(x["title"], x["reason"], x["stated_size"]) for x in summary["left_out"][AML]] == [
        ("Images", tcia_site.SERIES_LIST, "2.51 gb"),
        ("Tissue Slide Images", tcia_site.ASPERA, "1.02 tb"),
    ]
    assert summary["selection"] == {AML: ["*"]}
    oid = str(uuid.uuid5(uuid.NAMESPACE_URL, url))
    assert summary["download_dates"] == {
        AML: {oid: "2025-04-15"}
    }  # by object id: file names stay in the shards
    assert "Additional-Data-Elements" not in json.dumps(summary)
    assert got["companions"]["companions"]["tcia_files"][0]["ok"] == 1
    assert result["passed"] and [r["source"] for r in result["reports"]] == ["tcia_files"]
    root = tmp_path / "cohorts" / "lungfake"
    assert Path(summary["manifest_dir"]).parent == root / "manifests" / "tcia_files"
    (file,) = stored(tmp_path)
    assert (
        file
        == root
        / "companions"
        / "tcia_files"
        / AML
        / "clinical_data_other"
        / oid[:2]
        / oid
        / f"{oid}.xlsx"
    )
    assert file.read_bytes() == site.fake.files[url]  # no stored path holds TCIA's file name
    card = json.loads((root / "DATASET.json").read_text(encoding="utf-8"))
    assert [m["source"] for m in card["manifests"]] == ["tcia_files"]


@pytest.mark.parametrize("case", ["gained", "lost", "resized"])
def test_a_page_that_gained_lost_or_resized_a_file_stops_the_build(tmp_path, site, case):
    url = site.url_of(RADIOGENOMICS)
    pins, named = site.pin(url), "FullDataforAnalysis071714.csv"
    if case == "gained":
        site.add_file(RADIOGENOMICS, "NewTable.csv")
        named = "NewTable.csv"
    elif case == "lost":
        pins += f', {{ name = "Gone.csv", bytes = 5, sha256 = "{"0" * 64}" }}'
        named = "Gone.csv"
    else:
        site.fake.files[url] += b" and more"
    with pytest.raises(
        RadgetError,
        match=rf"{re.escape(named)}.*update files in \[\[datasets\.lungfake\.companions\]\]",
    ):
        manifest(config_with(tmp_path, companion(pins)))
    assert not built(tmp_path)


def test_a_file_that_differs_from_its_pinned_sha256_is_refused_and_not_retried(
    tmp_path, site, monkeypatch
):
    monkeypatch.setattr("time.sleep", lambda _: pytest.fail("a changed file must not be retried"))
    config = config_with(tmp_path, companion(site.pin(site.url_of(RADIOGENOMICS), sha256="0" * 64)))
    manifest(config)
    (shard,) = download(config)["companions"]["companions"]["tcia_files"]
    assert (shard["ok"], shard["failed"]) == (0, 1)
    assert len(site.downloaded()) == 1 and not stored(tmp_path)


def test_a_file_without_a_size_stops_the_build(tmp_path, site):
    url = site.url_of(RADIOGENOMICS)
    config = config_with(tmp_path, companion(site.pin(url)))
    del site.fake.files[url]  # HEAD gives no Content-Length
    with pytest.raises(
        SourceError, match=r"no size for tcga-kirc-radiogenomics FullDataforAnalysis071714\.csv"
    ):
        manifest(config)
    assert not built(tmp_path)


def test_a_redirect_to_another_host_leaves_the_file_out_or_stops_a_pinned_build(tmp_path, site):
    url = site.url_of(RADIOGENOMICS)
    other = site.add_file(RADIOGENOMICS, "Other.csv")
    site.fake.off_host = {url}
    adhoc = Companion(
        "tcia_files", RADIOGENOMICS, "t", "as TCIA states per file", "c", patterns=("*",)
    )
    toy = types.SimpleNamespace(dataset_id="toy")
    summary = tf.build_manifest(toy, [adhoc], tmp_path / "m", release="2026-12-01")
    assert summary["objects"] == 1
    title = site.download_of(RADIOGENOMICS)["download_title"]
    assert [(x["title"], x["reason"]) for x in summary["left_out"][RADIOGENOMICS]] == [
        (title, tcia_site.REDIRECTED)
    ]
    with pytest.raises(RadgetError, match=r"FullDataforAnalysis071714\.csv"):
        manifest(config_with(tmp_path, companion(f"{site.pin(url)}, {site.pin(other)}")))


def test_the_same_file_attached_twice_is_one_object(tmp_path, site):
    url = site.url_of(RADIOGENOMICS)
    assert site.add_file(RADIOGENOMICS, "FullDataforAnalysis071714.csv") == url
    assert (
        manifest(config_with(tmp_path, companion(site.pin(url))))["companions"][0]["objects"] == 1
    )


def test_patterns_narrow_an_unpinned_companion(tmp_path, site):
    site.add_file(RADIOGENOMICS, "Other.xlsx")
    toy = types.SimpleNamespace(dataset_id="toy")
    one = Companion(
        "tcia_files", RADIOGENOMICS, "t", "as TCIA states per file", "c", patterns=("*.xlsx",)
    )
    summary = tf.build_manifest(toy, [one], tmp_path / "m", release="2026-12-01")
    assert (summary["objects"], summary["selection"]) == (1, {RADIOGENOMICS: ["*.xlsx"]})
    none = dataclasses.replace(one, patterns=("*.nomatch",))
    with pytest.raises(RadgetError, match="2 fetched"):
        tf.build_manifest(toy, [none], tmp_path / "n", release="2026-12-01")


def test_a_licence_the_entry_does_not_name_stops_a_pinned_build(tmp_path, site):
    site.download_of(RADIOGENOMICS)["data_license"] = "CC BY 4.0"
    with pytest.raises(RadgetError, match=r"CC BY 4\.0.*review the entry"):
        manifest(config_with(tmp_path, companion(site.pin(site.url_of(RADIOGENOMICS)))))
    assert not built(tmp_path)


def test_terms_stop_the_build_without_confirm_and_the_download_without_acceptance(tmp_path, site):
    site.download_of(RADIOGENOMICS)["data_license"] = "CC BY-NC 4.0"
    pins = site.pin(site.url_of(RADIOGENOMICS))
    with pytest.raises(ConfigError, match="confirm"):
        manifest(config_with(tmp_path, companion(pins, licence="CC BY-NC 4.0")))
    extra = 'confirm = "non-commercial use only"'
    config = config_with(tmp_path, companion(pins, licence="CC BY-NC 4.0", extra=extra))
    manifest(config)
    with pytest.raises(LicenceNotAccepted, match=SUBJECT):
        download(config)
    assert not site.downloaded()
    assert (
        download(config, accept_licence=True)["companions"]["companions"]["tcia_files"][0]["ok"]
        == 1
    )
    card = json.loads(
        (tmp_path / "cohorts" / "lungfake" / "DATASET.json").read_text(encoding="utf-8")
    )
    assert card["licence_confirmations"][SUBJECT]["terms"] == "non-commercial use only"


def test_a_confirmation_is_asked_before_any_companion_is_fetched(tmp_path, site):
    site.fake.text = {ACC.format("self"): GEO_SELF, ACC.format("gsm"): GEO_GSM}
    site.fake.files.update({MATRIX: b"matrix", RAW: b"raw tar"})
    site.download_of(RADIOGENOMICS)["data_license"] = "CC BY-NC 4.0"
    confirming = companion(
        site.pin(site.url_of(RADIOGENOMICS)),
        licence="CC BY-NC 4.0",
        extra='confirm = "non-commercial use only"',
    )
    config = config_with(
        tmp_path, GEO_COMPANION, confirming
    )  # the GEO companion comes first and asks nothing
    assert len(manifest(config)["companions"]) == 2
    with pytest.raises(LicenceNotAccepted):
        download(config)
    assert not site.downloaded()


def test_terms_name_licences_that_are_not_cc_by(site):
    (d,) = tcia_site.downloads(tcia_site.find(RADIOGENOMICS))
    assert tf.terms([d, dataclasses.replace(d, licence="CC BY 4.0")]) == ""
    unclear = [dataclasses.replace(d, licence="CC BY-NC 4.0"), dataclasses.replace(d, licence="")]
    assert (
        tf.terms(unclear)
        == "TCIA states licence CC BY-NC 4.0; TCIA states no licence for 1 file(s)"
    )


# --- radget tcia: all of TCIA, a page's files, an ad-hoc download -----------------------------------------

CATALOG = [
    "name",
    "slug",
    "kind",
    "doi",
    "subjects",
    "date_updated",
    "series_lists",
    "files",
    "aspera_packages",
]
LISTING = [
    "page",
    "kind",
    "title",
    "type",
    "file",
    "bytes",
    "stated_size",
    "licence",
    "access",
    "date_updated",
    "link",
]
ADHOC = "tcia_files_tcga_kirc_radiogenomics"


def fetch(name, files, root, **kw):
    with fake_index.fixed_provenance():
        return source_api.tcia(name, download=True, files=files, root=root, verbose=False, **kw)


def test_tcia_without_a_name_lists_every_page(site):
    rows = source_api.tcia(json=True, verbose=False)
    assert [(r["kind"], r["slug"]) for r in rows] == [
        ("collection", "cptac-aml"),
        ("collection", "cptac-gbm"),
        ("collection", "tcga-kirc"),
        ("analysis result", "cptac-ccrcc-tumor-annotations"),
        ("analysis result", RADIOGENOMICS),
    ]
    assert all(list(r) == [*CATALOG, "limited"] for r in rows)
    counts = {
        r["slug"]: (r["series_lists"], r["files"], r["aspera_packages"], r["limited"]) for r in rows
    }
    assert counts == {
        "cptac-aml": (
            1,
            1,
            1,
            0,
        ),  # its series list is told by "Requires TCIA Data Retriever", not by its guid
        "cptac-gbm": (0, 0, 1, 1),
        "tcga-kirc": (1, 0, 0, 0),
        "cptac-ccrcc-tumor-annotations": (1, 1, 0, 0),
        RADIOGENOMICS: (0, 1, 0, 0),
    }
    kirc = rows[2]
    assert (kirc["name"], kirc["doi"], kirc["subjects"]) == (
        "TCGA-KIRC",
        "10.7937/K9/TCIA.2016.V6PBVTDR",
        "267",
    )
    assert not site.requests("/media/")  # read from the listings alone: no request per attachment


def test_files_lists_every_download_with_its_status(site):
    rows = source_api.tcia("CPTAC-AML", files="*", json=True, verbose=False)
    assert all(list(r) == [*LISTING, "status", "reason"] for r in rows) and {
        r["page"] for r in rows
    } == {AML}
    assert [(r["status"], r["reason"]) for r in rows] == [
        ("not fetched", tcia_site.SERIES_LIST),
        ("not fetched", tcia_site.ASPERA),
        ("fetched", None),
    ]
    sheet = rows[2]
    assert [r["bytes"] for r in rows] == [None, None, len(site.fake.files[site.url_of(AML, 2)])]
    assert (sheet["file"], sheet["type"]) == (
        "CPTAC-AML-Additional-Data-Elements_04142025.xlsx",
        "Clinical Data; Other",
    )
    assert (sheet["licence"], sheet["access"], sheet["stated_size"]) == (
        "CC BY 4.0",
        "Public",
        "33 kb",
    )
    assert not site.downloaded()
    assert [r["link"] for r in rows] == [
        None,
        site.download_of(AML, 1)["download_url"],
        None,
    ]  # the Aspera package's
    assert rows[1]["link"].startswith("https://faspex.cancerimagingarchive.net/")
    narrowed = source_api.tcia("CPTAC-AML", files="*.csv", json=True, verbose=False)
    assert [r["status"] for r in narrowed] == [
        "not fetched",
        "not fetched",
    ]  # what is not fetched always shows


def test_files_download_fetches_verifies_and_narrows(tmp_path, site):
    got = fetch(RADIOGENOMICS, "*", tmp_path)
    assert got["dataset"] == ADHOC and got["verify"]["passed"]
    assert len(site.downloaded()) == 1 and (tmp_path / ADHOC / "DATASET.json").exists()
    again = fetch("TCGA-KIRC-Radiogenomics", "*", tmp_path)
    assert again["verify"]["passed"] and len(site.downloaded()) == 1  # nothing is fetched twice
    with pytest.raises(RadgetError, match=r"matches \*\.nomatch: it has 1 fetched file"):
        fetch(RADIOGENOMICS, "*.nomatch", tmp_path)


def test_another_selection_rebuilds_the_manifest(tmp_path, site):
    other = site.add_file(RADIOGENOMICS, "Other.xlsx")
    first = fetch(RADIOGENOMICS, "*.xlsx", tmp_path)
    (kept,) = (tmp_path / ADHOC / "companions" / "tcia_files").glob("*/*/*/*/*")
    made = kept.stat().st_mtime_ns
    second = fetch(RADIOGENOMICS, ["*"], tmp_path)
    assert first["verify"]["reports"][0]["objects_expected"] == 1
    assert second["verify"]["reports"][0]["objects_expected"] == 2 and second["verify"]["passed"]
    assert kept.stat().st_mtime_ns == made and site.downloaded().count(other) == 1


def test_a_page_with_nothing_to_fetch_says_what_it_has(tmp_path, site):
    wanted = (
        r'no file that radget fetches \(1 x DICOM series list.*radget tcia "TCGA-KIRC" --download'
    )
    with pytest.raises(RadgetError, match=wanted):
        fetch("tcga-kirc", "*", tmp_path)
    assert not list(tmp_path.iterdir())


def test_files_or_download_need_a_name(site):
    for kw in ({"files": "*"}, {"download": True}):
        with pytest.raises(RadgetError, match="name a TCIA collection or analysis result"):
            source_api.tcia(verbose=False, **kw)


def test_ad_hoc_terms_need_acceptance(tmp_path, site):
    site.download_of(RADIOGENOMICS)["data_license"] = "CC BY-NC 4.0"
    with pytest.raises(LicenceNotAccepted, match=r"TCIA states licence CC BY-NC 4\.0"):
        fetch(RADIOGENOMICS, "*", tmp_path)
    assert not [c for c in site.fake.calls if c[0] in ("HEAD", "DOWNLOAD")] and not list(
        tmp_path.iterdir()
    )
    assert fetch(RADIOGENOMICS, "*", tmp_path, accept_licence=True)["verify"]["passed"]
    card = json.loads((tmp_path / ADHOC / "DATASET.json").read_text(encoding="utf-8"))
    confirmed = card["licence_confirmations"][f"{ADHOC} tcia_files:{RADIOGENOMICS}"]
    assert confirmed["terms"] == "TCIA states licence CC BY-NC 4.0"


# --- found by the whole-branch review ---------------------------------------------------------------------


def test_a_companion_source_without_a_manifest_is_named_and_the_run_does_not_pass(
    tmp_path, site, monkeypatch
):
    site.fake.text = {ACC.format("self"): GEO_SELF, ACC.format("gsm"): GEO_GSM}
    site.fake.files.update({MATRIX: b"matrix", RAW: b"raw tar"})
    config = config_with(tmp_path, GEO_COMPANION, companion(site.pin(site.url_of(RADIOGENOMICS))))
    site.add_file(
        RADIOGENOMICS, "NewTable.csv"
    )  # the page gained a file: its build stops, after GEO's was written
    with pytest.raises(RadgetError, match=r"NewTable\.csv"):
        manifest(config)
    said: list[str] = []
    monkeypatch.setattr(api_datasets, "log", said.append)
    got = download(config)
    assert list(got["companions"]["companions"]) == ["geo"] and got["companions"]["not_built"] == [
        "tcia_files"
    ]
    wanted = "lungfake: no tcia_files manifest, so its files are NOT fetched"
    again = "radget manifest lungfake --companions --no-images --force"
    assert [line for line in said if wanted in line and again in line]
    assert cli._status(got) == 1  # the run did not complete
    said.clear()
    with fake_index.fixed_provenance():
        checked = api.verify("lungfake", config=config, verbose=False)
    assert checked["not_built"] == ["tcia_files"] and [
        line for line in said if "no tcia_files manifest" in line
    ]
    assert checked["passed"] is False and cli._status(checked) == 1  # as the download did not
    (report,) = checked["reports"]
    assert (
        report["source"] == "geo" and report["passed"]
    )  # what was fetched is whole; the rest is missing
    card = json.loads(
        (tmp_path / "cohorts" / "lungfake" / "DATASET.json").read_text(encoding="utf-8")
    )
    assert card["last_verification"]["passed"] is False and card["last_verification"][
        "not_built"
    ] == ["tcia_files"]
    assert card["retrieved_utc"] is None


def test_every_set_of_terms_is_named_before_anything_is_fetched(tmp_path, site):
    site.download_of(RADIOGENOMICS)["data_license"] = "CC BY-NC 4.0"
    site.download_of(AML, 2)["data_license"] = "TCIA No Commercial Limited"
    config = config_with(
        tmp_path,
        companion(
            site.pin(site.url_of(RADIOGENOMICS)),
            licence="CC BY-NC 4.0",
            extra='confirm = "non-commercial use only"',
        ),
        companion(
            site.pin(site.url_of(AML, 2)),
            slug=AML,
            licence="TCIA No Commercial Limited",
            extra='confirm = "no commercial use, no redistribution"',
        ),
    )
    manifest(config)
    with pytest.raises(LicenceNotAccepted) as refused:
        download(config)
    for shown in (
        SUBJECT,
        "non-commercial use only",
        f"lungfake tcia_files:{AML}",
        "no commercial use, no redistribution",
    ):
        assert (
            shown in str(refused.value)
            and shown in f"{refused.value.subject} {refused.value.terms}"
        )
    assert not site.downloaded()
    download(config, accept_licence=True)
    card = json.loads(
        (tmp_path / "cohorts" / "lungfake" / "DATASET.json").read_text(encoding="utf-8")
    )
    assert {k: v["terms"] for k, v in card["licence_confirmations"].items()} == {
        SUBJECT: "non-commercial use only",
        f"lungfake tcia_files:{AML}": "no commercial use, no redistribution",
    }


def test_the_terms_of_images_and_companions_are_asked_together_before_the_images(tmp_path, site):
    site.download_of(RADIOGENOMICS)["data_license"] = "CC BY-NC 4.0"
    tables = registry_helpers.LUNGFAKE.replace(
        "shards = 2\n", 'shards = 2\nconfirm = "research use only"\n', 1
    ).replace(
        "[datasets.noncommercial]",
        companion(
            site.pin(site.url_of(RADIOGENOMICS)),
            licence="CC BY-NC 4.0",
            extra='confirm = "non-commercial use only"',
        )
        + "\n[datasets.noncommercial]",
    )
    config = registry_helpers.write(tmp_path / "d.toml", tmp_path / "cohorts", tables)
    manifest(config)
    with pytest.raises(
        LicenceNotAccepted
    ) as refused:  # before the images manifest is even looked for
        api.download("lungfake", companions=True, config=config, verbose=False)
    for shown in ("lungfake: research use only", f"{SUBJECT}: non-commercial use only"):
        assert shown in refused.value.terms
    assert licences.confirm_all("lungfake", [("lungfake", ""), (SUBJECT, "")], False) == []


def test_a_download_that_leaves_tcias_host_fails_that_file_and_is_not_retried(
    tmp_path, site, monkeypatch
):
    monkeypatch.setattr("time.sleep", lambda _: pytest.fail("a refused host must not be retried"))
    url = site.url_of(RADIOGENOMICS)
    config = config_with(tmp_path, companion(site.pin(url)))
    manifest(config)
    site.fake.off_host = {url}  # the file now redirects to another host
    (shard,) = download(config)["companions"]["companions"]["tcia_files"]
    assert (
        (shard["ok"], shard["failed"]) == (0, 1)
        and site.downloaded() == [url]
        and not stored(tmp_path)
    )


def test_a_file_tcia_does_not_serve_is_named_and_the_others_are_still_fetched(tmp_path, site):
    url = site.url_of(RADIOGENOMICS)
    dead = site.add_file(RADIOGENOMICS, "Dead.csv")
    site.fake.gone = {dead: 404}
    rows = source_api.tcia(RADIOGENOMICS, files="*", json=True, verbose=False)
    assert [(r["file"], r["status"], r["reason"]) for r in rows] == [
        ("FullDataforAnalysis071714.csv", "fetched", None),
        ("Dead.csv", "not fetched", "TCIA answers HTTP 404 for the file"),
    ]
    got = fetch(RADIOGENOMICS, "*", tmp_path)
    assert got["verify"]["passed"] and got["verify"]["reports"][0]["objects_expected"] == 1
    site.fake.gone = {dead: 403}
    refused = source_api.tcia(RADIOGENOMICS, files="*", json=True, verbose=False)
    assert refused[1]["reason"] == "TCIA refuses access to the file"
    pins = f'{site.pin(url)}, {{ name = "Dead.csv", bytes = 5, sha256 = "{"0" * 64}" }}'
    with pytest.raises(
        RadgetError, match=r"Dead\.csv is pinned but not among"
    ):  # a registered page still stops
        manifest(config_with(tmp_path, companion(pins)))


def test_a_listing_without_a_page_count_is_not_cut_short_silently(site):
    site.collections[:] = [{"id": k, "slug": f"made-up-{k}"} for k in range(250)]
    site.fake.headers = lambda url, params: {}
    with pytest.raises(SourceError, match="page count"):
        tcia_site.records("collections")
    site.collections[:] = site.collections[:40]
    assert len(tcia_site.records("collections")) == 40  # one page that is not full needs no count
