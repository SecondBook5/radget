# TCGA and CPTAC cohorts

radget registers every collection of The Cancer Genome Atlas (TCGA) and of the Clinical Proteomic Tumor Analysis Consortium (CPTAC) that the NCI Imaging Data Commons holds in release v25: 46 cohorts, 32 `tcga_*` and 14 `cptac_*`. Each is a dataset like any other in the registry, so `radget info`, `manifest`, `download`, `verify` and `cite` take its id. Together they hold 54,419 original series: 0.80 TB of radiology and 20.22 TB of whole-slide images.

## Where each part comes from

| Part | Source | How it is pinned and checked |
|---|---|---|
| Radiology (CT, MR, PET and others) and whole-slide images | NCI Imaging Data Commons, release v25 ([`radget idc`](idc.md)) | One data release; every series checked by file count and exact bytes |
| Open-access molecular and clinical files | NCI Genomic Data Commons ([`radget gdc`](gdc.md)) | The GDC data release; every file checked against the GDC's MD5 |
| Proteome and phosphoproteome reports (CPTAC) | NCI Proteomic Data Commons ([`radget pdc`](pdc.md)) | Every file checked against the PDC's MD5 |
| Tables and annotation files of the cohort's own TCIA pages | The Cancer Imaging Archive ([`radget tcia --files`](tcia.md)) | Every file pinned in the registry by name, size and sha256 |

The images come from IDC, not from TCIA directly: IDC has numbered releases, carries the slides, and its v25 index holds every public TCIA series of these cohorts except 78 CT series of CPTAC-CM. Slides are part of the default download, as for the lung cohorts, and they are most of the bytes, so name the groups you want when you do not need them. Each cohort's GDC and PDC companions come with a link table from imaging patient to molecular case (`links/`). IDC's analysis results (annotation sets made by people, `expert`, or by software, `ai`) are listed in every entry and fetched only on request (`--groups all`, or by name).

## Examples

```bash
radget info tcga_kirc                                     # groups, sizes, licence, companions, what is not fetched
radget manifest tcga_kirc --groups ct,mr                  # radiology only: 2,650 series, 91.5 GB
radget download tcga_kirc
radget manifest tcga_kirc --groups all --force            # with the slides (831 GB) and the annotation sets
radget manifest tcga_kirc --companions --no-images        # GDC files and the TCIA radiogenomics table
radget download tcga_kirc --companions --no-images        # then links/gdc_TCGA-KIRC.csv links patients to cases
radget download tcga_acc                                  # a cohort with slides only (431 GB)
radget cite cptac_ccrcc                                   # the collection, its GDC and PDC companions, the archives
```

Whole cohorts are large: `tcga_brca` with its slides is 1.81 TB. Run them as Slurm jobs ([guide](slurm.md)); the registry sets a number of shards per cohort so that one array task carries a few hundred GB.

## The cohorts

Series and sizes are those of the default download in the IDC v25 index (GB = 10^9 bytes).

