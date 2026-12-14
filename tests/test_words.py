"""The rule reader (radget.discovery.words): plain words into a Query, against the made-up terms of tests/fixtures/terms/."""

import re

import pytest

from radget.discovery import vocabulary, words
from radget.errors import RadgetError

pytestmark = pytest.mark.usefixtures("idc_terms")


def test_plain_english_becomes_filters():
    q = words.read(["pediatric CT with hand-drawn thymus contours"])
    assert (q.age_max, q.modality, q.method) == (17, "CT", "manual")
    assert q.age_min is None and q.sex is None and not q.contrast
    assert [c.terms for c in q.clauses] == [frozenset({("rtstruct", "Thymus")})]
    assert q.clauses[0].seg_pairs is None
    assert "age <= 17" in q.understood and "structure thymus" in q.understood
    assert "image modality CT" in q.understood and "method manual" in q.understood


def test_an_organ_finds_its_parts_not_its_lesions():
    (clause,) = words.read(["liver"]).clauses
    assert clause.terms == {("seg_type", "Liver"), ("rtstruct", "Left lobe of liver")}
    assert clause.seg_pairs is None


def test_a_part_finds_only_itself():
    (clause,) = words.read(["left lobe of liver"]).clauses
    assert clause.terms == {("rtstruct", "Left lobe of liver")}


def test_organ_and_lesion_words_find_lesions_in_that_organ():
    (clause,) = words.read(["liver", "tumour"]).clauses
    assert clause.terms == {("rtstruct", "1 - LIVER - 1")}
    assert clause.seg_pairs == ({"Neoplasm", "Mass"}, {"Liver"})
    assert words.read(["liver tumors"]).clauses == words.read(["liver", "tumour"]).clauses


def test_a_histology_word_reads_as_any_lesion_with_a_note_and_never_alone():
    for word in ("carcinoma", "carcinomas", "adenocarcinoma", "sarcoma", "lymphoma"):
        q = words.read(["liver", word])
        assert q.clauses == words.read(["liver", "tumour"]).clauses, word
        assert q.notes == (f"{word!r} is read as any lesion: {words.HISTOLOGY}",)
    for alone in (["sarcoma"], ["pediatric sarcoma"], ["CT", "lymphoma", "tumour"]):
        with pytest.raises(RadgetError, match=r'alone would list every lesion.*"lung tumour"'):
            words.read(alone)


def test_a_structure_whose_name_holds_a_histology_word_is_read_as_that_structure(
    tmp_path, monkeypatch, idc_terms
):
    table = (idc_terms / "idc_terms.tsv").read_text(encoding="utf-8")
    table += "rtstruct\tEwing sarcoma\tEwing Sarcoma\t\tlesion\tCT010\tncit_exact\tncit_exact\t2026-12-01\n"
    synonyms = (idc_terms / "idc_term_synonyms.tsv").read_text(
        encoding="utf-8"
    ) + "Ewing Sarcoma\tEwing Sarcoma\tncit:CT010\n"
    for attr, text in (("TABLE", table), ("SYNONYMS", synonyms)):
        path = tmp_path / f"{attr}.tsv"
        path.write_text(text, encoding="utf-8")
        monkeypatch.setattr(vocabulary, attr, path)
    for read in (vocabulary.table, vocabulary.synonyms):
        read.cache_clear()
    q = words.read(["ewing sarcoma"])
    assert [c.terms for c in q.clauses] == [{("rtstruct", "Ewing sarcoma")}] and q.notes == ()


def test_a_lesion_word_alone_finds_every_lesion():
    (clause,) = words.read(["cancer", "lesions"]).clauses
    assert clause.terms == {
        ("seg_type", "Neoplasm"),
        ("seg_type", "Mass"),
        ("rtstruct", "1 - LIVER - 1"),
    }
    assert clause.seg_pairs is None


