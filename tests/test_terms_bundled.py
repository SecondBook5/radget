"""The term table radget ships (src/radget/data/idc_terms*): its lock, its reach, and two searches of the real index.

The two searches run against IDC's real annotation tables only with IDC_REAL_INDEX=1 (idc-index installed; its
tables, about 8 MB, are downloaded on the first run). Their counts are those of IDC v25 (idc-index-data 25.0.5).
"""

import os
import re

import idc_index_data
import pytest

from radget import api
from radget.discovery import vocabulary, words
from radget.errors import RadgetError
from radget.sources import idc_tables

real_index = pytest.mark.skipif(
    os.environ.get("IDC_REAL_INDEX") != "1", reason="set IDC_REAL_INDEX=1 with idc-index installed"
)
IDENTIFIER = re.compile(
    r"\d{8,}|FAKE-"
)  # the shapes the repo guards take for identifiers, and the tests' fakes


def test_the_lock_names_the_pinned_idc_release():
    assert vocabulary.lock()["idc_index_data"] == idc_index_data.__version__ == "25.0.5"


def _reached(clause: words.Clause) -> set[tuple[str, str]]:
    reached = set(clause.terms)
    if clause.seg_pairs:
        types, regions = clause.seg_pairs
        reached |= {("seg_type", t) for t in types} | {("seg_region", r) for r in regions}
    return reached


def test_every_term_reached_by_plain_words_was_accepted():
    accepted = {(t.source, t.term) for t in vocabulary.table() if t.accepted}
    reached: set[tuple[str, str]] = set()
    for synonym in vocabulary.synonyms():
        for typed in (
            [synonym],
            [synonym, "tumour"],
        ):  # the structure, and its lesions when it is an organ
            try:
                query = words.read(typed)
            except RadgetError:  # a word it refuses reaches nothing
                continue
            for clause in query.clauses:
                reached |= _reached(clause)
    assert reached and reached <= accepted, sorted(reached - accepted)[:10]


def test_no_identifiers_in_the_term_table():
    found = [t.term for t in vocabulary.table() if IDENTIFIER.search(t.term)]
    found += [s for s in vocabulary.synonyms() if IDENTIFIER.search(s)]
    assert not found, found[:10]


def test_every_meaning_of_a_word_with_several_is_answered_by_its_words():
    """Each meaning's words read on the bundled table, so the question never leads back to itself."""
    for phrase, (kind, meanings) in words._words().lookup.items():
        if kind != "ambiguous":
            continue
        assert len(meanings) == 1 or any(said for _, said in meanings), (
            phrase
        )  # one meaning may say "not here"
        for meaning, said in meanings:
            if said:
                assert words.read([said]).clauses, (
                    phrase,
                    meaning,
                    said,
                )  # raises if it cannot read them


def test_renal_reads_as_the_kidney():
    (alone,) = words.read(["renal"]).clauses
    assert alone.label == "structure kidney"
    (lesions,) = words.read(["renal tumour"]).clauses
    assert lesions.label == "structure lesion in kidney" and lesions.seg_pairs is not None


def _reachable_synonyms() -> dict[str, str]:
    """The synonyms find reads, as words.read does: those of accepted organ and lesion structures."""
    rows = [t for t in vocabulary.table() if t.accepted]
    reachable = {t.structure for t in rows if t.kind in ("organ", "lesion")}
    return {synonym: s for synonym, s in vocabulary.synonyms().items() if s in reachable}


def test_a_misspelt_word_with_several_meanings_asks_its_question():
    # The NCI Thesaurus names the neck "Cervical"; a near miss of "cervical" must not read as the neck.
    for typed, near in (("cervicle cancer", "cervicle"), ("cervial cancer", "cervial")):
        with pytest.raises(RadgetError) as err:
            words.read([typed])
        message = str(err.value)
        assert message.startswith(f"{near} → cervical (near miss): 'cervical' can mean cervix"), (
            message
        )


def test_arms_asks_whether_the_arm_or_alveolar_rhabdomyosarcoma_is_meant():
    for typed in ("arms", "tumours in the arms"):
        with pytest.raises(
            RadgetError, match=r"""'arms' can mean arm \("arm"\) or alveolar rhabdomyosarcoma"""
        ):
            words.read([typed])
    assert [c.label for c in words.read(["arm"]).clauses] == ["structure arm"]


def test_no_plural_of_a_synonym_names_another_structure_unless_it_is_asked_about():
    known = _reachable_synonyms()
    asked = {phrase for phrase, (kind, _) in words._words().lookup.items() if kind == "ambiguous"}
    clashes = [
        (synonym, singular, known[synonym], known[singular])
        for synonym in known
        for singular in words._forms(synonym)[1:]
        if singular in known and known[singular] != known[synonym] and synonym not in asked
    ]
    assert not clashes, clashes


def test_a_misspelt_lesion_word_reads_as_the_lesion_word():
    q = words.read(
        ["liver tumoru"]
    )  # not the near miss of a synonym of Neoplasm, a structure of its own
    assert [c.label for c in q.clauses] == ["structure lesion in liver"]
    assert (
        q.clauses == words.read(["liver tumour"]).clauses
        and "tumoru → tumor (near miss)" in q.understood
    )


