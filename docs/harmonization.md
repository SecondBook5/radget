# Recipes, variables and tables of a cohort

<!-- Written by docs/tables.py from harmonization.toml and the recipes. Change those, not this page. -->

What [`radget cohort`](cohort.md) works with. Harmonization version 1.2.0: every cohort records the version it was made with.

## Recipes

| Recipe | Version | What it is | Datasets, in order | What each patient must have |
| --- | --- | --- | --- | --- |
| `cancer-survival` | 2.0.0 | Patients with a radiology exam and known overall survival: whether they died, and a time. | every registered dataset with endpoint OS | diseases: cancer; outcomes: OS |
| `colorectal-cancer` | 1.1.0 | Patients with colorectal cancer or its liver metastases and a CT or MR, from TCGA-COAD, TCGA-READ, Colorectal-Liver-Metastases and StageII-Colorectal-CT. | `tcga_coad`, `tcga_read`, `colorectal_liver_metastases`, `stageii_colorectal_ct` | modalities: CT or MR; diseases: colorectal cancer |
| `hcc` | 2.0.0 | Patients with hepatocellular carcinoma and a CT or MR, from WAW-TACE, WAW-TACE-2, HCC-TACE-Seg, TCGA-LIHC and PLC-CECT. | `waw_tace`, `waw_tace_2`, `hcc_tace_seg`, `tcga_lihc`, `plc_cect` | modalities: CT or MR; diseases: hepatocellular carcinoma |
| `immunotherapy` | 1.0.0 | Patients with a radiology exam and documented immunotherapy: whole datasets of patients treated with PD-(L)1 blockade, and TCGA patients whose drug table names one. | `anti_pd_1_lung`, `msk_mind`, `tcga_blca`, `tcga_brca`, `tcga_cesc`, `tcga_coad`, `tcga_esca`, `tcga_kich`, `tcga_kirc`, `tcga_kirp`, `tcga_lihc`, `tcga_luad`, `tcga_lusc`, `tcga_ov`, `tcga_prad`, `tcga_read`, `tcga_sarc`, `tcga_stad`, `tcga_thca`, `tcga_ucec` | treatments: immunotherapy |
| `longitudinal-oncology` | 1.0.1 | Patients of cancer datasets with radiology exams on at least two different days, by the dates in the DICOM headers. | `acrin_nsclc_fdg_pet`, `psma_pet_ct_lesions`, `nsclc_radiogenomics`, `hcc_tace_seg`, `qin_breast`, `cmb_crc`, `cmb_pca`, `upenn_gbm`, `anti_pd_1_lung`, `4d_lung`, `rider_lung_pet_ct`, `prostate_mri_us_biopsy`, `tcga_kirc`, `tcga_lihc`, `tcga_ov`, `tcga_ucec`, `tcga_luad`, `tcga_lusc`, `tcga_blca`, `tcga_brca`, `cptac_ucec`, `cptac_pda`, `cptac_ccrcc`, `cptac_luad` | min timepoints: 2 |
| `multiphasic-abdominal-ct` | 1.0.0 | Patients with CT of the abdomen in at least two contrast phases, as the series descriptions or the dataset's own table name them. | `plc_cect`, `waw_tace`, `hcc_tace_seg`, `c4kc_kits`, `tcga_kirc`, `tcga_kirp`, `tcga_kich`, `tcga_lihc`, `tcga_blca`, `tcga_ov`, `tcga_ucec`, `cptac_ccrcc`, `cptac_pda`, `cptac_ucec` | all modalities: CT; min phases: 2 |
| `nsclc` | 1.1.0 | Patients with non-small cell lung cancer and a CT, from the TCGA and CPTAC lung collections, LUNG1, NSCLC-Radiogenomics and RTOG 0617. | `tcga_luad`, `tcga_lusc`, `cptac_luad`, `cptac_lscc`, `nsclc_radiomics`, `nsclc_radiogenomics`, `nsclc_cetuximab` | modalities: CT; diseases: non-small cell lung cancer |
| `prostate-cancer` | 2.0.0 | Men with an MR and a prostate cancer on biopsy or surgery, by their own records, from PI-CAI and Prostate-MRI-US-Biopsy. | `picai`, `prostate_mri_us_biopsy` | modalities: MR; diseases: prostate cancer |
| `radiogenomics` | 1.0.0 | Patients with a radiology exam and at least one sample with open molecular files at the GDC, the PDC or GEO. | every registered dataset with molecular | molecular |
| `radiotherapy` | 1.0.0 | Patients treated with radiotherapy whose CT comes with RTSTRUCT, RTDOSE or RTPLAN objects. | `nsclc_radiomics`, `4d_lung`, `nsclc_cetuximab` | modalities: RTSTRUCT or RTDOSE or RTPLAN; all modalities: CT |
| `renal-cancer` | 2.0.0 | Patients with a malignant kidney tumour and a CT or MR, by their own records, from TCGA-KIRC, CPTAC-CCRCC, KiTS23 and KNIGHT. | `tcga_kirc`, `cptac_ccrcc`, `kits23`, `knight` | modalities: CT or MR; diseases: kidney cancer |

