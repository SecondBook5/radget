> Python arguments are equivalent to long-option arguments (`--arg`), unless otherwise specified. Flags are True/False arguments in Python. The manual for any radget module can be called from the command line with `-h` / `--help`. Options shared by every module (`-o`, `--csv`, `-q`, `--root`, `--config`, ...) are shown with examples in [Common options](options.md).

# radget info

The dataset card of one or more registered datasets: source and accession, release, licence, citation, DOIs, groups and default download, companions, the folders it lands in, and, once downloaded, the counts recorded in `DATASET.json`. Terms that need an explicit confirmation before a download (or an import) are shown as `licence_terms_to_confirm`; a manual companion also shows its `origin`. `not_fetched` lists what the dataset's registry entry says its download leaves out, each with its reason (for example radiology that is restricted at its archive).\
Return format: JSON (command line) or data frame/CSV (Python).

**Positional argument**\
`datasets`\
One or more registered dataset ids (see `radget list`).

**Optional arguments**\
`--release`\
Show the manifest folder of this release. Default: the registry's release (IDC), else the most recently built manifest.

`--root`\
Cohort root for the folders shown. Default: `RADGET_ROOT`, else `[defaults] root` in the registry.

`--data-root`\
Show this images folder instead of the layout's.

`--manifest-root`\
Show this manifests folder instead of the layout's (and the release's manifest folder under it).

`--config`\
Another registry file.

`-o` `--out`\
Path to a file the result is written to instead of standard out.\
Python: `out="path"`.

**Flags**\
`--shell`\
Command line only. One dataset's settings as `KEY='value'` lines, which `config.sh` reads for the Slurm wrappers.

`-csv` `--csv`\
Command line only. Returns results in CSV format.\
Python: use `json=True` to return a list of dicts instead of a DataFrame.

`-q` `--quiet`\
Command line only. No progress information on stderr.\
Python: use `verbose=False`.

### Examples

```bash
radget info nsclc_radiogenomics tcga_luad
radget info nlst --shell                     # KEY='value' lines that slurm/config.sh reads (command line only)
radget info tcga_luad --release v25 --root ~/cohorts   # the folders under another root
radget info synthrad2025_train ct_lymph_nodes  # a Zenodo record and its terms; a manual companion's origin
```
```python
# Python
import radget

radget.info(["nsclc_radiogenomics", "tcga_luad"])
radget.info("tcga_luad", release="v25", root="~/cohorts")
```
&rarr; Returns one record per dataset: `dataset_id`, `title`, `summary`, `source`, `accession`, `release`, `modalities`, `body_regions`, `groups`, `download`, `not_fetched`, `documented` (what the publisher documents, or null: `diseases`, `counts`, contrast `phases`, `annotations`, `clinical_columns` by category, `outcomes` with their columns, unit and the moment time is counted from, `overlaps` with other datasets, `cautions`, and the day each was `checked`), `shards`, `licence`, `licence_terms_to_confirm`, `citation`, `dois`, `pubmed`, `layout`, `companions`, `paths` (dataset_dir, card, images, manifests, manifest_dir, logs, companions, links, clinical) and `card` (the DATASET.json on disk, or null).

# References

If you use `radget info` in a publication, please cite:

- Book AJ. radget: efficient retrieval of public medical imaging datasets (version 0.4.0). https://github.com/SecondBook5/radget

and the datasets you used (`radget cite <dataset>`).
