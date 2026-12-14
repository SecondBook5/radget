"""Draft what one IDC term denotes, from the NCI Thesaurus, the term patterns and the organ names.

The first of these that applies drafts the term:

1. ncit_exact: the term, ignoring case, is a name of an NCI Thesaurus concept.
2. pattern:<name>: the term matches a pattern of data/idc_term_patterns.toml. The pattern gives
   the structure, NCI Thesaurus code and kind, and the group of the term that holds the site.
3. fuzzy: RapidFuzz's best match (WRatio, FUZZY_CUTOFF or more) among the names of the concepts
   of a known kind.
4. sapbert (semantic drafting only): the nearest of those names by the cosine of SapBERT's [CLS]
   embeddings, computed as its model card does.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from typing import Any, NamedTuple

from radget.curation import ncit
from radget.curation.ncit import Concept

# ----------------------------------------------------------------------
# Thresholds and kinds
# ----------------------------------------------------------------------


FUZZY_CUTOFF = 90
# WRatio gives a short name 90 inside any term that holds it ("0" in "cork_03"), so shorter names
# are not searched.
SHORTEST_NAME = 4
# Two-letter organ names are abbreviations that terms use otherwise: LT (Left Thigh), OS, US.
SHORTEST_ORGAN = 3
# Experimental Organism Diagnosis and Anatomical Concept, as of NCI Thesaurus 26.11e
EXPERIMENTAL_ROOTS = ("C22187", "C22188")
# The kind that each semantic type gives, spelled as in the FLAT file. These are types (NCI
# Thesaurus 26.11e) of the concepts that IDC v25's terms name exactly. Types that give no kind are
# left out: Conceptual Entity, Intellectual Product, Quantitative Concept, Gene or Genome,
# Congenital Abnormality, Disease or Syndrome, Cell Component and others, and Finding, which there
# is a mass as often as a sign.
KIND_BY_SEMANTIC_TYPE = {
    "Body Part, Organ, or Organ Component": "organ",
    "Anatomical Structure": "organ",
    "Tissue": "organ",
    "Body Location or Region": "organ",
    "Body Space or Junction": "organ",
    "Neoplastic Process": "lesion",
}
WORD = re.compile(r"[^\W_]+")


# ----------------------------------------------------------------------
# Patterns and names
# ----------------------------------------------------------------------


@dataclass(frozen=True)
class Pattern:
    """A pattern of IDC terms; organ_group names the regex group that holds the site."""

    name: str
    regex: re.Pattern[str]
    kind: str
    organ_group: str
    structure: str
    ncit: str


def kind_of(c: Concept) -> str:
    """The kind a concept's semantic types give; empty when they give none, or two."""
    kinds = {KIND_BY_SEMANTIC_TYPE.get(semantic_type) for semantic_type in c.semantic_types}
    return (kinds.pop() or "") if len(kinds) == 1 else ""


def _words(text: str) -> str:
    """Text as organ names are compared: its words, casefolded, one space apart."""
    return " ".join(WORD.findall(text.casefold()))


def _ranked(
    concepts: Iterable[Concept], key: Callable[[str], str], only: set[str] | None = None
) -> dict[str, list[str]]:
    """Each name with the sorted codes of the concepts it fits best.

    A name fits a concept best as its preferred name, then as another synonym, then as its display
    name. Names are stored as key() turns them. When only is given, just the names in it are kept.
    """
    ranks: dict[str, dict[str, int]] = {}
    for concept in concepts:
        names_by_rank = (concept.synonyms[:1], concept.synonyms[1:], (concept.name,))
        for rank, names in enumerate(names_by_rank):
            for name in names:
                keyed = key(name)
                if keyed and (only is None or keyed in only):
                    codes = ranks.setdefault(keyed, {})
                    codes[concept.code] = min(codes.get(concept.code, rank), rank)
    return {name: _best(codes) for name, codes in ranks.items()}


def _best(ranks: dict[str, int]) -> list[str]:
    """The codes of the best (lowest) rank, sorted."""
    lowest = min(ranks.values())
    return sorted(code for code, rank in ranks.items() if rank == lowest)


class NamedOrgan(NamedTuple):
    """The organ that a text names."""

    organ: str  # "" when the text names none, or two of the longest length
    total: int  # how many organs it names in all


# ----------------------------------------------------------------------
# Drafting a row
# ----------------------------------------------------------------------