`radget cohort show <recipe>` prints one with its notes. Your own recipe is the same file with other datasets or criteria.

## Variables

A variable has one meaning in every dataset. When a source defines it differently, the definition in the `provenance` table says how.

| Variable | Table | Values or unit | Meaning |
| --- | --- | --- | --- |
| `sex` | patients | female, male, other | Sex or gender, whichever the source records. |
| `race` | patients | text | Race as the source records it. |
| `age_at_diagnosis_years` | patients | years | Age at the diagnosis of the cancer. |
| `age_at_surgery_years` | patients | years | Age at the operation. |
| `age_at_imaging_years` | patients | years | Age at the first exam. |
| `age_at_first_tace_years` | patients | years | Age at the first transarterial chemoembolization. |
| `age_years` | patients | years | Age at a moment that the source does not state. |
| `vital_status` | patients | alive, dead | Last known status, for a source whose follow-up times are not published. Elsewhere see the outcomes table. |
| `disease` | diagnoses | text | The patient's disease, as a key of radget's disease vocabulary (diseases.toml). healthy: the source looked for the disease it studies and says that the patient does not have it. Where the registry states that every patient of a dataset has one disease, that one. |
| `histology` | diagnoses | text | Histologic diagnosis, in the source's words unless a value is mapped. |
| `malignant` | diagnoses | yes, no | Whether the lesion was malignant on pathology. |
| `tumor_grade` | diagnoses | G1, G2, G3, G4, GX | Histologic grade, 1 to 4. The grading system differs between datasets: see each value's definition. |
| `gleason_score` | diagnoses | points | Gleason score, the sum of two patterns. |
| `isup_grade_group` | diagnoses | grade group | ISUP grade group of the prostate, 1 to 5. 0 means no cancer found. |
| `clinically_significant_cancer` | diagnoses | yes, no | Prostate cancer of ISUP grade group 2 or higher. |
| `pathological_stage` | diagnoses | 0, I, IA, IA1, IA2, IA3, IB, II, IIA, IIB, IIC, III, IIIA, IIIB, IIIC, IV, IVA, IVB, IVC, I/II NOS, IS, X | Pathologic stage group. The AJCC edition is that of the diagnosis. |
| `clinical_stage` | diagnoses | 0, I, IA, IA1, IA2, IA3, IB, IB1, IB2, IC, II, IIA, IIA1, IIA2, IIB, IIC, III, IIIA, IIIB, IIIC, IIIC1, IIIC2, IV, IVA, IVB, IVC, IS | Clinical stage group. |
| `tnm_stage` | diagnoses | I, II, IIIA, IIIB, IIIC, IVA, IVB | TNM stage group, for a source that does not say whether it is clinical or pathologic. |
| `pathological_t` | diagnoses | text | Pathologic T category. |
| `pathological_n` | diagnoses | text | Pathologic N category. |
| `pathological_m` | diagnoses | text | Pathologic M category. |
| `clinical_t` | diagnoses | text | Clinical T category. |
| `clinical_n` | diagnoses | text | Clinical N category. |
| `clinical_m` | diagnoses | text | Clinical M category. |
| `bclc_stage` | diagnoses | 0, A, B, C, D | Barcelona Clinic Liver Cancer stage. |
| `child_pugh_class` | diagnoses | A, B, C | Child-Pugh class. |
| `egfr_mutation` | diagnoses | mutant, wild type | EGFR mutation status. |
| `kras_mutation` | diagnoses | mutant, wild type | KRAS mutation status. |
| `alk_translocation` | diagnoses | translocated, wild type | ALK translocation status. |
| `idh1_mutation` | diagnoses | mutant, wild type | IDH1 mutation status. |
| `mgmt_methylation` | diagnoses | methylated, unmethylated | MGMT promoter methylation status. |

## Outcomes

Times are in days. An outcome that starts at another moment is another outcome.

