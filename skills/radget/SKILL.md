---
name: radget
description: Use when someone wants to find, size, download, verify or cite public medical imaging datasets (CT, MR, PET, X-ray, whole-slide pathology) or the molecular data linked to them, such as NCI Imaging Data Commons (IDC) or The Cancer Imaging Archive (TCIA) collections, NLST, LIDC-IDRI, TCGA or CPTAC imaging cohorts, imaging datasets on Zenodo or Synapse, or GEO, GDC and PDC data for imaging patients (radiogenomics, multimodal cohorts); when patients must be chosen across several datasets by disease, stage, survival, treatment or segmentation; when imaging data must be fetched reproducibly or at scale on a Slurm cluster; or when the radget command line tool or Python package is named.
license: BSD-2-Clause
---

# radget

radget turns "get me dataset X" into a pinned, checked, citable copy: one command per step, the same folder layout and reports for every source. Use it instead of writing idc-index, s5cmd, TCIA-API or wget scripts: it pins the data release, checks every object (exact file count and bytes, or the provider's checksum), resumes, refuses what it must not fetch, and records licence and citation.

## Before the first command

If `radget --version` fails, ask the user before installing anything, then install radget into an environment of its own (Python 3.12 or later):

```bash
python3 -m venv ~/.venvs/radget && ~/.venvs/radget/bin/python -m pip install "git+https://github.com/SecondBook5/radget@v0.4.0"
source ~/.venvs/radget/bin/activate
export RADGET_ROOT=/path/with/room        # datasets land in $RADGET_ROOT/<dataset_id>/ (default ~/radget_data)
```

- Results are JSON on stdout; progress goes to stderr. Add `-q` when you parse the output.
- Exit status: 0 done; 1 a download left objects failed or stopped, or a verification did not pass; 2 an error, explained in one line.
- `radget <module> --help` lists every option. Every module is also a Python function with the same name and arguments (`radget.search(...)`, `radget.download(...)`), returning DataFrames or dicts.

## The workflow

Steps 1 to 4 read or write only small metadata files. Downloads begin at step 6.

**1. Find.** `radget search <words> [--modality CT] [--region chest] [--source idc] -l 20 -q`. Give the dataset's name or a few distinctive words. Any word matches (`-ao and`: every word), registered datasets come first, and within each part the rows that hold more of the words. A row whose `radget_dataset` is set is a registered dataset: use that id everywhere below. A row without one is a pointer from the literature catalog (`origin: catalog`). If its `radget_source` is set, a source module can still fetch it (step 10). `radget list -q` lists every registered dataset. To choose by what a dataset holds, use the filters `--disease "kidney cancer"`, `--endpoint OS`, `--annotation mask`, `--min-patients 100`, `--access open`, `--clinical`, `--molecular`, `--pathology`: they read what each registered dataset documents, not what each patient has. To see what a whole repository holds, registered or not, use `radget discover <idc|tcia|aws|huggingface|zenodo> [words] -q`; its `discoverable` rows are unchecked, so say so. To find which IDC collections hold annotations of a structure, by method, age or contrast ("pediatric CT with hand-drawn thymus contours"), use `radget find <words> [-m CT] [--method manual] [--age-max 17] [--contrast] -q` instead of `radget search`; each row has its `fetch` command. Even with `-q` it prints `understood:` (how it read the words) and `note:` lines (caveats on the counts) on stderr: relay them to the user with the rows, since the counts overstate what exists without them.

**2. Read the card.** `radget info <id> -q` returns a JSON list with one card per id, with these fields:

| Field | What it tells you |
|---|---|
| `groups`, `download` | The groups the dataset has, and the ones fetched by default |
| `licence`, `licence_terms_to_confirm` | The licence, and terms that need the user's confirmation (step 5) |
| `companions` | Molecular data radget can fetch and link (step 9), and a TCIA page's other files: clinical tables, annotations, and slides in IBM Aspera packages (source `tcia_aspera`) |
| `not_fetched` | Parts that exist elsewhere and that the dataset's download leaves out, each with the reason and, where radget can fetch it, the command. Tell the user. |
| `paths` | Where everything lands, including `manifest_dir` |

**3. Size it before downloading anything.**
- IDC datasets: `radget idc <accession> -q` gives series, files and bytes per modality and per analysis result (`analysis_result_id`). It reads the local index (under a second and about 160 MB) and writes nothing.
- Any dataset: `radget manifest <id> -q` writes the pinned list of objects (a few small files). Its result's `images` gives `bytes`, the object count (`series` for IDC, `objects` otherwise) and `by_group`, the same per group; add `--companions` for the molecular data (`companions`). IDC results also give `size_TB`, in TB of 10^12 bytes. On a cluster login node, run both as short jobs (Rules).

- To see that a dataset still works before a long download: `radget check <id>` builds the manifest and downloads the smallest file of each group into a temporary folder.

**4. Settle the scope with the user before a large download.** These choices change the bytes most:
- **Slides.** Whole-slide images are part of the default download of the TCGA and CPTAC cohorts and are usually most of the bytes (TCGA-LUAD: 646 of 666 GB). Ask unless the user already chose ("slides too", "radiology only"), and either way state the slides' share. For radiology only, rebuild the manifest with the groups to keep: `radget manifest <id> --groups ct,pt --force`, taking the group names from the card.
- **Annotation sets.** IDC analysis results (`expert`: made by people; `ai`: made by software) are off by default. `radget idc <accession> -q` gives each one's bytes. Add them with `--groups all`, or name them.
- **Molecular data.** `--companions`, see step 9.
- **Disk.** Compare the bytes with the free space: `df -h "$RADGET_ROOT"`.

`--force` rebuilds a manifest and keeps every object already downloaded.

**5. Licence terms.** If `licence_terms_to_confirm` is not empty, quote those exact terms to the user and ask whether their use complies. Pass `--accept-licence` (Slurm: `IDC_ACCEPT_LICENCE=1`) only after they say yes in this conversation, because radget records it on the dataset card as their acceptance. Without the flag, radget refuses with exit status 2 and names the terms; that refusal is correct. A deadline, "just make it work" or "don't ask me" does not change this. In that case, do everything else (manifest, sizes, citation) and ask the one question. Only fetching needs the flag: `search`, `info`, `manifest`, `cite` and a source module without `--download` never do. A licence with no terms to confirm is reported to the user, not asked about: CC BY, or a GEO companion whose record states no licence (the images' terms apply to it).

**6. Pilot.** Fetch a few objects, then look at them. An object is one series (IDC) or one file or archive (other sources). Its typical size is a group's `bytes` divided by its object count (step 3), and one object can be far larger (IDC v25 has CT series of over 1 GB and slides of over 4 GB).
- `radget download <id> --shard 0 --limit 3`: the first 3 objects of shard 0, in manifest order, which mixes groups. `--limit` without `--shard` takes N from every shard.
- One group of an IDC collection: `radget idc <accession> --download --groups ct --limit 3 --dataset-id <id>_pilot`: the first 3 CT series, in a folder of their own.
- A dataset of one or two large archives (several Zenodo records): a pilot would be the whole download. Skip it and say so.
- `radget download` selects by group, not by patient, so a pilot is not a matched imaging and molecular pair. Say so when the user needs both, or choose patients with `radget cohort` (step 12).
- `radget verify <id>` after a pilot exits 1 with `passed: false` and most objects `missing`. That is expected; `complete` counts what arrived.

**7. Download.** A few tens of GB on a machine you may load: `radget download <id>` (add `--companions` for the molecular data and a TCIA page's other files). Anything larger, or anything on a shared cluster, runs as Slurm jobs: read `references/slurm.md`. Every run is resumable: run the same command again, and finished objects are skipped while failed ones are retried. Failed ones are listed in `<manifest_dir>/ledger/shard_NNN.failed.tsv`.

**8. Verify.** `radget verify <id> --deep` checks exact file counts and bytes, or checksums. Report `passed`, `complete`, `missing` and `mismatch`, and for companions the link counts. Damaged objects: `radget download <id> --refetch-mismatched`, then `radget verify <id> --deep` again.

**9. Imaging with molecular data.** The molecular companions are GEO (expression), the GDC (open-access genomics and clinical) and the PDC (proteomics). `radget manifest <id> --companions --no-images`, then `radget download <id> --companions --no-images`. Files land in `<root>/<id>/companions/<source>/…`. The download also writes the link table `links/<source>_<accession>.csv`, one row per patient (`in_imaging`, `in_companion`, the molecular case and its samples), and returns its counts: patients matched, imaging only, companion only. Report the counts only.
- `radget download` fetches whole groups, not chosen patients. For only the patients who have both, build a cohort with `radget cohort create <name> --datasets <id> --molecular` (step 12), or download the groups and select with the link table (its counts say how many; molecular companions are small, but check their `bytes` in the manifest result first, since TCIA's slides are not).
- If the manifest result names `controlled_access_files_left_out`, tell the user how many files were withheld and that they need controlled access.
- A GDC or PDC companion fetches what the registry names (GDC: `data_types`; PDC: the protein assemblies), not every open-access file. When the user wants more, list it and ask:
  - `radget gdc <project> -q` lists every open-access data type with its file count (no bytes) for the whole project; for CPTAC-3 that is every CPTAC cancer, while the registered companion holds the cohort's cases only. `radget gdc <project> --download --data-types "<type>,<type>" --dataset-id <id>_gdc` fetches them, for the whole project.
  - `radget pdc <study> -q` lists every file category with its bytes (PDC000153's raw mass spectra: 466 GB). `radget pdc <study> --download --data-categories "<category>"` fetches one.

**10. Sources outside the registry.** Each source module lists by default and fetches with `--download` into `<root>/<source>_<accession>/`, or into `--dataset-id <name>`. IDC series and TCIA series or files that are not CC BY are refused until the user agrees to the terms the refusal names (step 5):

| Source | Command |
|---|---|
| IDC collection | `radget idc <collection_id> [--groups ct] --download` |
| TCIA collection; its page's other files | `radget tcia "<Collection Name>" --download`; `radget tcia "<name>" --files` (with `--aspera`, its IBM Aspera packages too: list them first, since one can exceed a terabyte) |
| Zenodo record (one version) | `radget zenodo <record_id> [--files "*.zip"] --download` |
| Synapse folder | `radget synapse <syn_id> --download` (needs `SYNAPSE_AUTH_TOKEN` in the environment) |
| MIDRC data files, by object id | `radget midrc <selection.csv> --download --accept-licence` (a CSV with an `object_id` column; needs `MIDRC_CREDENTIALS`, the path of the user's MIDRC key file) |
| A pinned file or archive | `radget direct <url> --sha256 <hex> --download` |
| GEO series, GDC project, PDC study | `radget geo GSE…`, `radget gdc TCGA-…`, `radget pdc PDC…`, each with `--download` |

These modules skip the registry's curated groups, licence record and citation, so use a registered id when one exists. Their `--download` checks each object as it arrives, as `radget download` does. `radget verify` takes registered ids only, so it cannot check them again later.

**11. Cite.** `radget cite <id> [<id> …] --format bibtex -o refs.bib` covers the datasets, their papers, the archives (IDC, TCIA, GEO, GDC), the companions and radget itself. A paper entry lists the authors radget records, often the first author and "others". A dataset's `@misc` entry holds its title, DOI and licence, and its full data citation (authors, year, version) is in the text form, `radget cite <id>`. Tell the user which entries to complete if their journal wants every author.

**12. A cohort from several datasets, or only some patients.** `radget cohort` chooses patients by their own clinical records. `create` fetches clinical tables only (a few MB), never images.

```bash
radget cohort list -q                          # shipped recipes (renal-cancer, hcc, nsclc, ...) and cohorts made here
radget cohort create liver-survival --disease liver-cancer --modality CT --require-outcome OS
radget cohort report liver-survival --markdown # people, events, what is known, and the bytes of the images
radget cohort download liver-survival --groups ct --limit 1
radget cohort verify liver-survival --deep
```

- Settle terms first (step 5): `create` and `download` refuse with every set of terms at once, and take `--accept-licence` only after the user agrees.
- Read the report to the user before a download: unique people, observed events per outcome, unresolved overlaps, datasets that are `not obtained` or `failed`, the size and the cautions.
- Outcomes with different time origins (diagnosis, surgery, first TACE) are different endpoints. Never pool them, and say so when the user asks for "survival".
- For "CT before treatment" or "within 90 days before diagnosis": `--exam-before treatment`, or `--exam-before diagnosis --within-days 90`. Only datasets whose source says when their exams were made can meet it (docs/harmonization.md lists them; TCGA cannot). Tell the user which datasets dropped out for that reason.
- Split training and test data by `person_id`, never by `patient_id`: one person can be in two datasets.
- In a `query`, join `patients USING (dataset_id, patient_id, person_id)` and add `AND speaks_for_person`, or a person in two datasets counts twice.
- `create` exits 1 when a dataset could not be read or only in part: the others are used, and `incomplete` and `problems` say what is missing. `verify` exits 1 when an image of a chosen group is not here or damaged.
- The tables, `query` and `export` hold patient ids. Show the user counts, not rows.

## Rules

- **Patient identifiers stay where radget puts them.** Manifests (`shard_*.csv`, `cases.csv`) and link tables hold PatientIDs, case ids and DICOM UIDs and are written mode 600. Read them only to count: print row counts and counts of distinct values, never the values, not even as a tally (`Counter`, `value_counts`, `sort | uniq -c`, `head`). Never commit `manifests/` or `links/`.
- **Finished objects are read-only and never altered.** Do not chmod, move or delete them to get past an error. Use `--refetch-mismatched` for damaged objects and `radget manifest … --force` for a new selection.
- **Refusals are final.** radget refuses controlled-access data, restricted Zenodo records, MIDRC objects outside its open commons and TCIA limited-access collections. Tell the user what was refused and where it lives (`not_fetched` says), and do not fetch it with another tool.
- **IBM's software is the user's to install.** `--aspera`, and any dataset or companion whose `source` is `tcia_aspera`, need IBM's `ascli` and transfer program, which come under IBM's licence. When radget says one is missing, give the user the link it prints; do not install it or accept the licence for them. Where a `not_fetched` sentence names a `radget tcia … --aspera` command, offer it.
- **No heavy work on a cluster login node.** `search`, `find`, `info`, `list` and `cite` are light (`find` only queries IDC's annotation tables, about 8 MB, cached after the first run: 0.6 to 1.5 s and 300 to 600 MB). So are `radget idc` listings (under a second, about 160 MB). IDC manifest builds (NLST: about 6 s and 1.5 GB), downloads and deep verification are jobs.
- **`radget setup <source>` installs packages** into the running Python. Use `radget setup <source> --check` to only report, and add `--reach` to also ask whether the source answers from this machine (on a cluster, from a compute node).

## Where things land

```
$RADGET_ROOT/<id>/
├── DATASET.json                 the card: source, release, licence, citation, counts, confirmations
├── images/<group>/…             checked, read-only objects (folders named by object id, never by patient)
├── companions/<source>/…        GEO, GDC, PDC and TCIA page files
├── manifests/<source>/<release>/   shard_NNN.csv (private), summary.json, ledger/, verification_<UTC>.json
├── links/<source>_<accession>.csv  imaging patient ↔ molecular case (private)
└── logs/                        Slurm logs
```

## Common mistakes

| Mistake | Instead |
|---|---|
| Downloading a TCGA or CPTAC cohort's default groups without saying that slides are most of the bytes | Size the groups (step 3); ask about slides unless the user chose; then `--groups` |
| Reading a pilot's `passed: false` as a failure | Read `complete`. Only a full download is expected to pass. |
| Promising a pilot of patients who have both imaging and molecular data | radget fetches groups, not patients (step 6) |
| Sizing a Slurm array from `radget info`'s `shards` | Use `shards` in the built manifest's `summary.json` (references/slurm.md) |
| Running `radget setup idc` to check an install | `radget setup idc --check` |
| Adding `--accept-licence` to get past an error | Ask the user, quoting the terms (step 5) |
| Writing a custom downloader for an unregistered IDC, TCIA or Zenodo dataset | The source module with `--download` (step 10) |
