# Package data

| File | What it is | Licence |
|---|---|---|
| `datasets.toml` | The dataset registry: sources, groups, licences, citations, companions | BSD 2-Clause (radget) |
| `diseases.toml` | The diseases that `radget search --disease` and the registry name, with their wider terms and synonyms | BSD 2-Clause (radget) |
| `evidence.csv` | What `radget check` found when a maintainer last ran it on a dataset: counts, sizes and results, never a file name or an id | BSD 2-Clause (radget) |
| `references.toml` | The publications `radget cite` cites, one record each, checked against PubMed or Crossref | BSD 2-Clause (radget) |
| `harmonization.toml` | How the columns of published clinical tables become the common variables of `radget cohort`, versioned (see docs/harmonization.md) | BSD 2-Clause (radget) |
| `recipes/*.toml` | The cohort recipes radget ships: which datasets, and what each patient must have | BSD 2-Clause (radget) |
| `layout.toml` | The on-disk layout of every dataset (see docs/layout.md) | BSD 2-Clause (radget) |
| `radiology_db.csv` | Catalog of 468 public radiology datasets, unchanged from radiology_dataset_db (Pachter Lab, commit 865cb16) | BSD 2-Clause, Copyright (c) 2026, Pachter Lab (see NOTICE) |
| `radiology_db.lock.json` | The upstream commit, sha256, size and row count of `radiology_db.csv` (written by `radget catalog update --execute`) | BSD 2-Clause (radget) |
| `radiology_db_additions.csv` | Catalog rows in the same columns, reviewed and added with `radget catalog promote` | BSD 2-Clause (radget) |
| `radiology_db_rejected.csv` | The PubMed ids and titles of the papers a reviewer rejected with `radget catalog promote`; never searched | BSD 2-Clause (radget) |
| `nlst_tcia_files.tsv` | sha256 and size pins of the NLST files TCIA carries and IDC does not | BSD 2-Clause (radget) |
| `idc_terms.tsv` | The term table behind `radget find`: every term of IDC v25's annotation tables (SEG segment types, SEG anatomic regions, RTSTRUCT ROI names) with the structure it denotes, its organ, kind and NCI Thesaurus code, how it was drafted and who accepted it | CC BY 4.0, derived from the NCI Thesaurus 26.11e; the IDC terms are from idc-index-data 25.0.5 (MIT) (see NOTICE) |
| `idc_term_synonyms.tsv` | The words that name each structure of the term table: NCI Thesaurus names and synonyms (origin `ncit:<code>`) and the few a reviewer added (origin `radget`) | CC BY 4.0, derived from the NCI Thesaurus 26.11e, for the `ncit:` rows (see NOTICE); BSD 2-Clause (radget) for the others |
| `idc_term_patterns.toml` | The patterns of IDC terms that a reviewer accepts once for every term they match (EAY131's `1 - LIVER - 1` lesions and their seed points) | BSD 2-Clause (radget), except one NCI Thesaurus name and code (Neoplasm, C3262; CC BY 4.0, see NOTICE) |
| `idc_terms.lock.json` | What the term table was built from: the idc-index-data release, the sha256 and size of IDC's three annotation tables, the NCI Thesaurus release with its file name, sha256 and size (written by `radget terms promote --execute`) | BSD 2-Clause (radget) |
| `find_words.toml` | The words `radget find` reads besides structure names (age, method, sex, contrast, lesion and histology words, filler, words with several meanings, spellings), reviewed by a person | BSD 2-Clause (radget) |

The term table (`idc_terms.tsv`, `idc_term_synonyms.tsv`, `idc_terms.lock.json`, and the acceptance lines of `idc_term_patterns.toml`) changes only through `radget terms promote --execute`, never by hand. At a new IDC release a maintainer runs `radget terms draft review.tsv` (a review file of every term the table does not accept yet, drafted from the NCI Thesaurus), fills in its `accept` column, checks it with `radget terms promote review.tsv`, writes the files with `radget terms promote review.tsv --reviewer <name> --execute`, and commits them. The lock pins idc-index-data and the NCI Thesaurus release the table was built from (see docs/terms.md).

The NCI Thesaurus names and codes in `idc_terms.tsv` and `idc_term_synonyms.tsv` are derived from release 26.11e of the NCI Thesaurus, produced by the Enterprise Vocabulary Services group of the Center for Biomedical Informatics and Information Technology, National Cancer Institute, and released under the Creative Commons Attribution 4.0 International licence (CC BY 4.0, https://creativecommons.org/licenses/by/4.0/legalcode). They are not the NCI Thesaurus, and the National Cancer Institute does not endorse them or radget. NOTICE says what radget changed.

None of these files holds patient identifiers.
