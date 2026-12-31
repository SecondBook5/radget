"""radget: efficient retrieval of public medical imaging datasets.

Every command is a function here with the same name and arguments:

    import radget
    radget.search(["lung"], modality="CT")
    radget.find("pediatric CT with hand-drawn thymus contours")
    radget.info("tcga_luad")
    radget.download("tcga_luad")

A command with actions is one function per action: radget cohort create is radget.cohort_create,
radget catalog update is radget.catalog_update, and radget terms draft is radget.terms_draft.
help(radget.api) describes the arguments that many functions share.
"""

from __future__ import annotations

__version__ = "0.4.0"

from radget.api import (
    capabilities,
    catalog_mine,
    catalog_promote,
    catalog_update,
    check,
    cite,
    clinical,
    cohort_create,
    cohort_download,
    cohort_export,
    cohort_list,
    cohort_query,
    cohort_report,
    cohort_show,
    cohort_verify,
    discover,
    download,
    find,
    import_,
    info,
    list_,
    manifest,
    migrate,
    search,
    setup,
    terms_draft,
    terms_promote,
    unpack,
    verify,
)
from radget.api.sources import direct, gdc, geo, idc, midrc, pdc, synapse, tcia, zenodo
from radget.errors import RadgetError

# radget.list mirrors `radget list`. It is left out of __all__ so `import *` keeps the built-in.
list = list_
# import is a Python keyword, so code calls radget.import_. getattr(radget, "import") also works.
globals()["import"] = import_

__all__ = [
    "RadgetError",
    "__version__",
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
    "direct",
    "discover",
    "download",
    "find",
    "gdc",
    "geo",
    "idc",
    "import_",
    "info",
    "manifest",
    "midrc",
    "migrate",
    "pdc",
    "search",
    "setup",
    "synapse",
    "tcia",
    "terms_draft",
    "terms_promote",
    "unpack",
    "verify",
    "zenodo",
]
