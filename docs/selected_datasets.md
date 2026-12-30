# Selected datasets

Sizes, terms and companions of the datasets asked for most, and how radget treats each kind.

Every registered dataset, with its licence, is in [docs/datasets.md](datasets.md). Sizes are from the IDC v25 index, the Zenodo API or TCIA (GB = 10^9 bytes) and cover the default groups.

| Dataset (`id`) | Source | Default download | Series | Size | Licence | Companions |
|---|---|---|---|---|---|---|
| NLST (`nlst`) | IDC | CT, pathology, expert annotations | 209,147 | 12.0 TB | CC BY 4.0; slides CC BY 3.0 | |
| The 46 TCGA and CPTAC cohorts (`tcga_*`, `cptac_*`; [one row each](tcga_cptac.md)) | IDC | every original modality and the **slides** (19 cohorts have slides only, one radiology only) | 54,419 | 21.0 TB (slides 20.2 TB) | CC BY 3.0 (TCGA), CC BY 4.0 (CPTAC) | GDC project or cases; PDC proteome and phosphoproteome (CPTAC); files of the cohort's own TCIA pages |
| NSCLC-Radiomics, Lung1 (`nsclc_radiomics`) | IDC | CT, RTSTRUCT, SEG | 1,265 | 35.8 GB | **CC BY-NC 3.0**, confirmed on download | |
| NSCLC-Radiomics-Genomics, Lung3 (`nsclc_radiomics_genomics`) | IDC | CT | 89 | 7.1 GB | **CC BY-NC 3.0**, confirmed on download | GEO GSE58661 |
| NSCLC Radiogenomics (`nsclc_radiogenomics`) | IDC | CT, PT, SEG | 1,351 | 98.0 GB | CC BY 3.0 | GEO GSE103584 |
| LIDC-IDRI (`lidc_idri`) | IDC | CT, CR, DX | 1,308 | 133.1 GB | CC BY 3.0 | |
| RIDER Lung CT (`rider_lung_ct`) | IDC | CT, SEG | 936 | 43.0 GB | CC BY 4.0 | |
| 4D-Lung (`4d_lung`) | IDC | CT, RTSTRUCT | 6,690 | 183.0 GB | CC BY 3.0 | |
| CT Lymph Nodes (`ct_lymph_nodes`) | IDC | CT, SEG | 352 | 58.4 GB | CC BY 3.0 | refined masks and stations (manual import) |
| Mediastinal Lymph Node SEG (`mediastinal_lymph_node_seg`) | IDC | CT, SEG | 1,026 | 35.3 GB | CC BY 4.0 | |
| Lung-Fused-CT-Pathology (`lung_fused_ct_pathology`) | IDC | CT, the tumour mapped onto CT from histology (FUSION), SEG | 52 | 5.9 GB | CC BY 3.0 | clinical table; annotated slides (23.2 GB, IBM Aspera) |
| Brain-Mets-Lung-MRI-Path-Segs (`brain_mets_lung_mri_path_segs`) | TCIA (IBM Aspera) | MRI with segmentations (NIfTI), **slides** | 533 files | 20.6 GB (slides 20.0 GB) | CC BY 4.0 | clinical data and radiomic features |
| Coltea-Lung-CT-100W (`coltea`) | Google Drive (pinned) | archive | 300 | 10.5 GB | CC BY-SA 4.0 | |
| MSK-MIND radiology (`msk_mind`) | Synapse | volumes, segmentations | | | Synapse conditions for use | |
| SynthRAD2025 training (`synthrad2025_train`) | Zenodo 15373853 | Task 1 zip: CT with MR, head and neck, thorax, abdomen (Task 2, CT with CBCT, on request) | 1 file | 14.8 GB | **CC BY-NC 4.0**, confirmed on download | |
| RECIST CT, tumours and lymph nodes (`recist_ct`) | Zenodo 17788162 | README, data zip (NIfTI, thorax and abdomen) | 2 files | 4.7 GB | CC BY 4.0 | |
| RAD-ChestCT (`rad_chestct`) | Zenodo 6406114 | restricted: by request to Duke | | | **by request** (CC BY-NC-ND 4.0 or a Duke licence) | |
| TotalSegmentator MRI (`totalsegmentator_mri`) | Zenodo 22688334 | data zip (v3.0.0) | 1 file | 15.2 GB | CC BY 4.0 | |
| WAW-TACE, hepatocellular carcinoma (`waw_tace`) | Zenodo 12741586 | multiphase abdominal CT (4 zips), tumour and organ masks, radiomics and clinical tables | 10 files | 48.2 GB | CC BY 4.0 | |
| CHAOS, healthy abdominal organs (`chaos`) | Zenodo 3431873 | training zip (DICOM CT and MR with organ masks), testing zip (images only) | 2 files | 2.0 GB | **CC BY-NC-SA 4.0**, confirmed on download | |

