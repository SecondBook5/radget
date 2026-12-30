"""The dataset registry (src/radget/registry/ and data/datasets.toml)."""

import re
import textwrap
from pathlib import Path

import pytest

from radget import registry as rg
from radget.errors import ConfigError
from tests import site_helpers

# The groups build_manifest.py hard-coded for NLST before a registry existed.
OLD_NLST_GROUPS = {
    "ct": "Modality = 'CT' AND analysis_result_id IS NULL",
    "pathology": "Modality = 'SM' AND analysis_result_id IS NULL",
    "expert": "analysis_result_id IN ('lidc_annot_nlst501', 'nlstseg', 'nlst_sybil')",
    "ai": "analysis_result_id IN ('totalsegmentator_ct_segmentations', 'nnu_net_bpr_annotations', "
    "'bamf_aimi_annotations')",
}
LUNG = {
    "tcga_luad",
    "tcga_lusc",
    "cptac_luad",
    "cptac_lscc",
    "nsclc_radiomics",
    "nsclc_radiomics_genomics",
    "nsclc_radiogenomics",
    "lidc_idri",
    "rider_lung_ct",
    "4d_lung",
}
WITH_SLIDES = {"tcga_luad", "tcga_lusc", "cptac_luad", "cptac_lscc"}

DATA_ROOT = f"{site_helpers.DRIVE}/data/cohorts"
ROOT_LINE = f'root = "{DATA_ROOT}"'

MINIMAL = """
schema_version = 1
[defaults]
root = "/data/cohorts"
shards = 2
[releases]
idc = "v25"
[datasets.lungfake]
title = "Lung fake"
summary = "Made up."
source = "idc"
accession = "lungfake"
modalities = ["CT", "PT"]
body_regions = ["chest"]
licence = "CC BY 4.0"
citation = "Made up."
download = ["ct", "pt"]
[datasets.lungfake.groups]
ct = { modalities = ["CT"] }
pt = { modalities = ["PT"] }
pathology = { modalities = ["SM"] }
expert = { analysis_results = ["dicom_fake_nodules"] }
""".replace('root = "/data/cohorts"', ROOT_LINE)


@pytest.fixture
def write(tmp_path):
    def _write(text):
        p = tmp_path / f"datasets_{len(list(tmp_path.iterdir()))}.toml"
        p.write_text(textwrap.dedent(text), encoding="utf-8")  # as radget reads a registry
        return p

    return _write


def test_nlst_entry_reproduces_the_original_settings(site):
    d = rg.get(
        "nlst"
    )  # at a site that downloaded NLST before radget had one layout (its site file says so)
    assert (d.release, d.layout, d.shards, d.download) == (
        "v25",
        "legacy_nlst",
        40,
        ("ct", "pathology", "expert"),
    )
    assert {g.name: g.condition() for g in d.groups} == OLD_NLST_GROUPS
    assert d.group_names == list(OLD_NLST_GROUPS)  # CASE order
    assert d.analysis_groups == {"expert", "ai"}
    assert d.legacy["data_root"].as_posix() == f"{site_helpers.NLST}/inputs/dicom"
    assert d.extras == {
        "tcia_pins": "nlst_tcia_files.tsv",
        "clinical": "package-nlst-780.2021-05-28.zip",
    }


def test_the_bundled_registry_names_no_site():
    datasets = rg.load()
    assert {str(d.default_root) for d in datasets.values()} == {str(Path.home() / "radget_data")}
    assert {d.layout for d in datasets.values()} == {"standard"} and not any(
        d.legacy for d in datasets.values()
    )
    nlst = datasets[
        "nlst"
    ]  # the same dataset as at a site that keeps its older folders, in the standard layout
    assert (nlst.shards, nlst.download, nlst.group_names) == (
        40,
        ("ct", "pathology", "expert"),
        list(OLD_NLST_GROUPS),
    )
    assert rg.settings()[0] == Path.home() / "radget_data"


def test_a_site_file_sets_the_root_and_the_folders_of_a_dataset_it_already_holds(site, monkeypatch):
    datasets = rg.load()
    assert {d.default_root.as_posix() for d in datasets.values()} == {site_helpers.ROOT}
    assert [d.dataset_id for d in datasets.values() if d.layout != "standard"] == ["nlst"]
    assert datasets["nlst"].legacy == {
        "data_root": Path(f"{site_helpers.NLST}/inputs/dicom"),
        "manifest_root": Path(f"{site_helpers.NLST}/manifest"),
        "logs": Path(f"{site_helpers.NLST}/logs"),
    }
    assert rg.settings()[0].as_posix() == site_helpers.ROOT
    with_site = datasets["tcga_luad"].registry_sha256
    elsewhere = f"{site_helpers.DRIVE}/elsewhere"
    monkeypatch.setenv("RADGET_ROOT", elsewhere)  # one run's root still wins over the site's
    assert rg.get("tcga_luad").default_root.as_posix() == elsewhere
    monkeypatch.delenv("RADGET_SITE")
    assert (
        rg.get("tcga_luad").registry_sha256 != with_site
    )  # a card records that a site file was in force


