> Python arguments are equivalent to long-option arguments (`--arg`), unless otherwise specified. Flags are True/False arguments in Python. The manual for any radget module can be called from the command line with `-h` / `--help`. Options shared by every module (`-o`, `--csv`, `-q`, `--root`, `--config`, ...) are shown with examples in [Common options](options.md).

# radget unpack

Extract one of a dataset's ZIP archives into a new, empty folder. Downloads and imports stay as delivered; extraction is a separate step, only on request, into a folder outside the dataset's (which holds downloads only) and outside its clinical folder, which `radget clinical` writes ([clinical](clinical.md)). The archive is a single-file object of the dataset (a pinned archive, a Zenodo file, or a manual import), and its checksum is checked first; an archive that does not check out is not opened.

Before anything is written, every member is checked: an absolute path, a `..` component, a backslash, a symbolic link, a duplicate name (also once `./` and `//` are normalised, and on Windows and macOS two names that differ only in case), a name that is both a file and a folder, an encrypted member, or a compression method Python cannot read (such as Deflate64, which Windows uses for large archives) refuses the whole archive ("zip slip" is impossible, and nothing is half-extracted). On Windows, so does a name that cannot be stored there as written: one with `<`, `>`, `:`, `"`, `|`, `?`, `*`, a control character or a last dot or space in a part of it, or a device name such as `NUL` or `COM1`, with or without a suffix. The members are extracted into `<dest>.unpacking`, each read back against its CRC, and the folder is renamed to `<dest>` only when all of them check out; on any failure, that incomplete folder is removed. Nothing extracted is made executable or run. Inner names can carry identifiers, so messages never name a member (they count them: "member 3 of 180"), and the member listing (names, sizes, CRCs), with the archive's object id and checksum, goes only to `<dest>/UNPACKED.json`, mode 600; the result reports counts only.

Without `--file-name`, the archive is the dataset's only one, or the only one downloaded or imported so far. An archive that is listed but not placed yet is reported with the command that places it (`radget download`, or `radget import` for a file you download yourself); one that does not match its checksum is not opened (see [verify](verify.md), "A damaged object").\
Return format: JSON.

**Positional arguments**\
`dataset`\
A registered dataset id.

`dest`\
A new folder, or an empty one, outside the dataset's folders and its clinical folder.

**Optional arguments**\
`--file-name`\
Which archive, by its published name or its object id, when the dataset holds several (e.g. `synthRAD2025_Task1_Train.zip`). The error lists them: by object id where published names can carry identifiers (Synapse, MIDRC, GDC, PDC and GEO files).

`--release`\
The images manifest that lists the archive. Default: the registry's (a Zenodo record version, an archive's sha256), else the most recently built.

`--root`\
Cohort root. Default: `RADGET_ROOT`, else `[defaults] root` in the registry.

`--data-root`\
Images folder instead of the layout's: the folder the archive was downloaded into, when the download used one (`IDC_DATA` of the Slurm wrappers).

`--manifest-root`\
Manifests folder instead of the layout's (`IDC_MANIFEST_ROOT` of the Slurm wrappers).

`--config`\
Another registry file.

`-o` `--out`\
Path to a file the result is written to instead of standard out.\
Python: `out="path"`.

**Flags**\
`-q` `--quiet`\
Command line only. No progress information on stderr.\
Python: use `verbose=False`.

### Examples

```bash
radget unpack ct_lymph_nodes ~/work/ct_nih_annotations                # the imported CT_NIH_Annotations.zip
radget unpack synthrad2025_train ~/work/synthrad_task1 --file-name synthRAD2025_Task1_Train.zip
radget unpack synthrad2025_train ~/work/synthrad_task1 --release 15373853 --data-root /staging/synthrad/images --manifest-root /staging/synthrad/manifests
```

On a cluster, run it as a short job with the folders the download used (`IDC_DATA`, `IDC_MANIFEST_ROOT` if you set them), from the checkout:

```bash
REPO="$PWD"; source config.sh      # RADGET runs this checkout's radget with the env's Python
srun -p cpushort --time=04:00:00 --mem=8G "${RADGET[@]}" unpack synthrad2025_train <work folder>/synthrad_task1 \
  ${IDC_DATA:+--data-root "$IDC_DATA"} ${IDC_MANIFEST_ROOT:+--manifest-root "$IDC_MANIFEST_ROOT"}
```
```python
# Python
import radget

radget.unpack("ct_lymph_nodes", "~/work/ct_nih_annotations")
radget.unpack(
    "synthrad2025_train", "~/work/synthrad_task1", file_name="synthRAD2025_Task1_Train.zip"
)
```
&rarr; Returns `dataset`, `object_id`, `file_name` (only where published names cannot carry identifiers), `members`, `files`, `folders`, `bytes`, `skipped` (members left out of the extraction: always 0 here, as `radget unpack` writes every member), `dest` and `listing` (the path of `UNPACKED.json`).

# References

If you use `radget unpack` in a publication, please cite:

- Book AJ. radget: efficient retrieval of public medical imaging datasets (version 0.3.1). https://github.com/SecondBook5/radget

and the datasets you used (`radget cite <dataset>`).
