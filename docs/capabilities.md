> Python arguments are equivalent to long-option arguments (`--arg`), unless otherwise specified. Flags are True/False arguments in Python. The manual for any radget module can be called from the command line with `-h` / `--help`. Options shared by every module (`-o`, `--csv`, `-q`, `--root`, `--config`, ...) are shown with examples in [Common options](options.md).

# radget capabilities

What radget supports for each registered dataset, as a table for programs: one row per dataset, computed from the registry and the source modules, so it cannot claim more than they do. The [coverage page](coverage.md) is the same for reading.\
Return format: JSON (command line) or data frame/CSV (Python).

**Positional argument**\
`datasets`\
Registered dataset ids (default: all).

**Optional arguments**\
`--config`\
Another registry file.

`-o` `--out`\
Path to a file the result is written to instead of standard out.\
Python: `out="path"`.

**Flags**\
`-csv` `--csv`\
Command line only. Returns results in CSV format.\
Python: use `json=True` to return a list of dicts instead of a DataFrame.

`-q` `--quiet`\
Command line only. No progress information on stderr.\
Python: use `verbose=False`.

### Example

```bash
radget capabilities kits23 picai
radget capabilities --csv -o capabilities.csv
```
```python
# Python
import radget

radget.capabilities(["kits23", "picai"])
```
&rarr; Returns one row per dataset:

| Column | What it says |
|---|---|
| `access`, `automatic_download` | `open`, `terms` (a licence to confirm) or `request` (only its owner gives it out, so radget does not download it) |
| `source`, `hosts`, `checked_against` | where the files come from, and what a download is compared with: a published checksum, or only the size and the sha256 recorded at download |
| `groups`, `default_groups` | what can be chosen with `--groups`, and what is fetched without it |
| `diseases`, `body_regions`, `modalities`, `phases`, `counts` | what it holds; every count names its unit |
| `annotations` | each kind, its structures, and whether people or software made it |
| `clinical_files`, `clinical_categories`, `endpoints` | the clinical tables, what they are about, and the documented outcomes with the moment time is counted from |
| `molecular`, `pathology` | molecular companions, and whether it has slides |
| `overlaps`, `cautions`, `not_fetched` | shared patients, what to know before an analysis, and what a download leaves out |
| `checked`, `downloads_checked`, `only_listed` | the last recorded [`radget check`](check.md): its day, the groups whose smallest file was downloaded and matched, and those only listed because their smallest file is too large |

# References

If you use `radget capabilities` in a publication, please cite:

- Book AJ. radget: efficient retrieval of public medical imaging datasets (version 0.4.0). https://github.com/SecondBook5/radget

and the datasets you used (`radget cite <dataset>`).
