"""The ported PubMed half of radiology_dataset_db: query, records, matcher, citation filter, link check."""

import ast
import json
from pathlib import Path

import pandas as pd
import pytest

from radget.curation import pubmed
from radget.discovery import catalog
from radget.errors import RadgetError, SourceError
from tests.http_fakes import FakeHTTP

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "pubmed"
PUBMED_COLUMNS = [
    "paper_title",
    "paper_link",
    "paper_year",
    "paper_authors",
    "paper_journal",
    "mesh_terms",
    "pubmed_matches",
    "mesh_terms_in_pubmed_matches",
]


def test_every_term_the_catalog_matched_is_a_term_of_the_query():
    """The bundled catalog's pubmed_matches were computed with this query: each matched term is one of its terms."""
    blocks = [
        pubmed._split(b.strip()[1:-1], "OR")
        for b in pubmed._split(pubmed._positive(pubmed.QUERY), "AND")
    ]
    df = pd.read_csv(catalog.CATALOG, dtype=str, keep_default_na=False)
    for cell in df["pubmed_matches"]:
        matched = ast.literal_eval(cell)
        assert len(matched) == len(blocks) == 2
        for block, terms in zip(matched, blocks, strict=True):
            assert set(block) <= set(terms)


def test_records_reproduce_the_pubmed_columns_of_catalog_rows():
    """Recorded efetch XML of three catalog rows gives the cells radiology_dataset_db wrote for them."""
    df = pd.read_csv(catalog.CATALOG, dtype=str, keep_default_na=False).set_index("pmid")
    records = pubmed.records((FIXTURES / "efetch_catalog_rows.xml").read_text(encoding="utf-8"))
    assert len(records) == 3
    for r in records:
        row = df.loc[r["pmid"]]
        got = pubmed.catalog_row(r, int(row["paper_citation_count"]), pubmed.QUERY)
        assert {c: got[c] for c in PUBMED_COLUMNS} == {c: row[c] for c in PUBMED_COLUMNS}, r["pmid"]
    assert any(
        "<sub>1</sub>" in r["title"] for r in records
    )  # inline tags kept, as Biopython keeps them


MATHML = """<PubmedArticleSet><PubmedArticle><MedlineCitation><PMID>1</PMID><Article>
<ArticleTitle>A <mml:math xmlns:mml="http://www.w3.org/1998/Math/MathML" display="inline"><mml:msub><mml:mi \
mathvariant="bold">T</mml:mi><mml:mn>2</mml:mn></mml:msub></mml:math> map &amp; T<sub>1</sub> <i>maps</i> \
<b>x</b><u>y</u><sup>z</sup></ArticleTitle>
<Abstract><AbstractText>We measure <mml:math xmlns:mml="http://www.w3.org/1998/Math/MathML"><mml:mi>k</mml:mi>\
</mml:math> values &lt;5.</AbstractText></Abstract>
</Article></MedlineCitation></PubmedArticle></PubmedArticleSet>"""


def test_nested_markup_is_kept_as_biopython_keeps_it():
    """The expected strings are what Bio.Entrez.read (Biopython 1.87) gives for the same made-up record."""
    r = pubmed.records(MATHML)[0]
    assert r["title"] == (
        'A <math xmlns="http://www.w3.org/1998/Math/MathML"><msub><mi mathvariant="bold">T</mi><mn>2</mn></msub>'
        "</math> map & T<sub>1</sub> <i>maps</i> <b>x</b><u>y</u><sup>z</sup>"
    )
    assert (
        r["abstract"]
        == 'We measure <math xmlns="http://www.w3.org/1998/Math/MathML"><mi>k</mi></math> values <5.'
    )


def test_the_matcher_follows_the_query_fields():
    q = '(dataset[ti] OR "data sharing"[tiab] OR "Radiology"[MeSH]) AND (CT[tiab] OR MRI[ti]) NOT (mice[tiab])'
    assert pubmed.match_query(q, "A CT dataset", "", []) == [["dataset[ti]"], ["CT[tiab]"]]
    assert pubmed.match_query(q, "Datasets", "about data sharing; MRI", ["radiology"]) == [
        ['"data sharing"[tiab]', '"Radiology"[MeSH]'],
        [],
    ]
    assert pubmed.match_query(q, "mice", "CTA only", ["Radiology Information Systems"]) == [[], []]
    for bad in (
        "dataset[ti] AND CT[tiab]",
        "(data sharing[ti]) AND (CT[tiab])",
        "(dataset) AND (CT[tiab])",
        "(a[ti]",
    ):
        with pytest.raises(ValueError):
            pubmed.match_query(bad, "title")
    with pytest.raises(ValueError):
        pubmed.match_query(q)


def test_a_query_the_matcher_cannot_read_records_no_matches():
    record = pubmed.records((FIXTURES / "efetch.xml").read_text(encoding="utf-8"))[0]
    row = pubmed.catalog_row(record, None, "lung[tiab] AND dataset[ti]")
    assert (
        row["pubmed_matches"]
        == row["mesh_terms_in_pubmed_matches"]
        == row["paper_citation_count"]
        == ""
    )


@pytest.mark.parametrize(
    ("min_citations", "grace_years", "kept"),
    [(25, 1, ["old_cited", "recent", "unknown"]), (25, 0, ["old_cited", "unknown"]), (0, 0, None)],
)
def test_the_citation_filter(min_citations, grace_years, kept):
    found = {
        "old_cited": (30, 2020),
        "old_uncited": (3, 2020),
        "recent": (0, 2025),
        "unknown": (None, None),
    }
    pmids = [*found, "absent"]
    expected = pmids if kept is None else [*kept, "absent"]
    assert pubmed.keep_cited(pmids, found, min_citations, grace_years, 2026) == expected


