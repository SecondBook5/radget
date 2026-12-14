> Python arguments are equivalent to long-option arguments (`--arg`), unless otherwise specified. Flags are True/False arguments in Python. The manual for any radget module can be called from the command line with `-h` / `--help`. Options shared by every module (`-o`, `--csv`, `-q`, `--root`, `--config`, ...) are shown with examples in [Common options](options.md).

# radget pdc

Files of an NCI Proteomic Data Commons study, by data category, through the PDC GraphQL API (`study`, `filesPerStudy`, `paginatedCasesSamplesAliquots`). With `--download`, the named categories (default Protein Assembly, the processed reports) are fetched through signed URLs, requested afresh for each file because they expire, and checked against the PDC's MD5. `cases.csv` maps each case (`case_submitter_id`, the TCIA PatientID for CPTAC) to its samples.\
Return format: JSON (command line) or data frame/CSV (Python).

**Positional argument**\
`study_id`\
A PDC study id, e.g. `PDC000153` (CPTAC LUAD Discovery Study - Proteome).

**Optional arguments**\
`--data-categories`\
With `--download`: comma-separated data categories (default `Protein Assembly`).

`--dataset-id`\
Folder name under the root for `--download` (lower-case letters, digits and `_`). The id of a registered dataset is refused (use [`radget download`](download.md)), and so is a folder that already holds another study.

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
radget pdc PDC000153
radget download cptac_luad --companions --no-images
radget pdc PDC000153 --download --data-categories "Protein Assembly" --dataset-id luad_proteome
```
```python
# Python
import radget

radget.pdc("PDC000153")
radget.download("cptac_luad", companions=True, images=False)
radget.pdc(
    "PDC000153", download=True, data_categories="Protein Assembly", dataset_id="luad_proteome"
)
```
&rarr; Returns one row per data category: `pdc_study_id`, `study_name`, `data_category`, `files`, `bytes`.

# References

If you use `radget pdc` in a publication, please cite:

- Book AJ. radget: efficient retrieval of public medical imaging datasets (version 0.3.1). https://github.com/SecondBook5/radget
- Gillette MA, et al. Proteogenomic Characterization Reveals Therapeutic Vulnerabilities in Lung Adenocarcinoma. Cell. 2020;182(1):200-225.e35. doi:10.1016/j.cell.2020.06.013. PMID: 32649874.

and the datasets you used (`radget cite <dataset>`).
