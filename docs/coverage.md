# What each dataset holds

<!-- Written by docs/tables.py from the registry. Change the registry, not this page. -->

What the publisher of each registered dataset documents: this is what [`radget search`](search.md) filters by, and [`radget capabilities`](capabilities.md) gives it in full, as a table for programs. A dataset that documents exams and not patients shows the exams. "Tried" is the day a maintainer last built the manifest from the live service and downloaded the smallest file of its groups ([`radget check`](check.md)); an empty cell means nobody has recorded one, not that it fails.

A star (\*) marks a dataset whose source does not say that every patient has the disease: it holds healthy controls, benign tumours, screening participants or people examined on suspicion, or it does not say. `radget cohort --disease` then asks each patient's own record.

An outcome names the moment its time is counted from. Two outcomes counted from different moments are different variables, even when both are called OS.

| Id | Diseases | Patients | Modalities | Annotations | Clinical tables | Outcomes | Also | Tried |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `nlst` | lung cancer \* | 26,410 | CT, SM, SEG, SR | mask, box | yes | none | pathology |  |
| `tcga_luad` | lung adenocarcinoma | 560 | CT, PT, NM, SM | mask, map | yes | OS (from diagnosis) | molecular, pathology |  |
| `tcga_lusc` | lung squamous cell carcinoma | 504 | CT, PT, NM, SM | mask, map | yes | OS (from diagnosis) | molecular, pathology |  |
| `cptac_luad` | lung adenocarcinoma | 244 | CT, PT, MR, SM | none | yes | OS (from diagnosis) | molecular, pathology | 2026-12-30 |
| `cptac_lscc` | lung squamous cell carcinoma | 212 | CT, PT, SM | none | yes | OS (from diagnosis) | molecular, pathology | 2026-12-30 |
| `tcga_acc` | adrenocortical carcinoma | 92 | SM | map | yes | OS (from diagnosis) | molecular, pathology |  |
| `tcga_blca` | bladder cancer | 412 | CT, MR, DX, CR, PT, SM | mask, map | yes | OS (from diagnosis) | molecular, pathology |  |
| `tcga_brca` | breast cancer | 1,098 | MR, MG, SM | mask, map | yes | OS (from diagnosis) | molecular, pathology |  |
| `tcga_cesc` | cervical cancer | 307 | MR, SM | mask, map | yes | OS (from diagnosis) | molecular, pathology |  |
| `tcga_chol` | cholangiocarcinoma | 51 | SM | none | yes | OS (from diagnosis) | molecular, pathology |  |
| `tcga_coad` | colon cancer | 464 | CT, OT, SM | mask, map | yes | OS (from diagnosis) | molecular, pathology |  |
| `tcga_dlbc` | diffuse large B-cell lymphoma | 48 | SM | none | yes | OS (from diagnosis) | molecular, pathology |  |
| `tcga_esca` | esophageal cancer | 185 | CT, SM | map | yes | OS (from diagnosis) | molecular, pathology |  |
| `tcga_gbm` | glioblastoma | 607 | SM | mask, map | yes | OS (from diagnosis) | molecular, pathology |  |
| `tcga_hnsc` | head and neck cancer | 523 | SM | map | yes | OS (from diagnosis) | molecular, pathology |  |
| `tcga_kich` | chromophobe renal cell carcinoma | 113 | CT, MR, SM | mask | yes | OS (from diagnosis) | molecular, pathology | 2026-12-30 |
| `tcga_kirc` | clear cell renal cell carcinoma | 537 | CT, MR, CR, SM | mask, map | yes | OS (from diagnosis) | molecular, pathology |  |
| `tcga_kirp` | papillary renal cell carcinoma | 291 | MR, CT, PT, SM | mask | yes | OS (from diagnosis) | molecular, pathology |  |
| `tcga_lgg` | low grade glioma | 516 | SM | mask | yes | OS (from diagnosis) | molecular, pathology |  |
| `tcga_lihc` | hepatocellular carcinoma | 377 | MR, CT, PT, SM | mask, map | yes | OS (from diagnosis) | molecular, pathology |  |
| `tcga_meso` | mesothelioma | 87 | SM | map | yes | OS (from diagnosis) | molecular, pathology |  |
| `tcga_ov` | ovarian cancer | 591 | CT, MR, OT, SM | map | yes | OS (from diagnosis) | molecular, pathology |  |
| `tcga_paad` | pancreatic cancer | 185 | SM | mask, map | yes | OS (from diagnosis) | molecular, pathology |  |
| `tcga_pcpg` | pheochromocytoma and paraganglioma | 179 | SM | none | yes | OS (from diagnosis) | molecular, pathology |  |
| `tcga_prad` | prostate cancer | 500 | MR, CT, PT, SM | mask, map | yes | OS (from diagnosis) | molecular, pathology |  |
| `tcga_read` | rectal cancer | 171 | MR, CT, SM | mask, map | yes | OS (from diagnosis) | molecular, pathology |  |
| `tcga_sarc` | sarcoma | 261 | MR, CT, SM | map | yes | OS (from diagnosis) | molecular, pathology |  |
| `tcga_skcm` | cutaneous melanoma | 470 | SM | mask, map | yes | OS (from diagnosis) | molecular, pathology |  |
| `tcga_stad` | gastric cancer | 443 | CT, SM | mask, map | yes | OS (from diagnosis) | molecular, pathology |  |
| `tcga_tgct` | testicular germ cell tumor | 150 | SM | map | yes | OS (from diagnosis) | molecular, pathology |  |
| `tcga_thca` | thyroid cancer | 507 | CT, PT, SM | none | yes | OS (from diagnosis) | molecular, pathology |  |
| `tcga_thym` | thymoma | 124 | SM | map | yes | OS (from diagnosis) | molecular, pathology |  |
| `tcga_ucec` | endometrial cancer | 560 | CT, MR, PT, CR, SM | mask, map | yes | OS (from diagnosis) | molecular, pathology |  |
| `tcga_ucs` | uterine carcinosarcoma | 57 | SM | none | yes | OS (from diagnosis) | molecular, pathology |  |
| `tcga_uvm` | uveal melanoma | 80 | SM | mask, map | yes | OS (from diagnosis) | molecular, pathology |  |
| `cptac_aml` | acute myeloid leukemia | 91 | CT, US, SM | none | yes | none | molecular, pathology |  |
| `cptac_brca` | breast cancer | 198 | SM | none | yes | none | molecular, pathology | 2026-12-30 |
| `cptac_ccrcc` | clear cell renal cell carcinoma | 233 | CT, MR, SM | mask, contour | yes | OS (from diagnosis) | molecular, pathology | 2026-12-30 |
| `cptac_cm` | cutaneous melanoma | 95 | CT, MR, PT, SM | none | no | none | molecular, pathology |  |
| `cptac_coad` | colon cancer | 178 | SM | none | yes | none | molecular, pathology | 2026-12-30 |
| `cptac_gbm` | glioblastoma | 178 | SM | none | yes | OS (from diagnosis) | molecular, pathology | 2026-12-30 |
| `cptac_hnscc` | head and neck cancer | 112 | SM | none | yes | OS (from diagnosis) | molecular, pathology | 2026-12-30 |
| `cptac_ov` | ovarian cancer | 73 | SM | none | yes | none | molecular, pathology | 2026-12-30 |
| `cptac_pda` | pancreatic cancer | 195 | CT, MR, PT, US, SM | contour | yes | OS (from diagnosis) | molecular, pathology | 2026-12-30 |
| `cptac_sar` | sarcoma | 88 | MR, CT, PT, SM | none | no | none | pathology |  |
| `cptac_stad` | gastric cancer | 20 | CT, US | none | no | none | molecular |  |
| `cptac_ucec` | endometrial cancer | 254 | MR, CT, PT, US, SM | contour | yes | OS (from diagnosis) | molecular, pathology | 2026-12-30 |
| `nsclc_radiomics` | non-small cell lung cancer | 422 | CT, RTSTRUCT, SEG | mask, contour | yes | OS (from start of treatment) | none |  |
| `nsclc_radiomics_genomics` | non-small cell lung cancer | 89 | CT | none | yes | none | molecular |  |
| `nsclc_radiogenomics` | non-small cell lung cancer | 211 | CT, PT, SEG | mask | yes | none | molecular | 2026-12-30 |
| `nsclc_cetuximab` | non-small cell lung cancer | 490 | CT, RTSTRUCT, RTDOSE, RTPLAN | contour, dose | no | none | none |  |
| `lidc_idri` | lung cancer \* | 1,010 | CT, CR, DX | mask | yes | none | none |  |
| `rider_lung_ct` | lung cancer | 32 | CT, SEG | mask, contour | no | none | none |  |
| `pediatric_ct_seg` | none | 359 | CT, RTSTRUCT | contour | no | none | none |  |
| `ct_lymph_nodes` | lymphadenopathy \* | 176 | CT, SEG | mask | no | none | none |  |
| `mediastinal_lymph_node_seg` | lymphadenopathy \* | 513 | CT, SEG | mask | yes | none | none |  |
| `4d_lung` | non-small cell lung cancer | 20 | CT, RTSTRUCT | contour | no | none | none |  |
| `midrc_ricord_1a` | COVID-19 | 110 | CT | mask | yes | none | none |  |
| `midrc_ricord_1b` | none | 117 | CT | none | yes | none | none |  |
| `covid_19_ny_sbu` | COVID-19 | 1,384 | CT, PT, CR, DX, MR, NM, OT, SR | none | yes | none | none | 2026-12-30 |
| `acrin_nsclc_fdg_pet` | non-small cell lung cancer | 242 | CT, PT, MR, CR, DX, OT, NM | mask | yes | none | none |  |
| `anti_pd_1_lung` | lung cancer | 46 | CT, PT, OT | mask | no | none | none |  |
| `colorectal_liver_metastases` | colorectal cancer, liver metastases | 197 | CT, SEG | mask | yes | OS (from not stated), DFS (from not stated), Hepatic DFS (from not stated) | none | 2026-12-30 |
| `duke_breast_cancer_mri` | breast cancer | 922 | MR, SEG | mask | yes | none | none |  |
| `hcc_tace_seg` | hepatocellular carcinoma | 105 | CT, SEG | mask | yes | OS (from not stated), TTP (from not stated) | none | 2026-12-30 |
| `lung_pet_ct_dx` | lung cancer, lung adenocarcinoma, lung squamous cell carcinoma, small cell lung cancer \* | 355 | CT, PT | mask, box | yes | none | none |  |
| `prostate_mri_us_biopsy` | prostate cancer \* | 1,151 | US, MR | mask | yes | Biopsy Gleason score | none |  |
| `prostatex` | prostate cancer \* | 346 | MR | mask, point | yes | none | none |  |
| `qin_breast` | breast cancer | 68 | MR, CT, PT | mask | yes | none | none |  |
| `qin_lung_ct` | non-small cell lung cancer | 47 | CT | mask | no | none | none |  |
| `rider_lung_pet_ct` | lung cancer | 243 | CT, PT | mask | no | none | none |  |
| `spie_aapm_lung_ct_challenge` | lung cancer \* | 70 | CT | mask | yes | none | none |  |
| `upenn_gbm` | glioblastoma | 630 | MR | mask | yes | OS (from surgery) | none |  |
| `c4kc_kits` | kidney cancer, benign kidney tumor \* | 210 | CT, SEG | mask | yes | OS (from surgery) | none | 2026-12-30 |
| `psma_pet_ct_lesions` | prostate cancer \* | 378 | CT, PT, SEG | mask | yes | none | none | 2026-12-30 |
| `cmb_pca` | prostate cancer | 54 | CT, MR, PT, NM, DX, RF, SM | none | no | none | pathology | 2026-12-30 |
| `cmb_crc` | colorectal cancer | 84 | CT, MR, US, PT, NM, DX, XA, SM | none | no | none | pathology | 2026-12-30 |
| `stageii_colorectal_ct` | colorectal cancer | 230 | CT | none | no | none | none | 2026-12-30 |
| `lung_fused_ct_pathology` | lung cancer \* | 6 | CT, FUSION, SEG, SM | mask | yes | none | pathology |  |
| `brain_mets_lung_mri_path_segs` | lung cancer, brain metastases | not stated | MR, SEG, SM | mask | yes | none | pathology |  |
| `synthrad2025_train` | none | not stated | CT, MR | mask | no | none | none |  |
| `recist_ct` | none | 22 | CT | mask | no | none | none |  |
| `rad_chestct` | none | not stated | CT | none | no | none | none |  |
| `totalsegmentator_mri` | none | 1,296 mr images | MR | mask | no | none | none | 2026-12-30 |
| `waw_tace` | hepatocellular carcinoma | 233 | CT | mask | yes | OS (from first TACE), Progression (from first TACE) | none |  |
| `waw_tace_2` | hepatocellular carcinoma | 204 | MR | mask | yes | OS (from first TACE) | none | 2026-12-30 |
| `chaos` | people without the disease studied | 40 ct cases | CT, MR | mask | no | none | none |  |
| `bamf_aimi` | none | not stated | SEG | mask | no | none | none |  |
| `coltea` | lung cancer \* | not stated | CT | none | no | none | none |  |
| `msk_mind` | non-small cell lung cancer | not stated | CT, SEG | mask | no | none | none |  |
| `kits23` | kidney cancer, clear cell renal cell carcinoma, papillary renal cell carcinoma, chromophobe renal cell carcinoma, benign kidney tumor \* | 489 | CT | mask | yes | OS (from surgery) | none | 2026-12-30 |
| `knight` | kidney cancer, benign kidney tumor \* | 300 | CT | none | yes | OS (from surgery), AUA risk group | none | 2026-12-30 |
| `plc_cect` | hepatocellular carcinoma, intrahepatic cholangiocarcinoma, combined hepatocellular-cholangiocarcinoma, people without the disease studied \* | 361 | CT | mask | yes | none | none | 2026-12-30 |
| `picai` | prostate cancer \* | 1,476 | MR | mask, score | yes | clinically significant cancer | none | 2026-12-30 |
| `ucsf_rmac` | kidney cancer, benign kidney tumor \* | 831 exams | CT | mask, box | no | none | none |  |
| `ucsf_prostatemr` | prostate cancer \* | 973 exams | MR | mask, box | no | none | none |  |
| `lund_probe` | prostate cancer | 467 | MR | mask, dose | no | none | none |  |

