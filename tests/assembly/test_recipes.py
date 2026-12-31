"""Recipes: what ships is valid, what a user writes is checked, and a change shows in the version."""

import re
import tomllib

import pytest

from radget import registry
from radget.assembly import recipes, schema, selection, vocabulary
from radget.assembly.recipes import Criteria, Recipe
from radget.assembly.selection import Exam, Moment, Profile
from radget.discovery import diseases
from radget.discovery.facts_filter import facts_of
from radget.errors import ConfigError, RadgetError

BUNDLED = recipes.bundled()
PLAIN = {"schema": 1, "name": "mine", "version": "1", "title": "Mine", "datasets": ["kits23"]}


def parsed(**more):
    return recipes.parse({**PLAIN, **more}, "mine.toml")


# ---- what ships ----


@pytest.mark.parametrize("recipe", BUNDLED, ids=lambda r: r.name)
def test_a_shipped_recipe_survives_its_file_and_its_lockfile(recipe):
    recipes.check(recipe, recipe.name)
    assert recipes.parse(tomllib.loads(recipes.to_toml(recipe)), "x") == recipe
    assert recipes.parse(recipe.as_dict(), "x") == recipe
    assert recipes.find(recipe.name) == recipe
    assert recipes.datasets_of(recipe, registry.load())


def test_the_eleven_recipes():
    assert [recipe.name for recipe in BUNDLED] == [
        "cancer-survival",
        "colorectal-cancer",
        "hcc",
        "immunotherapy",
        "longitudinal-oncology",
        "multiphasic-abdominal-ct",
        "nsclc",
        "prostate-cancer",
        "radiogenomics",
        "radiotherapy",
        "renal-cancer",
    ]


def test_every_mapped_dataset_and_file_exists_in_the_registry():
    rules, datasets = vocabulary.load(), registry.load()
    for table in rules.maps:
        assert any(table.covers(name) for name in datasets), table.datasets
        for name in table.datasets:
            assert "*" in name or name in datasets, name
    for entry in (*rules.exposures, *rules.crosswalks):
        assert entry.dataset in datasets
    for group in rules.groups:
        for name in group.datasets:
            assert group.group in {g.name for g in datasets[name].groups}, (name, group.group)


# IDC publishes these tables, but they give neither vital status nor follow-up for any patient.
WITHOUT_SURVIVAL = {"cptac_brca", "cptac_coad", "cptac_ov"}
# Its table and its images do not name the same patients (see harmonization.toml), so no map joins them.
NOT_JOINED = {"colorectal_liver_metastases"}


def test_every_mapped_endpoint_is_documented_with_the_same_origin_and_the_reverse():
    rules = vocabulary.load()
    for ds in registry.load().values():
        documented = {(e.name, e.origin) for e in facts_of(ds).endpoints if e.time}
        mapped = {(o.endpoint, o.origin) for m in rules.maps_for(ds.dataset_id) for o in m.outcomes}
        if ds.dataset_id in WITHOUT_SURVIVAL:
            assert not documented, ds.dataset_id
        elif ds.dataset_id in NOT_JOINED:
            assert documented and not mapped, ds.dataset_id
        else:
            assert mapped == documented, ds.dataset_id


def test_every_rule_for_the_disease_gives_a_key_of_the_vocabulary_or_nothing():
    rules = [c for m in vocabulary.load().maps for c in m.columns if c.concept == "disease"]
    assert rules
    for rule in rules:
        assert rule.only_values, rule  # a source's own words are never taken for a key
        assert {value for _, value in rule.values} <= set(diseases.load()), rule


def test_no_dataset_can_be_called_like_the_folder_of_the_cohorts():
    assert "cohorts" not in registry.load()


def test_no_table_or_column_is_a_word_that_duckdb_reserves():
    import duckdb

    reserved = {
        row[0]
        for row in duckdb.sql(
            "SELECT keyword_name FROM duckdb_keywords() WHERE keyword_category = 'reserved'"
        ).fetchall()
    }
    for name, columns in schema.tables().items():
        assert not reserved & {name, *columns}


# ---- what a user writes ----


