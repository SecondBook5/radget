> Python arguments are equivalent to long-option arguments (`--arg`), unless otherwise specified. Flags are True/False arguments in Python. The manual for any radget module can be called from the command line with `-h` / `--help`. Options shared by every module (`-o`, `--csv`, `-q`, `--root`, `--config`, ...) are shown with examples in [Common options](options.md).

# radget migrate

Move a dataset from an older layout into the standard layout: NLST from its legacy folders (at a site whose site file declares them, see [NLST](nlst.md)), or an IDC collection from the folders radget's predecessor used (`<root>/source_dicom/<id>`, `<root>/manifests/idc/<id>/idc_<release>`, `<root>/logs/idc/<id>`; see [layout](layout.md)). Without `--execute` it only shows the plan. With `--execute` it checks every pair first (no target may exist, and each folder must stay on its file system), verifies the download (refusing to move anything if that fails), renames the folders (never copying and deleting, so every series folder stays byte-identical and the manifest's sha256s stay valid; no rename replaces what is at its target by then, and if one fails, the earlier ones are undone), verifies again at the new place, and writes `migration_<UTC>.json` next to the manifest. For NLST, then set `layout = "standard"` for the dataset in the registry: a decision recorded by hand, never automatic. For a collection, `radget manifest <id> --force` then adds any group the registry now fetches by default (such as the TCGA and CPTAC slides); downloaded series are skipped. NLST's TCIA extras (`inputs/tcia/`) are not part of the move.\
Return format: JSON. Exit status 1 if the verification after the move did not pass (the folders stay where they were moved).

**Positional argument**\
`dataset`\
The dataset (default `nlst`).

**Optional arguments**\
`-w` `--workers`\
Folders checked in parallel (default 16).

`--root`\
Cohort root of the standard layout.

`--config`\
Another registry file.

`-o` `--out`\
Path to a file the result is written to instead of standard out.\
Python: `out="path"`.

**Flags**\
`--execute`\
Carry out the move.\
Python: `execute=True`.

`--deep`\
Deep verification before the move.\
Python: `deep=True`.

`-q` `--quiet`\
Command line only. No progress information on stderr.\
Python: use `verbose=False`.

### Examples

```bash
radget migrate nlst                 # the plan
radget migrate nlst --execute --deep # the move, as a Slurm job
radget migrate nlst --execute --workers 32   # 32 folders checked at a time
radget migrate tcga_luad                     # a collection still in nlst_download's folders: the plan
```
```python
# Python
import radget

radget.migrate("nlst")
radget.migrate("nlst", execute=True, deep=True)
radget.migrate("nlst", execute=True, workers=32)
radget.migrate("tcga_luad")
```
&rarr; Returns `{"dataset", "from_layout", "execute", "moves": [{"from", "to", "exists"}], ...}`; after a move also `moved_utc`, `verified_before`, `verified_after`, `passed` (the verification after the move), `next_step`.

# References

If you use `radget migrate` in a publication, please cite:

- Book AJ. radget: efficient retrieval of public medical imaging datasets (version 0.1.0). https://github.com/SecondBook5/radget

and the datasets you used (`radget cite <dataset>`).