| Endpoint | Time starts at | Datasets | Definition |
| --- | --- | --- | --- |
| OS | diagnosis | `tcga_luad`, `tcga_lusc`, `tcga_acc`, `tcga_blca`, `tcga_brca`, `tcga_cesc`, `tcga_chol`, `tcga_coad`, `tcga_dlbc`, `tcga_esca`, `tcga_gbm`, `tcga_hnsc`, `tcga_kich`, `tcga_kirc`, `tcga_kirp`, `tcga_lgg`, `tcga_lihc`, `tcga_meso`, `tcga_ov`, `tcga_paad`, `tcga_pcpg`, `tcga_prad`, `tcga_read`, `tcga_sarc`, `tcga_skcm`, `tcga_stad`, `tcga_tgct`, `tcga_thca`, `tcga_thym`, `tcga_ucec`, `tcga_ucs`, `tcga_uvm` | Days from the initial pathologic diagnosis to death from any cause, or to the last contact, over the patient table and every follow-up table. |
| OS | diagnosis | `cptac_luad`, `cptac_lscc`, `cptac_ccrcc`, `cptac_gbm`, `cptac_hnscc`, `cptac_pda`, `cptac_ucec` | Days from diagnosis (the GDC's index date) to death from any cause, or to the last follow-up. |
| OS | surgery | `c4kc_kits`, `kits23`, `knight` | Days from the kidney operation to death from any cause, or to the last follow-up. |
| OS | first TACE | `waw_tace` | Days from the first TACE to death, or to the last follow-up. |
| Progression | first TACE | `waw_tace` | Days from the first TACE to the CT or MRI with reported progression, or to the last follow-up without it. |
| OS | first TACE | `waw_tace_2` | Days from the first TACE to death from any cause, or to the last documented evidence of being alive. |
| OS | not stated | `hcc_tace_seg` | Overall survival in weeks. The table's glossary does not say from when. |
| TTP | not stated | `hcc_tace_seg` | Time to progression in weeks. Censored at the study date, at loss to follow-up, at death before progression or at a switch of treatment. |
| OS | start of treatment | `nsclc_radiomics` | Days from the start of treatment to death, or to the last time known alive. |
| OS | surgery | `upenn_gbm` | Days from the first operation to death, or to the date the table censors at. Three patients whose date of death is uncertain are censored, as the table does. |

## When exams were made

For `--exam-before` and `--exam-after`. Treatment is the one that the dataset is about. A dataset that is not here publishes nothing that places its exams, or nothing that is clear: `hcc_tace_seg` is not counted from the diagnosis, as its workbook and TCIA give the same days with opposite meanings.

| Datasets | Event | What is known | Who says so |
| --- | --- | --- | --- |
| `cptac_aml`, `cptac_ccrcc`, `cptac_cm`, `cptac_lscc`, `cptac_luad`, `cptac_pda`, `cptac_sar`, `cptac_ucec` | diagnosis | days | TCIA: days from the first pathological diagnosis to the scan |
| `anti_pd_1_lung` | diagnosis | days | TCIA: days from the diagnosis to the scan |
| `c4kc_kits` | treatment | days | TCIA: days from the nephrectomy to the scan |
| `nlst` | diagnosis | days | NLST participant table: day of the screening round, less the day of the lung cancer diagnosis |
| `kits23`, `knight` | treatment | all before | kits-challenge.org: contrast-enhanced preoperative scan |
| `colorectal_liver_metastases` | treatment | all before, at most 42 days | TCIA: preoperative CT within 6 weeks of hepatic resection |
| `stageii_colorectal_ct` | treatment | all before, at most 10 days | TCIA: CT within 10 days before surgery, no preoperative treatment |
| `qin_lung_ct` | treatment | all before | TCIA: pre-surgery diagnostic CT |
| `nsclc_radiomics_genomics` | treatment | all before | TCIA: pretreatment CT of patients treated with surgery |
| `nsclc_radiomics` | treatment | all before; not 1 patient | TCIA: pretreatment CT |
| `waw_tace` | treatment | all before | Zenodo record 12741586: pre-TACE CT of treatment-naive patients |
| `waw_tace_2` | treatment | all before | Zenodo record 24542854: pretreatment MRI |
| `anti_pd_1_lung` | treatment | the first before, the last after | TCIA: a pre-treatment scan and, for most, one follow-up |
| `hcc_tace_seg` | treatment | the first before, the last after, at most 84 days; not 1 patient | TCIA: baseline CT 1 to 12 weeks before the first TACE, and a follow-up CT |

## Tables

`dataset_id` and `patient_id` name a record as its dataset does, and `person_id` is the same for every record of one person.

| Table | What a row is | Columns |
| --- | --- | --- |
| `datasets` | Each dataset of the recipe: whether it could be read, its release, access and licence | `dataset_id`, `place`, `title`, `status`, `problems`, `source`, `accession`, `release`, `access`, `licence`, `dois` |
| `patients` | The included patients, with a column for each patient variable | `dataset_id`, `patient_id`, `person_id`, `speaks_for_person`, `sex`, `race`, `age_at_diagnosis_years`, `age_at_surgery_years`, `age_at_imaging_years`, `age_at_first_tace_years`, `age_years`, `vital_status` |
| `cohort_memberships` | Every patient that was considered, and what each one lacked | `cohort`, `dataset_id`, `patient_id`, `person_id`, `included`, `speaks_for_person`, `unmet` |
| `studies` | Radiology exams | `dataset_id`, `patient_id`, `person_id`, `study_id`, `study_date`, `modalities`, `series`, `days_from_diagnosis`, `side_of_diagnosis`, `days_from_treatment`, `side_of_treatment`, `timing_source` |
| `series` | Series, or image files for a dataset without DICOM | `dataset_id`, `patient_id`, `person_id`, `study_id`, `series_id`, `object_id`, `modality`, `contrast_phase`, `description`, `manufacturer`, `scanner`, `listed_in`, `days_from_diagnosis`, `side_of_diagnosis`, `days_from_treatment`, `side_of_treatment`, `timing_source` |
| `files` | Objects to download: a series of an exam, a mask, a slide or a table | `dataset_id`, `patient_id`, `person_id`, `object_id`, `source`, `group_name`, `kind`, `series_id`, `relpath`, `files`, `bytes`, `checksum`, `licence` |
| `diagnoses` | A column for each variable of the disease. Several diseases are separated by ; | `dataset_id`, `patient_id`, `person_id`, `disease`, `histology`, `malignant`, `tumor_grade`, `gleason_score`, `isup_grade_group`, `clinically_significant_cancer`, `pathological_stage`, `clinical_stage`, `tnm_stage`, `pathological_t`, `pathological_n`, `pathological_m`, `clinical_t`, `clinical_n`, `clinical_m`, `bclc_stage`, `child_pugh_class`, `egfr_mutation`, `kras_mutation`, `alk_translocation`, `idh1_mutation`, `mgmt_methylation` |
| `diseases` | Each disease of a patient, and whether their own record or the source of the dataset says so | `dataset_id`, `patient_id`, `person_id`, `disease`, `name`, `evidence`, `original_value`, `source_file`, `source_column`, `transformation` |
| `treatments` | Treatments, with their start when the source gives it | `dataset_id`, `patient_id`, `person_id`, `type`, `agent`, `start_days`, `time_origin`, `original_type`, `source_file`, `transformation` |
| `outcomes` | Endpoints with their event, time in days, and the moment that time starts at | `dataset_id`, `patient_id`, `person_id`, `endpoint`, `event`, `time_days`, `time_origin`, `definition`, `original_event`, `original_time`, `original_unit`, `event_column`, `time_column`, `source_file`, `transformation`, `missingness` |
| `annotations` | Masks and contours, how they were made, and the series they were drawn on | `dataset_id`, `patient_id`, `person_id`, `kind`, `made`, `group_name`, `analysis_result`, `series_id`, `annotates_series_id`, `object_id` |
| `biospecimens` | Samples of the molecular data | `dataset_id`, `patient_id`, `person_id`, `source`, `accession`, `case_id`, `sample_id` |
| `molecular_profiles` | Which molecular repositories have the patient | `dataset_id`, `patient_id`, `person_id`, `source`, `accession`, `case_id`, `samples` |
| `pathology` | Whole-slide images | `dataset_id`, `patient_id`, `person_id`, `series_id`, `object_id`, `files`, `bytes` |
| `provenance` | Where each harmonized value comes from, or why it is missing | `dataset_id`, `patient_id`, `person_id`, `table_name`, `concept`, `value`, `original_value`, `source_file`, `source_column`, `transformation`, `unit`, `definition`, `time_origin`, `missingness`, `harmonization_version` |
| `identity_mappings` | How a person was matched between datasets | `dataset_id`, `patient_id`, `person_id`, `rule`, `status` |
| `dataset_overlaps` | Documented overlaps between the datasets, resolved or not | `dataset_a`, `dataset_b`, `relation`, `status`, `resolved`, `resolved_by`, `note` |
