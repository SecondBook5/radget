# Contributing to radget

Thank you for helping. This page holds the repository's conventions; it applies to every change, whoever or whatever writes it.

## Layout

```
src/radget/            the package: one module per concern (about 500 lines at most)
  cli/                 the command line: the parser and output; one module of commands per group
  api/                 the Python API, one function per command: datasets, files, cohorts, lookup, curation,
                       and the sources (sources, tcia_sources, molecular, adhoc for on-the-fly datasets)
  cohort/              a dataset's folders: pipeline (manifest, download, verify), dataset_manifests,
                       manifests, layout, card, links, licences, check (radget check), imports,
                       folder_import (what an owner gave out), reuse (one copy of a file two datasets
                       have), archives, extract (safe ZIP), clinical, clinical_build and
                       clinical_unpack (the clinical folder), migration
  assembly/            radget cohort: vocabulary, harmonize (published tables to common variables),
                       published and spreadsheet (read them), clinical_tables, holdings (what each
                       dataset has), timing (when exams were made), records (what each patient has),
                       people (who is the same person), recipes, selection, build, schema, store,
                       create, survival, report and materialize
  fetching/            fetch and check each object: transfer, placement, ledger, refetch,
                       locking, verification, http, partial_file, aspera
  discovery/           radget search (catalog, search_options, facts_filter, diseases), radget
                       capabilities and discover (capabilities, collections) and radget find
                       (series_kinds, annotation_search, annotation_sql, find_filters, words, clauses,
                       vocabulary)
  curation/            maintainers' tools: the catalog (catalog_updates, catalog_checks,
                       catalog_promotion, catalog_mining, pubmed) and the term table (term_drafting,
                       term_matching, term_promotion, term_rows, term_synonyms, ncit)
  registry/            datasets.toml, read and checked
  sources/             one module per source: idc, tcia, synapse, direct, zenodo, midrc, geo, gdc,
                       pdc, tcia_files, tcia_aspera, hosted (any host in sources/hosts: Hugging
                       Face, GitHub, open S3 buckets, Zenodo, https), authorized and manual; helpers
                       common, idc_tables, idc_excerpt, idc_transfers, tcia_series, tcia_nlst and tcia_site
  citations.py         radget cite (the records are in data/references.toml)
  errors.py, output.py, provenance.py, hashing.py, parallel.py, deps.py   small shared helpers
  data/                datasets.toml, diseases.toml, analysis_results.toml, harmonization.toml, recipes/, layout.toml,
                       references.toml, evidence.csv (what radget check last found), the catalog (its lock, its
                       additions), NLST's TCIA pins, radget find's term table and word lists
tests/                 pytest; synthetic fixtures only
docs/                  one page per module and the common options, plus layout, IRIS, NLST, design
.github/               CI
local/                 one site's own settings (its folders, its env); a site adds it to its own copy,
                       radget has none
slurm/, config.sh      the IRIS wrappers
examples/              a runnable synthetic example
skills/radget/         the radget skill (SKILL.md, references/slurm.md); tests/test_skill.py keeps it
                       in step
```

`cli` calls `api`, which does its work through `cohort`, `discovery` and `curation`; those use `fetching`, `sources` and `registry` underneath. Sources never import `cohort.pipeline` or the API; what differs between sources is declared in each source module (`pinned_release`, `FETCHED`, `LINKS`; see `sources/__init__.py`), never tested by name in the pipeline.

## Development

```bash
python -m venv .venv && . .venv/bin/activate
pip install --require-hashes -r requirements.lock && pip install --no-deps -e .
pip install pre-commit==4.7.0 && pre-commit install      # pre-commit, commit-msg and pre-push hooks
ruff check . && ruff format --check . && mypy && pytest
python examples/synthetic_dataset.py
```

The privacy guards in `.pre-commit-config.yaml` run the `repo-guards` command. Until repo-guards is published, install it once into an environment of its own that is on your `PATH` (for example `pipx install <path to a repo_guards clone>`); without it, commits stop with "Executable `repo-guards` not found". CI runs every other hook.

