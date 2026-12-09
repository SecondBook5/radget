> Python arguments are equivalent to long-option arguments (`--arg`), unless otherwise specified. Flags are True/False arguments in Python. The manual for any radget module can be called from the command line with `-h` / `--help`. Options shared by every module (`-o`, `--csv`, `-q`, `--root`, `--config`, ...) are shown with examples in [Common options](options.md).

# radget tcia

What The Cancer Imaging Archive (TCIA) holds, in three views:

- **With no argument:** every TCIA collection and analysis result, with what kinds of downloads each has, read from TCIA's site API.
- **With a collection name:** its public DICOM series by modality, through TCIA's NBIA REST API (`getSeries`). With `--download`, fetch every series as a ZIP (`getImage`), check its image count and bytes against TCIA's metadata, and unpack it into a folder named uuid5(NAMESPACE_OID, SeriesInstanceUID), so no identifier appears in a path.
- **With a name and `--files`:** the other downloads of that collection's or analysis result's page (clinical tables, annotation spreadsheets, feature tables, ZIP archives), each with its size, licence and whether radget fetches it. With `--download`, fetch those files, with the same manifest, ledger and verification as every other source.

Return format: JSON (command line) or data frame/CSV (Python).

**Positional argument**\
`collection`\
Optional. A TCIA collection name, e.g. `"RIDER Lung CT"`. With `--files`, a collection or an analysis result, named by its slug (`tcga-kirc-radiogenomics`) or its short title (`TCGA-KIRC-Radiogenomics`), ignoring case and with spaces as hyphens. With none, radget lists TCIA.

**Optional arguments**\
`-g` `--groups`\
With `--download` (series): comma-separated modality groups in lower case.

`--files`\
List the page's other downloads instead of the collection's series; with `--download`, fetch the files among them. An optional value narrows the files by name: comma-separated names or glob patterns (`--files "*.csv,*.xlsx"`), matched with upper and lower case as TCIA writes them; with none, every file. Put the name before `--files`, since a word right after it is read as a pattern.\
Python: `files="*"`, or names and patterns as a string or a list.

`--limit`\
Pilot: only the first N series or files.

`-w` `--workers`\
Series or files in parallel (default 8).

`--dataset-id`\
Folder name under the root for `--download` (lower-case letters, digits and `_`). The id of a registered dataset is refused (use [`radget download`](download.md)), and so is a folder that already holds another collection or page.

`--root`\
Cohort root (default: `RADGET_ROOT`, else the registry's).

`-o` `--out`\
Path to a file the result is written to instead of standard out.\
Python: `out="path"`.

**Flags**\
`-d` `--download`\
Fetch into the standard layout instead of only listing: builds a manifest (or reuses the existing one, unless it was built for another selection: it is then rebuilt, and what is already downloaded stays), downloads, and verifies. The dataset folder is `<root>/<source>_<accession>/` unless `--dataset-id` names another (`tcia_<collection>` for series, `tcia_files_<slug>` for a page's files).

`--accept-licence`\
With `--download`: confirm the terms of series or files that TCIA publishes under anything other than CC BY (a non-commercial licence, or none stated). On a terminal radget asks instead; in a script or Slurm job the download stops without it and names the licences. The confirmation is recorded in `DATASET.json`.\
Python: `accept_licence=True`.

`-csv` `--csv`\
Command line only. Returns results in CSV format.\
Python: use `json=True` to return a list of dicts instead of a DataFrame.

`-q` `--quiet`\
Command line only. No progress information on stderr.\
Python: use `verbose=False`.

### Examples

All of TCIA, then one collection's series:

```bash
radget tcia --csv
radget tcia "RIDER Lung CT"
radget tcia "RIDER Lung CT" --download --groups ct --limit 2
radget tcia "RIDER Lung CT" --download --dataset-id rider_tcia --workers 4
```
```python
# Python
import radget

radget.tcia()
radget.tcia("RIDER Lung CT")
radget.tcia("RIDER Lung CT", download=True, groups="ct", limit=2)
radget.tcia("RIDER Lung CT", download=True, dataset_id="rider_tcia", workers=4)
```
&rarr; With no argument, one row per collection and analysis result: `name`, `slug`, `kind`, `doi`, `subjects`, `date_updated`, and four counts of its downloads: `series_lists` (DICOM series lists: fetch the series with `radget tcia <name> --download`, or from IDC), `files` (plain files: `--files` lists and fetches them), `aspera_packages` and `limited` (listed, never fetched). The counts are read from TCIA's listing alone; `--files` gives the exact status of each download of one page.\
&rarr; With a collection, one row per modality: `collection`, `modality`, `series`, `files`, `bytes`, `licences`.

The files of a page:

```bash
radget tcia tcga-kirc-radiogenomics --files
radget tcia tcga-kirc-radiogenomics --files --download
radget tcia CPTAC-AML --files "*.xlsx" --download --accept-licence   # the flag matters only when terms ask for it
```
```python
# Python
radget.tcia("tcga-kirc-radiogenomics", files="*")
radget.tcia("tcga-kirc-radiogenomics", files="*", download=True)
radget.tcia("CPTAC-AML", files="*.xlsx", download=True, accept_licence=True)
```
&rarr; Returns one row per download of the page: `page`, `kind`, `title`, `type`, `file`, `bytes`, `stated_size`, `licence`, `access`, `date_updated`, `link` (for an Aspera package, where TCIA points for it), `status` (`fetched` or `not fetched`) and `reason`.

### What `--files` fetches, and what it does not

A download is fetched when TCIA lists it as Public and its attachment is a file in TCIA's own uploads folder. The file is asked for on TCIA's host only: a redirect to any other host fails that file. It is stored as `<object id><suffix>` under `companions/tcia_files/<slug>/<download type>/`, with its published name in the private manifest. TCIA publishes no checksums for these files, so radget records each file's sha256 when it downloads it, and verification checks against that.

Everything else is listed with its reason and never fetched:

| Reason | What it is |
|---|---|
| limited access | Needs a TCIA account and a signed licence agreement (for example the radiology of TCGA-GBM). |
| IBM Aspera package | Served through IBM's transfer client, not over HTTPS (for example CPTAC's whole-slide image packages). |
| DICOM series list | A `.tcia` file naming DICOM series: fetch the series themselves with `radget tcia <collection> --download`, or from IDC. |
| attachment is not on TCIA's host, or redirects to another host | radget fetches TCIA's files from TCIA only. |
| TCIA answers HTTP 404 (or another client error) for the file, or refuses access | TCIA lists the file but does not serve it. The rest of the page is still listed and fetched. |
| no file attached | The record points nowhere radget can read. |

A registered dataset can carry a page's files as a companion (`source = "tcia_files"`, fetched with `radget download <dataset> --companions`). There every file is pinned by name, size and sha256: a file that is new on the page, gone, or of another size stops the manifest build until someone has looked, and a file whose sha256 differs from its pin is refused.

# References

If you use `radget tcia` in a publication, please cite:

- Book AJ. radget: efficient retrieval of public medical imaging datasets (version 0.1.0). https://github.com/SecondBook5/radget
- Clark K, et al. The Cancer Imaging Archive (TCIA): maintaining and operating a public information repository. J Digit Imaging. 2013;26(6):1045-57. doi:10.1007/s10278-013-9622-7. PMID: 23884657.

and the datasets you used (`radget cite <dataset>`).
