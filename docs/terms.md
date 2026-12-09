> Python arguments are equivalent to long-option arguments (`--arg`), unless otherwise specified. Flags are True/False arguments in Python. The manual for any radget module can be called from the command line with `-h` / `--help`. Options shared by every module (`-o`, `--csv`, `-q`, `--root`, `--config`, ...) are shown with examples in [Common options](options.md).

# radget terms

Keep the term table behind [`radget find`](find.md) current, at each IDC release. The table says what each term of IDC's annotation tables denotes (a SEG segment type, a SEG anatomic region or an RTSTRUCT ROI name, verbatim): the standard structure, its organ, its kind (organ or part of one, lesion, target volume, point, phantom, other), its NCI Thesaurus code, how the mapping was drafted, and who accepted it. `draft` proposes a mapping for every term not yet accepted and writes the proposals to a new review file for a person; it changes nothing in radget. `promote` checks the reviewed file and, with `--execute`, writes the table, its synonyms and its lock.

These commands are for radget's maintainers. They need the `terms` extra, which adds RapidFuzz: `pip install -e ".[terms]"` in a clone of radget. `--semantic` needs the `semantic` extra instead, which adds transformers and PyTorch to RapidFuzz: `pip install -e ".[semantic]"`.

In Python, `radget terms <action>` is `radget.terms_<action>`.\
Return format: JSON (command line) or a dict (Python).

## radget terms draft

Read IDC's annotation tables (`seg_index`, `rtstruct_index`, `contrast_index`) at the installed idc-index-data release, fetch the NCI Thesaurus, and write one row for every IDC term that the bundled term table does not accept already, with what it may denote and how that was drafted. Before the first table is built there is no bundled table, and every term is drafted. IDC's tables are downloaded once, as for `radget find`; the NCI Thesaurus is downloaded on every run.

**How a term is drafted.** By the first of these that applies; `drafted_by` says which.

