#!/usr/bin/env bash
# Submit one step for one dataset of the registry, with the job name, log folder and (for the download)
# array size that dataset needs. Run on the login node from anywhere. Arguments after the step go to sbatch
# and override the job script's #SBATCH lines (for example --partition=cpushort --time=02:00:00); an
# --array given there replaces the full array (for example --array=3,17).
#   bash slurm/submit.sh <dataset> manifest     build its manifest (IDC_FORCE=1 to rebuild)
#   bash slurm/submit.sh <dataset> download     one array task per shard of the built manifest
#   bash slurm/submit.sh <dataset> verify       every object exists (IDC_DEEP=1: counts + bytes, or checksums)
#   bash slurm/submit.sh <dataset> companions   its companions (GEO, GDC, PDC, TCIA pages) and link tables
#   bash slurm/submit.sh all manifest           a manifest job for every IDC dataset that has none yet
#   bash slurm/submit.sh list                   the registered datasets
set -euo pipefail
REPO="$(cd "$(dirname "$0")/.." && pwd)"
export IDC_REPO="$REPO"
source "$REPO/config.sh"
[ -x "$IDC_PY" ] || { echo "no $IDC_PY: run slurm/setup_env.sh first"; exit 1; }
datasets() {  # [source]: registered dataset ids, one per line
  "${RADGET[@]}" list -q --csv --config "$IDC_CONFIG" ${1:+--source "$1"} | tail -n +2 | cut -d, -f1
}
if [ "${1:-}" = list ]; then datasets; exit 0; fi
[ $# -ge 2 ] || { sed -n '2,11p' "$0"; exit 2; }
target="$1"; step="$2"; shift 2

submit() {  # <dataset> <step> [sbatch options...]
  local c="$1" s="$2"; shift 2
  export COLLECTION="$c"
  load_collection
  local opts=(--job-name="${c}_${s}") script summary n arg
  case "$s" in
    manifest)   opts+=(--output="$COLL_LOGS/%x_%j.out"); script=build_manifest.sbatch ;;
    verify)     opts+=(--output="$COLL_LOGS/%x_%j.out"); script=verify.sbatch ;;
    companions) opts+=(--output="$COLL_LOGS/%x_%j.out"); script=companions.sbatch ;;
    download)
      summary="$COLL_MANIFEST/summary.json"
      [ -f "$summary" ] || { echo "no $summary: bash slurm/submit.sh $c manifest first"; exit 1; }
      n=$("$IDC_PY" -I -c 'import json, sys; n = json.load(open(sys.argv[1])).get("shards")
print(n if type(n) is int and n > 0 else "")' "$summary")
      # checked before $(( )), where bash would run a command that the value holds
      [[ $n =~ ^[1-9][0-9]*$ ]] || { echo "$summary gives no shard count" >&2; exit 1; }
      opts+=(--output="$COLL_LOGS/%x_%A_%a.out")
      for arg in "$@"; do  # an --array on the command line replaces the one computed here
        case "$arg" in --array*|-a) n="";; esac
      done
      [ -z "$n" ] || opts+=(--array="0-$((n - 1))%$IDC_THROTTLE")
      script=download.sbatch ;;
    *) echo "unknown step '$s': manifest, download, verify or companions"; exit 2 ;;
  esac
  mkdir -p "$COLL_LOGS"
  echo "$c $s: data $COLL_DATA, manifest $COLL_MANIFEST, logs $COLL_LOGS"
  sbatch "${opts[@]}" "$@" "$REPO/slurm/$script"
}

if [ "$target" != all ]; then
  submit "$target" "$step" "$@"
  exit 0
fi
[ "$step" = manifest ] || { echo "'all' only builds manifests; submit downloads one dataset at a time"; exit 2; }
[ -z "$IDC_FORCE" ] || { echo "IDC_FORCE with 'all' would rebuild every manifest; rebuild one dataset at a time"; exit 2; }
[ -z "${IDC_DATA:-}${IDC_MANIFEST_ROOT:-}${IDC_LOGS:-}${IDC_GROUPS:-}${IDC_SHARDS:-}" ] || {
  echo "IDC_DATA, IDC_MANIFEST_ROOT, IDC_LOGS, IDC_GROUPS and IDC_SHARDS apply to one dataset; unset them for 'all'"
  exit 2; }
for c in $(datasets idc); do
  COLLECTION="$c"; load_collection
  if [ -f "$COLL_MANIFEST/summary.json" ]; then
    echo "$c: manifest exists ($COLL_MANIFEST), skipped"
  else
    submit "$c" manifest "$@"
  fi
done
