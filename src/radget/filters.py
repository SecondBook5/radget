"""Body region, contrast phase and usability of a series, read from its description.

Adapted from tcia_radiology_processing/utils.py (BAD_SERIES_KEYWORD, BASE_PATTERNS, PHASE_PATTERNS,
PROJECT_OVERRIDES, normalize, has_tokens, categorize_region_tcga, categorize_phase,
is_viable_dicom_series) of https://github.com/pachterlab/tcia-radiology-processing, under this licence:

    BSD 2-Clause License

    Copyright (c) 2026, Pachter Lab

    Redistribution and use in source and binary forms, with or without modification, are permitted
    provided that the following conditions are met:

    1. Redistributions of source code must retain the above copyright notice, this list of conditions
       and the following disclaimer.

    2. Redistributions in binary form must reproduce the above copyright notice, this list of conditions
       and the following disclaimer in the documentation and/or other materials provided with the
       distribution.

    THIS SOFTWARE IS PROVIDED BY THE COPYRIGHT HOLDERS AND CONTRIBUTORS "AS IS" AND ANY EXPRESS OR
    IMPLIED WARRANTIES, INCLUDING, BUT NOT LIMITED TO, THE IMPLIED WARRANTIES OF MERCHANTABILITY AND
    FITNESS FOR A PARTICULAR PURPOSE ARE DISCLAIMED. IN NO EVENT SHALL THE COPYRIGHT HOLDER OR
    CONTRIBUTORS BE LIABLE FOR ANY DIRECT, INDIRECT, INCIDENTAL, SPECIAL, EXEMPLARY, OR CONSEQUENTIAL
    DAMAGES (INCLUDING, BUT NOT LIMITED TO, PROCUREMENT OF SUBSTITUTE GOODS OR SERVICES; LOSS OF USE,
    DATA, OR PROFITS; OR BUSINESS INTERRUPTION) HOWEVER CAUSED AND ON ANY THEORY OF LIABILITY, WHETHER
    IN CONTRACT, STRICT LIABILITY, OR TORT (INCLUDING NEGLIGENCE OR OTHERWISE) ARISING IN ANY WAY OUT OF
    THE USE OF THIS SOFTWARE, EVEN IF ADVISED OF THE POSSIBILITY OF SUCH DAMAGE.

Changes from the original: the patterns are unchanged; regions and phases are returned as lower-case
snake_case labels (the BRCA rename "Chest/Breast" is chest_breast); viability is judged from the description,
the image count and (when known) the slice thickness, without reading DICOM headers; BodyPartExamined is
used when the description names no region. Of the project-specific overrides, extra_patterns and rename are
applied as categorize_region_tcga applies them, for the TCGA cohort a collection is; special_rules (KIRC) is
left out, because that function never reads it. OV's vascular and cardiac patterns set flags that function
never reads either, so they change no label here, as upstream.
"""

from __future__ import annotations

import re

# Localizer, survey, calibration and MIP series: too low in quality for volume analysis.
BAD_SERIES_KEYWORD = {
    "localizer",
    "survey",
    "asset",
    "scout",
    "cal",
    "mipseries",
    "pjn",
    "summary series",
    "topogram",
    "mip",
    "smart prep",
}

BASE_PATTERNS = {
    "chest": r"(chest|thorax|thor|lung|breast|mammo|mammary|axilla|ch\b|pa\b)",
    "abdomen": r"(abdomen|abdom|abdo|abd\b|ab\b|kub)",
    "pelvis": r"(pelvis|pelv|bladder|pel\b|hip\b)",
    "head_neck": r"(skull|head|neck|brain|c spine)",
    "whole_body": r"(pet ct|skull base to mid thigh|whole body)",
    "renal": r"(renal|kidney|kidneys|neph|ureter|urogram|uro\b|pyelo)",
}

PHASE_PATTERNS = {
    "scout": r"(scout|topogram|surview|locator|scanogram)",
    "non_contrast": (
        r"(non[_\-\s]?contrast|without contrast|w/o|w o\b|unenhanced|native|c-|i-|no contrast|renal colic|stone)"
    ),
    "arterial": r"(arterial|art\b|45 ?sec|60 ?sec|70 ?sec)",
    "nephrographic": r"(neph|paren|90 ?sec|100 ?sec|100s|120 ?sec)",
    "delayed": r"(delay|delayed|excret|urogram|3 ?min|5 ?min|8 ?min|10 ?min|12 ?min|15 ?min|180 ?sec)",
    "post_contrast": r"(post|with contrast|i\+|c\+|contrast\b)",
}

