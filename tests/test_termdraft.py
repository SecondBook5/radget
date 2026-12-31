"""radget terms draft: drafts for made-up IDC tables (tests/fake_index.py) from the recorded NCI Thesaurus excerpt."""

import codecs
import csv
import hashlib
import importlib.util
import json
import re
import sys
import tomllib
import zipfile
from pathlib import Path

import pytest

import radget
from radget import cli, provenance
from radget.curation import ncit, term_drafting, term_promotion
from radget.discovery import catalog, vocabulary, words
from radget.errors import RadgetError
from radget.sources import idc_tables
from tests import fake_index
from tests.fake_index import FakeClient, FakeIndex

EXCERPT = Path(__file__).resolve().parent / "fixtures" / "ncit" / "Thesaurus_excerpt.txt"
NCIT_URL = f"{ncit.BASE}/Thesaurus_26.11e.FLAT.zip"

pytestmark = pytest.mark.skipif(
    fake_index.duckdb is None, reason="duckdb (an idc-index dependency) is missing"
)


@pytest.fixture
def first_draft(tmp_path, monkeypatch):
    """No term table, synonyms or lock bundled yet, as before the first draft."""
    for attr in ("TABLE", "SYNONYMS", "LOCK"):
        monkeypatch.setattr(vocabulary, attr, tmp_path / "bundled" / getattr(vocabulary, attr).name)
    for read in (vocabulary.table, vocabulary.synonyms, vocabulary.lock):
        read.cache_clear()
    yield
    for read in (vocabulary.table, vocabulary.synonyms, vocabulary.lock):
        read.cache_clear()


@pytest.fixture
def thesaurus(monkeypatch):
    """ncit.fetch serving the recorded excerpt as release 26.11e; the versions asked for are listed."""
    asked = []

    def fetch(version, dest):
        asked.append(version)
        path = dest / "Thesaurus_26.11e.FLAT.zip"
        with zipfile.ZipFile(path, "w") as z:
            z.write(EXCERPT, "Thesaurus.txt")
        data = path.read_bytes()
        return {
            "version": "26.11e",
            "file": path.name,
            "url": NCIT_URL,
            "sha256": hashlib.sha256(data).hexdigest(),
            "bytes": len(data),
        }

    monkeypatch.setattr(ncit, "fetch", fetch)
    return asked


def tables(tmp_path, monkeypatch):
    """fake_tables, for draft, which needs RapidFuzz."""
    pytest.importorskip("rapidfuzz")
    return fake_tables(tmp_path, monkeypatch)


def fake_tables(tmp_path, monkeypatch):
    """IDC's tables holding the brief's five structure sets' names, two SEG terms and a phantom's material."""
    fx = FakeIndex()
    ct = fx.add("pedfake", "CT", patient=1)
    fx.add("pedfake", "RTSTRUCT", patient=1, referenced=ct, roi_names=["Thymus", "Lt Parotid"])
    fx.add("pedfake", "RTSTRUCT", patient=2, referenced=ct, roi_names=["Thymus"])
    fx.add("pedfake", "SEG", patient=1, segmented=ct, seg_types=["Mass"], seg_regions=["Liver"])
    trial = fx.add("trialfake", "CT", patient=1)
    fx.add(
        "trialfake",
        "RTSTRUCT",
        patient=1,
        referenced=trial,
        roi_names=["1 - LIVER - 1", "1 - LIVER - 1 - SEED POINT"],
    )
    fx.add("trialfake", "RTSTRUCT", patient=2, referenced=trial, roi_names=["Thymus"])
    fx.add("phantomfake", "RTSTRUCT", patient=1, roi_names=["cork_03"])
    files = {}
    for name in (
        idc_tables.ANNOTATION_TABLES
    ):  # the files a real client keeps, whose sha256 and size are recorded
        files[name] = tmp_path / f"{name}.parquet"
        files[name].write_bytes(name.encode())
    monkeypatch.setattr(idc_tables, "table_files", lambda c, names: {n: files[n] for n in names})
    return FakeClient(fx), files


def rows(path):
    with open(path, encoding="utf-8-sig", newline="") as fh:
        return list(csv.DictReader(fh, delimiter="\t"))


def by_term(path):
    return {(r["source"], r["term"]): r for r in rows(path)}