@pytest.mark.parametrize(
    ("text", "fragment"),
    [
        ('[datasets.not_registered]\nlayout = "standard"\n', "'not_registered'"),
        ('[datasets.nlst]\nlicence = "mine"\n', "may only set"),
        ('[releases]\nidc = "v26"\n', "may only hold"),
        ('[defaults]\nroot = "relative/folder"\n', "absolute path"),
        ("not toml at all [", "cannot read the site file"),
    ],
)
def test_a_site_file_can_only_place_data_not_redefine_datasets(
    tmp_path, monkeypatch, text, fragment
):
    monkeypatch.setenv("RADGET_SITE", str(site_helpers.write(tmp_path / "site.toml", text)))
    with pytest.raises(ConfigError) as e:
        rg.load()
    assert fragment in str(e.value)
    monkeypatch.setenv("RADGET_SITE", str(tmp_path / "missing.toml"))
    with pytest.raises(ConfigError, match="cannot read the site file"):
        rg.settings()


def test_lung_collections_keep_their_groups_and_turn_slides_on():
    datasets = rg.load()
    assert set(datasets) >= LUNG
    for did in LUNG:
        d = datasets[did]
        assert d.source == "idc" and d.layout == "standard"
        originals = {g.name for g in d.groups if not g.is_analysis}
        assert set(d.download) == originals, (
            did
        )  # every original modality, slides included where present
        assert ("pathology" in d.download) == (did in WITH_SLIDES)
        assert not any(d.group(g).is_analysis for g in d.download)
        assert 1 <= d.shards <= 4


# The cohorts of IDC v25 (idc-index-data 25.0.5), by the letters after the programme's prefix.
TCGA_NAMES = (
    "acc blca brca cesc chol coad dlbc esca gbm hnsc kich kirc kirp lgg lihc luad lusc meso ov paad pcpg prad read "
    "sarc skcm stad tgct thca thym ucec ucs uvm"
)
TCGA_SLIDES_ONLY = "acc chol dlbc gbm hnsc lgg meso paad pcpg skcm tgct thym ucs uvm"
TCGA = {"tcga_" + x for x in TCGA_NAMES.split()}
SLIDES_ONLY = {"tcga_" + x for x in TCGA_SLIDES_ONLY.split()}
CPTAC_NAMES = "aml brca ccrcc cm coad gbm hnscc lscc luad ov pda sar stad ucec"
CPTAC = {"cptac_" + x for x in CPTAC_NAMES.split()}
SLIDES_ONLY |= {"cptac_brca", "cptac_coad", "cptac_gbm", "cptac_hnscc", "cptac_ov"}
NOT_FETCHED = {
    "tcga_gbm",
    "tcga_lgg",
    "tcga_hnsc",
    "cptac_gbm",
    "cptac_hnscc",
    "cptac_lscc",
    "cptac_stad",
    "cptac_cm",
}
COHORTS = TCGA | CPTAC


def test_cohorts_are_registered_like_the_lung_ones():
    datasets = rg.load()
    assert (len(TCGA), len(CPTAC), len(COHORTS)) == (32, 14, 46) and set(datasets) >= COHORTS
    for did in sorted(COHORTS):
        d = datasets[did]
        assert (d.source, d.accession, d.layout, d.release) == ("idc", did, "standard", "v25"), did
        originals = [g for g in d.groups if not g.is_analysis]
        for g in originals:
            assert len(g.modalities) == 1, did
            assert g.name == (
                "pathology" if g.modalities == ("SM",) else g.modalities[0].lower()
            ), did
        assert list(d.download) == [g.name for g in originals], did
        assert list(d.modalities) == [g.modalities[0] for g in originals], did
        assert (did in SLIDES_ONLY) == (d.download == ("pathology",)), did
        if did in SLIDES_ONLY:
            assert d.body_regions == (), did
        assert bool(d.not_fetched) == (did in NOT_FETCHED), did
        assert any(doi.lower() in d.citation.lower() for doi in d.dois), did
        assert "radiology collection [Data set]" not in d.citation, did


