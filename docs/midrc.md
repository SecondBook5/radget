> Python arguments are equivalent to long-option arguments (`--arg`), unless otherwise specified. Flags are True/False arguments in Python. The manual for any radget module can be called from the command line with `-h` / `--help`. Options shared by every module (`-o`, `--csv`, `-q`, `--root`, `--config`, ...) are shown with examples in [Common options](options.md).

# radget midrc

Data files of the [MIDRC data commons](https://data.midrc.org) (the Medical Imaging and Data Resource Center, a Gen3 commons), chosen by object id. A selection is a CSV with a column `object_id` that lists MIDRC `data_file` object ids (`dg.MD1R/<uuid>`, one series zip each; other columns are ignored), for example ids exported from the MIDRC data explorer. radget lists each object's modality, series description, slice thickness, size, project and licence from MIDRC's index (`POST https://data.midrc.org/guppy/graphql`), and never its file name, case ids or DICOM UIDs: MIDRC's file names hold patient, study and series ids, so they stay in the private manifest shard.

MIDRC needs an API key, even for its open data. Download a credentials file from data.midrc.org (your profile, "Create API key") and set `MIDRC_CREDENTIALS` to its path. radget reads the path from the environment only, requests a short-lived access token for each run (and again when MIDRC answers 401), and never writes, logs or prints the key or a token.

With `--download`, the objects are fetched into `images/<modality>/<uu>/<uuid>/<uuid>.zip` (`<uuid>`: the part of the object id after `dg.MD1R/`; the full object id stays in the manifest) through a fresh signed URL per attempt, from MIDRC's storage host only (`open-data-midrc.s3.amazonaws.com`), and checked against MIDRC's size and MD5; a transfer cut off midway resumes where it stopped. Archives stay packed (`radget unpack` extracts one on request). Only objects of MIDRC's open programs (`Open`, `TCIA`) are fetched: object ids that the index does not know, or that lie outside those programs, are refused and named. MIDRC has no numbered releases, so the manifest is named by the UTC date of its build; its `summary.json` records that, the sha256 of the selection file, the sha256 of its sorted object ids and the number of objects.

Every download needs `--accept-licence`: by registering on data.midrc.org you accepted MIDRC's data use agreement, and radget asks you to confirm it each time and records the confirmation on the dataset card. The terms radget shows are quoted from the agreement for non-commercial research use, as published on [midrc.org/midrc-data-use-agreement](https://www.midrc.org/midrc-data-use-agreement) (read on 2026-12-07): a "limited, personal, worldwide, non-exclusive, non-transferable, royalty-free license to view and use the MIDRC Data solely for your personal, Non-Commercial Research Purposes"; "You may not distribute, publish, or reproduce a copy of any portion or all of the MIDRC Data to others without specific prior written permission from the University."; "You will not make any attempt to re-identify any individual from the MIDRC Data."; and "You will acknowledge your use of MIDRC Data in all oral or written presentations, disclosures, or publications arising from your use of the MIDRC Data". MIDRC also publishes an agreement that permits commercial use; the one you accepted when registering is the one that applies. Where MIDRC's index states a licence for an object (CC BY 4.0 or CC BY-NC 4.0 for some projects), the manifest records it per object.\
Return format: JSON (command line) or data frame/CSV (Python).

**Positional argument**\
`selection`\
A CSV file with a column `object_id` of MIDRC object ids, e.g. `selection.csv`.

**Optional arguments**\
`--limit`\
Pilot: only the first N files.

`-w` `--workers`\
Files in parallel (default 8).

`--dataset-id`\
Folder name under the root for `--download` (lower-case letters, digits and `_`). The id of a registered dataset is refused (use [`radget download`](download.md)). Default: `midrc_<first 12 hex of the sha256 of the sorted object ids>`, so the same selection lands in the same folder whatever the order of its rows.

`--root`\
Cohort root (default: `RADGET_ROOT`, else the registry's).

`-o` `--out`\
Path to a file the result is written to instead of standard out.\
Python: `out="path"`.

**Flags**\
`-d` `--download`\
Fetch into the standard layout instead of only listing: builds a manifest (or reuses today's for the same selection), downloads, and verifies. An ad-hoc download is not in the registry, so `radget verify` does not know it: rerun `radget midrc <selection> --download` (with the same `--dataset-id`, if you gave one) to resume and check it again. Another selection under the same `--dataset-id` rebuilds the manifest; the files already downloaded stay.

`--accept-licence`\
Confirm MIDRC's data use agreement (required for every download). On a terminal radget asks instead; in a script or Slurm job the download stops without it.\
Python: `accept_licence=True`.

`-csv` `--csv`\
Command line only. Returns results in CSV format.\
Python: use `json=True` to return a list of dicts instead of a DataFrame.

`-q` `--quiet`\
Command line only. No progress information on stderr.\
Python: use `verbose=False`.

### Examples

```bash
export MIDRC_CREDENTIALS=~/.gen3/midrc_credentials.json    # the path only; radget never prints the key
radget midrc selection.csv --csv                           # what the selection holds: modality, size, project, licence
radget midrc selection.csv --download --accept-licence --limit 2 -w 1   # a pilot of two series zips
radget midrc selection.csv --download --accept-licence --dataset-id covid_ct --root ~/cohorts
```
```python
# Python
import radget

radget.midrc("selection.csv")
radget.midrc("selection.csv", download=True, accept_licence=True, limit=2, workers=1)
radget.midrc(
    "selection.csv", download=True, accept_licence=True, dataset_id="covid_ct", root="~/cohorts"
)
```
&rarr; Returns one row per object: `object_id`, `modality`, `series_description`, `slice_thickness`, `file_size`, `md5` (whether MIDRC gives one), `project_id`, `licence`; with `--download`, the manifest, download and verification results.

### Citing MIDRC

The dataset card's citation is MIDRC's own statement for data downloaded from its commons, quoted from [midrc.org/midrc-acknowledgements](https://www.midrc.org/midrc-acknowledgements) (read on 2026-12-07): "The imaging and associated clinical data downloaded from MIDRC (The Medical Imaging and Data Resource Center) and used for research in this [publication/press release] was made possible by the National Institute of Biomedical Imaging and Bioengineering (NIBIB) of the National Institutes of Health under contract 75N92020D00021 and through The Advanced Research Projects Agency for Health (ARPA-H)." MIDRC names no overview paper to cite for its data commons; cite https://data.midrc.org, and the papers of the collections you use.

MIDRC-RICORD 1a and 1b, also in MIDRC as the projects `TCIA-RICORD_1a` and `TCIA-RICORD_1b`, are registered datasets fetched from IDC (`radget download midrc_ricord_1a`), with their licence and citation in the registry.

# References

If you use `radget midrc` in a publication, please cite:

- Book AJ. radget: efficient retrieval of public medical imaging datasets (version 0.3.0). https://github.com/SecondBook5/radget

and acknowledge MIDRC as above.
