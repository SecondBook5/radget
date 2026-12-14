> Python arguments are equivalent to long-option arguments (`--arg`), unless otherwise specified. Flags are True/False arguments in Python. The manual for any radget module can be called from the command line with `-h` / `--help`.

# Common options

These options mean the same thing in every module that takes them, whatever the source. Each module's page lists which ones it takes; this page shows each with an example.

**Results**\
`-o` `--out`\
Write the result to this file instead of standard out (JSON, or CSV with `--csv`; in Python a `.csv` name gives CSV). A file of that name is replaced, whole or (when the write fails) not at all. Every module takes it.\
Python: `out="path"`.

`-csv` `--csv`\
Command line only. Print tables as CSV instead of JSON (search, info, list and the source modules). The CSV holds the values as the source gives them: open it as text, as a spreadsheet may run a cell that starts with `=`, `+`, `-` or `@` as a formula.\
Python: tables come back as DataFrames; `json=True` gives a list of dicts.

`-q` `--quiet`\
Command line only. No progress information on stderr; stdout carries only the result.\
Python: `verbose=False`.

**Folders and registry**\
`--root`\
Cohort root: the folder every dataset lands in as `<root>/<dataset_id>/`. Default: `RADGET_ROOT`, else the root a site file gives (`RADGET_SITE`), else `[defaults] root` in the registry, which is `~/radget_data`. In a registry or site file, write a Windows path with forward slashes or in single quotes (`root = 'D:\radget_data'`): in double quotes, `\` starts an escape. A dataset's folders nest deeply, and Windows stops a path at 260 characters unless long paths are enabled, so keep the root short there.

`--data-root`\
Images folder for this run instead of the layout's.

`--manifest-root`\
Manifests folder for this run instead of the layout's.

`--config`\
Another registry file. Default: `RADGET_CONFIG`, else the bundled `datasets.toml`.

`--release`\
Manifest release to use. Default: the registry's release (IDC), else the most recently built manifest.

### Examples

```bash
radget list --csv -o datasets.csv                                  # save a table as CSV
radget search lung --quiet | python -m json.tool                   # only the JSON result on stdout
radget download rider_lung_ct --root ~/cohorts                     # land under ~/cohorts/rider_lung_ct/
radget verify nlst --data-root /staging/nlst/dicom --manifest-root /staging/nlst/manifest
radget manifest tcga_luad --config my_datasets.toml --release v25  # another registry, a pinned release
```
```python
# Python
import radget

radget.list(out="datasets.csv")
radget.search("lung", verbose=False)
radget.download("rider_lung_ct", root="~/cohorts")
radget.verify("nlst", data_root="/staging/nlst/dicom", manifest_root="/staging/nlst/manifest")
radget.manifest("tcga_luad", config="my_datasets.toml", release="v25")
```

### Environment variables

| Variable | Meaning |
|---|---|
| `RADGET_ROOT` | Cohort root (the same as `--root`, which wins). |
| `RADGET_SITE` | A site file: one cluster's own settings, kept outside the registry. It may set the cohort root (`[defaults] root`) and, for a dataset the site downloaded before radget had one layout, the folders it lies in (`[datasets.<id>] layout` and `legacy`). It cannot change what a dataset is. The Slurm wrappers set it to `local/site.toml` of the checkout when that file exists ([cluster guide](slurm.md)). |
| `RADGET_CONFIG` | Registry file (the same as `--config`, which wins). |
| `SYNAPSE_AUTH_TOKEN` | Synapse personal access token; read from the environment only, never written or logged. |
| `MIDRC_CREDENTIALS` | Path of a MIDRC (Gen3) credentials file, for [`radget midrc`](midrc.md); read from the environment only, and neither the key nor the access tokens made from it are ever written or logged. |

### Exit status

`0` done; `1` a download left failed or stopped objects, or a verification did not pass; `2` an error, explained in one line on stderr (for example a registry key that is wrong, or a folder that cannot be created).
