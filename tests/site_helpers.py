"""A made-up site file for tests: what a cluster keeps outside the repository (docs/slurm.md).

It stands for a site that downloaded NLST before radget had one layout, and so keeps NLST's folders where they
are; every path is invented.
"""

import os
from pathlib import Path

DRIVE = "C:" if os.name == "nt" else ""  # on Windows an absolute path names its drive
ROOT = f"{DRIVE}/cluster/lab/cohorts"
NLST = f"{DRIVE}/cluster/lab/nlst"
SITE = f"""
[defaults]
root = "{ROOT}"

[datasets.nlst]
layout = "legacy_nlst"

[datasets.nlst.legacy]
data_root = "{NLST}/inputs/dicom"
manifest_root = "{NLST}/manifest"
logs = "{NLST}/logs"
"""


def write(path: Path, text: str = SITE) -> Path:
    """Write the site file; returns its path."""
    path.write_text(text, encoding="utf-8")
    return path
