# Design and validation

A short account of what radget does, why its downloads can be trusted, and how it was validated: the outline of a methods note.

## What it does

radget turns "download dataset X" into one command that ends in a verified, documented copy. A registry (`datasets.toml`) names each dataset's source, groups, licence, citation and molecular companions. `radget manifest` lists every object the source holds for the dataset at one pinned release, files each object into a group, and writes the list as shard CSVs whose sha256s are recorded in `summary.json`. `radget download` fetches the objects shard by shard (one Slurm array task each), and `radget verify` checks them. The same steps, file names and report schema apply to every source: IDC, TCIA, Synapse, pinned archives and Zenodo for images; GEO, the GDC and the PDC for molecular data, which is linked to the imaging patients; and files the user downloads, which `radget import` copies in with the same manifest, ledger and verification.

## Why the downloads can be trusted

- **The input is named exactly.** Each manifest belongs to one data release (IDC `v25`, GDC `dr46.0`, a pinned archive sha256, or a dated build with study and entity versions recorded) and cannot change after it is written: downloads and verification refuse a shard whose sha256 differs.
- **Nothing new slips in.** Every object of the source must fit one of the dataset's groups; a new modality or analysis result stops the build until someone decides where it belongs.
- **Every object is checked before it counts.** Series must match the expected file count and exact byte total (IDC stores series sizes to the byte; TCIA reports them); single files must match the provider's MD5 (GDC, PDC, Synapse) or the pinned sha256 (archives); GEO files get a sha256 at download that later checks use. An object is written into a `.partial` folder and renamed into place in one step only after it checks out, then made read-only, so a folder that exists is complete.
- **Every run leaves a record.** Ledgers name each object's release, size, time and Slurm job; `DATASET.json` records the source, release, retrieval time, licence, citation and counts; verification reports share one schema and carry counts, never identifiers.
- **Privacy by construction.** Folder names are non-identifying object ids; identifiers stay in mode-600 manifests and link tables on the cluster; tokens come only from the environment; controlled-access data is refused.

## How it was validated

- **Golden tests** pin the exact bytes of the manifests and ledgers that downloaded and verified NLST (209,147 series, 12.0 TB) on IRIS, and of another collection's manifest, built from a made-up index; the package refactor was checked against them before and after every move.
- **End-to-end tests on synthetic data** run the IDC pipeline against a made-up bucket served by a stand-in `s5cmd` (including failures, retries, read-only folders and a tampered shard), every other source against a stand-in HTTP layer, a companion download with link counts, and a pinned download from a local file. `tests/test_layout.py` checks every registered dataset's folders against the layout definition.
- **Registry checked against the real index:** `IDC_REAL_INDEX=1 pytest tests/sources/test_idc.py` checks that every series of every registered IDC collection fits a group in the installed v25 index.
- **Files fetched from their provider's host only.** The plain files TCIA publishes beside its DICOM (`tcia_files`, a companion source) are asked for on TCIA's own host, redirects included, and GEO's files, which have no published checksums, on NCBI's; a registered page's files are pinned by name, size and sha256, so a file that is new, gone or changed stops the build instead of being fetched unseen. A registered page's IBM Aspera packages are pinned by number of files and bytes, and come from TCIA's Aspera server through the user's own `ascli`. `RADGET_LIVE_TCIA=1 pytest tests/sources/test_tcia_files_live.py` asks TCIA whether the pins still hold.
- **External facts verified before coding:** GEO, GDC, PDC, TCIA and Synapse endpoints were checked against their documentation and, where reachable, live; every cited paper was checked in PubMed. What could not be verified is on the maintainers' release checklist.

## Fast and lean

- **Measured speed.** NLST (209,147 series, 12.0 TB) downloaded on IRIS in about 50 minutes, at 4-6 GB/s with 20 array tasks of 32 series by 32 s5cmd workers each, and about 6.4 GB peak memory per task (recorded in the run notes of radget's predecessor, 2026-11-15 and 16). For any run, `sacct` gives the memory and elapsed time, and the ledgers' `completed_utc` times the throughput.
- **Measured robustness (GDC).** On 2026-12-02, from one workstation, with open-access TCGA-LUAD files of GDC release dr46.0: the GDC reset 26 to 45% of connections (curl's too: 19 of 60), so with three tries per file 1 to 9% of the files failed per run (4 of 365 and 145 of 1,617 with 8 workers, 20 of 623 with 8, 18 of 365 with 16), and three stalled connections held their workers for 600 s each. With up to three connections per try and a 120 s stall limit, the 623 clinical files all arrived in one run of 1.4 minutes with 16 workers: 93 of 720 connections were reset, and 2 files needed a second try.
- **Few dependencies.** The runtime needs idc-index (which brings pandas, duckdb and s5cmd) and nothing else: HTTP is the standard library, and Google Drive support (gdown) is an optional extra.
- **Streaming.** Downloads stream to disk while hashing, and verification stats folders in parallel threads.
