> Python arguments are equivalent to long-option arguments (`--arg`), unless otherwise specified. Flags are True/False arguments in Python. The manual for any radget module can be called from the command line with `-h` / `--help`. Options shared by every module (`-o`, `--csv`, `-q`, `--root`, `--config`, ...) are shown with examples in [Common options](options.md).

# radget search

Search radget's registry and a bundled catalog of 468 public radiology datasets mined from the literature by the Pachter Lab ([radiology_dataset_db](https://github.com/pachterlab/radiology_dataset_db)). Registered datasets come first, and within each part the rows that hold more of the keywords; catalog rows show the curators' `verified` flag, the radget dataset they describe (if any), and the source radget could fetch them from.\
Return format: JSON (command line) or data frame/CSV (Python).

**Positional argument**\
`keywords`\
One or more words matched (case-insensitive) in names, paper titles, summaries and MeSH terms, e.g. `lung nodule`. Optional.

**Optional arguments**\
`-m` `--modality`\
A modality: CT, MR (or MRI), PT (or PET), X-ray (CR, DX), US, NM, SM, SEG, RTSTRUCT.

`-r` `--region`\
A body region: chest, brain, abdomen, pelvis, limbs.

`-s` `--source`\
Only rows radget can fetch from this source: idc, tcia, synapse, direct, zenodo, geo, gdc, pdc, tcia_files, tcia_aspera (catalog rows with a Zenodo link map to zenodo).

`-ao` `--andor`\
`or` (default): any keyword matches. `and`: every keyword matches.

`-l` `--limit`\
At most this many rows.

`--disease`\
A disease by any usual name (`"kidney cancer"`, `RCC`, `HCC`). A wider term finds the narrower ones. This finds datasets, and a dataset can also hold people without the disease: [`radget cohort --disease`](cohort.md) asks each patient's record.

`--endpoint`\
A documented outcome: OS, DFS, progression.

`--annotation`\
A kind of annotation (mask, contour, box, point, score, dose, map) or a structure (`"kidney tumor"`).

`--phase`\
A contrast phase, e.g. arterial. When no dataset documents a phase or an endpoint of that name, the ones that are documented are listed.

`--min-patients`\
At least this many patients. A dataset that documents only exams is left out.\
Python: `min_patients=100`.

`--access`\
`open`, `terms` (a licence to confirm) or `request` (only its owner gives it out).

`--config`\
Another registry file.

`-o` `--out`\
Path to a file the result is written to instead of standard out.\
Python: `out="path"`.

**Flags**\
`--verified`\
Only catalog rows the catalog's curators verified (registered datasets always show).\
Python: `verified=True`.

`--clinical`, `--molecular`, `--pathology`, `--longitudinal`\
Only datasets with clinical tables, with molecular companions, with slides, with follow-up of the same patients.\
Python: `clinical=True`, ...

`-csv` `--csv`\
Command line only. Returns results in CSV format.\
Python: use `json=True` to return a list of dicts instead of a DataFrame.

`-q` `--quiet`\
Command line only. No progress information on stderr.\
Python: use `verbose=False`.

### Examples

```bash
radget search lung nodule --modality CT --andor and --limit 10
radget search tumor --region brain --verified       # catalog rows checked by its curators
radget search lung --source idc --csv -o lung.csv   # only what radget can fetch from IDC
radget search --disease "kidney cancer" --modality CT --annotation mask --min-patients 200
radget search --disease HCC --endpoint OS --clinical --access open
radget search --phase arterial --min-patients 200
radget search --disease "prostate cancer" --longitudinal
radget search --disease "kidney cancer" --molecular --pathology
```
```python
# Python
import radget

radget.search(["lung", "nodule"], modality="CT", andor="and", limit=10)
radget.search("tumor", region="brain", verified=True)
radget.search("lung", source="idc", out="lung.csv")
radget.search(disease="kidney cancer", modality="CT", annotation="mask", min_patients=200)
```
&rarr; Returns one row per match: `name`, `radget_dataset`, `radget_source`, `origin` (registry or catalog), `verified`, `modalities`, `body_regions`, and for catalog rows `catalog` (`radiology_dataset_db`, or `radget` for rows added with [`radget catalog promote`](catalog.md#radget-catalog-promote)), `num_patients`, `num_images`, `paper_title`, `paper_year`, `paper_link`, `pubmed`, `dataset_link`.

# Searching by what a dataset holds

The options from `--disease` to `--longitudinal` read what the publisher of each registered dataset documents, as recorded in the registry ([coverage page](coverage.md)). The literature catalog does not record these, so with any of them only registered datasets are found, and each row also has `diseases`, `patients`, `counts`, `endpoints`, `annotations` and `access`.

This is a search of datasets, not of patients. That a dataset documents overall survival does not say that every patient has it, or that its survival can be compared with another dataset's.

# Keeping the catalog current

The catalog has two parts: radiology_dataset_db's file, pinned to one upstream commit (`src/radget/data/radiology_db.lock.json` records the commit and the file's sha256), and the rows reviewed and added since (`src/radget/data/radiology_db_additions.csv`); the papers a reviewer rejected are listed apart (`src/radget/data/radiology_db_rejected.csv`) and never searched. Three actions of [`radget catalog`](catalog.md) keep it current. `update` and `promote` show what they would change and change nothing without `--execute`; `mine` writes only a new review file.

1. **Take upstream's newer version.** [`radget catalog update`](catalog.md#radget-catalog-update) fetches the upstream file as of a commit (default: the latest), checks that search can read it, and lists the datasets added, removed and changed. `--execute` replaces the bundled file and its lock; then name the new commit and row count where the result's `next` says (`NOTICE`, `README.md`, this page, `src/radget/data/README.md`).
2. **Find papers the catalog lacks.** [`radget catalog mine`](catalog.md#radget-catalog-mine) runs the PubMed half of upstream's pipeline (the same query, citation filter and PubMed fields) and writes the new papers to a review file, each with a proposed dataset link and whether it answers. The fields upstream asks a language model for (the dataset's name, sizes, modalities, body regions, extra data, availability) are left empty.
3. **Review, then promote.** Open the review file. For each paper you have checked, fill in `name` and the dataset's fields and set `verified` to `1` (a public dataset, fields checked); for a paper that is not a public dataset, set `verified` to `0` (rejected: no name needed, and `Comments` may say why). [`radget catalog promote`](catalog.md#radget-catalog-promote) lists what would be added and every problem, by line; `--execute` adds the reviewed rows, and records the rejected papers so that `mine` does not propose them again. Rows whose `verified` is still empty stay in the file for later.

```bash
radget catalog update                                       # anything new upstream?
radget catalog update --ref latest --execute                # take it
radget catalog mine candidates.csv --mindate 2026/03/29     # papers since the bundled catalog was built
radget catalog promote candidates.csv                       # after the review: what would be added
radget catalog promote candidates.csv --execute
```

Upstream's `verified` flag was set by hand for the 100 most-cited rows (75 verified, 25 rejected); the other 368 are not reviewed, and upstream does not say what earns a 1. Rows added with `radget catalog promote` carry their reviewer's flag and come back with `catalog: "radget"`, so the two are never mixed up.

# References

If you use `radget search` in a publication, please cite:

- Book AJ. radget: efficient retrieval of public medical imaging datasets (version 0.4.0). https://github.com/SecondBook5/radget
- The catalog: radiology_dataset_db, Pachter Lab (BSD 2-Clause), https://github.com/pachterlab/radiology_dataset_db

and the datasets you used (`radget cite <dataset>`).
