# Troubleshooting

What radget says when it stops, and what to do then.

- **"Permission denied (<folder>); set RADGET_ROOT or pass --root":** the cohort root cannot be written. It is `~/radget_data` unless `RADGET_ROOT`, `--root` or a site file names another folder.
- **"fit no group":** the source holds something the registry entry does not list (a new modality or analysis result); decide where it belongs, then add it to a group.
- **A shard "does not match the sha256 in summary.json":** the manifest changed while a download used it; rebuild on purpose with `--force`, then rerun.
- **Failed objects** are listed in `ledger/shard_NNN.failed.tsv`; rerunning retries them, and finished objects are never fetched again. An access refusal (HTTP 401 or 403) stops the shard at once.
- **"need your explicit confirmation":** the dataset's licence is non-commercial or not stated; read it (`radget info <dataset>`), then rerun with `--accept-licence` (Slurm: `IDC_ACCEPT_LICENCE=1`) if your use complies.

More on running under Slurm: [docs/slurm.md](slurm.md).