## Datasets that share people

Never train on one and validate on the other. "Verified" means that radget's maintainers compared the ids or the values, "documented" that a source says so, and "suspected" that it is likely with nothing to show it.

| Dataset | Shares with | What | How it is known | Note |
| --- | --- | --- | --- | --- |
| `prostatex` | `picai` | some people | verified | PI-CAI publishes the crosswalk: 328 of its studies are of 327 PROSTATEx patients. |
| `c4kc_kits` | `kits23` | same people | verified | KiTS-00000 to KiTS-00209 are KiTS23's cases of the same number: gender and both tumour sizes agree for all 210. |
| `c4kc_kits` | `knight` | same people | verified | KNIGHT's cases 00000 to 00209 are the same patients. |
| `waw_tace` | `waw_tace_2` | same centre | suspected | The same department treated both cohorts with TACE in overlapping years. No crosswalk is published, so whether patients are in both is not known. |
| `waw_tace_2` | `waw_tace` | same centre | suspected | The same department treated both cohorts with TACE in overlapping years. No crosswalk is published, so whether patients are in both is not known. |
| `kits23` | `knight` | same images | verified | KNIGHT's 300 cases are cases 00000 to 00299: the ids, gender and radiographic size agree for all 300. |
| `kits23` | `c4kc_kits` | same people | verified | C4KC-KiTS is cases 00000 to 00209 as DICOM: gender and both tumour sizes agree for all 210. |
| `knight` | `kits23` | same images | verified | Cases 00000 to 00299: the ids, gender and radiographic size agree for all 300. |
| `knight` | `c4kc_kits` | same people | verified | C4KC-KiTS is cases 00000 to 00209 as DICOM. |
| `picai` | `prostatex` | some people | verified | ProstateX-mapping.json, from the PI-CAI repository, links 328 studies of 327 PROSTATEx patients. All 328 are in the marksheet. |

