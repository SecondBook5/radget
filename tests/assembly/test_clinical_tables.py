"""What a cohort asks of its sources: only what it reads, and a refused access once."""

import dataclasses
from types import SimpleNamespace

import pytest

from radget import registry
from radget.assembly import clinical_tables, vocabulary
from radget.cohort import manifests
from radget.cohort.layout import paths_for
from radget.errors import AccessRefused
from radget.sources import idc
from radget.sources.common import manifest_row
from tests import fake_index
from tests.assembly import world


def test_a_refused_access_starts_no_further_shard(tmp_path, monkeypatch):
    asked = []

    class Refusing:
        release = "1"
        ledger_header = failed_header = ("object_id", "error")

        def failed_row(self, row, error):
            return row["object_id"], error

        def fetch(self, row, part):
            asked.append(row["object_id"])
            raise AccessRefused("refused (HTTP 401)")

    ids = [f"00000000-0000-4000-8000-{n:012d}" for n in range(4)]
    rows = [
        manifest_row(
            object_id=one,
            relpath=f"tables/{one}",
            stored_name=f"{one}.csv",
            group="tables",
            size=1,
            version="1",
            licence="CC0",
        )
        for one in ids
    ]
    folder = tmp_path / "manifest"
    manifests.build(folder, rows, shards=2, summary={"release": "1"}, columns=manifests.COLUMNS)
    source = SimpleNamespace(fetcher=lambda *_: Refusing())
    monkeypatch.setattr(clinical_tables, "source_module", lambda _: source)
    monkeypatch.setattr(clinical_tables, "WORKERS", 1)
    said = []
    clinical_tables._place(
        SimpleNamespace(dataset_id="fake"),
        "zenodo",
        folder,
        tmp_path / "area",
        set(ids),
        said.append,
    )
    assert len(asked) == 1
    assert said == ["fake: 0 clinical table(s) from zenodo"]


def test_a_page_that_no_map_reads_is_not_listed(tmp_path, monkeypatch):
    """A cohort of 47 datasets asked TCIA 92 times for files that it never reads."""
    listed = []
    monkeypatch.setattr(
        clinical_tables.pipeline,
        "build_companions",
        lambda ds, paths, **_: listed.append((ds.dataset_id, ds.companions[0].source)),
    )
    rules = vocabulary.load()
    for name in ("tcga_kich", "covid_19_ny_sbu", "nsclc_radiomics"):
        ds = registry.get(name)
        clinical_tables._build_companions(ds, paths_for(ds, root=tmp_path), rules, print)
    assert ("tcga_kich", "gdc") in listed  # it links the patients to their cases
    assert ("covid_19_ny_sbu", "tcia_files") not in listed
    assert ("nsclc_radiomics", "tcia_files") in listed


def test_the_rows_of_an_excerpt_are_those_of_the_index():
    pytest.importorskip("duckdb")
    with fake_index.installed(fake_index.FakeClient(world.index())) as client:
        ds = registry.get("c4kc_kits")
        accessions = sorted(set((client or idc.client()).index["collection_id"]))
        assert accessions
        for accession in accessions:
            one = dataclasses.replace(ds, accession=accession)
            part = idc.excerpt([one])
            assert idc.headers(one, part) == idc.headers(one)
            asked = idc.series_query(one)
            assert part.sql_query(asked).equals(idc.client().sql_query(asked))
