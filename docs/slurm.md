# Running on a Slurm cluster

Whole datasets are too large for a login node, so radget comes with Slurm wrappers in `slurm/`: run them on the login node, and every heavy step becomes a job. The quick walkthrough is in the [README](https://github.com/SecondBook5/radget/blob/main/README.md#running-on-a-slurm-cluster); this page lists the settings and what to do when something goes wrong.

The wrappers were written for, and timed on, the IRIS cluster at Memorial Sloan Kettering. Two things in them are that cluster's and need your own values elsewhere:

- **Partitions and limits.** The job scripts' `#SBATCH` lines and the `srun` examples name IRIS's partitions (`cpu`, `cpushort`). Give yours on the command line: everything after the step goes to `sbatch` (`bash slurm/submit.sh <dataset> download --partition=<yours> --time=<limit>`).
- **Folders and the conda env.** None is written into radget; a cluster names its own, as below.

## A cluster's own settings

Nothing in radget names a cluster's folders. A cluster keeps its own in `local/`, a folder it adds to its copy of the repository and that is not part of radget itself:

| File | What it sets |
|---|---|
| `local/site.toml` | The site file: the cohort root datasets land under (`[defaults] root`) and, for a dataset the site downloaded before radget had one layout (NLST on IRIS), the folders it lies in. `config.sh` passes it to radget as `RADGET_SITE`. |
| `local/site.sh` | Shell settings that `config.sh` sources first, such as the conda env (`IDC_ENV`). |

`examples/site.example.toml` and `examples/site.example.sh` are templates. Without them radget uses `~/radget_data` and an env at `~/radget_env`.

## The wrappers

| Script | What it runs | Resources |
|---|---|---|
| `slurm/check_env.sh` | Can this node reach PyPI, conda-forge, GitHub, IDC's three buckets and Zenodo; free space where the dataset goes | `srun -p cpushort --time=00:10:00 --mem=4G` |
| `slurm/setup_env.sh` | Creates the pinned conda env (`IDC_ENV`, set in `local/site.sh`), installs `requirements.lock` (exact versions, checked against their hashes) and this checkout, fetches IDC's `seg_index` once | `srun -p cpushort --time=01:00:00 --cpus-per-task=4 --mem=16G` |
| `slurm/submit.sh <dataset> manifest` | `radget manifest` | cpushort, 4 CPUs, 16 GB, 1 h (NLST peaks at about 1.5 GB) |
| `slurm/submit.sh <dataset> download` | `radget download --shard $SLURM_ARRAY_TASK_ID`, one array task per shard | cpu, 16 CPUs, 32 GB, 7 days; 20 tasks at once |
| `slurm/submit.sh <dataset> companions` | `radget manifest --companions --no-images` (if needed) and `radget download --companions --no-images` | cpu, 8 CPUs, 16 GB, 1 day |
| `slurm/submit.sh <dataset> verify` | `radget verify` | cpu, 32 CPUs, 64 GB, 2 days |
| `slurm/submit.sh all manifest` | a manifest job for every IDC dataset that has none yet | |
| `slurm/submit.sh list` | the registered datasets | login node, seconds |

The job scripts run radget from the checkout's `src/` with the env's Python (`python -I`), so the code that runs is exactly the commit you are on, and it is recorded in every manifest and report. Memory requests are well above the measured peaks (32x32 transfer workers measured about 6.4 GB per task on NLST).

## Settings for one run

Export these before `bash slurm/submit.sh` (or `sbatch`). Defaults live in the registry and `config.sh`.

| Variable | Effect |
|---|---|
| `COLLECTION` | The dataset for `config.sh` and `check_env.sh` (default `nlst`). `submit.sh` sets it; a plain `sbatch` of another dataset stops at once. |
| `IDC_GROUPS`, `IDC_SHARDS` | Groups and shard count for a manifest build. |
| `IDC_LIMIT=N` | Pilot: only the first N objects of each shard. |
| `IDC_FORCE=1` | Rebuild an existing manifest (downloaded objects are kept). |
| `IDC_DEEP=1` | Verify file counts and exact bytes, or checksums. |
| `IDC_ACCEPT_LICENCE=1` | Confirm the dataset's terms for a download (`radget download --accept-licence`), for datasets the registry marks: non-commercial or no licence stated (`radget info <dataset>` shows `licence_terms_to_confirm`). Without it such a download job stops at once. The `companions` job takes it too, for a companion whose terms need a confirmation (`terms_to_confirm` under `companions`). |
| `IDC_REFETCH_MISMATCHED=1` | A download first removes the objects the last deep verification listed as damaged (`incomplete.csv`: `mismatch`), if a deep check still finds them so, records each in `ledger/removed.tsv`, and fetches them again (`radget download --refetch-mismatched`). |
| `IDC_WORKERS`, `IDC_S5_WORKERS`, `IDC_TIMEOUT` | Objects in parallel per task (32 for IDC; 8 for the HTTP sources: TCIA, Synapse, Google Drive, Zenodo, GEO, GDC, PDC; the `companions` job takes `IDC_WORKERS` only when it is set, and 8 otherwise), s5cmd workers per series (32), seconds per IDC series attempt (600; the HTTP sources give a file up after 120 s without a byte, whatever this says). 32x32 measured about 6 GB/s with 20 NLST tasks. |
| `IDC_THROTTLE` | Array tasks running at once (20). |
| `IDC_DATA`, `IDC_MANIFEST_ROOT`, `IDC_LOGS` | Other folders for one run. They apply to whichever dataset runs, NLST included, so unset them afterwards. Every job log names the folders it used on its first line. |
| `IDC_VERSION`, `IDC_CONFIG`, `IDC_ENV` | The expected IDC release, another registry, another env. |
| `RADGET_ROOT` | Another cohort root for every standard-layout dataset. |
| `SYNAPSE_AUTH_TOKEN` | Synapse personal access token (MSK-MIND). Read from the environment only. |

The `NLST_*` names used before (`NLST_LIMIT`, `NLST_DEEP`, `NLST_FORCE`, `NLST_GROUPS`, `NLST_DATA`, `NLST_WORKSPACE`, ...) still work; the ones that name NLST folders or groups apply to `nlst` only.

## Watching and fixing

```bash
squeue -u $USER
tail -f <root>/tcga_luad/logs/tcga_luad_download_<jobid>_0.out    # progress every 200 objects
sacct -j <jobid> --format=JobID,State,Elapsed,MaxRSS             # submission success is not job success
bash slurm/submit.sh <dataset> download --array=3,17             # rerun only shards that failed or timed out
scontrol update JobId=<jobid> ArrayTaskThrottle=40
```

- **Failed objects** are listed in `ledger/shard_NNN.failed.tsv`. Rerunning the shard retries them; finished objects are never downloaded again. A pilot (`--limit`), an import or a run that was stopped leaves the objects it did not try in the list.
- **Damaged objects:** `IDC_DEEP=1 bash slurm/submit.sh <dataset> verify` lists them in `incomplete.csv` as `mismatch` (a plain verify checks sizes only); `IDC_REFETCH_MISMATCHED=1 bash slurm/submit.sh <dataset> download` replaces them, then verify deep again.
- **Access refused (HTTP 401 or 403):** the shard stops at once, since every other object would be refused too. Check the token or the project's conditions for use, then rerun.
- **Time limit or `scancel`:** objects in flight finish, no new one starts, and the job ends; rerun to continue.
- **One job per shard:** never run the same shard in two jobs at once.
- **"fit no group":** the source has something the registry entry does not list (a new modality or analysis result). Look at what it is, then add it to a group.
- **"does not match the sha256 in summary.json":** the manifest was edited or rebuilt while a download was using it. Rebuild on purpose with `IDC_FORCE=1`, then rerun.
- **"runs with NLST's #SBATCH header":** a dataset other than NLST was submitted with plain `sbatch`. Nothing was done and the rest of its array was cancelled; submit it with `submit.sh`.
- **"array task N has nothing to do":** the array asked for more tasks than the manifest has shards. Harmless.
- **A manifest build fails reading `seg_index.parquet`:** idc-index's cached copy is damaged. Rerun `setup_env.sh`.
- **Synapse refuses a file:** accept the project's conditions for use on synapse.org, and check that the token has download access.
- **Google Drive quota:** Drive limits downloads of large public files; rerun later (the transfer resumes from scratch for that one file, and the pin protects against partial files).
- **"need your explicit confirmation":** the dataset's licence is restrictive or not stated. Read it (`radget info <dataset>`), then resubmit with `IDC_ACCEPT_LICENCE=1` if your use complies.
- **A Zenodo record "is restricted":** its files are granted by the owner on request; radget does not fetch them.
- **Zenodo files** download from zenodo.org over HTTPS; check that compute nodes reach it (`check_env.sh`). Zenodo serves byte ranges, so a file cut off mid-transfer (a dropped connection, a time limit) is kept in its `.partial` folder and the next attempt, or the next run of the shard, asks only for the rest; Zenodo's MD5 is checked over the whole file before it is placed, and a file that fails it is started over. Other single-file sources (Google Drive, GEO, GDC, PDC, Synapse) start a cut-off file over.
- **IBM Aspera packages** (`brain_mets_lung_mri_path_segs`, the slides of `lung_fused_ct_pathology`) need IBM's `ascli` on the `PATH` of the compute node ([how to install it](tcia.md#ibm-aspera-packages)) and a network that lets TCIA's port 33001 through, TCP and UDP; `radget setup tcia --check` says whether `ascli` is there. They are one shard.
- **HTTP 429 or 503 ("slow down"):** radget waits as long as the source's Retry-After asks (at most 5 minutes) before trying again; a run that still fails lists the files in the failed list, and a rerun retries them.

## Before a full run

- **Space:** each manifest's `summary.json` gives the size. Check free space with `df -h` on the cohort root (`RADGET_ROOT`, or the one your site file names). NLST's default groups need about 12 TB; the ten lung collections with slides about 2.8 TB; all 46 TCGA and CPTAC cohorts with slides about 21 TB ([the cohorts](tcga_cptac.md)).
- **File count:** NLST alone is about 21M files; the lung collections about 1.25M. `check_env.sh` prints `df -i`, though WEKA may not report it.

## Zenodo datasets and manual imports

A Zenodo dataset runs through the same steps as any other; one with terms to confirm needs `IDC_ACCEPT_LICENCE=1` on the download:

```bash
bash slurm/submit.sh synthrad2025_train manifest                          # one Zenodo API request
IDC_ACCEPT_LICENCE=1 bash slurm/submit.sh synthrad2025_train download     # CC BY-NC 4.0; Task 1 (MR), one zip
IDC_DEEP=1 bash slurm/submit.sh synthrad2025_train verify                 # Zenodo's MD5 for each file
```

A copy you already have of a Zenodo file (for example SynthRAD2025's Task 1 zip, uploaded to the cluster) is imported instead of fetched again: build the manifest, then import the copy as a short job. It is placed only if its size and MD5 equal Zenodo's, and the download then skips it. A file you download yourself (a manual companion, such as `ct_lymph_nodes`' `CT_NIH_Annotations.zip`) is copied to the cluster and imported the same way. An import reads the file three times (hash, copy, check), so give a large file time:

```bash
REPO="$PWD"; source config.sh      # from the checkout: RADGET runs this checkout's radget with the env's Python
bash slurm/submit.sh synthrad2025_train manifest                          # one Zenodo API request
srun -p cpushort --time=04:00:00 --mem=8G \
  "${RADGET[@]}" import synthrad2025_train <upload folder>/synthRAD2025_Task1_Train.zip --accept-licence
srun -p cpushort --time=01:00:00 --mem=8G \
  "${RADGET[@]}" import ct_lymph_nodes <upload folder>/CT_NIH_Annotations.zip --accept-licence
srun -p cpushort --time=01:00:00 --mem=8G "${RADGET[@]}" unpack ct_lymph_nodes <work folder>/ct_nih_annotations
```

A job has no terminal to ask on, so terms are confirmed with `--accept-licence`. `radget unpack` extracts into a folder of its own, outside the dataset's folders. If a download used other folders (`IDC_DATA`, `IDC_MANIFEST_ROOT`), pass them to `import` and `unpack` as `--data-root` and `--manifest-root`.

## Cohorts

`radget cohort` has no wrapper: its commands run as they are, in a job ([an example of each](cohort.md#on-a-slurm-cluster)). A cohort's download is one task and not an array, so give it time instead of tasks; a run that is stopped goes on where it was when you submit it again. For whole datasets the array of `submit.sh` is faster, and a cohort then finds their images already there.

`create` took about 0.8 GB of memory for 112,681 series and about 4 GB for the 592,600 of NLST.

## A later IDC release (v26, ...)

1. Update `requirements.txt` and `requirements.lock` (`idc-index`, `idc-index-data`) and `[releases] idc` in the registry, then rerun `setup_env.sh`.
2. Build the manifests. They land in `manifests/idc/v26/` (NLST: `manifest/idc_v26/`), and the v25 ones stay as they were. If a build stops on new content, decide where it belongs.
3. Download again. Unchanged series keep their UUID and are skipped; revised series get new UUIDs and land in new folders. Old folders stay, so v25 analyses remain reproducible.
