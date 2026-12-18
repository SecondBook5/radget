"""The Python API: one function per command, with the command line's arguments.

Table results are DataFrames and run results are dicts. Progress lines go to stderr, and every
function raises RadgetError with a clear message. All the functions are also in radget.

- datasets: manifest, download, verify, migrate, setup, import_, unpack, clinical
- lookup: search, find, info, list and cite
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

from radget.api.curation import (
    catalog_mine,
    catalog_promote,
    catalog_update,
    terms_draft,
    terms_promote,
)
from radget.api.datasets import (
    clinical,
    download,
    import_,
    manifest,
    migrate,
    setup,
    unpack,
    verify,
)
from radget.api.lookup import cite, find, info, list_, search, shell

__all__ = [
    "catalog_mine",
    "catalog_promote",
    "catalog_update",
    "cite",
    "clinical",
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
