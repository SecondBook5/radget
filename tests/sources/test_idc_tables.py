"""IDC's annotation tables (seg_index, rtstruct_index, contrast_index) beside the main index.

BundledIndex is built for real, over the made-up index of tests/fake_index.py written to a parquet file
and a data folder in tmp_path; nothing is downloaded and nothing outside tmp_path is written.
"""

import types

import pandas as pd
import pyarrow.parquet as pq
import pytest

from radget import deps
from radget.errors import RadgetError, SourceError
from radget.fetching import http
from radget.sources import idc_tables
from tests import fake_index, http_fakes

pytestmark = pytest.mark.skipif(
    fake_index.duckdb is None, reason="duckdb (an idc-index dependency) is missing"
)


def annotated():
    """A CT with a hand-drawn SEG and an RTSTRUCT on it, and a CT that says it had contrast."""
    fx = fake_index.FakeIndex()
    ct = fx.add("tablefake", "CT", patient=1, age="012Y", sex="F")
    fx.add(
        "tablefake",
        "SEG",
        patient=1,
        segmented=ct,
        seg_types=["Thymus"],
        seg_regions=["Chest"],
        algorithm="MANUAL",
    )
    fx.add(
        "tablefake",
        "RTSTRUCT",
        patient=1,
        referenced=ct,
        roi_names=["Thymus", "Heart"],
        roi_algorithms=["MANUAL"],
    )
    fx.add("tablefake", "CT", patient=2, age="070Y", sex="M", contrast=["Iohexol"])
    return fx


@pytest.fixture
def bundled(tmp_path, monkeypatch):
    """A BundledIndex over annotated()'s index, with its data folder (where tables are cached) in tmp_path."""
    idc_index_data = pytest.importorskip("idc_index_data")
    platformdirs = pytest.importorskip("platformdirs")
    fx = annotated()
    fx.index().to_parquet(tmp_path / "idc_index.parquet")
    monkeypatch.setattr(
        idc_index_data, "IDC_INDEX_PARQUET_FILEPATH", tmp_path / "idc_index.parquet"
    )
    monkeypatch.setattr(platformdirs, "user_data_dir", lambda *a, **k: str(tmp_path / "data"))

    def no_idc_client(self):
        raise AssertionError("idc-index's IDCClient was built")

    monkeypatch.setattr(idc_tables.BundledIndex, "_full", no_idc_client)
    return idc_tables.BundledIndex(), fx, tmp_path


def table_of(fx, name):
    return fx.table(name)


def test_bundled_index_queries_a_fetched_table(bundled):
    c, fx, tmp_path = bundled
    path = tmp_path / "seg_index.parquet"
    pq.write_table(table_of(fx, "seg_index"), path)
    c.indices_overview["seg_index"] = {"installed": True, "url": None, "file_path": str(path)}

    c.fetch_index("seg_index")

    got = c.sql_query('select count(*) n from seg_index join "index" using (SeriesInstanceUID)')
    assert int(got["n"][0]) == 1
    assert "seg_index" not in vars(
        c
    )  # not read into pandas until it is used: radget find never uses it
    assert isinstance(c.seg_index, pd.DataFrame)  # build_manifest reads it
    assert vars(c)["seg_index"] is c.seg_index  # read once
    assert list(c.seg_index["segmented_SeriesInstanceUID"]) == [fx.rows[0]["SeriesInstanceUID"]]
    assert idc_tables.table_files(c, ("seg_index",)) == {"seg_index": path}


def test_bundled_index_downloads_a_missing_table_without_idc_client(bundled, monkeypatch):
    c, fx, tmp_path = bundled
    url = c.indices_overview["rtstruct_index"]["url"]
    assert (
        url
        == f"https://github.com/ImagingDataCommons/idc-index-data/releases/download/{c._version}/rtstruct_index.parquet"
    )
    assert c.indices_overview["rtstruct_index"]["installed"] is False
    source = tmp_path / "served.parquet"
    pq.write_table(table_of(fx, "rtstruct_index"), source)
    server = http_fakes.FakeHTTP().install(monkeypatch)
    server.files[url] = source.read_bytes()
    path = (
        tmp_path / "data" / "rtstruct_index.parquet"
    )  # where idc-index keeps the indices it downloads

    c.fetch_index("rtstruct_index")

    assert [call[:2] for call in server.calls] == [("DOWNLOAD", url)]
    assert path.is_file()
    assert not path.with_name(path.name + ".part").exists()
    assert c.indices_overview["rtstruct_index"]["installed"] is True
    assert idc_tables.table_files(c, ("rtstruct_index",)) == {"rtstruct_index": path}
    got = c.sql_query("select list_contains(ROINames, 'Thymus') as thymus from rtstruct_index")
    assert list(got["thymus"]) == [True]