def test_only_organ_regions_stand_in_for_the_site_of_a_lesion():
    # The fixtures hold a target and a phantom seg_region of the liver; both are reached only with --exact.
    for lesion in ("tumour", "mass"):
        (clause,) = words.read(["liver", lesion]).clauses
        assert clause.seg_pairs is not None and clause.seg_pairs[1] == {"Liver"}
    (exact,) = words.read(["hepatic"], exact=True).clauses
    assert exact.terms == {("seg_region", "Hepatic target"), ("seg_region", "Hepatic phantom")}


def test_a_structure_named_only_as_a_lesion_site_asks_for_a_lesion_word():
    # The fixtures name the ilium only in a SEG anatomic region ("Left iliac bone", organ Bone).
    with pytest.raises(RadgetError, match="only as the site of a lesion") as err:
        words.read(["ilium"])
    assert '"ilium tumour"' in str(err.value) and "no reviewed IDC term" not in str(err.value)
    (clause,) = words.read(["ilium tumour"]).clauses  # the words it suggests read
    assert clause.terms == frozenset() and clause.seg_pairs == (
        {"Neoplasm", "Mass"},
        {"Left iliac bone"},
    )
    assert clause.label == "structure lesion in ilium"


def test_a_specific_lesion_finds_its_own_structure_and_pairs_with_an_organ():
    (alone,) = words.read(["mass"]).clauses
    assert alone.terms == {("seg_type", "Mass")}
    (in_liver,) = words.read(["liver", "mass"]).clauses
    assert in_liver.terms == frozenset()
    assert in_liver.seg_pairs == ({"Mass"}, {"Liver"})


def test_several_words_are_several_clauses():
    q = words.read(["thymus", "liver"], andor="and")
    assert len(q.clauses) == 2 and q.andor == "and"


def test_unknown_word_stops_with_suggestions():
    with pytest.raises(RadgetError) as err:
        words.read(["thymis", "zzzz"])
    message = str(err.value)
    assert "'thymis'" in message and "'zzzz'" in message
    assert "closest: thymus" in message and "--exact" in message
    q = words.read(["thymous"])
    assert q.clauses[0].terms == {("rtstruct", "Thymus")}
    assert "thymous → Thymus (near miss)" in q.understood


def test_a_word_with_several_meanings_asks_which_with_the_words_for_each():
    with pytest.raises(RadgetError) as err:
        words.read(["cervical", "cancer"])
    message = str(err.value)
    assert "'cervical'" in message and "which" in message
    assert 'cervix ("cervix")' in message and 'neck ("neck tumour")' in message
    assert 'cervical spine ("c1 vertebra c2 vertebra' in message
    assert "cervical lymph nodes (no structure of radget's reviewed table)" in message


ORGAN_OR_FOOD = '[ambiguous.liver]\n"the organ" = "left lobe of liver"\n"a food" = ""\n'


def test_a_word_with_several_meanings_is_asked_about_before_synonyms_and_near_misses(
    tmp_path, monkeypatch
):
    path = tmp_path / "find_words.toml"
    path.write_text(MINIMAL.replace("[spellings]", ORGAN_OR_FOOD + "[spellings]"))
    monkeypatch.setattr(words, "WORDS", path)
    words._words.cache_clear()
    try:
        for typed in ("liver", "livers"):  # a synonym of the fixtures, and its plural
            said = r'can mean the organ \("left lobe of liver"\) or a food \(no structure'
            with pytest.raises(RadgetError, match=said):
                words.read([typed])
        assert words.read(["left lobe of liver"]).clauses[0].terms == {
            ("rtstruct", "Left lobe of liver")
        }
        assert words.read(["thymous"]).clauses[0].terms == {
            ("rtstruct", "Thymus")
        }  # near misses still read
        with pytest.raises(
            RadgetError, match=r"^livr → liver \(near miss\): 'liver' can mean the organ"
        ):
            words.read(
                ["livr"]
            )  # a near miss of the word asks its question, not the synonym's structure
    finally:
        words._words.cache_clear()


