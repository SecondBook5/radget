"""Search by documented facts, the capability matrix, whole-repository listings and radget check."""

import csv
import json
from importlib import resources

import pytest

import radget
from radget import api, registry
from radget.discovery import capabilities, collections, diseases, facts_filter
from radget.errors import LicenceNotAccepted, RadgetError
from radget.registry import CATEGORIES
from tests.http_fakes import FakeHTTP

DATASETS = registry.load()


def ids(**filters):
    return {r["radget_dataset"] for r in api.search(json=True, verbose=False, **filters)}


# --- diseases -------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "key"),
    [
        ("kidney cancer", "kidney-cancer"),
        ("Renal Cell Carcinoma", "kidney-cancer"),
        ("KIRC", "clear-cell-renal-cell-carcinoma"),
        ("HCC", "hepatocellular-carcinoma"),
        ("kidney tumour", "kidney-tumor"),
    ],
)
def test_a_disease_is_found_by_any_of_its_names(text, key):
    assert diseases.resolve(text) == key


def test_an_unknown_disease_is_refused_with_the_nearest_names():
    with pytest.raises(RadgetError, match="did you mean kidney-cancer"):
        diseases.resolve("kidney cancre")


def test_every_disease_the_registry_names_is_in_the_vocabulary():
    known = set(diseases.load())
    named = {key for ds in DATASETS.values() for key in facts_filter.facts_of(ds).diseases}
    assert named <= known, named - known


def test_what_everyone_of_a_dataset_has_is_one_of_its_diseases_or_wider():
    for name, ds in DATASETS.items():
        facts = facts_filter.facts_of(ds)
        for key in facts.everyone_has:
            assert diseases.narrower(key) & set(facts.diseases), f"{name}: {key}"


def test_a_dataset_that_also_has_other_people_does_not_say_that_everyone_has_the_disease():
    mixed = ("nlst", "lidc_idri", "plc_cect", "picai", "prostatex", "prostate_mri_us_biopsy")
    for name in (*mixed, "psma_pet_ct_lesions", "spie_aapm_lung_ct_challenge", "lung_pet_ct_dx"):
        assert facts_filter.facts_of(DATASETS[name]).everyone_has == (), name
    for name in ("kits23", "knight", "c4kc_kits", "ucsf_rmac"):  # some of the tumours are benign
        assert facts_filter.facts_of(DATASETS[name]).everyone_has == ("kidney-tumor",), name


def test_a_wider_disease_finds_the_narrower_ones_and_not_the_other_way_round():
    assert "clear-cell-renal-cell-carcinoma" in diseases.narrower("kidney-cancer")
    assert "kidney-cancer" not in diseases.narrower("clear-cell-renal-cell-carcinoma")
    assert {"tcga_kirc", "tcga_kirp", "kits23"} <= ids(disease="kidney cancer")
    assert "tcga_kirp" not in ids(disease="ccRCC")


# --- facts ------------------------------------------------------------------------------------------


def test_every_dataset_has_facts_that_name_real_groups_and_known_categories():
    for name, ds in DATASETS.items():
        facts = ds.facts
        assert facts is not None and facts.checked, name
        assert {category for category, _ in facts.variables} <= set(CATEGORIES), name
        for annotation in facts.annotations:
            assert annotation.group in ("", *ds.group_names), (name, annotation)


def test_verified_overlaps_are_told_from_both_sides():
    """A user of either dataset must see the overlap, so each relation has its mirror."""
    told = {(name, r.dataset): r for name, ds in DATASETS.items() for r in ds.facts.related}
    for (one, other), relation in told.items():
        mirror = told.get((other, one))
        assert mirror is not None, f"{other} does not say that it shares people with {one}"
        assert mirror.status == relation.status, (one, other)


