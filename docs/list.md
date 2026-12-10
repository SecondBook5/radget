> Python arguments are equivalent to long-option arguments (`--arg`), unless otherwise specified. Flags are True/False arguments in Python. The manual for any radget module can be called from the command line with `-h` / `--help`. Options shared by every module (`-o`, `--csv`, `-q`, `--root`, `--config`, ...) are shown with examples in [Common options](options.md).

# radget list

The registered datasets, one row each.\
Return format: JSON (command line) or data frame/CSV (Python).

**Optional arguments**\
`-s` `--source`\
Only datasets of this source (idc, tcia, synapse, direct, zenodo, tcia_aspera).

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
radget list --source idc --csv
```
```python
# Python
import radget

radget.list(source="idc")
```
&rarr; Returns `dataset_id`, `title`, `source`, `accession`, `release`, `download`, `licence`, `companions`, `layout`.

# References

If you use `radget list` in a publication, please cite:

- Book AJ. radget: efficient retrieval of public medical imaging datasets (version 0.2.0). https://github.com/SecondBook5/radget

and the datasets you used (`radget cite <dataset>`).
