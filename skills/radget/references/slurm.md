# radget on a Slurm cluster

Whole datasets are large (NLST 12 TB; TCGA-LUAD with slides 666 GB), so every heavy step is a job: IDC manifest builds, downloads, companions and deep verification. Only `search`, `find`, `info`, `list`, `cite` and `sbatch` run on the login node (`find` only queries cached tables). A download is split into shards, one array task each, and a rerun of any task skips what is already done.

First learn the cluster's partitions and limits (`sinfo -s`, or the site's documentation), and where data with room lives. Never put a dataset in a small home directory.

## Path A: the tested wrappers (a clone of the repository)

The repository's `slurm/` scripts handle the array size, log folders, throttling, licence confirmation and a pinned environment. Use them when you can clone the repository on the cluster.

```bash
git clone https://github.com/SecondBook5/radget.git <checkout on shared storage>
cd <checkout>
export RADGET_ROOT=<cohort root with room>        # or set [defaults] root in local/site.toml (template: examples/)
export IDC_ENV=<path for the conda env>           # or in local/site.sh; default ~/radget_env

# 1. Can compute nodes reach PyPI, conda-forge, GitHub, IDC's buckets and Zenodo? Free space?
COLLECTION=<id> srun -p <short partition> --time=00:10:00 --mem=4G bash slurm/check_env.sh
# 2. The pinned env (needs conda on PATH; safe to rerun)
srun -p <short partition> --time=01:00:00 --cpus-per-task=4 --mem=16G bash slurm/setup_env.sh
# 3. The manifest (arguments after the step go to sbatch)
bash slurm/submit.sh <id> manifest --partition=<short partition>
# 4. Pilot: 20 objects of shard 0; read the log for MB/s and failures
IDC_LIMIT=20 bash slurm/submit.sh <id> download --array=0 --partition=<short partition> --time=02:00:00
# 5. Everything: one array task per shard (array size read from the built manifest, 20 at once)
bash slurm/submit.sh <id> download --partition=<long partition> --time=<limit>
IDC_WORKERS=16 bash slurm/submit.sh <id> companions --partition=<partition>   # GEO / GDC / PDC / TCIA pages and link tables
IDC_DEEP=1 bash slurm/submit.sh <id> verify --partition=<partition>
```

The wrappers' settings are environment variables:

| Variable | Effect |
|---|---|
| `IDC_LIMIT=N` | Pilot: the first N objects of each shard |
| `IDC_ACCEPT_LICENCE=1` | Confirms terms that need confirmation. Set it only after the user agrees (SKILL.md, step 5). |
| `IDC_DEEP=1` | Deep verification |
| `IDC_REFETCH_MISMATCHED=1` | Replaces the objects the last deep verification found damaged |
| `IDC_FORCE=1` | Rebuilds a manifest |
| `IDC_GROUPS`, `IDC_SHARDS` | The groups and shard count of a manifest build |
| `IDC_WORKERS`, `IDC_S5_WORKERS`, `IDC_THROTTLE` | Parallelism per task (32 for IDC, 8 for HTTP sources), s5cmd workers per series (32), array tasks at once (20) |

`bash slurm/submit.sh list` lists the registered datasets.

## Path B: radget installed with pip, your own job scripts