def test_datasets_with_one_person_key_say_that_they_overlap():
    keyed = {}
    for name, ds in DATASETS.items():
        if ds.subjects is not None and "{}" in ds.subjects.person:
            keyed.setdefault(ds.subjects.person, set()).add(name)
    shared = [names for names in keyed.values() if len(names) > 1]
    assert shared == [{"c4kc_kits", "kits23", "knight"}]


def test_a_time_to_event_outcome_says_what_its_time_is_counted_from():
    for name, ds in DATASETS.items():
        for endpoint in ds.facts.endpoints:
            assert not endpoint.time or (endpoint.unit and endpoint.origin), (name, endpoint)


def test_every_analysis_result_the_registry_uses_has_its_kinds():
    used = {r for ds in DATASETS.values() for g in ds.groups for r in g.analysis_results}
    assert used == set(facts_filter.kinds_of_result())


# --- search ----------------------------------------------------------------------------------------


def test_filters_by_facts_find_only_registered_datasets_and_say_how_they_fit():
    rows = api.search(disease="HCC", endpoint="OS", json=True, verbose=False)
    assert {r["origin"] for r in rows} == {"registry"}
    assert {"hcc_tace_seg", "waw_tace", "waw_tace_2", "tcga_lihc"} <= {
        r["radget_dataset"] for r in rows
    }
    (row,) = [r for r in rows if r["radget_dataset"] == "waw_tace_2"]
    assert (row["patients"], row["access"]) == (204, "terms") and "OS" in row["endpoints"]


def test_filters_combine_with_the_older_ones():
    found = ids(disease="liver cancer", modality="MR", min_patients=100)
    assert "waw_tace_2" in found and "waw_tace" not in found
    assert ids(keywords=["nephrectomy"], disease="kidney cancer", annotation="mask") >= {"kits23"}


def test_a_dataset_without_a_patient_count_is_not_called_large_enough():
    assert "ucsf_rmac" in ids(disease="kidney cancer")
    assert "ucsf_rmac" not in ids(disease="kidney cancer", min_patients=10)


def test_access_clinical_molecular_pathology_and_longitudinal_filters():
    asked = {"ucsf_rmac", "ucsf_prostatemr", "lund_probe", "nsclc_cetuximab"}
    assert ids(access="request") == asked
    assert "stageii_colorectal_ct" not in ids(disease="colorectal cancer", clinical=True)
    assert "tcga_kirc" in ids(disease="RCC", molecular=True, pathology=True)
    assert "waw_tace_2" in ids(longitudinal=True)
    with pytest.raises(RadgetError, match="access must be one of"):
        api.search(access="secret", verbose=False)


def test_only_datasets_with_a_clinical_table_are_said_to_have_one():
    clinical = {name: facts_filter.clinical_files(ds) for name, ds in DATASETS.items()}
    assert not clinical["cptac_cm"] and not clinical["cptac_stad"]  # their GDC entry asks for none
    assert not clinical["ct_lymph_nodes"]  # its companion is a set of masks
    assert set(clinical["nlst"]) == {"package-nlst-780.2021-05-28.zip", "nlst_prsn.parquet"}
    assert clinical["tcga_kirc"][0] == "gdc: clinical supplement"
    assert not [name for name in clinical["lidc_idri"] if name.endswith(".zip")]
    assert len(clinical["acrin_nsclc_fdg_pet"]) == 2  # its tables come in archives


def test_words_of_a_filter_are_whole_words_in_either_spelling():
    assert {"kits23", "c4kc_kits"} <= ids(phase="arterial")
    assert "c4kc_kits" not in ids(phase="contrast")  # it has a noncontrast phase
    assert ids(annotation="kidney tumour") == ids(annotation="kidney tumor") != set()
    assert "lidc_idri" in ids(annotation="nodule")
    assert {"cmb_pca", "cmb_crc"} <= ids(longitudinal=True)


def test_a_synthetic_ct_is_not_a_ct():
    assert "lund_probe" in ids(disease="prostate cancer")
    assert "lund_probe" not in ids(disease="prostate cancer", modality="CT")


