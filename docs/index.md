# radget

`radget` is a free, open-source command-line tool and Python package that enables efficient retrieval of public medical imaging datasets. `radget` consists of separate but interoperable modules, each designed to find, download, verify or cite one dataset source in a single line of code.

radget's design follows [gget](https://github.com/scverse/gget), developed by Laura Luebbert in the lab of Lior Pachter; these pages follow the format of gget's manual. We thank Dr. Lior Pachter for the inspiration.

![radget's modules, each with one command, its Python form and what it returns](figures/overview.svg)

If you use radget in a publication, please cite it, and the datasets you download (`radget cite <dataset>`):

```
Book AJ. radget: efficient retrieval of public medical imaging datasets (version 0.4.0). Memorial Sloan Kettering Cancer Center, Advanced Computing and Oncology Lab. 2026. https://github.com/SecondBook5/radget
```

`radget cite` prints this citation (`--format bibtex` for BibTeX), together with gget's: Luebbert L, Pachter L. Efficient querying of genomic reference databases with gget. *Bioinformatics*. 2023;39(1):btac836. [doi:10.1093/bioinformatics/btac836](https://doi.org/10.1093/bioinformatics/btac836). PMID: 36610989.

## What do you want to do?

| Question | Module |
|---|---|
| Which registered or published datasets match my topic? | [`radget search`](search.md) |
| Which IDC collections have this structure annotated? | [`radget find`](find.md) |
| What is in this dataset, under which licence? | [`radget info`](info.md) |
| Which datasets can radget fetch by name? | [`radget list`](list.md) |
| What does a whole repository hold, registered or not? | [`radget discover`](discover.md) |
| What does radget support for each dataset, as a table? | [`radget capabilities`](capabilities.md) |
| How do I cite what I used? | [`radget cite`](cite.md) |

| Fetch and check | Module |
|---|---|
| Get a dataset | [`radget download`](download.md) |
| See exactly what a download would fetch | [`radget manifest`](manifest.md) |
| Is everything here, and unchanged? | [`radget verify`](verify.md) |
| Does a dataset's source still answer as registered? | [`radget check`](check.md) |
| I downloaded a file myself; take it in | [`radget import`](import.md) |
| Open an archive safely | [`radget unpack`](unpack.md) |
| Open a dataset's clinical tables | [`radget clinical`](clinical.md) |
| Move an older download into the standard layout | [`radget migrate`](migrate.md) |

| Build a cohort | Module |
|---|---|
| Which patients have what I need, over several datasets? | [`radget cohort create`](cohort.md) |
| How many people, events and gigabytes is that? | [`radget cohort report`](cohort.md) |
| Get only their images | [`radget cohort download`](cohort.md) |

| Go to one source | Module |
|---|---|
| NCI Imaging Data Commons | [`radget idc`](idc.md) |
| The Cancer Imaging Archive | [`radget tcia`](tcia.md) |
| Synapse (token) | [`radget synapse`](synapse.md) |
| A Zenodo record | [`radget zenodo`](zenodo.md) |
| MIDRC data commons (API key) | [`radget midrc`](midrc.md) |
| A pinned archive or Google Drive file | [`radget direct`](direct.md) |
| Files on Hugging Face, GitHub, S3 or a web address | [a hosted dataset](hosted.md) |
| Data that only its owner gives out | [an authorized dataset](authorized.md) |
| The same patients' molecular data | [`radget geo`](geo.md), [`radget gdc`](gdc.md), [`radget pdc`](pdc.md) |

| Set up and maintain | Module |
|---|---|
| What does a source need installed? | [`radget setup`](setup.md) |
| Keep the search catalog current | [`radget catalog`](catalog.md) |
| Keep `find`'s term table current (maintainers) | [`radget terms`](terms.md) |

Every module is also a Python function with the same name and arguments (`radget catalog <action>` is `radget.catalog_<action>`, and `radget terms <action>` is `radget.terms_<action>`). Results are JSON on the command line (CSV with `--csv`) and DataFrames or dicts in Python. The options every module shares are on one page: [Common options](options.md).

## Guides

- [Registered datasets](datasets.md): every one, with its source and licence. [What each holds](coverage.md): diseases, annotations, clinical tables, outcomes. [Sizes and terms](selected_datasets.md) of those asked for most.
- [Scope and limits](scope.md): what radget leaves to you or to other tools.
- [Troubleshooting](troubleshooting.md): what radget says when it stops, and what to do then.
- [Recipes, variables and tables](harmonization.md): what `radget cohort` works with.
- [On-disk layout](layout.md): one structure for every dataset and source.
- [Running on a Slurm cluster](slurm.md): the Slurm wrappers, a cluster's own settings, settings for one run, troubleshooting.
- [TCGA and CPTAC cohorts](tcga_cptac.md): all 46 cohorts, where each part comes from, and what is not fetched.
- [NLST](nlst.md): the annotation sets, the files TCIA has and IDC lacks, and the legacy layout of a site that downloaded it early.
- [Design and validation](design.md): what radget does, why its downloads can be trusted, how it was tested, how fast it is.

## Quick start

```bash
export RADGET_ROOT=~/radget_data                      # where datasets land
radget search lung --modality CT                      # find datasets (registry and literature catalog)
radget info nsclc_radiogenomics                       # the dataset card
radget download rider_lung_ct --limit 5               # a pilot: 5 of its 936 series (43 GB in all), each checked
radget verify rider_lung_ct                           # counts what is there: 5 of 936 series after the pilot
radget cite rider_lung_ct --format bibtex             # citations and licences
```
