> Python arguments are equivalent to long-option arguments (`--arg`), unless otherwise specified. Flags are True/False arguments in Python. The manual for any radget module can be called from the command line with `-h` / `--help`. Options shared by every module (`-o`, `--csv`, `-q`, `--root`, `--config`, ...) are shown with examples in [Common options](options.md).

# radget cohort

Choose patients from several datasets by their own records, see what is known about them and what their images weigh, then download only their images.

`radget search` works on datasets: it says which ones are documented to hold survival. `radget cohort` works on patients: it reads the clinical tables and keeps those whose survival is there. It downloads clinical tables when it creates a cohort, never images.

```bash
radget cohort list                                              # the recipes radget ships, and your cohorts
radget cohort create renal-cancer --accept-licence              # clinical tables only
radget cohort report renal-cancer --markdown                    # counts, and the size of the images
radget cohort download renal-cancer --groups ct,seg --accept-licence
radget cohort verify renal-cancer --deep
radget cohort export renal-cancer --format parquet
```

A cohort is a small folder, `<root>/cohorts/<name>/`: its recipe (`cohort.toml`), its lockfile (`cohort.lock.json`), its tables and the manifests of its images. The images stay in the folders of their datasets, so two cohorts share one copy.

radget stops there. Segmentation, radiomics, image conversion and model training belong to other tools.

## What a cohort takes care of