DRAFT_CELLS = ("structure", "organ", "kind", "ncit", "drafted_by", "score", "accept")
# What draft writes for tables(), the cells left empty left out, in its order: the review file's lines 2 to 10.
# test_draft_writes_every_unaccepted_term_with_how_it_was_drafted checks it; the promote tests start from it.
DRAFTED = {
    ("pattern", "site_numbered"): {
        "structure": "Neoplasm",
        "organ": "site",
        "kind": "lesion",
        "ncit": "C3262",
    },
    ("pattern", "seed_point"): {"structure": "Seed point", "organ": "site", "kind": "point"},
    ("seg_region", "Liver"): {
        "structure": "Liver",
        "organ": "Liver",
        "kind": "organ",
        "ncit": "C12392",
        "drafted_by": "ncit_exact",
        "accept": "auto",
    },
    ("rtstruct", "Lt Parotid"): {
        "structure": "Parotid",
        "organ": "Parotid",
        "kind": "organ",
        "ncit": "C12427",
        "drafted_by": "fuzzy",
        "score": "95.0",
    },
    ("rtstruct", "Thymus"): {
        "structure": "Thymus Gland",
        "organ": "Thymus Gland",
        "kind": "organ",
        "ncit": "C12433",
        "drafted_by": "ncit_exact",
        "accept": "auto",
    },
    ("rtstruct", "1 - LIVER - 1"): {
        "structure": "Neoplasm",
        "organ": "Liver",
        "kind": "lesion",
        "ncit": "C3262",
        "drafted_by": "pattern:site_numbered",
    },
    ("rtstruct", "1 - LIVER - 1 - SEED POINT"): {
        "structure": "Seed point",
        "organ": "Liver",
        "kind": "point",
        "drafted_by": "pattern:seed_point",
    },
    ("rtstruct", "cork_03"): {},
    ("seg_type", "Mass"): {
        "structure": "Mass",
        "ncit": "C34808|C43246",
        "drafted_by": "ncit_exact",
    },
}


def test_draft_writes_every_unaccepted_term_with_how_it_was_drafted(
    tmp_path, monkeypatch, thesaurus, first_draft
):
    client, files = tables(tmp_path, monkeypatch)
    review = tmp_path / "review" / "terms.tsv"

    with fake_index.installed(client):
        result = term_drafting.draft(review, log=lambda line: None)

    assert thesaurus == ["latest"]
    assert review.read_bytes().startswith(codecs.BOM_UTF8)  # spreadsheets read it as UTF-8
    written = rows(review)
    assert list(written[0]) == list(term_drafting.REVIEW_COLUMNS)
    # one row per pattern first, then the terms by kind (organ, lesion, point, none), organ and term
    assert [(r["source"], r["term"]) for r in written] == [
        ("pattern", "site_numbered"),
        ("pattern", "seed_point"),
        ("seg_region", "Liver"),
        ("rtstruct", "Lt Parotid"),
        ("rtstruct", "Thymus"),
        ("rtstruct", "1 - LIVER - 1"),
        ("rtstruct", "1 - LIVER - 1 - SEED POINT"),
        ("rtstruct", "cork_03"),
        ("seg_type", "Mass"),
    ]
    got = by_term(review)
    pick = ("structure", "organ", "kind", "ncit", "drafted_by", "score", "accept")
    # a pattern's row shows the structure and NCI Thesaurus code it gives every term it matches
    assert [got["pattern", "site_numbered"][k] for k in pick] == [
        "Neoplasm",
        "site",
        "lesion",
        "C3262",
        "",
        "",
        "",
    ]
    assert [got["pattern", "seed_point"][k] for k in pick] == [
        "Seed point",
        "site",
        "point",
        "",
        "",
        "",
        "",
    ]
    thymus = got["rtstruct", "Thymus"]
    assert [thymus[k] for k in pick] == [
        "Thymus Gland",
        "Thymus Gland",
        "organ",
        "C12433",
        "ncit_exact",
        "",
        "auto",
    ]
    assert (thymus["collections"], thymus["series"]) == (
        "pedfake, trialfake",
        "3",
    )  # most series first
    liver = got["seg_region", "Liver"]
    assert [liver[k] for k in pick] == [
        "Liver",
        "Liver",
        "organ",
        "C12392",
        "ncit_exact",
        "",
        "auto",
    ]
    parotid = got["rtstruct", "Lt Parotid"]
    assert [parotid[k] for k in pick] == [
        "Parotid",
        "Parotid",
        "organ",
        "C12427",
        "fuzzy",
        "95.0",
        "",
    ]
    lesion = got["rtstruct", "1 - LIVER - 1"]
    assert [lesion[k] for k in pick] == [
        "Neoplasm",
        "Liver",
        "lesion",
        "C3262",
        "pattern:site_numbered",
        "",
        "",
    ]
    assert (lesion["collections"], lesion["series"]) == ("trialfake", "1")
    seed = got["rtstruct", "1 - LIVER - 1 - SEED POINT"]
    assert [seed[k] for k in pick] == [
        "Seed point",
        "Liver",
        "point",
        "",
        "pattern:seed_point",
        "",
        "",
    ]
    # two concepts are named "Mass" alike (a finding, a conceptual entity): drafted, never accepted
    mass = got["seg_type", "Mass"]
    assert [mass[k] for k in pick] == ["Mass", "", "", "C34808|C43246", "ncit_exact", "", ""]
    cork = got["rtstruct", "cork_03"]
    assert [cork[k] for k in pick] == ["", "", "", "", "", "", ""]
    assert (cork["collections"], cork["series"]) == ("phantomfake", "1")
    drafted = [((r["source"], r["term"]), {k: r[k] for k in DRAFT_CELLS if r[k]}) for r in written]
    assert drafted == list(DRAFTED.items())  # the rows the promote tests start from

    record = json.loads(review.with_suffix(".json").read_text())
    assert record == result
    assert result["terms"] == 7 and result["already_accepted"] == 0
    assert result["drafted_by"] == {
        "ncit_exact": 3,
        "pattern:seed_point": 1,
        "pattern:site_numbered": 1,
        "fuzzy": 1,
        "none": 1,
    }
    assert result["kind"] == {"organ": 3, "lesion": 1, "point": 1, "none": 2}
    assert result["accepted_automatically"] == 2
    assert (
        result["idc_index_data"]
        == radget.provenance.package_versions(("idc-index-data",))["idc-index-data"]
    )
    assert result["idc_tables"] == {
        name: {
            "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
            "bytes": path.stat().st_size,
        }
        for name, path in files.items()
    }
    assert result["ncit"]["version"] == "26.11e" and result["ncit"]["url"] == NCIT_URL
    assert set(result["ncit"]) == {"version", "file", "url", "sha256", "bytes"}
    assert result["created_utc"].endswith("Z") and result["semantic"] is False


