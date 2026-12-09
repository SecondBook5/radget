"""The rule reader behind `radget find`: what a user types, as the filters and structure clauses a search runs.

A data-driven reader with no model. Its word lists are in data/find_words.toml, each form listed (plurals
included), and a word is read as one of them only as listed; every other word or phrase is looked up in the term
table (radget.terms), accepted rows only: lower-cased, British spellings rewritten, longest phrase first (up to five
words), as a synonym of a structure, else its singular, else the nearest synonym or lesion word by difflib (reported
as a near miss), else the search stops, naming every word not understood. A word with more than one meaning, or that
IDC records under another name (its [ambiguous] table), stops the search before any of that, naming each meaning with
the words that search for it, or saying the reviewed table has no structure for it; so do its plural and a near miss
of it. A word may set a sex and an age bound at once ("boys"); no other word is listed twice.

- An organ word finds the accepted organ rows of that organ and its parts, never its lesions, points or target
  volumes, nor the SEG anatomic regions, which serve only as the site of a lesion. A structure that IDC names only
  as such a region (the neck, the groin) stops the search alone, asking for a lesion word ("neck tumour").
- A lesion word finds the accepted lesion rows; with an organ word, the lesions whose organ it is, and the SEG
  series that pair a lesion segment type with a region of that organ (Clause.seg_pairs). A specific lesion
  ("nodule") finds the rows of that structure and pairs with an organ the same way.
- A histology word ("sarcoma") reads as a lesion word, with a note, since IDC's tables do not record what kind of
  tumour a lesion is; without a structure it would find every lesion, so it stops the search instead.
- With `exact`, each item (not split into words) is matched as text inside every term of the table, accepted or
  not, and no other word is read.
- An explicit option wins over a word that says otherwise: the option is in `understood`, the word in `notes`.
"""

from __future__ import annotations

import functools
import tomllib
from collections.abc import Iterable
from dataclasses import dataclass
from difflib import get_close_matches
from typing import Any

from radget.catalog import DATA, MODALITY_ALIASES
from radget.errors import RadgetError
from radget.terms import Term, synonyms, table

WORDS = DATA / "find_words.toml"
# The difflib ratio from which a word is read as the nearest synonym. In IDC v25's reviewed table the typos tried
# reach it (pancraes 0.875, livr 0.889, prostrate 0.941) and "renal", which would read as adrenal, does not (0.833).
NEAR = 0.85
LONGEST = 5  # words in the longest phrase read as one
METHODS = ("manual", "semiautomatic", "automatic")
ANNOTATIONS = frozenset({"SEG", "RTSTRUCT"})  # in MODALITY_ALIASES, but kinds of annotation, not of image
IMAGE_MODALITIES = tuple(m for m in MODALITY_ALIASES if m not in ANNOTATIONS)  # what -m accepts
PUNCTUATION = ",.;:!?()[]\"'"
AGE_AND_SEX = ({"sex", "age_max"}, {"sex", "age_min"})  # what one word may set at once ("boys")
HISTOLOGY = "IDC's annotation tables do not record what kind of tumour a lesion is"
EXACT_HINT = "Use --exact to match IDC's own terms as text."
# What each filter says, the option that sets it explicitly, and what a search takes one of.
SAYS = {
    "age_min": ("age >= {:g}", "--age-min", "lowest age"),
    "age_max": ("age <= {:g}", "--age-max", "highest age"),
    "modality": ("image modality {}", "-m", "image modality"),
    "method": ("method {}", "--method", "method"),
    "sex": ("sex {}", "--sex", "sex"),
}


@dataclass(frozen=True)
class Clause:
    """One thing the user named.

    An annotation series satisfies it if it holds any (source, term) in `terms`, or (SEG only) any segment type
    in seg_pairs[0] together with any anatomic region in seg_pairs[1]. `label` is how the word was read, for the
    "understood" line.
    """

    terms: frozenset[tuple[str, str]]
    seg_pairs: tuple[frozenset[str], frozenset[str]] | None = None
    label: str = ""


