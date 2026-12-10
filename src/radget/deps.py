"""radget setup: install or check what one source needs, the way `gget setup` does for its modules.

Each source lists the pinned packages it needs beyond radget's own dependencies (they match
requirements.txt) and the checks that show it is ready. Credentials are only checked for presence;
their values are never printed.
"""

from __future__ import annotations

import importlib.util
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

from radget.errors import ConfigError, RadgetError

PACKAGES: dict[str, list[str]] = {
    "idc": ["idc-index==0.13.5", "idc-index-data==25.0.5"],
    "direct": ["gdown==6.5.1"],
    "zenodo": [],
    "midrc": [],
    "tcia": [],
    "synapse": [],
    "geo": [],
    "gdc": [],
    "pdc": [],
}
MODULES = {"idc": ["idc_index"], "direct": ["gdown"]}
ENDPOINTS = {
    "idc": "https://idc-open-data.s3.amazonaws.com/",
    "tcia": "https://services.cancerimagingarchive.net/nbia-api/services/v1/getCollectionValues",
    "synapse": "https://repo-prod.prod.sagebase.org/repo/v1/version",
    "geo": "https://ftp.ncbi.nlm.nih.gov/geo/README.txt",
    "gdc": "https://api.gdc.cancer.gov/status",
    "pdc": "https://pdc.cancer.gov/graphql?query=%7BallPrograms%7Bprogram_id%7D%7D",
    "direct": "https://drive.google.com/",
    "zenodo": "https://zenodo.org/api/records/15373853",  # SynthRAD2025 training data, a registered record
    "midrc": "https://data.midrc.org/user/_status",  # MIDRC's authentication service: "Healthy"
}


def status(source: str) -> dict[str, Any]:
    """What is installed for a source, and what is missing (no network access)."""
    missing = [m for m in MODULES.get(source, []) if importlib.util.find_spec(m) is None]
    out: dict[str, Any] = {"source": source, "packages": PACKAGES[source], "missing_modules": missing}
    if source == "idc":
        s5 = shutil.which("s5cmd") or (Path(sys.executable).parent / "s5cmd")
        out["s5cmd"] = bool(s5 and os.access(s5, os.X_OK))
        if not missing:
            from radget.sources.idc import ANNOTATION_TABLES, client

            c = client()
            out["idc_release"] = str(c.get_idc_version())
            out["annotation_tables"] = {  # fetched by radget find, then read from the disk
                name: bool(c.indices_overview.get(name, {}).get("installed")) for name in ANNOTATION_TABLES
            }
    if source == "tcia":
        out["ascli"] = shutil.which("ascli") is not None  # for IBM Aspera packages only, so radget is ready without
    if source == "synapse":
        out["token_set"] = bool(os.environ.get("SYNAPSE_AUTH_TOKEN", "").strip())
    if source == "midrc":
        where = os.environ.get("MIDRC_CREDENTIALS", "").strip()
        out["credentials_set"] = bool(where) and Path(where).expanduser().is_file()
    out["ready"] = (
        not missing and out.get("s5cmd", True) and out.get("token_set", True) and out.get("credentials_set", True)
    )
    return out


def setup(source: str, check: bool = False, reach: bool = False) -> dict[str, Any]:
    """Install a source's pinned packages into the running Python (unless check), then report its status.

    Args:
        source: idc, tcia, synapse, direct, zenodo, midrc, geo, gdc or pdc.
        check: only report, install nothing.
        reach: also try the source's public endpoint (one small request).
    """
    if source not in PACKAGES:
        raise ConfigError(f"unknown source {source!r}; choose from {', '.join(PACKAGES)}")
    before = status(source)
    if not check and before["missing_modules"]:
        # -P, and the interpreter's own folder: a pip.py in the folder radget runs in is not pip
        cmd = [sys.executable, "-P", "-m", "pip", "install", *PACKAGES[source]]
        if subprocess.run(cmd, check=False, cwd=sys.prefix).returncode != 0:
            raise RadgetError(f"installing {' '.join(PACKAGES[source])} failed; see the pip output above")
    out = status(source)
    if reach:
        from radget import http

        try:
            http.get_text(ENDPOINTS[source], timeout=20, retries=1)
            out["reachable"] = True
        except RadgetError as e:
            out["reachable"] = False
            out["reach_error"] = str(e)
    return out