def test_search_without_the_new_filters_still_reads_the_catalog():
    assert {"registry", "catalog"} == {
        r["origin"] for r in api.search("lung", json=True, verbose=False)
    }


# --- capabilities ----------------------------------------------------------------------------------


def test_the_matrix_has_every_dataset_once_with_the_same_columns():
    rows = api.capabilities(json=True, verbose=False)
    assert [r["dataset"] for r in rows] == list(DATASETS)
    assert len({tuple(r) for r in rows}) == 1
    json.dumps(rows)


def test_the_matrix_says_what_is_not_downloaded_and_how_files_are_checked():
    rows = {r["dataset"]: r for r in api.capabilities(json=True, verbose=False)}
    assert not rows["lund_probe"]["automatic_download"] and rows["kits23"]["automatic_download"]
    assert "git blob id" in rows["kits23"]["checked_against"]
    assert "OS (from surgery)" in rows["kits23"]["endpoints"]
    assert rows["kits23"]["overlaps"] and rows["tcga_kirc"]["molecular"]


def test_the_recorded_checks_name_real_groups_and_passed_or_say_why():
    text = resources.files("radget.data").joinpath("evidence.csv").read_text("utf-8")
    rows = list(csv.DictReader(text.splitlines()))
    assert list(rows[0]) == [
        "dataset",
        "group",
        "objects",
        "MB",
        "tried_MB",
        "result",
        "note",
        "date",
    ]
    for row in rows:
        ds = DATASETS[row["dataset"]]
        assert ": " in row["group"] or row["group"] in ds.group_names, row
        assert row["result"] == "ok" or (row["result"] == "not tried" and row["note"]), row


def test_every_dataset_radget_downloads_and_added_since_0_3_1_has_a_recorded_check():
    added = "waw_tace_2 plc_cect kits23 knight c4kc_kits picai psma_pet_ct_lesions cmb_pca cmb_crc"
    assert {*added.split(), "stageii_colorectal_ct"} <= set(capabilities.evidence())


def test_info_says_what_a_dataset_is_documented_to_hold():
    ((kits,), (rider,)) = (
        radget.info(name, json=True, verbose=False) for name in ("kits23", "rider_lung_ct")
    )
    holds = kits["documented"]
    assert "kidney cancer" in holds["diseases"] and holds["counts"]["patients"] == 489
    assert holds["checked"] == DATASETS["kits23"].facts.checked
    assert set(holds["clinical_columns"]) <= set(CATEGORIES)
    (survival,) = [o for o in holds["outcomes"] if o["endpoint"] == "OS"]
    assert (survival["origin"], survival["unit"]) == ("surgery", "days") and survival["file"]
    assert {"knight", "c4kc_kits"} <= {other["dataset"] for other in holds["overlaps"]}
    assert holds["annotations"] and holds["cautions"] == list(DATASETS["kits23"].facts.cautions)
    assert rider["documented"]["outcomes"] == []


def test_a_dataset_without_facts_documents_nothing(tmp_path):
    text = resources.files("radget.data").joinpath("datasets.toml").read_text("utf-8")
    start = text.index("\nfacts = ", text.index("[datasets.rider_lung_ct]"))
    own = tmp_path / "own.toml"
    own.write_text(text[:start] + text[text.index("\n", start + 1) :], "utf-8")
    (row,) = radget.info("rider_lung_ct", config=own, json=True, verbose=False)
    assert row["documented"] is None


# --- discover --------------------------------------------------------------------------------------


@pytest.fixture
def web(monkeypatch):
    return FakeHTTP().install(monkeypatch)