@dataclass(frozen=True)
class Query:
    """What a search runs: clauses combined by andor, and filters; `understood` and `notes` say how it was read."""

    clauses: tuple[Clause, ...] = ()
    andor: str = "or"
    modality: str | None = None
    method: str | None = None
    age_min: float | None = None
    age_max: float | None = None
    sex: str | None = None
    contrast: bool = False
    collections: tuple[str, ...] = ()
    registered: bool = False
    understood: tuple[str, ...] = ()
    notes: tuple[str, ...] = ()


@dataclass(frozen=True)
class _Words:
    lookup: dict[str, tuple[str, Any]]  # phrase to (what it sets or is, value)
    spellings: dict[str, str]


@functools.cache
def _words() -> _Words:
    try:
        raw = tomllib.loads(WORDS.read_text(encoding="utf-8"))
        entries: list[tuple[str, tuple[str, Any]]] = [
            (phrase, (f"age_{bound}", float(years)))
            for bound, groups in raw["age"].items()
            for years, phrases in groups.items()
            for phrase in phrases
        ]
        entries += [(p, ("method", name)) for name, phrases in raw["method"].items() for p in phrases]
        for kind, value in (("contrast", True), ("filler", None), ("lesion", None), ("histology", None)):
            entries += [(p, (kind, value)) for p in raw[kind]["words"]]
        for sex, phrases in raw["sex"].items():
            if sex not in ("F", "M"):
                raise ValueError(f"[sex] {sex!r} must be F or M")
            entries += [(p, ("sex", sex)) for p in phrases]
        for phrase, image in raw["modality"].items():
            if image not in IMAGE_MODALITIES:
                raise ValueError(f"[modality] {phrase!r} must give one of {', '.join(IMAGE_MODALITIES)}")
            entries.append((phrase, ("modality", image)))
        for phrase, meanings in raw["ambiguous"].items():
            if not isinstance(meanings, dict) or not meanings:
                raise ValueError(f"[ambiguous] {phrase!r} must give one meaning or more, each with its words")
            entries.append((phrase, ("ambiguous", tuple((str(m), str(w)) for m, w in meanings.items()))))
        spellings = {str(old): str(new) for old, new in raw["spellings"].items()}
    except (OSError, ValueError, KeyError, AttributeError, TypeError) as err:  # ValueError: TOML or UTF-8
        raise RadgetError(f"cannot read radget's word lists {WORDS}: {err!r}") from None
    lookup: dict[str, tuple[str, Any]] = {}
    for phrase, reading in entries:
        if (first := lookup.setdefault(phrase, reading)) is reading:
            continue
        if {first[0], reading[0]} not in AGE_AND_SEX:
            raise RadgetError(f"radget's word lists {WORDS.name} hold {phrase!r} twice")
        lookup[phrase] = ("filters", (first, reading))  # it sets both
    return _Words(lookup, spellings)


def _forms(phrase: str) -> list[str]:
    """The phrase, then its last word without a plural ending."""
    head, space, last = phrase.rpartition(" ")
    endings = [] if last.endswith("ss") else [e for e in ("es", "s") if last.endswith(e) and len(last) > len(e) + 1]
    return [phrase, *(head + space + last.removesuffix(e) for e in endings)]


def _classify(phrase: str, known: dict[str, str]) -> tuple[str, Any] | None:
    """What a phrase is, as (name, value): a filter, "filler", "lesion", "ambiguous" or a "structure"; else None.

    A word of the word lists is read only as listed; a structure, or a word with several meanings, also from its
    singular ("livers"). So "ais" is not "ai", nor "mans" "man".
    """
    lookup = _words().lookup
    if phrase in lookup:
        return lookup[phrase]
    for form in _forms(phrase):
        if lookup.get(form, ("",))[0] == "ambiguous":
            return lookup[form]
        if form in known:
            return "structure", known[form]
    return None


