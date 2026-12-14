"""The rule reader behind `radget find`: typed words become filters and structure clauses.

It has no model, only word lists:

- data/find_words.toml lists the words that set a filter or mean something fixed. A word counts
  only in a form listed there, so plurals are listed too.
- The term table's synonyms (radget.discovery.vocabulary) name the structures. Each structure read
  becomes a clause (radget.discovery.clauses).

A word the reader cannot place stops the search, so nothing typed is silently ignored.
"""

from __future__ import annotations

import functools
import tomllib
from dataclasses import dataclass
from difflib import get_close_matches
from typing import Any, NamedTuple

from radget.discovery.catalog import DATA
from radget.discovery.clauses import EXACT_HINT, Clause, exact_clauses, structure_clauses
from radget.discovery.find_filters import (
    IMAGE_MODALITIES,
    SAYS,
    SEXES,
    Said,
    check_age_range,
    describe_filters,
    explicit_filters,
    resolve_filter,
)
from radget.discovery.search_options import check_andor
from radget.discovery.vocabulary import Term, synonyms, table
from radget.errors import RadgetError

WORDS = DATA / "find_words.toml"
# How alike (difflib ratio) a word must be to a synonym to be read as it. Typos of IDC v25's terms
# score above it (pancraes 0.875, livr 0.889, prostrate 0.941). "renal" scores 0.833 against
# "adrenal" and must not be read as it.
NEAR = 0.85
LONGEST = 5  # the most words read together as one phrase
PUNCTUATION = ",.;:!?()[]\"'"
# the only filters one word may set together, as "boys" sets sex and highest age
AGE_AND_SEX = ({"sex", "age_max"}, {"sex", "age_min"})
HISTOLOGY = "IDC's annotation tables do not record what kind of tumour a lesion is"


# ----------------------------------------------------------------------
# The query
# ----------------------------------------------------------------------


@dataclass(frozen=True)
class Query:
    """One search: the structure clauses, how they combine (andor), and the filters.

    The filters are the arguments of read(). `understood` says how the words were read, and `notes`
    what the user should know about that.
    """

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

    @property
    def filters_by_age(self) -> bool:
        """Whether the query has an age bound."""
        return self.age_min is not None or self.age_max is not None


# ----------------------------------------------------------------------
# Word lists
# ----------------------------------------------------------------------


class Reading(NamedTuple):
    """What a phrase reads as.

    kind is one of:

    - a filter's name (age_min, age_max, modality, method, sex or contrast), with its value
    - "filters": two filters set by one word, with the two readings as the value
    - "structure", with the structure's name
    - "ambiguous", with each meaning and the words that search for it
    - "filler", "lesion" or "histology", with no value
    """

    kind: str
    value: Any


@dataclass(frozen=True)
class _Words:
    """The word lists, ready to look up."""

    lookup: dict[str, Reading]  # by phrase
    spellings: dict[str, str]


Entry = tuple[str, Reading]  # a phrase with one reading of it


@functools.cache
def _words() -> _Words:
    """The word lists of WORDS, read once."""
    try:
        raw = tomllib.loads(WORDS.read_text(encoding="utf-8"))
        entries = _entries(raw)
        spellings = {str(old): str(new) for old, new in raw["spellings"].items()}
    # ValueError covers a file that is not TOML or not UTF-8
    except (OSError, ValueError, KeyError, AttributeError, TypeError) as err:
        raise RadgetError(f"cannot read radget's word lists {WORDS}: {err!r}") from None
    return _Words(_lookup(entries), spellings)


def _entries(raw: dict[str, Any]) -> list[Entry]:
    """Each phrase of each table of the word lists, with its reading."""
    entries: list[Entry] = [
        (phrase, Reading(f"age_{bound}", float(years)))
        for bound, phrases_by_age in raw["age"].items()
        for years, phrases in phrases_by_age.items()
        for phrase in phrases
    ]
    entries += [
        (phrase, Reading("method", method))
        for method, phrases in raw["method"].items()
        for phrase in phrases
    ]
    for kind, value in (
        ("contrast", True),
        ("filler", None),
        ("lesion", None),
        ("histology", None),
    ):
        entries += [(phrase, Reading(kind, value)) for phrase in raw[kind]["words"]]
    entries += _sex_entries(raw["sex"])
    entries += _modality_entries(raw["modality"])
    entries += _ambiguous_entries(raw["ambiguous"])
    return entries


