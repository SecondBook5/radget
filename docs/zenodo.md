> Python arguments are equivalent to long-option arguments (`--arg`), unless otherwise specified. Flags are True/False arguments in Python. The manual for any radget module can be called from the command line with `-h` / `--help`. Options shared by every module (`-o`, `--csv`, `-q`, `--root`, `--config`, ...) are shown with examples in [Common options](options.md).

# radget zenodo

One version of a Zenodo record: title, version, whether it is the latest version, DOI, licence, access right, and its files with their sizes and MD5 checksums, from the Zenodo REST API (`GET https://zenodo.org/api/records/<record id>`). Every version of a Zenodo record has a record id of its own (the digits after `zenodo.org/records/`), and that id is the manifest's release, so a manifest names exactly one version. A concept record id (all versions) resolves to the latest version; registered datasets pin the version's own id.

With `--download`, the files (or those named by `--files`) are fetched into `images/files/<uu>/<object_id>/<object_id><suffix>` (object id: uuid5 of the download link; the original name stays in the private manifest) and checked against Zenodo's size and MD5. Only open records are fetched: a restricted or embargoed record is refused with its access conditions. A non-commercial or no-derivatives licence, or none at all, needs `--accept-licence`, which the dataset card records; a registered entry under such terms must say so (`confirm` in the registry), or its manifest build stops. Registered Zenodo datasets (`synthrad2025_train`, `recist_ct`, `rad_chestct`, `totalsegmentator_mri`, `waw_tace`, `chaos`, `bamf_aimi`) carry their groups, licence and citation in the registry and are fetched with `radget manifest` and `radget download`.\
Return format: JSON (command line) or data frame/CSV (Python).

**Positional argument**\
`record_id`\
A Zenodo record id, e.g. `22688334` (TotalSegmentator MRI dataset, version 3.0.0).

**Optional arguments**\
`--files`\
With `--download`: comma-separated file names or glob patterns to fetch, e.g. `'*.zip,README.md'` (default: every file).

`--limit`\
Pilot: only the first N files.

`-w` `--workers`\
Files in parallel (default 8).

`--dataset-id`\
Folder name under the root for `--download` (lower-case letters, digits and `_`). The id of a registered dataset is refused (use [`radget download`](download.md)), and so is a folder that already holds another record.

