# Changelog

All notable changes to radget are recorded here. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and versions follow [Semantic Versioning](https://semver.org/).

## [Unreleased]

## [0.4.0] - 2026-12-30

### Added

- `radget cohort`: patients from several datasets, chosen by their own records. `create` reads the clinical tables (never images), applies a recipe and writes relational Parquet tables, a lockfile without patient ids and the manifests of the chosen patients' images; `report` gives the counts and the download size; `download`, `verify`, `export` (Parquet, CSV, DuckDB) and `query` work on the result. A person who is in two datasets counts once where a shared id or a published table shows it, every harmonized value keeps its source column and original text, and survival from different starting points is never pooled. `--disease` asks each patient's own record, so healthy controls, benign tumours and screening participants stay out, and the report gives Kaplan-Meier medians for each outcome of each dataset. `--exam-before` and `--exam-after` (`diagnosis` or `treatment`), with `--within-days`, choose exams by when they were made, where a source publishes it: 8 CPTAC cohorts, NLST, C4KC-KiTS and eleven datasets whose source says it of its patients. A patient can have several diseases, each with its evidence (table `diseases`). Clinical tables whose patients do not match the images by sex are not used, as in Colorectal-Liver-Metastases. Eleven recipes ship with it ([docs/cohort.md](docs/cohort.md), [docs/harmonization.md](docs/harmonization.md)).
- NLST's participant table from IDC as a companion of `nlst`: who had a confirmed lung cancer at any time of the trial, with sex, age and race. A site that keeps NLST in its older folders does not get it.
- `--disease cancer` is the wider term of every cancer.
- The facts of a dataset say which disease every one of its patients has (`everyone_has`, shown as `every_patient_has` by `radget info`). The coverage page marks the others with a star.
- RTOG 0617 (`nsclc_cetuximab`): under NIH controlled access, so radget imports your copy and does not download it. TCIA's public list of its series says who has what.
- Clinical tables from IDC as companions of `cptac_luad`, `cptac_lscc`, `cptac_gbm`, `cptac_hnscc`, `cptac_pda`, `cptac_ucec`, `cptac_brca`, `cptac_coad` and `cptac_ov`; the last three do not report survival. Overall survival is documented for `nsclc_radiomics` and `upenn_gbm`.
- Thirteen datasets of the liver, kidney, prostate and colorectum. From IDC v25: `c4kc_kits`, `psma_pet_ct_lesions`, `cmb_pca`, `cmb_crc` and `stageii_colorectal_ct`. From Zenodo: `waw_tace_2`. From several hosts at once: `kits23`, `knight`, `plc_cect` and `picai`. Given out only by their owners: `ucsf_rmac`, `ucsf_prostatemr` and `lund_probe`.
- The `hosted` source: a dataset whose files are on Hugging Face, GitHub, an open S3 bucket, Zenodo or https addresses, several at once. Each repository is pinned to a commit, a record version or the digest of a listing, and each file is checked against what its host publishes; the manifest says when that is no more than a size. A new dataset on one of these hosts needs a registry entry and no code ([docs/hosted.md](docs/hosted.md)).
- The `authorized` source: a dataset that only its owner gives out. radget says how to apply, never downloads it, and `radget import <dataset> <folder>` sorts, copies, hashes and verifies what you received ([docs/authorized.md](docs/authorized.md)).
- Every registered dataset has `facts`: diseases, counts with their units, contrast phases, annotations, clinical columns, outcomes with the moment their time is counted from, overlaps with other datasets and cautions. [docs/coverage.md](docs/coverage.md) lists them.
- `radget search --disease`, `--endpoint`, `--annotation`, `--phase`, `--min-patients`, `--access`, `--clinical`, `--molecular`, `--pathology` and `--longitudinal` choose registered datasets by these facts. A search without them is as before.
- `radget discover` lists what a whole repository holds (IDC, TCIA, the Registry of Open Data on AWS; Hugging Face and Zenodo by words) and which of it radget registers.
- `radget capabilities` gives what radget supports for each dataset as a table for programs.
- The README is shorter: the sizes and terms of selected datasets, the limits and the troubleshooting have pages of their own (`docs/selected_datasets.md`, `docs/scope.md`, `docs/troubleshooting.md`).
- `radget check` tries a dataset: it builds the manifest from the live source, downloads the smallest file of each group and verifies it. What it last found is recorded in the package.
- Clinical tables that are among a dataset's own files (`waw_tace`, `waw_tace_2`, `kits23`, `knight`, `plc_cect`, `picai`) land in its clinical folder. `cptac_ccrcc` has a new companion with its clinical table from IDC.
- A download shares a file that another dataset under the same root already holds, after checking it, instead of fetching it again (`knight` uses the images of `kits23`).
- Stony Brook University's COVID-19 positive cases from IDC v25 (`covid_19_ny_sbu`; CC BY 4.0): CT (3,730 series of 458 patients, 292.7 GB) and PET (12 series) are fetched by default; the chest radiographs and the few other series are listed and off. Its `tcia_files` companion pins the clinical table (outcomes, comorbidities, vital signs, laboratory values) and the file describing the table's columns; both land in the clinical folder.
- `radget clinical <dataset>` (`radget.clinical()`): a dataset's clinical tables, ready to open. `radget download <dataset> --companions` and `radget download nlst --extras` now end by making a `clinical/` folder: the dataset's clinical files (TCIA's files typed as Clinical Data, the GDC's clinical supplement tables, NLST's clinical package), under the names their source published, archives extracted, nested archives too (three levels), without the archivers' leftovers (`__MACOSX/`, `.DS_Store`, `Thumbs.db`, `desktop.ini`, AppleDouble `._` files), each checked against the checksum of its download. It holds `README.txt` and a private `CLINICAL.json` (schema `radget.clinical/1`) that say where each file came from. A file that cannot be placed is left out with the reason and the others are placed; the command exits 1 then, and the exit status of a download never changes. A second run finds the folder current and writes nothing, `--force` builds it again, and a folder that radget did not make is never removed.
- `tcia_files` companions for NSCLC-Radiomics (Lung1), NSCLC-Radiomics-Genomics (Lung3), NSCLC Radiogenomics, LIDC-IDRI and Mediastinal-Lymph-Node-SEG: their clinical tables on TCIA, pinned by size and sha256 (`radget download <dataset> --companions`). The NSCLC Radiogenomics companion also pins the page's AIM annotations, and the LIDC-IDRI one its radiologists' XML annotations and nodule counts. Lung1's and Lung3's are under CC BY-NC 3.0, so their download asks to confirm the terms (`--accept-licence`).
- A companion in the registry may say which of its files are clinical: `clinical = ["<name or glob>", ...]`, or `clinical = []` for none.
- The layouts have a `clinical` key (`<dataset>/clinical` in the standard layout, the cohort folder beside `dicoms/` or `original_files/` in the cohort-store layouts, `<root>/nlst/clinical` for NLST's legacy layout). `DATASET.json` has a `clinical` entry (path, number of files, sha256 of `CLINICAL.json`), and `radget info` lists the folder under `paths`.

### Changed

- `radget idc --describe` names the portal venous phase (`venous`), which it counted as `other`.
- `radget idc --describe` reads more phase labels as they are meant: a bolus-tracking or SmartPrep series is a scout, "WO" and "without IV contrast" are non-contrast unless the text names contrast as well, and "70 sec portal venous" is venous. An "apparent diffusion coefficient", a nephrectomy and a frame time ("80-100sec Dyn") are not nephrographic.
- `--refetch-mismatched` says when the last verification lists nothing to fetch again, and with `--limit` it removes only the objects within the limit.
- `radget check` ends with status 1 when a group failed. A group that `--max-mb` skipped (`not tried`) does not change the status.
- `radget info` gives what a dataset is documented to hold (`documented`): diseases, counts, annotations, clinical columns, outcomes, overlaps and cautions.
- `radget info` and `radget search` say which group holds the nodule masks of LIDC-IDRI.
- A message about a missing clinical table names `--companions --no-images`, so that following it does not download the images.
- A misspelled `--disease` lists the nearest names, also by a single word of theirs.
- PSMA-PET-CT-Lesions is described as TCIA describes it: men with suspected or diagnosed prostate carcinoma.
- `docs/datasets.md` is written from the registry by `python docs/tables.py`.
- `radget unpack` refuses a destination inside the clinical folder, and its result has `skipped` (members left out of the extraction: always 0).

### Fixed

- On Windows, a file that another dataset holds and that cannot be shared is downloaded, as elsewhere. The attempt to share it left a read-only link that Windows did not remove, and the download failed.
- On Windows and macOS, `radget unpack` and the clinical folder check for two members whose names differ only in case before anything is written. They were refused while writing, as "File exists".
- `-o /dev/stdout` with the output redirected to a file (`>> log.txt`) replaced the whole file. It now adds to it.
- The version that manifests and cards record is the one of the running code. In a checkout it could be that of an older installation.
- On Windows with Python 3.12 or 3.13, Ctrl-C during a download or a verification was not noticed until an object had finished.
- On macOS, `radget unpack` let its listing replace a member named `unpacked.json`; such an archive is now refused.
- `radget tcia` counted the images of S0819, CALGB50303 and eight other NCTN trials as DICOM series lists, not as limited, because TCIA marks them Public although they are under NIH controlled access or an NCTN/NCORP Data Archive License. A download under such a licence, TCIA Restricted or TCIA Limited is now limited, whatever TCIA marks it.

## [0.3.1] - 2026-12-14

### Fixed

- On Windows, every IDC download failed with "s5cmd not found" unless the environment was activated.
- On Windows, manifests, ledgers, cards and registry files were read and written in the system's code page, so a letter outside it was garbled or ended the run. They are now UTF-8 with Unix line endings, and a manifest built on Windows is the same bytes as one built on Linux.
- On Windows, output redirected to a file (`radget search --csv > hits.csv`) was written in the system's code page, and failed on letters it lacks; it is now UTF-8.
- On Windows, a message of `s5cmd` or `git` that named a folder with such letters ended in a decoding error.
- On Windows, `radget migrate --execute` always failed with "Cannot create a file when that file already exists".
- On Windows, `radget unpack` lost a member named after a device (`NUL`), stored others under another name and let the listing replace a member named like it. Such names now refuse the archive, as does a backslash in a name, as elsewhere.
- On Windows, where `ascli` is a batch file, a data root with `&`, `^` and the like broke the command or ran part of the name as one; it is now refused with the reason.
- On Windows, a dataset's card listed manifest folders with backslashes.
- On Windows, an object folder that had been emptied could never be fetched again ("Access is denied"), as it was still read-only.
- On Windows, a path longer than the system allows was retried and reported as a missing file; the message now gives its length and says to use a shorter data root.
- The Slurm job scripts failed where `/usr/bin/time` does not take `-v`, as on macOS.

## [0.3.0] - 2026-12-14

### Added

- An overview figure in the README and the manual: eight modules, each with one command, its Python form and what it returns. `docs/figures/overview.py` draws it, and a test checks every command in it against radget.
- A twice-weekly GitHub workflow that runs the live tests against Zenodo and TCIA, forms for reporting a problem or asking for a dataset, and a workflow, started by hand, that publishes the manual with GitHub Pages.
- `examples/quickstart.ipynb`, to try radget in Google Colab or Jupyter: find a dataset, download a CT series, check it, look at it and cite it.
- Test runs on macOS and Windows, which do not yet fail the build.
- The manual's front page lists the modules by the question each answers.
- The README now opens with installation and the quick start.

### Fixed

- A space after a comma dropped a data type, category or file name (`--data-types "A, B"` fetched only A), and a mistyped one was ignored; spaces are now removed and a name that matches nothing is refused.
- `--sha256` in capitals was rejected only after the download; a `--link-pattern` without exactly one group, an address without `https://`, a web page in place of an answer and a selection file that is not text each ended in a traceback. Each is now one line.
- Two runs fetching the same object at once could join their bytes in one file and record it as checked. Each object is now locked while it is fetched (where the filesystem has locks), and a folder is placed only if it holds exactly what was fetched.
- An object folder that was emptied (by a scratch purge, say) is fetched again, and fails a verification even without `--deep`.
- `radget direct` could pass a file against a `--sha256` it was never compared with.
- `radget verify --release` with a release that was never listed passed on the companions alone; it is now refused.
- A series description holding two excluding words ("MIPSERIES", "scout topogram") could give a different reason on each run; the longer word is now always the one named.
- `radget.search(..., andor=...)` refuses any value but "or" and "and"; a value such as "AND" used to search with "or" without saying so.

### Changed

- `radget download <dataset>` now works on a dataset that has no manifest yet: it builds it first, as `radget manifest` would, and says the number of objects and GB before fetching (companions' manifests likewise, with `--companions`). A run with `--shard` or `--release` builds none, so the Slurm wrappers behave as before.
- The code is reorganised for reading, with no change to commands, output or the functions of `radget`: modules grouped by purpose (`api`, `cli`, `cohort`, `fetching`, `discovery`, `curation`, `registry`, `sources`), shorter functions, and citation records in a data file. Code that imports modules other than through `radget` needs their new paths.

## [0.2.0] - 2026-12-09

radget fetches what TCIA serves only through IBM Aspera, and registers two lung cancer collections that pair imaging with pathology slides: 82 datasets.

### Added

- `radget tcia <name> --files --aspera` lists and, with `--download`, fetches the files in a TCIA page's IBM Aspera packages (Python `aspera=True`), with the same manifest, ledger and verification as every other source. It runs IBM's `ascli`, which the user installs; without `--aspera` packages are listed and not fetched, as before. Each file is checked against its listed size and its sha256 recorded; listings and logs give counts and object ids, never a package's file names. The names, which can hold subject ids, also stay out of the system's log and of the list of running programs.
- Two lung cancer collections of TCIA that pair imaging with pathology slides, 82 datasets in all: `lung_fused_ct_pathology` (6 patients: CT with the extent of invasive adenocarcinoma mapped onto it from histology, from IDC; its annotated slides come as a companion) and `brain_mets_lung_mri_path_segs` (103 patients: MRI of brain metastases with segmentations, and biopsy slides).
- `tcia_aspera` in the registry: a dataset, or a companion, whose files are the IBM Aspera packages of a TCIA page. Each package is named with the number of its files and their bytes, and a page whose packages differ stops the manifest build.
- `radget setup tcia --check` says whether IBM's `ascli` is installed.

### Changed

- Ctrl-C stops a download: the objects being fetched finish and no new one starts, where it used to wait for every object still to come.
- The `not_fetched` sentences of the five datasets with parts in IBM Aspera packages name the command that fetches them.

## [0.1.0] - 2026-12-09

The first release. The NLST IDC downloader becomes radget, a package with one command and gget-style modules that find, download, verify and cite public medical imaging datasets.
It registers 80 datasets and reads the NCI Imaging Data Commons, TCIA, Synapse, Zenodo, the MIDRC data commons and pinned archives, with molecular companions from GEO, the GDC and the PDC.
Every download follows a versioned manifest, is checked file by file, and lands in one folder layout whatever its source.

### Added

#### Commands and API

- One `radget` command and a Python API with the same names and arguments: `search`, `find`, `info`, `list`, `manifest`, `download`, `verify`, `import`, `unpack`, `cite`, `setup`, `migrate`, `catalog`, `terms`, and a module for each source (in Python `import_`, and `catalog_update`, `terms_draft` and so on for the actions). JSON or CSV on the command line, DataFrames in Python, `-o`, `--csv` and `-q` everywhere.
- `radget search` over the registry and a bundled catalog of 468 public radiology datasets (radiology_dataset_db, Pachter Lab).
- `radget find`: which collections of the NCI Imaging Data Commons hold annotations of a structure, read from plain English ("pediatric CT with hand-drawn thymus contours"), with counts of patients and series per collection, annotation kind, method and image modality, filters for method, age, sex, contrast and modality, and the command that fetches them; counts only, never an identifier. It searches IDC's annotation tables (IDC v25, idc-index-data 25.0.5, about 8 MB, fetched once) through a reviewed term table, with no language model, and says on stderr how it read the words and what the counts do not show (a name in a structure set is not proof of a contour).
- `radget cite` in text or BibTeX, from references checked against PubMed; with no dataset it prints radget's own citation (also in `--version`) and the gget reference.
- `radget info` takes the folder options of `manifest` (`--release`, `--root`, `--data-root`, `--manifest-root`) and shows the release's manifest folder.
- Terms that need a confirmation: a dataset whose registry entry has `confirm` (non-commercial, restricted or unstated licence) is downloaded only with `--accept-licence` (Python `accept_licence=True`, Slurm `IDC_ACCEPT_LICENCE=1`); on a terminal radget asks. `DATASET.json` records each confirmation and `radget info` shows the terms.
- `radget import`: a file you download yourself is copied into `companions/manual/<accession>/`, pinned by its sha256 (`--expect-sha256`, or the registry's pin), with a manifest (`manifests/manual/<accession>-sha256-<12 hex>/`), ledger and deep verification; a companion holds one file, and a `.zip` that is not a ZIP archive is refused. It also places a copy you already have of a file of a download (a Zenodo zip, say) when its size and checksum match the built manifest, so the download skips it.
- `radget unpack`: extracts a dataset's ZIP archive, after checking its checksum, into a new empty folder outside the dataset's folders. Absolute paths, `..`, backslashes, symbolic links, duplicate names (also once normalised), names that are both a file and a folder, encrypted members and compression methods Python cannot read refuse the whole archive; no message names a member, and the member listing goes to a private `UNPACKED.json`. `import` and `unpack` take the shared folder options (`--data-root`, `--manifest-root`, `--release`).
- `radget migrate` moves NLST from its legacy folders, or an IDC collection from the folders nlst_download used, into the standard layout: every pair checked first, renames only, undone on failure, verified before and after.
- `radget catalog update [--ref <commit|tag|branch|latest>]` fetches radiology_dataset_db's `data/radiology_db.csv` as of a commit through the GitHub REST API, checks that search can read it, that the repository is still BSD 2-Clause and that its licence text is the one `NOTICE` reproduces, and lists the datasets added, removed and changed; a `--ref` must be on the history of upstream's default branch. `--execute` replaces the bundled file only when nothing is wrong and no registry entry loses its row. `src/radget/data/radiology_db.lock.json` records the bundled file's commit (865cb16), sha256, size and row count, and a test fails when `NOTICE`, the README, `docs/search.md` or `src/radget/data/README.md` name another commit or row count. A token in `GITHUB_TOKEN` or `GH_TOKEN` raises GitHub's limit of 60 requests an hour; it is sent to the API only and never stored.
- `radget catalog mine <review.csv>`: the PubMed half of radiology_dataset_db's pipeline, ported under its BSD 2-Clause licence (`src/radget/pubmed.py`): the same query, E-utilities search and fetch, iCite citation filter and PubMed fields, checked to reproduce the bundled rows; titles and abstracts keep their markup (MathML included) as Biopython's parser keeps it, and papers without a title or an abstract are left out, as upstream leaves them out. Papers the catalog lacks go to a new review file with a proposed dataset link (from the URLs, DOIs, Synapse ids and GEO series an abstract names) and whether it answers (asked only of hosts whose addresses are all public, redirects included); the fields upstream asks a language model for are left for a person. Requests name radget as the tool, carry no e-mail address, and stay under NCBI's rate limit (`NCBI_API_KEY` raises it; the key is never stored).
- `radget catalog promote <review.csv>` adds the rows a person reviewed (`verified` 1, fields checked against the catalog's vocabulary) to `src/radget/data/radiology_db_additions.csv`, and records the papers rejected (`verified` 0, no name needed) in `src/radget/data/radiology_db_rejected.csv`, which search never reads and `catalog mine` reads so as not to propose them again; all or nothing, and only with `--execute`. `update --execute` and `promote --execute` change files in radget's source and refuse to run from an installed copy. `catalog update` checks the promoted rows against the new upstream file: a promoted paper upstream now has leaves the additions file, and a promoted row of another paper with an upstream row's name stops the update.
- `radget terms draft` and `radget terms promote`, for a maintainer at each IDC release: `draft` proposes what every IDC annotation term not yet accepted denotes (an exact NCI Thesaurus name, a reviewed pattern, a close name by RapidFuzz, optionally SapBERT) and writes a review file; `promote` checks the reviewed file and, with `--execute`, writes the term table, its synonyms and its lock. RapidFuzz is in the `terms` extra and SapBERT's libraries in the `semantic` extra, neither a runtime dependency.

#### Sources

- The NCI Imaging Data Commons (`radget idc`); `--describe` counts a collection's series by body region, contrast phase and usability (filters adapted from tcia-radiology-processing).
- TCIA (`radget tcia`, NBIA REST API), Synapse (`radget synapse`, REST API, token from `SYNAPSE_AUTH_TOKEN`) and pinned archives (`radget direct`, URL or Google Drive).
- The molecular companions GEO, GDC (open access only) and PDC (`radget geo`, `gdc`, `pdc`), with link tables from imaging PatientID to molecular case.
- Zenodo (`radget zenodo`, and `source = "zenodo"` in the registry): one version of a record, pinned by its record id, listed through the Zenodo REST API with Zenodo's sizes and MD5s, filed into groups by file name, downloaded and checked like any single-file source. Restricted records are refused; a record whose licence differs from the registry's, or whose licence needs a confirmation the registry entry does not ask for, stops the build. An ad hoc `radget zenodo --download` rerun with other `--files` rebuilds its manifest instead of reusing the old one.
- MIDRC (`radget midrc <selection.csv>`): data files of the MIDRC data commons (data.midrc.org, a Gen3 commons) chosen by object id in a CSV, listed from MIDRC's index (modality, series description, slice thickness, size, project, licence; never file names, case ids or UIDs) and, with `--download`, fetched through fresh signed URLs into `images/<modality>/<uu>/<uuid>/<uuid>.zip`, checked against MIDRC's size and MD5, resumable, archives kept packed. The key file's path comes only from `MIDRC_CREDENTIALS`; tokens are made per run and renewed on a 401, and neither key nor token is ever written or shown. Object ids the index does not know, or outside MIDRC's open programs, are refused by id. Every download needs `--accept-licence`, with terms quoted from MIDRC's data use agreement (midrc.org, read 2026-12-07), recorded on the card. The dataset id defaults to `midrc_<12 hex of the sha256 of the sorted object ids>`; the manifest is named by its build date, and `summary.json` records the selection file's sha256 and the number of objects. `radget setup midrc` checks the variable. A live test (`RADGET_LIVE_MIDRC=1`) lists one known object and reads the first bytes of its file.
- `tcia_files`, a companion source for the plain files TCIA publishes beside its DICOM (clinical tables, annotation spreadsheets, feature tables, ZIP archives), read through TCIA's site API. A file is fetched when TCIA lists it as Public and serves it from its own uploads folder; it is asked for on TCIA's host only, redirects included. Limited-access downloads, IBM Aspera packages and `.tcia` series lists are listed with their reason and never fetched. A registered companion pins each file by name, size and sha256: a file that is new on the page, gone or of another size stops the manifest build, and one whose sha256 differs is refused. `RADGET_LIVE_TCIA=1 pytest tests/sources/test_tcia_files_live.py` asks TCIA whether the pins still hold.
- `radget tcia` with no collection lists every TCIA collection and analysis result with what kinds of downloads each has. `radget tcia <name> --files [patterns]` lists the other downloads of a collection's or analysis result's page (found by slug or short title), each with its size, licence, access and whether radget fetches it; with `--download` it fetches those files into the standard layout, verified, and `--accept-licence` confirms terms other than CC BY. A collection name without public series points to `--files`.

#### Datasets

- The registry `datasets.toml` (replacing `collections.toml`): source, groups, licence, citation, DOIs, PubMed ids and molecular companions per dataset. [docs/datasets.md](docs/datasets.md) lists all 80, with their licences and which ask for a confirmation.
- Every TCGA and CPTAC collection of IDC v25: 42 cohorts join the four lung ones (`tcga_*`, 32 in all; `cptac_*`, 14), each with every original modality and its whole-slide images by default, IDC's analysis results listed but off, and companions: the GDC project (TCGA) or the GDC cases of the cohort's sites and disease types (CPTAC), the PDC proteome and phosphoproteome studies (CPTAC), and the files of the TCIA pages that are the cohort's alone. Nineteen cohorts have slides only and `cptac_stad` radiology only. Licences, DOIs, sizes and groups are read from the IDC v25 index, citations from TCIA's and Zenodo's records, and ten CPTAC papers were checked in PubMed. `docs/tcga_cptac.md` lists them all, with what each leaves out and why.
- Every IDC v25 collection that BAMF's AIMI segmentations annotate: 13 join the nine that already were registered (`acrin_nsclc_fdg_pet`, `anti_pd_1_lung`, `colorectal_liver_metastases`, `duke_breast_cancer_mri` (CC BY-NC 4.0, with a confirmation), `hcc_tace_seg`, `lung_pet_ct_dx`, `prostate_mri_us_biopsy`, `prostatex`, `qin_breast`, `qin_lung_ct`, `rider_lung_pet_ct`, `spie_aapm_lung_ct_challenge`, `upenn_gbm`; 1.09 TB of original series by default). Each fetches every original modality; IDC's analysis results are listed but off (`bamf_aimi_annotations` in `ai` for all of them, the expert annotations of Lung-PET-CT-Dx, Prostate-MRI-US-Biopsy and PROSTATEx in `expert`). The files of ten of their TCIA pages (28 clinical tables, annotations and feature files) are pinned `tcia_files` companions. Citations come from TCIA's data citation records, and eight papers were checked in PubMed.
- Pediatric-CT-SEG (`pediatric_ct_seg`, IDC v25): 359 pediatric CTs with expert RTSTRUCT contours of up to 29 organs, thymus in 169.
- MIDRC-RICORD release 1a and 1b from IDC v25 (`midrc_ricord_1a`, 229 series, 11.7 GB; `midrc_ricord_1b`, 120 series, 8.7 GB; CC BY-NC 4.0 with a confirmation): chest CT of COVID-19 positive and negative adults from four sites, with the files of their TCIA pages as pinned `tcia_files` companions (1a: MD.ai annotations and clinical table; 1b: clinical table). Linked to the RICORD row of the bundled catalog (Tsai et al. 2021, PubMed 33399506).
- Coltea-Lung-CT-100W (pinned Google Drive archive) and MSK-MIND radiology (Synapse).
- From Zenodo: SynthRAD2025 training data (`synthrad2025_train`, CC BY-NC 4.0; Task 1, MR and CT, by default, Task 2, CBCT and CT, on request), the RECIST CT dataset with tumour and lymph node masks (`recist_ct`), RAD-ChestCT (`rad_chestct`, registered only: its files are restricted), and the TotalSegmentator MRI dataset v3.0.0 (`totalsegmentator_mri`).
- WAW-TACE from Zenodo (`waw_tace`, record 12741586, CC BY 4.0, 48.2 GB): multiphase abdominal CT of 233 patients with hepatocellular carcinoma treated with transarterial chemoembolization, with liver tumour masks, organ masks, radiomics features and clinical data, in four groups (`ct`, `tumor_masks`, `organ_masks`, `tables`), all fetched by default. Its paper (Bartnik et al. 2024) was checked in PubMed.
- CHAOS from Zenodo (`chaos`, record 3431873, v1.03, CC BY-NC-SA 4.0 with a confirmation, 2.0 GB): the data of the CHAOS challenge, abdominal CT and MR (T1-DUAL, T2-SPIR) as DICOM, in two groups (`train`, with liver, kidney and spleen masks; `test`, images only), both fetched by default. Its paper (Kavur et al. 2021) was checked in PubMed.
- BAMF-AIMI from Zenodo (`bamf_aimi`, record 13244892, v2.0.2, CC BY 4.0, 0.7 GB): the AI segmentations, the reviewer-corrected ones and `qa-results.csv` with the reviewers' Likert ratings, one zip per segmentation task (11 groups, all fetched by default). IDC carries the segmentations but not the ratings. Its two papers (Murugesan et al., Sci Data 2024 and 2025) were checked in PubMed and are cited by DOI.
- Companions: GEO GSE103584 and GSE58661, GDC TCGA-LUAD, TCGA-LUSC and CPTAC-3, the PDC CPTAC LUAD and LSCC discovery studies, and the first manual one, the refined lymph node masks and stations of Bouget et al. for CT Lymph Nodes (`ct_lymph_nodes`, `CT_NIH_Annotations.zip`, sha256 and size pinned).
- `not_fetched` in the registry: a list of sentences, each naming a part of a dataset that exists elsewhere and that radget does not fetch (what TCIA publishes only as IBM Aspera packages, say), with the reason. `radget info` shows it, `DATASET.json` records it, and `radget download` prints it on stderr and returns it, so a finished download says what it did not include.
- References checked in PubMed or Crossref: Draelos et al. 2021 (RAD-ChestCT), Akinci D'Antonoli et al. 2025 (TotalSegmentator MRI), Thummerer et al. 2025 (SynthRAD2025), Rojas-Pizarro et al. 2026 (RECIST CT), Bouget et al. 2023 (refined lymph node masks); the SynthRAD2025 and RECIST CT entries are linked to their rows of the bundled catalog.
- `radget find`'s term table (`idc_terms.tsv`, `idc_term_synonyms.tsv`, `idc_term_patterns.toml`, `idc_terms.lock.json`), reviewed by a person and pinned to IDC v25 and release 26.11e of the NCI Thesaurus, from which it is derived (CC BY 4.0, credited in `NOTICE` and `src/radget/data/README.md`); its IDC terms come from idc-index-data (MIT, reproduced in `NOTICE`), and the package's licence is `BSD-2-Clause AND MIT AND CC-BY-4.0`.

#### Verification and provenance

- One on-disk layout for every source, defined in `layout.toml` and `docs/layout.md`, with `DATASET.json` dataset cards, `manifests/<source>/<release>/` and `links/` tables; NLST keeps its verified folders through an explicit legacy layout, and `radget migrate nlst` can move it later.
- The cohort-store layouts, set in a site file: with `layout = "cohort_store"` a dataset's folders sit in `<root>/<dataset>/dicoms/`, beside the site's own outputs, and with `cohort_store_files` a dataset of image files, not DICOM, sits in the store's `original_files/` folder (`docs/layout.md`); `radget migrate` refuses such a dataset.
- `DATASET.json` records `registry_sha256` and `dataset_entry_sha256`, the configuration it was written under; its `retrieved_utc` is the time the last object was placed, set by the first verification that passes.
- `radget verify --no-images` checks the companions alone.
- `radget download --companions` and `radget verify` name a companion source whose manifest is not built (`not_built` in the result, a line on stderr) instead of passing over it, and such a download or verification exits 1. `DATASET.json` records it with the verification. Companions that were never asked for fail nothing.
- `radget download --refetch-mismatched` (Slurm `IDC_REFETCH_MISMATCHED=1`) replaces the objects the last deep verification found damaged, after checking them again, and records each removal in `ledger/removed.tsv`; importing a file again replaces a damaged copy of it the same way. Before, nothing could replace a read-only object that failed verification.

#### Slurm

- `slurm/submit.sh` gains a `companions` step, which counts `tcia_files` manifests as built.
- A site file, which `RADGET_SITE` names (`local/site.toml` in a cluster's checkout, found by `config.sh`): the cluster's cohort root and, for a dataset it downloaded before radget had one layout, the folders it lies in. It can place data; it cannot change what a dataset is. `local/site.sh` holds the cluster's shell settings (the conda env). `examples/site.example.toml` and `examples/site.example.sh` are templates.

#### Documentation, packaging and the skill

- MkDocs documentation with one page per module, `docs/options.md` (the options every module shares) and a worked example for every option; `tests/test_docs.py` keeps the docs and the parser in step.
- pyproject (PEP 621), hashed `requirements.lock`, ruff, mypy (strict), pre-commit guards, GitHub Actions CI, a synthetic example, CITATION.cff, NOTICE, and a source distribution that holds the tests and the documentation.
- A skill for Claude Code, `skills/radget/`: the workflow it follows with radget (find, size, settle the scope with the user, confirm licence terms, pilot, download, verify, cite) and, in `references/slurm.md`, Slurm job arrays with the wrappers or with radget installed by pip; its Find step uses `radget find`. It installs as a plugin from the marketplace in `.claude-plugin/` (README, *Use with Claude Code*). `tests/test_skill.py` fails when the skill names a module, option, wrapper or setting radget lacks, or when the plugin's version is not the package's. <!-- guard: allow no-ai-attribution -->

### Changed

- Nothing in radget names a site any more. Datasets land under `~/radget_data` unless `RADGET_ROOT`, `--root` or a site file says otherwise, and NLST is registered in the standard layout like every other dataset. The job scripts' `#SBATCH --output` lines no longer name a folder (`slurm/submit.sh` sets the log folder, as before).
- The lung collections land in `<root>/<id>/images/` and `<root>/<id>/manifests/idc/v25/` instead of `cohorts/source_dicom/<id>` and `cohorts/manifests/idc/<id>/idc_v25`; `radget migrate <id>` moves a download made the old way.
- NLST's paths, groups, shards and ledgers are unchanged: golden tests keep them byte-identical to the download verified on IRIS on 2026-11-16. Its `summary.json` differs only by the added `bytes` and `selection` and the corrected `size_TB`; the summary on IRIS stays as it is, and verification checks the download against it.
- Slide microscopy is on by default for TCGA-LUAD, TCGA-LUSC, CPTAC-LUAD and CPTAC-LSCC.
- IDC listings, descriptions and manifest builds query the index file idc-index-data installs with duckdb, reading only the columns they need, instead of building idc-index's IDCClient, which loaded the whole index into pandas on every call. The outputs are byte for byte the same. Measured on a workstation on 2026-12-02 (medians of five runs): six calls (a listing, a description and the manifests of four collections, NLST among them) went from 66.0 to 9.5 s; `radget idc` from 8.4 s and 3.0 GB to 0.4 s and 160 MB; NLST's manifest from 21.7 to 6.0 s, at 1.5 GB instead of 3.2. A manifest build no longer needs s5cmd (downloads still do), and duckdb, packaging and platformdirs, which come with idc-index, are now declared, since radget imports them.
- NSCLC-Radiomics (Lung1) and NSCLC-Radiomics-Genomics (Lung3), both CC BY-NC 3.0, ask for a confirmation before a download, as every other non-commercial dataset does (they were registered before confirmations existed): a download, or a Slurm run, of either now needs `--accept-licence` (`IDC_ACCEPT_LICENCE=1`), and their cards' `dataset_entry_sha256` changes. A test checks that every non-commercial, no-derivatives or unstated licence in the registry asks.
- `radget download --companions --accept-licence` (Slurm: `IDC_ACCEPT_LICENCE=1` on the `companions` job) also confirms the terms of a companion that has them; a missing confirmation stops the run before anything is fetched and names every set of terms the run needs (the dataset's and each companion's).
- `tcga_luad`, `tcga_lusc`, `cptac_luad` and `cptac_lscc` cite their collections with TCIA's own data citation (authors, title, version, DOI) instead of a one-line description, like the other TCGA and CPTAC cohorts; `cptac_lscc` also states the limited-access head subset it does not fetch. Their `dataset_entry_sha256` in `DATASET.json` changes with the citation.
- `radget search` lists the rows that hold more of the keywords first, within the registered datasets and within the catalog rows (registered datasets still come first): "CHAOS abdominal segmentation" lists `chaos` first instead of every dataset with "segmentation" in registry order. Catalog rows carry `catalog` (`radiology_dataset_db`, or `radget` for promoted rows), and the progress line counts the matches of each, crediting the Pachter Lab only for its own rows; rows with a Zenodo link map to the `zenodo` source instead of `direct`.
- `radget idc <collection> --describe` applies the per-project region rules of tcia-radiology-processing (`PROJECT_OVERRIDES`) for `tcga_brca`, `tcga_kirc`, `tcga_ov` and `tcga_blca`: a `tcga_brca` chest series is labelled `chest_breast`, and "stone" (KIRC) or "triphasic" (BLCA) in a description reads as renal.
- `body_regions` may be an empty list in the registry, for sources that do not name them.
- Verification records use one schema for every source (`radget.verification/1`); `idc_data_version`, `dest`, `series_in_manifest` and `series_expected` are now `release`, `data_root`, `objects_in_manifest` and `objects_expected`.
- Downloads wait as long as a source's Retry-After asks on HTTP 429 or 503 (at most 5 minutes), and a transfer that ends early without an error is caught by its Content-Length. A Zenodo file cut off mid-transfer resumes with an HTTP Range request, from its `.partial` folder, instead of starting over; the checksums still cover the whole file.
- The download loop writes each ledger line as its object is placed, records any error as that object's failure, stops a shard on an access refusal (HTTP 401 or 403), does not retry a file whose sha256 differs from its pin, and shares one stop signal across the shards of a run (SIGTERM).
- The Slurm wrappers run `radget manifest`, `download` and `verify`. Every `IDC_*` and `NLST_*` setting keeps its meaning, and a plain `sbatch` of a dataset other than NLST still stops before doing anything. `IDC_WORKERS` defaults to 8 for the HTTP sources (32 for IDC); `config.sh` takes manifest folder names from radget instead of rebuilding the rule in bash.
- A folder that cannot be created ends with one line naming it and `RADGET_ROOT`/`--root`, exit status 2, instead of a traceback.

### Fixed

#### Downloads, manifests and verification

- An ad hoc download into the folder of a registered dataset (`--dataset-id nlst`) replaced that dataset's manifest; it is now refused, as is one into a folder that holds another collection, record, project or study of the same source, which reused the first one's manifest and fetched nothing.
- A rerun of `radget idc`, `tcia`, `synapse`, `gdc`, `pdc` or `geo --download` with other groups, extensions, data types, categories or link settings reused the manifest of the first run, fetched nothing and passed verification. Every source now records what its manifest selects (`selection` in `summary.json`), and such a rerun rebuilds the manifest and fetches what is missing; a manifest without the record is rebuilt once.
- `radget idc --download` and `radget tcia --download` fetched the series of a collection under a non-commercial licence, or under none, without asking. They now ask as `radget download` does: series that are not CC BY need `--accept-licence` (Python `accept_licence=True`), only the groups being fetched count, and `DATASET.json` records the terms and the confirmation.
- `radget manifest` refused a manifest that exists with only `pass --force to rebuild`, which replaces it with one of only the groups then asked for. The error now says so, and names the command that downloads what the manifest lists.
- `radget download --companions --no-images` of a dataset whose images come from TCIA or Synapse fetched the companions and then failed when no images manifest was built. It now finishes, without link tables.
- `radget synapse --download --extensions` failed on any folder that also holds files of other types, asking for a registry group that does not exist. It now leaves them out and says how many (`files_left_out`); spaces and upper case in `--extensions` no longer matter.
- A TCIA series whose ZIP holds two files of the same name was placed with a file short, and its ledger line gave the full count, so that only `radget verify --deep` noticed. The files are now counted on disk too, and such a series fails.
- A file without a published checksum (an ad hoc TCIA page file) that its publisher replaced with one of the same size between two runs could resume as a mix of the two. A resumed download now names the version it began with (`If-Range`, with the server's ETag or Last-Modified), and starts over when the file has changed.
- A pilot (`--limit`), a `radget import` or a stopped run deleted or replaced its shard's list of failed objects (`ledger/shard_NNN.failed.tsv`) though it had not tried them all; it now updates only the lines of the objects it tried.
- `--limit 0` downloaded a whole shard or listed everything instead of a pilot, `--limit -1` left out the last object, and `-w 0` ended in a traceback. `--workers`, `--limit`, `--shards`, `--retries`, `--s5-workers`, `--timeout` and `--size` now take whole numbers from 1, `--shard` from 0, on the command line and in Python.
- Downloads from the GDC left 1 to 9% of their files failed per run (four runs of 365 to 1,617 files on 2026-12-02, in docs/design.md): the GDC reset 13 to 45% of its connections before answering, curl's too, and each file had three tries in all. A try of a file now makes up to three connections, 5 and 10 s apart, when one is reset, refused or answered with a 5xx error before the file starts, for every file source (GEO, GDC, Zenodo, TCIA's page files; PDC, whose URLs are signed, still connects once per try, and every try signs a fresh URL). The 623 clinical files of TCGA-LUAD then all arrived in one run of 1.4 minutes with 16 workers (93 of 720 connections were reset); before, 20 had failed in a run of 11.6 minutes with 8.
- A file transfer that stalled (connected, then silent) held its worker for 600 s; it is now given up after 120 s without a byte and tried again. In the 8-worker run above, three stalled connections kept a run whose other transfers had ended after 5.8 minutes going until 11.6.
- `slurm/companions.sbatch` ran 8 transfers at once whatever `IDC_WORKERS` said; it now takes `IDC_WORKERS` when it is set (8 otherwise).
- `radget migrate --execute` exited 0 when the verification after the move did not pass; it now exits 1 (`passed` is false in the result), and its next step says to read `incomplete.csv`. It checks its targets again after the verification before the move, and replaces no file or folder that appeared there.

#### Records, results and citations

- IDC sizes were about 4.6% too small: `size_TB` in an IDC manifest's `summary.json` (and in `DATASET.json`) divided IDC's `series_size_MB`, which counts 10^6 bytes, by 1024 twice. It is now TB of 10^12 bytes, as everywhere else in radget (TCGA-LUAD with slides: 0.666 TB, not 0.635), and the summary and each of its groups also give the exact `bytes`, as the other sources' manifests do.
- `DATASET.json` named the release of the dataset's oldest manifest beside the groups of another one. Its `release` and `groups` are now both those of the images manifest that downloads use.
- Records made by an installed radget gave the commit of whatever git project its environment is in as radget's; they now say `unknown (installed package)`.
- `-o/--out` replaces a file whole or not at all (an interrupted write left it cut short), keeps its mode, never replaces a read-only file (as everything radget downloads is), and says in one line (exit status 2) when the file cannot be written.
- `radget cite` of several datasets in BibTeX repeated the entries they share (the IDC paper, say), which BibTeX rejects as repeated keys. Each entry is now given once.
- BibTeX author fields gave names as cited ("Kavur AE"), which BibTeX reads as the first name Kavur and the last name AE; they are now "Kavur, A. E.", with suffixes and hyphenated initials kept ("Armato, 3rd, S. G.", "Ristea, N.-C."). Titles are braced, so bibliography styles keep their capitals ("(LIDC)", "CT"), and LaTeX's special characters are escaped (a journal's "&" stopped LaTeX).
- `tests/test_transfer.py`'s SIGTERM test failed about one run in four: the fixture stubs out `time.sleep`, so the pause meant to let the signal handler run did nothing. The test now waits for the handler itself.

### Security

- `radget direct --file-name` took any path, so a copied command could write outside the cohort root, and a download that failed removed the file at that path. Only a plain file name is accepted now, no fetcher writes outside the folder of the object it fetches, and a failed download removes only a file it created.
- `radget import` and `radget unpack` printed the published names of Synapse, MIDRC, GDC, PDC and GEO files, which can carry identifiers, in errors, logs and results, and a failed Synapse or PDC download printed them in a signed URL. They now name an object by its id; `radget unpack --file-name` takes that id.
- Shard CSVs, `cases.csv`, link tables and verification lists are private (mode 600) from the moment they are created, not only once they are written.
- In a download or an API request, a redirect from https to http is never followed, and GEO's files, for which GEO publishes no checksums, are fetched from NCBI's host only.
- `radget catalog mine` asks a link only when the address it connects to is public, not only the one its name gave before.
- The review files of `radget catalog mine` and `radget terms draft` write a cell that a spreadsheet would run as a formula with a `'` before it, and `radget catalog promote` and `radget terms promote` take it off again.
- `radget setup` ran a `pip.py` found in the current folder instead of pip.
- `slurm/submit.sh` refuses a manifest whose `summary.json` gives no shard count; before, bash evaluated the value.
- `slurm/setup_env.sh` installs `requirements.lock`, so that pip checks the hash of every package, and the checkout itself.

[Unreleased]: https://github.com/SecondBook5/radget/compare/v0.4.0...HEAD
[0.4.0]: https://github.com/SecondBook5/radget/compare/v0.3.1...v0.4.0
[0.3.1]: https://github.com/SecondBook5/radget/compare/a6801a7...v0.3.1
[0.3.0]: https://github.com/SecondBook5/radget/compare/v0.2.0...a6801a7
[0.2.0]: https://github.com/SecondBook5/radget/compare/v0.1.0...v0.2.0
[0.1.0]: https://github.com/SecondBook5/radget/releases/tag/v0.1.0
