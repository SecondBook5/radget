"""The structure clauses of a `radget find` query, built from the term table.

- An organ word ("liver") finds the accepted organ rows of the organ and its parts. It never finds
  its lesions, points or target volumes, nor SEG anatomic regions.
- A SEG anatomic region only says where a lesion is. So a structure that IDC names only that way
  (neck, groin) stops the search unless a lesion word comes with it ("neck tumour").
- A lesion word finds the accepted lesion rows. With an organ word it finds that organ's lesions,
  and SEG series that pair a lesion segment type with a region of the organ. A specific lesion
  ("nodule") pairs with an organ the same way.
- With --exact, each item is not split into words. It is matched as text inside every term of the
  table, accepted or not.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass

from radget.discovery.vocabulary import Term, table
from radget.errors import RadgetError

EXACT_HINT = "Use --exact to match IDC's own terms as text."


@dataclass(frozen=True)
class Clause:
    """One thing the user named.

    An annotation series satisfies the clause if it holds any (source, term) of `terms`. A SEG
    series also satisfies it if it holds a segment type from the first set of `seg_pairs` and an
    anatomic region from the second. `label` says how the word was read, for the "understood" line.
    """

    terms: frozenset[tuple[str, str]]
    seg_pairs: tuple[frozenset[str], frozenset[str]] | None = None
    label: str = ""


def _source_terms(rows: Iterable[Term]) -> frozenset[tuple[str, str]]:
    """The (source, term) of each row."""
    return frozenset((row.source, row.term) for row in rows)


def structure_clauses(
    structures: dict[str, str], lesion_words: bool, rows: list[Term]
) -> list[Clause]:
    """The clauses of the structures and lesions read, from the accepted rows.

    Args:
        structures: each structure read, with the words read as it, which an error quotes.
        lesion_words: whether a lesion word was read.
        rows: the accepted rows of the term table.

    Returns:
        The clauses (see the module docstring).

    Raises:
        RadgetError: a structure IDC names only as the site of a lesion was asked for alone, or a
            clause would have no reviewed term.
    """
    lesion_rows = [row for row in rows if row.kind == "lesion"]
    organs: list[str] = []
    # the lesions asked for, each with its name and its rows
    lesions: list[tuple[str, list[Term]]] = []
    if lesion_words:
        lesions.append(("lesion", lesion_rows))
    for name in structures:
        if any(row.structure == name for row in lesion_rows):
            lesions.append((name.lower(), [row for row in lesion_rows if row.structure == name]))
        else:
            organs.append(name)
    if not lesions:
        _refuse_sites_alone(organs, structures, rows)
        clauses = [
            Clause(_source_terms(_parts(organ, rows)), label=f"structure {organ.lower()}")
            for organ in organs
        ]
    elif not organs:
        clauses = [
            Clause(_source_terms(found), label=f"structure {name}") for name, found in lesions
        ]
    else:
        clauses = [
            _lesions_in(organ, name=name, lesion_rows=found, rows=rows)
            for organ in organs
            for name, found in lesions
        ]
    if empty := [clause.label for clause in clauses if not clause.terms and not clause.seg_pairs]:
        raise RadgetError(f"radget has no reviewed IDC term for {', '.join(empty)}. {EXACT_HINT}")
    return clauses


def _refuse_sites_alone(organs: list[str], structures: dict[str, str], rows: list[Term]) -> None:
    """Refuse an organ that IDC names only as the site of a lesion, asked for with no lesion."""
    sites = [organ for organ in organs if not _parts(organ, rows) and _regions(organ, rows)]
    if not sites:
        return
    names = ", ".join(organ.lower() for organ in sites)
    example = f'"{structures[sites[0]]} tumour"'
    why = (
        f"IDC names {names} only as the site of a lesion (a SEG's anatomic region), "
        "not as a structure alone"
    )
    raise RadgetError(f"{why}: add a lesion word, as in {example}.")


def _organ_rows(organ: str, rows: list[Term]) -> list[Term]:
    """The accepted organ rows of an organ and its parts."""
    return [row for row in rows if row.kind == "organ" and organ in (row.organ, row.structure)]


def _parts(organ: str, rows: list[Term]) -> list[Term]:
    """The accepted organ rows of an organ and its parts, without the SEG anatomic regions."""
    return [row for row in _organ_rows(organ, rows) if row.source != "seg_region"]


def _regions(organ: str, rows: list[Term]) -> list[Term]:
    """The accepted SEG anatomic regions of an organ and its parts."""
    return [row for row in _organ_rows(organ, rows) if row.source == "seg_region"]


def _lesions_in(organ: str, *, name: str, lesion_rows: list[Term], rows: list[Term]) -> Clause:
    """The clause for one kind of lesion in an organ.

    It holds the given lesion rows that belong to the organ, and the SEG pairs of a lesion type with
    a region of the organ.
    """
    types = frozenset(row.term for row in lesion_rows if row.source == "seg_type")
    regions = frozenset(row.term for row in _regions(organ, rows))
    return Clause(
        terms=_source_terms(row for row in lesion_rows if row.organ == organ),
        seg_pairs=(types, regions) if types and regions else None,
        label=f"structure {name} in {organ.lower()}",
    )


def exact_clauses(items: list[str]) -> tuple[list[Clause], list[str]]:
    """One clause per item: every term of the table, reviewed or not, that has the item inside it.

    Args:
        items: the texts to look for, matched ignoring case.

    Returns:
        The clauses, and notes on the items that also match unreviewed terms.

    Raises:
        RadgetError: an item is in no term.
    """
    clauses, notes, missing = [], [], []
    for item in items:
        found = [row for row in table() if item.casefold() in row.term.casefold()]
        if not found:
            missing.append(repr(item))
            continue
        clauses.append(Clause(_source_terms(found), label=f'text "{item}"'))
        if unreviewed := sorted({row.term for row in found if not row.accepted}):
            notes.append(
                f"{item!r} also matches {len(unreviewed)} unreviewed term(s), such as "
                f"{unreviewed[0]!r}"
            )
    if missing:
        raise RadgetError(f"no term in IDC's annotation tables contains {', '.join(missing)}")
    return clauses, notes
