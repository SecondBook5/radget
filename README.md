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

## Why radget

Public imaging collections change: series are revised, annotation sets are added, and counts drift between archives. For an analysis to be reproducible, its input has to be named exactly. Every `radget` download is pinned to one data release, lands in the same folder layout whatever the source, is checked file by file (exact bytes, or the provider's checksum), and leaves a manifest, a ledger and a dataset card that say what was fetched, from where, under which licence and when. Molecular data that belongs to the same patients (GEO, the NCI Genomic Data Commons, the Proteomic Data Commons) comes along on request, with a table that links each imaging patient to their molecular case. It is fast where it matters: the pipeline radget grew from downloaded NLST (209,147 series, 12.0 TB) on a Slurm cluster (MSK's IRIS) in about 50 minutes ([design](docs/design.md)).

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
  lnk --> coh["radget cohort<br/>chosen patients: tables, lockfile, manifests"]
  mf --> coh
  coh --> dl
```

## Modules

| Module | What it does |
|---|---|
| [`radget search`](docs/search.md) | Search registered datasets by disease, outcome, annotation, size and access, and a catalog of 468 public radiology datasets by keyword, modality and body region |
| [`radget find`](docs/find.md) | Find which IDC collections hold annotations of a structure, by method, age, sex, contrast and modality, with the command that fetches them |
| [`radget discover`](docs/discover.md) | List what a whole repository holds (IDC, TCIA, the AWS open data registry; Hugging Face and Zenodo by words), and which of it radget registers |
| [`radget capabilities`](docs/capabilities.md) | What radget supports for each registered dataset, as a table for programs |
| [`radget catalog`](docs/catalog.md) | Keep that catalog current: `update` it from radiology_dataset_db at a pinned commit, `mine` PubMed for dataset papers it lacks, `promote` the rows you reviewed |
| [`radget terms`](docs/terms.md) | Keep `radget find`'s term table current (for maintainers): `draft` what each IDC term denotes from the NCI Thesaurus, for a person to review, and `promote` the reviewed rows into it |
| [`radget info`](docs/info.md) | The dataset card: source, release, licence, citation, groups, companions and folders |
| [`radget list`](docs/list.md) | The registered datasets |
| [`radget manifest`](docs/manifest.md) | Build a dataset's versioned manifest (and its companions') |
| [`radget download`](docs/download.md) | Download from the manifest, one shard per Slurm task, resumable |
| [`radget verify`](docs/verify.md) | Check a download file by file; report link counts |
| [`radget check`](docs/check.md) | Try a dataset: build its manifest and download the smallest file of each group |
| [`radget cohort`](docs/cohort.md) | Choose patients from several datasets by their own clinical records, count each person once, see a report, then download only their images |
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

- **The registry**: [97 datasets](docs/datasets.md) by id, each with its groups, licence, citation and molecular companions. The [coverage table](docs/coverage.md) says what each one holds.
- **The catalog**: 468 public radiology datasets mined from the literature by the Pachter Lab, searchable with `radget search`. Rows that radget can fetch are marked.
- **The source modules**: any other public collection, folder, record, series, project or study of a source above, fetched with `--download` into the same layout.

What radget leaves out, such as controlled-access data and image conversion: [scope and limits](docs/scope.md). Missing a dataset or a source, or something does not work? [Open an issue](https://github.com/SecondBook5/radget/issues/new/choose).

## Installation

```bash
uv pip install "git+https://github.com/SecondBook5/radget@v0.3.1"
```

or

```bash
python -m pip install "git+https://github.com/SecondBook5/radget@v0.3.1"
```

`radget cohort`, `discover`, `check` and `capabilities` are newer than version 0.3.1. Until the next release, leave out `@v0.3.1` to have them. No clinician has reviewed the harmonized values of `radget cohort` yet: check those your study depends on against the source column that each one names.

radget needs Python 3.12 or later, and is developed and tested on Linux. From source:

```bash
git clone https://github.com/SecondBook5/radget.git
cd radget
python -m pip install .
```

For the exact tested versions (Python 3.13; `requirements.lock` also installs the development tools): `python -m pip install --require-hashes -r requirements.lock && python -m pip install --no-deps -e .`

`radget setup direct` installs gdown, which only Google Drive archives such as Coltea need. On a Slurm cluster, `slurm/setup_env.sh` builds a dedicated, pinned conda environment instead ([below](#running-on-a-slurm-cluster)).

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

# Choose patients of several datasets by their own records: clinical tables only, then counts, then images
radget cohort create liver-survival --disease liver-cancer --modality CT --require-outcome OS --accept-licence
radget cohort report liver-survival --markdown
radget cohort download liver-survival --groups ct --limit 1 --accept-licence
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
radget.cohort_create(
    "liver-survival",
    disease="liver-cancer",
    modality="CT",
    require_outcome="OS",
    accept_licence=True,
)
radget.cohort_report("liver-survival")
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

## [Manual](docs/index.md)

One page per module, with every option and an example in the shell and in Python. Also: [common options](docs/options.md), [layout](docs/layout.md), [running on a Slurm cluster](docs/slurm.md), [NLST](docs/nlst.md), [design and validation](docs/design.md), [contributing](CONTRIBUTING.md), [changelog](CHANGELOG.md).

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

<root>/cohorts/renal-cancer/                      made by radget cohort (private: its tables name patients)
├── cohort.toml                                   the recipe, as it was applied
├── cohort.lock.json                              releases, checksums and counts; no patient ids, so it can be shared
├── tables/                                       patients, outcomes, series, ... as Parquet
└── manifests/                                    the chosen patients' images, which stay in their datasets' folders
```

