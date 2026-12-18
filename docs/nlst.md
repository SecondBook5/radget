# NLST: the legacy layout

The National Lung Screening Trial (NLST) collection was downloaded with radget's predecessor and verified on 2026-11-16: 209,147 of 209,147 IDC v25 series. It keeps the folders it had before the standard layout existed, through the legacy layout ([layout](layout.md)): the site file of the cluster that holds them names them (`layout = "legacy_nlst"` and a `[datasets.nlst.legacy]` table in `local/site.toml`, see [the cluster guide](slurm.md)); anywhere else NLST is a dataset in the standard layout like any other. With that site file, `radget download nlst` and `radget verify nlst` work on them unchanged, and `radget migrate nlst` can move them into the standard layout on request ([migrate](migrate.md)):

```
<data_root>/{ct,pathology,expert}/...      data
<manifest_root>/idc_v25/                   manifest (40 shards), ledger, verification records
<logs>/                                    Slurm logs
```

| Group | Content | Series | Files | Size |
|---|---|---|---|---|
| `ct` (default) | original NLST trial CT | 203,087 | 21,080,927 | 11.1 TB |
| `pathology` (default) | pathology whole-slide images (SM) | 1,259 | 7,213 | 0.87 TB |
| `expert` (default) | human-made annotations (below) | 4,801 | 9,061 | 13 GB |
| `ai` (off) | AI-made annotations: TotalSegmentator **v1.5.6** SEG + radiomics, nnU-Net/BPR, BAMF-AIMI (an old TotalSegmentator version; fetch only if you need these exact masks) | 383,453 | 383,453 | 14.3 TB |

