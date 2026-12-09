# radget

`radget` is a free, open-source command-line tool and Python package that enables efficient retrieval of public medical imaging datasets. `radget` consists of separate but interoperable modules, each designed to find, download, verify or cite one dataset source in a single line of code.

radget's design follows [gget](https://github.com/scverse/gget), developed by Laura Luebbert in the lab of Lior Pachter; these pages follow the format of gget's manual. We thank Dr. Lior Pachter for the inspiration.

If you use radget in a publication, please cite it, and the datasets you download (`radget cite <dataset>`):

```
Book AJ. radget: efficient retrieval of public medical imaging datasets (version 0.1.0). Memorial Sloan Kettering Cancer Center, Advanced Computing and Oncology Lab. 2026. https://github.com/SecondBook5/radget
```

`radget cite` prints this citation (`--format bibtex` for BibTeX), together with gget's: Luebbert L, Pachter L. Efficient querying of genomic reference databases with gget. *Bioinformatics*. 2023;39(1):btac836. [doi:10.1093/bioinformatics/btac836](https://doi.org/10.1093/bioinformatics/btac836). PMID: 36610989.

## Modules

| Find and describe | Fetch and check | Sources |
|---|---|---|
| [search](search.md): datasets by keyword, modality and region | [manifest](manifest.md): the pinned list of what to fetch | [idc](idc.md): NCI Imaging Data Commons |
| [find](find.md): IDC collections by annotated structure, method, age and contrast | [download](download.md): resumable, checked, read-only | [tcia](tcia.md): The Cancer Imaging Archive |
| [catalog](catalog.md): update, mine and promote the search catalog | [verify](verify.md): file counts, bytes and checksums | [synapse](synapse.md): Synapse (token) |
| [terms](terms.md): draft and promote find's term table (maintainers) | [import](import.md): a file you downloaded yourself, pinned | [direct](direct.md): pinned archives, Google Drive |
| [info](info.md): the dataset card | [unpack](unpack.md): a checked archive, into a new folder | [zenodo](zenodo.md): one version of a Zenodo record |
| [list](list.md): registered datasets | [migrate](migrate.md): older layouts into the standard one | [midrc](midrc.md): MIDRC data commons, by object id (API key) |
| [cite](cite.md): citations and licences | | [geo](geo.md) · [gdc](gdc.md) · [pdc](pdc.md): molecular companions |
| [setup](setup.md): what a source needs | | |

Every module is also a Python function with the same name and arguments (`radget catalog <action>` is `radget.catalog_<action>`, and `radget terms <action>` is `radget.terms_<action>`). Results are JSON on the command line (CSV with `--csv`) and DataFrames or dicts in Python. The options every module shares are on one page: [Common options](options.md).

## Guides

- [Registered datasets](datasets.md): every one, with its source and licence.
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
radget manifest rider_lung_ct                         # the pinned list of its series (seconds)
radget download rider_lung_ct --limit 5               # a pilot: 5 of its 936 series (43 GB in all)
radget verify rider_lung_ct                           # counts what is there: 5 of 936 series after the pilot
radget cite rider_lung_ct --format bibtex             # citations and licences
```
