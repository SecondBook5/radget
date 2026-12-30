"""The registered tcia_files companions against TCIA's live site API (opt-in: RADGET_LIVE_TCIA=1).

The other tcia_files tests use recorded answers (tests/fixtures/tcia), and the registry pins each companion's
files as TCIA served them on 2026-12-01, so neither can notice a page that changed since. This one asks TCIA:
per cohort, the listing of each of its pages and one HEAD request per file, nothing downloaded. A file that is
new on a page, gone, or of another size makes it fail, as it would stop a manifest build. Run it before a
release and when a registered page is in doubt.
"""

import os
import shutil

import pytest

from radget import registry
from radget.cohort import manifests
from radget.cohort.clinical import CLINICAL_DATA
from radget.sources import tcia_aspera, tcia_files
from tests.test_registry import TCIA_PAGES

# The pinned files that TCIA's pages type as clinical data, per cohort, as checked live on 2026-12-17:
# the rule of radget.cohort.clinical takes these and no others.
CLINICAL_TODAY = {
    "c4kc_kits": {
        "C4KC-KiTS_Clinical-Data_Version-1.csv"
    },  # this and PSMA: checked live on 2026-12-30
    "psma_pet_ct_lesions": {"PSMA-PET-CT-Lesions-CLINICAL_v01_20251118.tsv"},
    "acrin_nsclc_fdg_pet": {
        "ACRIN-6668-NSCLC-FDG-PET-ACRIN-Data-TCIA-Anonymized-File-set-1.zip",
        "ACRIN-6668HB-NSCLC-FDG-PET-ACRIN-Data-TCIA-Anonymized-File-set-2.zip",
    },
    "brain_mets_lung_mri_path_segs": {
        "Brain-Mets-Lung-MRI-Path-Segs_Clinical_Data_2025_11_13.xlsx"
    },
    "colorectal_liver_metastases": {"Colorectal-Liver-Metastases-Clinical-data-April-2023.xlsx"},
    "covid_19_ny_sbu": {  # checked live on 2026-12-28: the table and the description of its columns
        "deidentified_overlap_tcia.csv.cleaned.csv_20210806.csv",
        "deidentified_overlap_tcia.csv.cleaned.csv.template_20210806.csv",
    },
    "cptac_aml": {"CPTAC-AML-Additional-Data-Elements_04142025.xlsx"},
    "duke_breast_cancer_mri": {"Clinical_and_Other_Features.xlsx"},
    "hcc_tace_seg": {"HCC-TACE-Seg_clinical_data-V2.xlsx"},
    "lidc_idri": {"tcia-diagnosis-data-2012-04-20.xls"},
    "lung_fused_ct_pathology": {"Lung-Fused-CT-Pathology-spreadsheet.xlsx"},
    "lung_pet_ct_dx": {"statistics-clinical-20201221.xlsx"},
    "mediastinal_lymph_node_seg": {"Mediastinal-Lymph-Node-SEG-VER1-CLINICAL-1.csv"},
    "midrc_ricord_1a": {"MIDRC-RICORD-1a-Clinical-Data-Jan-13-2021.xlsx"},
    "midrc_ricord_1b": {"MIDRC-RICORD-1b-Clinical-Data-Feb-2021.xlsx"},
    "nsclc_radiogenomics": {"NSCLCR01Radiogenomic_DATA_LABELS_2018-05-22_1500-shifted.csv"},
    "nsclc_radiomics": {"NSCLC-Radiomics-Lung1.clinical-version3-Oct-2019.csv"},
    "nsclc_radiomics_genomics": {"Lung3.metadata.xls"},
    "qin_breast": {"QIN-Breast_TreatmentResponse2014-12-16.xlsx"},
    "tcga_brca": {"brca-clinicalforwiki.xls"},
    "tcga_gbm": {"JainPoisson_2014_Radiology_Dataset.xlsx", "Gutman2012_Supp.xlsx"},
    "tcga_kirc": {"FullDataforAnalysis071714.csv"},
    "tcga_lgg": {"TCGA_clinical_INFO.csv"},
    "tcga_ov": {"2020_02_26_HGSOC_proteomics.csv", "ClinicalData101515.csv"},
    "upenn_gbm": {"UPENN-GBM_clinical_info_v2.1.csv"},
}

live = pytest.mark.skipif(
    os.environ.get("RADGET_LIVE_TCIA") != "1",
    reason="set RADGET_LIVE_TCIA=1 to ask TCIA's live site API",
)


@live
@pytest.mark.parametrize("did", sorted(TCIA_PAGES))
def test_a_cohorts_tcia_pages_still_hold_exactly_their_pinned_files(did, tmp_path):
    ds = registry.get(did)
    comps = [c for c in ds.companions if c.source == "tcia_files"]
    summary = tcia_files.build_manifest(ds, comps, tmp_path, release=tcia_files.current_release())
    rows = {
        (r["accession"], r["file_name"]): (int(r["bytes"]), r["sha256"])
        for r in manifests.rows(tmp_path, summary)
    }
    assert rows == {(c.accession, f.name): (f.bytes, f.sha256) for c in comps for f in c.files}


@live
@pytest.mark.parametrize("did", sorted(TCIA_PAGES))
def test_the_pinned_files_typed_clinical_data_are_these(did, tmp_path):
    ds = registry.get(did)
    comps = [c for c in ds.companions if c.source == "tcia_files"]
    summary = tcia_files.build_manifest(ds, comps, tmp_path, release=tcia_files.current_release())
    pinned = {f.name for c in comps for f in c.files}
    typed = {
        r["file_name"]
        for r in manifests.rows(tmp_path, summary)
        if r["file_name"] in pinned and CLINICAL_DATA.search(r["group"])
    }
    assert typed == CLINICAL_TODAY.get(did, set())


def test_every_cohort_with_clinical_data_today_is_covered():  # offline: a cohort the registry lacks would never be checked
    assert set(CLINICAL_TODAY) <= set(TCIA_PAGES)


@live
@pytest.mark.skipif(
    shutil.which("ascli") is None, reason="listing an IBM Aspera package needs IBM's ascli"
)
@pytest.mark.parametrize("did", ["brain_mets_lung_mri_path_segs", "lung_fused_ct_pathology"])
def test_a_datasets_tcia_page_still_holds_exactly_its_aspera_packages(did, tmp_path):
    ds = registry.get(did)
    release = tcia_aspera.current_release()
    if ds.source == "tcia_aspera":
        summary = tcia_aspera.build_images(
            ds, tmp_path, groups=ds.group_names, shards=1, release=release
        )
    else:
        comps = [c for c in ds.companions if c.source == "tcia_aspera"]
        summary = tcia_aspera.build_manifest(ds, comps, tmp_path, release=release)
    assert summary["objects"] == len(list(manifests.rows(tmp_path, summary)))


def test_every_registered_dataset_with_aspera_packages_is_covered():  # offline, as below
    assert {
        d.dataset_id
        for d in registry.load().values()
        if "tcia_aspera" in (d.source, *(c.source for c in d.companions))
    } == {"brain_mets_lung_mri_path_segs", "lung_fused_ct_pathology"}


def test_every_registered_tcia_files_companion_is_covered():  # offline: a new companion needs its line in TCIA_PAGES
    registered = {
        d.dataset_id: {c.accession for c in d.companions if c.source == "tcia_files"}
        for d in registry.load().values()
    }
    assert {did: pages for did, pages in registered.items() if pages} == TCIA_PAGES