def _match(tokens: list[str], known: dict[str, str]) -> tuple[str, Any, str, str] | None:
    """The reading of the phrase the tokens start with: (name, value, the words, the near miss noted or "")."""
    phrases = [" ".join(tokens[:size]) for size in range(min(LONGEST, len(tokens)), 0, -1)]
    for phrase in phrases:
        if (found := _classify(phrase, known)) is None:
            continue
        if found[0] == "ambiguous":
            raise _ambiguous(phrase, found[1])
        return (*found, phrase, "")
    lookup = _words().lookup
    asked = {p: reading[1] for p, reading in lookup.items() if reading[0] == "ambiguous"}
    lesions = {p for p, reading in lookup.items() if reading[0] == "lesion"}
    for phrase in phrases:  # a near miss of a word with several meanings asks its question too
        if close := get_close_matches(phrase, [*known, *asked, *lesions], n=1, cutoff=NEAR):
            if close[0] in asked:
                raise _ambiguous(close[0], asked[close[0]], f"{phrase} → {close[0]} (near miss): ")
            if close[0] in lesions:  # read as the lesion word, as it would be typed right
                return "lesion", None, phrase, f"{phrase} → {close[0]} (near miss)"
            return "structure", known[close[0]], phrase, f"{phrase} → {known[close[0]]} (near miss)"
    return None


def _ambiguous(phrase: str, meanings: tuple[tuple[str, str], ...], near: str = "") -> RadgetError:
    """The error that asks which meaning of a phrase is meant, each with the words that search for it.

    For a phrase with one meaning, the error says where IDC records it, or that the reviewed table has no structure.
    near, if given, starts the error: the near miss that led to the phrase.
    """
    if len(meanings) == 1:
        ((meaning, answer),) = meanings
        if answer:
            return RadgetError(f'{near}IDC records {phrase} under {meaning}: try "{answer}".')
        return RadgetError(f"{near}radget's reviewed table has no structure for {phrase}. {EXACT_HINT}")
    said = [f'{m} ("{w}")' if w else f"{m} (no structure of radget's reviewed table)" for m, w in meanings]
    listed = f"{', '.join(said[:-1])} or {said[-1]}"
    return RadgetError(f"{near}{phrase!r} can mean {listed}: which do you mean? Search by its words. {EXACT_HINT}")


def _unknown(words: list[str], known: dict[str, str]) -> RadgetError:
    """The error that names every word not understood, each with the closest terms or, for a modality, the -m to give.

    A modality the word lists leave out ("us", an everyday word) is meant with -m.
    """
    said = []
    for word in words:
        if (image := word.upper()) in IMAGE_MODALITIES:
            said.append(f"{word!r} (for the image modality, give -m {image})")
            continue
        close = get_close_matches(word, known, n=3, cutoff=0.6)
        said.append(f"{word!r}" + (f" (closest: {', '.join(close)})" if close else ""))
    return RadgetError(f"radget find does not know {', '.join(said)}. {EXACT_HINT}")


def _ids(rows: Iterable[Term]) -> frozenset[tuple[str, str]]:
    return frozenset((t.source, t.term) for t in rows)


def _clauses(structures: dict[str, str], lesion_words: bool, rows: list[Term]) -> list[Clause]:
    """The clauses of the accepted rows for the structures read and whether a lesion word was; see the module doc.

    structures maps each structure read to the words read as it, which an error quotes.
    """
    lesions = [t for t in rows if t.kind == "lesion"]
    organs: list[str] = []
    units: list[tuple[str, list[Term]]] = [("lesion", lesions)] * lesion_words  # the lesions asked for, with their rows
    for name in structures:
        if any(t.structure == name for t in lesions):
            units.append((name.lower(), [t for t in lesions if t.structure == name]))
        else:
            organs.append(name)
    if not units:
        if sites := [organ for organ in organs if not _parts(organ, rows) and _regions(organ, rows)]:
            names = ", ".join(organ.lower() for organ in sites)
            example = f'"{structures[sites[0]]} tumour"'
            why = f"IDC names {names} only as the site of a lesion (a SEG's anatomic region), not as a structure alone"
            raise RadgetError(f"{why}: add a lesion word, as in {example}.")
        out = [Clause(_ids(_parts(organ, rows)), None, f"structure {organ.lower()}") for organ in organs]
    elif not organs:
        out = [Clause(_ids(found), None, f"structure {name}") for name, found in units]
    else:
        out = [_lesions_in(organ, name, found, rows) for organ in organs for name, found in units]
    if empty := [c.label for c in out if not c.terms and not c.seg_pairs]:
        raise RadgetError(f"radget has no reviewed IDC term for {', '.join(empty)}. {EXACT_HINT}")
    return out


