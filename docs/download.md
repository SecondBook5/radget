> Python arguments are equivalent to long-option arguments (`--arg`), unless otherwise specified. Flags are True/False arguments in Python. The manual for any radget module can be called from the command line with `-h` / `--help`. Options shared by every module (`-o`, `--csv`, `-q`, `--root`, `--config`, ...) are shown with examples in [Common options](options.md).

# radget download

Download a dataset from its manifest: one shard (a Slurm array task) or all of them. With no manifest yet, it first builds one, as [`radget manifest`](manifest.md) would, and says how many objects and GB it lists before fetching (the companions' manifests likewise, with `--companions`). A run with `--shard` builds none, because the tasks of an array start together, and neither does one with `--release`. Safe to rerun: each object downloads into `<folder>.partial`, is checked (exact file count and bytes, or the provider's checksum), renamed into place and made read-only; finished objects are skipped; every completed object is appended to `ledger/shard_NNN.tsv`; failed ones are listed in `ledger/shard_NNN.failed.tsv` and retried on the next run. A shard whose sha256 differs from `summary.json` is refused. `DATASET.json` records the retrieval time. A dataset under restrictive or unclear terms (non-commercial, no licence stated; `radget info` shows them as `licence_terms_to_confirm`) is downloaded only after an explicit confirmation, which `DATASET.json` records. A dataset, or a companion, whose source is `tcia_aspera` needs IBM's `ascli`, which you install ([IBM Aspera packages](tcia.md#ibm-aspera-packages)). When a dataset's registry entry names parts that this download leaves out (`not_fetched`: restricted radiology, or a package another command fetches), the download says so on stderr before it starts, and the result and `DATASET.json` carry the same sentences.\
Return format: JSON (counts per shard). Exit status 1 if any object failed, or if a companion source has no manifest (below). With `--companions` (and with `--extras`) the run ends by making the dataset's clinical folder from the clinical files it has placed ([clinical](clinical.md)); that step never changes the result's other parts or the exit status.

**Positional argument**\
`dataset`\
A registered dataset id.

**Optional arguments**\
`--shard`\
Only this shard (the Slurm array task id).

`--limit`\
Pilot: only the first N objects of each shard.

`-w` `--workers`\
Objects downloaded in parallel (default 8; the Slurm wrapper uses 32).

`--retries`\
Attempts per object (default 3).

`--s5-workers`\
IDC: s5cmd workers per series (default 32).

`--timeout`\
IDC: seconds per series attempt before a hung transfer is retried (default 600).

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
`--companions`\
Also download the companions, then write the link tables in `links/` (once the images manifest is built), then make the clinical folder from their clinical files (a copy under their published names, archives extracted; [`radget clinical`](clinical.md)).\
Python: `companions=True`.

`--no-images`\
Skip the images (with `--companions` or `--extras`).\
Python: `images=False`.

`--extras`\
NLST only, in its legacy layout: also fetch what TCIA has and IDC lacks (clinical tables and their dictionaries, annotation tables, 12 CT series), with pinned sha256s ([NLST](nlst.md)), then make the clinical folder from its clinical package.\
Python: `extras=True`.

`--refetch-mismatched`\
First remove the objects that the last verification listed as damaged (`incomplete.csv` in the manifest folder: `mismatch`, written by `radget verify --deep`), if a deep check still finds them so, and fetch them again. Each removal is recorded in `ledger/removed.tsv`. Without it, a finished object is never altered, so a rerun skips a damaged one. Slurm: `IDC_REFETCH_MISMATCHED=1`.\
Python: `refetch_mismatched=True`.

`--accept-licence`\
Confirm the dataset's terms when the registry marks them (for example SynthRAD2025's CC BY-NC 4.0), and with `--companions` the terms of a companion that has them (files of a TCIA page under a non-commercial licence, say): a missing confirmation stops the run before anything is fetched, and names every set of terms the run needs, so one confirmation never covers terms that were not shown. On a terminal radget asks instead; a Slurm job or script stops without it (Slurm: `IDC_ACCEPT_LICENCE=1`).\
Python: `accept_licence=True`.

`-q` `--quiet`\
Command line only. No progress information on stderr.\
Python: use `verbose=False`.

### Examples

```bash
IDC_LIMIT=20 bash slurm/submit.sh tcga_luad download --array=0   # with the Slurm wrappers: a pilot
radget download tcga_luad --shard 0 --workers 32
radget download tcga_luad --companions --no-images
radget download tcga_luad --limit 5                      # a pilot: the first 5 series of each shard
radget download tcga_luad --retries 5 --timeout 1200 --s5-workers 16
radget download nlst --extras --no-images                 # NLST: the files TCIA has and IDC lacks
radget download synthrad2025_train --accept-licence       # CC BY-NC 4.0: non-commercial use only
IDC_ACCEPT_LICENCE=1 bash slurm/submit.sh synthrad2025_train download   # with the Slurm wrappers
radget verify tcga_luad --deep && radget download tcga_luad --refetch-mismatched   # replace damaged objects
```
```python
# Python
import radget

radget.download("tcga_luad", shard=0, workers=32)
radget.download("tcga_luad", companions=True, images=False)
radget.download("tcga_luad", limit=5)
radget.download("tcga_luad", retries=5, timeout=1200, s5_workers=16)
radget.download("nlst", extras=True, images=False)
radget.download("synthrad2025_train", accept_licence=True)
radget.download("tcga_luad", refetch_mismatched=True)
```
&rarr; With `--companions`, the clinical folder's result is under `companions.clinical` (with `--extras`, `extras.clinical`): its `state`, how many files it `placed` and those it left out, or `{"error": ...}` when the step could not run, which the run reports in one line with what to do. Once its cause is fixed, `radget clinical <dataset>` makes the folder, except where a folder that radget did not make is in its place (radget never removes one: move it away first); a dataset that a source command downloaded is not registered, and running that command again makes its folder. Neither changes the exit status. A `clinical/` folder that radget did not make is never removed ([clinical](clinical.md)).\
&rarr; With `--companions`, a companion source whose manifest is not built (its build stopped, for example because a pinned TCIA page changed) is not skipped in silence: the run names it on stderr and under `"not_built"`, fetches the other companions, and exits 1.\
&rarr; Returns `{"dataset": ..., "not_fetched": [...] (only when the entry has it), "images": {"manifest_dir", "data_root", "shards": [{"shard", "objects", "ok", "skipped", "failed", "stopped", "bytes", "seconds", "failed_list"}]}, "companions": {...}, "links": {...}}`

# References

If you use `radget download` in a publication, please cite:

- Book AJ. radget: efficient retrieval of public medical imaging datasets (version 0.3.1). https://github.com/SecondBook5/radget

and the datasets you used (`radget cite <dataset>`).