def test_every_tcga_cohort_has_its_gdc_project():
    datasets = rg.load()
    types = datasets["tcga_luad"].companions[0].data_types
    assert len(types) == 7
    for did in sorted(TCGA):
        gdc = [c for c in datasets[did].companions if c.source == "gdc"]
        assert [(c.accession, c.data_types) for c in gdc] == [("TCGA-" + did[5:].upper(), types)], (
            did
        )
        assert datasets[did].companions[0].source == "gdc", did
        assert gdc[0].papers == datasets["tcga_luad"].companions[0].papers, did


def test_cptac_cohorts_link_to_the_gdc_and_the_pdc():
    datasets = rg.load()
    assert (
        "pathology" not in datasets["cptac_stad"].group_names
    )  # its slides are only an Aspera package at TCIA
    types = datasets["cptac_luad"].companions[0].data_types
    for did in sorted(CPTAC):
        gdc = [c for c in datasets[did].companions if c.source == "gdc"]
        pdc = [c for c in datasets[did].companions if c.source == "pdc"]
        if (
            did == "cptac_sar"
        ):  # none of its imaging patients is a GDC case, and the PDC has no study of it
            assert not gdc and not pdc
            continue
        assert len(gdc) == 1 and gdc[0].accession in ("CPTAC-2", "CPTAC-3"), did
        assert gdc[0].filters and gdc[0].data_types == types, did
        assert len(pdc) <= 2 and all(c.data_categories == ("Protein Assembly",) for c in pdc), did
        assert all(c.papers and c.papers == pdc[0].papers == gdc[0].papers for c in pdc), did
    filters = [c.filters for d in CPTAC for c in datasets[d].companions if c.source == "gdc"]
    assert len(set(filters)) == len(filters)  # no two cohorts select the same cases
    assert not [
        c for c in datasets["cptac_cm"].companions if c.source == "pdc"
    ]  # its PDC study names no paper


# The collections of IDC v25 that carry bamf_aimi_annotations, as the IDC index lists them (2026-12-08).
BAMF_COLLECTIONS = {
    "acrin_nsclc_fdg_pet",
    "anti_pd_1_lung",
    "colorectal_liver_metastases",
    "cptac_ccrcc",
    "duke_breast_cancer_mri",
    "hcc_tace_seg",
    "lung_pet_ct_dx",
    "nlst",
    "nsclc_radiogenomics",
    "prostate_mri_us_biopsy",
    "prostatex",
    "qin_breast",
    "qin_lung_ct",
    "rider_lung_pet_ct",
    "spie_aapm_lung_ct_challenge",
    "tcga_kich",
    "tcga_kirc",
    "tcga_kirp",
    "tcga_lihc",
    "tcga_luad",
    "tcga_lusc",
    "upenn_gbm",
}
# Those registered for that reason (2026-12-08), and the number of files of each one's TCIA page; the pages of
# anti_pd_1_lung, qin_lung_ct and rider_lung_pet_ct hold none.
BAMF_WITH_TCIA_FILES = {
    "acrin_nsclc_fdg_pet": 2,
    "colorectal_liver_metastases": 1,
    "duke_breast_cancer_mri": 9,
    "hcc_tace_seg": 1,
    "lung_pet_ct_dx": 2,
    "prostate_mri_us_biopsy": 2,
    "prostatex": 1,
    "qin_breast": 1,
    "spie_aapm_lung_ct_challenge": 2,
    "upenn_gbm": 7,
}
BAMF_ADDED = set(BAMF_WITH_TCIA_FILES) | {"anti_pd_1_lung", "qin_lung_ct", "rider_lung_pet_ct"}
ASPERA_ONLY = {"duke_breast_cancer_mri", "prostate_mri_us_biopsy", "prostatex", "upenn_gbm"}


