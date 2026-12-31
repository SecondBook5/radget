"""Published values become common ones by rule, and every value without a rule says why it is missing."""

import pytest

from radget.assembly import harmonize, vocabulary
from radget.assembly.vocabulary import Column, Concept, Outcome, Series, TableMap, Treatment

SEX = Concept("sex", "patients", "category", "Sex.", values=("female", "male"))
AGE = Concept("age_years", "patients", "number", "Age.", unit="years")
STAGE = Concept("stage", "diagnoses", "category", "Stage.", values=("I", "II"))
WORDS = Concept("histology", "diagnoses", "text", "Histology.")
DISEASE = Concept("disease", "diagnoses", "text", "Disease.")
CONCEPTS = {concept.name: concept for concept in (SEX, AGE, STAGE, WORDS, DISEASE)}
OS = Outcome(
    endpoint="OS",
    event="status",
    events=(("Dead", True), ("Alive", False)),
    time_event=("death_days",),
    time_censored=("contact_days",),
    unit="days",
    origin="diagnosis",
    definition="Days from diagnosis.",
)


def read(rows, columns=(), files=None, **more):
    table = TableMap(
        datasets=("d",), files=("t.csv",), patient=("id",), columns=tuple(columns), **more
    )
    return harmonize.apply(table, files or [("t.csv", rows)], CONCEPTS)


def value(rows, column):
    (found,) = read(rows, [column]).values
    return found


def outcome(*rows, rule=OS, files=None):
    (found,) = read([{"id": "p", **row} for row in rows], outcomes=(rule,), files=files).outcomes
    return found


# ---- values ----


def test_a_value_keeps_its_source_beside_it():
    found = value([{"id": "p", "gender": "F"}], Column("sex", ("gender",), (("F", "female"),)))
    assert (found["value"], found["original_value"]) == ("female", "F")
    assert (found["source_file"], found["source_column"]) == ("t.csv", "gender")
    assert found["transformation"] == "F = female" and found["missingness"] == ""


@pytest.mark.parametrize(
    ("text", "why"),
    [
        ("", "missing"),
        ("[Not Available]", "missing"),
        ("[Not Applicable]", "not applicable"),
        ("intersex?", "unmapped"),
    ],
)
def test_a_value_that_is_none_says_why_and_is_never_guessed(text, why):
    found = value([{"id": "p", "gender": text}], Column("sex", ("gender",), (("F", "female"),)))
    assert found["value"] is None and found["missingness"] == why
    assert found["original_value"] == text


def test_a_tables_own_word_for_missing_is_not_a_value():
    rows = [{"id": "p", "h": "-9"}]
    (found,) = read(rows, [Column("histology", ("h",))], missing=("-9",)).values
    assert found["value"] is None and found["missingness"] == "missing"


@pytest.mark.parametrize("text", ["sixty", "nan", "inf", ">90"])
def test_a_number_is_a_finite_number(text):
    found = value([{"id": "p", "age": text}], Column("age_years", ("age",)))
    assert found["value"] is None


def test_days_become_years_and_the_change_is_named():
    found = value([{"id": "p", "age": "21915"}], Column("age_years", ("age",), per=365.25))
    assert found["value"] == 60.0 and found["transformation"] == "divided by 365.25"


def test_a_number_is_cut_out_and_a_prefix_is_put_on():
    stage = Column("stage", ("s",), remove="^Stage ", upper=True)
    assert value([{"id": "p", "s": "Stage ii"}], stage)["value"] == "II"
    assert value([{"id": "p", "s": "I"}], Column("stage", ("s",), prefix="I"))["value"] == "II"


def test_the_first_column_with_a_value_counts():
    column = Column("age_years", ("a", "b"))
    found = value([{"id": "p", "a": "NA", "b": "50"}], column)
    assert (found["value"], found["source_column"]) == (50.0, "b")


def test_a_table_without_the_column_gives_no_row_at_all():
    assert read([{"id": "p"}], [Column("age_years", ("age",))]).values == []


@pytest.mark.parametrize(("take", "expected"), [("first", 9.0), ("min", 9.0), ("max", 10.0)])
def test_several_rows_of_a_patient_are_compared_as_numbers(take, expected):
    rows = [{"id": "p", "age": age} for age in ("9", "10", "")]
    found = value(rows, Column("age_years", ("age",), take=take))
    assert found["value"] == expected
    assert (f"{take} of 2 rows" in found["transformation"]) == (take != "first")