def test_terms_the_bundled_table_accepts_are_left_out(tmp_path, monkeypatch, thesaurus, idc_terms):
    client, _ = tables(tmp_path, monkeypatch)
    review = tmp_path / "terms.tsv"
    with fake_index.installed(client):
        result = term_drafting.draft(review, log=lambda line: None)
    got = by_term(review)
    assert sorted(t for s, t in got if s != "pattern") == [
        "Lt Parotid",
        "cork_03",
    ]  # the others are accepted
    assert (
        got["rtstruct", "Lt Parotid"]["drafted_by"] == "fuzzy"
    )  # in the table, but nobody accepted it
    assert result["already_accepted"] == 5 and result["terms"] == 2


def test_the_organ_of_a_part_is_drafted_for_the_reviewer(
    tmp_path, monkeypatch, thesaurus, first_draft
):
    pytest.importorskip("rapidfuzz")
    fx = FakeIndex()
    ct = fx.add("partfake", "CT")
    fx.add("partfake", "RTSTRUCT", referenced=ct, roi_names=["Left lobe of liver"])
    fx.add("partfake", "SEG", segmented=ct, seg_types=["Liver"], seg_regions=["LIVER, LEFT LOBE"])
    monkeypatch.setattr(idc_tables, "table_files", lambda c, names: dict.fromkeys(names, EXCERPT))
    review = tmp_path / "terms.tsv"
    with fake_index.installed(FakeClient(fx)):
        term_drafting.draft(review, log=lambda line: None)
    got = by_term(review)
    pick = ("structure", "organ", "kind", "ncit", "drafted_by", "accept")
    # a synonym of Left Lobe of the Liver (C32965), whose name holds the liver: exact, but a part
    region = got["seg_region", "LIVER, LEFT LOBE"]
    assert [region[k] for k in pick] == [
        "Left Lobe of the Liver",
        "Liver",
        "organ",
        "C32965",
        "ncit_exact",
        "",
    ]
    near = got["rtstruct", "Left lobe of liver"]
    assert [near[k] for k in pick] == [
        "Left Lobe of the Liver",
        "Liver",
        "organ",
        "C32965",
        "fuzzy",
        "",
    ]
    assert got["seg_type", "Liver"]["accept"] == "auto"  # an organ, not a part


def test_concepts_of_experimental_organisms_are_never_drafted(
    tmp_path, monkeypatch, thesaurus, first_draft
):
    pytest.importorskip("rapidfuzz")
    fx = FakeIndex()
    fx.add("mousefake", "RTSTRUCT", roi_names=["Thymus (MMHCC)", "Mouse Thymus"])
    monkeypatch.setattr(idc_tables, "table_files", lambda c, names: dict.fromkeys(names, EXCERPT))
    review = tmp_path / "terms.tsv"
    with fake_index.installed(FakeClient(fx)):
        term_drafting.draft(review, log=lambda line: None)
    got = by_term(review)
    assert got["rtstruct", "Thymus (MMHCC)"]["ncit"] != "C22553"  # the mouse thymus's own synonym
    assert got["rtstruct", "Mouse Thymus"]["ncit"] == "C12433"


def test_draft_never_overwrites_a_review_file(tmp_path, thesaurus, first_draft):
    review = tmp_path / "terms.tsv"
    review.write_text("mine\n")
    with pytest.raises(RadgetError, match="exists; radget does not overwrite it"):
        term_drafting.draft(review, log=lambda line: None)
    assert review.read_text() == "mine\n"
    review.unlink()
    review.with_suffix(".json").write_text("{}\n")
    with pytest.raises(RadgetError, match="exists; radget does not overwrite it"):
        term_drafting.draft(review, log=lambda line: None)
    assert not review.exists()
    with pytest.raises(RadgetError, match=r"name it <something>\.tsv"):
        term_drafting.draft(tmp_path / "terms.csv", log=lambda line: None)
    assert thesaurus == []


def test_semantic_needs_its_extra(tmp_path, monkeypatch, thesaurus, first_draft):
    pytest.importorskip("rapidfuzz")
    monkeypatch.setitem(sys.modules, "transformers", None)  # not installed
    review = tmp_path / "terms.tsv"
    with pytest.raises(RadgetError, match=r"pip install -e '\.\[semantic\]'"):
        term_drafting.draft(review, semantic=True, log=lambda line: None)
    assert not review.exists() and thesaurus == []


