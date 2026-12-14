> Python arguments are equivalent to long-option arguments (`--arg`), unless otherwise specified. Flags are True/False arguments in Python. The manual for any radget module can be called from the command line with `-h` / `--help`. Options shared by every module (`-o`, `--csv`, `-q`, `--root`, `--config`, ...) are shown with examples in [Common options](options.md).

# radget catalog

Keep the catalog behind [`radget search`](search.md) current. The catalog is two files in the package's `data/` folder: `radiology_db.csv`, the Pachter Lab's [radiology_dataset_db](https://github.com/pachterlab/radiology_dataset_db) catalog, unchanged, at the commit that `radiology_db.lock.json` records with the file's sha256; and `radiology_db_additions.csv`, rows in the same columns that a person reviewed and added. The papers a person rejected are listed apart, by PubMed id, in `radiology_db_rejected.csv`, which search never reads. `update` and `promote` show what they would change and change nothing without `--execute`; `mine` writes only a new review file and its provenance record. With `--execute`, `update` and `promote` change files in radget's source (`src/radget/data/`), so they run only from a clone of the radget repository (`pip install -e .`), whose changes are committed and released; an installed copy refuses them, as the next upgrade would replace its files. Without `--execute` they run in any copy. The workflow is in [Keeping the catalog current](search.md#keeping-the-catalog-current).

In Python, `radget catalog <action>` is `radget.catalog_<action>`.\
Return format: JSON (command line) or a dict (Python).

## radget catalog update

Fetch `data/radiology_db.csv` of radiology_dataset_db as of a commit, tag or branch, check that `radget search` can read it, and show what would change against the bundled file. The commit recorded is the one that last changed the file as of that reference (GitHub REST API, `GET /repos/pachterlab/radiology_dataset_db/commits?path=data/radiology_db.csv&sha=<ref>`); the file comes from `raw.githubusercontent.com` at that commit. A reference other than `latest` must lead to a commit on the history of upstream's default branch (`GET /repos/pachterlab/radiology_dataset_db/compare/<commit>...<default branch>`): GitHub serves the commits of every fork through the parent repository's URLs, and radget takes the catalog only from commits the Pachter Lab merged. Changes are listed by dataset name: rows added, rows removed, and rows whose cells differ (with the columns that differ).

With `--execute`, the file replaces the bundled one and the lock records its commit, date, sha256, size and row count. It is refused when a column `radget search` reads is missing, when `pmid` or `paper_year` is not a whole number in every row, when `verified` holds anything but 1, 0 or nothing, when a name is missing or repeated, when the repository's licence at that commit is not BSD 2-Clause, when its licence text (copyright line included) is not the one `NOTICE` reproduces, when a promoted row of another paper has the name of one of the file's rows, or when a row the registry links to (`catalog` in `datasets.toml`, upstream's rows and the promoted ones together) is gone. A promoted row whose paper the new file has is superseded: it is listed in `superseded_additions` and leaves `radiology_db_additions.csv` with the update, so that no paper has two rows. After it, name the new commit in `NOTICE` and `src/radget/data/README.md`, and the new row count in `README.md`, `docs/search.md` and `src/radget/data/README.md` (the result's `next` says which); the test suite fails until they agree with the lock. When the licence text has changed, reproduce the new one in `NOTICE` and `src/radget/curation/pubmed.py` first, then run the update again.

GitHub answers 60 API requests an hour from one address without a token, and everyone behind that address (a cluster's login nodes, an institutional network) shares them; an update makes two (four with `--ref`). With a token in the `GITHUB_TOKEN` or `GH_TOKEN` environment variable (no scope is needed: the repository is public), the limit is 5,000 an hour. The token is sent to `api.github.com` only, never to `raw.githubusercontent.com` or to a redirect target, and is never written to a file or a log.

**Optional arguments**\
`--ref`\
A commit, tag or branch of radiology_dataset_db, or `latest` (default: `latest`, its default branch).

`--config`\
Another registry file, whose catalog links (`catalog` in `datasets.toml`) must keep their rows.

`-o` `--out`\
Path to a file the result is written to instead of standard out.\
Python: `out="path"`.

**Flags**\
`--execute`\
Replace the bundled catalog and its lock (default: only show the changes).\
Python: `execute=True`.

`-q` `--quiet`\
Command line only. No progress information on stderr.\
Python: use `verbose=False`.

### Examples

```bash
radget catalog update                              # what the latest upstream file would change
radget catalog update --ref 865cb16                # the file as of a commit (the bundled one)
radget catalog update --ref latest --execute -o update.json   # replace it, and keep the report
```
```python
# Python
import radget

radget.catalog_update()
radget.catalog_update(ref="865cb16")
radget.catalog_update(ref="latest", execute=True, out="update.json")
```
&rarr; Returns `{"repository", "ref", "commit", "committed", "licence", "sha256", "bytes", "rows", "bundled": {"commit", "sha256", "rows"}, "unchanged", "problems", "superseded_additions", "registry_links_lost", "changes": {"rows_before", "rows_after", "added", "removed", "changed", "changed_columns", "columns_added", "columns_removed"}, "applied"}`, and `next` after a write that changed the commit or the row count.

## radget catalog mine

Search PubMed for dataset papers the catalog lacks and write them to a new review file; nothing is added to the catalog. This is the part of radiology_dataset_db's pipeline that runs without a language model (`radget/curation/pubmed.py`, adapted from its code under the BSD 2-Clause License; see NOTICE):

1. **Search.** The PubMed query that built the catalog (or `--query`), through NCBI E-utilities (`esearch`), optionally limited to publication dates (`--mindate`, `--maxdate`). PubMed returns at most 10,000 ids per search: a wider search stops and asks for dates or `--limit`.
2. **New papers only.** Papers whose PubMed id is in the catalog already, or that a reviewer rejected before (`radiology_db_rejected.csv`), are left out, and so are papers with the title of a catalog row, ignoring case (upstream compared titles exactly).
3. **Citations.** NIH iCite gives each paper's citation count and year. A paper needs at least `--min-citations` citations unless it is from the last `--grace-years` years; a paper iCite does not know yet is kept (as upstream does).
4. **PubMed fields.** `efetch` gives the title, DOI, year, authors, journal and MeSH terms, and the query terms each paper matches (`pubmed_matches`, `mesh_terms_in_pubmed_matches`), exactly as the catalog's own rows were built; markup in titles and abstracts (`<i>`, `<sub>`, MathML) is kept as Biopython keeps it. A paper without a title or an abstract is left out, as upstream left it out before its first language-model step.
5. **A dataset link.** The URLs, DOIs (other than the paper's own), Synapse ids and GEO series that the title or abstract names go to `candidate_links`; the first one radget can fetch from (TCIA, Synapse, GEO, Zenodo), else the first one, is proposed as `dataset_link`, with the radget source in `radget_source`.
6. **Link check.** Each proposed link is asked once (HEAD, then GET; any status below 400 counts as working) and the answer goes to `link_works`. Only http(s) links are asked whose host resolves, when it is asked, to public addresses alone, and a redirect is followed only to such a host: a link to this machine or a private network, in whatever form (`127.1`, `0x7f000001`, a name that resolves to `127.0.0.1`), is not asked and its `link_works` stays empty. The address the connection reaches is checked too, before anything is sent, as a name can resolve to another one by then (behind a proxy, only the proxy's address is reached, so that check is left out).

The review file has the catalog's columns, then `radget_source`, `candidate_links` and `abstract`, one row per candidate, most cited first. The columns the upstream pipeline fills in with a language model, reading only the title and abstract, stay empty for you: `name`, `num_images`, `num_patients`, `modalities`, `body_regions`, `additional_data` and `dataset_is_available`; so does `verified`. The file is UTF-8 with a byte-order mark, by which spreadsheets know to read it as UTF-8; save it as CSV UTF-8 after the review (`radget catalog promote` stops with a message on a file in another encoding). A cell that a spreadsheet would run as a formula (one that starts with `=`, `+`, `-`, `@`, a tab or a carriage return) is written with a `'` before it, which `promote` takes off again. A provenance record with the same name and `.json` (query, dates, counts, versions, the catalog's commit, the time) is written next to it. Neither file is ever overwritten.

Every E-utilities request names radget as the tool and carries no e-mail address or other personal detail. Requests are spaced to stay under NCBI's limit of three a second; with an API key in the `NCBI_API_KEY` environment variable, ten. The key is sent to NCBI only, and is never written to a file or a log.

**Positional argument**\
`review`\
The review file to write, e.g. `candidates.csv` (it must not exist).

**Optional arguments**\
`--query`\
A PubMed query (default: the one radiology_dataset_db built the catalog with). `pubmed_matches` is filled in only for queries of the same shape: parenthesized OR blocks joined by AND, every term ending in `[MeSH]`, `[ti]` or `[tiab]`, and an optional NOT clause at the end.

`--mindate`\
Earliest publication date: `YYYY`, `YYYY/MM` or `YYYY/MM/DD`.

`--maxdate`\
Latest publication date (default with `--mindate`: today).

`--min-citations`\
Citations a paper older than the grace period needs (default 25, as upstream). `0` keeps every paper.

`--grace-years`\
Papers from this many years back, or newer, need no citations (default 1: this year and last).

`--limit`\
Pilot: only the first N papers PubMed returns (1 or more).

`-w` `--workers`\
Links checked in parallel (default 8; 1 or more).

`-o` `--out`\
Path to a file the result is written to instead of standard out.\
Python: `out="path"`.

**Flags**\
`--no-check-links`\
Do not ask the proposed dataset links whether they answer (`link_works` stays empty).\
Python: `check_links=False`.

`-q` `--quiet`\
Command line only. No progress information on stderr.\
Python: use `verbose=False`.

### Examples

```bash
radget catalog mine candidates.csv                                   # the whole query (over 4,000 papers)
radget catalog mine new_2026.csv --mindate 2026/03/29 --workers 16   # only papers since the bundled catalog
radget catalog mine pilot.csv --limit 20 --no-check-links           # a quick look
radget catalog mine lung.csv --query '(dataset[ti] OR database[ti]) AND (lung[tiab] OR "Lung Neoplasms"[MeSH])' --maxdate 2025
radget catalog mine all_cited.csv --min-citations 0 --grace-years 0 --mindate 2024
```
```python
# Python
import radget

radget.catalog_mine("candidates.csv")
radget.catalog_mine("new_2026.csv", mindate="2026/03/29", workers=16)
radget.catalog_mine("pilot.csv", limit=20, check_links=False)
```
&rarr; Returns `{"review", "provenance", "query", "mindate", "maxdate", "matched", "returned", "in_catalog", "rejected_before", "below_citations", "same_title_in_catalog", "no_title_or_abstract", "candidates", "with_link", "links_working", "links_not_working", "min_citations", "grace_years", "ncbi_api_key", "catalog_commit", "radget", "repo_commit", "created_utc"}` (`ncbi_api_key` says whether a key was used, never the key).

**What is not ported.** The upstream pipeline's three language-model steps (does the paper create a dataset; the dataset's name, sizes, modalities, body regions, extra data and link; is it public) run Qwen2.5-7B-Instruct on a GPU through vLLM, and their answers may differ from run to run, so a person fills in those fields instead. Full text (PubMed Central, Unpaywall) is not read, as upstream does not read it either. The `verified` column was set by hand upstream, and is set by hand here.

## radget catalog promote

Add the rows a person reviewed in a review file (the file [`radget catalog mine`](#radget-catalog-mine) writes, or any CSV file with the catalog's columns) to the catalog. A row is reviewed when its `verified` cell is `1` (a public dataset, its fields checked) or `0` (rejected); rows with an empty `verified` cell are pending and stay out. A rejected row needs only `pmid` and `paper_title`: its PubMed id, title, the reason in `Comments` and the date go to `radiology_db_rejected.csv`, which search never reads and `radget catalog mine` reads so that the paper is not proposed again. A row with `verified` 1 goes to `radiology_db_additions.csv`; before it is added, `name`, `pmid`, `paper_title` and `paper_year` must be filled in; `modalities`, `body_regions` and `additional_data` may hold only the catalog's values (CT, MRI, X-ray, US, PET; brain, chest, abdomen, pelvis, limbs; reports, captions, segmentation, genomics, histology, VQA), comma-separated; `num_images` and `num_patients` must be whole numbers or empty; `dataset_link` an http(s) URL or empty; `link_works` and `dataset_is_available` TRUE, FALSE or empty. No two rows of the catalog may share a name. A paper the catalog already has, or that was rejected before, is skipped. Without `--execute` it only lists what would be added and every problem, by line. With `--execute`, one problem stops it and nothing is added. The review file itself is never changed.

**Positional argument**\
`review`\
The review file, e.g. `candidates.csv`.

**Optional arguments**\
`-o` `--out`\
Path to a file the result is written to instead of standard out.\
Python: `out="path"`.

**Flags**\
`--execute`\
Add the reviewed rows (default: only show what would be added).\
Python: `execute=True`.

`-q` `--quiet`\
Command line only. No progress information on stderr.\
Python: use `verbose=False`.

### Examples

```bash
radget catalog promote candidates.csv                 # what would be added, and any problems
radget catalog promote candidates.csv --execute       # add them
radget search --verified -o verified.csv --csv        # the promoted rows show with catalog "radget"
```
```python
# Python
import radget

radget.catalog_promote("candidates.csv")
radget.catalog_promote("candidates.csv", execute=True)
```
&rarr; Returns `{"review", "rows", "pending", "to_add": [{"name", "pmid"}], "to_reject": [{"pmid", "paper_title"}], "already_in_catalog", "already_rejected", "problems", "applied"}`.

# References

If you use `radget catalog` in a publication, please cite:

- Book AJ. radget: efficient retrieval of public medical imaging datasets (version 0.3.1). https://github.com/SecondBook5/radget
- The catalog: radiology_dataset_db, Pachter Lab (BSD 2-Clause), https://github.com/pachterlab/radiology_dataset_db
