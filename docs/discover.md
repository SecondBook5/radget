> Python arguments are equivalent to long-option arguments (`--arg`), unless otherwise specified. Flags are True/False arguments in Python. The manual for any radget module can be called from the command line with `-h` / `--help`. Options shared by every module (`-o`, `--csv`, `-q`, `--root`, `--config`, ...) are shown with examples in [Common options](options.md).

# radget discover

List what a whole repository holds, and which of it radget registers. `radget search` looks in what radget knows; this looks at the repository itself, so it also finds what nobody has registered yet.

| Repository | What is listed | Where it is read |
|---|---|---|
| `idc` | every collection of the NCI Imaging Data Commons | the installed index (no request) |
| `tcia` | every collection of The Cancer Imaging Archive | its site's API |
| `aws` | the medical imaging datasets of the Registry of Open Data on AWS | its published index |
| `huggingface` | the dataset repositories that match your words (at most 100) | the Hub's API |
| `zenodo` | the dataset records with all of your words (at most 100, best matches first) | Zenodo's API |

Every row says how far radget goes with it, in `integration`:

- **curated**: registered. A person read its licence, groups, clinical files and overlaps, and its files are pinned. `radget_dataset` names the ids, and `radget info <id>` shows them.
- **discoverable**: only listed. The row is what the repository says of itself: radget has not checked its quality, its licence or whether its patients are also in another dataset. `fetch` has the command that downloads it when one does; otherwise [an entry in the registry](hosted.md) makes it downloadable.

A field a repository does not state is empty. AWS does not say whether a bucket can be read without an account, so `access` is empty there.\
Return format: JSON (command line) or data frame/CSV (Python).

**Positional arguments**\
`repository`\
idc, tcia, aws, huggingface or zenodo.

`words`\
Only collections with all of these words, in any field. Hugging Face and Zenodo hold every kind of data and need at least one.

**Optional arguments**\
`-l` `--limit`\
At most this many rows.

`--config`\
Another registry file.

`-o` `--out`\
Path to a file the result is written to instead of standard out.\
Python: `out="path"`.

**Flags**\
`--unregistered`\
Only what radget does not register.\
Python: `unregistered=True`.

`-csv` `--csv`\
Command line only. Returns results in CSV format.\
Python: use `json=True` to return a list of dicts instead of a DataFrame.

`-q` `--quiet`\
Command line only. No progress information on stderr.\
Python: use `verbose=False`.

### Example

```bash
radget discover tcia kidney
radget discover idc --unregistered --csv -o idc_not_registered.csv
radget discover zenodo hepatocellular MRI --limit 10
```
```python
# Python
import radget

radget.discover("tcia", "kidney")
radget.discover("idc", unregistered=True, out="idc_not_registered.csv")
radget.discover("zenodo", ["hepatocellular", "MRI"], limit=10)
```
&rarr; Returns one row per collection: `repository`, `accession`, `title`, `integration`, `radget_dataset`, `diseases`, `locations`, `modalities`, `patients`, `licence`, `access`, `url`, `fetch`, and what only some repositories give (`description`, `buckets`, `revision`).

# References

If you use `radget discover` in a publication, please cite:

- Book AJ. radget: efficient retrieval of public medical imaging datasets (version 0.4.0). https://github.com/SecondBook5/radget

and the datasets you used (`radget cite <dataset>`).