def test_draft_without_rapidfuzz_says_which_extra(tmp_path, monkeypatch, thesaurus, first_draft):
    monkeypatch.setitem(sys.modules, "rapidfuzz", None)  # not installed
    review = tmp_path / "terms.tsv"
    with pytest.raises(RadgetError, match=r"pip install -e '\.\[terms\]'"):
        term_drafting.draft(review, log=lambda line: None)
    assert not review.exists() and thesaurus == []


def test_semantic_drafts_what_nothing_else_matched_by_the_nearest_name(
    tmp_path, monkeypatch, thesaurus, first_draft
):
    client, _ = tables(tmp_path, monkeypatch)
    asked = []

    def embed(names):  # stands in for SapBERT: "cork_03" lies nearest to "neoplasm"
        import numpy as np

        asked.append(list(names))
        return np.array([[1.0, 0.0] if n in ("cork_03", "neoplasm") else [0.0, 1.0] for n in names])

    monkeypatch.setattr(term_drafting, "_embedder", lambda: embed)
    review = tmp_path / "terms.tsv"
    with fake_index.installed(client):
        result = term_drafting.draft(review, semantic=True, log=lambda line: None)
    assert asked[0] == ["cork_03"]  # only the term nothing else matched
    cork = by_term(review)["rtstruct", "cork_03"]
    pick = ("structure", "kind", "ncit", "drafted_by", "score", "accept")
    assert [cork[k] for k in pick] == ["Neoplasm", "lesion", "C3262", "sapbert", "1.0", ""]
    assert result["drafted_by"]["sapbert"] == 1 and result["semantic"] is True


def test_terms_draft_from_the_command_line(tmp_path, monkeypatch, thesaurus, first_draft):
    client, _ = tables(tmp_path, monkeypatch)
    review = tmp_path / "terms.tsv"
    out = tmp_path / "result.json"
    with fake_index.installed(client):
        assert (
            cli.main(["terms", "draft", str(review), "--ncit", "26.11e", "-o", str(out), "-q"]) == 0
        )
    assert thesaurus == ["26.11e"]
    assert json.loads(out.read_text())["review"] == str(review)
    assert radget.terms_draft is radget.api.terms_draft


# ----------------------------------------------------------------------------- radget terms promote


@pytest.fixture
def bundled(tmp_path, monkeypatch, first_draft):
    """No term table yet, and a copy of the patterns file in force, its patterns not yet accepted, as before the first
    promote: the folder that holds them."""
    folder = tmp_path / "bundled"
    folder.mkdir()
    copy = folder / term_drafting.PATTERNS.name
    text = term_drafting.PATTERNS.read_text(encoding="utf-8")
    copy.write_text(
        re.sub(r'(?m)^(accepted_(?:by|on)\s*=\s*)".*"', r'\1""', text), encoding="utf-8"
    )
    monkeypatch.setattr(term_drafting, "PATTERNS", copy)
    return folder


def snapshot(folder):
    return {p.name: p.read_bytes() for p in folder.iterdir()}


def review_of(folder, files, edits=None, keep=None):
    """The review file draft writes for tables() (DRAFTED; only the keep terms, if given) with the cells in edits
    changed, and its provenance record, in folder."""
    edits = edits or {}
    lines = [
        dict.fromkeys(term_drafting.REVIEW_COLUMNS, "")
        | {"source": key[0], "term": key[1]}
        | cells
        | edits.get(key, {})
        for key, cells in DRAFTED.items()
        if key[0] == "pattern" or keep is None or key in keep
    ]
    review = folder / "terms.tsv"
    catalog.write_rows(
        review, lines, term_drafting.REVIEW_COLUMNS, spreadsheet=True, delimiter="\t"
    )
    pins = {
        n: {"sha256": hashlib.sha256(f.read_bytes()).hexdigest(), "bytes": f.stat().st_size}
        for n, f in files.items()
    }
    (folder / "ncit").mkdir()
    fetched = ncit.fetch("26.11e", folder / "ncit")
    record = {
        "review": str(review),
        "idc_index_data": "25.0.5",
        "idc_tables": pins,
        "ncit": fetched,
    }
    provenance.write_json(review.with_suffix(".json"), record)
    return review


def promote(client, review, **kwargs):
    with fake_index.installed(client):
        return term_promotion.promote(review, log=lambda line: None, **kwargs)


def table_rows():
    return {(t.source, t.term): t for t in vocabulary.table()}


