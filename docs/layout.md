# On-disk layout

Every dataset, from every source, lands in the same structure under one root. Consistency is the point: the same file names, the same folder names, the same report schema, whatever the source. The layout is defined once, in machine-readable form, in [`src/radget/data/layout.toml`](https://github.com/SecondBook5/radget/blob/main/src/radget/data/layout.toml); `radget.layout` fills it in for each dataset, and `tests/test_layout.py` builds every registered dataset's folders from the registry and checks them against it.

## The standard layout

```
<root>/<dataset_id>/
├── DATASET.json
├── images/<group>[/<analysis_result_id>]/<uu>/<object_id>/
├── companions/<source>/<accession>/<group>/<uu>/<object_id>/
├── manifests/<source>/<release>/
│   ├── shard_NNN.csv          one per Slurm array task (private: holds identifiers, mode 600)
│   ├── summary.json           release, versions, commit, counts, licences, sha256 of every shard
│   ├── cases.csv              companions only: molecular case and samples per patient key (private)
│   ├── ledger/shard_NNN.tsv   every completed object: id, release, files, bytes, UTC time, Slurm job[, sha256]
│   ├── incomplete.csv         the last verification's missing or mismatched objects (ids and statuses)
│   └── verification_<UTC>.json
├── links/<source>_<accession>.csv   imaging PatientID ↔ molecular case and samples, or the days of the exams that TCIA publishes (`tcia_<collection>.csv`); private, mode 600 in a mode 700 folder
├── clinical/                        the clinical tables under their published names, derived from companions/ (below)
└── logs/                            Slurm job logs
```

| Part | Rule |
|---|---|
| `<root>` | `--root` for one run, else `RADGET_ROOT`, else the root a site file gives, else `[defaults] root` in the registry (`~/radget_data`). |
| `<dataset_id>` | Lower-case snake_case, the registry key (`tcga_luad`, `4d_lung`). |
| `<source>` | `idc`, `tcia`, `synapse`, `direct`, `zenodo`, `midrc`, `tcia_aspera` (images); `geo`, `gdc`, `pdc`, `tcia_files`, `tcia_aspera`, `manual` (companions; `tcia_files` holds the plain files of a TCIA page, `tcia_aspera` those in its IBM Aspera packages, `manual` files the owner imports with `radget import`). |
| `<release>` | IDC data release (`v25`); GDC data release (`dr46.0`); archives `sha256-<first 12 hex>`; manual imports `<accession>-sha256-<first 12 hex>` (one per companion); Zenodo the record id of the version (`15373853`); sources without numbered releases (TCIA, Synapse, GEO, PDC, MIDRC) the UTC date of the manifest build (`2026-11-16`), with study or entity versions recorded in `summary.json`. |
| `<group>` | A group of the registry entry (`ct`, `pathology`, `expert`, Zenodo `mr_ct`), or for an ad-hoc IDC, TCIA or MIDRC download the modality in lower case; companions: GEO `matrix`/`suppl`, GDC data type, PDC data category, TCIA download type, as snake_case; manual imports `files`. |
| `<object_id>` | IDC `crdc_series_uuid`; TCIA `uuid5(NAMESPACE_OID, SeriesInstanceUID)`; Synapse id; GDC and PDC `file_id`; MIDRC the uuid of its object id (`dg.MD1R/<uuid>`); GEO, archives, Zenodo files and TCIA files `uuid5(NAMESPACE_URL, source URL)` (a file of an IBM Aspera package: of its package and path); manual imports `uuid5(NAMESPACE_URL, "sha256:<hex>")`. |
| `<uu>` | The first two hex characters of the object id when it is a UUID, else of `sha256(object id)`: it keeps folders small. |
| Files in an object folder | DICOM instances as delivered (IDC instance UUIDs, TCIA's names), or one file named `<object_id><suffix>` (Synapse, GDC, PDC, GEO, Zenodo, MIDRC, TCIA files, manual imports), or the archive under its published name (direct). |

**No identifiers in paths.** No folder or file name carries a patient, study or series identifier, a date of service, or an original file name that could hold one. The private mapping from object ids to PatientID, StudyInstanceUID, SeriesInstanceUID and original names lives only in the manifests, the link tables and the tables of cohorts, which stay on the cluster and are git-ignored. Windows has no modes 600 and 700: there these files are kept from others only by the access list of the folder they are in, so choose a data root that only you can read.

**Write once.** Objects are downloaded (or, for manual imports, copied) into `<object_id>.partial`, checked, renamed into place in one step and made read-only. A finished folder is never altered; a later release's revised series land in new folders beside the old ones.

**Archives stay packed.** An archive is kept as delivered. `radget unpack` extracts one, on request, into a new folder outside the dataset's folders, after checking its checksum and every member's path ([unpack](unpack.md)). The one exception is the clinical folder (below): it is derived from the downloads and rebuilt, and holds the clinical archives extracted, while the archives themselves stay packed in `companions/`.

## Cohorts

`radget cohort create` writes one folder per cohort beside the datasets. The images stay where their datasets have them, so two cohorts share one copy.

```
<root>/cohorts/<name>/                 mode 700: the tables name patients
├── cohort.toml                        the recipe, as it was applied
├── cohort.lock.json                   datasets, releases, checksums and counts; no patient ids
├── tables/<table>.parquet             mode 600 (the columns: harmonization.md)
└── manifests/<dataset>/<group>/       ordinary manifests of the chosen patients' objects, each with its ledger
                                       and verifications
```

`radget cohort export` copies the tables to a folder you name, which is as private as they are.

## The cohort-store layout

A site that keeps each cohort in one folder, with the download beside what is made from it, selects the cohort-store layout for that dataset in its site file (`layout = "cohort_store"` under `[datasets.<id>]`). The download then sits one level down, in `<root>/<dataset>/dicoms/`, with the entries of the standard layout (`DATASET.json`, `images/`, `companions/`, `manifests/`, `links/`, `logs/`) except `clinical/`, which sits in the cohort folder beside `dicoms/`; the rest of the cohort folder holds the site's own outputs. `radget migrate` never moves such a dataset. A dataset of image files rather than DICOM (`layout = "cohort_store_files"`) sits in `<root>/<dataset>/original_files/` instead, with the same entries.

```
<root>/<dataset>/
    dicoms/          the radget dataset: DATASET.json, images/, manifests/, ...
    clinical/        the clinical folder (radget writes it, below)
    ...              the site's outputs (radget writes nowhere else here, but clinical.building/
                     and clinical.replaced/ beside clinical/ while it builds it)
```

## The legacy NLST layout

NLST was first downloaded and verified on 2026-11-16, on the IRIS cluster at Memorial Sloan Kettering, before this layout existed. That site keeps those folders through an explicit legacy layout, which its site file declares (`layout = "legacy_nlst"` and a `[datasets.nlst.legacy]` table naming the three folders, see the [Slurm guide](slurm.md)), so `radget download nlst` and `radget verify nlst` work on them unchanged. Everywhere else NLST lands in the standard layout. The older folders look like this:

```
<data_root>/{ct,pathology,expert}/...     images (same relpaths as the standard layout's images/)
<manifest_root>/idc_v25/                  manifest, ledger, verification records
<manifest_root>/DATASET.json              the dataset card (added by radget)
<logs>/                                   Slurm logs
```

`radget migrate nlst` shows how it would move into `<root>/nlst/`; `radget migrate nlst --execute` does it, with verification before and after, only when asked ([migrate](migrate.md)).

## The clinical folder

A download keeps a dataset's clinical tables under object ids, archives still packed, in `companions/` (and for NLST's extras beside its legacy folders). The clinical folder is a derived copy of them under the names their source published, archives extracted, that a person can open. `radget download <dataset> --companions` (and `radget download nlst --extras`) ends by making it, and `radget clinical <dataset>` makes it on request. Each layout names it with the key `clinical`, so a site decides where it goes:

| Layout | `clinical` |
|---|---|
| `standard` | `<root>/<dataset>/clinical/` (one of the dataset folder's entries) |
| `cohort_store`, `cohort_store_files` | `<root>/<dataset>/clinical/`: in the cohort folder, beside `dicoms/` or `original_files/` |
| `legacy_nlst` | `<root>/nlst/clinical/`; the older folders stay where they are |

It holds `README.txt`, `CLINICAL.json` (private, for its owner only) and the files, copied and read-only; nothing in the downloaded folders is changed, moved or renamed. radget chooses no name there but `README.txt`, `CLINICAL.json`, an archive's folder (its name without `.zip`), the `UNPACKED.json` in each extracted archive's folder, and the `<stem>.<ext>` that a nested `<stem>.<ext>.zip` holding one file becomes: the files keep the names their source published (never one with a case barcode, where the source's names can carry identifiers), and the members of an extracted archive keep the names the archive gives them, which are listed only in the private `CLINICAL.json` and `UNPACKED.json`. radget never removes a clinical folder that it did not make. See [clinical](clinical.md) for which files count, what the folder holds and how it is rebuilt.

## The previous layout of other IDC collections

Before radget, the code it grew from put the other IDC collections in `<root>/source_dicom/<id>/`, `<root>/manifests/idc/<id>/idc_<release>/` and `<root>/logs/idc/<id>/` (`[previous.nlst_download]` in `layout.toml`). radget never writes there. A collection downloaded that way is moved into the standard layout with `radget migrate <id> --execute` (the same checks as for NLST); `radget manifest <id> --force` then adds any group the registry now fetches by default, such as the TCGA and CPTAC slides, and the series already downloaded are skipped.

## The dataset card

`DATASET.json` holds counts only, never identifiers: source, release, retrieval time (the last object placed, set by the first verification that passes), licence, citation, DOIs, counts per group, the sha256 of every manifest's `summary.json`, the configuration it was written under (`registry_sha256`, the registry file; `dataset_entry_sha256`, the dataset's own settings), the radget version and commit, and the last verification. Its `clinical` entry holds the clinical folder's `path`, how many files the folder's `CLINICAL.json` lists and that file's sha256, and is `null` while there is no folder.