- **No identifiers in paths.** Folders are named by IDC series UUIDs, Synapse ids, GDC/PDC file ids, or a uuid5 of the TCIA SeriesInstanceUID. The private mapping lives only in the manifests, the link tables and the tables of your cohorts (mode 600), which never leave the cluster and are never committed.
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

Something stops with an error? See [troubleshooting](docs/troubleshooting.md).

## Datasets

- [Every registered dataset](docs/datasets.md), with its source and licence, and [what each is documented to hold](docs/coverage.md): diseases, annotations, clinical tables, outcomes.
- [Sizes, terms and companions](docs/selected_datasets.md) of the datasets asked for most, and [the TCGA and CPTAC cohorts](docs/tcga_cptac.md).

Each dataset keeps its own licence. One under non-commercial or unstated terms is downloaded only after you confirm them (`--accept-licence`).

## Citation

Cite radget as above (`radget cite` prints it, `--format bibtex` as BibTeX; GitHub shows "Cite this repository" from [CITATION.cff](CITATION.cff)), and the datasets you download (`radget cite <dataset>`). With IDC data, also cite the Imaging Data Commons:

Fedorov A, et al. National Cancer Institute Imaging Data Commons: Toward Transparency, Reproducibility, and Scalability in Imaging Artificial Intelligence. *Radiographics*. 2023;43(12):e230180. [doi:10.1148/rg.230180](https://doi.org/10.1148/rg.230180)

## License

radget is released under the [BSD 2-Clause License](LICENSE). It bundles and adapts BSD 2-Clause code and data from the Pachter Lab, and `radget find`'s term table is derived from the NCI Thesaurus (CC BY 4.0) with IDC's annotation names from idc-index-data (MIT); see [NOTICE](NOTICE). Each dataset keeps its own licence ([docs/datasets.md](docs/datasets.md), `radget cite`).

## Acknowledgments

radget's design follows [gget](https://github.com/scverse/gget), developed by Laura Luebbert in the lab of Lior Pachter: one free, open-source command-line tool and Python package, built from separate but interoperable modules that each do one task in a single line of code, with the same functions in Python as on the command line. Our module pages follow the format of gget's manual. We thank Dr. Lior Pachter for the inspiration.

> Luebbert L, Pachter L. Efficient querying of genomic reference databases with gget. *Bioinformatics*. 2023;39(1):btac836. [doi:10.1093/bioinformatics/btac836](https://doi.org/10.1093/bioinformatics/btac836). PMID: 36610989.

We thank Joseph Rich and the Pachter Lab for [radiology_dataset_db](https://github.com/pachterlab/radiology_dataset_db) and [tcia-radiology-processing](https://github.com/pachterlab/tcia-radiology-processing), both under the BSD 2-Clause License: radget bundles the former's literature-mined catalog of public radiology datasets for `radget search`, and adapts the latter's series filters (body region, contrast phase, usability). Their copyright notices are kept in [NOTICE](NOTICE) and in the adapted module.
