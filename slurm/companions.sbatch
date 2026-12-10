#!/usr/bin/env bash
#SBATCH --job-name=radget_companions
#SBATCH --partition=cpu
#SBATCH --cpus-per-task=8
#SBATCH --mem=16G
#SBATCH --time=1-00:00:00
#SBATCH --output=%x_%j.out
#
# Builds (if needed) and downloads the companions of $COLLECTION (GEO, GDC open access, PDC, the files of its
# TCIA pages), then writes the link tables. Companions are small next to the images (a few GB, a TCIA page's IBM Aspera
# packages some tens), so one job does it. Submit with submit.sh, which sets the job name and log folder:
#   bash slurm/submit.sh <dataset> companions
#   IDC_FORCE=1 bash slurm/submit.sh <dataset> companions     (rebuild the companion manifests)
#   IDC_ACCEPT_LICENCE=1 bash slurm/submit.sh <dataset> companions   (confirm a companion's terms)
set -euo pipefail
REPO="${IDC_REPO:-${NLST_REPO:-$SLURM_SUBMIT_DIR}}"
source "$REPO/config.sh"
load_collection
echo "start_utc=$(date -u +%FT%TZ) host=$(hostname) job=${SLURM_JOB_ID:-none} collection=$COLLECTION manifests=$COLL_MANIFEST_ROOT repo_commit=$(git -C "$REPO" rev-parse HEAD 2>/dev/null || echo unknown)"

# A dataset has companions from some of these sources only, so some patterns match nothing.
shopt -s nullglob
found=("$COLL_MANIFEST_ROOT"/{geo,gdc,pdc,tcia_files,tcia_aspera}/*/summary.json)
shopt -u nullglob
built=${#found[@]}
if [ -n "$IDC_FORCE" ] || [ "$built" -eq 0 ]; then
  "${RADGET[@]}" manifest "$COLLECTION" --config "$IDC_CONFIG" --manifest-root "$COLL_MANIFEST_ROOT" \
    --companions --no-images ${IDC_FORCE:+--force}
else
  echo "companion manifests exist ($built); downloading from the latest (IDC_FORCE=1 rebuilds)"
fi
"${RADGET[@]}" download "$COLLECTION" --config "$IDC_CONFIG" --data-root "$COLL_DATA" \
  --manifest-root "$COLL_MANIFEST_ROOT" --companions --no-images --workers "$HTTP_WORKERS" ${IDC_ACCEPT_LICENCE:+--accept-licence}
echo "end_utc=$(date -u +%FT%TZ)"