def test_pet_is_the_modality_wherever_it_stands_and_pets_is_not():
    for typed in ("PET lung tumour", "lung tumour PET", "pet lung tumour"):
        q = words.read([typed])
        assert q.modality == "PET" and q.understood == (
            "image modality PET",
            "structure lesion in lung",
        ), typed
        assert q.clauses == words.read(["lung tumour"]).clauses
    with pytest.raises(RadgetError, match="does not know 'pets'"):
        words.read(["pets lung"])
    with pytest.raises(
        RadgetError, match=r"'pet' .* and 'ct' .*, but a search takes one image modality"
    ):
        words.read(["pet ct lung tumour"])


def test_renal_phrases_that_are_not_the_kidney_say_where_idc_records_them():
    for typed, said in (
        ("renal vein", 'IDC records renal vein under the veins: try "vein tumour"'),
        ("renal vein thrombus", 'IDC records renal vein under the veins: try "vein tumour"'),
        ("renal pelvis", "radget's reviewed table has no structure for renal pelvis"),
    ):
        with pytest.raises(
            RadgetError
        ) as err:  # not read as the kidney and the vein, or the kidney and the pelvis
            words.read([typed])
        assert said in str(err.value), typed


def test_the_histology_and_lesion_words_hide_no_structure():
    known = vocabulary.synonyms()
    histology = [
        phrase for phrase, (kind, _) in words._words().lookup.items() if kind == "histology"
    ]
    assert {"carcinoma", "sarcomas", "lymphoma"} <= set(histology)
    for word in histology:
        assert not [form for form in words._forms(word) if form in known], word
    for word, structure in (
        ("nodule", "nodule"),
        ("nodules", "nodule"),
        ("mass", "mass"),
        ("masses", "mass"),
    ):
        (clause,) = words.read([word]).clauses
        assert clause.label == f"structure {structure}", word
    q = words.read(["alveolar rhabdomyosarcoma"])  # a structure of the table, not a histology word
    assert [c.label for c in q.clauses] == ["structure alveolar rhabdomyosarcoma"] and q.notes == ()


@real_index
def test_real_index_finds_pediatric_thymus():
    rows = api.find("pediatric CT thymus", json=True, verbose=False)
    ours = [r for r in rows if r["collection_id"] == "pediatric_ct_seg"]
    assert len({r["method"] for r in ours}) == len(ours) > 0  # one row per method
    assert sum(r["patients"] for r in ours) == 356
    assert sum(r["age_unknown"] for r in ours) == 2  # an age of zero is unknown
    every_age = api.find("CT thymus", json=True, verbose=False)
    assert sum(r["patients"] for r in every_age if r["collection_id"] == "pediatric_ct_seg") == 358


@real_index
def test_real_index_finds_manual_liver_lesions():
    rows = api.find(["liver", "tumour"], modality="CT", method="manual", json=True, verbose=False)
    crlm = [r for r in rows if r["collection_id"] == "colorectal_liver_metastases"]
    assert [r["patients"] for r in crlm] == [197]


@real_index
def test_real_index_reads_collections_as_idc_names_them():
    rows = api.find(
        "thymus", collection="Pediatric-CT-SEG", json=True, verbose=False
    )  # TCIA's spelling
    assert {r["collection_id"] for r in rows} == {"pediatric_ct_seg"} and sum(
        r["patients"] for r in rows
    ) == 358
    with pytest.raises(
        RadgetError,
        match="'thymus' is a word radget find reads: give the words before --collection",
    ):
        api.find(collection=["pediatric_ct_seg", "thymus"], json=True, verbose=False)


@real_index
def test_real_index_holds_every_value_read_as_no_contrast():
    from radget.discovery.annotation_sql import CONTRAST_FIELDS, NO_CONTRAST
    from radget.discovery.annotation_sql import contrasted_series_sql as _contrasted

    c = idc_tables.client()
    c.fetch_index("contrast_index")
    said = "upper(regexp_replace(trim(v), '\\s+', ' ', 'g'))"
    each = [
        f"SELECT {said} AS v FROM (SELECT unnest({f}) AS v FROM contrast_index)"
        for f in CONTRAST_FIELDS
    ]
    values = " UNION ".join(each)
    held = set(c.sql_query(values)["v"])
    assert set(NO_CONTRAST) <= held, (
        set(NO_CONTRAST) - held
    )  # each was read from IDC v25's own values
    none = c.sql_query(
        f"SELECT count(*) n FROM contrast_index WHERE SeriesInstanceUID NOT IN ({_contrasted()})"
    )
    assert (
        int(none["n"][0]) == 692
    )  # the series whose record says only none, as annotation_search.py and docs/find.md say
    rows = api.find("kidney", contrast=True, json=True, verbose=False)
    kits = [
        r for r in rows if r["collection_id"] == "c4kc_kits"
    ]  # 22 arterial-phase CTs record the agent NONE
    assert sum(r["patients"] for r in kits) == 166  # 188 when they counted