def test_search_asks_esearch_as_radget_with_no_email(monkeypatch):
    fake = FakeHTTP().install(monkeypatch)
    monkeypatch.setattr("time.sleep", lambda _: None)
    monkeypatch.delenv(pubmed.KEY_VAR, raising=False)
    fake.get = lambda url, params, headers: json.loads(
        (FIXTURES / "esearch.json").read_text(encoding="utf-8")
    )
    count, ids = pubmed.search(mindate="2020")
    _, url, params, _ = fake.calls[0]
    assert url == f"{pubmed.EUTILS}/esearch.fcgi" and count == 5 and len(ids) == 5
    assert (
        params["db"] == "pubmed" and params["tool"] == "radget" and params["term"] == pubmed.QUERY
    )
    assert params["datetype"] == "pdat" and params["mindate"] == "2020" and params["maxdate"]
    assert "email" not in params and "api_key" not in params
    monkeypatch.setenv(pubmed.KEY_VAR, "made-up-key")
    assert pubmed.search(limit=2)[1] == ids[:2]
    assert fake.calls[1][2]["api_key"] == "made-up-key" and fake.calls[1][2]["retmax"] == "2"


def test_dates_go_in_pairs_and_must_be_read_by_pubmed():
    assert pubmed.date_range() == (None, None)
    assert pubmed.date_range(maxdate="2020/06") == ("1800", "2020/06")
    assert pubmed.date_range("2026/03/29")[1].count("/") == 2
    with pytest.raises(RadgetError, match="not a date PubMed reads"):
        pubmed.date_range("29-03-2026")


def test_more_than_ten_thousand_papers_need_dates_or_a_limit(monkeypatch):
    fake = FakeHTTP().install(monkeypatch)
    monkeypatch.setattr("time.sleep", lambda _: None)
    fake.get = lambda url, params, headers: {
        "esearchresult": {"count": "12000", "idlist": ["1"] * 10_000}
    }
    with pytest.raises(RadgetError, match=r"12000 papers match.*--mindate"):
        pubmed.search()
    assert len(pubmed.search(limit=10)[1]) == 10
    for limit in (
        0,
        -5,
    ):  # 0 would ask for 10,000 ids without the message; -5 would drop the last five
        with pytest.raises(RadgetError, match="limit must be 1 or more"):
            pubmed.search(limit=limit)
    fake.get = lambda url, params, headers: {"esearchresult": {"ERROR": "Invalid query"}}
    with pytest.raises(SourceError, match="Invalid query"):
        pubmed.search("(")


def test_requests_to_ncbi_are_spaced(monkeypatch):
    clock, waits = [100.0], []
    monkeypatch.setattr(pubmed.time, "monotonic", lambda: clock[0])
    monkeypatch.setattr(
        pubmed.time,
        "sleep",
        lambda s: (waits.append(round(s, 2)), clock.__setitem__(0, clock[0] + s)),
    )
    monkeypatch.setattr(pubmed, "_last", 0.0)
    monkeypatch.delenv(pubmed.KEY_VAR, raising=False)
    pubmed._pace()
    pubmed._pace()
    pubmed._pace()
    assert waits == [0.34, 0.34]
    monkeypatch.setenv(pubmed.KEY_VAR, "made-up-key")
    pubmed._pace()
    assert waits[-1] == 0.11


def test_icite_errors_stop_the_run(monkeypatch):
    fake = FakeHTTP().install(monkeypatch)

    def fail(url, params, headers):
        raise SourceError(f"{url}: HTTP 500", 500)

    fake.get = fail
    with pytest.raises(SourceError):
        pubmed.citations(["1"])
    fake.get = lambda url, params, headers: {"error": "x"}
    with pytest.raises(SourceError, match="without a data list"):
        pubmed.citations(["1"])
    fake.get = lambda url, params, headers: json.loads(
        (FIXTURES / "icite.json").read_text(encoding="utf-8")
    )
    found = pubmed.citations([str(i) for i in range(150)])
    assert len(fake.calls) == 4 and fake.calls[-1][2]["fl"] == "pmid,year,citation_count"
    assert len(fake.calls[-2][2]["pmids"].split(",")) == 100
    assert sorted(found.values()) == [(6, 2021), (33, 2021)]


def test_unreadable_xml_is_a_source_error():
    with pytest.raises(SourceError, match="cannot be read"):
        pubmed.records("<PubmedArticleSet><PubmedArticle>")


def test_link_works_with_head_then_get(monkeypatch):
    fake = FakeHTTP().install(monkeypatch)
    fake.statuses = {
        "https://a.example/ok": {"HEAD": 200, "GET": 200},
        "https://a.example/no-head": {"HEAD": 405, "GET": 200},
        "https://a.example/gone": {"HEAD": 404, "GET": 404},
    }
    assert pubmed.link_works("https://a.example/ok") is True
    assert pubmed.link_works("https://a.example/no-head") is True
    assert pubmed.link_works("https://a.example/gone") is False
    assert pubmed.link_works("https://a.example/no-answer") is False
    assert [c[2] for c in fake.calls if c[1].endswith("no-head")] == ["HEAD", "GET"]