def test_a_word_that_is_part_of_a_longer_name_keeps_to_that_name(tmp_path, monkeypatch, idc_terms):
    # A person's synonym "renal" (the kidney) does not split "renal artery", which names a structure of its own.
    # ("renal vein" is not used: the bundled word lists say where IDC records it, before any synonym is read.)
    table = (idc_terms / "idc_terms.tsv").read_text(encoding="utf-8")
    table += "seg_type\tKidney\tKidney\tKidney\torgan\tCT008\tncit_exact\tncit_exact\t2026-12-01\n"
    table += "rtstruct\tRenal artery\tRenal Artery\tRenal Artery\torgan\tCT009\tncit_exact\tncit_exact\t2026-12-01\n"
    synonyms = (idc_terms / "idc_term_synonyms.tsv").read_text(encoding="utf-8")
    synonyms += "Kidney\tKidney\tncit:CT008\nKidney\trenal\tradget\nRenal Artery\tRenal Artery\tncit:CT009\n"
    for attr, text in (("TABLE", table), ("SYNONYMS", synonyms)):
        path = tmp_path / f"{attr}.tsv"
        path.write_text(text, encoding="utf-8")
        monkeypatch.setattr(vocabulary, attr, path)
    for read in (vocabulary.table, vocabulary.synonyms):
        read.cache_clear()
    (artery,) = words.read(["renal artery"]).clauses
    assert (
        artery.terms == {("rtstruct", "Renal artery")} and artery.label == "structure renal artery"
    )
    (kidney,) = words.read(["renal"]).clauses
    assert kidney.terms == {("seg_type", "Kidney")}


def test_unreviewed_terms_only_with_exact():
    with pytest.raises(RadgetError, match="'parotid'"):
        words.read(["parotid"])
    q = words.read(["Parotid"], exact=True)
    assert [c.terms for c in q.clauses] == [frozenset({("rtstruct", "Lt Parotid")})]
    assert any("Lt Parotid" in note for note in q.notes)


def test_a_term_nobody_mapped_is_reached_by_its_text_alone():
    with pytest.raises(
        RadgetError, match="'cork'"
    ):  # no structure, no synonym: plain words never reach it
        words.read(["cork"])
    q = words.read(["cork"], exact=True)
    assert [c.terms for c in q.clauses] == [frozenset({("rtstruct", "cork_03")})]
    assert q.notes == ("'cork' also matches 1 unreviewed term(s), such as 'cork_03'",)


def test_exact_matches_text_inside_every_term_without_reading_words():
    (clause,) = words.read(["LIVER"], exact=True).clauses
    assert clause.terms == {
        ("seg_type", "Liver"),
        ("seg_region", "Liver"),
        ("rtstruct", "Left lobe of liver"),
        ("rtstruct", "1 - LIVER - 1"),
        ("rtstruct", "1 - LIVER - 1 - SEED POINT"),
    }
    (clause,) = words.read(["1 - liver - 1"], exact=True, modality="CT").clauses
    assert len(clause.terms) == 2
    with pytest.raises(RadgetError, match="'with'"):
        words.read(["with"], exact=True)


def test_explicit_options_win_over_words():
    q = words.read(["pediatric"], age_max=10)
    assert q.age_max == 10 and q.age_min is None
    assert "age <= 10" in q.understood and "age <= 17" not in q.understood
    assert any("pediatric" in note and "17" in note for note in q.notes)
    assert words.read(["manual"], method="automatic").method == "automatic"
    assert words.read(["CT"], modality="mri").modality == "MRI"


def test_the_modality_is_an_image_modality_and_its_aliases_are_one():
    for wrong in ("SEG", "rtstruct", "CTT"):
        with pytest.raises(
            RadgetError,
            match=rf"^-m must be the modality .*: one of CT, MR, .*, SM, not '{wrong}'$",
        ):
            words.read(["liver"], modality=wrong)
    q = words.read(["mri", "liver"], modality="mr")
    assert (q.modality, q.notes) == ("MR", ())  # one modality: no override noted
    assert "image modality MR" in q.understood
    assert words.read(["mr mri", "liver"]).modality == "MR"
    assert words.read(["x-ray", "dx", "liver"]).modality == "X-RAY"
    assert words.read([], modality="x ray").modality == "XRAY"