def _sex_entries(words_by_sex: dict[str, Any]) -> list[Entry]:
    """The entries of the [sex] table, which lists words under F and M."""
    entries: list[Entry] = []
    for sex, phrases in words_by_sex.items():
        if sex not in SEXES:
            raise ValueError(f"[sex] {sex!r} must be F or M")
        entries += [(phrase, Reading("sex", sex)) for phrase in phrases]
    return entries


def _modality_entries(modality_by_word: dict[str, Any]) -> list[Entry]:
    """The entries of the [modality] table, which gives each word its image modality."""
    entries: list[Entry] = []
    for phrase, image in modality_by_word.items():
        if image not in IMAGE_MODALITIES:
            raise ValueError(
                f"[modality] {phrase!r} must give one of {', '.join(IMAGE_MODALITIES)}"
            )
        entries.append((phrase, Reading("modality", image)))
    return entries


def _ambiguous_entries(meanings_by_word: dict[str, Any]) -> list[Entry]:
    """The entries of the [ambiguous] table: words with several meanings.

    Each meaning comes with the words that search for it.
    """
    entries: list[Entry] = []
    for phrase, meanings in meanings_by_word.items():
        if not isinstance(meanings, dict) or not meanings:
            raise ValueError(
                f"[ambiguous] {phrase!r} must give one meaning or more, each with its words"
            )
        pairs = tuple((str(meaning), str(answer)) for meaning, answer in meanings.items())
        entries.append((phrase, Reading("ambiguous", pairs)))
    return entries


def _lookup(entries: list[Entry]) -> dict[str, Reading]:
    """Each phrase with its one reading.

    Listing a word twice is an error. The exception is a word that sets a sex and an age bound.
    """
    lookup: dict[str, Reading] = {}
    for phrase, reading in entries:
        if phrase not in lookup:
            lookup[phrase] = reading
            continue
        first = lookup[phrase]
        if {first.kind, reading.kind} not in AGE_AND_SEX:
            raise RadgetError(f"radget's word lists {WORDS.name} hold {phrase!r} twice")
        lookup[phrase] = Reading("filters", (first, reading))  # it sets both
    return lookup


# ----------------------------------------------------------------------
# Reading one phrase
# ----------------------------------------------------------------------


class _Match(NamedTuple):
    """The phrase read at the start of the words not yet read."""

    kind: str  # as Reading.kind
    value: Any
    phrase: str  # as typed
    near_miss: str  # the note of a near miss, or ""


def _forms(phrase: str) -> list[str]:
    """The phrase as typed, then without a plural ending (-es or -s) on its last word."""
    head, space, last = phrase.rpartition(" ")
    endings: list[str] = []
    if not last.endswith("ss"):
        endings = [
            ending
            for ending in ("es", "s")
            if last.endswith(ending) and len(last) > len(ending) + 1
        ]
    return [phrase, *(head + space + last.removesuffix(ending) for ending in endings)]


def _classify(phrase: str, known: dict[str, str]) -> Reading | None:
    """What a phrase is, or None.

    A word of the word lists counts only as listed there. A structure, or a word with several
    meanings, also counts in the plural ("livers"). So "ais" is not read as "ai", nor "mans" as
    "man".
    """
    lookup = _words().lookup
    if phrase in lookup:
        return lookup[phrase]
    for form in _forms(phrase):
        if (reading := lookup.get(form)) is not None and reading.kind == "ambiguous":
            return reading
        if form in known:
            return Reading("structure", known[form])
    return None


def _match(tokens: list[str], known: dict[str, str]) -> _Match | None:
    """The reading of the longest phrase that the tokens start with, or None.

    Phrases of up to LONGEST words are tried, longest first. If none is known, they are tried again
    as near misses.

    Raises:
        RadgetError: the phrase has several meanings, so the user has to say which is meant.
    """
    phrases = [" ".join(tokens[:size]) for size in range(min(LONGEST, len(tokens)), 0, -1)]
    for phrase in phrases:
        if (reading := _classify(phrase, known)) is None:
            continue
        if reading.kind == "ambiguous":
            raise _ambiguous(phrase, reading.value)
        return _Match(reading.kind, reading.value, phrase, near_miss="")
    return _near_miss(phrases, known)