# The TCIA pages that hold files for one cohort alone (its collection page, or an analysis result related to
# that collection only), as enumerated on 2026-12-01; tests/sources/test_tcia_files_live.py asks TCIA again.
COHORT_TCIA_PAGES = {
    "cptac_aml": {"cptac-aml"},
    "cptac_ccrcc": {"cptac-ccrcc-tumor-annotations"},
    "cptac_hnscc": {"cptac-hnscc-tumor-annotations"},
    "cptac_pda": {"cptac-pda-tumor-annotations"},
    "cptac_ucec": {"cptac-ucec-tumor-annotations"},
    "tcga_brca": {"tcga-breast-radiogenomics"},
    "tcga_gbm": {"gbm-mr-ner-outcomes", "tcga-gbm-qi-radiogenomics", "tcga-gbm-radiogenomics"},
    "tcga_kirc": {"tcga-kirc-radiogenomics"},
    "tcga_lgg": {"tcga-lgg-mask"},
    "tcga_ov": {"tcga-ov-proteogenomics", "tcga-ov-radiogenomics"},
}
LUNG_CLINICAL = (
    "nsclc_radiomics",
    "nsclc_radiomics_genomics",
    "nsclc_radiogenomics",
    "lidc_idri",
    "mediastinal_lymph_node_seg",
)
TCIA_PAGES = {
    **COHORT_TCIA_PAGES,
    "midrc_ricord_1a": {"midrc-ricord-1a"},
    "midrc_ricord_1b": {"midrc-ricord-1b"},
    "covid_19_ny_sbu": {"covid-19-ny-sbu"},
    "c4kc_kits": {"c4kc-kits"},
    "psma_pet_ct_lesions": {"psma-pet-ct-lesions"},
    **{did: {did.replace("_", "-")} for did in BAMF_WITH_TCIA_FILES},
    "lung_fused_ct_pathology": {"lung-fused-ct-pathology"},
    "brain_mets_lung_mri_path_segs": {"brain-mets-lung-mri-path-segs"},
    # the clinical tables of five lung collections (2026-12-17)
    **{did: {did.replace("_", "-")} for did in LUNG_CLINICAL},
}


def test_cohorts_carry_the_tcia_pages_that_are_theirs_alone():
    datasets = rg.load()
    found = {
        did: {c.accession for c in d.companions if c.source == "tcia_files"}
        for did, d in datasets.items()
        if did in COHORTS and any(c.source == "tcia_files" for c in d.companions)
    }
    assert found == COHORT_TCIA_PAGES
    slugs = [s for pages in found.values() for s in pages]
    assert len(slugs) == len(set(slugs)) == 13  # a page belongs to one cohort
    for did in found:
        comps = datasets[did].companions
        assert comps[-1].source == "tcia_files", did  # after the cohort's GDC and PDC companions
        assert all(
            c.files and not c.confirm and c.dois for c in comps if c.source == "tcia_files"
        ), did
    # 24 cohort + 3 RICORD + 28 of the collections BAMF-AIMI annotates + 2 of the collections with Aspera packages
    # + the clinical tables of 5 lung collections and the 3 other files of their pages + 2 of COVID-19-NY-SBU
    # + the clinical tables of C4KC-KiTS and PSMA-PET-CT-Lesions
    assert sum(len(c.files) for d in datasets.values() for c in d.companions) == 69


def test_covid_19_ny_sbu_fetches_ct_and_pet_and_pins_its_clinical_files():
    d = rg.load()["covid_19_ny_sbu"]
    assert (d.source, d.accession, d.layout, d.release) == (
        "idc",
        "covid_19_ny_sbu",
        "standard",
        "v25",
    )
    assert tuple(d.download) == ("ct", "pt") and not d.confirm and d.licence == "CC BY 4.0"
    originals = {g.name: tuple(g.modalities) for g in d.groups if not g.is_analysis}
    assert originals == {m.lower(): (m,) for m in ("CT", "PT", "CR", "DX", "MR", "NM", "OT", "SR")}
    (comp,) = d.companions
    assert (comp.source, comp.accession) == ("tcia_files", "covid-19-ny-sbu") and not comp.confirm
    assert [f.name for f in comp.files] == [
        "deidentified_overlap_tcia.csv.cleaned.csv_20210806.csv",
        "deidentified_overlap_tcia.csv.cleaned.csv.template_20210806.csv",
    ]
    assert all(f.bytes and len(f.sha256) == 64 for f in comp.files) and comp.dois == d.dois


def test_ricord_carries_its_tcia_page_files_under_a_confirmation():
    datasets = rg.load()
    for did, files in (("midrc_ricord_1a", 2), ("midrc_ricord_1b", 1)):
        d = datasets[did]
        assert (
            d.source == "idc" and d.accession == did and d.confirm and tuple(d.download) == ("ct",)
        )
        (comp,) = d.companions
        assert comp.source == "tcia_files" and comp.accession == did.replace("_", "-")
        assert comp.confirm and comp.dois and len(comp.files) == files
        assert all(f.bytes and len(f.sha256) == 64 for f in comp.files)


def test_every_collection_bamf_aimi_annotates_is_registered_with_it_off():
    datasets = rg.load()
    with_bamf = {
        did
        for did, d in datasets.items()
        if any("bamf_aimi_annotations" in g.analysis_results for g in d.groups)
    }
    assert (
        with_bamf == BAMF_COLLECTIONS and len(BAMF_ADDED) == 13 and BAMF_ADDED <= BAMF_COLLECTIONS
    )
    for did in with_bamf:
        d = datasets[did]
        assert not any(
            "bamf_aimi_annotations" in d.group(g).analysis_results for g in d.download
        ), did
        assert "bamf_aimi_annotations" in d.group("ai").analysis_results, did