def test_an_empty_age_range_stops():
    with pytest.raises(RadgetError, match="age"):
        words.read(["adult"], age_max=10)
    with pytest.raises(RadgetError, match="age"):
        words.read(["pediatric", "adult"])
    with pytest.raises(RadgetError, match="age"):
        words.read([], age_min=40, age_max=30)
    assert words.read([], age_min=30, age_max=30).age_min == 30


def test_options_are_reported_and_passed_on():
    q = words.read(
        ["liver"],
        modality="ct",
        method="manual",
        age_min=18,
        sex="F",
        contrast=True,
        collections=("tcga_lihc",),
        registered=True,
    )
    assert (q.modality, q.method, q.age_min, q.sex, q.contrast) == ("CT", "manual", 18, "F", True)
    assert q.collections == ("tcga_lihc",) and q.registered
    for line in (
        "image modality CT",
        "method manual",
        "age >= 18",
        "sex F",
        "collection tcga_lihc",
    ):
        assert line in q.understood
    assert any("contrast" in line for line in q.understood)
    assert any("registered" in line for line in q.understood)


def test_filter_words():
    q = words.read(["contrast-enhanced", "MRI", "semi-automatic", "kids", "tumours"])
    assert (q.contrast, q.modality, q.method, q.age_max) == (True, "MRI", "semiautomatic", 17)
    assert words.read(["hand drawn", "adults"]).method == "manual"
    assert words.read(["AI", "thymus"]).method == "automatic"


def test_sex_words_set_the_sex_and_an_explicit_option_wins():
    for word, sex in (
        ("women", "F"),
        ("girls", "F"),
        ("female", "F"),
        ("men", "M"),
        ("boys", "M"),
        ("males", "M"),
    ):
        q = words.read([word, "liver"])
        assert q.sex == sex and f"sex {sex}" in q.understood, word
        assert q.age_max == (17 if word in ("girls", "boys") else None), (
            word
        )  # boys and girls are children too
    q = words.read(["boys", "liver"], age_max=10)
    assert (q.sex, q.age_max) == ("M", 10) and q.notes == (
        "'boys' (age <= 17) is overridden by --age-max",
    )
    q = words.read(["women", "liver"], sex="m")
    assert q.sex == "M" and "sex M" in q.understood
    assert q.notes == ("'women' (sex F) is overridden by --sex",)
    with pytest.raises(RadgetError, match=r"'women' \(sex F\) and 'men' \(sex M\)"):
        words.read(["women and men", "liver"])


def test_a_listed_word_is_read_only_as_listed_and_a_plural_only_for_a_structure():
    # Plurals of filter words are listed; any other is not read as its singular ("pets" is not "pet"), nor is "us"
    # read as ultrasound.
    for typed, word in (
        ("ais liver", "ais"),
        ("mans liver", "mans"),
        ("pets liver", "pets"),
        ("ins liver", "ins"),
    ):
        with pytest.raises(RadgetError, match=rf"does not know '{word}'"):
            words.read([typed])
    with pytest.raises(
        RadgetError, match=r"does not know 'us' \(for the image modality, give -m US\)"
    ):
        words.read(["show us liver tumours"])
    assert (
        words.read(["pet liver"]).modality == "PET"
        and words.read(["PET", "liver"]).modality == "PET"
    )
    said = "the words say 'pet' (image modality PET) and 'ct' (image modality CT), but a search takes one image"
    with pytest.raises(RadgetError, match=re.escape(said + " modality: keep the word you mean")):
        words.read(["pet ct liver"])
    assert (
        words.read(["ultrasound liver"]).modality == "US"
        and words.read(["pet scans liver"]).modality == "PET"
    )
    assert (
        words.read(["CTs", "liver"]).modality == "CT"
        and words.read(["experts", "liver"]).method == "manual"
    )
    assert words.read(["liver sarcomas"]).clauses == words.read(["liver", "tumour"]).clauses
    assert words.read(["livers"]).clauses == words.read(["liver"]).clauses