@pytest.mark.parametrize("failure", ["not found", "cut off", "not a table", "other host"])
def test_a_failed_download_leaves_no_table_behind(bundled, monkeypatch, failure):
    c, fx, tmp_path = bundled
    url = c.indices_overview["contrast_index"]["url"]
    server = http_fakes.FakeHTTP().install(monkeypatch)
    if failure == "cut off":

        def drop(url, dest, **_):
            dest.write_bytes(b"PAR1 the first of the bytes")
            raise SourceError(f"{url}: cut off after 27 of 4096 bytes")

        monkeypatch.setattr(http, "download", drop)
    elif failure == "not a table":
        server.files[url] = b"<html>a page, not a table</html>"
    elif failure == "other host":
        url = c.indices_overview["contrast_index"]["url"] = (
            "https://elsewhere.example/contrast_index.parquet"
        )
        pq.write_table(
            table_of(fx, "contrast_index"), tmp_path / "served.parquet"
        )  # a good table, but not GitHub's
        server.files[url] = (tmp_path / "served.parquet").read_bytes()
    path = tmp_path / "data" / "contrast_index.parquet"

    with pytest.raises(RadgetError, match="run radget find once with network access") as e:
        c.fetch_index("contrast_index")

    assert "IDC's contrast_index" in str(e.value)
    assert not path.exists()
    assert not path.with_name(path.name + ".part").exists()
    assert c.indices_overview["contrast_index"]["installed"] is False
    assert c.indices_overview["contrast_index"]["file_path"] is None


def test_a_cached_table_is_not_downloaded_again(bundled, monkeypatch):
    c, fx, tmp_path = bundled
    server = http_fakes.FakeHTTP().install(monkeypatch)
    path = tmp_path / "data" / "contrast_index.parquet"
    path.parent.mkdir()
    pq.write_table(table_of(fx, "contrast_index"), path)
    c.indices_overview["contrast_index"].update(installed=True, file_path=str(path))

    c.fetch_index("contrast_index")
    c.fetch_index("contrast_index")

    assert server.calls == []
    got = c.sql_query(
        'select count(*) n from contrast_index join "index" using (SeriesInstanceUID)'
    )
    assert int(got["n"][0]) == 1


def test_a_table_that_is_not_one_of_the_three_is_idc_indexs(bundled, monkeypatch):
    c, _, _ = bundled
    asked = []
    monkeypatch.setattr(
        idc_tables.BundledIndex,
        "_full",
        lambda self: types.SimpleNamespace(fetch_index=asked.append),
    )

    c.fetch_index("clinical_index")

    assert asked == ["clinical_index"]


def test_the_fake_client_serves_all_three_tables():
    fx = annotated()
    c = fake_index.FakeClient(fx)

    for name in idc_tables.ANNOTATION_TABLES:
        c.fetch_index(name)

    got = c.sql_query(
        """select
             (select count(*) from seg_index join "index" using (SeriesInstanceUID)) seg,
             (select count(*) from rtstruct_index join "index" using (SeriesInstanceUID)) rtstruct,
             (select count(*) from contrast_index join "index" using (SeriesInstanceUID)) contrast,
             (select count(*) from rtstruct_index r
                join "index" i on i.SeriesInstanceUID = r.referenced_SeriesInstanceUID
               where list_contains(r.ROINames, 'Thymus') and i.PatientAge = '012Y') thymus_on_the_child"""
    )
    assert got.iloc[0].tolist() == [1, 1, 1, 1]
    assert idc_tables.table_files(c, idc_tables.ANNOTATION_TABLES) == dict.fromkeys(
        idc_tables.ANNOTATION_TABLES
    )
    assert c.fetched == list(idc_tables.ANNOTATION_TABLES)


def test_the_fake_client_types_the_columns_no_row_fills():
    fx = fake_index.FakeIndex()
    fx.add("tablefake", "CT")  # no age, no sex, no annotation of any kind
    c = fake_index.FakeClient(fx)
    for name in idc_tables.ANNOTATION_TABLES:
        c.fetch_index(name)

    got = c.sql_query(
        """select
             (select count(*) from rtstruct_index
               where list_contains(ROINames, 'Thymus') or list_has_any(ROIGenerationAlgorithms, ['MANUAL'])) rois,
             (select count(*) from seg_index where list_contains(SegmentedPropertyType_CodeMeanings, 'Liver')) seg"""
    )
    kinds = c.sql_query('select typeof(PatientAge) age, typeof(PatientSex) sex from "index"')

    assert got.iloc[0].tolist() == [0, 0]
    assert kinds.iloc[0].tolist() == ["VARCHAR", "VARCHAR"]  # as in IDC's index, whoever has an age


def test_setup_idc_reports_which_tables_are_cached(monkeypatch):
    overview = {
        "index": {"installed": True},
        "seg_index": {"installed": True},
        "rtstruct_index": {"installed": False},
        "contrast_index": {"installed": False},
    }
    c = types.SimpleNamespace(get_idc_version=lambda: "v25", indices_overview=overview)
    monkeypatch.setattr(idc_tables, "client", lambda: c)
    monkeypatch.setattr(deps.importlib.util, "find_spec", lambda name: object())

    assert deps.status("idc")["annotation_tables"] == {
        "seg_index": True,
        "rtstruct_index": False,
        "contrast_index": False,
    }
