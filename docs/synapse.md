> Python arguments are equivalent to long-option arguments (`--arg`), unless otherwise specified. Flags are True/False arguments in Python. The manual for any radget module can be called from the command line with `-h` / `--help`. Options shared by every module (`-o`, `--csv`, `-q`, `--root`, `--config`, ...) are shown with examples in [Common options](options.md).

# radget synapse

Files under a Synapse folder or project, by extension, through the Synapse REST API. A personal access token is required: radget reads it only from `SYNAPSE_AUTH_TOKEN` and never writes or logs it. Original file names can carry DICOM UIDs and dates, so the listing shows counts by extension only, and downloads are stored as `<synapse id><extension>` with the original names kept in the private manifest. Each file is checked against Synapse's size and MD5. If Synapse refuses a file (conditions for use not accepted), radget says so and does not fetch it.\
Return format: JSON (command line) or data frame/CSV (Python).

**Positional argument**\
`entity_id`\
A Synapse id, e.g. `syn26722571` (MSK-MIND radiology).

**Optional arguments**\
`--extensions`\
With `--download`: comma-separated file extensions to fetch, e.g. `.nii.gz,.mha`. Files with any other extension are left out, and their number is given (`files_left_out` in the manifest's result).

`--limit`\
Pilot: only the first N files.

`-w` `--workers`\
Files in parallel (default 8).

`--dataset-id`\
Folder name under the root for `--download` (lower-case letters, digits and `_`). The id of a registered dataset is refused (use [`radget download`](download.md)), and so is a folder that already holds another Synapse entity.

`--root`\
Cohort root (default: `RADGET_ROOT`, else the registry's).

`-o` `--out`\
Path to a file the result is written to instead of standard out.\
Python: `out="path"`.

**Flags**\
`-d` `--download`\
Fetch into the standard layout instead of only listing: builds a manifest (or reuses the existing one, unless it was built for another selection: it is then rebuilt, and what is already downloaded stays), downloads, and verifies. The dataset folder is `<root>/<source>_<accession>/` unless `--dataset-id` names another.

`-csv` `--csv`\
Command line only. Returns results in CSV format.\
Python: use `json=True` to return a list of dicts instead of a DataFrame.

`-q` `--quiet`\
Command line only. No progress information on stderr.\
Python: use `verbose=False`.

### Examples

```bash
export SYNAPSE_AUTH_TOKEN=...   # from synapse.org, Account Settings, Personal Access Tokens
radget synapse syn26722571
radget manifest msk_mind && radget download msk_mind
radget synapse syn26722571 --download --extensions .nii.gz,.mha --limit 3 --workers 4 --dataset-id mind_pilot
```
```python
# Python
import radget

radget.synapse("syn26722571")
radget.download("msk_mind")
radget.synapse(
    "syn26722571",
    download=True,
    extensions=".nii.gz,.mha",
    limit=3,
    workers=4,
    dataset_id="mind_pilot",
)
```
&rarr; Returns one row per extension: `entity`, `extension`, `files`.

# References

If you use `radget synapse` in a publication, please cite:

- Book AJ. radget: efficient retrieval of public medical imaging datasets (version 0.3.1). https://github.com/SecondBook5/radget

and the datasets you used (`radget cite <dataset>`).
