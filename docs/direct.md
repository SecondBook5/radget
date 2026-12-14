> Python arguments are equivalent to long-option arguments (`--arg`), unless otherwise specified. Flags are True/False arguments in Python. The manual for any radget module can be called from the command line with `-h` / `--help`. Options shared by every module (`-o`, `--csv`, `-q`, `--root`, `--config`, ...) are shown with examples in [Common options](options.md).

# radget direct

One file from a web server or Google Drive (`gdrive:<file id>`), pinned by sha256 and size. Without `--download`, it reports the size (HEAD request). With `--download`, the file is stored as given in `images/archive/<uu>/<object_id>/<file name>` (archives are not unpacked: inner names are the publisher's) and refused if its sha256 or size differs from the pin. Google Drive needs gdown (`radget setup direct`). Registered direct datasets (Coltea) carry their pin in the registry.\
Return format: JSON (command line) or data frame/CSV (Python).

**Positional argument**\
`url`\
An https (or file) URL, or `gdrive:<file id>`.

**Optional arguments**\
`--sha256`\
With `--download`: the expected sha256.

`--size`\
With `--download`: the expected size in bytes.

`--file-name`\
With `--download`: the name to store it under: a plain file name, without a folder or a leading dot.

`--dataset-id`\
Folder name under the root for `--download` (lower-case letters, digits and `_`). The id of a registered dataset is refused (use [`radget download`](download.md)).

`--root`\
Cohort root (default: `RADGET_ROOT`, else the registry's).

`-o` `--out`\
Path to a file the result is written to instead of standard out.\
Python: `out="path"`.

**Flags**\
`-d` `--download`\
Fetch into the standard layout instead of only listing: builds a manifest (or reuses an existing one), downloads, and verifies. The dataset folder is `<root>/<source>_<accession>/` unless `--dataset-id` names another.

`-csv` `--csv`\
Command line only. Returns results in CSV format.\
Python: use `json=True` to return a list of dicts instead of a DataFrame.

`-q` `--quiet`\
Command line only. No progress information on stderr.\
Python: use `verbose=False`.

### Examples

```bash
radget manifest coltea && radget download coltea && radget verify coltea --deep
radget direct https://example.org/data.zip --download --sha256 <hex> --size 1234 --file-name data.zip
radget direct gdrive:<file id> --download --sha256 <hex> --size 1234 --file-name data.zip --dataset-id my_archive
```
```python
# Python
import radget

radget.download("coltea")
radget.direct(
    "https://example.org/data.zip", download=True, sha256="<hex>", size=1234, file_name="data.zip"
)
radget.direct(
    "gdrive:<file id>",
    download=True,
    sha256="<hex>",
    size=1234,
    file_name="data.zip",
    dataset_id="my_archive",
)
```
&rarr; Returns `url`, `bytes`; with `--download`, the manifest, download and verification results.

# References

If you use `radget direct` in a publication, please cite:

- Book AJ. radget: efficient retrieval of public medical imaging datasets (version 0.3.0). https://github.com/SecondBook5/radget
- Coltea: Ristea N-C, et al. CyTran: A cycle-consistent transformer with multi-level consistency for non-contrast to contrast CT translation. Neurocomputing. 2023;538:126211. doi:10.1016/j.neucom.2023.03.072.

and the datasets you used (`radget cite <dataset>`).
