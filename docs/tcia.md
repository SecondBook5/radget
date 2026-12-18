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

`--aspera`\
With `--files`: also the files in the page's [IBM Aspera packages](#ibm-aspera-packages), through IBM's `ascli`, which you install. Without it, packages are listed and not fetched.\
Python: `aspera=True`.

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
&rarr; With no argument, one row per collection and analysis result: `name`, `slug`, `kind`, `doi`, `subjects`, `date_updated`, and four counts of its downloads: `series_lists` (DICOM series lists: fetch the series with `radget tcia <name> --download`, or from IDC), `files` (plain files: `--files` lists and fetches them), `aspera_packages` (fetched only with `--aspera`) and `limited` (listed, never fetched). The counts are read from TCIA's listing alone; `--files` gives the exact status of each download of one page.\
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

The files in a page's IBM Aspera packages: first how many there are and how large, then two of them, then all:

```bash
radget tcia brain-mets-lung-mri-path-segs --files --aspera
radget tcia brain-mets-lung-mri-path-segs --files "*.nii.gz" --aspera --download --limit 2
radget tcia brain-mets-lung-mri-path-segs --files --aspera --download
```
```python
# Python
radget.tcia("brain-mets-lung-mri-path-segs", files="*", aspera=True)
radget.tcia("brain-mets-lung-mri-path-segs", files="*.nii.gz", aspera=True, download=True, limit=2)
radget.tcia("brain-mets-lung-mri-path-segs", files="*", aspera=True, download=True)
```
&rarr; The same rows, where a package gives in `bytes` the size of its files and in `reason` their number; the names of the files, which can hold subject ids, are not shown.

### IBM Aspera packages

TCIA serves some downloads (CPTAC's whole-slide images, many NIfTI volumes and masks) only through Aspera, IBM's transfer software. With `--aspera`, radget lists and fetches the files in them by running `ascli`, IBM's command-line tool. You install it once ([IBM's instructions](https://ibm.github.io/aspera-cli/installation/)): the portable package for Linux or Windows holds all it needs and asks for no administrator rights. radget does not install it, because the transfer program it brings is under IBM's licence.

Two registered datasets hold such packages, and come like any other once `ascli` is installed: `brain_mets_lung_mri_path_segs` (MRI and slides, 20.6 GB; `--groups mri` in the manifest leaves out the slides) and the companions of `lung_fused_ct_pathology` (slides, 23.2 GB):

```bash
radget manifest brain_mets_lung_mri_path_segs --companions && radget download brain_mets_lung_mri_path_segs --companions
radget manifest lung_fused_ct_pathology --companions && radget download lung_fused_ct_pathology --companions
```
```python
# Python
for dataset in ("brain_mets_lung_mri_path_segs", "lung_fused_ct_pathology"):
    radget.manifest(dataset, companions=True)
    radget.download(dataset, companions=True)
```

For any other page, use `radget tcia <name> --files --aspera`, as in the examples above.

- **Look at the size first.** A package can hold more than a terabyte. For a page you name yourself, `--files` narrows its files by name, and `--limit` takes the first few.
- **What is checked.** Each file's size, against the package's listing. Aspera gives no checksum, so radget records each file's sha256 when it downloads it, and verification checks against that.
- **Where files go.** `companions/tcia_aspera/<slug>/<download type>/` (a registered dataset's own images: `images/<group>/`), as `<object id><suffix>`, with the published name in the private manifest.
- **What stays private.** The names of a package's files, which can hold subject ids: they are in the manifest, which only you can read, and not in radget's output, the system's log or the list of running programs. So an error of `ascli` is told in a few known words, not in its own.
- **How files come.** Many at a time over at most two connections, whatever `--workers` says: TCIA's server turned some away when there were eight.
- **What a rerun does.** Finished files are kept. The batches that were cut off (up to 100 files or 1 GB each, or one larger file) start over.
- **Your network** must let Aspera through (TCIA's server uses port 33001, TCP and UDP).
- **On Windows**, where `gem install` leaves `ascli` as a batch file, the data root cannot have `&`, `|`, `<`, `>`, `^` or `%` in its name.

### What `--files` fetches, and what it does not

A download is fetched when TCIA lists it as Public and its attachment is a file in TCIA's own uploads folder. The file is asked for on TCIA's host only: a redirect to any other host fails that file. It is stored as `<object id><suffix>` under `companions/tcia_files/<slug>/<download type>/`, with its published name in the private manifest. TCIA publishes no checksums for these files, so radget records each file's sha256 when it downloads it, and verification checks against that.

Everything else is listed with its reason and not fetched:

| Reason | What it is |
|---|---|
| limited access | Needs a TCIA licence agreement (for example the radiology of TCGA-GBM) or NIH controlled-access approval through dbGaP (for example the images of the NCTN trials S0819 and CALGB50303). A download is limited when TCIA marks it so or when its licence is the NIH Controlled Data Access Policy, an NCTN/NCORP Data Archive License, TCIA Restricted or TCIA Limited, since TCIA marks some of those Public. |
| IBM Aspera package | Served through IBM's transfer software, not over HTTPS (for example CPTAC's whole-slide images): fetched only with `--aspera`. |
| DICOM series list | A `.tcia` file naming DICOM series: fetch the series themselves with `radget tcia <collection> --download`, or from IDC. |
| attachment is not on TCIA's host, or redirects to another host | radget fetches TCIA's files from TCIA only. |
| TCIA answers HTTP 404 (or another client error) for the file, or refuses access | TCIA lists the file but does not serve it. The rest of the page is still listed and fetched. |
| no file attached | The record points nowhere radget can read. |

A registered dataset can carry a page's files as a companion (`source = "tcia_files"`, fetched with `radget download <dataset> --companions`). There every file is pinned by name, size and sha256: a file that is new on the page, gone, or of another size stops the manifest build until someone has looked, and a file whose sha256 differs from its pin is refused.

It can carry a page's IBM Aspera packages too (`source = "tcia_aspera"`), as a companion or, when TCIA publishes the images only so, as the dataset's images. Each package is named by its title, with the number of its files and their bytes; names of files, which can hold subject ids, stay out of the registry. A page whose packages differ stops the manifest build.

# References

If you use `radget tcia` in a publication, please cite:

- Book AJ. radget: efficient retrieval of public medical imaging datasets (version 0.3.1). https://github.com/SecondBook5/radget
- Clark K, et al. The Cancer Imaging Archive (TCIA): maintaining and operating a public information repository. J Digit Imaging. 2013;26(6):1045-57. doi:10.1007/s10278-013-9622-7. PMID: 23884657.

and the datasets you used (`radget cite <dataset>`).
