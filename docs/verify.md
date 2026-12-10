> Python arguments are equivalent to long-option arguments (`--arg`), unless otherwise specified. Flags are True/False arguments in Python. The manual for any radget module can be called from the command line with `-h` / `--help`. Options shared by every module (`-o`, `--csv`, `-q`, `--root`, `--config`, ...) are shown with examples in [Common options](options.md).

# radget verify

Check a download against its manifests (images and companions). Always: the shard files match `summary.json`, and every object folder exists (single files: present with the exact size). With `--deep`: series folders hold exactly the expected files and bytes (IDC, TCIA), and single files match their checksum (MD5 from the GDC, the PDC, Synapse or Zenodo; the pinned sha256 for archives; the sha256 recorded at download for GEO, for unpinned TCIA files and for the files of IBM Aspera packages, the pinned sha256 for a registered TCIA page's files, or the one recorded at import for manual files). Writes `incomplete.csv` (ids and statuses only) and `verification_<UTC>.json` in each manifest folder, and the link counts of every companion. The report schema is the same for every source (below).\
Return format: JSON. Exit status 1 if verification did not pass: an object is missing or does not match, or a companion source has no manifest although another has (see below).

**Positional argument**\
`dataset`\
A registered dataset id.

**Optional arguments**\
`-w` `--workers`\
Folders checked in parallel (default 16).

`--root`\
Cohort root of the standard layout. Default: `RADGET_ROOT`, else `[defaults] root` in the registry.

`--data-root`\
Images folder for this run instead of the layout's (NLST's `NLST_DATA` / `IDC_DATA` overrides use it).

`--manifest-root`\
Manifests folder for this run instead of the layout's.

`--config`\
Another registry file. Default: `RADGET_CONFIG`, else the bundled `datasets.toml`.

`--release`\
Manifest release to use. Default: the registry's release (IDC), else the most recently built manifest.

`-o` `--out`\
Path to a file the result is written to instead of standard out.\
Python: `out="path"`.

**Flags**\
`--deep`\
File counts and exact bytes, or checksums.\
Python: `deep=True`.

`--no-companions`\
Only the images.\
Python: `companions=False`.

`--no-images`\
Only the companions (also what happens when the images manifest has not been built).\
Python: `images=False`.

`-q` `--quiet`\
Command line only. No progress information on stderr.\
Python: use `verbose=False`.

### Examples

```bash
IDC_DEEP=1 bash slurm/submit.sh nlst verify     # NLST's ~21M files, as a Slurm job
radget verify nsclc_radiogenomics --deep
radget verify tcga_luad --no-companions --workers 32   # only the images, 32 folders at a time
radget verify tcga_luad --no-images                    # only the companions
```
```python
# Python
import radget

radget.verify("nsclc_radiogenomics", deep=True)
radget.verify("tcga_luad", companions=False, workers=32)
radget.verify("tcga_luad", images=False)
```
&rarr; When some companion manifests are built and another companion source has none (its build stopped), its files are neither fetched nor verified, so the verification does not pass: `"passed"` is false, the exit status is 1, and the source is named on stderr, under `"not_built"` and in the `last_verification` of `DATASET.json`. Run `radget manifest <dataset> --companions --no-images --force` and download again, or check the images alone with `--no-companions`. A dataset whose companions were never built is verified on its images, and passes on them.\
&rarr; Returns `{"dataset", "passed", "reports": [...], "links": {"geo:GSE103584": {"imaging_patients", "companion_cases", "matched", "imaging_only", "companion_only", "table_matches"}}}`

### The report: `radget.verification/1`

| Key | Meaning |
|---|---|
| `schema` | `radget.verification/1` |
| `dataset`, `source`, `release` | what was checked |
| `checked_utc`, `check`, `deep` | when, and how (`folders exist`, `deep (files + bytes)`, `files and sizes`, `deep (files, sizes and checksums)`) |
| `manifest_dir`, `data_root` | where |
| `manifest_created_utc`, `manifest_repo_commit`, `summary_sha256` | which manifest |
| `objects_in_manifest`, `objects_expected`, `complete`, `missing`, `mismatch`, `passed` | the result |
| `links` | link counts per companion (images report) |
| `radget_version`, `radget_commit` | which code checked it (the commit of a radget run from a clone; `unknown (installed package)` otherwise) |

Records written before radget (NLST, 2026-11-16) used other names for the same facts: `idc_data_version` is now `release`, `dest` is `data_root`, `series_in_manifest` is `objects_in_manifest`, `series_expected` is `objects_expected`. The manifest and ledgers they checked are unchanged, so `radget verify nlst` checks the NLST download on IRIS as it is.

### A damaged object

A plain `radget verify` checks presence and sizes; only `--deep` compares checksums, so run it (with the Slurm wrappers, `IDC_DEEP=1 bash slurm/submit.sh <dataset> verify`) before relying on a download, and before `radget unpack` if in doubt. An object that does not match is listed in its manifest's `incomplete.csv` as `mismatch`, and the report's `mismatch` counts it. A finished object folder is read-only and a plain `radget download` skips any folder that exists, so a rerun does not replace it. To replace damaged objects, run `radget download <dataset> --refetch-mismatched` (on IRIS, `IDC_REFETCH_MISMATCHED=1 bash slurm/submit.sh <dataset> download`): each object listed as `mismatch` is checked deep again, removed if it still does not match (recorded in `ledger/removed.tsv`), and fetched again. For a file you imported, run `radget import` with your copy again: it replaces a copy that no longer matches. Then verify deep again.

# References

If you use `radget verify` in a publication, please cite:

- Book AJ. radget: efficient retrieval of public medical imaging datasets (version 0.2.0). https://github.com/SecondBook5/radget

and the datasets you used (`radget cite <dataset>`).
