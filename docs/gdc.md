> Python arguments are equivalent to long-option arguments (`--arg`), unless otherwise specified. Flags are True/False arguments in Python. The manual for any radget module can be called from the command line with `-h` / `--help`. Options shared by every module (`-o`, `--csv`, `-q`, `--root`, `--config`, ...) are shown with examples in [Common options](options.md).

# radget gdc

Open-access files of an NCI Genomic Data Commons project, by data type, through the GDC API (`/files`, `/data`, `/status`). Only files with access `open` are listed or fetched: controlled-access data needs dbGaP authorisation and is out of scope, so radget counts it and leaves it out. Files are stored as `<file_id><suffix>` (some GDC names carry case barcodes) and checked against the GDC's MD5. `cases.csv` maps each case's submitter id (the TCIA PatientID for TCGA and CPTAC) to its samples.\
Return format: JSON (command line) or data frame/CSV (Python).

**Positional argument**\
`project_id`\
A GDC project, e.g. `TCGA-LUAD` or `CPTAC-3`.

**Optional arguments**\
`--data-types`\
With `--download`: comma-separated GDC data types, e.g. `Masked Somatic Mutation,Gene Expression Quantification`.

`--dataset-id`\
Folder name under the root for `--download` (lower-case letters, digits and `_`). The id of a registered dataset is refused (use [`radget download`](download.md)), and so is a folder that already holds another project.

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
radget gdc TCGA-LUAD
radget gdc TCGA-LUAD --download --data-types "Clinical Supplement"
radget gdc TCGA-LUSC --download --data-types "Masked Somatic Mutation" --dataset-id lusc_mutations
```
```python
# Python
import radget

radget.gdc("TCGA-LUAD")
radget.gdc("TCGA-LUAD", download=True, data_types="Clinical Supplement")
radget.gdc(
    "TCGA-LUSC", download=True, data_types="Masked Somatic Mutation", dataset_id="lusc_mutations"
)
```
&rarr; Returns one row per data type: `project_id`, `data_type`, `files`, `access`.

# References

If you use `radget gdc` in a publication, please cite:

- Book AJ. radget: efficient retrieval of public medical imaging datasets (version 0.3.0). https://github.com/SecondBook5/radget
- Grossman RL, et al. Toward a Shared Vision for Cancer Genomic Data. N Engl J Med. 2016;375(12):1109-12. doi:10.1056/NEJMp1607591. PMID: 27653561.

and the datasets you used (`radget cite <dataset>`).