# Per TCGA project: patterns that add to BASE_PATTERNS' flags, and labels a single-region result is renamed to.
PROJECT_OVERRIDES: dict[str, dict[str, dict[str, str]]] = {
    "BRCA": {
        "extra_patterns": {"chest": r"\b(breast|mammo|mammary|axilla)\b"},
        "rename": {"chest": "chest_breast"},
    },
    "KIRC": {"extra_patterns": {"renal": r"\b(renal|kidney|neph|ureter|urogram|stone)\b"}},
    "OV": {"extra_patterns": {"vascular": r"\b(vascular|aorta)\b", "cardiac": r"\b(cardiac)\b"}},
    "BLCA": {
        "extra_patterns": {
            "renal": r"\b(urogram|pyelo|renal|kidney|triphasic|uro)\b",
            "pelvis": r"\b(bladder)\b",
        }
    },
}

REGIONS = (
    "chest",
    "chest_breast",
    "abdomen",
    "pelvis",
    "head_neck",
    "whole_body",
    "renal",
    "chest_abdomen_pelvis",
    "abdomen_pelvis",
    "chest_abdomen",
    "abdomen_pelvis_renal",
    "other",
    "unknown",
)
PHASES = (*PHASE_PATTERNS, "other", "unknown")


def normalize(s: str) -> str:
    """Lower case, punctuation to spaces, single spaces."""
    s = s.lower()
    s = re.sub(r"[^\w]+", " ", s)
    s = re.sub(r"\s+", " ", s)
    return s.strip()


def has_tokens(s: str, *tokens: str) -> bool:
    """True if every token is a whole word of s."""
    toks = s.split()
    return all(t in toks for t in tokens)


def project_of(collection_id: str) -> str | None:
    """The PROJECT_OVERRIDES key of an IDC collection: "tcga_brca" -> "BRCA"; None when it has no rules."""
    project = collection_id[len("tcga_") :].upper() if collection_id.startswith("tcga_") else ""
    return project if project in PROJECT_OVERRIDES else None


def region(description: str | None, body_part: str | None = None, project: str | None = None) -> str:
    """Body region named by a series description (else by BodyPartExamined), as a REGIONS label.

    project (a PROJECT_OVERRIDES key, see project_of) adds that TCGA cohort's rules.
    """
    for text in (description, body_part):
        if isinstance(text, str) and text.strip():
            label = _region(text, project)
            if label != "other":
                return label
    has_text = any(isinstance(t, str) and t.strip() for t in (description, body_part))
    return "other" if has_text else "unknown"


def _region(text: str, project: str | None = None) -> str:
    s = normalize(text)
    flags = {name: bool(re.search(pattern, s)) for name, pattern in BASE_PATTERNS.items()}
    overrides = PROJECT_OVERRIDES.get(project or "", {})
    for name, pattern in overrides.get("extra_patterns", {}).items():
        if re.search(pattern, s):
            flags[name] = True
    if re.search(r"\bcap\b", s) or has_tokens(s, "c", "a", "p"):
        flags["chest"] = flags["abdomen"] = flags["pelvis"] = True
    elif has_tokens(s, "a", "p"):
        flags["abdomen"] = flags["pelvis"] = True
    elif has_tokens(s, "c", "a"):
        flags["chest"] = flags["abdomen"] = True
    if flags["whole_body"]:
        return "whole_body"
    if flags["renal"]:
        return "abdomen_pelvis_renal" if flags["abdomen"] or flags["pelvis"] else "renal"
    if flags["chest"] and flags["abdomen"] and flags["pelvis"]:
        return "chest_abdomen_pelvis"
    if flags["abdomen"] and flags["pelvis"]:
        return "abdomen_pelvis"
    if flags["chest"] and flags["abdomen"]:
        return "chest_abdomen"
    for name in ("chest", "abdomen", "pelvis", "head_neck"):
        if flags[name]:
            return overrides.get("rename", {}).get(name, name)
    return "other"


def phase(description: str | None) -> str:
    """Contrast phase named by a series description, as a PHASES label."""
    if not isinstance(description, str) or not description.strip():
        return "unknown"
    s = normalize(description)
    for name, pattern in PHASE_PATTERNS.items():
        if re.search(pattern, s):
            return name
    return "other"


def viable(
    description: str | None,
    images: int,
    slice_thickness_mm: float | None = None,
    min_images: int = 5,
    max_thickness_mm: float = 10.0,
) -> tuple[bool, str]:
    """Whether a series looks like a usable volume, and why not when it does not."""
    if images < min_images:
        return False, f"too few images ({images})"
    if isinstance(description, str):
        tokens = description.lower().split("\\")
        for token in tokens:
            for bad in BAD_SERIES_KEYWORD:
                if bad in token:
                    return False, f"description says {bad}"
    if slice_thickness_mm is not None and slice_thickness_mm > max_thickness_mm:
        return False, f"slice thickness {slice_thickness_mm} mm"
    return True, "series appears viable"