def test_rows_that_cannot_all_be_true_give_no_value():
    sex = Column("sex", ("s",), (("F", "female"), ("M", "male")), missing=("O",), take="agreed")
    rows = [{"id": "p", "s": s} for s in "OMM"]
    assert value(rows, sex)["value"] == "male"  # O is what de-identification writes for anybody
    found = value([*rows, {"id": "p", "s": "F"}], sex)
    assert (found["value"], found["missingness"], found["original_value"]) == (
        None,
        "contradictory",
        "M",
    )
    assert value([{"id": "p", "s": "O"}], sex)["missingness"] == "missing"
    age = Column("age_years", ("a",), missing=("000Y",), remove="Y$", take="min", most_apart=15)
    ages = [{"id": "p", "a": a} for a in ("000Y", "061Y", "060Y")]
    assert value(ages, age)["value"] == 60.0  # not the placeholder
    assert value([*ages, {"id": "p", "a": "007Y"}], age)["missingness"] == "contradictory"


def test_the_headers_of_every_dataset_are_read_that_way():
    (headers,) = [
        m
        for m in vocabulary.load().maps
        if m.files == (harmonize.HEADERS,) and m.datasets == ("*",)
    ]
    rows = [
        {"PatientID": "a", "PatientSex": "O", "PatientAge": "000Y"},
        {"PatientID": "a", "PatientSex": "F", "PatientAge": "071Y"},
        {"PatientID": "b", "PatientSex": "F", "PatientAge": "006M"},
        {"PatientID": "b", "PatientSex": "M", "PatientAge": ""},
    ]
    found = harmonize.apply(headers, [(harmonize.HEADERS, rows)], vocabulary.load().concepts)
    assert found.of_headers
    assert [(r["patient_id"], r["concept"], r["value"]) for r in found.values] == [
        ("a", "sex", "female"),
        ("a", "age_at_imaging_years", 71.0),
        ("b", "sex", None),
        ("b", "age_at_imaging_years", None),
    ]
    acrin = vocabulary.load().maps_for("acrin_nsclc_fdg_pet")
    assert {c.concept for table in acrin for c in table.columns} == {"sex"}


def test_text_with_only_values_is_not_let_through():
    column = Column("histology", ("h",), (("8140/3", "adenocarcinoma"),), only_values=True)
    assert value([{"id": "p", "h": "8140/3"}], column)["value"] == "adenocarcinoma"
    assert value([{"id": "p", "h": "9999"}], column)["missingness"] == "unmapped"


def test_a_row_whose_id_does_not_fit_is_left_out():
    rows = [{"id": "UP-1_11", "age": "50"}, {"id": "UP-1_21", "age": "52"}]
    found = read(rows, [Column("age_years", ("age",))], patient_pattern=r"^(UP-\d+)_11$")
    assert list(found.patients) == ["UP-1"] and found.values[0]["value"] == 50.0


# ---- outcomes ----


def test_death_is_timed_by_the_death_column_only():
    row = {"status": "Dead", "death_days": "NA", "contact_days": "400"}
    found = outcome(row)
    assert found["event"] is True and found["time_days"] is None
    assert found["missingness"] == "missing"


def test_a_censored_patient_is_timed_by_the_last_contact():
    found = outcome({"status": "Alive", "death_days": "", "contact_days": "400"})
    assert (found["event"], found["time_days"], found["time_column"]) == (
        False,
        400.0,
        "contact_days",
    )


def test_a_time_before_its_origin_is_kept_as_text_and_not_used():
    found = outcome({"status": "Alive", "contact_days": "-3"})
    assert found["time_days"] is None and found["missingness"] == "negative time"
    assert found["original_time"] == "-3"


def test_a_time_of_zero_is_a_time():
    assert outcome({"status": "Alive", "contact_days": "0"})["time_days"] == 0.0


def test_a_status_no_rule_covers_is_no_event_and_no_censoring():
    found = outcome({"status": "Lost", "contact_days": "10"})
    assert found["event"] is None and found["missingness"] == "unmapped"


