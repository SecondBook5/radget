> Python arguments are equivalent to long-option arguments (`--arg`), unless otherwise specified. Flags are True/False arguments in Python. The manual for any radget module can be called from the command line with `-h` / `--help`. Options shared by every module (`-o`, `--csv`, `-q`, `--root`, `--config`, ...) are shown with examples in [Common options](options.md).

# radget setup

Install (or with `--check`, only report) what one source needs beyond radget itself, like `gget setup`: `idc` checks idc-index, s5cmd and the installed IDC release; `direct` installs gdown for Google Drive; `synapse` checks that `SYNAPSE_AUTH_TOKEN` is set and `midrc` that `MIDRC_CREDENTIALS` names a file (never printing either); `tcia` says whether IBM's `ascli` is installed, which only [IBM Aspera packages](tcia.md#ibm-aspera-packages) need; the others need nothing extra. Packages are installed into the running Python at the versions pinned in `requirements.txt`.\
Return format: JSON.

**Positional argument**\
`source`\
idc, tcia, synapse, direct, zenodo, midrc, geo, gdc or pdc.

**Optional arguments**\
`-o` `--out`\
Path to a file the result is written to instead of standard out.\
Python: `out="path"`.

**Flags**\
`--check`\
Only report; install nothing.\
Python: `check=True`.

`--reach`\
Also try the source's public endpoint (one small request).\
Python: `reach=True`.

`-q` `--quiet`\
Command line only. No progress information on stderr.\
Python: use `verbose=False`.

### Example

```bash
radget setup direct
radget setup synapse --check --reach
```
```python
# Python
import radget

radget.setup("direct")
radget.setup("synapse", check=True, reach=True)
```
&rarr; Returns `{"source", "packages", "missing_modules", "ready", ...}` (`idc_release`, `s5cmd`, `annotation_tables`, `ascli`, `token_set`, `reachable` where they apply). For `idc`, `annotation_tables` says which of IDC's three annotation tables (`seg_index`, `rtstruct_index`, `contrast_index`) are already cached for [`radget find`](find.md); the first search downloads the missing ones (about 8 MB).

# References

If you use `radget setup` in a publication, please cite:

- Book AJ. radget: efficient retrieval of public medical imaging datasets (version 0.2.0). https://github.com/SecondBook5/radget

and the datasets you used (`radget cite <dataset>`).
