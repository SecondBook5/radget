"""The Python API: one function per command, with the command line's arguments.

Table results are DataFrames and run results are dicts. Progress lines go to stderr, and every
function raises RadgetError with a clear message. All the functions are also in radget.

- datasets: manifest, download, verify, migrate and setup
- files: import_, unpack and clinical
- lookup: search, find, info, list and cite
- repositories: discover, capabilities and check
- cohorts: cohort_create, cohort_list and cohort_show
- cohort_contents: cohort_report, cohort_query, cohort_download, cohort_verify and cohort_export
- curation: the maintainers' catalog and term tools
- sources, tcia_sources, molecular: one function per source

Arguments that many functions take:

    root           cohort root (default: RADGET_ROOT, else the registry's)
    data_root      images folder instead of the layout's
    manifest_root  manifests folder instead of the layout's
    config         another registry file
    out            also save the result to this file (JSON; a table saved as .csv is CSV)
    json           return a table as a list of dicts instead of a DataFrame
    verbose        print progress lines

The source functions (idc, tcia, synapse, direct, zenodo, midrc, geo, gdc and pdc) also share:

    download       fetch into the standard layout, not only list
    dataset_id     folder name under the root (default: <source>_<accession>)

A source function returns what the source holds, as a table, and out saves that table. With
download it returns the dataset id and the results of manifest, download and verify, and out is
not used.
"""

from radget.api.cohort_contents import (
    cohort_download,
    cohort_export,
    cohort_query,
    cohort_report,
    cohort_verify,
)
from radget.api.cohorts import cohort_create, cohort_list, cohort_show
from radget.api.curation import (
    catalog_mine,
    catalog_promote,
    catalog_update,
    terms_draft,
    terms_promote,
)
from radget.api.datasets import download, manifest, migrate, setup, verify
from radget.api.files import clinical, import_, unpack
from radget.api.lookup import cite, find, info, list_, search, shell
from radget.api.repositories import capabilities, check, discover

__all__ = [
    "capabilities",
    "catalog_mine",
    "catalog_promote",
    "catalog_update",
    "check",
    "cite",
    "clinical",
    "cohort_create",
    "cohort_download",
    "cohort_export",
    "cohort_list",
    "cohort_query",
    "cohort_report",
    "cohort_show",
    "cohort_verify",
    "discover",
    "download",
    "find",
    "import_",
    "info",
    "list_",
    "manifest",
    "migrate",
    "search",
    "setup",
    "shell",
    "terms_draft",
    "terms_promote",
    "unpack",
    "verify",
]