def _parts(organ: str, rows: list[Term]) -> list[Term]:
    """The accepted organ rows of an organ and its parts; SEG anatomic regions are not among them."""
    return [t for t in rows if t.kind == "organ" and t.source != "seg_region" and organ in (t.organ, t.structure)]


def _regions(organ: str, rows: list[Term]) -> list[Term]:
    """The accepted SEG anatomic regions of an organ and its parts."""
    return [t for t in rows if t.kind == "organ" and t.source == "seg_region" and organ in (t.organ, t.structure)]


def _lesions_in(organ: str, name: str, lesions: list[Term], rows: list[Term]) -> Clause:
    """The clause for lesions (the rows given) in an organ: their rows of that organ, and SEG type and region pairs."""
    types = frozenset(t.term for t in lesions if t.source == "seg_type")
    regions = frozenset(t.term for t in _regions(organ, rows))
    pairs = (types, regions) if types and regions else None
    return Clause(_ids(t for t in lesions if t.organ == organ), pairs, f"structure {name} in {organ.lower()}")


def _exact(items: list[str]) -> tuple[list[Clause], list[str]]:
    """One clause per item: every term of the table, reviewed or not, with the item inside it; and notes."""
    clauses, notes, missing = [], [], []
    for item in items:
        found = [t for t in table() if item.casefold() in t.term.casefold()]
        if not found:
            missing.append(repr(item))
            continue
        clauses.append(Clause(_ids(found), None, f'text "{item}"'))
        if unreviewed := sorted({t.term for t in found if not t.accepted}):
            notes.append(f"{item!r} also matches {len(unreviewed)} unreviewed term(s), such as {unreviewed[0]!r}")
    if missing:
        raise RadgetError(f"no term in IDC's annotation tables contains {', '.join(missing)}")
    return clauses, notes


def _plain(words: list[str]) -> tuple[list[Clause], dict[str, list[tuple[Any, str]]], list[str], list[str]]:
    """The clauses of plain words, what they set, the near misses and the notes on histology words.

    What they set maps each name to the (value, words) pairs read.
    """
    text = " ".join(words).lower()
    for old, new in _words().spellings.items():
        text = text.replace(old, new)
    tokens = [t for t in (token.strip(PUNCTUATION) for token in text.split()) if t]
    rows = [t for t in table() if t.accepted]
    reachable = {t.structure for t in rows if t.kind in ("organ", "lesion")}
    known = {synonym: s for synonym, s in synonyms().items() if s in reachable}
    readings, unknown = [], []
    while tokens:
        if (hit := _match(tokens, known)) is None:
            unknown.append(tokens.pop(0))
        else:
            readings.append(hit)
            del tokens[: len(hit[2].split())]
    if unknown:
        raise _unknown(unknown, known)
    found: dict[str, list[tuple[Any, str]]] = {}
    for name, value, phrase, _ in readings:
        for one, its in value if name == "filters" else ((name, value),):
            found.setdefault(one, []).append((its, phrase))
    structures: dict[str, str] = {}  # each structure read, with the first words read as it
    for value, phrase in found.pop("structure", []):
        structures.setdefault(value, phrase)
    histology = [phrase for _, phrase in found.pop("histology", [])]
    if histology and not structures:
        why = f"{histology[0]!r} alone would list every lesion, since {HISTOLOGY}"
        raise RadgetError(f'{why}: say where it is, as in "lung tumour".')
    lesion_words = "lesion" in found or bool(histology)
    clauses = _clauses(structures, lesion_words, rows) if structures or lesion_words else []
    notes = [f"{word!r} is read as any lesion: {HISTOLOGY}" for word in histology]
    return clauses, found, [near for *_, near in readings if near], notes