| Cohort (`id`) | Default download | Series | Size | Of which slides | Licence | Companions |
|---|---|---|---|---|---|---|
| TCGA-ACC (`tcga_acc`) | **slides** | 323 | 431.1 GB | 431.1 GB | CC BY 3.0 | GDC TCGA-ACC |
| TCGA-BLCA (`tcga_blca`) | CT, MR, DX, CR, PT, **slides** | 1,977 | 933.0 GB | 875.0 GB | CC BY 3.0 | GDC TCGA-BLCA |
| TCGA-BRCA (`tcga_brca`) | MR, MG, **slides** | 4,988 | 1.81 TB | 1.72 TB | CC BY 3.0 | GDC TCGA-BRCA; TCIA files `tcga-breast-radiogenomics` |
| TCGA-CESC (`tcga_cesc`) | MR, **slides** | 1,092 | 338.9 GB | 329.4 GB | CC BY 3.0 | GDC TCGA-CESC |
| TCGA-CHOL (`tcga_chol`) | **slides** | 110 | 99.6 GB | 99.6 GB | CC BY 3.0 | GDC TCGA-CHOL |
| TCGA-COAD (`tcga_coad`) | CT, OT, **slides** | 1,535 | 461.7 GB | 457.2 GB | CC BY 3.0 | GDC TCGA-COAD |
| TCGA-DLBC (`tcga_dlbc`) | **slides** | 103 | 56.1 GB | 56.1 GB | CC BY 3.0 | GDC TCGA-DLBC |
| TCGA-ESCA (`tcga_esca`) | CT, **slides** | 522 | 253.3 GB | 242.3 GB | CC BY 3.0 | GDC TCGA-ESCA |
| TCGA-GBM (`tcga_gbm`) | **slides** | 2,053 | 655.3 GB | 655.3 GB | CC BY 3.0 | GDC TCGA-GBM; TCIA files `gbm-mr-ner-outcomes`, `tcga-gbm-qi-radiogenomics`, `tcga-gbm-radiogenomics` |
| TCGA-HNSC (`tcga_hnsc`) | **slides** | 1,263 | 574.0 GB | 574.0 GB | CC BY 3.0 | GDC TCGA-HNSC |
| TCGA-KICH (`tcga_kich`) | CT, MR, **slides** | 435 | 318.8 GB | 314.2 GB | CC BY 3.0 | GDC TCGA-KICH |
| TCGA-KIRC (`tcga_kirc`) | CT, MR, CR, **slides** | 4,827 | 922.7 GB | 831.2 GB | CC BY 3.0 | GDC TCGA-KIRC; TCIA files `tcga-kirc-radiogenomics` |
| TCGA-KIRP (`tcga_kirp`) | MR, CT, PT, **slides** | 1,149 | 432.4 GB | 422.2 GB | CC BY 3.0 | GDC TCGA-KIRP |
| TCGA-LGG (`tcga_lgg`) | **slides** | 1,572 | 1.19 TB | 1.19 TB | CC BY 3.0 | GDC TCGA-LGG; TCIA files `tcga-lgg-mask` |
| TCGA-LIHC (`tcga_lihc`) | MR, CT, PT, **slides** | 2,558 | 697.8 GB | 641.4 GB | CC BY 3.0 | GDC TCGA-LIHC |
| TCGA-LUAD (`tcga_luad`) | CT, PT, NM, **slides** | 2,232 | 665.9 GB | 646.3 GB | CC BY 3.0 | GDC TCGA-LUAD |
| TCGA-LUSC (`tcga_lusc`) | CT, PT, NM, **slides** | 1,891 | 640.0 GB | 625.0 GB | CC BY 3.0 | GDC TCGA-LUSC |
| TCGA-MESO (`tcga_meso`) | **slides** | 175 | 114.7 GB | 114.7 GB | CC BY 3.0 | GDC TCGA-MESO |
| TCGA-OV (`tcga_ov`) | CT, MR, OT, **slides** | 2,325 | 516.2 GB | 487.9 GB | CC BY 3.0 | GDC TCGA-OV; TCIA files `tcga-ov-proteogenomics`, `tcga-ov-radiogenomics` |
| TCGA-PAAD (`tcga_paad`) | **slides** | 466 | 317.1 GB | 317.1 GB | CC BY 3.0 | GDC TCGA-PAAD |
| TCGA-PCPG (`tcga_pcpg`) | **slides** | 385 | 354.7 GB | 354.7 GB | CC BY 3.0 | GDC TCGA-PCPG |
| TCGA-PRAD (`tcga_prad`) | MR, CT, PT, **slides** | 1,379 | 614.4 GB | 610.7 GB | CC BY 3.0 | GDC TCGA-PRAD |
| TCGA-READ (`tcga_read`) | MR, CT, **slides** | 564 | 142.7 GB | 142.3 GB | CC BY 3.0 | GDC TCGA-READ |
| TCGA-SARC (`tcga_sarc`) | MR, CT, **slides** | 923 | 1.15 TB | 1.15 TB | CC BY 3.0 | GDC TCGA-SARC |
| TCGA-SKCM (`tcga_skcm`) | **slides** | 950 | 738.8 GB | 738.8 GB | CC BY 3.0 | GDC TCGA-SKCM |
| TCGA-STAD (`tcga_stad`) | CT, **slides** | 1,505 | 709.8 GB | 686.5 GB | CC BY 3.0 | GDC TCGA-STAD |
| TCGA-TGCT (`tcga_tgct`) | **slides** | 413 | 472.9 GB | 472.9 GB | CC BY 3.0 | GDC TCGA-TGCT |
| TCGA-THCA (`tcga_thca`) | CT, PT, **slides** | 1,186 | 766.1 GB | 765.0 GB | CC BY 3.0 | GDC TCGA-THCA |
| TCGA-THYM (`tcga_thym`) | **slides** | 318 | 327.3 GB | 327.3 GB | CC BY 3.0 | GDC TCGA-THYM |
| TCGA-UCEC (`tcga_ucec`) | CT, MR, PT, CR, **slides** | 2,283 | 1.14 TB | 1.10 TB | CC BY 3.0 | GDC TCGA-UCEC |
| TCGA-UCS (`tcga_ucs`) | **slides** | 154 | 168.3 GB | 168.3 GB | CC BY 3.0 | GDC TCGA-UCS |
| TCGA-UVM (`tcga_uvm`) | **slides** | 150 | 102.3 GB | 102.3 GB | CC BY 3.0 | GDC TCGA-UVM |
| CPTAC-AML (`cptac_aml`) | CT, US, **slides** | 169 | 425.3 GB | 422.8 GB | CC BY 4.0 | GDC CPTAC-3; PDC PDC000554, PDC000556; TCIA files `cptac-aml` |
| CPTAC-BRCA (`cptac_brca`) | **slides** | 653 | 123.1 GB | 123.1 GB | CC BY 4.0 | GDC CPTAC-2; PDC PDC000120, PDC000121; IDC clinical table `idc-v25-cptac-brca-clinical` |
| CPTAC-CCRCC (`cptac_ccrcc`) | CT, MR, **slides** | 1,648 | 276.8 GB | 215.4 GB | CC BY 4.0 | GDC CPTAC-3; PDC PDC000127, PDC000128; IDC clinical table `idc-v25-cptac-ccrcc-clinical`; TCIA files `cptac-ccrcc-tumor-annotations` |
| CPTAC-CM (`cptac_cm`) | CT, MR, PT, **slides** | 597 | 156.3 GB | 141.4 GB | CC BY 4.0 | GDC CPTAC-3 |
| CPTAC-COAD (`cptac_coad`) | **slides** | 372 | 70.2 GB | 70.2 GB | CC BY 4.0 | GDC CPTAC-2; PDC PDC000116, PDC000117; IDC clinical table `idc-v25-cptac-coad-clinical` |
| CPTAC-GBM (`cptac_gbm`) | **slides** | 462 | 100.9 GB | 100.9 GB | CC BY 4.0 | GDC CPTAC-3; PDC PDC000204, PDC000205; IDC clinical table `idc-v25-cptac-gbm-clinical` |
| CPTAC-HNSCC (`cptac_hnscc`) | **slides** | 390 | 111.4 GB | 111.4 GB | CC BY 4.0 | GDC CPTAC-3; PDC PDC000221, PDC000222; IDC clinical table `idc-v25-cptac-hnscc-clinical`; TCIA files `cptac-hnscc-tumor-annotations` |
| CPTAC-LSCC (`cptac_lscc`) | CT, PT, **slides** | 1,314 | 509.7 GB | 479.6 GB | CC BY 4.0 | GDC CPTAC-3; PDC PDC000234, PDC000232; IDC clinical table `idc-v25-cptac-lscc-clinical` |
| CPTAC-LUAD (`cptac_luad`) | CT, PT, MR, **slides** | 1,585 | 521.5 GB | 481.9 GB | CC BY 4.0 | GDC CPTAC-3; PDC PDC000153, PDC000149; IDC clinical table `idc-v25-cptac-luad-clinical` |
| CPTAC-OV (`cptac_ov`) | **slides** | 222 | 58.4 GB | 58.4 GB | CC BY 4.0 | GDC CPTAC-2; PDC PDC000118, PDC000119; IDC clinical table `idc-v25-cptac-ov-clinical` |
| CPTAC-PDA (`cptac_pda`) | CT, MR, PT, US, **slides** | 1,690 | 170.1 GB | 102.9 GB | CC BY 4.0 | GDC CPTAC-3; PDC PDC000270, PDC000271; IDC clinical table `idc-v25-cptac-pda-clinical`; TCIA files `cptac-pda-tumor-annotations` |
| CPTAC-SAR (`cptac_sar`) | MR, CT, PT, **slides** | 570 | 98.6 GB | 83.4 GB | CC BY 4.0 | none |
| CPTAC-STAD (`cptac_stad`) | CT, US | 99 | 21.0 GB | none | CC BY 4.0 | GDC CPTAC-3; PDC PDC000614, PDC000615 |
| CPTAC-UCEC (`cptac_ucec`) | MR, CT, PT, US, **slides** | 2,842 | 257.3 GB | 177.1 GB | CC BY 4.0 | GDC CPTAC-3; PDC PDC000125, PDC000126; IDC clinical table `idc-v25-cptac-ucec-clinical`; TCIA files `cptac-ucec-tumor-annotations` |