- **A person counts once.** When radget can show that two datasets hold the same person, by a shared id or by a table that a publisher gives, both records get one `person_id`, and the first dataset of the recipe speaks for that person. When an overlap is documented and cannot be resolved, the report says so and nobody is merged. Split your data by `person_id`, never by `patient_id`, or a person can be in both training and test.
- **The disease is each patient's, not the dataset's.** `--disease` takes a patient when their own record shows it: the pathology of a kidney tumour, the biopsy of a prostate, a confirmed cancer in NLST. Where the source says that every patient of a dataset has the disease, that counts for each of them. A dataset that is only known to hold it lets nobody in on that, so the healthy controls of PLC-CECT and the NLST participants without cancer stay out. The report names a dataset that says of none of its patients whether they have it, such as LIDC-IDRI.
- **An exam has a time only where a source publishes one.** `--exam-before treatment` takes exams that are known to be before it, and leaves out those of which nothing is said ([more](#when-an-exam-was-made)).
- **Survival is not pooled.** Each outcome keeps its endpoint and the moment its time starts at. OS from surgery and OS from diagnosis are two rows of the report.
- **A median is a Kaplan-Meier estimate.** The report gives the median time to the event and the median follow-up (reverse Kaplan-Meier), for each outcome of each dataset, over all its patients in the cohort. It gives none over several datasets together, which would describe no population. In the row that sums several datasets each person counts once, so it can be less than the sum. `not reached` means that fewer than half are estimated to have had the event.
- **Every value can be traced.** The `provenance` table gives a value's file, column, original text, change, unit and definition. A value radget has no rule for is missing with the reason `unmapped`, never guessed.
- **A record stands on its own.** A patient is let in on what their record in that dataset shows, never on what the dataset is said to hold, nor on what another dataset knows of the same person.
- **A table must be of the people in the images.** radget compares the sex in the image headers with the one in the clinical table. Where they disagree for more than one patient in ten, the ids do not match, and neither the table nor the molecular cases are used. It can tell only when at least 20 patients have a sex in both and the dataset has men and women: the report says for each dataset what was found, or that nothing could be compared. This is so in Colorectal-Liver-Metastases, whose survival data therefore count for nobody ([its cautions](coverage.md)).
- **A treatment is typed by its agent.** TCGA files bevacizumab under immunotherapy, and some ipilimumab and most sorafenib under chemotherapy. In radget, immunotherapy is what makes the immune system act (checkpoint inhibitors, interferon, interleukin-2, vaccines, BCG); targeted therapy is a kinase inhibitor, another antibody or the like, such as sorafenib and bevacizumab; hormone therapy is endocrine. An agent that radget's table does not list keeps the source's type, so a rare drug can be under the wrong one. A course of several agents gives a row for each type, an ablation is not surgery, and an agent given "or placebo" in a blinded trial is `other`. The source's own words stay beside the type.
- **Nobody disappears.** `cohort_memberships` has every patient that was considered and what each one lacked. A dataset that could not be read stays in the `datasets` table with its reason, and the command ends with status 1.

The [harmonization page](harmonization.md) lists the recipes, the variables and the columns of every table.

## Actions

`list`\
The recipes radget ships and the cohorts under this root.\
Python: `radget.cohort_list()`.

`show NAME`\
A cohort's recipe or one of radget's as a TOML file. Save it, change it, and give it to `create --recipe`.\
Python: `radget.cohort_show(name)`.

`create NAME`\
Build a cohort. A NAME that is one of radget's recipes starts from that recipe; any other name needs `--recipe`, `--datasets`, `--disease` or `--lock`.\
Python: `radget.cohort_create(name)`.

`report NAME`\
What it holds, in counts only: people, exams, modalities, known variables, outcomes with their events, annotations, molecular pairing, download size, access and cautions.\
Python: `radget.cohort_report(name)`.

`download NAME`\
Fetch groups of images for the cohort's patients. A file that this root already has is used again. radget checked it when it arrived; `verify --deep` checks it now.\
Python: `radget.cohort_download(name, groups="ct,seg")`.

`verify NAME`\
Check the cohort's tables, the clinical tables they were made from, and the images. Without `--groups` it checks the groups that were downloaded, also when their files are gone since, and lists the others under `not_downloaded`.\
Python: `radget.cohort_verify(name)`.

`export NAME`\
Copy the tables to a new folder. They hold patient ids: keep them as private as the images.\
Python: `radget.cohort_export(name)`.

`query NAME SQL`\
Run a DuckDB query over the tables. It can read only them. Counts are shown. Rows that name patients (a patient, person, case or sample id) are written to a file with `-o`, which only you can read (mode 600), or shown with `--ids`. A stream or a pipe (`-o /dev/stdout`) is no such file and needs `--ids`.\
Python: `radget.cohort_query(name, sql)`.

## Options of create

**Where the patients come from**\
`--recipe`\
One of radget's recipes, or your own file. Options given with it change it, and its version then ends in `+changed`.

`--datasets`\
Registered ids, comma-separated. The first that has a person speaks for them.

`--disease`\
Patients whose record shows this disease or a narrower one, by any name that [`radget search`](search.md) knows. It looks in the datasets of `--datasets` or of the recipe. When neither names any, it looks in every registered dataset that is documented to hold the disease. `--disease controls` finds the people that a source says do not have the disease it studies.

**What each patient must have**\
`--modality`\
At least one exam of these modalities.

`--require-outcome`\
A known event and a time for each of these endpoints, such as `OS`.

`--require-known`\
A value for each of these variables.

`--where`\
A variable with this value, or one of several: `sex=female`, `tumor_grade=G3|G4`. Can be repeated: conditions on different variables must all hold, and two on one variable count as `a|b`. A number is compared as written (`age_years=60`); for a range, use `query`.\
Python: `where=["tumor_grade=G3|G4"]`.

`--exclude`\
The same, to leave patients out. It adds to what the recipe leaves out already. A patient whose value is missing stays in.

`--treatment`\
At least one treatment of these types on record. A treatment a source does not list is unknown, not absent: TCGA's tables name drugs and radiation, and not the operation.

`--segmentation`\
`any`, or `expert` for one that software alone did not make.

`--min-timepoints`\
Exams on at least this many days.

`--min-phases`\
At least this many different contrast phases, as the series or the dataset's table name them, over all exams of the patient. With `--modality`, only phases of those modalities count. A series called only "post-contrast" is no phase of its own when another one after contrast is named. Many series name none, so this undercounts.

`--exam-before`\
An exam before the `diagnosis` or the `treatment`, as a source published it. The cohort takes only such exams, and the masks made from them. An exam of the same day is neither before nor after. See [when an exam was made](#when-an-exam-was-made).

`--exam-after`\
The same, after it. With `--exam-before` too, each patient has both and the cohort takes both: a baseline and a follow-up.

`--within-days`\
How many days from the event such an exam is at most. With `--modality`, `--min-phases` or `--min-timepoints`, the exams in time must meet those as well.

**Flags**\
`--molecular`\
Open molecular data for the patient.

`--pathology`\
A whole-slide image of the patient.

**How it is built**\
`--lock`\
Rebuild the cohort of this lockfile, from the datasets it names, and say what differs. It carries the recipe, the releases and the checksums, and no patient id, so it can be shared.

`--offline`\
Use only the tables that are here. The image that each mask of an IDC dataset was drawn on (`annotates_series_id`) then stays empty, because that table of IDC is fetched when it is needed.

`--force`\
Replace a cohort of this name. Images stay. A folder that also holds a file of yours, or that is a link, is not replaced.

`--accept-licence`\
Confirm terms that need it (non-commercial, or none stated). Also an option of `download`.

## Options of the other actions

`--markdown`\
`report`: a page to read instead of JSON.

`--groups`\
`download`: the groups to fetch, needed, since slides can be most of the bytes. `verify`: only these groups.

`--limit`\
`download`: the first N objects of each group, to try it.

`--workers`\
`download` and `verify`: how many at once.

`--retries`\
`download`: attempts per object.

`--refetch-mismatched`\
`download`: first remove what the last `verify` found damaged, and download it again. Run `verify --deep` just before: a plain one sees only sizes. With `--limit`, only the objects within the limit.

`--ids`\
`query`: show rows that name patients, on the screen or as the result in Python. Not needed when `-o` names a file.

`--deep`\
`verify`: also check file counts, bytes and checksums.

`--to`\
`export`: the folder to make. Default: `./<name>-<format>`.

`--format`\
`export`: `parquet`, `csv`, or `duckdb` for one database file.

**Results**\
`-o` `--out`\
Path to a file the result is written to instead of standard out.\
Python: `out="path"`.

`-csv` `--csv`\
`list` and `query`, command line only. Returns results in CSV format.

`-q` `--quiet`\
Command line only. No progress information on stderr.\
Python: use `verbose=False`.

### Examples

```bash
# Every registered liver cancer dataset, patients with a CT and known survival
radget cohort create liver-survival --disease liver-cancer --modality CT --require-outcome OS --accept-licence

# Lung cancers of the screening trial, without its healthy participants
radget cohort create screened --datasets nlst --disease "lung cancer"

# Your own choice of datasets, and a segmentation that a person made or corrected
radget cohort create my-kidneys --datasets tcga_kirc,cptac_ccrcc,kits23 --segmentation expert --accept-licence

# CT in the year before the lung cancer was found
radget cohort create nlst-year --datasets nlst --disease "lung cancer" --modality CT \
    --exam-before diagnosis --within-days 365

# A scan before the treatment and one after it
radget cohort create response --datasets hcc_tace_seg,anti_pd_1_lung --modality CT \
    --exam-before treatment --exam-after treatment

# High-grade tumours with a known stage, without stage IV
radget cohort create high-grade --recipe renal-cancer --where 'tumor_grade=G3|G4' --exclude pathological_stage=IV \
    --require-known pathological_stage --accept-licence

# Imaging with molecular data and slides, and immunotherapy or targeted therapy on record
radget cohort create paired --datasets tcga_kirc,tcga_lihc --molecular --pathology \
    --treatment immunotherapy,'targeted therapy'

# Exams on three days or more, with two contrast phases named
radget cohort create followed --recipe longitudinal-oncology --min-timepoints 3 --min-phases 2

# Try the download, then look at what is still missing
radget cohort download renal-cancer --groups ct,seg --limit 1 --workers 4 --retries 2 --accept-licence
radget cohort verify renal-cancer --groups ct --deep --workers 4
radget cohort download renal-cancer --groups ct --refetch-mismatched --accept-licence

# Change a recipe
radget cohort show renal-cancer -o mine.toml
radget cohort create mine --recipe mine.toml --offline --force --accept-licence

# Build a colleague's cohort from their lockfile
radget cohort create theirs --lock cohort.lock.json --accept-licence

# Tables for other tools
radget cohort export renal-cancer --format duckdb --to ~/tables/renal
radget cohort query renal-cancer "SELECT time_origin, count(*) AS people, sum(event::INT) AS deaths
    FROM outcomes JOIN patients USING (dataset_id, patient_id, person_id)
    WHERE endpoint = 'OS' AND speaks_for_person GROUP BY time_origin" --csv

# Rows that name patients: into a file that only you can read, or on the screen when you ask
radget cohort query renal-cancer "SELECT * FROM outcomes" --csv -o outcomes.csv
radget cohort query renal-cancer "SELECT patient_id, unmet FROM cohort_memberships WHERE NOT included" --ids
```
```python
# Python
import radget

radget.cohort_create("renal-cancer", accept_licence=True)
report = radget.cohort_report("renal-cancer")
people = radget.cohort_query(
    "renal-cancer",
    "SELECT person_id, event, time_days FROM outcomes JOIN patients USING (dataset_id, patient_id, person_id) "
    "WHERE endpoint = 'OS' AND time_origin = 'surgery' AND speaks_for_person",
    ids=True,  # the rows name patients
)
```

A person in two datasets has a row for each. `speaks_for_person` keeps the one of the first dataset, so that nobody counts twice.

A `verify` after `--limit` ends with status 1 and most objects missing. That is expected: `complete` counts what arrived.

## On a Slurm cluster

`create` reads clinical tables only: minutes, and a short job. `download` can be terabytes. Run each in a job of its own from the checkout, a pilot first ([cluster guide](slurm.md#cohorts)):

```bash
REPO="$PWD"; source config.sh      # RADGET runs this checkout's radget with the environment's Python
srun -p cpushort --time=01:00:00 --mem=16G "${RADGET[@]}" cohort create renal-cancer --accept-licence
srun -p cpushort --time=01:00:00 --cpus-per-task=8 --mem=16G \
  "${RADGET[@]}" cohort download renal-cancer --groups ct --limit 5 --accept-licence
sbatch -p cpu --time=2-00:00:00 --cpus-per-task=16 --mem=32G --wrap \
  "$(printf '%q ' "${RADGET[@]}") cohort download renal-cancer --groups ct,seg --accept-licence"
```

## When an exam was made

`studies` and `series` say for each exam how many days it was from the diagnosis and from the treatment (`days_from_diagnosis`, below 0 when the exam came first), on which side (`side_of_diagnosis`), and who says so (`timing_source`). Three kinds of evidence count:

- the days that TCIA publishes with each exam. `create` asks TCIA once and keeps the answer in the dataset's `links/` folder: delete `links/tcia_*.csv` there to ask again
- the days of NLST's screening rounds and of its diagnoses, from the trial's participant table
- what a source says of all its patients, such as "preoperative CT". Then only the side is known, and the greatest distance where the source gives one

[The harmonization page](harmonization.md#when-exams-were-made) lists them. An exam that none of them places meets no criterion on time: TCGA publishes nothing of the kind.

## Analyse with care

- A cohort of several datasets is not a random sample. Scanners, years, countries and the reasons for imaging differ, and a model can learn the dataset instead of the disease. Keep `dataset_id` in the analysis.
- The report repeats each dataset's own cautions, for example that KiTS23 measures survival from surgery.
- Two datasets can have the same person and not both be right: a death in one before the day the other last saw them alive, or another sex. The report says for how many (`with_contradicting_records`). A death in only the dataset that followed them longer is no contradiction (`with_an_event_in_the_longer_follow_up_only`). In both cases the first dataset of the recipe speaks, so put the one with the longer follow-up first.
- The report gives a median only when at least five people had the event (for the follow-up: were censored). With fewer it could be one person's own time, and the report says `too few`.
- NLST counts a lung cancer found at any time of the trial, which can be years after the CT. `--exam-before diagnosis --within-days 365` keeps the CTs of the year before it.
- "Before treatment" is before the treatment that the dataset is about. Some patients had another one earlier, and few sources say who.
- An exam that two datasets both publish counts in each. People count once.
- `patients_considered` of a dataset are all it has a record of, also those with slides or molecular data only.
- Count events, not patients, when you judge whether a survival analysis is feasible.
- Cite every dataset: `radget cite <dataset>` for each row of the `datasets` table.
