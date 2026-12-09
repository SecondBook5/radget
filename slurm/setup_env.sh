#!/usr/bin/env bash
# Create the pinned conda env (shared by every dataset), fetch seg_index into idc-index's cache, and
# create the folders of $COLLECTION (default nlst). Safe to rerun. Run from the repo folder:
#   srun -p cpushort --time=01:00:00 --cpus-per-task=4 --mem=16G bash slurm/setup_env.sh
# (needs internet: if check_env.sh shows compute nodes are blocked, ask HPC support where to install)
set -euo pipefail
REPO="$(cd "$(dirname "$0")/.." && pwd)"
source "$REPO/config.sh"

if [ ! -x "$IDC_PY" ]; then  # conda is needed only to create the env
  command -v conda >/dev/null || { echo "conda not on PATH; try 'module avail anaconda' and load it first"; exit 1; }
  conda create -y -p "$IDC_ENV" -c conda-forge --override-channels python=3.13 pip
fi
"$IDC_PY" -m pip install --no-cache-dir --require-hashes -r "$REPO/requirements.lock"
"$IDC_PY" -m pip install --no-deps -e "$REPO"  # the env's radget command; the jobs run this checkout's src/
"${RADGET[@]}" --version
load_collection

got=$("$IDC_PY" -I -c "from idc_index import IDCClient; print(IDCClient.client().get_idc_version())")
echo "IDC release in env: $got (the registry expects $IDC_VERSION)"
[ "$got" = "$IDC_VERSION" ] || { echo "MISMATCH: fix requirements.lock or [releases] idc in the registry"; exit 1; }

# seg_index (which image series each SEG mask was drawn on) is fetched here, once. idc-index writes it in
# place in its cache, so manifest jobs fetching it at the same time (submit.sh all) could leave a damaged
# copy behind. A cached copy that does not read is replaced; rerun this script if a build reports one.
"$IDC_PY" -I - <<'PY'
import os
import sys

import pandas as pd
from idc_index import IDCClient

client = IDCClient.client()
path = client.indices_overview["seg_index"]["file_path"]
if path and os.path.exists(path):
    try:
        pd.read_parquet(path)
    except Exception as e:  # truncated or damaged: fetch_index downloads it again once it is gone
        print(f"seg_index: replacing unreadable {path} ({e})")
        os.remove(path)
client.fetch_index("seg_index")
if getattr(client, "seg_index", None) is None:
    sys.exit("seg_index could not be fetched; check GitHub access with slurm/check_env.sh")
print(f"seg_index: {len(client.seg_index)} rows in {client.indices_overview['seg_index']['file_path']}")
PY

mkdir -p "$COLL_LOGS" "$COLL_MANIFEST_ROOT" "$COLL_DATA"
echo "ready: env $IDC_ENV; $COLLECTION data -> $COLL_DATA, logs -> $COLL_LOGS"
echo "other collections get their folders when first submitted (slurm/submit.sh)"
