"""The term table, its synonyms and its lock (radget.discovery.vocabulary), against the made-up files in tests/fixtures/terms/."""

import csv
import json

import pytest

from radget import hashing
from radget.discovery import vocabulary
from radget.errors import RadgetError

HEADER = "\t".join(vocabulary.TABLE_COLUMNS)
SYNONYM_HEADER = "\t".join(vocabulary.SYNONYM_COLUMNS)


@pytest.fixture
def put(tmp_path, monkeypatch):
    """put(attr, text): writes text to a temporary file and puts it in force as vocabulary.TABLE, SYNONYMS or LOCK."""

    def put(attr: str, text: str):
        path = tmp_path / f"{attr.lower()}.txt"
        path.write_text(text, encoding="utf-8")
        monkeypatch.setattr(vocabulary, attr, path)
        for fn in (vocabulary.table, vocabulary.synonyms, vocabulary.lock):
            fn.cache_clear()
        return path

    yield put
    for fn in (vocabulary.table, vocabulary.synonyms, vocabulary.lock):
        fn.cache_clear()


PLAIN = {
    "source": "rtstruct",
    "term": "Thymus",
    "structure": "Thymus",
    "organ": "Thymus",
    "kind": "organ",
    "ncit": "CT001",
    "drafted_by": "ncit_exact",
    "accepted_by": "ncit_exact",
    "accepted_on": "2026-12-01",
}


def row(**cells):
    """One table line: the columns of a plain accepted organ, with the given cells replaced."""
    return "\t".join({**PLAIN, **cells}[c] for c in vocabulary.TABLE_COLUMNS) + "\n"


def test_table_reads_every_column_and_knows_accepted_rows(idc_terms):
    rows = vocabulary.table()
    assert len(rows) == 13 and all(isinstance(t, vocabulary.Term) for t in rows)
    by_key = {(t.source, t.term): t for t in rows}
    assert by_key["rtstruct", "Left lobe of liver"] == vocabulary.Term(
        source="rtstruct",
        term="Left lobe of liver",
        structure="Left lobe of liver",
        organ="Liver",
        kind="organ",
        ncit="CT003",
        drafted_by="ncit_exact",
        accepted_by="TEST",
        accepted_on="2026-12-02",
    )
    assert (
        by_key["rtstruct", "Thymus"].accepted and by_key["rtstruct", "Left lobe of liver"].accepted
    )
    parotid = by_key["rtstruct", "Lt Parotid"]
    assert (
        not parotid.accepted and parotid.structure == "Parotid gland" and parotid.accepted_on == ""
    )
    assert {t.source for t in rows} == {"seg_type", "seg_region", "rtstruct"}
    assert {t.kind for t in rows} == {"organ", "lesion", "point", "target", "phantom", ""}
    assert by_key["seg_type", "Mass"].organ == "" and by_key["seg_type", "Mass"].kind == "lesion"
    assert by_key["rtstruct", "1 - LIVER - 1"].structure == "Neoplasm"
    # a term nobody has mapped: unaccepted, every cell but its source and term empty
    cork = by_key["rtstruct", "cork_03"]
    assert not cork.accepted and cork == vocabulary.Term("rtstruct", "cork_03", *[""] * 7)


def test_the_table_is_read_once(idc_terms):
    assert vocabulary.table() is vocabulary.table()


def test_a_term_is_kept_verbatim_with_its_quotes_and_spaces(put):
    path = put("TABLE", "")
    with open(path, "w", newline="", encoding="utf-8") as fh:
        out = csv.writer(fh, delimiter="\t")
        out.writerow(vocabulary.TABLE_COLUMNS)
        out.writerow(
            [
                "rtstruct",
                ' "GTV" lung ',
                "Neoplasm",
                "Lung",
                "lesion",
                "",
                "by_hand",
                "TEST",
                "2026-12-02",
            ]
        )
    (only,) = vocabulary.table()
    assert only.term == ' "GTV" lung ' and only.organ == "Lung"


def test_synonyms_are_casefolded(idc_terms):
    syn = vocabulary.synonyms()
    assert syn["thymus gland"] == "Thymus" and syn["thymus"] == "Thymus"
    assert syn["parotid"] == "Parotid gland" and syn["liver"] == "Liver"
    assert "Thymus Gland" not in syn and all(k == k.casefold() for k in syn)


def test_a_synonym_naming_two_structures_is_refused(put):
    put("SYNONYMS", f"{SYNONYM_HEADER}\nLymph node\tLN\tncit:CT010\nLeft atrium\tLn\tradget\n")
    with pytest.raises(
        RadgetError, match=r"'ln'.*Left atrium.*Lymph node|'ln'.*Lymph node.*Left atrium"
    ):
        vocabulary.synonyms()


def test_a_synonym_repeated_for_one_structure_is_fine(put):
    put("SYNONYMS", f"{SYNONYM_HEADER}\nThymus\tThymus\tncit:CT001\nThymus\tTHYMUS\tradget\n")
    assert vocabulary.synonyms() == {"thymus": "Thymus"}


@pytest.mark.parametrize("origin", ["", "ncit:", "NCIt:CT001", "pubmed:123"])
def test_a_synonym_without_a_known_origin_is_refused(put, origin):
    put("SYNONYMS", f"{SYNONYM_HEADER}\nThymus\tThymus\t{origin}\n")
    with pytest.raises(RadgetError, match=r"line 2.*origin"):
        vocabulary.synonyms()