def test_the_collections_bamf_aimi_annotates_are_registered_like_the_lung_ones():
    datasets = rg.load()
    for did in sorted(BAMF_ADDED):
        d = datasets[did]
        assert (d.source, d.accession, d.layout, d.release) == ("idc", did, "standard", "v25"), did
        originals = [g for g in d.groups if not g.is_analysis]
        for g in originals:
            assert len(g.modalities) == 1 and g.name == g.modalities[0].lower(), did
        assert list(d.download) == [g.name for g in originals], (
            did
        )  # every original modality, nothing else
        assert list(d.modalities) == [g.modalities[0] for g in originals], did
        assert d.body_regions and any(doi.lower() in d.citation.lower() for doi in d.dois), did
        assert 1 <= d.shards <= 2, did
        assert bool(d.confirm) == (did == "duke_breast_cancer_mri"), did
        assert bool(d.not_fetched) == (did in ASPERA_ONLY), (
            did
        )  # parts TCIA publishes only as Aspera packages
        comps = d.companions
        if did not in BAMF_WITH_TCIA_FILES:
            assert comps == (), did
            continue
        (comp,) = comps
        assert comp.source == "tcia_files" and comp.accession == did.replace("_", "-"), did
        assert len(comp.files) == BAMF_WITH_TCIA_FILES[did] and all(
            len(f.sha256) == 64 for f in comp.files
        ), did
        assert bool(comp.confirm) == bool(d.confirm) and comp.dois == d.dois[:1], did


def test_two_lung_collections_bring_their_slides_as_aspera_packages():
    fused, mets = rg.get("lung_fused_ct_pathology"), rg.get("brain_mets_lung_mri_path_segs")
    assert (fused.source, fused.accession, fused.release) == (
        "idc",
        "lung_fused_ct_pathology",
        "v25",
    )
    assert list(fused.download) == ["ct", "fusion", "seg"] == fused.group_names
    tables, slides = fused.companions
    assert (tables.source, slides.source) == ("tcia_files", "tcia_aspera")
    assert slides.packages == (
        rg.Package("Annotated Whole Slide Pathology Images", 319, 23198072797),
    )
    assert (mets.source, mets.accession) == ("tcia_aspera", "brain-mets-lung-mri-path-segs")
    assert list(mets.download) == ["mri", "pathology"] == mets.group_names
    assert [(p.files, p.bytes) for g in mets.groups for p in g.packages] == [
        (422, 651423559),
        (111, 19984681802),
    ]
    (table,) = mets.companions
    assert table.source == "tcia_files" and table.accession == mets.accession
    for d in (fused, mets):
        assert not d.confirm and not any(c.confirm for c in d.companions)  # CC BY
        assert all(c.dois == d.dois[:1] and c.citation == d.citation for c in d.companions)


def test_every_dataset_has_licence_citation_and_verified_papers():
    from radget.citations import REFERENCES

    for d in rg.load().values():
        assert d.licence and d.citation
        for pmid in [*d.papers, *[p for c in d.companions for p in c.papers]]:
            assert f"pubmed:{pmid}" in REFERENCES, (
                f"{d.dataset_id}: PubMed {pmid} has no verified record"
            )


def test_restrictive_licences_ask_for_confirmation():
    """A non-commercial or no-derivatives licence, or none stated, is fetched only after the user confirms it."""
    restrictive = re.compile(r"\bN[CD]\b|non-commercial|no licence", re.I)
    for d in rg.load().values():
        if restrictive.search(d.licence.split(";")[0]):
            assert d.confirm, f"{d.dataset_id}: {d.licence!r} has no confirm"


def test_companions():
    datasets = rg.load()
    want = {
        "nsclc_radiogenomics": {("geo", "GSE103584"), ("tcia_files", "nsclc-radiogenomics")},
        "nsclc_radiomics_genomics": {
            ("geo", "GSE58661"),
            ("tcia_files", "nsclc-radiomics-genomics"),
        },
        "tcga_luad": {("gdc", "TCGA-LUAD")},
        "tcga_lusc": {("gdc", "TCGA-LUSC")},
        "cptac_luad": {
            ("gdc", "CPTAC-3"),
            ("pdc", "PDC000153"),
            ("pdc", "PDC000149"),
            ("hosted", "idc-v25-cptac-luad-clinical"),
        },
        "cptac_lscc": {
            ("gdc", "CPTAC-3"),
            ("pdc", "PDC000234"),
            ("pdc", "PDC000232"),
            ("hosted", "idc-v25-cptac-lscc-clinical"),
        },
    }
    for did, comps in want.items():
        assert {(c.source, c.accession) for c in datasets[did].companions} == comps
    geo = datasets["nsclc_radiomics_genomics"].companions[0]
    assert (geo.link_field, geo.link_pattern) == (
        "supplementary_file",
        r"_([A-Za-z0-9-]+)\.CEL\.gz$",
    )


