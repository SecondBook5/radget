# Registered datasets

<!-- Written by docs/tables.py from the registry. Change the registry, not this page. -->

The 97 datasets that `radget manifest`, `download`, `verify` and `cite` take by id, from the registry (`src/radget/data/datasets.toml`), in its order. A dataset under non-commercial or unstated terms asks for a confirmation before it is downloaded (`--accept-licence`). `radget info <id>` shows a dataset's groups, companions and citation, the [coverage page](coverage.md) what each is documented to hold, and the [TCGA and CPTAC guide](tcga_cptac.md) what those 46 cohorts hold.

radget does not download `nsclc_cetuximab`, `ucsf_rmac`, `ucsf_prostatemr`, `lund_probe`: their owners give the files out on request, and [`radget import`](import.md) files, checks and records them ([how](authorized.md)).

| Id | Title | Source | Licence | Asks for a confirmation |
| --- | --- | --- | --- | --- |
| `nlst` | National Lung Screening Trial (NLST) | idc | CC BY 4.0 (CT and annotations); CC BY 3.0 (pathology slides, as listed by IDC) | no |
| `tcga_luad` | TCGA-LUAD radiology and pathology | idc | CC BY 3.0 | no |
| `tcga_lusc` | TCGA-LUSC radiology and pathology | idc | CC BY 3.0 | no |
| `cptac_luad` | CPTAC-LUAD radiology and pathology | idc | CC BY 4.0 | no |
| `cptac_lscc` | CPTAC-LSCC radiology and pathology | idc | CC BY 4.0 | no |
| `tcga_acc` | TCGA-ACC pathology | idc | CC BY 3.0 | no |
| `tcga_blca` | TCGA-BLCA radiology and pathology | idc | CC BY 3.0 | no |
| `tcga_brca` | TCGA-BRCA radiology and pathology | idc | CC BY 3.0 | no |
| `tcga_cesc` | TCGA-CESC radiology and pathology | idc | CC BY 3.0 | no |
| `tcga_chol` | TCGA-CHOL pathology | idc | CC BY 3.0 | no |
| `tcga_coad` | TCGA-COAD radiology and pathology | idc | CC BY 3.0 | no |
| `tcga_dlbc` | TCGA-DLBC pathology | idc | CC BY 3.0 | no |
| `tcga_esca` | TCGA-ESCA radiology and pathology | idc | CC BY 3.0 | no |
| `tcga_gbm` | TCGA-GBM pathology | idc | CC BY 3.0 | no |
| `tcga_hnsc` | TCGA-HNSC pathology | idc | CC BY 3.0 | no |
| `tcga_kich` | TCGA-KICH radiology and pathology | idc | CC BY 3.0 | no |
| `tcga_kirc` | TCGA-KIRC radiology and pathology | idc | CC BY 3.0 | no |
| `tcga_kirp` | TCGA-KIRP radiology and pathology | idc | CC BY 3.0 | no |
| `tcga_lgg` | TCGA-LGG pathology | idc | CC BY 3.0 | no |
| `tcga_lihc` | TCGA-LIHC radiology and pathology | idc | CC BY 3.0 | no |
| `tcga_meso` | TCGA-MESO pathology | idc | CC BY 3.0 | no |
| `tcga_ov` | TCGA-OV radiology and pathology | idc | CC BY 3.0 | no |
| `tcga_paad` | TCGA-PAAD pathology | idc | CC BY 3.0 | no |
| `tcga_pcpg` | TCGA-PCPG pathology | idc | CC BY 3.0 | no |
| `tcga_prad` | TCGA-PRAD radiology and pathology | idc | CC BY 3.0 | no |
| `tcga_read` | TCGA-READ radiology and pathology | idc | CC BY 3.0 | no |
| `tcga_sarc` | TCGA-SARC radiology and pathology | idc | CC BY 3.0 | no |
| `tcga_skcm` | TCGA-SKCM pathology | idc | CC BY 3.0 | no |
| `tcga_stad` | TCGA-STAD radiology and pathology | idc | CC BY 3.0 | no |
| `tcga_tgct` | TCGA-TGCT pathology | idc | CC BY 3.0 | no |
| `tcga_thca` | TCGA-THCA radiology and pathology | idc | CC BY 3.0 | no |
| `tcga_thym` | TCGA-THYM pathology | idc | CC BY 3.0 | no |
| `tcga_ucec` | TCGA-UCEC radiology and pathology | idc | CC BY 3.0 | no |
| `tcga_ucs` | TCGA-UCS pathology | idc | CC BY 3.0 | no |
| `tcga_uvm` | TCGA-UVM pathology | idc | CC BY 3.0 | no |
| `cptac_aml` | CPTAC-AML radiology and pathology | idc | CC BY 4.0 | no |
| `cptac_brca` | CPTAC-BRCA pathology | idc | CC BY 4.0 | no |
| `cptac_ccrcc` | CPTAC-CCRCC radiology and pathology | idc | CC BY 4.0 | no |
| `cptac_cm` | CPTAC-CM radiology and pathology | idc | CC BY 4.0 | no |
| `cptac_coad` | CPTAC-COAD pathology | idc | CC BY 4.0 | no |
| `cptac_gbm` | CPTAC-GBM pathology | idc | CC BY 4.0 | no |
| `cptac_hnscc` | CPTAC-HNSCC pathology | idc | CC BY 4.0 | no |
| `cptac_ov` | CPTAC-OV pathology | idc | CC BY 4.0 | no |
| `cptac_pda` | CPTAC-PDA radiology and pathology | idc | CC BY 4.0 | no |
| `cptac_sar` | CPTAC-SAR radiology and pathology | idc | CC BY 4.0 | no |
| `cptac_stad` | CPTAC-STAD radiology | idc | CC BY 4.0 | no |
| `cptac_ucec` | CPTAC-UCEC radiology and pathology | idc | CC BY 4.0 | no |
| `nsclc_radiomics` | NSCLC-Radiomics (Lung1) | idc | CC BY-NC 3.0 (non-commercial use only) | yes, and its tcia_files companion |
| `nsclc_radiomics_genomics` | NSCLC-Radiomics-Genomics (Lung3) | idc | CC BY-NC 3.0 (non-commercial use only) | yes, and its tcia_files companion |
| `nsclc_radiogenomics` | NSCLC Radiogenomics | idc | CC BY 3.0 | no |
| `nsclc_cetuximab` | NSCLC-Cetuximab (RTOG 0617) | authorized nsclc-cetuximab | NIH Controlled Data Access Policy (dbGaP phs004191) | yes, and its hosted companion |
| `lidc_idri` | LIDC-IDRI | idc | CC BY 3.0 | no |
| `rider_lung_ct` | RIDER Lung CT | idc | CC BY 4.0 | no |
| `pediatric_ct_seg` | Pediatric-CT-SEG | idc | CC BY 4.0 | no |
| `ct_lymph_nodes` | CT Lymph Nodes | idc | CC BY 3.0 | its manual companion |
| `mediastinal_lymph_node_seg` | Mediastinal Lymph Node SEG | idc | CC BY 4.0 | no |
| `4d_lung` | 4D-Lung | idc | CC BY 3.0 | no |
| `midrc_ricord_1a` | MIDRC-RICORD-1a: chest CT, COVID-19 positive | idc | CC BY-NC 4.0 (non-commercial use only) | yes, and its tcia_files companion |
| `midrc_ricord_1b` | MIDRC-RICORD-1b: chest CT, COVID-19 negative | idc | CC BY-NC 4.0 (non-commercial use only) | yes, and its tcia_files companion |
| `covid_19_ny_sbu` | COVID-19-NY-SBU: Stony Brook University COVID-19 positive cases | idc | CC BY 4.0 | no |
| `acrin_nsclc_fdg_pet` | ACRIN-NSCLC-FDG-PET (ACRIN 6668) | idc | CC BY 3.0 | no |
| `anti_pd_1_lung` | Anti-PD-1 Immunotherapy Lung | idc | CC BY 3.0 | no |
| `colorectal_liver_metastases` | Colorectal-Liver-Metastases | idc | CC BY 4.0 | no |
| `duke_breast_cancer_mri` | Duke-Breast-Cancer-MRI | idc | CC BY-NC 4.0 (non-commercial use only) | yes, and its tcia_files companion |
| `hcc_tace_seg` | HCC-TACE-Seg | idc | CC BY 4.0 | no |
| `lung_pet_ct_dx` | Lung-PET-CT-Dx | idc | CC BY 4.0 | no |
| `prostate_mri_us_biopsy` | Prostate-MRI-US-Biopsy | idc | CC BY 4.0 | no |
| `prostatex` | PROSTATEx | idc | CC BY 3.0 | no |
| `qin_breast` | QIN-BREAST | idc | CC BY 3.0 | no |
| `qin_lung_ct` | QIN LUNG CT | idc | CC BY 3.0 | no |
| `rider_lung_pet_ct` | RIDER Lung PET-CT | idc | CC BY 3.0 | no |
| `spie_aapm_lung_ct_challenge` | SPIE-AAPM Lung CT Challenge (LUNGx) | idc | CC BY 3.0 | no |
| `upenn_gbm` | UPENN-GBM | idc | CC BY 4.0 | no |
| `c4kc_kits` | C4KC-KiTS | idc | CC BY 3.0 | no |
| `psma_pet_ct_lesions` | PSMA-PET-CT-Lesions | idc | CC BY 4.0 | no |
| `cmb_pca` | CMB-PCA | idc | CC BY 4.0 | no |
| `cmb_crc` | CMB-CRC | idc | CC BY 4.0 | no |
| `stageii_colorectal_ct` | StageII-Colorectal-CT | idc | CC BY 4.0 | no |
| `lung_fused_ct_pathology` | Lung-Fused-CT-Pathology | idc | CC BY 3.0 | no |
| `brain_mets_lung_mri_path_segs` | Brain-Mets-Lung-MRI-Path-Segs | tcia_aspera brain-mets-lung-mri-path-segs | CC BY 4.0 | no |
| `synthrad2025_train` | SynthRAD2025 Grand Challenge dataset: Training | zenodo 15373853 | CC BY-NC 4.0 (Zenodo licence cc-by-nc-4.0): non-commercial use only | yes |
| `recist_ct` | A CT Dataset with RECIST Measurements and Comprehensive Segmentation Masks for Tumors and Lymph Nodes | zenodo 17788162 | CC BY 4.0 (Zenodo licence cc-by-4.0) | no |
| `rad_chestct` | RAD-ChestCT Dataset | zenodo 6406114 | No licence in the Zenodo record; restricted files owned by Duke University, granted on request under CC BY-NC-ND 4.0 or a custom Duke licence | yes |
| `totalsegmentator_mri` | TotalSegmentator MRI dataset: 1296 MRI images with segmentations for 50 anatomical regions | zenodo 22688334 | CC BY 4.0 (Zenodo licence cc-by-4.0); earlier versions of the record are CC BY-NC-SA 2.0 | no |
| `waw_tace` | WAW-TACE: A Hepatocellular Carcinoma Multiphase CT Dataset with Segmentations, Radiomics Features, and Clinical Data | zenodo 12741586 | CC BY 4.0 (Zenodo licence cc-by-4.0) | no |
| `waw_tace_2` | WAW-TACE-2: A Multiparametric MRI Dataset of Hepatocellular Carcinoma with Tumor Segmentations and Outcomes after Chemoembolization | zenodo 24542854 | CC BY-NC 4.0 (Zenodo licence cc-by-nc-4.0): non-commercial use only | yes |
| `chaos` | CHAOS - Combined (CT-MR) Healthy Abdominal Organ Segmentation Challenge Data | zenodo 3431873 | CC BY-NC-SA 4.0 (Zenodo licence cc-by-nc-sa-4.0): non-commercial use only, share alike | yes |
| `bamf_aimi` | Image segmentations produced by BAMF under the AIMI Annotations initiative | zenodo 13244892 | CC BY 4.0 (Zenodo licence cc-by-4.0) | no |
| `coltea` | Coltea-Lung-CT-100W | direct | CC BY-SA 4.0 (as declared in the authors' repository README) | no |
| `msk_mind` | MSK-MIND lung immunotherapy cohort (radiology) | synapse syn26642505 | Synapse conditions for use of project syn26642505 (accept them on synapse.org before downloading) | no |
| `kits23` | KiTS23: The 2023 Kidney Tumor Segmentation Challenge | hosted | CC BY-NC-SA 4.0 (the data; the repository's code is MIT): non-commercial use only, share alike | yes |
| `knight` | KNIGHT Challenge (ISBI 2022) | hosted | CC BY-NC-SA 4.0 (the KiTS images and data it uses; the repository's code is MIT): non-commercial use only, share alike | yes |
| `plc_cect` | PLC-CECT: Primary Liver Cancer Contrast-Enhanced CT | hosted | CC BY 4.0 | no |
| `picai` | PI-CAI Challenge: Public Training and Development Dataset | hosted | CC BY-NC 4.0 (images and annotations): non-commercial use only | yes |
| `ucsf_rmac` | UCSF RMaC: UCSF Renal Mass CT Dataset | authorized | CC BY 4.0 (as the Registry of Open Data on AWS states) | yes |
| `ucsf_prostatemr` | UCSF-ProstateMR: The University of California San Francisco Prostate MRI Dataset | authorized | CC BY 4.0 (as the Registry of Open Data on AWS states), after UCSF grants access | yes |
| `lund_probe` | LUND-PROBE: LUND Prostate Radiotherapy Open Benchmarking and Evaluation dataset | authorized | AIDA BY (controlled access through AIDA Data Hub) | yes |
