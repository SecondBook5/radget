> Python arguments are equivalent to long-option arguments (`--arg`), unless otherwise specified. Flags are True/False arguments in Python. The manual for any radget module can be called from the command line with `-h` / `--help`. Options shared by every module (`-o`, `--csv`, `-q`, `--root`, `--config`, ...) are shown with examples in [Common options](options.md).

# radget check

Try a dataset without downloading it: build its manifest from the live source, download the smallest file of each group, and compare it with the published checksum. In a minute or two it shows what a full download would meet, such as a repository that moved, a bucket that closed or a file that changed.

The files go to a temporary folder that is removed afterwards. A dataset that only its owner gives out is refused, as radget downloads nothing of it.\
Return format: JSON (command line) or data frame/CSV (Python). Exit status 1 if a group failed. One that `--max-mb` skipped does not change it: its row says `not tried`.

**Positional argument**\
`datasets`\
Registered dataset ids.

**Optional arguments**\
`--max-mb`\
Skip a group whose smallest file is larger than this many MB (default 100). It is still listed, with the result `not tried`.\
Python: `max_mb=100`.

`--root`\
Keep the files under this folder instead of a temporary one. A folder that already holds a manifest of the dataset is refused, because the check builds its own.

`--config`\
Another registry file.

`-o` `--out`\
Path to a file the result is written to instead of standard out.\
Python: `out="path"`.

**Flags**\
`--companions`\
Also try each companion source: clinical and molecular files.\
Python: `companions=True`.

`--accept-licence`\
Confirm restrictive or unclear terms.\
Python: `accept_licence=True`.

`-csv` `--csv`\
Command line only. Returns results in CSV format.\
Python: use `json=True` to return a list of dicts instead of a DataFrame.

`-q` `--quiet`\
Command line only. No progress information on stderr.\
Python: use `verbose=False`.

### Example

```bash
radget check c4kc_kits
radget check cptac_ccrcc --companions --max-mb 60
radget check kits23 knight --accept-licence --csv -o checked.csv
```
```python
# Python
import radget

radget.check("c4kc_kits")
radget.check(["kits23", "knight"], accept_licence=True)
```
&rarr; Returns one row per dataset and group: `dataset`, `group`, `objects` and `MB` (what the manifest lists), `tried_MB` (the size of the file downloaded), `result` (`ok`, `not tried` or `failed`), `note` and `date`.

A maintainer records a run in `src/radget/data/evidence.csv`, which has the same columns; [`radget capabilities`](capabilities.md) and the [coverage page](coverage.md) show it.

# References

If you use `radget check` in a publication, please cite:

- Book AJ. radget: efficient retrieval of public medical imaging datasets (version 0.4.0). https://github.com/SecondBook5/radget

and the datasets you used (`radget cite <dataset>`).