def _means(name: str, value: Any) -> Any:
    """What a filter's value means: a modality by the image modalities it stands for (MR and MRI are one)."""
    return frozenset(MODALITY_ALIASES[value]) if name == "modality" else value


def _resolve(name: str, given: Any, found: list[tuple[Any, str]], notes: list[str]) -> Any:
    """A filter's value: the explicit option if given (the words that say otherwise noted), else what the words say."""
    says, flag, kind = SAYS[name]
    if len({_means(name, value) for value, _ in found}) > 1:
        both = " and ".join(f"{word!r} ({says.format(value)})" for value, word in found)
        raise RadgetError(f"the words say {both}, but a search takes one {kind}: keep the word you mean")
    if given is None:
        return found[0][0] if found else None
    differ = [(value, word) for value, word in found if _means(name, value) != _means(name, given)]
    notes += [f"{word!r} ({says.format(value)}) is overridden by {flag}" for value, word in differ]
    return given


def read(
    words: list[str],
    *,
    exact: bool = False,
    andor: str = "or",
    modality: str | None = None,
    method: str | None = None,
    age_min: float | None = None,
    age_max: float | None = None,
    sex: str | None = None,
    contrast: bool = False,
    collections: tuple[str, ...] = (),
    registered: bool = False,
) -> Query:
    """The Query for what the user typed and the options they gave; raises RadgetError for what it cannot read.

    Refuses a word it does not know (naming every such word), a modality that is not an image modality, two
    different modalities, methods, sexes or age bounds among the words, an empty age range, a histology word with
    no structure, and a search with no structure and no filter.
    """
    if andor not in ("or", "and"):
        raise RadgetError(f"-ao must be 'or' or 'and', not {andor!r}")
    image = modality.upper().replace(" ", "") if modality else None
    if image is not None and image not in IMAGE_MODALITIES:
        accepted = ", ".join(IMAGE_MODALITIES)
        raise RadgetError(f"-m must be the modality of the annotated images: one of {accepted}, not {modality!r}")
    if method is not None and method.lower() not in METHODS:
        raise RadgetError(f"method must be one of {', '.join(METHODS)}, not {method!r}")
    if sex is not None and sex.upper() not in ("F", "M"):
        raise RadgetError(f"sex must be F or M, not {sex!r}")
    given = {
        "age_min": age_min,
        "age_max": age_max,
        "modality": image,
        "method": method.lower() if method else None,
        "sex": sex.upper() if sex else None,
    }
    notes: list[str] = []
    found: dict[str, list[tuple[Any, str]]] = {}
    near: list[str] = []
    if exact:
        clauses, notes = _exact([item.strip() for item in words if item.strip()])
    else:
        clauses, found, near, notes = _plain(words)
    value = {name: _resolve(name, given[name], found.get(name, []), notes) for name in SAYS}
    if (low := value["age_min"]) is not None and (high := value["age_max"]) is not None and low > high:
        raise RadgetError(f"no age is {SAYS['age_min'][0].format(low)} and {SAYS['age_max'][0].format(high)}")
    contrast = contrast or "contrast" in found
    filters = [SAYS[name][0].format(v) for name, v in value.items() if v is not None]
    filters += ["contrast agent information"] * contrast
    filters += [f"collection {c}" for c in collections] + ["registered datasets only"] * registered
    if not clauses and not filters:
        raise RadgetError("name a structure or give a filter (for example -m CT, --method manual, --age-max 17)")
    return Query(
        clauses=tuple(clauses),
        andor=andor,
        contrast=contrast,
        collections=tuple(collections),
        registered=registered,
        understood=(*filters, *near, *(c.label for c in clauses)),
        notes=tuple(notes),
        **value,
    )