Cite the NLST TCIA DOI [10.7937/TCIA.HMQ8-J677](https://doi.org/10.7937/TCIA.HMQ8-J677). The full clinical dataset needs a CDAS application through the Cancer Data Access System (https://cdas.cancer.gov).

### The expert annotations

| Set | What was made | By whom | In IDC |
|---|---|---|---|
| **LIDC-annot-NLST501** ([10.7937/y2dx-e334](https://doi.org/10.7937/y2dx-e334), 2026) | 501 patients (152 cancer, 349 not), one scan each, each read 4 times by 4 of 20 radiologists who were blinded to clinical data. Up to 6 most suspicious nodules (4-30 mm) or masses per read were segmented by hand in 3D and rated for malignancy (1-10), spiculation, texture, calcification and more. Totals: 23,099 lesions reported, 6,505 masks. | 20 radiologists (8 junior, 7 mid, 5 senior) | 2,004 SEG (one per read; nodules drawn by hand, lungs added by TotalSegmentator) plus 24 corrected CT series (duplicate or missing slices fixed) |
| **NLSTSeg** ([10.5281/zenodo.17362624](https://doi.org/10.5281/zenodo.17362624); Chen et al. 2025, *Scientific Data*) | Manual 3D masks of suspicious lesions, coded as tumor or nodule with lobe location; 705 lesions on 596 CT series | "Expert" (the record gives no names or count) | 601 SEG, plus 1,202 SR of pyradiomics shape and first-order features |
| **NLST-Sybil** ([10.5281/zenodo.15643334](https://doi.org/10.5281/zenodo.15643334); Mikhael et al. 2023, *JCO*) | Bounding boxes, on contiguous axial slices, around suspicious lesions in screening CTs of participants diagnosed with cancer within a year, including at the site of a later cancer. Located using NLST's biopsy-confirmed cancer data. | 2 fellowship-trained thoracic radiologists, working together | 970 SR (boxes only, no masks), 581 patients |

**Limits of these sets:**
- **Low reader agreement.** In LIDC-annot-NLST501, agreement between readers is low (Krippendorff's α 0.15-0.23), and its cohort is cancer-enriched.
- **Ratings aren't in IDC.** Its malignancy and feature ratings are CSV tables on the TCIA page, fetched by `radget download nlst --extras` (below).
- **Five masks lack a CT link.** Five NLSTSeg masks have no source series recorded in IDC.

**Linking a mask to its CT:** each SEG row in the manifest has `segmented_relpath`, the folder of the CT the mask was drawn on (2,600 of 2,605 masks). LIDC's 96 masks on corrected CTs point to the corrected series in `expert/lidc_annot_nlst501/`.

**IDC versus TCIA:**
- **CT matches TCIA closely, not exactly.** IDC has 26,254 subjects, 73,113 studies, 203,087 series and 21,080,927 images. TCIA's NLST page lists 26,254 / 73,116 / 203,099 / 21,082,265.
- **The gap is not a removal.** No NLST CT series appears in IDC's prior-versions index. Why IDC lacks those 12 series is unknown.
- **CT has been stable since v4.** Every NLST CT series was added in IDC v4 and never revised.

### Slice references need a slice map

IDC names DICOM instances by random UUID, so file names say nothing about slice order: order slices by `ImagePositionPatient` along the slice normal. Anything that refers to DICOM slices (the SEG masks, the Sybil SR boxes, the LIDC tables, the New-lesion points and `nlst_ctab.sct_slice_num`) can only be carried over to a converted volume (NIfTI, for example) through a per-series map from `SOPInstanceUID` / `InstanceNumber` / `ImagePositionPatient` to the converted slice index. Record that map when converting.

### TCIA extras (what IDC doesn't carry)

`radget download nlst --extras --no-images` fetches from TCIA what IDC lacks for NLST, through TCIA's NLST REST API (no NBIA Data Retriever). It needs `idc-index` only to work out which series are missing.

| What | Size |
|---|---|
| NLST public clinical tables (canc, ctab, ctabc, prsn, screen) **with their data dictionaries** (IDC has the tables but not the dictionaries), plus two pathology participant tables | 2.3 MB |
| LIDC-annot-NLST501 annotation, rating, reader, series and correction CSVs, plus the reader instructions | 6.6 MB |
| NLST-New-lesion-LongCT ([10.7937/eyvh-ag54](https://doi.org/10.7937/eyvh-ag54)): 152 new-lesion point annotations and the registered-pair tables. Its 242 source CT series are all in IDC. Its 37 GB NIfTI package needs IBM Aspera: [`radget tcia nlst-new-lesion-longct --files --aspera`](tcia.md#ibm-aspera-packages). | 0.3 MB |
| TCIA's full CT series list (`manifest-NLST_allCT.tcia`) | 12.7 MB |
| **The 12 CT series TCIA has and IDC v25 doesn't** (2 participants), from TCIA's NLST REST API | 0.7 GB |

- **Pinned files:** every file must match the sha256 and size in `src/radget/data/nlst_tcia_files.tsv`, recorded 2026-11-15. If TCIA changes a file, the run fails and keeps the new copy as `<name>.unexpected` for review.
- **The 12 series:** each is checked for exact file count and bytes against TCIA's metadata, then made read-only. Folders are named `uuid5(OID, SeriesInstanceUID)`, so no identifiers appear in paths, and `tcia/tcia_only_series.csv` holds the mapping. `tcia/PROVENANCE.tsv` logs every fetch.

It writes next to the legacy folders (`tcia/` and `dicom/ct_tcia/`, beside `dicom/{ct,pathology,expert}/`); in the standard layout these extras have no folder yet, so `--extras` is refused there. The run ends by making `<root>/nlst/clinical/`: the clinical package (`package-nlst-780.2021-05-28.zip`, a zip that holds a zip whose tables are each zipped again) extracted under its published name, with `README.txt` and `CLINICAL.json` ([`radget clinical`](clinical.md)). Its result is under `extras.clinical` and never changes the exit status. On a machine with internet access but no access to the cluster's storage, stage them and copy them over through the cluster's transfer node:

```bash
radget download nlst --extras --no-images --data-root ~/nlst_tcia_staging/dicom    # ~0.7 GB; safe to rerun
rsync -av ~/nlst_tcia_staging/ <user>@<transfer node>:<the folder above data_root>/
```

The clinical folder is made where the layout puts it, so on the staging machine it lands under that machine's root. Once the files are copied over, run `radget clinical nlst` on the cluster to make it there.

## Licences and citation

- **Licences:** CT and annotations are CC BY 4.0; IDC lists the pathology as CC BY 3.0 (TCIA lists the slides as CC BY 4.0). Each manifest's `summary.json` lists the licences of what it selected, and every shard row carries its own.
- **Citation:** `radget cite nlst` (the NLST TCIA DOI, IDC and TCIA), plus the DOI of every annotation set you use (`analysis_results` in `summary.json`).
