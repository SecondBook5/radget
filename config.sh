# Settings shared by every script in slurm/. Sourced, not executed; the sourcing script sets REPO.
# What each dataset holds and where it lands is in the registry (src/radget/data/datasets.toml). This file
# holds the conda env, the transfer settings, and the environment variables that override either for one run:
#   COLLECTION=tcga_luad IDC_LIMIT=20 bash slurm/submit.sh ...
# COLLECTION is a registered dataset id (radget list). The NLST_* names used before the registry existed
# still work, and only for nlst where they name an NLST folder or setting.

# What belongs to one cluster alone lives in local/, a folder that a site adds to its own copy of the
# repository and that is not part of radget itself:
#   local/site.sh     shell settings, sourced here first: the conda env (IDC_ENV), for example
#   local/site.toml   the cluster's cohort root and the folders of datasets it already holds (RADGET_SITE)
# examples/site.example.sh and examples/site.example.toml show both.
if [ -f "$REPO/local/site.sh" ]; then source "$REPO/local/site.sh"; fi
if [ -z "${RADGET_SITE:-}" ] && [ -f "$REPO/local/site.toml" ]; then RADGET_SITE="$REPO/local/site.toml"; fi
if [ -n "${RADGET_SITE:-}" ]; then export RADGET_SITE; fi

# Which dataset of the registry to work on, and which registry.
: "${COLLECTION:=nlst}"
: "${IDC_CONFIG:=${RADGET_CONFIG:-$REPO/src/radget/data/datasets.toml}}"

# Conda env with requirements.lock installed (slurm/setup_env.sh creates it); one env for every dataset.
# Set IDC_ENV in local/site.sh to keep it on the cluster's data storage instead of the home folder.
: "${IDC_ENV:=${NLST_ENV:-$HOME/radget_env}}"
IDC_PY="$IDC_ENV/bin/python"

# The radget command of this checkout, run with the env's Python. -I keeps the user's site packages and
# PYTHONPATH out, and the package is imported from $REPO/src, so the code that runs is this commit's.
RADGET=("$IDC_PY" -I -B -c 'import sys; sys.path.insert(0, sys.argv.pop(1)); from radget.cli import main; sys.exit(main())' "$REPO/src")

# Parallelism inside each download array task: objects at once, and (IDC) s5cmd workers per series.
# IDC (s5cmd from S3): 32x32 measured on IRIS 2026-11-15 (NLST): ~6 GB/s total with 20 tasks, ~6.4 GB peak
# memory per task. The HTTP sources (TCIA, Synapse, Google Drive, Zenodo, GEO, GDC, PDC) get 8 objects at once per
# task unless IDC_WORKERS is set; load_collection picks the default for the dataset's source.
IDC_WORKERS_GIVEN="${IDC_WORKERS:-${NLST_WORKERS:-}}"
HTTP_WORKERS="${IDC_WORKERS_GIVEN:-8}"  # an HTTP source's download, and every companions job
: "${IDC_WORKERS:=${NLST_WORKERS:-32}}"
: "${IDC_S5_WORKERS:=${NLST_S5_WORKERS:-32}}"

# Seconds per series attempt before a hung transfer is killed and retried (3 attempts).
# NLST's largest series is 2.1 GB, which takes seconds at the speeds seen on IRIS.
: "${IDC_TIMEOUT:=${NLST_TIMEOUT:-600}}"

# Download array tasks running at once (slurm/submit.sh).
: "${IDC_THROTTLE:=20}"

# One-run switches, off unless set:
#   IDC_LIMIT=N   pilot: only the first N objects of each shard
#   IDC_FORCE=1   rebuild a manifest that already exists (downloaded objects are kept)
#   IDC_DEEP=1    verify file counts and exact bytes (or checksums), not only that each object exists
#   IDC_ACCEPT_LICENCE=1  confirm the dataset's terms for a download (radget download --accept-licence);
#                 needed for datasets under restrictive or unclear terms (radget info: licence_terms_to_confirm),
#                 and by the companions job for a companion under such terms
#   IDC_REFETCH_MISMATCHED=1  a download first removes the objects the last deep verification found damaged
#                 (and a deep check still does), then fetches them again (radget download --refetch-mismatched)
IDC_LIMIT="${IDC_LIMIT:-${NLST_LIMIT:-}}"
IDC_FORCE="${IDC_FORCE:-${NLST_FORCE:-}}"
IDC_DEEP="${IDC_DEEP:-${NLST_DEEP:-}}"
IDC_ACCEPT_LICENCE="${IDC_ACCEPT_LICENCE:-}"
IDC_REFETCH_MISMATCHED="${IDC_REFETCH_MISMATCHED:-}"

