> Python arguments are equivalent to long-option arguments (`--arg`), unless otherwise specified. Flags are True/False arguments in Python. The manual for any radget module can be called from the command line with `-h` / `--help`. Options shared by every module (`-o`, `--csv`, `-q`, `--root`, `--config`, ...) are shown with examples in [Common options](options.md).

# radget import

Copy a file you already have into a dataset, checked by its checksum. Three kinds of file come in this way:

- **A manual companion's file.** Some files are published where radget should not fetch them unattended, such as a personal Google Drive share. The registry names such a file as a **manual companion** of a dataset: where it comes from (`origin`), its published name, its licence and citation, and, once known, its sha256 and size. You download it, and `radget import` copies it in.
- **A file of the dataset's download that you already have**, such as a Zenodo zip fetched on a laptop and copied to the cluster. When its size and checksum equal those of a file in the dataset's built images manifest (Zenodo's MD5, a pinned sha256), it is placed as that file: `radget download` then skips it, and `radget verify` checks it like any other. A copy of the right size but another checksum is refused (it is not the published file); build the manifest first (`radget manifest <dataset>`).
- **The folder of a dataset that only its owner gives out** (`ucsf_rmac`, `ucsf_prostatemr`, `lund_probe`): every file is sorted into the dataset's groups, copied, hashed and listed in a manifest. [How that works](authorized.md).

```
<root>/<dataset>/companions/manual/<accession>/files/<uu>/<object_id>/<object_id><suffix>
<root>/<dataset>/manifests/manual/<accession>-sha256-<first 12 hex>/   manifest, ledger, verification
<root>/<dataset>/images/<group>/<uu>/<object_id>/<object_id><suffix>     a file of the download
```

The file is hashed first. A manual companion's file is refused if its sha256 differs from `--expect-sha256` or from the registry's pin, and a file published as a `.zip` is refused unless it is a ZIP archive (a share may serve a web page instead of a large file): nothing is written. It is then copied (never moved, unpacked or run) into a `.partial` folder, checked again, renamed into place and made read-only, with a ledger line and a deep check, exactly as for a download. The manifest's `summary.json` records the acquisition (`manual`), the origin, and whether the sha256 was expected or pinned; it holds no local paths. A companion holds one file: importing the same file again changes nothing, and a different file is refused (the message says how to replace the one held). Terms that need confirmation (a restrictive or unstated licence) need `--accept-licence`, which the dataset card records. `radget verify <dataset>` checks every imported file like any companion, and [`radget unpack`](unpack.md) extracts it, separately and on request.

Before you pin a new manual companion's sha256 and size in the registry, compare the file's size with the one the share shows: a web page saved under the file's name is small and is not the file.\
Return format: JSON.

**Positional arguments**\
`dataset`\
A registered dataset id: one with a manual companion (e.g. `ct_lymph_nodes`), or one whose images manifest lists the file (e.g. `synthrad2025_train`).

`file`\
The local file, or for a dataset that only its owner gives out, the folder you received.

**Optional arguments**\
`--companion`\
Put the file in this manual companion (its accession), e.g. `CT_NIH_Annotations`; needed when the dataset has more than one. Without it, a file of the download's size is matched against the images manifest first.

`--expect-sha256`\
Refuse the file unless its sha256 is this (for example the value a colleague or the publisher gives).

`--release`\
The images manifest to match the file against. Default: the registry's (a Zenodo record version, an archive's sha256), else the most recently built.

`--root`\
Cohort root. Default: `RADGET_ROOT`, else `[defaults] root` in the registry.

`--data-root`\
Images folder for this run instead of the layout's (the folder the download uses, such as `IDC_DATA` of the Slurm wrappers).

`--manifest-root`\
Manifests folder for this run instead of the layout's.

`--config`\
Another registry file.

`-o` `--out`\
Path to a file the result is written to instead of standard out.\
Python: `out="path"`.

**Flags**\
`--accept-licence`\
Confirm the dataset's or companion's terms (restrictive or no licence stated). On a terminal radget asks instead.\
Python: `accept_licence=True`.

`-q` `--quiet`\
Command line only. No progress information on stderr.\
Python: use `verbose=False`.

### The refined CT Lymph Nodes annotations

`ct_lymph_nodes` has one manual companion, `CT_NIH_Annotations`: refined masks of every lymph node, each with its IASLC station(s), for the 89 mediastinal patients of CT Lymph Nodes, made by Bouget et al. (SINTEF) and published as `CT_NIH_Annotations.zip` on Google Drive (file `1iVCnZc1GHwtx9scyAXdANqz2HdQArTHn`, linked from the authors' GitHub repositories). No licence is stated for the file, so the import asks for a confirmation; ask the authors before redistributing it. The registry pins the owner's copy (1,555,532 bytes, sha256 `ab08c58627ee74e472d7075b400dc7bcc9bff3103960b33ffaae1f51de637d1c`), so any other file, such as the HTML page Google Drive serves instead of some files, is refused. It holds one NIfTI lymph node label map per patient (`NIH/PatN/patN_labels_LymphNodes.nii.gz`, for 89 of Pat1 to Pat90: Pat43 is absent) and the station table `NIH/stations_nih.csv`. Which TCIA PatientID each PatN is, and the masks' geometry against the CT, are not yet checked: check them before use.

### Examples

```bash
radget import ct_lymph_nodes ~/Downloads/CT_NIH_Annotations.zip --accept-licence
radget import ct_lymph_nodes CT_NIH_Annotations.zip --companion CT_NIH_Annotations --expect-sha256 <hex> --accept-licence
radget verify ct_lymph_nodes --no-images --deep
radget manifest synthrad2025_train                      # one Zenodo API request: the file's size and MD5
radget import synthrad2025_train ~/incoming/synthRAD2025_Task1_Train.zip --accept-licence --release 15373853
```
```python
# Python (import is a Python keyword: the function is radget.import_)
import radget

radget.import_("ct_lymph_nodes", "~/Downloads/CT_NIH_Annotations.zip", accept_licence=True)
radget.import_(
    "ct_lymph_nodes",
    "CT_NIH_Annotations.zip",
    companion="CT_NIH_Annotations",
    expect_sha256="<hex>",
    accept_licence=True,
)
radget.manifest("synthrad2025_train")
radget.import_("synthrad2025_train", "~/incoming/synthRAD2025_Task1_Train.zip", accept_licence=True)
```
&rarr; A manual companion's file returns `dataset`, `companion`, `origin`, `licence`, `sha256`, `bytes`, `zip_members` (for a ZIP archive), `manifest_dir`, `import` (`ok`, `skipped`, `failed`, ...) and `verify` (`passed`, `check`, `complete`, `objects_expected`). A file of the download returns `dataset`, `object_id`, `file_name` (only where published names cannot carry identifiers), `group`, `release`, `sha256`, `md5`, `bytes`, `manifest_dir`, `import` and `verify` (`passed`, `check`, `status`, `note`). Exit status 1 if the copy or its check failed.

# References

If you use `radget import` in a publication, please cite:

- Book AJ. radget: efficient retrieval of public medical imaging datasets (version 0.3.1). https://github.com/SecondBook5/radget
- CT Lymph Nodes refined annotations: Bouget D, Pedersen A, Vanel J, Leira HO, Langø T. Mediastinal lymph nodes segmentation using 3D convolutional neural network ensembles and anatomical priors guiding. Computer Methods in Biomechanics and Biomedical Engineering: Imaging & Visualization. 2023;11(1):44-58. doi:10.1080/21681163.2022.2043778.

and the datasets you used (`radget cite <dataset>`).
