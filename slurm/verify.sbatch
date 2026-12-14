#!/usr/bin/env bash
#SBATCH --job-name=nlst_verify
#SBATCH --partition=cpu
#SBATCH --cpus-per-task=32
#SBATCH --mem=64G
#SBATCH --time=2-00:00:00
#SBATCH --output=%x_%j.out
#
# Checks the download of $COLLECTION (default nlst) against its manifests (images and companions) and writes
# verification_<UTC>.json next to each. The header above is NLST's, so a plain sbatch of another dataset
# stops at once; use submit.sh for those.
#   any dataset:      bash slurm/submit.sh <dataset> verify             every object exists
#                     IDC_DEEP=1 bash slurm/submit.sh <dataset> verify  file counts + exact bytes, or checksums
#   NLST, as before:  sbatch slurm/verify.sbatch   (IDC_DEEP=1 or NLST_DEEP=1 for deep, ~21M stat; its log lands
#                     where you submit from)
set -euo pipefail
REPO="${IDC_REPO:-${NLST_REPO:-$SLURM_SUBMIT_DIR}}"
source "$REPO/config.sh"
stop_if_nlst_header nlst_verify
load_collection
echo "start_utc=$(date -u +%FT%TZ) host=$(hostname) job=${SLURM_JOB_ID:-none} collection=$COLLECTION data=$COLL_DATA manifest=$COLL_MANIFEST"

TIMER=""; /usr/bin/time -v true >/dev/null 2>&1 && TIMER="/usr/bin/time -v"
$TIMER "${RADGET[@]}" verify "$COLLECTION" --config "$IDC_CONFIG" --data-root "$COLL_DATA" \
  --manifest-root "$COLL_MANIFEST_ROOT" ${COLL_RELEASE_ARGS[@]+"${COLL_RELEASE_ARGS[@]}"} --workers "$SLURM_CPUS_PER_TASK" ${IDC_DEEP:+--deep}
echo "end_utc=$(date -u +%FT%TZ)"