The environment must sit on storage that compute nodes see, and every job activates it. It needs Python 3.12 or later (`module load` one if the cluster's default is older); installing radget brings idc-index and s5cmd.

```bash
python3 -m venv <env> && <env>/bin/python -m pip install "git+https://github.com/SecondBook5/radget@v0.2.0"
source <env>/bin/activate                 # in this shell and in every job script
export RADGET_ROOT=<cohort root with room>
ID=<dataset id>

# 0. From a compute node: is radget ready, and does the source answer? (gdc, zenodo, tcia ... for other sources)
srun -p <short partition> --time=00:10:00 --mem=4G <env>/bin/radget setup idc --check --reach -q

# 1. The manifest, as a short job. An IDC build of NLST peaks at about 1.5 GB of memory.
srun -p <short partition> --cpus-per-task=4 --mem=16G --time=01:00:00 radget manifest "$ID" -q
#    Shards: one array task each. Choose N so a shard finishes well inside the partition's time limit
#    (NLST, 12 TB: 40 shards, 20 at once). Rebuild with --shards N --force; downloaded objects are kept.

# 2. The array size is the BUILT manifest's shard count, not `radget info`'s `shards` (the registry default)
MDIR=$(radget info "$ID" -q | python -c 'import json,sys; print(json.load(sys.stdin)[0]["paths"]["manifest_dir"])')
N=$(python -c 'import json,sys; n=json.load(open(sys.argv[1])).get("shards"); print(n if type(n) is int and n>0 else "")' "$MDIR/summary.json")
[[ $N =~ ^[1-9][0-9]*$ ]] || { echo "$MDIR/summary.json gives no shard count: stop here" >&2; unset N; }
mkdir -p "$RADGET_ROOT/$ID/logs"         # sbatch does not create the --output folder
```

`download.sbatch`, one shard per array task:

```bash
#!/usr/bin/env bash
#SBATCH --job-name=radget_download
#SBATCH --cpus-per-task=16
#SBATCH --mem=32G
#SBATCH --time=2-00:00:00
set -euo pipefail
source <env>/bin/activate
# WORKERS: 32 for IDC (32 series at once x --s5-workers 32 peaked near 6.4 GB per task on NLST);
# 8 for the HTTP sources (TCIA, Zenodo, Synapse, GEO, GDC, PDC): pass WORKERS=8 in --export.
radget download "$ID" --shard "$SLURM_ARRAY_TASK_ID" --workers "${WORKERS:-32}" ${LIMIT:+--limit "$LIMIT"}
```

```bash
# 3. Pilot: 20 objects of shard 0, then read its log for MB/s and failures
sbatch --export=ALL,ID="$ID",LIMIT=20 --array=0 --partition=<short partition> --time=02:00:00 \
  --output="$RADGET_ROOT/$ID/logs/%x_%A_%a.out" download.sbatch

# 4. Every shard, 20 at once; deep verification after the array ends, whatever its outcome
JOB=$(sbatch --parsable --export=ALL,ID="$ID" --array=0-$((N-1))%20 --partition=<long partition> \
  --output="$RADGET_ROOT/$ID/logs/%x_%A_%a.out" download.sbatch)
sbatch --dependency=afterany:"$JOB" --export=ALL,ID="$ID" --cpus-per-task=32 --mem=64G --time=2-00:00:00 \
  --partition=<partition> --output="$RADGET_ROOT/$ID/logs/%x_%j.out" \
  --wrap="source <env>/bin/activate && radget verify \"$ID\" --deep --workers 32"
```

A companion from TCIA's IBM Aspera packages (source `tcia_aspera`) holds slides, tens of GB, and needs IBM's `ascli` on the compute node. Molecular companions are many small files, so their time follows the file count, not the bytes: TCGA-LUAD's GDC set is 7,243 files and 8.2 GB at GDC release dr46.0 (`radget manifest tcga_luad --companions --no-images` gives the current count). One job fetches them, after `radget manifest "$ID" --companions --no-images`:

```bash
sbatch --export=ALL,ID="$ID" --cpus-per-task=8 --mem=16G --time=1-00:00:00 --partition=<partition> \
  --output="$RADGET_ROOT/$ID/logs/%x_%j.out" \
  --wrap="source <env>/bin/activate && radget download \"$ID\" --companions --no-images --workers 16"
```

The GDC resets many of its connections (13 to 45% in tests). radget makes up to three connections per try, 5 and 10 s apart, and three tries per file; a job that still exits 1 is submitted again, and finished files are skipped.

## Watching and fixing (both paths)

```bash
squeue -u "$USER"
sacct -j <jobid> --format=JobID,State,Elapsed,MaxRSS     # a submitted job is not a successful job
tail -f "$RADGET_ROOT/<id>/logs/<log>"                   # a progress line every 200 objects, with MB/s
```

| Symptom | Do |
|---|---|
| Some shards failed or timed out | Resubmit only those: `--array=3,17` (wrappers: `bash slurm/submit.sh <id> download --array=3,17`). Finished objects are skipped. |
| Objects listed in `<manifest_dir>/ledger/shard_NNN.failed.tsv` | Rerun the shard; it retries them |
| `mismatch` in a deep verification | `radget download <id> --refetch-mismatched` (wrappers: `IDC_REFETCH_MISMATCHED=1`), then verify deep again |
| HTTP 401 or 403: the shard stops at once | Check the token or the project's conditions for use, then rerun |
| "need your explicit confirmation" | Ask the user about the named terms (SKILL.md, step 5) |
| "does not match the sha256 in summary.json" | The manifest was rebuilt while a download used it. Rebuild on purpose (`--force`), then rerun. |
| "array task N has nothing to do" | The array asked for more tasks than the manifest has shards. Harmless. |
| HTTP 429 or 503 | radget waits as the source asks (up to 5 minutes), then retries |

Never run the same shard in two jobs at once. Choose the time limit from the pilot's MB/s and the bytes per shard (`summary.json`: `bytes` divided by `shards`), with a margin of two. For scale: NLST from IDC (12.0 TB) took about 50 minutes on one cluster, 20 array tasks at 4 to 6 GB/s in all. A task that hits its time limit loses nothing: resubmit it and it continues.
