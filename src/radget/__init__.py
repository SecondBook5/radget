"""radget: efficient retrieval of public medical imaging datasets.

Every command-line module is a function here with the same name and arguments:

    import radget
    radget.search(["lung"], modality="CT")
    radget.info("tcga_luad")
    radget.download("tcga_luad")

`radget catalog <action>` is radget.catalog_<action> (catalog_update, catalog_mine, catalog_promote).
"""

from __future__ import annotations

__version__ = "0.1.0"

from radget.api import (
    catalog_mine,
    catalog_promote,
    catalog_update,
    cite,
    download,
    import_,
    info,
    list_,
    manifest,
    migrate,
    search,
    setup,
    unpack,
    verify,
)
from radget.errors import RadgetError
from radget.source_api import direct, gdc, geo, idc, midrc, pdc, synapse, tcia, zenodo

list = list_  # radget.list mirrors `radget list`; left out of __all__ so `import *` keeps the built-in
globals()["import"] = import_  # `radget import`: getattr(radget, "import") works; in code, radget.import_

__all__ = [
    "RadgetError",
    "__version__",
    "catalog_mine",
    "catalog_promote",
    "catalog_update",
    "cite",
    "direct",
    "download",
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
    "unpack",
    "verify",
    "zenodo",
]