def test_promote_shows_what_it_would_accept_and_writes_nothing(
    tmp_path, monkeypatch, thesaurus, bundled
):
    client, files = fake_tables(tmp_path, monkeypatch)
    keep = [("rtstruct", "Lt Parotid"), ("rtstruct", "cork_03"), ("seg_type", "Mass")]
    edits = {keep[0]: {"accept": "yes"}, keep[1]: {"accept": "no"}}  # and Mass pending
    review = review_of(tmp_path, files, edits, keep)
    before = snapshot(bundled)

    result = promote(client, review)

    accepted = {
        "line": 4,
        "source": "rtstruct",
        "structure": "Parotid",
        "organ": "Parotid",
        "kind": "organ",
    }
    assert result["to_accept"] == [accepted | {"accept": "yes"}]
    assert (result["rows"], result["pending"], result["rejected"], result["problems"]) == (
        3,
        1,
        1,
        [],
    )
    assert result["patterns_accepted"] == [] and result["applied"] is False
    assert (
        result["synonyms"] == 5 and result["synonyms_left_out"] == []
    )  # C12427's names, each once in any case
    assert snapshot(bundled) == before and not vocabulary.TABLE.exists()


def test_a_term_a_spreadsheet_would_run_as_a_formula_is_text_in_the_review(
    tmp_path, monkeypatch, thesaurus, bundled
):
    client, files = fake_tables(tmp_path, monkeypatch)
    client._fx.add("pedfake", "RTSTRUCT", patient=3, roi_names=["=Lt Parotid", "-cork_03"])
    client.index = client._fx.index()
    key = ("rtstruct", "=Lt Parotid")
    monkeypatch.setitem(DRAFTED, key, DRAFTED["rtstruct", "Lt Parotid"])
    review = review_of(tmp_path, files, {key: {"accept": "yes"}}, [key])
    assert "\t'=Lt Parotid\t" in review.read_text()
    result = promote(client, review, reviewer="AJB", execute=True)
    assert result["problems"] == [] and table_rows()[key].accepted_by == "AJB"
    if importlib.util.find_spec("rapidfuzz"):
        drafted = tmp_path / "again.tsv"
        with fake_index.installed(client):
            term_drafting.draft(drafted, log=lambda line: None)
        assert "\t'-cork_03\t" in drafted.read_text() and ("rtstruct", "'-cork_03") in by_term(
            drafted
        )


def test_promote_execute_needs_a_reviewer_and_records_them(
    tmp_path, monkeypatch, thesaurus, bundled
):
    client, files = fake_tables(tmp_path, monkeypatch)
    review = review_of(
        tmp_path,
        files,
        {("rtstruct", "Lt Parotid"): {"accept": "yes"}, ("seg_type", "Mass"): {"accept": "no"}},
    )
    before = snapshot(bundled)
    for reviewer in (None, "", "ncit_exact"):  # even when every accepted row but one is automatic
        with pytest.raises(RadgetError, match="reviewer"):
            promote(client, review, reviewer=reviewer, execute=True)
    assert snapshot(bundled) == before

    result = promote(client, review, reviewer="AJB", execute=True)

    today = provenance.utc_date()
    got = table_rows()
    assert (
        result["applied"] is True and len(got) == 7
    )  # every term row of the review, no pattern row
    parotid = (
        "rtstruct",
        "Lt Parotid",
        "Parotid",
        "Parotid",
        "organ",
        "C12427",
        "fuzzy",
        "AJB",
        today,
    )
    assert got["rtstruct", "Lt Parotid"] == vocabulary.Term(*parotid)
    assert (got["rtstruct", "Thymus"].accepted_by, got["rtstruct", "Thymus"].accepted_on) == (
        "ncit_exact",
        today,
    )
    # rejected: not accepted, its mapping cleared, how it was drafted kept
    assert got["seg_type", "Mass"] == vocabulary.Term(
        "seg_type", "Mass", "", "", "", "", "ncit_exact", "", ""
    )
    # pending: not accepted, its drafted mapping kept
    lesion = (
        "rtstruct",
        "1 - LIVER - 1",
        "Neoplasm",
        "Liver",
        "lesion",
        "C3262",
        "pattern:site_numbered",
        "",
        "",
    )
    assert got["rtstruct", "1 - LIVER - 1"] == vocabulary.Term(*lesion)
    assert got["rtstruct", "cork_03"] == vocabulary.Term("rtstruct", "cork_03", *[""] * 7)
    synonyms = vocabulary.synonyms()
    assert synonyms["parotid gland"] == "Parotid" and synonyms["thymus"] == "Thymus Gland"
    assert "neoplasm" not in synonyms  # only the accepted rows' concepts name structures
    assert words.read(["parotid"]).clauses[0].terms == {
        ("rtstruct", "Lt Parotid")
    }  # radget find reads it


