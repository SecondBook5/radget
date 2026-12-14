#!/usr/bin/env bash
#SBATCH --job-name=nlst_manifest
#SBATCH --partition=cpushort
#SBATCH --cpus-per-task=4
#SBATCH --mem=16G
#SBATCH --time=01:00:00
#SBATCH --output=%x_%j.out
#
# Builds the manifest (shards + summary.json) of $COLLECTION (default nlst). NLST peaks at about 1.5 GB of
# memory and takes about 6 s (measured on a workstation, 2026-12-02). The header above is NLST's, so a plain sbatch of another
# dataset stops at once; use submit.sh for those.
#   any dataset:      bash slurm/submit.sh <dataset> manifest     (sets job name and log folder)
#   all IDC datasets: bash slurm/submit.sh all manifest
#   NLST, as before:  sbatch slurm/build_manifest.sbatch          (its log lands where you submit from)
#   rebuild:          IDC_FORCE=1 bash slurm/submit.sh <dataset> manifest
set -euo pipefail
REPO="${IDC_REPO:-${NLST_REPO:-$SLURM_SUBMIT_DIR}}"
source "$REPO/config.sh"
stop_if_nlst_header nlst_manifest
load_collection
echo "start_utc=$(date -u +%FT%TZ) host=$(hostname) job=${SLURM_JOB_ID:-none} collection=$COLLECTION manifest=$COLL_MANIFEST repo_commit=$(git -C "$REPO" rev-parse HEAD 2>/dev/null || echo unknown)"

TIMER=""; /usr/bin/time -v true >/dev/null 2>&1 && TIMER="/usr/bin/time -v"
$TIMER "${RADGET[@]}" manifest "$COLLECTION" --config "$IDC_CONFIG" --manifest-root "$COLL_MANIFEST_ROOT" \
  ${COLL_RELEASE_ARGS[@]+"${COLL_RELEASE_ARGS[@]}"} --shards "$COLL_SHARDS" --groups "$COLL_GROUPS" ${IDC_FORCE:+--force}
echo "end_utc=$(date -u +%FT%TZ)"
