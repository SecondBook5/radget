"""A mistyped option is refused with one line, and a space after a comma changes nothing."""

import hashlib

import pytest

from radget.api import sources as source_api
from radget.errors import ConfigError, RadgetError, SourceError
from radget.fetching import http
from radget.sources import midrc
from tests.http_fakes import FakeHTTP
from tests.sources.test_tcia_files import RADIOGENOMICS, site  # noqa: F401 - a fixture
from tests.sources.test_zenodo import serve, tiny_record


@pytest.fixture
def gdc(monkeypatch, tmp_path):
    """A made-up GDC project with two data types."""
    monkeypatch.setenv("RADGET_ROOT", str(tmp_path / "cohorts"))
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
        if "facets" in payload:
            buckets = [{"key": kind, "doc_count": 1} for kind in hits]
            return {"data": {"aggregations": {"data_type": {"buckets": buckets}}}}
        wanted = {
            c["content"]["field"]: c["content"]["value"] for c in payload["filters"]["content"]
        }
        found = (
            [hits[t] for t in wanted["data_type"] if t in hits]
            if wanted["access"] == ["open"]
            else []
        )
        return {"data": {"hits": found, "pagination": {"total": len(found)}}}

    fake.post = post
    return fake


def test_a_space_after_a_comma_keeps_the_second_data_type(gdc):
    types = "Clinical Supplement, Masked Somatic Mutation"
    got = source_api.gdc("TCGA-X", download=True, data_types=types, verbose=False)
    assert got["download"]["companions"]["gdc"][0]["ok"] == 2


def test_a_data_type_the_project_does_not_have_is_named(gdc):
    types = "Clinical Supplement,Masked Somatic Mutaton"
    with pytest.raises(RadgetError, match="Masked Somatic Mutaton"):
        source_api.gdc("TCGA-X", download=True, data_types=types, verbose=False)


def test_a_file_pattern_that_matches_nothing_is_named_for_zenodo(monkeypatch, tmp_path):
    rec, served = tiny_record()
    serve(FakeHTTP().install(monkeypatch), {"900001": rec}).files.update(served)
    with pytest.raises(RadgetError, match=r"scans\.zpi"):
        source_api.zenodo(
            "900001", download=True, files="README.md,scans.zpi", root=tmp_path, verbose=False
        )
    assert not list(tmp_path.rglob("summary.json"))


def test_a_file_pattern_that_matches_nothing_is_named_for_tcia(site, tmp_path):  # noqa: F811
    with pytest.raises(RadgetError, match=r"\*\.cvs"):
        source_api.tcia(
            RADIOGENOMICS, download=True, files=["*.csv", "*.cvs"], root=tmp_path, verbose=False
        )


def test_a_sha256_may_be_in_capitals_and_must_be_a_sha256(tmp_path):
    payload = tmp_path / "toy.bin"
    payload.write_bytes(b"hello")
    how = {
        "download": True,
        "size": 5,
        "file_name": "toy.bin",
        "root": tmp_path / "cohorts",
        "verbose": False,
    }
    with pytest.raises(RadgetError, match="64 hexadecimal"):
        source_api.direct(payload.as_uri(), sha256="abc123", **how)
    assert not (tmp_path / "cohorts").exists()
    digest = hashlib.sha256(b"hello").hexdigest().upper()
    assert source_api.direct(payload.as_uri(), sha256=digest, **how)["verify"]["passed"]


@pytest.mark.parametrize("pattern", [r"LUNG-\d+", r"(LUNG)-(\d+)", r"LUNG-("])
def test_a_link_pattern_needs_one_group(pattern, tmp_path, monkeypatch):
    fake = FakeHTTP().install(monkeypatch)
    with pytest.raises(RadgetError, match="--link-pattern"):
        source_api.geo("GSE1", download=True, link_pattern=pattern, root=tmp_path, verbose=False)
    assert fake.calls == []


@pytest.mark.parametrize("url", ["www.example.org/data.zip", "data.zip"])
def test_an_address_without_a_scheme_is_one_line(url):
    with pytest.raises(ConfigError, match="https://"):
        http.get_text(url, retries=1)


def test_a_web_page_where_json_was_expected_is_one_line(tmp_path):
    page = tmp_path / "maintenance.html"
    page.write_text("<html>Down for maintenance</html>")
    with pytest.raises(SourceError, match="not JSON"):
        http.get_json_headers(page.as_uri(), retries=1)


def test_a_selection_file_that_is_not_text_is_one_line(tmp_path):
    workbook = tmp_path / "picked.xlsx"
    workbook.write_bytes(b"PK\x03\x04\xff\xfe\x00\x9c")
    with pytest.raises(ConfigError, match="CSV"):
        midrc.read_selection(workbook)