def test_a_near_miss_of_a_lesion_word_reads_as_that_word():
    q = words.read(["liver tumoru"])
    assert q.clauses == words.read(["liver tumour"]).clauses
    assert q.understood == ("tumoru → tumor (near miss)", "structure lesion in liver")


def test_british_spellings_and_plurals_read_as_american_singulars():
    assert (
        words.read(["paediatric", "tumour"]).clauses == words.read(["pediatric", "tumor"]).clauses
    )
    assert words.read(["livers"]).clauses == words.read(["liver"]).clauses
    assert words.read(["Thymus Gland"]).clauses == words.read(["thymus"]).clauses


def test_two_modalities_or_methods_are_refused():
    with pytest.raises(RadgetError, match=r"CT.*MR|MR.*CT"):
        words.read(["CT", "MR", "thymus"])
    with pytest.raises(RadgetError, match=r"manual.*automatic|automatic.*manual"):
        words.read(["manual", "automatic", "thymus"])


def test_nothing_to_search_for_stops():
    for nothing in ([], ["scans with images"], ["the", "contours"]):
        with pytest.raises(RadgetError, match="name a structure or give a filter"):
            words.read(nothing)
    assert words.read([], modality="CT").modality == "CT"
    assert words.read(["pediatric"]).clauses == ()
    assert words.read([], registered=True).registered


def test_options_are_checked():
    with pytest.raises(RadgetError, match="-ao"):
        words.read(["liver"], andor="xor")
    with pytest.raises(RadgetError, match="method"):
        words.read(["liver"], method="by hand")
    with pytest.raises(RadgetError, match="sex"):
        words.read(["liver"], sex="X")


def test_the_word_lists_are_lower_case_and_at_most_five_words():
    phrases = words._words().lookup
    assert {"pediatric", "hand drawn", "contrast-enhanced", "tumour", "with", "ai"} <= set(phrases)
    for phrase in phrases:
        assert phrase == phrase.lower() and len(phrase.split()) <= words.LONGEST, phrase


MINIMAL = """
[age.max]
17 = ["child"]
[age.min]
18 = ["adult"]
[method]
manual = ["manual"]
[contrast]
words = ["contrast"]
[lesion]
words = ["tumor"]
[histology]
words = ["sarcoma"]
[filler]
words = ["with"]
[sex]
F = ["women"]
[modality]
ct = "CT"
[ambiguous]
[spellings]
"""


@pytest.mark.parametrize(
    "text, complaint",
    [
        (MINIMAL.replace('["manual"]', '["manual", "child"]'), "'child' twice"),
        (MINIMAL.replace("[spellings]", ""), "cannot read"),
        (MINIMAL.replace("[ambiguous]", "[ambiguous]\nneck = {}"), "one meaning or more"),
        (
            MINIMAL.replace("[ambiguous]", '[ambiguous]\nneck = ["neck", "cervix"]'),
            "one meaning or more",
        ),
        (MINIMAL.replace('F = ["women"]', 'F = ["women"]\nM = ["women"]'), "'women' twice"),
        (MINIMAL.replace('words = ["with"]', 'words = ["with", "women"]'), "'women' twice"),
        (
            MINIMAL.replace("[ambiguous]", '[ambiguous]\nchild = { a = "", b = "" }'),
            "'child' twice",
        ),
        (MINIMAL.replace('F = ["women"]', 'X = ["women"]'), "must be F or M"),
        (
            MINIMAL.replace('ct = "CT"', 'seg = "SEG"'),
            r"\[modality\] 'seg' must give one of CT, MR",
        ),
        (MINIMAL.replace('ct = "CT"', 'ct = "CT"\nwomen = "MR"'), "'women' twice"),
        ("not toml", "cannot read"),
    ],
)
def test_a_phrase_listed_twice_or_a_broken_word_file_is_refused(
    tmp_path, monkeypatch, text, complaint
):
    path = tmp_path / "find_words.toml"
    path.write_text(text)
    monkeypatch.setattr(words, "WORDS", path)
    words._words.cache_clear()
    try:
        with pytest.raises(RadgetError, match=complaint):
            words.read(["liver"])
    finally:
        words._words.cache_clear()