def _near_miss(phrases: list[str], known: dict[str, str]) -> _Match | None:
    """The first phrase that is close to a known one, read as that one.

    The known ones here are synonyms, lesion words and words with several meanings.
    """
    lookup = _words().lookup
    asked = {
        phrase: reading.value for phrase, reading in lookup.items() if reading.kind == "ambiguous"
    }
    lesions = {phrase for phrase, reading in lookup.items() if reading.kind == "lesion"}
    candidates = [*known, *asked, *lesions]
    for phrase in phrases:
        if not (close := get_close_matches(phrase, candidates, n=1, cutoff=NEAR)):
            continue
        nearest = close[0]
        note = f"{phrase} → {nearest} (near miss)"
        # a near miss of a word with several meanings asks its question too
        if nearest in asked:
            raise _ambiguous(nearest, asked[nearest], f"{note}: ")
        if nearest in lesions:  # read as the lesion word, as it would be typed right
            return _Match("lesion", None, phrase, note)
        structure = known[nearest]
        return _Match("structure", structure, phrase, f"{phrase} → {structure} (near miss)")
    return None


# ----------------------------------------------------------------------
# What a search cannot read
# ----------------------------------------------------------------------


def _ambiguous(phrase: str, meanings: tuple[tuple[str, str], ...], near: str = "") -> RadgetError:
    """The error for a phrase that does not say enough to search for.

    With several meanings, it asks which is meant and gives the words that search for each. With one
    meaning, it says where IDC records the phrase, or that the reviewed table has no structure.

    Args:
        phrase: the phrase.
        meanings: each meaning with the words that search for it ("" when none do).
        near: the start of the message, for a phrase reached by a near miss.
    """
    if len(meanings) == 1:
        ((meaning, answer),) = meanings
        if answer:
            return RadgetError(f'{near}IDC records {phrase} under {meaning}: try "{answer}".')
        return RadgetError(
            f"{near}radget's reviewed table has no structure for {phrase}. {EXACT_HINT}"
        )
    said = [
        f'{meaning} ("{answer}")'
        if answer
        else f"{meaning} (no structure of radget's reviewed table)"
        for meaning, answer in meanings
    ]
    listed = f"{', '.join(said[:-1])} or {said[-1]}"
    return RadgetError(
        f"{near}{phrase!r} can mean {listed}: which do you mean? Search by its words. {EXACT_HINT}"
    )


def _unknown(words: list[str], known: dict[str, str]) -> RadgetError:
    """The error that names every word not understood.

    Each word comes with the closest known ones. A modality that the word lists leave out ("us" is
    an everyday word) comes with the -m option to give instead.
    """
    said = []
    for word in words:
        if (image := word.upper()) in IMAGE_MODALITIES:
            said.append(f"{word!r} (for the image modality, give -m {image})")
            continue
        close = get_close_matches(word, known, n=3, cutoff=0.6)
        said.append(f"{word!r}" + (f" (closest: {', '.join(close)})" if close else ""))
    return RadgetError(f"radget find does not know {', '.join(said)}. {EXACT_HINT}")


# ----------------------------------------------------------------------
# Reading what was typed
# ----------------------------------------------------------------------


class _PlainWords(NamedTuple):
    """What the typed words come to."""

    clauses: list[Clause]
    said: dict[str, list[Said]]  # filter and lesion values read, by Reading.kind
    near_misses: list[str]
    notes: list[str]


def _typed_words(words: list[str]) -> list[str]:
    """The typed words in lower case, British spellings rewritten, punctuation stripped."""
    text = " ".join(words).lower()
    for old, new in _words().spellings.items():
        text = text.replace(old, new)
    stripped = (word.strip(PUNCTUATION) for word in text.split())
    return [word for word in stripped if word]


def _readings(tokens: list[str], known: dict[str, str]) -> list[_Match]:
    """What the tokens say, read from left to right; raises for words not understood."""
    readings: list[_Match] = []
    unknown: list[str] = []
    while tokens:
        if (match := _match(tokens, known)) is None:
            unknown.append(tokens.pop(0))
        else:
            readings.append(match)
            del tokens[: len(match.phrase.split())]
    if unknown:
        raise _unknown(unknown, known)
    return readings


