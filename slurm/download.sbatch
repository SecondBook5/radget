#!/usr/bin/env bash
#SBATCH --job-name=nlst_download
#SBATCH --partition=cpu
#SBATCH --cpus-per-task=16
#SBATCH --mem=32G
#SBATCH --time=7-00:00:00
#SBATCH --array=0-39%20
#SBATCH --output=%x_%A_%a.out
#
# One array task per manifest shard of $COLLECTION (default nlst). Every task is resumable: resubmitting
# skips finished objects, so rerun the same command after a time-out or failure.
# The header above is NLST's (40 shards), so a plain sbatch of another dataset stops at once (and cancels
# its other tasks); submit.sh sets the array size from the dataset's manifest, the job name and the log folder:
#   any dataset:                  bash slurm/submit.sh <dataset> download
#   pilot (20 objects of shard 0): IDC_LIMIT=20 bash slurm/submit.sh <dataset> download --array=0 --partition=cpushort --time=02:00:00
#   only some shards again:       bash slurm/submit.sh <dataset> download --array=3,17
#   NLST, as before:              sbatch slurm/download.sbatch    (or --array=3,17; logs land where you submit from)
#   terms to confirm (non-commercial licences and the like; radget info shows them):
#                                 IDC_ACCEPT_LICENCE=1 bash slurm/submit.sh <dataset> download
#   replace objects a deep verification found damaged:
#                                 IDC_REFETCH_MISMATCHED=1 bash slurm/submit.sh <dataset> download
#   more at once while running:   scontrol update JobId=<array job id> ArrayTaskThrottle=40
set -euo pipefail
REPO="${IDC_REPO:-${NLST_REPO:-$SLURM_SUBMIT_DIR}}"
source "$REPO/config.sh"
stop_if_nlst_header nlst_download
load_collection
SUMMARY="$COLL_MANIFEST/summary.json"
[ -f "$SUMMARY" ] || { echo "no $SUMMARY: build the $COLLECTION manifest first"; exit 1; }
SHARDS=$("$IDC_PY" -I -c 'import json, sys; print(json.load(open(sys.argv[1]))["shards"])' "$SUMMARY")
if [ "$SLURM_ARRAY_TASK_ID" -ge "$SHARDS" ]; then
  echo "$COLLECTION has $SHARDS shard(s); array task $SLURM_ARRAY_TASK_ID has nothing to do"
  exit 0
fi
SHARD="$COLL_MANIFEST/shard_$(printf %03d "$SLURM_ARRAY_TASK_ID").csv"
[ -f "$SHARD" ] || { echo "no $SHARD although summary.json lists $SHARDS shards: rebuild the manifest"; exit 1; }
echo "start_utc=$(date -u +%FT%TZ) host=$(hostname) job=${SLURM_ARRAY_JOB_ID:-none}_${SLURM_ARRAY_TASK_ID:-} collection=$COLLECTION data=$COLL_DATA manifest=$COLL_MANIFEST repo_commit=$(git -C "$REPO" rev-parse HEAD 2>/dev/null || echo unknown)"

# Peak memory: /usr/bin/time is not on IRIS compute nodes; use  sacct -j <jobid> --format=JobID,MaxRSS
TIMER=""; /usr/bin/time -v true >/dev/null 2>&1 && TIMER="/usr/bin/time -v"
$TIMER "${RADGET[@]}" download "$COLLECTION" --config "$IDC_CONFIG" --data-root "$COLL_DATA" \
  --manifest-root "$COLL_MANIFEST_ROOT" ${COLL_RELEASE_ARGS[@]+"${COLL_RELEASE_ARGS[@]}"} --shard "$SLURM_ARRAY_TASK_ID" \
  --timeout "$IDC_TIMEOUT" --workers "$IDC_WORKERS" --s5-workers "$IDC_S5_WORKERS" ${IDC_LIMIT:+--limit "$IDC_LIMIT"} \
  ${IDC_ACCEPT_LICENCE:+--accept-licence} ${IDC_REFETCH_MISMATCHED:+--refetch-mismatched}
echo "end_utc=$(date -u +%FT%TZ)"