def test_coltea_and_msk_mind():
    d = rg.get("coltea")
    assert d.source == "direct" and d.archive.gdrive_id == "1wCqysjTuuKbwx05qFheXU_oiCTDv80Ai"
    assert d.archive.sha256 == "2895e8d0298dfa60195b9d3a169bb74f69846fa0662b81408f65836dd93b1580"
    assert d.archive.bytes == 10478163889
    m = rg.get("msk_mind")
    assert m.source == "synapse" and m.accession == "syn26642505"
    assert {g.parent for g in m.groups} == {"syn26722571"}


def test_defaults_and_settings(write):
    p = write(MINIMAL)
    d = rg.get("lungfake", p)
    assert (d.shards, d.release, d.default_root.as_posix()) == (2, "v25", DATA_ROOT)
    assert d.group_names == ["ct", "pt", "pathology", "expert"]
    assert d.select_groups(None) == ["ct", "pt"]
    assert d.select_groups("all") == d.group_names
    assert d.select_groups("ct, pathology") == ["ct", "pathology"]
    with pytest.raises(ConfigError, match=r"unknown group\(s\): \['sm'\]"):
        d.select_groups("ct,sm")
    root, releases = rg.settings(p)
    assert (root.as_posix(), releases) == (DATA_ROOT, {"idc": "v25"})


WITH_NOT_FETCHED = (
    'download = ["ct", "pt"]\nnot_fetched = ["Slides: only at TCIA, as an Aspera package."]'
)


def test_not_fetched_is_a_list_of_sentences(write):
    d = rg.get("lungfake", write(MINIMAL.replace('download = ["ct", "pt"]', WITH_NOT_FETCHED)))
    assert d.not_fetched == ("Slides: only at TCIA, as an Aspera package.",)
    assert rg.get("lungfake", write(MINIMAL)).not_fetched == ()
    for bad in ('not_fetched = "Slides"', 'not_fetched = [" "]'):
        text = MINIMAL.replace('download = ["ct", "pt"]', 'download = ["ct", "pt"]\n' + bad)
        with pytest.raises(ConfigError, match="not_fetched"):
            rg.load(write(text))


def test_the_root_and_releases_are_read_from_a_registry_in_utf8(write):
    """The bundled one holds letters that the code page of a Windows system lacks."""
    path = write(MINIMAL.replace('title = "Lung fake"', 'title = "\u00c1d\u00e1m"'))
    root, releases = rg.settings(path)
    assert (root.as_posix(), releases) == (DATA_ROOT, {"idc": "v25"})


def test_root_from_the_environment(write, monkeypatch):
    elsewhere = f"{site_helpers.DRIVE}/elsewhere"
    monkeypatch.setenv("RADGET_ROOT", elsewhere)
    assert rg.get("lungfake", write(MINIMAL)).default_root.as_posix() == elsewhere


def test_several_modalities_in_one_group(write):
    g = rg.get(
        "lungfake",
        write(
            MINIMAL.replace('pt = { modalities = ["PT"] }', 'pt = { modalities = ["PT", "NM"] }')
        ),
    )
    assert g.groups[1].condition() == "Modality IN ('PT', 'NM') AND analysis_result_id IS NULL"


@pytest.mark.parametrize(
    ("old", "new", "fragment"),
    [
        ("expert = {", "derived = {", "expert or ai"),
        (
            'pt = { modalities = ["PT"] }',
            'ai = { modalities = ["PT"] }',
            "kept for analysis results",
        ),
        (
            'pathology = { modalities = ["SM"] }',
            'pathology = { modalities = ["SM", "XC"] }',
            "group of its own",
        ),
        (
            'pt = { modalities = ["PT"] }',
            'pt = { modalities = ["PT", "CT"] }',
            "CT is in both ct and pt",
        ),
        ('download = ["ct", "pt"]', 'download = ["ct", "mr"]', "not defined: ['mr']"),
        ("download =", 'downlaod = ["ct"]\ndownload =', "unknown keys ['downlaod']"),
        (ROOT_LINE, 'root = "cohorts"', "absolute path"),
        ('idc = "v25"', 'idc = "v 25"', "[releases]"),
        ("shards = 2", "shards = 0", "shards"),
        (
            'ct = { modalities = ["CT"] }',
            'ct = { modalities = ["CT"], analysis_results = ["x"] }',
            "exactly one of",
        ),
        ('"dicom_fake_nodules"', '"x\'; DROP"', "malformed"),
        ('["PT"] }', '["pt"] }', "malformed"),
        ('source = "idc"', 'source = "ftp"', "source must be one of"),
        ('licence = "CC BY 4.0"', 'licence = ""', "needs licence"),
        ("schema_version = 1", "schema_version = 2", "schema_version"),
        ('body_regions = ["chest"]\n', "", "needs body_regions"),
        (
            'ct = { modalities = ["CT"] }',
            'ct = { modalities = ["CT"], files = ["*"] }',
            "exactly one of",
        ),
    ],
)
def test_rejects(write, old, new, fragment):
    with pytest.raises(ConfigError) as e:
        rg.load(write(MINIMAL.replace(old, new, 1)))
    assert fragment in str(e.value)


