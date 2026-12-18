"""radget: efficient retrieval of public medical imaging datasets.

Every command is a function here with the same name and arguments:

    import radget
    radget.search(["lung"], modality="CT")
    radget.find("pediatric CT with hand-drawn thymus contours")
    radget.info("tcga_luad")
    radget.download("tcga_luad")

radget catalog <action> is radget.catalog_<action> (catalog_update, catalog_mine and
catalog_promote), and radget terms <action> is radget.terms_<action> (terms_draft and
terms_promote). help(radget.api) describes the arguments that many functions share.
"""

from __future__ import annotations

__version__ = "0.3.1"

from radget.api import (
    catalog_mine,
    catalog_promote,
    catalog_update,
    cite,
    clinical,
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
    "catalog_mine",
    "catalog_promote",
    "catalog_update",
    "cite",
    "clinical",
    "direct",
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