# An IDC_VERSION set before this file is sourced applies to every IDC dataset. load_collection sets
# IDC_VERSION for the dataset it loads, so the value given is kept here and not read back from that.
IDC_VERSION_GIVEN="${IDC_VERSION:-}"

# stop_if_nlst_header <job name in the #SBATCH header>: the job scripts' headers are NLST's (job name
# nlst_<step>, logs in NLST's folder, 40 download tasks). A job of another dataset submitted with plain
# sbatch would run under that name and log there, so it stops before doing anything, and cancels the rest of
# its array. slurm/submit.sh sets the job name and log folder for each dataset.
stop_if_nlst_header() {
  [ "$COLLECTION" != nlst ] && [ "${SLURM_JOB_NAME:-}" = "$1" ] || return 0
  echo "COLLECTION=$COLLECTION, but this job runs with NLST's #SBATCH header (job name $1, logs in NLST's folder)."
  echo "Nothing was done. Submit it with: bash slurm/submit.sh $COLLECTION <manifest|download|verify|companions>"
  if [ -n "${SLURM_ARRAY_JOB_ID:-}" ] && command -v scancel >/dev/null; then
    scancel "$SLURM_ARRAY_JOB_ID"  # the array's other tasks would only repeat this
  fi
  exit 1
}

# load_collection: read $COLLECTION from the registry (needs the env), then apply overrides.
# Sets COLL_SOURCE, COLL_LAYOUT, COLL_DATA (images folder), COLL_MANIFEST_ROOT, COLL_MANIFEST (the manifest
# folder of the release), COLL_LOGS, COLL_GROUPS, COLL_SHARDS, IDC_VERSION, IDC_WORKERS and COLL_RELEASE_ARGS.
# Overrides: IDC_DATA, IDC_MANIFEST_ROOT, IDC_LOGS, IDC_GROUPS, IDC_SHARDS, IDC_VERSION (and IDC_CONFIG above);
# for nlst also NLST_DATA, NLST_WORKSPACE (holds manifest/ and logs/), NLST_MANIFEST_ROOT, NLST_GROUPS,
# NLST_SHARDS and NLST_IDC_VERSION. Folder names come from radget (the layout is defined once, in
# src/radget/data/layout.toml); this function only applies the overrides.
load_collection() {
  local resolved
  resolved="$("${RADGET[@]}" info "$COLLECTION" --shell --config "$IDC_CONFIG")" || return 1
  eval "$resolved"
  local version="$COLL_IDC_VERSION"
  if [ "$COLLECTION" = nlst ]; then
    if [ -n "${NLST_WORKSPACE:-}" ]; then
      COLL_MANIFEST_ROOT="$NLST_WORKSPACE/manifest"
      COLL_LOGS="$NLST_WORKSPACE/logs"
    fi
    COLL_DATA="${NLST_DATA:-$COLL_DATA}"
    COLL_MANIFEST_ROOT="${NLST_MANIFEST_ROOT:-$COLL_MANIFEST_ROOT}"
    COLL_GROUPS="${NLST_GROUPS:-$COLL_GROUPS}"
    COLL_SHARDS="${NLST_SHARDS:-$COLL_SHARDS}"
    version="${NLST_IDC_VERSION:-$version}"
  fi
  COLL_DATA="${IDC_DATA:-$COLL_DATA}"
  COLL_MANIFEST_ROOT="${IDC_MANIFEST_ROOT:-$COLL_MANIFEST_ROOT}"
  COLL_LOGS="${IDC_LOGS:-$COLL_LOGS}"
  COLL_GROUPS="${IDC_GROUPS:-$COLL_GROUPS}"
  COLL_SHARDS="${IDC_SHARDS:-$COLL_SHARDS}"
  IDC_VERSION="${IDC_VERSION_GIVEN:-$version}"
  COLL_RELEASE_ARGS=()
  if [ "$COLL_SOURCE" = idc ]; then
    COLL_RELEASE_ARGS=(--release "$IDC_VERSION")
    IDC_WORKERS="${IDC_WORKERS_GIVEN:-32}"
  else
    IDC_WORKERS="$HTTP_WORKERS"
  fi
  # The manifest folder of that release under the (possibly overridden) manifest root, named by radget.
  local placed
  placed="$("${RADGET[@]}" info "$COLLECTION" --shell --config "$IDC_CONFIG" --manifest-root "$COLL_MANIFEST_ROOT" \
    ${COLL_RELEASE_ARGS[@]+"${COLL_RELEASE_ARGS[@]}"})" || return 1
  COLL_MANIFEST="$(eval "$placed"; printf '%s' "$COLL_MANIFEST")"
}