@pytest.mark.parametrize(
    ("more", "why"),
    [
        ({"schema": 2}, "schema must be"),
        ({"colour": "red"}, "unknown keys"),
        ({"include": {"modality": ["CT"]}}, "modality"),
        ({"include": {"modalities": ["XX"]}}, "XX"),
        ({"include": {"known": ["shoe_size"]}}, "shoe_size"),
        ({"include": {"values": {"sex": ["blue"]}}}, "blue"),
        ({"include": {"treatments": ["magic"]}}, "magic"),
        ({"include": {"segmentation": "good"}}, "good"),
        ({"include": {"outcomes": ["XYZ"]}}, "XYZ"),
        ({"datasets": []}, "datasets"),
        ({"select": {"disease": "kidney cancer"}}, "select"),
    ],
)
def test_a_wrong_recipe_is_refused(more, why):
    with pytest.raises(RadgetError, match=why):
        recipe = parsed(**more)
        recipes.check(recipe, "mine.toml")
        recipes.datasets_of(recipe, registry.load())


def test_a_recipe_without_a_title_or_with_broken_toml_is_refused(tmp_path):
    with pytest.raises(ConfigError, match="missing"):
        recipes.parse({"schema": 1, "name": "x", "version": "1"}, "x")
    path = tmp_path / "bad.toml"
    path.write_text("name = ")
    with pytest.raises(ConfigError, match=r"bad\.toml"):
        recipes.find(path)
    with pytest.raises(RadgetError, match="no recipe file"):
        recipes.find(tmp_path / "gone.toml")
    assert recipes.find("nobody-ships-this") is None and recipes.find("../evil") is None


def test_a_changed_recipe_says_so_in_its_version():
    recipe = parsed(include={"modalities": ["CT"], "values": {"sex": ["female"]}})
    same = recipes.changed(recipe, include={"modalities": ()})
    assert same == recipe
    made = recipes.changed(
        recipe,
        include={"values": (("malignant", ("yes",)),)},
        datasets=("knight",),
    )
    assert made.version == "1+changed" and made.datasets == ("knight",)
    assert dict(made.include.values) == {"sex": ("female",), "malignant": ("yes",)}
    assert made.include.modalities == ("CT",)


def test_an_unknown_dataset_is_named():
    with pytest.raises(RadgetError, match="not registered in radget: kits99"):
        recipes.datasets_of(parsed(datasets=["kits23", "kits99"]), registry.load())


# ---- who is let in ----


def unmet(profile, include=None, exclude=None):
    recipe = Recipe(
        "r", "1", "R", include=Criteria(**include or {}), exclude=Criteria(**exclude or {})
    )
    return selection.unmet(profile, recipe)


CT = {"modalities": {"CT"}}


@pytest.mark.parametrize(
    ("has", "asked", "why"),
    [
        (CT, {"modalities": ("CT", "MR")}, []),
        (CT, {"all_modalities": ("CT", "PT")}, ["modality PT"]),
        (CT, {"outcomes": ("OS",)}, ["outcome OS"]),
        (CT, {"known": ("sex",)}, ["known sex"]),
        ({**CT, "values": {"sex": "male"}}, {"values": (("sex", ("female",)),)}, ["sex female"]),
        (CT, {"treatments": ("surgery", "other")}, ["treatment surgery or other"]),
        (CT, {"pathology": True}, ["pathology slide"]),
        (CT, {"molecular": True}, ["molecular data"]),
        ({**CT, "masks": {("e", "automatic")}}, {"segmentation": "any"}, []),
        (
            {**CT, "masks": {("e", "automatic")}},
            {"segmentation": "expert"},
            ["segmentation (expert)"],
        ),
        (
            {**CT, "masks": {("e", "unstated")}},
            {"segmentation": "expert"},
            ["segmentation (expert)"],
        ),
        ({**CT, "masks": {("e", "semiautomatic")}}, {"segmentation": "expert"}, []),
        (
            {**CT, "exams": {"e": Exam({"CT"}, date="a")}},
            {"min_timepoints": 2},
            ["2 days with an exam"],
        ),
        ({**CT, "exams": {"e": Exam({"CT"}, {("CT", "a"), ("MR", "b")})}}, {"min_phases": 2}, []),
        (
            {**CT, "exams": {"e": Exam({"CT"}, {("CT", "a"), ("MR", "b")})}},
            {"min_phases": 2, "modalities": ("CT",)},
            ["2 contrast phases of CT"],
        ),
        (
            {
                **CT,
                "exams": {"e": Exam({"CT"}, {("CT", "arterial"), ("CT", "post_contrast")})},
            },  # perhaps one series
            {"min_phases": 2},
            ["2 contrast phases"],
        ),
        (
            {**CT, "exams": {"e": Exam({"CT"}, {("CT", "non_contrast"), ("CT", "post_contrast")})}},
            {"min_phases": 2},
            [],
        ),
    ],
)
def test_a_criterion_that_the_records_do_not_show_is_not_met(has, asked, why):
    assert unmet(Profile(**has), asked) == why