- **Short and plain.** Lint holds lines to 100 characters and rejects long or complex functions; split them by what they do rather than silencing the rule. Comments say why, without dates or history.
- **Tests first.** New behaviour comes with tests; a refactor starts with a golden test of current behaviour. One commit either moves code or changes behaviour, never both.
- **Golden files** (`tests/golden/`) pin the IDC and NLST formats that downloaded NLST on IRIS. Rewrite them (`WRITE_GOLDEN=1 pytest ...`) only for a deliberate format change, and say so in the commit and the CHANGELOG.
- **No network in tests.** Sources are tested against `tests/http_fakes.py` (and `tests/test_http.py` against a server on localhost), the made-up IDC index in `tests/fake_index.py`, and recorded API answers in `tests/fixtures/` (Zenodo records; PubMed and iCite answers, see `tests/fixtures/pubmed/README.md`; answers of TCIA's site API, see `tests/fixtures/tcia/README.md`; all trimmed to the fields radget reads). Checks against the real IDC index run only with `IDC_REAL_INDEX=1`, against the live Zenodo API (the registered records, unchanged) only with `RADGET_LIVE_ZENODO=1`, against TCIA's live site API (every registered page still holds exactly its pinned files and, where `ascli` is installed, its IBM Aspera packages) only with `RADGET_LIVE_TCIA=1`, a small real download from every provider that needs no account only with `RADGET_LIVE_DOWNLOADS=1` (about 200 MB; `tests/test_live_acquisitions.py`), and against the live MIDRC commons (a token, one known object, a signed URL and a ranged read of its first bytes) only with `RADGET_LIVE_MIDRC=1` and `MIDRC_CREDENTIALS`.
- **Docs follow the parser.** `tests/test_docs.py` fails when an option is undocumented or has no worked example (shared options: `docs/options.md`), when a page is missing from the navigation, or when a public page names a site path.
- **New sources and endpoints** are checked against the provider's current documentation before any code is written; never guess an endpoint. What cannot be verified is written down for the maintainers' release checklist, never assumed.
- **Citations** are added to `src/radget/data/references.toml` only after checking them in PubMed (or Crossref when PubMed does not index the paper).
- **An entry is not an integration.** A new dataset is done when `radget check <id> --companions` passes against the live source and its rows are in `src/radget/data/evidence.csv` (the output of `--csv`), or when its files come through `radget import` and the entry says how to get them. A dataset on a host radget already reads needs an entry only ([docs/hosted.md](docs/hosted.md)). After any change to the registry run `python docs/tables.py`, which writes `docs/datasets.md` and `docs/coverage.md`.
- **Harmonization** (`src/radget/data/harmonization.toml`) is written from the published table itself and its data dictionary, never from memory. A value or time origin that the source does not define stays unmapped or "not stated". A change that alters a harmonized value needs a new `version`, and a mapped endpoint needs the same endpoint in the dataset's `facts`. Recipes (`src/radget/data/recipes/`) are versioned the same way. Run `python docs/tables.py` after changing either.
- **Facts say what a source says.** The `facts` of an entry (diseases, counts with their units, annotations, outcomes with their time origin, overlaps) are read from the dataset's own record, paper or tables. What it does not say is left out. `everyone_has` needs the source to say so of every patient: a screening trial, a set with controls or benign tumours, or one of people examined on suspicion does not have it. An overlap is `verified` only when ids or values were compared, and both datasets name it.
- **Registry entries are read, not remembered.** A licence, citation, DOI, GDC project or filter, PDC study or pinned file enters `datasets.toml` from the source's own record on the day it is written (the IDC index, TCIA's citation record, a Zenodo record, the GDC, the PDC), and the commit says how each kind of value was read. A script that drafts entries from those records is a throwaway and is not committed; every draft is read before it is.
- **The catalog** changes only through `radget catalog update --execute` (then name the new commit and row count where its `next` says; the tests check them against the lock) and `radget catalog promote --execute`, never by editing `radiology_db.csv`, `radiology_db_additions.csv` or `radiology_db_rejected.csv`. Like the upstream file, the two files promote writes hold only PubMed fields and a reviewer's cells, and are excluded from the identifier and attribution guards (their PubMed ids look MRN-shaped, and some paper titles look like attribution labels).
- **The term table** behind `radget find` (`idc_terms.tsv`, `idc_term_synonyms.tsv`, `idc_terms.lock.json` and the acceptance lines of `idc_term_patterns.toml`) changes only through `radget terms promote --execute`, never by editing the files. At a new IDC release: `radget terms draft review.tsv` (needs `pip install -e ".[terms]"`; add `--semantic` only to look at SapBERT's drafts, which need the same review), fill in the `accept` column, `radget terms promote review.tsv` to see what would be accepted and every problem, then `radget terms promote review.tsv --reviewer <name> --execute`, and commit the files with the lock. Every accepted row is reviewed by a person, or is an exact NCI Thesaurus name that `draft` marks `auto`. The lock pins idc-index-data and the NCI Thesaurus release; `NOTICE`, `src/radget/data/README.md` and `docs/terms.md` name that release (CC BY 4.0), so change them with it. The word lists in `find_words.toml` are edited by hand, reviewed, and tested in `tests/test_words.py`.

## Privacy and safety rules

- No patient identifiers in git, logs or stdout. Reports carry counts only. Tests use made-up identifiers (`FAKE-...`, UIDs under `1.2.3.4`).
- Identifier-bearing names never become paths: folders are named by object ids (IDC UUIDs, Synapse ids, GDC/PDC file ids, uuid5 of TCIA SeriesInstanceUIDs). The private mapping lives only in manifests, link tables and the tables of cohorts (mode 600), which are git-ignored and stay on the cluster. `radget cohort query` shows rows that name patients only when asked (`--ids`).
- Tokens come only from environment variables (`SYNAPSE_AUTH_TOKEN`, `GITHUB_TOKEN` or `GH_TOKEN`, `NCBI_API_KEY`, and `MIDRC_CREDENTIALS`, the path of a key file whose key and tokens are never shown); never write, log or echo them.
- Controlled-access data is out of scope and refused, as are restricted Zenodo records. Data under a non-commercial or unstated licence is fetched only after an explicit confirmation (`confirm` in the registry), which the dataset card records.
- Files from unvetted shares (a personal Google Drive link) are never fetched by radget: the owner downloads them and runs `radget import`. Archives are never unpacked automatically; `radget unpack` refuses unsafe member paths.
- Tools never delete source data or overwrite finished downloads; destructive or moving actions (`radget migrate --execute`) need an explicit request and leave a record.
- No medical images or arrays in git; the pre-commit guards block them, along with identifiers, private paths and secrets. Never bypass the guards with `--no-verify`.
- On IRIS nothing heavy runs on the login node; use the Slurm wrappers with generous `--mem` and `--time`, pilot first, and check jobs with `sacct`.

## Commits and pull requests

- Small, logical commits with imperative subjects ("Add the PDC source", "Fix ..."), and a body that says why.
- Credit only human authors: no assistant attribution, tool banners or co-author trailers naming a tool. Assistant instruction files are not committed.
- Pull requests describe what changed, how it was tested (paste the test, lint and type-check output), and any change to formats or folders.