def test_rejects_companions_and_archives(write):
    comp = (
        '\n[[datasets.lungfake.companions]]\nsource = "gdc"\naccession = "TCGA-X"\ntitle = "t"\nlicence = "l"\n'
        'citation = "c"\n'
    )
    with pytest.raises(ConfigError, match="data_types"):
        rg.load(write(MINIMAL + comp))
    geo = (
        comp.replace('"gdc"', '"geo"').replace("TCGA-X", "GSE1")
        + 'folders = ["matrix"]\nlink = { field = "title", pattern = "(a)(b)" }\n'
    )
    with pytest.raises(ConfigError, match="exactly one group"):
        rg.load(write(MINIMAL + geo))
    zeros = "0" * 64
    archive = f'\n[datasets.lungfake.archive]\nurl = "https://x"\nfile_name = "a.zip"\nsha256 = "{zeros}"\nbytes = 1\n'
    with pytest.raises(ConfigError, match="direct dataset"):
        rg.load(write(MINIMAL + archive))


SHA = "ab" * 32
TCIA_FILES = f"""
[[datasets.lungfake.companions]]
source = "tcia_files"
accession = "lungfake-radiogenomics"
title = "t"
licence = "CC BY 3.0"
citation = "c"
files = [{{ name = "features.xlsx", bytes = 12, sha256 = "{SHA}" }}]
"""


def test_tcia_files_companions_pin_their_files(write):
    c = rg.get("lungfake", write(MINIMAL + TCIA_FILES)).companions[0]
    assert (c.source, c.accession, c.patterns) == ("tcia_files", "lungfake-radiogenomics", ())
    assert c.files == (rg.PinnedFile("features.xlsx", 12, SHA),)
    with_terms = rg.get(
        "lungfake", write(MINIMAL + TCIA_FILES + 'confirm = "non-commercial use only"\n')
    )
    assert with_terms.companions[0].confirm == "non-commercial use only"


@pytest.mark.parametrize(
    ("old", "new", "fragment"),
    [
        (
            f'files = [{{ name = "features.xlsx", bytes = 12, sha256 = "{SHA}" }}]\n',
            "",
            "lists files",
        ),
        ('name = "features.xlsx"', 'name = "a/b.xlsx"', "plain file name"),
        ('name = "features.xlsx"', 'name = "a\\\\b.xlsx"', "plain file name"),
        ("bytes = 12", "bytes = 0", "bytes"),
        (f'sha256 = "{SHA}"', 'sha256 = "abc"', "64 lower-case hex"),
        (
            f'sha256 = "{SHA}" }}]',
            f'sha256 = "{SHA}" }}, {{ name = "features.xlsx", bytes = 1, sha256 = "{SHA}" }}]',
            "twice",
        ),
        ('accession = "lungfake-radiogenomics"', 'accession = "Lungfake-Radiogenomics"', "slug"),
        (
            'source = "tcia_files"',
            'source = "gdc"\ndata_types = ["x"]',
            "only goes with source = 'tcia_files'",
        ),
    ],
)
def test_rejects_malformed_tcia_files_companions(write, old, new, fragment):
    with pytest.raises(ConfigError) as e:
        rg.load(write(MINIMAL + TCIA_FILES.replace(old, new, 1)))
    assert fragment in str(e.value)


TWO_PINS = TCIA_FILES.replace(
    f'files = [{{ name = "features.xlsx", bytes = 12, sha256 = "{SHA}" }}]',
    f'files = [{{ name = "a.csv", bytes = 12, sha256 = "{SHA}" }}, '
    f'{{ name = "b.csv", bytes = 5, sha256 = "{SHA}" }}]',
)
MANUAL = """
[[datasets.lungfake.companions]]
source = "manual"
accession = "lungfake-table"
title = "t"
licence = "CC BY 4.0"
citation = "c"
origin = "ask the authors"
file_name = "a.csv"
"""
GDC = """
[[datasets.lungfake.companions]]
source = "gdc"
accession = "TCGA-X"
title = "t"
licence = "l"
citation = "c"
data_types = ["Clinical Supplement"]
"""


