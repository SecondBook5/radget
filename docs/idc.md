> Python arguments are equivalent to long-option arguments (`--arg`), unless otherwise specified. Flags are True/False arguments in Python. The manual for any radget module can be called from the command line with `-h` / `--help`. Options shared by every module (`-o`, `--csv`, `-q`, `--root`, `--config`, ...) are shown with examples in [Common options](options.md).

# radget idc

What NCI Imaging Data Commons holds for a collection, by modality and analysis result, from the index bundled with idc-index (the pinned data release; no network needed to list). With `--download`, fetch the collection's original series into the standard layout (from IDC's public AWS buckets with s5cmd, no login), checking exact file counts and bytes. For curated groups, licences and citations, register the collection in `datasets.toml` and use `radget manifest` / `download`.\
Return format: JSON (command line) or data frame/CSV (Python).

**Positional argument**\
`collection_id`\
IDC collection_id, e.g. `tcga_luad`.

**Optional arguments**\
`-g` `--groups`\
With `--download`: comma-separated modality groups in lower case (default: every original modality).

`--limit`\
Pilot: only the first N series.

`-w` `--workers`\
Series in parallel (default 8).

`--dataset-id`\
Folder name under the root for `--download` (lower-case letters, digits and `_`). The id of a registered dataset is refused (use [`radget download`](download.md)), and so is a folder that already holds another collection.

`--root`\
Cohort root (default: `RADGET_ROOT`, else the registry's).

`-o` `--out`\
Path to a file the result is written to instead of standard out.\
Python: `out="path"`.

**Flags**\
`-d` `--download`\
Fetch into the standard layout instead of only listing: builds a manifest (or reuses the existing one, unless it was built for another selection: it is then rebuilt, and what is already downloaded stays), downloads, and verifies. The dataset folder is `<root>/<source>_<accession>/` unless `--dataset-id` names another.

`--accept-licence`\
With `--download`: confirm the terms of series that IDC lists under anything other than CC BY (a non-commercial licence, or none stated). On a terminal radget asks instead; in a script or Slurm job the download stops without it and names the licences. Only the groups being fetched count. The confirmation is recorded in `DATASET.json`.\
Python: `accept_licence=True`.

`--describe`\
Count the original series by modality, body region, contrast phase and usability, read from series descriptions (filters adapted from the Pachter Lab's tcia-radiology-processing). For `tcga_brca`, `tcga_kirc`, `tcga_ov` and `tcga_blca` that code's per-project region rules apply too (for example, a `tcga_brca` chest series is labelled `chest_breast`). Counts only.\
Python: `describe=True`.

`-csv` `--csv`\
Command line only. Returns results in CSV format.\
Python: use `json=True` to return a list of dicts instead of a DataFrame.

`-q` `--quiet`\
Command line only. No progress information on stderr.\
Python: use `verbose=False`.

### Examples

```bash
radget idc rider_lung_ct
radget idc nsclc_radiomics_genomics --describe --csv
radget idc rider_lung_ct --download --groups ct --limit 5 --root ~/cohorts
radget idc rider_lung_ct --download --dataset-id rider_ct --workers 16 --limit 5
radget idc nsclc_radiomics_genomics --download --limit 2 --accept-licence   # CC BY-NC 3.0: non-commercial use only
```
```python
# Python
import radget

radget.idc("rider_lung_ct")
radget.idc("nsclc_radiomics_genomics", describe=True)
radget.idc("rider_lung_ct", download=True, groups="ct", limit=5, root="~/cohorts")
radget.idc("rider_lung_ct", download=True, dataset_id="rider_ct", workers=16, limit=5)
radget.idc("nsclc_radiomics_genomics", download=True, limit=2, accept_licence=True)
```
&rarr; Returns one row per modality or analysis result: `collection_id`, `idc_release`, `modality`, `analysis_result_id`, `series`, `files`, `bytes`, `licence`, `doi`. With `--describe`: one row per modality, `region`, `phase` and `viable`, with `series`, `files`, `bytes`. With `--download`: the manifest, download and verification results.

# References

If you use `radget idc` in a publication, please cite:

- Book AJ. radget: efficient retrieval of public medical imaging datasets (version 0.2.0). https://github.com/SecondBook5/radget
- Fedorov A, et al. National Cancer Institute Imaging Data Commons: Toward Transparency, Reproducibility, and Scalability in Imaging Artificial Intelligence. Radiographics. 2023;43(12):e230180. doi:10.1148/rg.230180. PMID: 37999984.

and the datasets you used (`radget cite <dataset>`).