1. `ncit_exact`: the term, ignoring case, is a name or synonym of an NCI Thesaurus concept (`Thymus`: Thymus Gland, C12433). When it names several concepts, those it is the preferred name of win, then those it is a synonym of, then those whose display name it is (so `Liver` is the liver, C12392, not Liver Flavor, C73399, whose synonym it is); when several are left, all their codes are listed in `ncit`, separated by `|`, and the first is drafted (`Mass` names a finding, C34808, and a conceptual entity, C43246).
2. `pattern:<name>`: the term matches a pattern of `data/idc_term_patterns.toml`, which gives its structure, NCI Thesaurus code and kind, and the part of it that names its site. Two patterns cover 1,021 of the 1,671 RTSTRUCT ROI names of IDC v25, most of them EAY131's tumour annotations: `site_numbered` (`1 - LIVER - 1`, `LT LUNG - 2`: a lesion, structure Neoplasm, C3262, whose organ is read from the site) and `seed_point` (`1 - LIVER - 1 - SEED POINT`: a point placed on such a lesion, structure Seed point, with no NCI Thesaurus code, as the NCI Thesaurus has no concept for it).
3. `fuzzy`: the closest name, by RapidFuzz's WRatio score of 90 or more (out of 100), among the names of the concepts of a known kind (see Kind). Names shorter than four characters are left out: RapidFuzz scores any of them 90 inside a longer term that holds it (`0`, a synonym of a stage 0 cancer, in `cork_03`).
4. `sapbert`, with `--semantic` only: for the terms nothing above matched, the nearest of those names by the cosine similarity of their SapBERT embeddings (`cambridgeltl/SapBERT-from-PubMedBERT-fulltext`, the last layer's [CLS] vector, as its model card computes it). The model (Apache-2.0) is downloaded from Hugging Face on the first run and runs on the CPU.

Otherwise `drafted_by` is empty. Concepts of the NCI Thesaurus's experimental organisms (the descendants of Experimental Organism Anatomical Concept, C22188, and Experimental Organism Diagnosis, C22187: mouse and rat anatomy, animal neoplasms) are never drafted, nor are retired or obsolete concepts.

**What SapBERT added in the first build.** For the first table (IDC v25, NCI Thesaurus 26.11e), SapBERT drafted 383 terms that nothing else matched, and only 3 of those drafts were usable as drafted (`Left rib`, `Right rib` and `Skin1`). The others were wrong: names of gross tumour volumes were drafted as ribs, and a phantom's material as Dermis. The table holds 79 accepted rows drafted by SapBERT: those 3, and 76 gross tumour volumes whose wrong drafts the reviewer rewrote to Gross Target Volume. `--semantic` is therefore optional, and its drafts need the same review as any other.

**Kind.** From the drafted concept's semantic type: Body Part, Organ, or Organ Component; Anatomical Structure; Tissue; Body Location or Region; and Body Space or Junction give `organ`, and Neoplastic Process gives `lesion`. Every other semantic type (Finding, Conceptual Entity, Quantitative Concept, ...) gives none: the reviewer chooses. A pattern gives its own kind.

**Organ.** The longest organ name the term holds as whole words (for a pattern, the site it names), other than a name of the drafted concept itself: `Hemangioma of liver` lies in the Liver, and `Left adrenal gland` is part of the Adrenal Gland. An organ name is a name or synonym, of three characters or more, of a concept of kind organ, or a synonym in the bundled table of one of its organs; two-letter names are left out, as they are abbreviations that terms use for something else (`LT`, a synonym of Left Thigh, in `Lt Parotid`). A structure of kind organ with no other organ in its name is its own organ (`Thymus`: Thymus Gland). Two organs that tie for the longest name leave `organ` empty. The NCI Thesaurus's part-of relations are not in its FLAT file, so the organ of a part comes from its name, and the reviewer checks it: in IDC v25, `Spinal cord` holds `Cord` and `Adrenal gland` holds `Gland`.

**Accepted automatically.** A row drafted by `ncit_exact` is accepted without a person, and its `accept` cell says `auto`, when it names one concept, the concept's kind is known, and its organ is sure: a structure of kind organ whose name holds no other organ name (`Liver`, but not `Left adrenal gland`, a part, whose organ the reviewer checks), or a lesion whose name holds at most one (`Hemangioma of liver`). Every other row leaves `accept` empty for the reviewer.

**The review file.** Tab-separated, UTF-8 with a byte-order mark (by which spreadsheets know it is UTF-8); a cell that a spreadsheet would run as a formula (one that starts with `=`, `+`, `-`, `@`, a tab or a carriage return) is written with a `'` before it, which `promote` takes off again. It starts with one row per pattern (`source` is `pattern`, `term` the pattern's name, `structure`, `kind` and `ncit` what it gives, `organ` the regex group of its site), on which a reviewer accepts the pattern once for every row it drafted; then one row per term, sorted by kind (organ, lesion, target, point, phantom, other, none), organ and term. The columns:

| Column | |
|---|---|
| `source` | `seg_type` (a SEG segment type), `seg_region` (a SEG anatomic region), `rtstruct` (an RTSTRUCT ROI name) or `pattern` |
| `term` | IDC's term, verbatim |
| `collections` | up to three IDC collections that use the term, most series first |
| `series` | the annotation series that use it |
| `structure` | the drafted concept's display name (else its preferred name) |
| `organ` | the organ it is, or lies in (see Organ) |
| `kind` | `organ`, `lesion`, `target`, `point`, `phantom`, `other`, or empty |
| `ncit` | the NCI Thesaurus code; several, separated by vertical bars, when the term names several concepts equally |
| `drafted_by` | `ncit_exact`, `pattern:<name>`, `fuzzy`, `sapbert`, or empty |
| `score` | `fuzzy`: RapidFuzz's score (0 to 100); `sapbert`: the cosine similarity (up to 1) |
| `accept` | `auto`, or empty for the reviewer, who writes `yes`, `no` or leaves it empty (see [promote](#radget-terms-promote)) |

A provenance record with the same name and `.json` is written next to it: the idc-index-data release, the sha256 and size of each of IDC's three tables, the NCI Thesaurus release with its file name, URL, sha256 and size, the counts, and the time. Neither file is ever overwritten.

**Where the NCI Thesaurus comes from.** The FLAT file of the release named by `--ncit` (checked 2026-12-08): `https://evs.nci.nih.gov/ftp1/NCI_Thesaurus/Thesaurus_<version>.FLAT.zip` for the current release, else the release's folder in the archive (`archive/<version>_Release/` for this year's, `archive/<year>/<version>_Release/` for earlier years'). `latest` is the version on the first line of the folder's `ReadMe.txt`. Nothing is fetched from a host other than `evs.nci.nih.gov`, redirects included. The file goes to a temporary folder and is removed once read; its sha256 is in the provenance record. The NCI Thesaurus is released by the National Cancer Institute under the Creative Commons Attribution 4.0 licence (CC BY 4.0).

**Positional argument**\
`review`\
The review file to write, e.g. `terms.tsv` (it must not exist).

**Optional arguments**\
`--ncit`\
The NCI Thesaurus release to draft from, such as `26.11e`, or `latest` (default: `latest`).

`-o` `--out`\
Path to a file the result is written to instead of standard out.\
Python: `out="path"`.

**Flags**\
`--semantic`\
Also draft with SapBERT the terms that no exact name, pattern or close name matched (needs `pip install -e ".[semantic]"`).\
Python: `semantic=True`.

`-q` `--quiet`\
Command line only. No progress information on stderr.\
Python: use `verbose=False`.

### Examples

```bash
radget terms draft terms.tsv                              # every term not yet accepted, from the latest release
radget terms draft terms_26.11e.tsv --ncit 26.11e         # from one release of the NCI Thesaurus
radget terms draft terms_sapbert.tsv --semantic -o draft.json -q   # SapBERT too; keep the counts
```
```python
# Python
import radget

radget.terms_draft("terms.tsv")
radget.terms_draft("terms_26.11e.tsv", ncit="26.11e")
radget.terms_draft("terms_sapbert.tsv", semantic=True, out="draft.json", verbose=False)
```
&rarr; Returns `{"review", "provenance", "terms", "already_accepted", "drafted_by", "kind", "accepted_automatically", "semantic", "idc_index_data", "idc_tables", "ncit": {"version", "file", "url", "sha256", "bytes"}, "radget", "repo_commit", "created_utc"}`: `drafted_by` and `kind` count the term rows by each value (`none` for an empty cell).

## radget terms promote

Check the rows a person reviewed in a review file of [`radget terms draft`](#radget-terms-draft) and show what the term table would become; with `--execute`, write it. The review is in the `accept` column:

- `yes`: accepted as the row stands (structure, organ, kind and code, as the reviewer left them);
- `auto`: accepted without a person, as draft marked it (an exact NCI Thesaurus name); only a row drafted by `ncit_exact` may say it;
- `no`: rejected; the term is written unaccepted, its structure, organ, kind and code cleared, and `drafted_by` kept;
- empty: pending; the term is written unaccepted, with its drafted mapping.

`yes` on a pattern's row accepts the pattern and every row it drafted (`drafted_by` is `pattern:<name>`), except a row whose own `accept` is `no`. Such a row must keep the pattern's structure, kind and code; its organ may be corrected. Write `yes` on the row itself to accept it with other values. A row accepted by a person records the `--reviewer` name and today's UTC date in `accepted_by` and `accepted_on`; an automatic one records `ncit_exact` and the date. `--execute` always needs `--reviewer`, even when every accepted row is automatic.

Every term row of the review file is written to the table, accepted or not, so that `radget find --exact` reaches every term. A row of the review file takes the place of the table's row for the same term; the table's other rows stay as they were. A row nobody accepted is reached only by its own text (`radget find --exact`), and may leave its structure, organ and kind empty.

Before anything is written, every row must pass:

- the `source` is `seg_type`, `seg_region`, `rtstruct` or `pattern`, and `accept` is `yes`, `no`, `auto` or empty (a pattern's: `yes`, `no` or empty);
- the term is one of IDC's, in the tables the review was drafted from, and appears once (a term changed in a spreadsheet is caught here);
- a kind, when given, is one of `organ`, `lesion`, `target`, `point`, `phantom`, `other`;
- an accepted row has a structure and a kind; its organ, when given, is the structure of an accepted organ row (in the review file or the table); it names one NCI Thesaurus code at most, a concept of the release the review was drafted from.

**The synonyms** that `radget find` reads words through are rebuilt from the NCI Thesaurus: each accepted structure is named by its concept's display name, preferred name and synonyms. Synonyms added by a person (origin `radget`) stay, and win: an NCI Thesaurus name that would give one of them to another structure is left out. So is an NCI Thesaurus name that two structures share. Names are compared ignoring case, structures as the table spells them (`Gross tumor volume` and `Gross Tumor Volume` are two structures). Each name left out is listed in `synonyms_left_out`, with the structures it would name and the one `kept` (empty when none is). Two synonyms added by a person that give one name to two structures, or a row of the synonyms file with an empty cell or an unknown origin, are problems, by the synonyms file's line.

**The lock** records the idc-index-data release, the sha256 and size of IDC's three tables, the NCI Thesaurus release with its file name, sha256 and size, all as the review's provenance record has them, and the time. A review drafted from other IDC tables than the ones on this machine, or from an NCI Thesaurus file that is no longer the same, is refused: run `radget terms draft` again. The NCI Thesaurus release is downloaded again on every run, as for `draft`.

**The patterns file.** For each pattern accepted, `--execute` writes the reviewer and the date into the pattern's `accepted_by` and `accepted_on` lines of `data/idc_term_patterns.toml`; nothing else in the file changes.

Without `--execute` it only shows what would be accepted and every problem, by the review file's line. With `--execute`, one problem stops it and nothing is written. It writes files in radget's source (`src/radget/data/`), so it runs only from a clone of the radget repository (`pip install -e .`), whose changes are committed and released; an installed copy refuses it, as the next upgrade would replace its files. Without `--execute` it runs in any copy. The review file is never changed.

**Positional argument**\
`review`\
The review file, e.g. `terms.tsv`, with its provenance record (`terms.json`) beside it.

**Optional arguments**\
`--reviewer`\
The name recorded as who accepted the rows (needed with `--execute`).

`-o` `--out`\
Path to a file the result is written to instead of standard out.\
Python: `out="path"`.

**Flags**\
`--execute`\
Write the term table, its synonyms and its lock, and record the accepted patterns (default: only show what would be accepted).\
Python: `execute=True`.

`-q` `--quiet`\
Command line only. No progress information on stderr.\
Python: use `verbose=False`.

### Examples

```bash
radget terms promote terms.tsv                                  # what would be accepted, and any problems
radget terms promote terms.tsv --reviewer "A. Reviewer" --execute   # write the table
radget find --exact "SEED POINT"                                # every term, reviewed or not, by its own text
```
```python
# Python
import radget

radget.terms_promote("terms.tsv")
radget.terms_promote("terms.tsv", reviewer="A. Reviewer", execute=True)
```
&rarr; Returns `{"review", "rows", "to_accept": [{"line", "source", "structure", "organ", "kind", "accept"}], "pending", "rejected", "kept", "patterns_accepted", "synonyms", "synonyms_left_out": [{"synonym", "structures", "kept"}], "problems", "applied"}`: `rows` counts the review file's term rows; `to_accept` lists the rows accepted, with how (`yes`, `auto` or `pattern:<name>`); `kept` counts the table's rows that the review file does not name; `synonyms` counts the synonyms the file would hold.

# References

If you use `radget terms` in a publication, please cite:

- Book AJ. radget: efficient retrieval of public medical imaging datasets (version 0.1.0). https://github.com/SecondBook5/radget
- The NCI Imaging Data Commons, whose annotation tables (IDC v25, idc-index-data 25.0.5) the terms come from: Fedorov A, et al. National Cancer Institute Imaging Data Commons: Toward Transparency, Reproducibility, and Scalability in Imaging Artificial Intelligence. *Radiographics*. 2023;43(12):e230180. doi:10.1148/rg.230180. PMID: 37999984.
- The NCI Thesaurus, release 26.11e, from which radget's term table is derived: Sioutos N, de Coronado S, Haber MW, Hartel FW, Shaiu WL, Wright LW. NCI Thesaurus: a semantic model integrating cancer-related clinical and molecular information. *J Biomed Inform*. 2007;40(1):30-43. doi:10.1016/j.jbi.2006.02.013. PMID: 16697710. The NCI Thesaurus is produced by the Enterprise Vocabulary Services group of the Center for Biomedical Informatics and Information Technology, National Cancer Institute, and released under the Creative Commons Attribution 4.0 International licence (CC BY 4.0; [terms of use](https://evs.nci.nih.gov/ftp1/NCI_Thesaurus/ThesaurusTermsofUse.htm)). radget's term table is derived from it; the table is not the NCI Thesaurus, and the National Cancer Institute does not endorse it (see `NOTICE`).
- RapidFuzz, which scores the close names (`fuzzy`): https://github.com/rapidfuzz/RapidFuzz, MIT licence (Copyright (c) 2020-present Max Bachmann, Copyright (c) 2011 Adam Cohen).
- With `--semantic`, SapBERT: Liu F, Shareghi E, Meng Z, Basaldella M, Collier N. Self-Alignment Pretraining for Biomedical Entity Representations. In: *Proceedings of the 2021 Conference of the North American Chapter of the Association for Computational Linguistics: Human Language Technologies*. Association for Computational Linguistics; 2021:4228-4238. https://doi.org/10.18653/v1/2021.naacl-main.334. The model `cambridgeltl/SapBERT-from-PubMedBERT-fulltext` is under the Apache-2.0 licence.
