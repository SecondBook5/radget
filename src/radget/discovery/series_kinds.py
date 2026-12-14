"""Body region, contrast phase and usability of a series, read from its description.

Adapted from tcia_radiology_processing/utils.py (BAD_SERIES_KEYWORD, BASE_PATTERNS, PHASE_PATTERNS,
PROJECT_OVERRIDES, normalize, has_tokens, categorize_region_tcga, categorize_phase,
is_viable_dicom_series) of https://github.com/pachterlab/tcia-radiology-processing, under this
licence:

    BSD 2-Clause License

    Copyright (c) 2026, Pachter Lab

    Redistribution and use in source and binary forms, with or without modification, are permitted
    provided that the following conditions are met:

    1. Redistributions of source code must retain the above copyright notice, this list of
       conditions and the following disclaimer.

    2. Redistributions in binary form must reproduce the above copyright notice, this list of
       conditions and the following disclaimer in the documentation and/or other materials provided
       with the distribution.

    THIS SOFTWARE IS PROVIDED BY THE COPYRIGHT HOLDERS AND CONTRIBUTORS "AS IS" AND ANY EXPRESS OR
    IMPLIED WARRANTIES, INCLUDING, BUT NOT LIMITED TO, THE IMPLIED WARRANTIES OF MERCHANTABILITY AND
    FITNESS FOR A PARTICULAR PURPOSE ARE DISCLAIMED. IN NO EVENT SHALL THE COPYRIGHT HOLDER OR
    CONTRIBUTORS BE LIABLE FOR ANY DIRECT, INDIRECT, INCIDENTAL, SPECIAL, EXEMPLARY, OR
    CONSEQUENTIAL DAMAGES (INCLUDING, BUT NOT LIMITED TO, PROCUREMENT OF SUBSTITUTE GOODS OR
    SERVICES; LOSS OF USE, DATA, OR PROFITS; OR BUSINESS INTERRUPTION) HOWEVER CAUSED AND ON ANY
    THEORY OF LIABILITY, WHETHER IN CONTRACT, STRICT LIABILITY, OR TORT (INCLUDING NEGLIGENCE OR
    OTHERWISE) ARISING IN ANY WAY OUT OF THE USE OF THIS SOFTWARE, EVEN IF ADVISED OF THE
    POSSIBILITY OF SUCH DAMAGE.

Changes from the original. The patterns are unchanged.

- Regions and phases are returned as lower-case snake_case labels (the BRCA rename "Chest/Breast" is
  chest_breast).
- Viability is judged from the description, the image count and (when known) the slice thickness,
  without reading DICOM headers.
- BodyPartExamined is used when the description names no region.
- A TCGA collection gets its project's extra_patterns and rename, applied as categorize_region_tcga
  applies them. KIRC's special_rules are left out, because that function never reads them.
- OV's vascular and cardiac patterns set flags that the function never reads, so here too they
  change no label.
"""

from __future__ import annotations

import re
from typing import NamedTuple

# ----------------------------------------------------------------------
# Patterns and labels
# ----------------------------------------------------------------------


# Words of the descriptions of series too poor for volume analysis, such as localizers and MIPs.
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
# The order they are tried in: longest first, so the most specific word is the one reported.
KEYWORDS_LONGEST_FIRST = sorted(BAD_SERIES_KEYWORD, key=lambda word: (-len(word), word))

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
        r"(non[_\-\s]?contrast|without contrast|w/o|w o\b|unenhanced|native|"
        r"c-|i-|no contrast|renal colic|stone)"
    ),
    "arterial": r"(arterial|art\b|45 ?sec|60 ?sec|70 ?sec)",
    "nephrographic": r"(neph|paren|90 ?sec|100 ?sec|100s|120 ?sec)",
    "delayed": (
        r"(delay|delayed|excret|urogram|3 ?min|5 ?min|8 ?min|10 ?min|12 ?min|15 ?min|180 ?sec)"
    ),
    "post_contrast": r"(post|with contrast|i\+|c\+|contrast\b)",
}

# The extra rules of some TCGA projects: patterns added to BASE_PATTERNS, and new names for the
# label of a single region.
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
# the label for text that names several regions; the first that fits wins
COMBINED_REGIONS = (
    ("chest_abdomen_pelvis", ("chest", "abdomen", "pelvis")),
    ("abdomen_pelvis", ("abdomen", "pelvis")),
    ("chest_abdomen", ("chest", "abdomen")),
)


