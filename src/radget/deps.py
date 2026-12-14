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
    # SynthRAD2025 training data, a registered record.
    "zenodo": "https://zenodo.org/api/records/15373853",
    "midrc": "https://data.midrc.org/user/_status",  # MIDRC's authentication service: "Healthy"
}


def status(source: str) -> dict[str, Any]:
    """What is installed for a source, and what is missing (no network access)."""
    modules = MODULES.get(source, [])
    missing = [name for name in modules if importlib.util.find_spec(name) is None]
    report: dict[str, Any] = {
        "source": source,
        "packages": PACKAGES[source],
        "missing_modules": missing,
    }
    report.update(_source_checks(source, installed=not missing))
    report["ready"] = (
        not missing
        and report.get("s5cmd", True)
        and report.get("token_set", True)
        and report.get("credentials_set", True)
    )
    return report


def _source_checks(source: str, installed: bool) -> dict[str, Any]:
    """What status reports for one source only."""
    if source == "idc":
        return _idc_checks(installed)
    if source == "tcia":
        # ascli is for IBM Aspera packages only, so radget is ready without it.
        return {"ascli": shutil.which("ascli") is not None}
    if source == "synapse":
        return {"token_set": bool(os.environ.get("SYNAPSE_AUTH_TOKEN", "").strip())}
    if source == "midrc":
        where = os.environ.get("MIDRC_CREDENTIALS", "").strip()
        return {"credentials_set": bool(where) and Path(where).expanduser().is_file()}
    return {}


def _idc_checks(installed: bool) -> dict[str, Any]:
    """s5cmd and, when idc-index is installed, its release and annotation tables."""
    s5cmd = shutil.which("s5cmd") or (Path(sys.executable).parent / "s5cmd")
    checks: dict[str, Any] = {"s5cmd": bool(s5cmd and os.access(s5cmd, os.X_OK))}
    if installed:
        from radget.sources.idc_tables import ANNOTATION_TABLES, client

        index = client()
        checks["idc_release"] = str(index.get_idc_version())
        checks["annotation_tables"] = {  # fetched by radget find, then read from the disk
            name: bool(index.indices_overview.get(name, {}).get("installed"))
            for name in ANNOTATION_TABLES
        }
    return checks


def setup(source: str, check: bool = False, reach: bool = False) -> dict[str, Any]:
    """Install a source's pinned packages (unless check), then report its status.

    The packages go into the running Python.

    Args:
        source: idc, tcia, synapse, direct, zenodo, midrc, geo, gdc or pdc.
        check: only report, install nothing.
        reach: also try the source's public endpoint (one small request).

    Returns:
        What status gives, with reachable (and reach_error) when reach is set.

    Raises:
        ConfigError: the source is unknown.
        RadgetError: installing failed.
    """
    if source not in PACKAGES:
        raise ConfigError(f"unknown source {source!r}; choose from {', '.join(PACKAGES)}")
    before = status(source)
    if not check and before["missing_modules"]:
        # -P and cwd keep Python from running a pip.py that lies in the current folder
        command = [sys.executable, "-P", "-m", "pip", "install", *PACKAGES[source]]
        if subprocess.run(command, check=False, cwd=sys.prefix).returncode != 0:
            raise RadgetError(
                f"installing {' '.join(PACKAGES[source])} failed; see the pip output above"
            )
    report = status(source)
    if reach:
        from radget.fetching import http

        try:
            http.get_text(ENDPOINTS[source], timeout=20, retries=1)
            report["reachable"] = True
        except RadgetError as e:
            report["reachable"] = False
            report["reach_error"] = str(e)
    return report