GDC companions hold open-access files only: for TCGA the project's clinical and biospecimen supplements, masked somatic mutations, gene expression and copy number; for CPTAC the project's cases with the cohort's primary sites and disease types (CPTAC-3, or CPTAC-2 for breast, colon and ovary). PDC companions are the cohort's proteome and phosphoproteome studies (processed reports, `Protein Assembly`). `cptac_sar` has no companion: none of its imaging patients is a GDC case, and the PDC lists no study of it. `cptac_cm` has no PDC companion yet, because its PDC studies name no publication.

## What is not fetched, and why

A cohort whose registry entry leaves a part out says so: `radget info` shows it, `DATASET.json` records it, and `radget download` prints it before it starts.

- **TCGA-GBM** (`tcga_gbm`): Radiology images of TCIA's TCGA-GBM collection (73.51 GB as TCIA states): limited access under the TCIA Restricted licence, which needs a TCIA account and a signed licence agreement.
- **TCGA-HNSC** (`tcga_hnsc`): Radiology images of TCIA's TCGA-HNSC collection (129.63 GB as TCIA states): limited access under the TCIA Restricted licence, which needs a TCIA account and a signed licence agreement.
- **TCGA-LGG** (`tcga_lgg`): Radiology images of TCIA's TCGA-LGG collection (42.92 GB as TCIA states): limited access under the TCIA Restricted licence, which needs a TCIA account and a signed licence agreement.
- **CPTAC-CM** (`cptac_cm`): 78 CT series (11.0 GB) that TCIA's CPTAC-CM collection holds and IDC v25 lacks (counted on 2026-12-01): fetch the collection from TCIA with radget tcia CPTAC-CM --download.
- **CPTAC-GBM** (`cptac_gbm`): Radiology images of TCIA's CPTAC-GBM collection (41.1 GB as TCIA states): limited access under the TCIA Restricted licence, which needs a TCIA account and a signed licence agreement.
- **CPTAC-HNSCC** (`cptac_hnscc`): Radiology images of TCIA's CPTAC-HNSCC collection (246.08 GB as TCIA states): limited access under the TCIA Restricted licence, which needs a TCIA account and a signed licence agreement.
- **CPTAC-LSCC** (`cptac_lscc`): Radiology images of TCIA's CPTAC-LSCC collection that include the head (537.39 MB as TCIA states): limited access under the TCIA Restricted licence, which needs a TCIA account and a signed licence agreement.
- **CPTAC-STAD** (`cptac_stad`): Whole-slide images: TCIA publishes them only as an IBM Aspera package (1.1 TB as TCIA states), which radget fetches only by name: radget tcia cptac-stad --files --aspera.

Two kinds of data do not come with a cohort's download:

- **Restricted collections.** TCIA gives the radiology of TCGA-GBM, TCGA-LGG, TCGA-HNSC, CPTAC-GBM and CPTAC-HNSCC only to holders of a TCIA account with a signed licence agreement. These five are registered with their slides and companions.
- **IBM Aspera packages.** TCIA serves some downloads (CPTAC's slide packages, the BraTS masks of TCGA-GBM and TCGA-LGG) only through IBM's transfer software. `radget tcia <name> --files` lists them with their size, and [`--aspera`](tcia.md#ibm-aspera-packages) fetches them; a registered cohort's download does not. IDC holds the CPTAC slides themselves, except those of CPTAC-STAD.

TCIA pages that describe several cohorts at once (for example `crowds-cure-2018`, `saros`, `mrqy-quality-measures`, `pan-cancer-nuclei-seg`) are not copied into each cohort. List and fetch their files by name: `radget tcia <slug> --files`, then `--download`.
