"""Option values that `radget search` and `radget find` share: modalities and andor."""

from __future__ import annotations

from radget.errors import RadgetError

# what each modality a user may name stands for
MODALITY_ALIASES = {
    "CT": {"CT"},
    "MR": {"MR", "MRI"},
    "MRI": {"MR", "MRI"},
    "PT": {"PT", "PET"},
    "PET": {"PT", "PET"},
    "XRAY": {"X-RAY", "CR", "DX"},
    "X-RAY": {"X-RAY", "CR", "DX"},
    "CR": {"X-RAY", "CR", "DX"},
    "DX": {"X-RAY", "CR", "DX"},
    "US": {"US"},
    "NM": {"NM"},
    "SM": {"SM"},
    "SEG": {"SEG"},
    "RTSTRUCT": {"RTSTRUCT"},
}
ANDOR = ("or", "and")  # how several keywords or clauses combine


def check_andor(andor: str) -> None:
    """Refuse an andor that is neither "or" nor "and".

    Args:
        andor: the value of the -ao option.

    Raises:
        RadgetError: it is neither.
    """
    if andor not in ANDOR:
        raise RadgetError(f"andor (-ao) must be 'or' or 'and', not {andor!r}")


def modality_key(modality: str) -> str:
    """A modality as MODALITY_ALIASES spells its keys: upper case, without spaces."""
    return modality.upper().replace(" ", "")