def test_later_tables_can_add_a_death_or_a_longer_follow_up():
    alive = [{"id": "p", "status": "Alive", "contact_days": "100"}]
    longer = [{"id": "p", "status": "Alive", "contact_days": "300"}]
    dead = [{"id": "p", "status": "Dead", "death_days": "350", "contact_days": ""}]
    files = [("t.csv", alive), ("later.csv", longer)]
    found = read([], outcomes=(OS,), files=files).outcomes[0]
    assert (found["event"], found["time_days"], found["source_file"]) == (False, 300.0, "later.csv")
    found = read([], outcomes=(OS,), files=[*files, ("last.csv", dead)]).outcomes[0]
    assert (found["event"], found["time_days"], found["source_file"]) == (True, 350.0, "last.csv")


@pytest.mark.parametrize(
    ("unit", "days"), [("weeks", 70.0), ("months", 304.4), ("years", 3652.5), ("days", 10.0)]
)
def test_units_become_days_and_the_original_stays(unit, days):
    rule = Outcome(**{**OS.__dict__, "unit": unit})
    found = outcome({"status": "Alive", "contact_days": "10"}, rule=rule)
    assert found["time_days"] == days
    assert (found["original_time"], found["original_unit"]) == ("10", unit)


# ---- treatments and exams ----


def test_a_treatment_is_typed_by_its_source_unless_the_agent_is_known_to_be_another():
    rule = Treatment(
        type_from="kind",
        types=(("Chemotherapy", "chemotherapy"),),
        agent_from=("drug",),
        agent_types=(("erlotinib", "targeted therapy"),),
        start_from="start",
        origin="diagnosis",
    )
    rows = [
        {"id": "p", "kind": "Chemotherapy", "drug": "Cisplatin", "start": "30"},
        {"id": "p", "kind": "Chemotherapy", "drug": "Erlotinib", "start": ""},
        {"id": "p", "kind": "[Not Available]", "drug": "[Not Available]"},
        {"id": "p", "kind": "Vaccine", "drug": ""},
    ]
    first, second, third = read(rows, treatments=(rule,)).treatments
    assert (first["type"], first["start_days"], first["time_origin"]) == (
        "chemotherapy",
        30.0,
        "diagnosis",
    )
    assert (second["type"], second["original_type"]) == ("targeted therapy", "Chemotherapy")
    assert (second["start_days"], second["time_origin"]) == (None, "")
    assert third["type"] == "other"


@pytest.mark.parametrize(
    ("kind", "drug", "types"),
    [
        ("Chemotherapy", "Interleukin-2", ["immunotherapy"]),
        ("Immunotherapy", "Avastin", ["targeted therapy"]),
        ("Immunotherapy", "Interferon Alpha", ["immunotherapy"]),
        ("Immunotherapy", "[Not Available]", ["immunotherapy"]),
        ("Immunotherapy", "Celebrex", ["other"]),
        ("Hormone Therapy", "Prednisone", ["hormone therapy"]),
        ("Chemotherapy", "Folfiri/Avastin", ["chemotherapy", "targeted therapy"]),
        ("Chemotherapy|Hormone Therapy", "Unlisted", ["chemotherapy", "hormone therapy"]),
        ("Targeted Molecular therapy", "Bevacizumab or placebo", ["other"]),
        ("Vaccine", "MAGE-A3 vs placebo", ["other"]),
        ("[Not Available]", "Tarceva", ["targeted therapy"]),
        ("[Not Available]", "", []),
        ("Chemotherapy", "VECTIBIX", ["targeted therapy"]),
        ("Chemotherapy", "Sorafenib", ["targeted therapy"]),
        ("Chemotherapy", "Tamoxifen", ["hormone therapy"]),
        ("Immunotherapy", "metilprednisona", ["other"]),
        ("Chemotherapy", "Fluorouracil 2400 mg/m2", ["chemotherapy"]),  # not IL 2
        ("Immunotherapy", "Avastin 10mg/kg", ["targeted therapy"]),
        ("Immunotherapy", "Avastin,", ["targeted therapy"]),
        ("Chemotherapy", "Carboplatin and Avastin", ["chemotherapy", "targeted therapy"]),
    ],
)
def test_tcga_drugs_are_typed_by_the_agent_first(kind, drug, types):
    maps = vocabulary.load().maps_for("tcga_kirc")
    (table,) = [m for m in maps if m.reads("nationwidechildrens.org_clinical_drug_kirc.txt")]
    row = {
        "bcr_patient_barcode": "p",
        "pharmaceutical_therapy_type": kind,
        "pharmaceutical_therapy_drug_name": drug,
    }
    found = harmonize.apply(table, [("t", [row])], vocabulary.load().concepts).treatments
    assert sorted(r["type"] for r in found) == types
    assert all(r["original_type"] == kind for r in found)