## Before you analyse them

- `nlst`: It is a screening trial: most participants never had lung cancer. A cancer can have been found years after the CT: candx_days and cancyr in nlst_prsn.parquet say when.
- `cptac_luad`: The clinical table covers 111 of the 244 patients.
- `cptac_lscc`: The clinical table covers 108 of the 212 patients.
- `tcga_kirc`: Read the follow-up tables with the patient table: it alone gives 162 deaths, both together 177 (GDC release 46).
- `tcga_lihc`: Read the follow-up tables with the patient table: it alone gives 91 deaths, both together 132 (GDC release 46). Of the 377 patients 97 have radiology.
- `tcga_prad`: Of the 500 patients 14 have radiology, and 10 have died: too few for a survival analysis of the images.
- `cptac_ccrcc`: The clinical table covers 110 of the 233 patients.
- `cptac_gbm`: The clinical table covers 99 of the 178 patients.
- `cptac_hnscc`: The clinical table covers 110 of the 112 patients.
- `cptac_pda`: The clinical table covers 140 of the 195 patients.
- `cptac_ucec`: The clinical table covers 100 of the 254 patients.
- `nsclc_radiomics`: Its T, N and M codes include T5, N4 and M3, which the TNM system lacks and TCIA does not explain.
- `nsclc_cetuximab`: Survival and treatment arms are in dbGaP phs004191 only, under the same approval as the images. 490 patients have a CT and structures, and 485 to 490 of them doses and plans.
- `colorectal_liver_metastases`: The clinical table and the images do not seem to name the same patients: the sex in the CT headers, at TCIA and in IDC, agrees with the table for 103 of 197 patients and the age for 48 of 195, as chance would give (counted 2026-12-30). radget cohort does not join the two. Ask TCIA before linking outcomes to images. Patients who died within 90 days or had less than 24 months of follow-up were excluded, so early survival is biased upwards. The dictionary and the paper do not say what the times are counted from.
- `hcc_tace_seg`: Times are in weeks, and the glossary does not say what they are counted from. A patient has CT from before and after TACE: do not treat the two as different patients.
- `prostate_mri_us_biopsy`: A row of the biopsy table is one core, and a patient has many: split by patient. The outcome is the biopsy result. There is no survival.
- `prostatex`: TCIA says PI-CAI has superseded it as a benchmark. Do not use the two as separate cohorts.
- `rider_lung_pet_ct`: TCIA archives phantom scans with those of the patients, and at least one of the 243 patient ids is a phantom: leave out series described as NEMA, ge68flood or water.
- `c4kc_kits`: It is the KiTS19 training set in another format, so it cannot validate a model trained on KiTS19, KiTS21, KiTS23 or KNIGHT. Some tumours are benign: see malignant and tumor_histologic_subtype.
- `psma_pet_ct_lesions`: A patient can have several studies: split by patient, never by study. 58 of the 597 studies have no lesion. The published table does not say which CT is a diagnostic one and which serves attenuation correction only; ct_contrast_agent says whether contrast was given. The dataset has no outcome data.
- `cmb_pca`: It has no public clinical table, so no outcome can be analysed from it. Few patients have both radiology and slides: see the counts.
- `cmb_crc`: It has no public clinical table, so no outcome can be analysed from it.
- `stageii_colorectal_ct`: Every patient has stage II disease, and the page has no clinical table and no segmentation.
- `waw_tace_2`: The masks fit the coregistered series. DWI and ADC exist only as native series and need their own alignment. 4,210 of the organ masks are empty, which does not show that the structure was outside the image. Do not pool it with WAW-TACE as if the patients were different people.
- `chaos`: Only the training cases have masks, and the CT and MR cases are different patients.
- `kits23`: 43 of the 489 tumours are benign and 7 have no malignant value: filter on malignant for a cancer cohort. Case numbers 00300 to 00399 do not exist. The authors ask for contact before commercial use.
- `knight`: Its patients are all in KiTS23: never use one to validate the other. age_at_nephrectomy differs from KiTS23's for 166 of the 300 cases. The challenge allows only 12 of the clinical columns as model inputs; its readme lists them.
- `plc_cect`: A row of patient_data.csv is one phase of a patient, and each patient has four: count and split by patient_id. The published CT values are clipped to -200 to 200 HU and slices without liver were removed, so the volumes are not the original acquisitions. The 332 rows of the 83 controls have no tumour mask, which is not a missing file. The dataset has no outcome or treatment data.
- `picai`: 23 patients have two or more studies: split by patient_id, not by study. Never validate on PROSTATEx: 327 of its patients are in PI-CAI. The PI-RADS scores come from routine practice in a convenience sample; the repository says not to use them as a benchmark.
- `ucsf_rmac`: Only masses up to 7 cm (T1) are included. The mask of an exam can be a tumour outline or a filled bounding box. phase_reg_key.csv says which phases exist and which are registered to the unenhanced volume: 0 none, 1 not registered, 2 registered. The codes of pathology_grade are not defined in its documentation (an open question in its repository), so do not read them as ISUP or Fuhrman grades. It has no survival data.
- `ucsf_prostatemr`: Every patient went on to a fusion biopsy, so the cohort is not a screening population. UCSF publishes one exam openly to show the format: Zenodo record 21911166.
- `lund_probe`: The CT is synthetic: it is computed from the MRI, so it must not be used or counted as an acquired CT. The original part (432 patients) and the extended part (35) differ in what each patient has. missingStructures_*.json lists the patients without a structure. It has no outcome data.