# ----------------------------------------------------------------------
# Body region
# ----------------------------------------------------------------------


def normalize(s: str) -> str:
    """Lower case, with punctuation turned into spaces and runs of spaces made one."""
    text = re.sub(r"[^\w]+", " ", s.lower())
    text = re.sub(r"\s+", " ", text)
    return text.strip()


def has_tokens(s: str, *tokens: str) -> bool:
    """True if every token is a whole word of s."""
    words = s.split()
    return all(token in words for token in tokens)


def project_of(collection_id: str) -> str | None:
    """The PROJECT_OVERRIDES key of an IDC collection, or None when it has no rules.

    The key of "tcga_brca" is "BRCA".
    """
    project = collection_id[len("tcga_") :].upper() if collection_id.startswith("tcga_") else ""
    return project if project in PROJECT_OVERRIDES else None


def region(
    description: str | None, body_part: str | None = None, project: str | None = None
) -> str:
    """The body region that a series description names, as a REGIONS label.

    BodyPartExamined (body_part) is used when the description names none. project (a key of
    PROJECT_OVERRIDES, see project_of) adds that TCGA project's rules.
    """
    for text in (description, body_part):
        if isinstance(text, str) and text.strip():
            label = _region_of_text(text, project)
            if label != "other":
                return label
    has_text = any(isinstance(text, str) and text.strip() for text in (description, body_part))
    return "other" if has_text else "unknown"


def _abbreviated(text: str) -> tuple[str, ...]:
    """The regions that an abbreviation stands for: CAP, C A P, A P or C A."""
    if re.search(r"\bcap\b", text) or has_tokens(text, "c", "a", "p"):
        return ("chest", "abdomen", "pelvis")
    if has_tokens(text, "a", "p"):
        return ("abdomen", "pelvis")
    if has_tokens(text, "c", "a"):
        return ("chest", "abdomen")
    return ()


def _flags(text: str, extra_patterns: dict[str, str]) -> dict[str, bool]:
    """Which regions the normalized text names, by the patterns and the abbreviations."""
    flags = {name: bool(re.search(pattern, text)) for name, pattern in BASE_PATTERNS.items()}
    for name, pattern in extra_patterns.items():
        if re.search(pattern, text):
            flags[name] = True
    for name in _abbreviated(text):
        flags[name] = True
    return flags


def _label(flags: dict[str, bool], rename: dict[str, str]) -> str:
    """The one label for the regions flagged. rename applies only to a single region."""
    if flags["whole_body"]:
        return "whole_body"
    if flags["renal"]:
        return "abdomen_pelvis_renal" if flags["abdomen"] or flags["pelvis"] else "renal"
    for label, regions in COMBINED_REGIONS:
        if all(flags[name] for name in regions):
            return label
    for name in ("chest", "abdomen", "pelvis", "head_neck"):
        if flags[name]:
            return rename.get(name, name)
    return "other"


def _region_of_text(text: str, project: str | None = None) -> str:
    """The region label of one non-empty text, with a project's rules."""
    overrides = PROJECT_OVERRIDES.get(project or "", {})
    flags = _flags(normalize(text), overrides.get("extra_patterns", {}))
    return _label(flags, overrides.get("rename", {}))


# ----------------------------------------------------------------------
# Contrast phase and usability
# ----------------------------------------------------------------------


def phase(description: str | None) -> str:
    """Contrast phase named by a series description, as a PHASES label."""
    if not isinstance(description, str) or not description.strip():
        return "unknown"
    words = normalize(description)
    for name, pattern in PHASE_PATTERNS.items():
        if re.search(pattern, words):
            return name
    return "other"


class Viability(NamedTuple):
    """Whether a series looks like a usable volume, and the reason."""

    usable: bool
    reason: str


def viable(
    description: str | None,
    images: int,
    slice_thickness_mm: float | None = None,
    min_images: int = 5,
    max_thickness_mm: float = 10.0,
) -> Viability:
    """Whether a series looks like a usable volume, and why not when it does not."""
    if images < min_images:
        return Viability(False, f"too few images ({images})")
    if isinstance(description, str):
        for part in description.lower().split("\\"):
            for keyword in KEYWORDS_LONGEST_FIRST:
                if keyword in part:
                    return Viability(False, f"description says {keyword}")
    if slice_thickness_mm is not None and slice_thickness_mm > max_thickness_mm:
        return Viability(False, f"slice thickness {slice_thickness_mm} mm")
    return Viability(True, "series appears viable")