def test_an_ablation_is_no_surgery():
    (table, *_) = [m for m in vocabulary.load().maps_for("kits23") if m.treatments]
    rows = [
        {"case_id": "case_1", "surgical_procedure": "cryoablation"},
        {"case_id": "case_2", "surgical_procedure": "partial_nephrectomy"},
    ]
    found = harmonize.apply(table, [("t", rows)], vocabulary.load().concepts).treatments
    assert [r["type"] for r in found] == ["ablation", "surgery"]


def test_a_treatment_can_depend_on_a_column():
    rule = Treatment(type="chemotherapy", when=("chemo", "Yes"))
    rows = [{"id": "p", "chemo": "Yes"}, {"id": "q", "chemo": "No"}]
    assert [t["patient_id"] for t in read(rows, treatments=(rule,)).treatments] == ["p"]


def test_listed_images_are_known_by_the_start_of_a_word_and_the_rest_are_counted():
    rule = Series(modality_from="m", modalities=(("CT", "CT"), ("RT Dose", "RTDOSE")))
    rows = [{"id": "p", "m": "CT Image Storage"}, {"id": "p", "m": "Something"}]
    found = read(rows, series=(rule,))
    assert [exam["modality"] for exam in found.exams] == ["CT"] and found.unread == 1


# ---- the rules themselves ----


BAD = [
    ('kind = "category"\nvalues = ["a"]', 'kind = "colour"', "the kind of"),
    ('table = "patients"', 'table = "people"', "the table of"),
    ('values = ["a"]', "", "has values"),
    ('sex = { from = ["g"]', 'hair = { from = ["g"]', "not one of its concepts"),
    ('F = "a"', 'F = "b"', "a value of sex"),
    ("take_ = 0", 'take = "median"', "take of sex"),
    ('unit = "days"', 'unit = "fortnights"', "the unit of OS"),
    ('type = "surgery"', 'type = "magic"', "a treatment type"),
    ('type = "surgery"', 'agent_from = "x"', "either type or type_from"),
    ('patient = "id"', 'patient = "id"\nrow = 1', "unknown keys"),
]
GOOD = """
schema = 1
version = "1"
[concepts.sex]
table = "patients"
kind = "category"
values = ["a"]
definition = "Sex."
[[maps]]
datasets = ["d"]
files = ["t.csv"]
patient = "id"
[maps.columns]
sex = { from = ["g"], values = { F = "a" }TAKE }
[[maps.outcomes]]
endpoint = "OS"
event = "e"
events = { x = true }
time = "t"
unit = "days"
origin = "surgery"
definition = "."
[[maps.treatments]]
type = "surgery"
"""


@pytest.mark.parametrize(("old", "new", "why"), BAD)
def test_a_wrong_rule_is_refused(tmp_path, old, new, why):
    path = tmp_path / "rules.toml"
    path.write_text(GOOD.replace("TAKE", ""))
    vocabulary.load.__wrapped__(path)  # the good one loads
    text = GOOD.replace("TAKE", f", {new}") if old == "take_ = 0" else GOOD.replace("TAKE", "")
    path.write_text(text if old == "take_ = 0" else text.replace(old, new, 1))
    with pytest.raises(vocabulary.ConfigError, match=why):
        vocabulary.load.__wrapped__(path)


# ---- diseases ----

EXAM_RESULT = Column(
    "disease",
    ("result",),
    (("0", "healthy"), ("1", "prostate-cancer"), ("2", "bladder-cancer")),
    only_values=True,
    take="max",
)


@pytest.mark.parametrize(
    ("results", "named"),
    [
        (["0", "0"], ["healthy"]),
        (["0", "1"], ["prostate-cancer"]),  # one exam without a finding does not make them healthy
        (["1", "2", "1"], ["bladder-cancer", "prostate-cancer"]),
        (["9"], []),
    ],
)
def test_every_disease_that_a_patients_rows_name_counts(results, named):
    found = read([{"id": "p", "result": result} for result in results], [EXAM_RESULT]).diseases
    assert sorted(row["disease"] for row in found) == named
    assert all(row["source_column"] == "result" for row in found)
