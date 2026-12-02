#!/usr/bin/env bash
# Can this node reach PyPI, conda-forge, IDC's S3 buckets and Zenodo, and is there room? Run it on a compute
# node (from the repo folder), and once on the login node to compare:
#   srun -p cpushort --time=00:10:00 --mem=4G bash slurm/check_env.sh
#   COLLECTION=tcga_luad bash slurm/check_env.sh      (storage where that collection goes)
set -u
REPO="$(cd "$(dirname "$0")/.." && pwd)"
source "$REPO/config.sh"

echo "host=$(hostname) slurm_job=${SLURM_JOB_ID:-none (not inside a Slurm job)}"
echo "repo=$REPO commit=$(git -C "$REPO" rev-parse --short HEAD 2>/dev/null || echo unknown)"

# One small public object in each of IDC's three AWS buckets (verified reachable 2026-11-16):
# idc-open-data (NLST CT), idc-open-data-two (CPTAC-LSCC CT), idc-open-data-cr (NSCLC-Radiomics
# RTSTRUCT; this bucket holds the non-commercial CC BY-NC collections).
IDC_TEST=(
  "https://idc-open-data.s3.amazonaws.com/96175540-95ff-491e-b2ee-d90695b70c9c/f61453e9-3cef-4e8a-98eb-2320fe75aa39.dcm"
  "https://idc-open-data-two.s3.amazonaws.com/d2c99497-b65d-4f9f-ab93-9f451bcd2fa6/2233ded3-be47-484c-838a-06201131a859.dcm"
  "https://idc-open-data-cr.s3.amazonaws.com/30306b38-d25b-4659-8375-2ba4fcc7e99e/2af76b50-ee7a-42ce-92fd-ed96f8ec6e61.dcm"
)
# seg_index (mask -> image links) is fetched from the idc-index-data GitHub release of the pinned version.
SEG_INDEX="https://github.com/ImagingDataCommons/idc-index-data/releases/download/25.0.5/seg_index.parquet"
# Zenodo's records API (the SynthRAD2025 training record, registered as synthrad2025_train).
ZENODO_TEST="https://zenodo.org/api/records/15373853"
for url in "https://pypi.org/simple/idc-index/" "https://conda.anaconda.org/conda-forge/" "$SEG_INDEX" "${IDC_TEST[@]}" \
  "$ZENODO_TEST"; do
  code=$(curl -sS -o /dev/null -I -w "%{http_code}" --max-time 20 "$url" 2>&1)
  echo "reach: $code  $url"
done
echo "(200, or 302 for the GitHub release redirect = reachable; anything else = blocked from this node)"

echo "--- tools"
command -v conda >/dev/null && conda --version || echo "conda: not on PATH (try: module avail anaconda)"
if [ -x "$IDC_PY" ]; then
  "$IDC_PY" -I -c "from importlib.metadata import version as v; from idc_index import IDCClient; \
print('env ok: idc-index', v('idc-index'), '| idc-index-data', v('idc-index-data'), '| IDC release', IDCClient.client().get_idc_version())"
else
  echo "env: $IDC_PY not found yet (run slurm/setup_env.sh)"
fi

if [ -x "$IDC_PY" ] && load_collection; then
  where="$COLL_DATA"
  while [ ! -d "$where" ] && [ "$where" != / ]; do where="$(dirname "$where")"; done
  echo "--- storage for $COLLECTION (data goes to $COLL_DATA; its manifest's summary.json gives the size)"
  df -h "$where" 2>&1
  echo "--- file counts (NLST CT alone is ~21M files; this may not be reported on WEKA)"
  df -i "$where" 2>&1
else
  echo "--- storage: create the env first, then rerun to see the space where $COLLECTION goes"
fi
