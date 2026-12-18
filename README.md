# radget

[![CI](https://github.com/SecondBook5/radget/actions/workflows/ci.yml/badge.svg)](https://github.com/SecondBook5/radget/actions/workflows/ci.yml)
[![Live sources](https://github.com/SecondBook5/radget/actions/workflows/live.yml/badge.svg)](https://github.com/SecondBook5/radget/actions/workflows/live.yml)
[![License: BSD-2-Clause](https://img.shields.io/badge/license-BSD--2--Clause-blue.svg)](LICENSE)
[![Python 3.12+](https://img.shields.io/badge/python-3.12%2B-blue.svg)](pyproject.toml)
[![Version 0.3.1](https://img.shields.io/badge/version-0.3.1-informational.svg)](CHANGELOG.md)
[![IDC data release v25](https://img.shields.io/badge/IDC-v25-lightgrey.svg)](src/radget/data/datasets.toml)

`radget` is a free, open-source command-line tool and Python package that enables efficient retrieval of public medical imaging datasets. `radget` consists of separate but interoperable modules, each designed to find, download, verify or cite one dataset source in a single line of code.

radget's design follows [gget](https://github.com/scverse/gget), by Laura Luebbert and Lior Pachter ([Acknowledgments](#acknowledgments)).

![radget's modules, each with one command, its Python form and what it returns](docs/figures/overview.svg)

If you use `radget` in a publication, please cite it, and the datasets you download (`radget cite <dataset>`):

```
Book AJ. radget: efficient retrieval of public medical imaging datasets (version 0.3.1). Memorial Sloan Kettering Cancer Center, Advanced Computing and Oncology Lab. 2026. https://github.com/SecondBook5/radget
```

## Installation

```bash
uv pip install "git+https://github.com/SecondBook5/radget@v0.3.1"
```

or

```bash
python -m pip install "git+https://github.com/SecondBook5/radget@v0.3.1"
```

radget needs Python 3.12 or later, and is developed and tested on Linux. From source:

```bash
git clone https://github.com/SecondBook5/radget.git
cd radget
python -m pip install .
```

For the exact tested versions (Python 3.13; `requirements.lock` also installs the development tools): `python -m pip install --require-hashes -r requirements.lock && python -m pip install --no-deps -e .`

`radget setup direct` installs gdown, which only Google Drive archives such as Coltea need. On a Slurm cluster, `slurm/setup_env.sh` builds a dedicated, pinned conda environment instead ([below](#running-on-a-slurm-cluster)).

## [Manual](docs/index.md)

One page per module, with every option and an example in the shell and in Python. Also: [common options](docs/options.md), [layout](docs/layout.md), [running on a Slurm cluster](docs/slurm.md), [NLST](docs/nlst.md), [design and validation](docs/design.md), [contributing](CONTRIBUTING.md), [changelog](CHANGELOG.md).

## Quick start

Command line:

```bash
# Find public lung CT datasets, in the registry and the literature catalog
radget search lung --modality CT

# Find collections that have kidney tumours annotated
radget find kidney tumor

# Read a dataset's card: licence, citation, groups, molecular data
radget info nsclc_radiogenomics

# See what the Imaging Data Commons holds for TCGA-LUAD, by modality
radget idc tcga_luad

# Try a dataset: 5 of the 936 series of RIDER Lung CT (43 GB in all), each checked and made read-only
radget download rider_lung_ct --limit 5

# Count what is on disk against the manifest (after this pilot it reports the rest as missing and exits 1)
radget verify rider_lung_ct

# See the molecular files of a GDC project and of a GEO series
radget gdc TCGA-LUAD
radget geo GSE103584

# Get the citations and licences
radget cite rider_lung_ct --format bibtex
```

Python:

```python
import radget

radget.search("lung", modality="CT")
radget.find(["kidney", "tumor"])
radget.info("nsclc_radiogenomics")
radget.idc("tcga_luad")
radget.download("rider_lung_ct", limit=5)
radget.verify("rider_lung_ct")
radget.gdc("TCGA-LUAD")
radget.geo("GSE103584")
radget.cite("rider_lung_ct", format="bibtex")
```

Datasets land in `~/radget_data` unless `RADGET_ROOT` or `--root` says otherwise. Whole datasets are large (TCGA-LUAD with slides 666 GB, NLST 12 TB): run them as [Slurm jobs](#running-on-a-slurm-cluster). `radget download tcga_luad --companions --no-images` fetches the cohort's molecular files (8 GB). `python examples/synthetic_dataset.py` runs search, info, a pinned download, deep verification and a citation offline, on synthetic data.

#### Try it in your browser

[![Open in Colab](https://colab.research.google.com/assets/colab-badge.svg)](https://colab.research.google.com/github/SecondBook5/radget/blob/main/examples/quickstart.ipynb) [`examples/quickstart.ipynb`](examples/quickstart.ipynb): find a dataset, download a CT series, check it, look at it and cite it.

### Use with Claude Code <!-- guard: allow no-ai-attribution -->

[`skills/radget/`](skills/radget/SKILL.md) is a skill that teaches Claude Code radget's workflow: find, size, settle the scope, confirm licence terms with the user, pilot, download (as Slurm arrays on a cluster), verify and cite. Install it as a plugin: <!-- guard: allow no-ai-attribution -->

```text
/plugin marketplace add SecondBook5/radget
/plugin install radget@radget
```

Or copy the folder to `~/.claude/skills/radget/`. If radget is missing, the skill asks before installing it into an environment of its own. <!-- guard: allow no-ai-attribution -->

## Why radget

Public imaging collections change: series are revised, annotation sets are added, and counts drift between archives. For an analysis to be reproducible, its input has to be named exactly. Every `radget` download is pinned to one data release, lands in the same folder layout whatever the source, is checked file by file (exact bytes, or the provider's checksum), and leaves a manifest, a ledger and a dataset card that say what was fetched, from where, under which licence and when. Molecular data that belongs to the same patients (GEO, the NCI Genomic Data Commons, the Proteomic Data Commons) comes along on request, with a table that links each imaging patient to their molecular case. It is fast where it matters: the pipeline radget grew from downloaded NLST (209,147 series, 12.0 TB) on a Slurm cluster (MSK's IRIS) in about 50 minutes ([design](docs/design.md)).

## Modules

| Module | What it does |
|---|---|
| [`radget search`](docs/search.md) | Search registered datasets and a catalog of 468 public radiology datasets by keyword, modality and body region |
| [`radget find`](docs/find.md) | Find which IDC collections hold annotations of a structure, by method, age, sex, contrast and modality, with the command that fetches them |
| [`radget catalog`](docs/catalog.md) | Keep that catalog current: `update` it from radiology_dataset_db at a pinned commit, `mine` PubMed for dataset papers it lacks, `promote` the rows you reviewed |
| [`radget terms`](docs/terms.md) | Keep `radget find`'s term table current (for maintainers): `draft` what each IDC term denotes from the NCI Thesaurus, for a person to review, and `promote` the reviewed rows into it |
| [`radget info`](docs/info.md) | The dataset card: source, release, licence, citation, groups, companions and folders |
| [`radget list`](docs/list.md) | The registered datasets |
| [`radget manifest`](docs/manifest.md) | Build a dataset's versioned manifest (and its companions') |
| [`radget download`](docs/download.md) | Download from the manifest, one shard per Slurm task, resumable |
| [`radget verify`](docs/verify.md) | Check a download file by file; report link counts |
| [`radget import`](docs/import.md) | Copy in a file you already have: a manual companion's (pinned by its sha256) or one of a download's (checked against the provider's checksum) |
| [`radget unpack`](docs/unpack.md) | Extract a checked ZIP archive into a new, empty folder, refusing unsafe members |
| [`radget clinical`](docs/clinical.md) | Make a dataset's clinical folder: its clinical tables under their published names, archives extracted, each checked against its download |
| [`radget cite`](docs/cite.md) | Citations and licences, as text or BibTeX; with no dataset, radget's own |
| [`radget setup`](docs/setup.md) | Install or check what one source needs |
| [`radget migrate`](docs/migrate.md) | Move a dataset from an older layout into the standard one, on request |
| [`radget idc`](docs/idc.md) · [`tcia`](docs/tcia.md) · [`synapse`](docs/synapse.md) · [`direct`](docs/direct.md) · [`zenodo`](docs/zenodo.md) · [`midrc`](docs/midrc.md) | Image sources: NCI Imaging Data Commons, The Cancer Imaging Archive (its series, and with `--files` the other files of a collection's or analysis result's page; `--aspera` adds its IBM Aspera packages), Synapse, pinned archives, Zenodo records, and data files of the MIDRC data commons chosen by object id (API key, data use agreement confirmed) |
| [`radget geo`](docs/geo.md) · [`gdc`](docs/gdc.md) · [`pdc`](docs/pdc.md) | Molecular companions: NCBI GEO, NCI Genomic Data Commons, NCI Proteomic Data Commons |

Every module is also a Python function with the same name and arguments (`radget.search`, `radget.info`, `radget.idc`, ...; `radget catalog <action>` is `radget.catalog_<action>`, and `radget terms <action>` is `radget.terms_<action>`). Tables come back as JSON on the command line and as DataFrames in Python; `-o` saves, `--csv` gives CSV, and `-q` silences progress ([common options](docs/options.md)).

### Three ways in

- **The registry** (`datasets.toml`): 82 datasets: NLST, the 46 TCGA and CPTAC cohorts of IDC ([guide](docs/tcga_cptac.md)), six further lung collections, Pediatric-CT-SEG, the two MIDRC-RICORD chest CT collections (COVID-19 positive and negative), two lymph node collections, 13 more IDC collections of the lung, breast, liver, prostate and brain (so that every collection BAMF's AIMI segmentations annotate is registered), two lung cancer collections that pair imaging with pathology slides (`lung_fused_ct_pathology`: CT with the tumour mapped onto it from histology; `brain_mets_lung_mri_path_segs`: MRI of brain metastases), Coltea, MSK-MIND, and seven Zenodo records (SynthRAD2025 paired CT and MR/CBCT, a RECIST CT set, RAD-ChestCT, the TotalSegmentator MRI dataset, the WAW-TACE multiphase liver CT dataset, the CHAOS abdominal CT and MR segmentation challenge data, the BAMF-AIMI segmentations with their reviewers' ratings), each with its groups, licence, citation and companions. `radget manifest`, `download`, `verify` and `cite` take their ids.
- **The catalog**: 468 public radiology datasets mined from the literature by the Pachter Lab, searchable with `radget search`; rows that radget can fetch are marked. The bundled file is pinned to one upstream commit by its sha256, and `radget catalog` updates it, mines PubMed for papers it lacks and adds the rows a person has reviewed, never without `--execute`.
- **The source modules**: any public IDC or TCIA collection, Synapse folder, pinned archive, Zenodo record, GEO series, GDC project or PDC study, or a selection of open MIDRC data files (a CSV of object ids), fetched with `--download` into the same layout as a registered dataset.

### What radget does not do

- **Controlled-access data:** it is counted and refused, never fetched; so are restricted Zenodo records and TCIA's limited-access collections (the radiology of TCGA-GBM, for example), which a cohort's entry names under `not_fetched`.
- **Installing IBM Aspera:** TCIA serves some downloads only through IBM's transfer software. radget fetches them with IBM's `ascli`, which you [install yourself](docs/tcia.md#ibm-aspera-packages): for `brain_mets_lung_mri_path_segs`, for the slides of `lung_fused_ct_pathology` (`--companions`), and for any TCIA page with `radget tcia <name> --files --aspera`.
- **Conversion or processing:** radget ends at a verified copy, as the provider delivers it (no DICOM-to-NIfTI conversion, segmentation or de-identification). Archives stay packed; `radget unpack` extracts one into a separate folder, only on request (the one exception is a dataset's clinical folder, a copy that `radget download --companions` and `radget clinical` make of its clinical tables, with their archives extracted).
- **Fetching from unvetted shares:** a file published only on a personal share is downloaded by you and copied in with `radget import`, which pins and verifies it.
- **Using data under terms you have not accepted:** a dataset with a non-commercial or unstated licence is downloaded only after an explicit confirmation (`--accept-licence`), which its card records.
- **Deleting or overwriting:** finished objects are read-only, and moving a dataset (`radget migrate --execute`) happens only on request, by renaming, with verification before and after.
- **Hosting data:** every object comes from its provider, under the provider's licence.

Missing a dataset or a source, or something does not work? [Open an issue](https://github.com/SecondBook5/radget/issues/new/choose).

## How it works

```mermaid
flowchart LR
  reg["datasets.toml<br/>sources, groups, licences,<br/>citations, companions"] --> man["radget manifest"]
  src[("IDC · TCIA · Synapse · archives · Zenodo · MIDRC<br/>GEO · GDC · PDC")] --> man
  man --> mf["manifests/&lt;source&gt;/&lt;release&gt;/<br/>shards + summary.json (sha256)"]
  mf --> dl["radget download<br/>one Slurm task per shard"]
  src --> dl
  dl --> img["images/ · companions/<br/>checked, read-only"]
  dl --> led["ledger/ · DATASET.json"]
  dl --> lnk["links/<br/>PatientID ↔ molecular case"]
  own[/"a file you downloaded"/] --> imp["radget import"]
  imp --> img
  mf --> ver["radget verify"]
  img --> ver
  img --> unp["radget unpack<br/>checked, into a new folder"]
  ver --> rep["verification_&lt;UTC&gt;.json<br/>counts only"]
```

## Running on a Slurm cluster

Run these on the login node; every heavy step is a Slurm job. The partitions named here (`cpushort`, `cpu`) are those of the IRIS cluster the wrappers were written on; use your cluster's. `<checkout>` is where you clone radget on the cluster's data storage. Datasets land under the cluster's cohort root, which its site file names (`local/site.toml`, see [the cluster guide](docs/slurm.md); set `RADGET_ROOT` for another), and logs in `<root>/<dataset>/logs/`.

```bash
# 0. The code
git clone https://github.com/SecondBook5/radget.git <checkout>
cd <checkout>

# 1. Can compute nodes reach PyPI, conda-forge, GitHub and IDC's buckets? (rerun after step 2 for free space)
srun -p cpushort --time=00:10:00 --mem=4G bash slurm/check_env.sh

# 2. The pinned env shared by every dataset (IDC_ENV, which a cluster sets in local/site.sh); safe to rerun
srun -p cpushort --time=01:00:00 --cpus-per-task=4 --mem=16G bash slurm/setup_env.sh

# 3. Manifests: one dataset, or every IDC dataset that has none yet
bash slurm/submit.sh tcga_luad manifest
bash slurm/submit.sh all manifest

# 4. Pilot: 20 objects of shard 0, then read the log for MB/s and failures
IDC_LIMIT=20 bash slurm/submit.sh tcga_luad download --array=0 --partition=cpushort --time=02:00:00

# 5. The whole dataset (one array task per shard), its companions, and verification
bash slurm/submit.sh tcga_luad download
bash slurm/submit.sh tcga_luad companions
IDC_DEEP=1 bash slurm/submit.sh tcga_luad verify

# 6. Check the jobs: submission success is not job success
sacct -j <jobid> --format=JobID,State,Elapsed,MaxRSS
```

`submit.sh` sets the job name, the log folder and the array size from the built manifest; further arguments go to `sbatch`. NLST's original commands (`sbatch slurm/download.sbatch`, `NLST_DEEP=1 sbatch slurm/verify.sbatch`) still work unchanged; a plain `sbatch` of any other dataset stops before doing anything. Settings for one run (`IDC_LIMIT`, `IDC_FORCE`, `IDC_DEEP`, `IDC_WORKERS`, `IDC_DATA`, ...) are in [docs/slurm.md](docs/slurm.md).

## Outputs and layout on disk

Every dataset, from every source, lands in the same structure under one root (`--root`, else `RADGET_ROOT`, else a site file's root, else `~/radget_data`):

```
<root>/tcga_luad/
├── DATASET.json                                  dataset card: source, release, licence, citation, counts (no identifiers)
├── images/
│   ├── ct/3f/3f2a…-…/                            one folder per series, named by IDC's crdc_series_uuid
│   └── pathology/a0/a07c…-…/                     slide microscopy
├── companions/gdc/TCGA-LUAD/
│   └── gene_expression_quantification/5d/5d1e…-…/5d1e…-….tsv   named by the GDC file_id
├── manifests/
│   ├── idc/v25/                                  shard_NNN.csv, summary.json, ledger/, verification_<UTC>.json
│   └── gdc/dr46.0/                               … plus cases.csv
├── links/gdc_TCGA-LUAD.csv                       imaging PatientID ↔ GDC case and samples (private)
└── logs/
```

- **No identifiers in paths.** Folders are named by IDC series UUIDs, Synapse ids, GDC/PDC file ids, or a uuid5 of the TCIA SeriesInstanceUID. The private mapping lives only in the manifests and link tables (mode 600), which never leave the cluster and are never committed.
- **One layout, written once.** [docs/layout.md](docs/layout.md) and the machine-readable [layout.toml](src/radget/data/layout.toml); a test builds every registered dataset's folders from the registry and checks them against it.
- **One exception, at one site.** A cluster that downloaded NLST before radget had this layout keeps those folders through an explicit legacy layout, which its site file declares; `radget migrate nlst` can move them later, with verification, never automatically ([docs/nlst.md](docs/nlst.md)). Everywhere else NLST lands in the standard layout.

## Verification and provenance

| What | How |
|---|---|
| Release pinned | IDC: `idc-index-data==25.0.5` (v25); the build stops if the installed index differs. GDC: the data release (`dr46.0`). Zenodo: the record id of one version (a new version is a registry change). Others: the build date, with study and entity versions recorded. |
| Manifest can't drift | `summary.json` holds the sha256 of every shard; download and verify refuse a changed shard. |
| Every object checked | IDC and TCIA series: exact file count and bytes. GDC, PDC, Synapse, Zenodo and MIDRC files: the provider's MD5. Archives: the pinned sha256. GEO: sha256 recorded at download; IBM Aspera packages: exact size, and sha256 recorded at download; imported files: sha256 at import (checked against `--expect-sha256` or the registry's pin). Objects download into `.partial`, are checked, renamed into place and made read-only. |
| Provenance per object | `ledger/shard_NNN.tsv`: id, release, files, bytes, UTC time, Slurm job (and sha256 for single files), written as each object is placed. |
| Dataset card | `DATASET.json`: source, release, retrieval time (UTC, ISO 8601), licence, citation, DOIs, counts per group, manifest sha256s, the registry's and the dataset entry's sha256, radget version and commit, last verification. |
| One report schema | `verification_<UTC>.json` (`radget.verification/1`) for every source, with link counts for companions; counts only, never identifiers. |
| New content needs a decision | Every IDC (or TCIA, Synapse, Zenodo) object must fit a group of the registry; a new modality, analysis result, file or IBM Aspera package stops the build and is named, and so does a Zenodo record whose licence changed. |

Details: [docs/verify.md](docs/verify.md).

## Selected datasets

Every registered dataset, with its licence, is in [docs/datasets.md](docs/datasets.md). Sizes are from the IDC v25 index, the Zenodo API or TCIA (GB = 10^9 bytes) and cover the default groups.

| Dataset (`id`) | Source | Default download | Series | Size | Licence | Companions |
|---|---|---|---|---|---|---|
| NLST (`nlst`) | IDC | CT, pathology, expert annotations | 209,147 | 12.0 TB | CC BY 4.0; slides CC BY 3.0 | |
| The 46 TCGA and CPTAC cohorts (`tcga_*`, `cptac_*`; [one row each](docs/tcga_cptac.md)) | IDC | every original modality and the **slides** (19 cohorts have slides only, one radiology only) | 54,419 | 21.0 TB (slides 20.2 TB) | CC BY 3.0 (TCGA), CC BY 4.0 (CPTAC) | GDC project or cases; PDC proteome and phosphoproteome (CPTAC); files of the cohort's own TCIA pages |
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

- **Non-commercial:** `nsclc_radiomics` and `nsclc_radiomics_genomics` (CC BY-NC 3.0), `midrc_ricord_1a`, `midrc_ricord_1b`, `duke_breast_cancer_mri` and `synthrad2025_train` (CC BY-NC 4.0) and `chaos` (CC BY-NC-SA 4.0) are for non-commercial use only, and `rad_chestct` is granted by Duke University on request; each asks for a confirmation (`--accept-licence`).
- **Zenodo:** each entry pins one version of the record. RAD-ChestCT's files are restricted (granted by Duke University on request), so radget registers it but does not fetch it. SynthRAD2025's main record (doi:10.5281/zenodo.14918089) puts MR-to-CT in Task 1 and CBCT-to-CT in Task 2, each with head and neck, thorax and abdomen cases; only Task 1 is fetched by default (`--groups all` adds Task 2), and centre D's cases are published separately, under a challenge-only licence. TotalSegmentator MRI does not list its 50 structures.
- **Manual companion:** `ct_lymph_nodes` carries the refined lymph node masks and stations of Bouget et al. for its 89 mediastinal patients (`CT_NIH_Annotations.zip`, published on Google Drive; the registry pins its sha256 and size, so any other file is refused). You download the file and run `radget import ct_lymph_nodes <file> --accept-licence`; no licence is stated for it, so ask the authors before redistributing it ([import](docs/import.md)).
- **Analysis results** (IDC's expert and AI-made annotation sets) are listed in every IDC entry so that a new one stops the build, and fetched only on request (`--groups all` or by name).
- **Companions:** GDC open-access files only (clinical and biospecimen supplements, masked somatic mutations, gene expression, copy number); controlled-access data is out of scope, counted and left out. GEO series: matrix and supplementary files. PDC: processed reports (Protein Assembly). TCIA files: the tables and annotation files of a cohort's own TCIA pages, each pinned by name, size and sha256. TCIA's IBM Aspera packages: pinned by number of files and bytes.
- **TCGA and CPTAC:** all 46 cohorts of IDC v25 are registered alike ([guide](docs/tcga_cptac.md)). Slides are part of the default download and most of its bytes (`tcga_brca`: 1.81 TB), so name the groups you want (`--groups ct,mr`). What a cohort leaves out, such as radiology that is restricted at TCIA, is in its `not_fetched`, which `radget info` shows and `radget download` prints.
- **Citations:** `radget cite <id>` prints each dataset's citation, DOIs, licence and papers, the archives to cite with them (IDC, TCIA, GEO, the GDC), and every companion's citation and licence. Papers were checked against PubMed (the Coltea paper, which PubMed does not index, against Crossref).

## Troubleshooting

- **"Permission denied (<folder>); set RADGET_ROOT or pass --root":** the cohort root cannot be written. It is `~/radget_data` unless `RADGET_ROOT`, `--root` or a site file names another folder.
- **"fit no group":** the source holds something the registry entry does not list (a new modality or analysis result); decide where it belongs, then add it to a group.
- **A shard "does not match the sha256 in summary.json":** the manifest changed while a download used it; rebuild on purpose with `--force`, then rerun.
- **Failed objects** are listed in `ledger/shard_NNN.failed.tsv`; rerunning retries them, and finished objects are never fetched again. An access refusal (HTTP 401 or 403) stops the shard at once.
- **"need your explicit confirmation":** the dataset's licence is non-commercial or not stated; read it (`radget info <dataset>`), then rerun with `--accept-licence` (Slurm: `IDC_ACCEPT_LICENCE=1`) if your use complies.

More on running under Slurm: [docs/slurm.md](docs/slurm.md).

## Citation

Cite radget as above (`radget cite` prints it, `--format bibtex` as BibTeX; GitHub shows "Cite this repository" from [CITATION.cff](CITATION.cff)), and the datasets you download (`radget cite <dataset>`). With IDC data, also cite the Imaging Data Commons:

Fedorov A, et al. National Cancer Institute Imaging Data Commons: Toward Transparency, Reproducibility, and Scalability in Imaging Artificial Intelligence. *Radiographics*. 2023;43(12):e230180. [doi:10.1148/rg.230180](https://doi.org/10.1148/rg.230180)

## License

radget is released under the [BSD 2-Clause License](LICENSE). It bundles and adapts BSD 2-Clause code and data from the Pachter Lab, and `radget find`'s term table is derived from the NCI Thesaurus (CC BY 4.0) with IDC's annotation names from idc-index-data (MIT); see [NOTICE](NOTICE). Each dataset keeps its own licence ([docs/datasets.md](docs/datasets.md), `radget cite`).

## Acknowledgments

radget's design follows [gget](https://github.com/scverse/gget), developed by Laura Luebbert in the lab of Lior Pachter: one free, open-source command-line tool and Python package, built from separate but interoperable modules that each do one task in a single line of code, with the same functions in Python as on the command line. Our module pages follow the format of gget's manual. We thank Dr. Lior Pachter for the inspiration.

> Luebbert L, Pachter L. Efficient querying of genomic reference databases with gget. *Bioinformatics*. 2023;39(1):btac836. [doi:10.1093/bioinformatics/btac836](https://doi.org/10.1093/bioinformatics/btac836). PMID: 36610989.

We thank Joseph Rich and the Pachter Lab for [radiology_dataset_db](https://github.com/pachterlab/radiology_dataset_db) and [tcia-radiology-processing](https://github.com/pachterlab/tcia-radiology-processing), both under the BSD 2-Clause License: radget bundles the former's literature-mined catalog of public radiology datasets for `radget search`, and adapts the latter's series filters (body region, contrast phase, usability). Their copyright notices are kept in [NOTICE](NOTICE) and in the adapted module.