def test_a_patient_with_slides_only_is_told_apart_from_one_who_lacks_a_modality():
    slides = Profile(modalities={"SM", "SEG"})
    assert unmet(slides, {"modalities": ("CT",), "min_phases": 2}) == [selection.NO_IMAGING]
    assert unmet(slides, {"outcomes": ("OS",)}) == [selection.NO_IMAGING, "outcome OS"]


def test_an_exclusion_needs_a_known_value():
    refused = {"values": (("malignant", ("no",)),)}
    assert unmet(Profile(modalities={"CT"}), exclude=refused) == []
    benign = Profile(modalities={"CT"}, values={"malignant": "no"})
    assert unmet(benign, exclude=refused) == ["excluded: malignant no"]
    treated = Profile(modalities={"CT"}, treatments={"surgery"})
    assert unmet(treated, exclude={"treatments": ("surgery",)}) == ["excluded: treatment surgery"]


@pytest.mark.parametrize(
    ("line", "why"),
    [
        ('values = { histology = "clear cell" }', "histology must be a list"),
        ('values = "histology"', "values must be a list"),
        ('modalities = "CT"', "modalities must be a list"),
        ('min_phases = "2"', "min_phases must be a whole number"),
        ("molecular = 1", "molecular must be true or false"),
        ("min_phases = -1", "min_phases cannot be below 0"),
        ('values = { age_years = [">60"] }', "For a range, query"),
        ('values = { age_years = ["nan"] }', "is a number"),
        ('values = { age_years = ["-0"] }', "is a number"),
        ('values = { age_years = ["60.0"] }', "such as 60 or 60.5"),
    ],
)
def test_a_criterion_of_another_kind_is_refused_and_never_read_as_letters(tmp_path, line, why):
    file = tmp_path / "r.toml"
    file.write_text(
        f'schema = 1\nname = "r"\nversion = "1"\ntitle = "R"\ndatasets = ["kits23"]\n[include]\n{line}\n'
    )
    with pytest.raises(RadgetError, match=why):
        recipes.load(file)


def test_an_exclusion_is_added_to_those_of_the_recipe_and_never_replaces_them():
    own = Criteria(values=(("histology", ("a", "b")),))
    asked = (("histology", ("c",)), ("sex", ("male",)))
    made = recipes.changed(Recipe("r", "1", "R", exclude=own), include={}, exclude=asked)
    assert dict(made.exclude.values) == {"histology": ("a", "b", "c"), "sex": ("male",)}


@pytest.mark.parametrize(
    ("line", "why"),
    [
        ('min_patients = "100"', "min_patients must be a whole number"),
        ("disease = 3", "disease must be a text"),
        ('endpoint = ["OS"]', "endpoint must be a text"),
        ('clinical = "no"', "clinical must be true or false"),
        ('modality = ["CT"]', "modality must be a text"),
    ],
)
def test_what_datasets_are_selected_by_has_the_right_kind(tmp_path, line, why):
    file = tmp_path / "r.toml"
    file.write_text(f'schema = 1\nname = "r"\nversion = "1"\ntitle = "R"\n[select]\n{line}\n')
    with pytest.raises(RadgetError, match=re.escape(f"[select] {why}")):
        recipes.load(file)


def test_every_character_of_a_title_survives_being_written(tmp_path):
    made = recipes.Recipe(name="r", version="1", title='a "b" \\ \x7f \t é', datasets=("kits23",))
    file = tmp_path / "r.toml"
    file.write_text(recipes.to_toml(made), encoding="utf-8")
    assert recipes.load(file) == made


# ---- when an exam was made ----


def patient(**exams):
    """A patient with a CT for each name, at these days from the diagnosis."""
    made = {
        name: Exam({"CT"}, when={"diagnosis": when} if when else {}) for name, when in exams.items()
    }
    return Profile(modalities={"CT", "SEG"}, exams=made)