def _readable_synonyms(rows: list[Term]) -> dict[str, str]:
    """The synonyms find reads: of structures with an accepted organ or lesion row."""
    reachable = {row.structure for row in rows if row.kind in ("organ", "lesion")}
    return {
        synonym: structure for synonym, structure in synonyms().items() if structure in reachable
    }


def _group_by_kind(readings: list[_Match]) -> dict[str, list[Said]]:
    """What the readings say, under each kind, with the words that said it."""
    said: dict[str, list[Said]] = {}
    for match in readings:
        # a "filters" reading holds the two filters that one word sets ("boys")
        parts = match.value if match.kind == "filters" else (Reading(match.kind, match.value),)
        for part in parts:
            said.setdefault(part.kind, []).append(Said(part.value, match.phrase))
    return said


def _plain(words: list[str]) -> _PlainWords:
    """What plain words come to: clauses, filter values and notes.

    A histology word ("sarcoma") is read as any lesion, with a note, because IDC's tables do not
    record what kind of tumour a lesion is. With no structure it would find every lesion, so the
    search stops instead.
    """
    tokens = _typed_words(words)
    rows = [row for row in table() if row.accepted]
    readings = _readings(tokens, _readable_synonyms(rows))
    said = _group_by_kind(readings)
    structures: dict[str, str] = {}  # each structure read, with the first words read as it
    for entry in said.pop("structure", []):
        structures.setdefault(entry.value, entry.phrase)
    histology = [entry.phrase for entry in said.pop("histology", [])]
    if histology and not structures:
        why = f"{histology[0]!r} alone would list every lesion, since {HISTOLOGY}"
        raise RadgetError(f'{why}: say where it is, as in "lung tumour".')
    lesion_words = "lesion" in said or bool(histology)
    clauses: list[Clause] = []
    if structures or lesion_words:
        clauses = structure_clauses(structures, lesion_words, rows)
    notes = [f"{word!r} is read as any lesion: {HISTOLOGY}" for word in histology]
    near_misses = [match.near_miss for match in readings if match.near_miss]
    return _PlainWords(clauses, said, near_misses, notes)


# ----------------------------------------------------------------------
# The search
# ----------------------------------------------------------------------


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
    """The Query for what the user typed and the options they gave.

    Args:
        words: what was typed, one item per command-line argument.
        exact: match each item as text inside IDC's terms, and read no words.
        andor: how the clauses combine, "or" or "and".
        modality: the image modality.
        method: manual, semiautomatic or automatic.
        age_min: the lowest age in years.
        age_max: the highest age in years.
        sex: F or M.
        contrast: only images with a contrast agent recorded.
        collections: only these IDC collections.
        registered: only what radget's registry fetches.

    Raises:
        RadgetError: a word it does not know (every such word is named), a modality that is not an
            image modality, two different modalities, methods, sexes or age bounds among the words,
            an empty age range, a histology word with no structure, or a search with no structure
            and no filter.
    """
    check_andor(andor)
    given = explicit_filters(
        modality=modality, method=method, age_min=age_min, age_max=age_max, sex=sex
    )
    if exact:
        texts = [item.strip() for item in words if item.strip()]
        clauses, notes = exact_clauses(texts)
        plain = _PlainWords(clauses, said={}, near_misses=[], notes=notes)
    else:
        plain = _plain(words)
    chosen = {
        name: resolve_filter(
            name, given=given[name], said=plain.said.get(name, []), notes=plain.notes
        )
        for name in SAYS
    }
    check_age_range(chosen["age_min"], chosen["age_max"])
    contrast = contrast or "contrast" in plain.said
    filters = describe_filters(
        chosen, contrast=contrast, collections=collections, registered=registered
    )
    if not plain.clauses and not filters:
        raise RadgetError(
            "name a structure or give a filter (for example -m CT, --method manual, --age-max 17)"
        )
    labels = (clause.label for clause in plain.clauses)
    return Query(
        clauses=tuple(plain.clauses),
        andor=andor,
        contrast=contrast,
        collections=tuple(collections),
        registered=registered,
        understood=(*filters, *plain.near_misses, *labels),
        notes=tuple(plain.notes),
        **chosen,
    )