@pytest.mark.parametrize(
    ("edits", "problem"),
    [
        (
            {("rtstruct", "Lt Parotid"): {"kind": "tumor", "accept": "yes"}},
            "line 5: unknown kind 'tumor'",
        ),
        (
            {("rtstruct", "Lt Parotid"): {"organ": "Spleen", "accept": "yes"}},
            "line 5: the organ 'Spleen' is not the structure of an accepted organ row",
        ),
        (
            {("rtstruct", "Lt Parotid"): {"structure": "", "accept": "yes"}},
            "line 5: an accepted row needs a structure",
        ),
        ({("seg_type", "Mass"): {"accept": "yes"}}, "line 10: an accepted row needs a kind"),
        (
            {("seg_type", "Mass"): {"kind": "lesion", "accept": "yes"}},
            "line 10: an accepted row names one NCI Thesaurus code at most",
        ),
        (
            {("rtstruct", "Lt Parotid"): {"ncit": "C99999", "accept": "yes"}},
            "line 5: NCI Thesaurus 26.11e has no concept C99999",
        ),
        (
            {("rtstruct", "Lt Parotid"): {"accept": "maybe"}},
            "line 5: accept must be yes, no, auto or empty, not 'maybe'",
        ),
        (
            {("rtstruct", "Lt Parotid"): {"accept": "auto"}},
            "line 5: accept auto is for rows drafted by ncit_exact",
        ),
        (
            {("rtstruct", "Thymus"): {"term": "Thymvs"}},
            "line 6: IDC's tables hold no such rtstruct term",
        ),
        ({("rtstruct", "cork_03"): {"source": "dicom"}}, "line 9: unknown source 'dicom'"),
        (
            {("rtstruct", "cork_03"): {"term": "Thymus"}},
            "line 9: the same source and term as line 6",
        ),
        (
            {("pattern", "seed_point"): {"term": "seed_points"}},
            "line 3: no pattern named 'seed_points'",
        ),
        (
            {("pattern", "seed_point"): {"accept": "auto"}},
            "line 3: a pattern's accept must be yes, no or empty",
        ),
        (
            {
                ("pattern", "site_numbered"): {"accept": "yes"},
                ("rtstruct", "1 - LIVER - 1"): {"structure": "Tumor"},
            },
            "line 7: accepted with the pattern site_numbered, but its structure is not the pattern's",
        ),
    ],
)
def test_promote_refuses_any_bad_row_and_writes_nothing(
    tmp_path, monkeypatch, thesaurus, bundled, edits, problem
):
    client, files = fake_tables(tmp_path, monkeypatch)
    review = review_of(tmp_path, files, edits)
    before = snapshot(bundled)
    assert promote(client, review)["problems"][0].startswith(problem)  # the preview lists it
    with pytest.raises(RadgetError, match=re.escape(problem)):
        promote(client, review, reviewer="AJB", execute=True)
    assert snapshot(bundled) == before


def test_a_pattern_accepted_once_accepts_the_rows_it_drafted(
    tmp_path, monkeypatch, thesaurus, bundled
):
    client, files = fake_tables(tmp_path, monkeypatch)
    edits = {
        ("pattern", "site_numbered"): {"accept": "yes"},
        ("pattern", "seed_point"): {"accept": "yes"},
        ("rtstruct", "1 - LIVER - 1 - SEED POINT"): {"accept": "no"},  # but not this one
    }
    review = review_of(tmp_path, files, edits)
    before = term_drafting.PATTERNS.read_text(encoding="utf-8").splitlines()

    result = promote(client, review, reviewer="AJB", execute=True)

    today = provenance.utc_date()
    assert result["patterns_accepted"] == ["site_numbered", "seed_point"]
    accepted = {
        "line": 7,
        "source": "rtstruct",
        "structure": "Neoplasm",
        "organ": "Liver",
        "kind": "lesion",
    }
    assert accepted | {"accept": "pattern:site_numbered"} in result["to_accept"]
    got = table_rows()
    lesion = (
        "rtstruct",
        "1 - LIVER - 1",
        "Neoplasm",
        "Liver",
        "lesion",
        "C3262",
        "pattern:site_numbered",
    )
    assert got["rtstruct", "1 - LIVER - 1"] == vocabulary.Term(*lesion, "AJB", today)
    seed = ("rtstruct", "1 - LIVER - 1 - SEED POINT", "", "", "", "", "pattern:seed_point", "", "")
    assert got["rtstruct", "1 - LIVER - 1 - SEED POINT"] == vocabulary.Term(*seed)
    assert words.read(["liver tumour"]).clauses[0].terms == {("rtstruct", "1 - LIVER - 1")}
    # the patterns file: only the accepted patterns' accepted_by and accepted_on lines changed, comments kept
    after = term_drafting.PATTERNS.read_text(encoding="utf-8").splitlines()
    changed = [(old, new) for old, new in zip(before, after, strict=True) if old != new]
    assert (
        changed
        == [
            ('accepted_by = ""', 'accepted_by = "AJB"'),
            ('accepted_on = ""', f'accepted_on = "{today}"'),
        ]
        * 2
    )
    raw = tomllib.loads(term_drafting.PATTERNS.read_text(encoding="utf-8"))
    assert (
        raw["site_numbered"]["accepted_by"] == "AJB" and raw["seed_point"]["accepted_on"] == today
    )
    assert [p.name for p in term_drafting.patterns()] == ["site_numbered", "seed_point"]