BEFORE_30, AFTER_9 = Moment("before", -30), Moment("after", 9)


@pytest.mark.parametrize(
    ("when", "asked", "met"),
    [
        (BEFORE_30, {"exam_before": "diagnosis"}, True),
        (BEFORE_30, {"exam_before": "diagnosis", "within_days": 30}, True),
        (BEFORE_30, {"exam_before": "diagnosis", "within_days": 29}, False),
        (BEFORE_30, {"exam_after": "diagnosis"}, False),
        (BEFORE_30, {"exam_before": "treatment"}, False),  # nothing says when that was
        (AFTER_9, {"exam_after": "diagnosis", "within_days": 9}, True),
        (Moment("same day", 0), {"exam_before": "diagnosis"}, False),
        (Moment("same day", 0), {"exam_after": "diagnosis"}, False),
        (Moment("before"), {"exam_before": "diagnosis"}, True),
        (Moment("before"), {"exam_before": "diagnosis", "within_days": 999}, False),
        (Moment("before", at_most=10), {"exam_before": "diagnosis", "within_days": 10}, True),
        (Moment("before", at_most=10), {"exam_before": "diagnosis", "within_days": 9}, False),
        (None, {"exam_before": "diagnosis"}, False),
    ],
)
def test_an_exam_counts_only_where_it_is_known_to_be_in_time(when, asked, met):
    assert bool(unmet(patient(one=when), asked)) is not met


def test_a_mask_counts_only_with_an_exam_in_time():
    both = patient(early=BEFORE_30, late=AFTER_9)
    ask = {"exam_before": "diagnosis", "segmentation": "any"}
    both.masks = {("late", "manual")}
    assert unmet(both, ask) == ["segmentation (any)"]
    both.masks = {("early", "manual")}
    assert unmet(both, ask) == []
    both.masks = {("an exam that is not known", "manual")}
    assert unmet(both, ask) == []


def test_what_an_exam_in_time_must_show_is_asked_of_that_exam():
    both = patient(early=BEFORE_30, late=AFTER_9)
    both.modalities.add("MR")
    both.exams["late"].modalities = {"MR"}
    both.exams["late"].phases = {("MR", "arterial"), ("MR", "delayed")}
    ask = {"exam_before": "diagnosis", "within_days": 90}
    assert unmet(both, {**ask, "modalities": ("CT",)}) == []
    assert unmet(both, {**ask, "modalities": ("MR",)}) == ["MR within 90 days before diagnosis"]
    assert unmet(both, {**ask, "all_modalities": ("CT", "MR")}) == [
        "CT and MR within 90 days before diagnosis"
    ]
    assert unmet(both, {"exam_before": "diagnosis", "min_phases": 2}) == ["2 contrast phases"]
    assert unmet(both, {"exam_before": "diagnosis", "exam_after": "diagnosis"}) == []
    assert unmet(patient(early=BEFORE_30), {"exam_after": "diagnosis"}) == ["exam after diagnosis"]
    assert unmet(both, exclude={"exam_after": "diagnosis"}) == ["excluded: exam after diagnosis"]


@pytest.mark.parametrize(
    ("line", "why"),
    [
        ("within_days = 30", "within_days needs exam_before or exam_after"),
        ('exam_before = "surgery"', "no event radget knows: diagnosis, treatment"),
        ('exam_before = "treatment"\nwithin_days = -1', "within_days cannot be below 0"),
    ],
)
def test_a_criterion_on_time_that_cannot_be_judged_is_refused(tmp_path, line, why):
    file = tmp_path / "r.toml"
    head = 'schema = 1\nname = "r"\nversion = "1"\ntitle = "R"\ndatasets = ["nlst"]\n[include]\n'
    file.write_text(head + line)
    with pytest.raises(RadgetError, match=re.escape(why)):
        recipes.load(file)


def test_a_recipe_about_a_disease_asks_it_of_each_patient():
    about = {
        "renal-cancer": "kidney cancer",
        "hcc": "hepatocellular carcinoma",
        "nsclc": "non-small cell lung cancer",
        "colorectal-cancer": "colorectal cancer",
        "prostate-cancer": "prostate cancer",
        "cancer-survival": "cancer",
    }
    asked = {recipe.name: recipe.required.diseases for recipe in recipes.bundled()}
    assert {name: asked[name] for name in about} == {name: (d,) for name, d in about.items()}