def test_unknown_kind_or_source_is_refused(put):
    put("TABLE", f"{HEADER}\n{row()}{row(term='Mass', kind='tumor')}")
    with pytest.raises(RadgetError, match=r"line 3.*kind 'tumor'"):
        vocabulary.table()
    put("TABLE", f"{HEADER}\n{row(source='dicom')}")
    with pytest.raises(RadgetError, match=r"line 2.*source 'dicom'"):
        vocabulary.table()


@pytest.mark.parametrize(
    ("bad", "complaint"),
    [
        (row(term=""), "term"),
        (row(structure=""), "accepted row's structure is empty"),
        (row(kind=""), "accepted row's kind is empty"),
        (row(accepted_by="", kind="tumor"), "kind 'tumor'"),
        ("rtstruct\tThymus\tThymus\n", "9 columns"),
        (row() + row(structure="Other"), "twice"),
    ],
)
def test_a_row_without_a_term_or_structure_or_with_the_wrong_width_or_twice_is_refused(
    put, bad, complaint
):
    put("TABLE", f"{HEADER}\n{bad}")
    with pytest.raises(RadgetError, match=complaint):
        vocabulary.table()


def test_a_row_nobody_accepted_may_leave_its_structure_organ_and_kind_empty(put):
    unmapped = {
        "structure": "",
        "organ": "",
        "kind": "",
        "ncit": "",
        "accepted_by": "",
        "accepted_on": "",
    }
    put(
        "TABLE",
        f"{HEADER}\n{row(term='cork_03', drafted_by='', **unmapped)}{row(term='Mass', **unmapped)}",
    )
    cork, mass = vocabulary.table()
    assert (cork.term, cork.structure, cork.kind, cork.accepted) == ("cork_03", "", "", False)
    assert (mass.drafted_by, mass.structure) == ("ncit_exact", "")  # how it was drafted is kept


@pytest.mark.parametrize("attr", ["TABLE", "SYNONYMS"])
def test_a_file_with_the_wrong_header_is_refused(put, attr):
    put(attr, "term\tstructure\n")
    with pytest.raises(RadgetError, match="columns"):
        (vocabulary.table if attr == "TABLE" else vocabulary.synonyms)()


@pytest.mark.parametrize(
    ("attr", "reader"), [("TABLE", "table"), ("SYNONYMS", "synonyms"), ("LOCK", "lock")]
)
def test_a_missing_file_is_named(tmp_path, monkeypatch, put, attr, reader):
    gone = tmp_path / "gone" / f"{attr}.txt"
    put(attr, "")
    monkeypatch.setattr(vocabulary, attr, gone)
    with pytest.raises(RadgetError, match=f"{gone.name}.*missing"):
        getattr(vocabulary, reader)()


def test_the_lock_records_what_the_table_was_built_from(idc_terms):
    lock = vocabulary.lock()
    assert lock["idc_index_data"] == "25.0.5" and lock["built"].endswith("Z")
    assert set(lock["idc_tables"]) == {"seg_index", "rtstruct_index", "contrast_index"}
    assert set(lock["ncit"]) == {"version", "file", "sha256", "bytes"}


@pytest.mark.parametrize(
    "text",
    [
        "not json",
        "[]",
        '{"idc_index_data": "25.0.5"}',
        '{"idc_index_data": "1", "idc_tables": {"a": {}}}',
    ],
)
def test_a_malformed_lock_is_refused(put, text):
    put("LOCK", text)
    with pytest.raises(RadgetError, match="lock"):
        vocabulary.lock()


def test_idc_tables_must_match_the_lock(put, tmp_path):
    built_from, other = tmp_path / "built_from.parquet", tmp_path / "other.parquet"
    built_from.write_bytes(b"the table as built")
    other.write_bytes(b"a table, changed")
    pin = {"sha256": hashing.sha256(built_from), "bytes": built_from.stat().st_size}
    put(
        "LOCK",
        json.dumps(
            {
                "idc_index_data": "25.0.5",
                "idc_tables": {"seg_index": pin, "rtstruct_index": pin},
                "ncit": {"version": "TEST-1", "file": "ncit_test.flat.txt", **pin},
                "built": "2026-12-01T00:00:00Z",
            }
        ),
    )
    vocabulary.check_idc_tables(
        {"seg_index": built_from, "rtstruct_index": None}
    )  # a table not given is skipped
    vocabulary.check_idc_tables({})
    with pytest.raises(
        RadgetError,
        match="IDC's rtstruct_index differs from the one radget's term table was built from",
    ):
        vocabulary.check_idc_tables({"seg_index": built_from, "rtstruct_index": other})
    same_size = tmp_path / "same_size.parquet"
    same_size.write_bytes(b"x" * built_from.stat().st_size)  # the size alone does not vouch for it
    with pytest.raises(RadgetError, match="IDC's seg_index differs"):
        vocabulary.check_idc_tables({"seg_index": same_size})
    with pytest.raises(RadgetError, match="contrast_index"):  # a table the lock knows nothing of
        vocabulary.check_idc_tables({"contrast_index": built_from})