def test_rows_accepted_before_stay_unless_the_review_has_them(
    tmp_path, monkeypatch, thesaurus, bundled
):
    client, files = fake_tables(tmp_path, monkeypatch)
    before = [
        ("rtstruct", "Thymus", "Thymus", "Thymus", "organ", "C12433", "hand", "OLD", "2026-01-01"),
        ("rtstruct", "GTV-1", "Gross tumor volume", "", "target", "", "hand", "OLD", "2026-01-01"),
        ("rtstruct", "Old name", "", "", "", "", "", "", ""),
    ]
    catalog.write_rows(
        vocabulary.TABLE,
        [dict(zip(vocabulary.TABLE_COLUMNS, r, strict=True)) for r in before],
        vocabulary.TABLE_COLUMNS,
        delimiter="\t",
    )
    synonyms = [("Gross tumor volume", "GTV", "radget"), ("Thymus", "Thymus", "ncit:C12433")]
    synonyms += [
        ("Thymus Gland", "THYMUS ORGAN", "radget")
    ]  # a reviewer's, which the NCI Thesaurus also has
    catalog.write_rows(
        vocabulary.SYNONYMS,
        [dict(zip(vocabulary.SYNONYM_COLUMNS, r, strict=True)) for r in synonyms],
        vocabulary.SYNONYM_COLUMNS,
        delimiter="\t",
    )
    review = review_of(tmp_path, files)

    result = promote(client, review, reviewer="AJB", execute=True)

    got = table_rows()
    assert result["kept"] == 2 and len(got) == 9
    assert got["rtstruct", "GTV-1"] == vocabulary.Term(
        *before[1]
    )  # not in the review: kept as it was
    assert got["rtstruct", "Old name"] == vocabulary.Term(*before[2])
    assert (got["rtstruct", "Thymus"].structure, got["rtstruct", "Thymus"].accepted_by) == (
        "Thymus Gland",
        "ncit_exact",
    )
    assert vocabulary.synonyms()["gtv"] == "Gross tumor volume"  # a reviewer's synonym stays
    assert vocabulary.synonyms()["thymus"] == "Thymus Gland"  # the NCI Thesaurus's are rebuilt
    written = rows(vocabulary.SYNONYMS)
    assert {"structure": "Thymus Gland", "synonym": "THYMUS ORGAN", "origin": "radget"} in written
    assert not [
        r for r in written if r["synonym"].casefold() == "thymus organ" and r["origin"] != "radget"
    ]


def test_problems_name_the_line_a_spreadsheet_shows(tmp_path, monkeypatch, thesaurus, bundled):
    client, files = fake_tables(tmp_path, monkeypatch)
    review = review_of(tmp_path, files, {("rtstruct", "Lt Parotid"): {"kind": "tumor"}})
    text = review.read_text(encoding="utf-8-sig").splitlines(keepends=True)
    review.write_text("".join([*text[:3], "\n", *text[3:]]), encoding="utf-8-sig")  # a blank line 4
    kinds = ", ".join(vocabulary.KINDS)
    assert promote(client, review)["problems"] == [f"line 6: unknown kind 'tumor' (one of {kinds})"]


def test_an_ambiguous_synonym_is_left_out(tmp_path, monkeypatch, thesaurus, bundled):
    client, files = fake_tables(tmp_path, monkeypatch)
    # the liver (C12392) and a flavour (C73399) are both named LIVER
    flavour = {
        "structure": "Liver Flavor",
        "organ": "",
        "kind": "other",
        "ncit": "C73399",
        "accept": "yes",
    }
    review = review_of(tmp_path, files, {("rtstruct", "cork_03"): flavour})

    result = promote(client, review, reviewer="AJB", execute=True)

    assert result["synonyms_left_out"] == [
        {"synonym": "liver", "structures": ["Liver", "Liver Flavor"], "kept": ""}
    ]
    written = rows(vocabulary.SYNONYMS)
    assert not [r for r in written if r["synonym"].casefold() == "liver"]
    assert {
        "structure": "Liver",
        "synonym": "Hepatic Organ System",
        "origin": "ncit:C12392",
    } in written
    assert vocabulary.synonyms()["liver flavor"] == "Liver Flavor"


def test_a_reviewers_synonym_wins_over_the_nci_thesaurus_and_survives(
    tmp_path, monkeypatch, thesaurus, bundled
):
    client, files = fake_tables(tmp_path, monkeypatch)
    # a person's synonym for "Thymus gland", as they spell it; the NCI Thesaurus gives it to Thymus Gland too
    mine = {"structure": "Thymus gland", "synonym": "thymus organ", "origin": "radget"}
    catalog.write_rows(vocabulary.SYNONYMS, [mine], vocabulary.SYNONYM_COLUMNS, delimiter="\t")
    review = review_of(tmp_path, files)
    for _ in range(2):  # the second promote reads the synonyms the first one wrote
        result = promote(client, review, reviewer="AJB", execute=True)
        written = rows(vocabulary.SYNONYMS)
        assert mine in written and [
            r for r in written if r["synonym"].casefold() == "thymus organ"
        ] == [mine]
        left_out = {
            "synonym": "thymus organ",
            "structures": ["Thymus Gland", "Thymus gland"],
            "kept": "Thymus gland",
        }
        assert result["synonyms_left_out"] == [left_out] and result["problems"] == []
    assert (
        vocabulary.synonyms()["thymus"] == "Thymus Gland"
    )  # the concept's other names still name its structure