def test_clinical_names_the_files_of_a_companion(write):
    def clinical(extra, source=TWO_PINS):
        return rg.get("lungfake", write(MINIMAL + source + extra)).companions[0].clinical

    assert clinical('clinical = ["b.csv"]\n') == ("b.csv",)
    assert clinical("") is None  # the source's own rule
    assert clinical("clinical = []\n") == ()  # none of its files
    assert clinical('clinical = ["*.csv"]\n') == ("*.csv",)
    assert clinical('clinical = ["a.csv", "b.*"]\n') == ("a.csv", "b.*")
    assert clinical('clinical = ["a.csv"]\n', MANUAL) == ("a.csv",)


def test_a_companion_without_pinned_files_takes_any_clinical_name(write):
    for source in (GDC, GDC.replace('"gdc"', '"pdc"').replace("data_types", "data_categories")):
        got = rg.get("lungfake", write(MINIMAL + source + 'clinical = ["x.txt", "*.tsv"]\n'))
        assert got.companions[0].clinical == ("x.txt", "*.tsv")


@pytest.mark.parametrize(
    ("source", "clinical", "fragment"),
    [
        (TWO_PINS, '["c.csv"]', "not one of its pinned files"),
        (TWO_PINS, '["a.csv", "c.csv"]', "not one of its pinned files"),  # every entry must match
        (TWO_PINS, '["*.tsv"]', "not one of its pinned files"),  # a glob that matches none
        (TWO_PINS, '["A.csv"]', "not one of its pinned files"),  # case-sensitive
        (TWO_PINS, '["dir/a.csv"]', "malformed"),
        (MANUAL, '["b.csv"]', "not one of its pinned files"),
        (GDC, '["dir/a.txt"]', "malformed"),  # no folders, with or without pins
        (GDC, '[""]', "malformed"),
        (GDC, '["a.txt\\n"]', "malformed"),
        (GDC, '["a.txt", "a.txt"]', "twice"),
        (GDC, '"a.txt"', "list of strings"),
        (GDC, "[1]", "list of strings"),
    ],
)
def test_a_clinical_name_that_matches_no_pinned_file_is_refused(write, source, clinical, fragment):
    with pytest.raises(ConfigError, match="clinical") as e:
        rg.load(write(MINIMAL + source + f"clinical = {clinical}\n"))
    assert "[[datasets.lungfake.companions]] #1" in str(e.value)
    assert fragment in str(e.value)


def test_a_clinical_name_may_have_characters_a_glob_reads_as_a_class(write):
    pins = TCIA_FILES.replace("features.xlsx", "a[1].csv")
    got = rg.get("lungfake", write(MINIMAL + pins + 'clinical = ["a[1].csv"]\n'))
    assert got.companions[0].clinical == ("a[1].csv",)  # the exact name is enough


def test_nlsts_clinical_package_is_one_of_its_pins():
    from radget.sources import tcia_nlst

    package = rg.get("nlst").extras["clinical"]
    pins = tcia_nlst.read_pins(tcia_nlst.DATA / rg.get("nlst").extras["tcia_pins"])
    assert package == "package-nlst-780.2021-05-28.zip"
    assert package in {row["name"] for row in pins}


def test_unknown_dataset(write):
    with pytest.raises(ConfigError, match="'tcga_nope' is not in"):
        rg.get("tcga_nope", write(MINIMAL))


def test_zenodo_groups_take_file_names_or_patterns(write):
    zen = (
        MINIMAL.replace('source = "idc"', 'source = "zenodo"')
        .replace('accession = "lungfake"', 'accession = "123"')
        .split("[datasets.lungfake.groups]")[0]
        + '[datasets.lungfake.groups]\nct = { files = ["*.zip"] }\npt = { files = ["README.md"] }\n'
    )
    d = rg.get("lungfake", write(zen))
    assert [(g.name, g.files) for g in d.groups] == [("ct", ("*.zip",)), ("pt", ("README.md",))]
    with pytest.raises(ConfigError, match="needs files"):
        rg.load(write(zen.replace('{ files = ["*.zip"] }', '{ modalities = ["CT"] }')))
    assert (
        rg.get(
            "lungfake", write(zen.replace('body_regions = ["chest"]', "body_regions = []"))
        ).body_regions
        == ()
    )
    with pytest.raises(ConfigError, match="record id of one version"):
        rg.load(write(zen.replace('accession = "123"', 'accession = "zenodo.123"')))