def test_tcia_lists_everything_and_marks_what_is_registered(web):
    web.get = lambda url, params, headers: [
        {
            "slug": "c4kc-kits",
            "collection_title": "C4KC-KiTS",
            "cancer_types": ["Kidney Cancer"],
            "cancer_locations": ["Kidney"],
            "data_types": ["CT", "SEG"],
            "subjects": "210",
        },
        {"slug": "made-up", "collection_title": "Made &amp; Up", "subjects": 3},
    ]
    kits, other = api.discover("tcia", json=True, verbose=False)
    assert kits["integration"] == "curated" and kits["radget_dataset"] == ["c4kc_kits"]
    assert kits["patients"] == 210 and kits["fetch"] == "radget download c4kc_kits"
    assert other["integration"] == "discoverable" and other["title"] == "Made & Up"
    assert other["diseases"] == [] and set(kits) == set(other)
    assert [r["accession"] for r in api.discover("tcia", "kidney", json=True, verbose=False)] == [
        "c4kc-kits"
    ]
    left = api.discover("tcia", unregistered=True, json=True, verbose=False)
    assert [r["accession"] for r in left] == ["made-up"]


def test_a_word_is_looked_for_in_what_describes_a_collection_and_not_in_its_address(web):
    web.get = lambda url, params, headers: [
        {"slug": "made-up", "collection_title": "Made up", "cancer_types": ["Glioma"]},
        {"slug": "lidc", "collection_title": "Lung imaging", "cancer_types": ["Lung Cancer"]},
    ]
    for word in ("cancer", "imaging", "tcia", "discoverable"):
        rows = api.discover("tcia", word, json=True, verbose=False)
        assert [row["accession"] for row in rows] in ([], ["lidc"]), word
    (row,) = api.discover("tcia", ["glioma", "made"], json=True, verbose=False)
    assert row["accession"] == "made-up"


def test_aws_leaves_out_satellites_and_retired_entries(web):
    entries = [
        {"Slug": "ucsf-rmac", "Name": "UCSF RMaC", "Tags": ["Medical Imaging"]},
        {"Slug": "sky", "Name": "Sky", "Tags": ["imaging", "satellite imagery"]},
        {"Slug": "old", "Name": "Old", "Tags": ["radiology"], "Deprecated": True},
        {
            "Slug": "open-ct",
            "Name": "Open CT",
            "Tags": ["computed tomography"],
            "Resources": [{"ARN": "arn:aws:s3:::open-ct/data"}],
        },
    ]
    web.text = {collections.AWS_INDEX: "\n".join(json.dumps(e) for e in entries) + "\n"}
    rows = api.discover("aws", json=True, verbose=False)
    assert [r["accession"] for r in rows] == ["ucsf-rmac", "open-ct"]
    assert rows[0]["radget_dataset"] == ["ucsf_rmac"] and rows[1]["buckets"] == ["open-ct"]
    assert rows[1]["access"] is None  # the registry does not say, so neither does radget


def test_zenodo_asks_for_pages_of_25_and_stops_at_a_short_one(web):
    def answer(url, params, headers):
        page = int(params["page"])
        return {"hits": {"hits": [{"id": page * 100 + i} for i in range(25 if page == 1 else 2)]}}

    web.get = answer
    assert len(api.discover("zenodo", ["liver", "MRI"], json=True, verbose=False)) == 27
    asked = [params for _, _, params, _ in web.calls]
    assert [p["size"] for p in asked] == ["25", "25"] and asked[0]["q"] == '"liver" AND "MRI"'


def test_no_command_is_given_that_radget_would_refuse(web):
    record = {"id": 7, "metadata": {"title": "MRI", "access_right": "restricted"}}
    web.get = lambda url, params, headers: {"hits": {"hits": [record]}}
    (row,) = api.discover("zenodo", "MRI", json=True, verbose=False)
    assert row["access"] == "request" and row["fetch"] is None
    known = collections.registered(DATASETS.values())
    assert known["tcia", "nsclc-cetuximab"] == ["nsclc_cetuximab"]
    assert collections._command(DATASETS["nsclc_cetuximab"]) == "radget info nsclc_cetuximab"
    assert collections._command(DATASETS["kits23"]) == "radget download kits23"