@pytest.mark.parametrize(
    ("synonyms", "problem"),
    [
        (
            [("Gross tumor volume", "GTV", "radget"), ("Gross Tumor Volume", "gtv", "radget")],
            "idc_term_synonyms.tsv line 3: the synonym 'gtv' names two structures, 'Gross tumor volume' (line 2) "
            "and 'Gross Tumor Volume'",
        ),
        (
            [("Gross tumor volume", "GTV", "radgte")],
            "idc_term_synonyms.tsv line 2: the origin 'radgte' is neither",
        ),
        (
            [("", "GTV", "radget")],
            "idc_term_synonyms.tsv line 2: the structure and the synonym must not be empty",
        ),
    ],
)
def test_a_bad_reviewers_synonym_is_refused(
    tmp_path, monkeypatch, thesaurus, bundled, synonyms, problem
):
    client, files = fake_tables(tmp_path, monkeypatch)
    lines = [dict(zip(vocabulary.SYNONYM_COLUMNS, r, strict=True)) for r in synonyms]
    catalog.write_rows(vocabulary.SYNONYMS, lines, vocabulary.SYNONYM_COLUMNS, delimiter="\t")
    review = review_of(tmp_path, files)
    before = snapshot(bundled)
    assert [
        p for p in promote(client, review)["problems"] if p.startswith(problem)
    ]  # the preview lists it
    with pytest.raises(RadgetError, match=re.escape(problem)):
        promote(client, review, reviewer="AJB", execute=True)
    assert snapshot(bundled) == before


def test_the_lock_records_what_the_table_was_built_from(tmp_path, monkeypatch, thesaurus, bundled):
    client, files = tables(tmp_path, monkeypatch)
    review = tmp_path / "terms.tsv"
    with fake_index.installed(client):
        drafted = term_drafting.draft(review, log=lambda line: None)
        term_promotion.promote(review, reviewer="AJB", execute=True, log=lambda line: None)
        again = term_drafting.draft(tmp_path / "again.tsv", log=lambda line: None)

    lock = vocabulary.lock()
    assert lock["idc_index_data"] == "25.0.5"
    assert lock["idc_tables"] == {
        name: {
            "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
            "bytes": path.stat().st_size,
        }
        for name, path in files.items()
    }
    assert lock["ncit"] == {k: drafted["ncit"][k] for k in ("version", "file", "sha256", "bytes")}
    assert lock["ncit"]["version"] == "26.11e" and lock["built"].endswith("Z")
    assert sorted(t.term for t in vocabulary.table() if t.accepted) == [
        "Liver",
        "Thymus",
    ]  # the automatic ones
    assert again["already_accepted"] == 2  # the next draft leaves them out


def test_a_review_drafted_from_other_tables_or_another_thesaurus_file_is_refused(
    tmp_path, monkeypatch, thesaurus, bundled
):
    client, files = fake_tables(tmp_path, monkeypatch)
    review = review_of(tmp_path, files)
    record = review.with_suffix(".json")
    data = json.loads(record.read_text())
    record.write_text(json.dumps(data | {"ncit": data["ncit"] | {"sha256": "0" * 64}}))
    with pytest.raises(
        RadgetError,
        match=r"NCI Thesaurus 26\.11e file differs from the one terms\.tsv was drafted from",
    ):
        promote(client, review)
    record.write_text(json.dumps(data))
    files["seg_index"].write_bytes(
        b"another release"
    )  # IDC's table on this machine is not the one drafted from
    before = snapshot(bundled)
    for execute in (False, True):
        with pytest.raises(
            RadgetError, match=r"drafted against other IDC tables.*run radget terms draft again"
        ):
            promote(client, review, reviewer="AJB", execute=execute)
    assert snapshot(bundled) == before
    record.unlink()
    with pytest.raises(RadgetError, match="no provenance record"):
        promote(client, review)


def test_an_installed_copy_refuses_to_write_the_term_table(
    tmp_path, monkeypatch, thesaurus, bundled
):
    client, files = fake_tables(tmp_path, monkeypatch)
    review = review_of(tmp_path, files)
    monkeypatch.setattr(catalog, "DATA", tmp_path / "site-packages" / "radget" / "data")
    before = snapshot(bundled)
    with pytest.raises(
        RadgetError, match=r"radget terms promote --execute .* this copy of radget is installed"
    ):
        promote(client, review, reviewer="AJB", execute=True)
    assert snapshot(bundled) == before
    assert promote(client, review)["problems"] == []  # the preview still works


def test_terms_promote_from_the_command_line(tmp_path, monkeypatch, thesaurus, bundled):
    client, files = fake_tables(tmp_path, monkeypatch)
    review = review_of(tmp_path, files)
    out = tmp_path / "result.json"
    with fake_index.installed(client):
        assert cli.main(["terms", "promote", str(review), "-o", str(out), "-q"]) == 0
        assert json.loads(out.read_text())["applied"] is False and not vocabulary.TABLE.exists()
        assert (
            cli.main(
                [
                    "terms",
                    "promote",
                    str(review),
                    "--reviewer",
                    "AJB",
                    "--execute",
                    "-o",
                    str(out),
                    "-q",
                ]
            )
            == 0
        )
    assert json.loads(out.read_text())["applied"] is True and vocabulary.TABLE.exists()
    assert radget.terms_promote is radget.api.terms_promote
