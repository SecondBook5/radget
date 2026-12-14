"""The filters of a `radget find` query.

A filter (lowest age, highest age, image modality, method or sex) can be said in words or given
as an option. This module checks the options and settles each filter on one value.
"""

from __future__ import annotations

from typing import Any, NamedTuple

from radget.discovery.search_options import MODALITY_ALIASES, modality_key
from radget.errors import RadgetError

METHODS = ("manual", "semiautomatic", "automatic")
SEXES = ("F", "M")
# in MODALITY_ALIASES, but kinds of annotation, not of image
ANNOTATIONS = frozenset({"SEG", "RTSTRUCT"})
# what -m accepts
IMAGE_MODALITIES = tuple(name for name in MODALITY_ALIASES if name not in ANNOTATIONS)


class Wording(NamedTuple):
    """How messages word one filter."""

    says: str  # what the filter says, with a gap for its value
    option: str  # the option that sets it explicitly
    noun: str  # what a search takes one of


SAYS = {
    "age_min": Wording("age >= {:g}", "--age-min", "lowest age"),
    "age_max": Wording("age <= {:g}", "--age-max", "highest age"),
    "modality": Wording("image modality {}", "-m", "image modality"),
    "method": Wording("method {}", "--method", "method"),
    "sex": Wording("sex {}", "--sex", "sex"),
}


class Said(NamedTuple):
    """A value that the typed words give, and the words that give it."""

    value: Any
    phrase: str


def _means(name: str, value: Any) -> Any:
    """What a filter's value stands for, to tell whether two values agree.

    A modality stands for a set of image modalities, so MR and MRI agree.
    """
    return frozenset(MODALITY_ALIASES[value]) if name == "modality" else value


def resolve_filter(name: str, given: Any, said: list[Said], notes: list[str]) -> Any:
    """One filter's value: the option if given, else what the words say.

    The option wins over a word that disagrees, and a note then says so.

    Args:
        name: the filter, a key of SAYS.
        given: the option's value, or None.
        said: what the words say about this filter.
        notes: the list a note is added to.

    Raises:
        RadgetError: the words say two different things.
    """
    wording = SAYS[name]

    def described(entry: Said) -> str:
        return f"{entry.phrase!r} ({wording.says.format(entry.value)})"

    if len({_means(name, entry.value) for entry in said}) > 1:
        both = " and ".join(described(entry) for entry in said)
        raise RadgetError(
            f"the words say {both}, but a search takes one {wording.noun}: keep the word you mean"
        )
    if given is None:
        return said[0].value if said else None
    differ = [entry for entry in said if _means(name, entry.value) != _means(name, given)]
    notes += [f"{described(entry)} is overridden by {wording.option}" for entry in differ]
    return given


def explicit_filters(
    *,
    modality: str | None,
    method: str | None,
    age_min: float | None,
    age_max: float | None,
    sex: str | None,
) -> dict[str, Any]:
    """The filter options, checked and spelled as Query holds them, by filter name.

    Raises:
        RadgetError: a modality, method or sex that is not one.
    """
    image = modality_key(modality) if modality else None
    if image is not None and image not in IMAGE_MODALITIES:
        accepted = ", ".join(IMAGE_MODALITIES)
        raise RadgetError(
            f"-m must be the modality of the annotated images: one of {accepted}, not {modality!r}"
        )
    if method is not None and method.lower() not in METHODS:
        raise RadgetError(f"method must be one of {', '.join(METHODS)}, not {method!r}")
    if sex is not None and sex.upper() not in SEXES:
        raise RadgetError(f"sex must be F or M, not {sex!r}")
    return {
        "age_min": age_min,
        "age_max": age_max,
        "modality": image,
        "method": method.lower() if method else None,
        "sex": sex.upper() if sex else None,
    }


def check_age_range(low: float | None, high: float | None) -> None:
    """Refuse a lowest age above the highest."""
    if low is not None and high is not None and low > high:
        raise RadgetError(
            f"no age is {SAYS['age_min'].says.format(low)} and {SAYS['age_max'].says.format(high)}"
        )


def describe_filters(
    chosen: dict[str, Any], *, contrast: bool, collections: tuple[str, ...], registered: bool
) -> list[str]:
    """What each filter in force says, for the "understood" line."""
    said = [SAYS[name].says.format(value) for name, value in chosen.items() if value is not None]
    if contrast:
        said.append("contrast agent information")
    said += [f"collection {name}" for name in collections]
    if registered:
        said.append("registered datasets only")
    return said