def test_an_index_of_another_kind_is_an_error_not_a_crash(web, monkeypatch):
    for text in ("<html>", "[1]"):
        monkeypatch.setattr(collections.http, "get_text", lambda *a, text=text, **k: text)
        with pytest.raises(RadgetError, match="AWS registry"):
            api.discover("aws", verbose=False)


def test_hugging_face_says_which_repositories_are_gated(web):
    web.get = lambda url, params, headers: [
        {"id": "neheller/KiTS-Challenge-Imaging", "sha": "a" * 40, "gated": False},
        {"id": "x/closed", "gated": "manual", "cardData": {"license": "mit"}},
    ]
    kits, closed = api.discover("huggingface", "kits", json=True, verbose=False)
    assert set(kits["radget_dataset"]) == {"kits23", "knight"} and kits["access"] == "open"
    assert (closed["access"], closed["licence"]) == ("request", "mit")


@pytest.mark.parametrize("repository", ["huggingface", "zenodo"])
def test_a_repository_of_everything_needs_a_word(repository):
    with pytest.raises(RadgetError, match="give at least one word"):
        api.discover(repository, verbose=False)


def test_an_unknown_repository_and_a_malformed_answer_are_errors(web):
    with pytest.raises(RadgetError, match="unknown repository"):
        api.discover("picasa", verbose=False)
    web.get = lambda url, params, headers: {"error": "x"}
    for repository in ("zenodo", "huggingface"):
        with pytest.raises(RadgetError, match="with a list"):
            api.discover(repository, "liver", verbose=False)


def test_idc_is_listed_from_the_installed_index():
    pytest.importorskip("idc_index_data")
    rows = {r["accession"]: r for r in api.discover("idc", json=True, verbose=False)}
    assert rows["tcga_kirc"]["radget_dataset"] == ["tcga_kirc"]
    registered = {ds.accession for ds in DATASETS.values() if ds.source == "idc"}
    assert registered <= set(rows)


# --- check ----------------------------------------------------------------------------------------


def test_check_refuses_what_radget_does_not_download_and_unaccepted_terms():
    with pytest.raises(RadgetError, match="nothing to check"):
        api.check("lund_probe", verbose=False)
    with pytest.raises(LicenceNotAccepted):
        api.check(["c4kc_kits", "kits23"], verbose=False)


def test_the_new_functions_are_in_the_package():
    assert radget.discover is api.discover and radget.check is api.check


def test_a_name_that_no_dataset_documents_is_answered_with_those_that_are(caplog):
    assert api.search(endpoint="OSS", phase="artrial", json=True) == []
    assert "no registered dataset documents the endpoint 'OSS': it is one of " in caplog.text
    assert "the phase 'artrial': it is one of arterial, " in caplog.text
    caplog.clear()
    found = {row["radget_dataset"] for row in api.search(phase="noncontrast", json=True)}
    assert found == {
        ds.dataset_id
        for ds in registry.load().values()
        if ds.facts and {"noncontrast", "precontrast"} & set(ds.facts.phases)
    }
    assert "no registered dataset documents" not in caplog.text
    with pytest.raises(RadgetError, match=r"did you mean .*kidney-cancer"):
        api.search(disease="kidny")


@pytest.mark.parametrize(
    ("asked", "dataset"),
    [
        ("portal venous", "plc_cect"),
        ("venous", "colorectal_liver_metastases"),
        ("nephrographic", "kits23"),
        ("nephrogenic", "kits23"),
        ("arterial", "kits23"),
        ("non-contrast", "c4kc_kits"),
        ("non_contrast", "c4kc_kits"),
        ("Pre-contrast", "waw_tace_2"),
        ("unenhanced", "c4kc_kits"),
    ],
)
def test_a_phase_is_found_by_any_of_its_usual_names(asked, dataset):
    assert dataset in ids(phase=asked)
    assert "waw_tace_2" not in ids(phase="venous") and "kits23" not in ids(phase="venous")