`--root`\
Cohort root (default: `RADGET_ROOT`, else the registry's).

`-o` `--out`\
Path to a file the result is written to instead of standard out.\
Python: `out="path"`.

**Flags**\
`-d` `--download`\
Fetch into the standard layout instead of only listing: builds a manifest (or reuses the existing one, unless it was built for another selection: it is then rebuilt, and what is already downloaded stays), downloads, and verifies. The dataset folder is `<root>/zenodo_<record id>/` unless `--dataset-id` names another. A rerun with the same `--files` resumes and checks the files again (an ad-hoc download is not in the registry, so `radget verify` does not know it: rerun `radget zenodo <record> --download` with the same `--dataset-id` and `--files` instead). A rerun with other `--files` rebuilds the manifest for them; the files already downloaded stay.

`--accept-licence`\
Confirm terms that need it (non-commercial, no derivatives, no licence stated). On a terminal radget asks instead; in a script or Slurm job the download stops without it.\
Python: `accept_licence=True`.

`-csv` `--csv`\
Command line only. Returns results in CSV format.\
Python: use `json=True` to return a list of dicts instead of a DataFrame.

`-q` `--quiet`\
Command line only. No progress information on stderr.\
Python: use `verbose=False`.

### Examples

```bash
radget zenodo 22688334                                    # TotalSegmentator MRI v3.0.0: one 15.2 GB zip, CC BY 4.0
radget zenodo 17788162 --download --files README.md --dataset-id recist_readme
radget zenodo 15373853 --download --files synthRAD2025_Task1_Train.zip --accept-licence --limit 1 --workers 1   # CC BY-NC 4.0
radget manifest synthrad2025_train && radget download synthrad2025_train --accept-licence
```
```python
# Python
import radget

radget.zenodo("22688334")
radget.zenodo("17788162", download=True, files="README.md", dataset_id="recist_readme")
radget.zenodo(
    "15373853",
    download=True,
    files="synthRAD2025_Task1_Train.zip",
    accept_licence=True,
    limit=1,
    workers=1,
)
radget.download("synthrad2025_train", accept_licence=True)
```
&rarr; Returns one row per file: `record`, `title`, `version`, `latest_version`, `doi`, `concept_doi`, `licence`, `access`, `terms_to_confirm`, `file`, `bytes`, `md5`; with `--download`, the manifest, download and verification results.

### Registered Zenodo datasets

| Dataset (`id`) | Record (version) | Files | Size | Licence |
|---|---|---|---|---|
| SynthRAD2025 training (`synthrad2025_train`) | 15373853 (v2, latest) | `mr_ct` (Task 1, default), `cbct_ct` (Task 2): one zip each | 14.8 GB (both: 26.8 GB) | **CC BY-NC 4.0**, confirmation asked |
| RECIST CT, tumours and lymph nodes (`recist_ct`) | 17788162 (1.1.0, latest) | `readme`, `archive` | 4.7 GB | CC BY 4.0 |
| RAD-ChestCT (`rad_chestct`) | 6406114 (1.0, only) | restricted: not listed | | **by request** (CC BY-NC-ND 4.0 or a Duke licence), confirmation asked |
| TotalSegmentator MRI (`totalsegmentator_mri`) | 22688334 (3.0.0, latest) | `archive`: one zip | 15.2 GB | CC BY 4.0 (versions 1 and 2: CC BY-NC-SA 2.0) |
| WAW-TACE, hepatocellular carcinoma (`waw_tace`) | 12741586 (no version label, latest) | `ct` (four zips), `tumor_masks`, `organ_masks`, `tables` (clinical data, CT metadata, radiomics, definitions) | 48.2 GB | CC BY 4.0 |
| CHAOS, healthy abdominal organs (`chaos`) | 3431873 (v1.03, latest) | `train` (images and ground-truth masks), `test` (images only): one zip each | 2.0 GB | **CC BY-NC-SA 4.0**, confirmation asked |
| BAMF-AIMI segmentations of IDC collections (`bamf_aimi`) | 13244892 (v2.0.2, latest) | one zip per segmentation task (`brain_mr`, `breast_mr`, `lung_ct`, `prostate_mr` and seven more), each with AI segmentations, reviewer-corrected ones and `qa-results.csv` | 0.7 GB | CC BY 4.0 |

RAD-ChestCT's files are restricted: `radget manifest rad_chestct` stops with the access instructions, and radget does not fetch it. SynthRAD2025's training record cites its main record (doi:10.5281/zenodo.14918089), which states that Task 1 (MRI-to-CT, `synthRAD2025_Task1_Train.zip`) and Task 2 (CBCT-to-CT, `synthRAD2025_Task2_Train.zip`) each hold head and neck, thorax and abdomen cases, with ct.mha, mr.mha or cbct.mha and a dilated patient-outline mask per patient; thorax cases of Task 1 come from two centres. Only Task 1 is fetched by default (`radget manifest synthrad2025_train --groups all` adds Task 2). Centre D's training cases are not in this record: the challenge site distributes them under a limited, challenge-only licence. WAW-TACE's record describes multiphase abdominal CT of 233 patients with hepatocellular carcinoma treated with transarterial chemoembolization, 377 hand-crafted liver tumour masks, automated organ segmentations, radiomics features and clinical data; it names neither the image format inside the zips nor the CT phases, so read the paper and `ct_hcc_metadata_v2.csv` first. Its manifest has five shards, so that each of the four CT zips downloads in a Slurm task of its own. CHAOS's record describes abdominal CT (20 training and 20 testing cases) and MRI with T1-DUAL and T2-SPIR sequences (20 training and 20 testing cases) of different patients, as DICOM; the training cases have ground-truth masks (liver in CT; liver, both kidneys and spleen in MRI), and the testing cases have none, since the organisers keep that ground truth for the challenge. BAMF-AIMI's record holds, for each task, the AI segmentations of IDC collections, the corrections of the roughly 10 % that reviewers checked (DICOM SEG) and `qa-results.csv`, which links each scan's study and series UIDs to both files and gives the reviewers' Likert ratings and comments; IDC carries the segmentations themselves as the analysis result `bamf_aimi_annotations` (the `ai` group of each collection they annotate, all of them registered) but not the ratings. The RECIST CT record's README describes its zip: CT series and lesion masks as NIfTI, thorax and abdomen, train and test, with patient, series and RECIST tables. Each registered record also cites its data paper (`radget cite <dataset>`). A copy you already have of a registered record's file (fetched on another machine, say) is placed with [`radget import`](import.md) after `radget manifest`, checked against Zenodo's size and MD5, and the download then skips it.

# References

If you use `radget zenodo` in a publication, please cite:

- Book AJ. radget: efficient retrieval of public medical imaging datasets (version 0.3.0). https://github.com/SecondBook5/radget

and the datasets you used (`radget cite <dataset>`).