class Drafter:
    """Drafts rows from the concepts, the patterns and the bundled table's organ synonyms.

    Concepts of other species (EXPERIMENTAL_ROOTS and below) are never drafted.
    """

    def __init__(
        self,
        concepts: dict[str, Concept],
        wanted: set[str],
        organ_synonyms: dict[str, str],
        rapidfuzz: Any,
    ):
        experimental = ncit.descendants(concepts, EXPERIMENTAL_ROOTS)
        self.concepts = {
            code: concept for code, concept in concepts.items() if code not in experimental
        }
        self.rapidfuzz = rapidfuzz
        self.exact = _ranked(self.concepts.values(), str.casefold, wanted)
        known = [concept for concept in self.concepts.values() if kind_of(concept)]
        self.organs = self._organ_names(known, organ_synonyms)
        searchable = self._searchable_names(known)
        self.names = sorted(searchable)
        self.codes = [sorted(searchable[name]) for name in self.names]

    def _organ_names(
        self, known: list[Concept], organ_synonyms: dict[str, str]
    ) -> dict[str, set[str]]:
        """Each organ name, as _words gives it, with the organs it names."""
        ranked = _ranked((concept for concept in known if kind_of(concept) == "organ"), _words)
        organs = {
            name: {self.concepts[code].name for code in codes} for name, codes in ranked.items()
        }
        for synonym, organ in organ_synonyms.items():
            organs.setdefault(_words(synonym), set()).add(organ)
        return {name: named for name, named in organs.items() if len(name) >= SHORTEST_ORGAN}

    def _searchable_names(self, known: list[Concept]) -> dict[str, set[str]]:
        """Each name that fuzzy and semantic drafting search, with the codes it may stand for."""
        searchable: dict[str, set[str]] = {}
        for name, codes in _ranked(known, str.casefold).items():
            if len(processed := self.rapidfuzz.utils.default_process(name)) >= SHORTEST_NAME:
                searchable.setdefault(processed, set()).update(codes)
        return searchable

    def organ(self, text: str, own: set[str]) -> NamedOrgan:
        """The organ that a text names, and how many organs it names in all.

        The organ is the longest organ name that the text holds as whole words, not counting the
        names in own (those of the drafted concept). It is "" when the text holds none, or when the
        longest names are of two organs. Organ names are those of the concepts of kind organ and the
        bundled table's synonyms of its organs, if they have SHORTEST_ORGAN characters or more.
        """
        words = _words(text).split()
        found = {}
        for start in range(len(words)):
            for end in range(start + 1, len(words) + 1):
                phrase = " ".join(words[start:end])
                if phrase in self.organs and phrase not in own:
                    found[phrase] = self.organs[phrase]
        if not found:
            return NamedOrgan("", 0)
        longest = max(len(name) for name in found)
        organs = set().union(*(v for k, v in found.items() if len(k) == longest))
        total = len(set().union(*found.values()))
        return NamedOrgan(organs.pop() if len(organs) == 1 else "", total)

    def concept(
        self, row: dict[str, Any], codes: list[str], how: str, score: float | str = ""
    ) -> None:
        """Fill a row from the concepts drafted for it.

        Several concepts make the row ambiguous: all their codes are listed, those of a known kind
        first, and the first is drafted. A structure of kind organ that names no other organ is its
        own organ.

        The row is accepted automatically (accept "auto") only for an exact name of one concept of a
        known kind, and when its organ is not in doubt:

        - an organ's term names no other organ (the organ of a part is for the reviewer to check);
        - a lesion's term names one organ at most.
        """
        codes = sorted(codes, key=lambda code: (not kind_of(self.concepts[code]), code))
        first = self.concepts[codes[0]]
        kind = kind_of(first)
        own_names = {_words(name) for name in (first.name, *first.synonyms)}
        organ, total = self.organ(row["term"], own_names)
        if kind == "organ" and not total:
            organ = first.name
        sure = total <= (0 if kind == "organ" else 1)
        auto = how == "ncit_exact" and kind and len(codes) == 1 and sure
        row.update(
            structure=first.name,
            organ=organ,
            kind=kind,
            ncit="|".join(codes),
            drafted_by=how,
            score=score,
        )
        row["accept"] = "auto" if auto else ""

    def draft(self, row: dict[str, Any], pats: list[Pattern]) -> bool:
        """Fill a row by an exact name, a pattern or a near name.

        False when none applies; then only the organ that the term names is filled in.
        """
        term = row["term"]
        if codes := self.exact.get(term.casefold()):
            self.concept(row, codes, "ncit_exact")
            return True
        if self._draft_by_pattern(row, pats) or self._draft_by_near_name(row):
            return True
        row["organ"] = self.organ(term, set()).organ
        return False

    def _draft_by_pattern(self, row: dict[str, Any], term_patterns: list[Pattern]) -> bool:
        """Fill a row by the first pattern that matches its term; False when none does."""
        for pattern in term_patterns:
            if match := pattern.regex.fullmatch(row["term"]):
                site = match.group(pattern.organ_group) if pattern.organ_group else None
                organ = self.organ(site, set()).organ if site else ""
                row.update(
                    structure=pattern.structure,
                    organ=organ,
                    kind=pattern.kind,
                    ncit=pattern.ncit,
                    drafted_by=f"pattern:{pattern.name}",
                )
                return True
        return False

    def _draft_by_near_name(self, row: dict[str, Any]) -> bool:
        """Fill a row from the name RapidFuzz finds nearest; False when none is near enough."""
        best = self.rapidfuzz.process.extractOne(
            self.rapidfuzz.utils.default_process(row["term"]),
            self.names,
            scorer=self.rapidfuzz.fuzz.WRatio,
            score_cutoff=FUZZY_CUTOFF,
        )
        if best is None:
            return False
        _, score, index = best
        self.concept(row, self.codes[index], "fuzzy", round(float(score), 1))
        return True

    def semantic(self, rows: list[dict[str, Any]], embed: Callable[[list[str]], Any]) -> None:
        """Draft each row from the name nearest its term by the cosine of their embeddings."""
        import numpy as np

        found = embed([row["term"] for row in rows])
        names = embed(self.names)
        names = names / np.linalg.norm(names, axis=1, keepdims=True)
        for row, vector in zip(rows, found, strict=True):
            cosines = names @ (vector / np.linalg.norm(vector))
            best = int(cosines.argmax())
            self.concept(row, self.codes[best], "sapbert", round(float(cosines[best]), 3))
