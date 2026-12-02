# Package data

| File | What it is | Licence |
|---|---|---|
| `datasets.toml` | The dataset registry: sources, groups, licences, citations, companions | BSD 2-Clause (radget) |
| `layout.toml` | The on-disk layout of every dataset (see docs/layout.md) | BSD 2-Clause (radget) |
| `radiology_db.csv` | Catalog of 468 public radiology datasets, unchanged from radiology_dataset_db (Pachter Lab, commit 865cb16) | BSD 2-Clause, Copyright (c) 2026, Pachter Lab (see NOTICE) |
| `radiology_db.lock.json` | The upstream commit, sha256, size and row count of `radiology_db.csv` (written by `radget catalog update --execute`) | BSD 2-Clause (radget) |
| `radiology_db_additions.csv` | Catalog rows in the same columns, reviewed and added with `radget catalog promote` | BSD 2-Clause (radget) |
| `radiology_db_rejected.csv` | The PubMed ids and titles of the papers a reviewer rejected with `radget catalog promote`; never searched | BSD 2-Clause (radget) |
| `nlst_tcia_files.tsv` | sha256 and size pins of the NLST files TCIA carries and IDC does not | BSD 2-Clause (radget) |

None of these files holds patient identifiers.