- **Non-commercial:** `nsclc_radiomics` and `nsclc_radiomics_genomics` (CC BY-NC 3.0), `midrc_ricord_1a`, `midrc_ricord_1b`, `duke_breast_cancer_mri`, `synthrad2025_train`, `waw_tace_2` and `picai` (CC BY-NC 4.0) and `chaos`, `kits23` and `knight` (CC BY-NC-SA 4.0) are for non-commercial use only; `rad_chestct` is granted by Duke University on request, `ucsf_rmac` and `ucsf_prostatemr` by UCSF, `lund_probe` by AIDA Data Hub and `nsclc_cetuximab` by the NIH (dbGaP). Each asks for a confirmation (`--accept-licence`).
- **Zenodo:** each entry pins one version of the record. RAD-ChestCT's files are restricted (granted by Duke University on request), so radget registers it but does not fetch it. SynthRAD2025's main record (doi:10.5281/zenodo.14918089) puts MR-to-CT in Task 1 and CBCT-to-CT in Task 2, each with head and neck, thorax and abdomen cases; only Task 1 is fetched by default (`--groups all` adds Task 2), and centre D's cases are published separately, under a challenge-only licence. TotalSegmentator MRI does not list its 50 structures.
- **Manual companion:** `ct_lymph_nodes` carries the refined lymph node masks and stations of Bouget et al. for its 89 mediastinal patients (`CT_NIH_Annotations.zip`, published on Google Drive; the registry pins its sha256 and size, so any other file is refused). You download the file and run `radget import ct_lymph_nodes <file> --accept-licence`; no licence is stated for it, so ask the authors before redistributing it ([import](import.md)).
- **Analysis results** (IDC's expert and AI-made annotation sets) are listed in every IDC entry so that a new one stops the build, and fetched only on request (`--groups all` or by name).
- **Companions:** GDC open-access files only (clinical and biospecimen supplements, masked somatic mutations, gene expression, copy number); controlled-access data is out of scope, counted and left out. GEO series: matrix and supplementary files. PDC: processed reports (Protein Assembly). TCIA files: the tables and annotation files of a cohort's own TCIA pages, each pinned by name, size and sha256. TCIA's IBM Aspera packages: pinned by number of files and bytes.
- **TCGA and CPTAC:** all 46 cohorts of IDC v25 are registered alike ([guide](tcga_cptac.md)). Slides are part of the default download and most of its bytes (`tcga_brca`: 1.81 TB), so name the groups you want (`--groups ct,mr`). What a cohort leaves out, such as radiology that is restricted at TCIA, is in its `not_fetched`, which `radget info` shows and `radget download` prints.
- **Citations:** `radget cite <id>` prints each dataset's citation, DOIs, licence and papers, the archives to cite with them (IDC, TCIA, GEO, the GDC), and every companion's citation and licence. Papers were checked against PubMed (the Coltea paper, which PubMed does not index, against Crossref).
