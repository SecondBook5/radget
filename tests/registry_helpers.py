"""Small registries for tests: a header plus dataset tables, written to a temporary file."""

import textwrap
from pathlib import Path

HEADER = """
schema_version = 1
[defaults]
root = "{root}"
shards = 1
[releases]
idc = "v25"
"""

LUNGFAKE = """
[datasets.lungfake]
title = "Lung fake"
summary = "A made-up collection."
source = "idc"
accession = "lungfake"
modalities = ["CT"]
body_regions = ["chest"]
licence = "CC BY 3.0"
citation = "Made up."
shards = 2
download = ["ct", "pt", "mr", "rtstruct", "seg"]
[datasets.lungfake.groups]
ct = { modalities = ["CT"] }
pt = { modalities = ["PT"] }
mr = { modalities = ["MR"] }
rtstruct = { modalities = ["RTSTRUCT"] }
seg = { modalities = ["SEG"] }
pathology = { modalities = ["SM"] }
expert = { analysis_results = ["dicom_fake_nodules"] }
ai = { analysis_results = ["bamf_aimi_annotations"] }

[datasets.noncommercial]
title = "Non-commercial fake"
summary = "A made-up CC BY-NC collection."
source = "idc"
accession = "noncommercial"
modalities = ["CT"]
body_regions = ["chest"]
licence = "CC BY-NC 3.0"
citation = "Made up."
download = ["ct", "rtstruct"]
[datasets.noncommercial.groups]
ct = { modalities = ["CT"] }
rtstruct = { modalities = ["RTSTRUCT"] }
"""

TINYFAKE = """
[datasets.tinyfake]
title = "Tiny fake"
summary = "Five tiny series."
source = "idc"
accession = "tinyfake"
modalities = ["CT", "SEG"]
body_regions = ["chest"]
licence = "CC BY 4.0"
citation = "Made up."
shards = 2
download = ["ct", "seg"]
[datasets.tinyfake.groups]
ct = { modalities = ["CT"] }
seg = { modalities = ["SEG"] }
expert = { analysis_results = ["tiny_expert_masks"] }
"""

PEDFAKE = """
[datasets.pedfake]
title = "Pediatric fake"
summary = "A made-up pediatric collection with contours."
source = "idc"
accession = "pedfake"
modalities = ["CT", "RTSTRUCT", "SEG"]
body_regions = ["chest"]
licence = "CC BY 4.0"
citation = "Made up."
download = ["ct", "rtstruct"]
[datasets.pedfake.groups]
ct = { modalities = ["CT"] }
rtstruct = { modalities = ["RTSTRUCT"] }
seg = { modalities = ["SEG"] }
expert = { analysis_results = ["ped_expert_masks"] }
"""


def write(path: Path, root: Path, *tables: str) -> Path:
    """Write a registry with the given dataset tables; returns its path."""
    header = textwrap.dedent(HEADER.format(root=Path(root).as_posix()))  # no \ in a TOML string
    path.write_text(header + "".join(textwrap.dedent(t) for t in tables), encoding="utf-8")
    return path
