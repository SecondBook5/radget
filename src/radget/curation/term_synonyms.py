"""The synonyms of find's term table, which `radget terms promote` rebuilds.

The words that name an accepted row's structure are the names of its NCI Thesaurus concept, and
the synonyms a person added (origin radget). A person's synonym wins over an NCI Thesaurus name.
An NCI Thesaurus name that would name two structures is left out and listed.
"""

from __future__ import annotations

from typing import Any, NamedTuple

from radget.curation.ncit import Concept
from radget.discovery import vocabulary


class Synonym(NamedTuple):
    """One row of the synonyms file."""

    structure: str
    synonym: str
    origin: str


def rebuild(
    table: list[vocabulary.Term], concepts: dict[str, Concept], added: list[Synonym]
) -> tuple[list[dict[str, str]], list[dict[str, Any]]]:
    """The synonyms file's rows, sorted, and the names left out.

    Structures are compared as the table spells them, and names ignoring case.

    Args:
        table: the term table as it would be written.
        concepts: the NCI Thesaurus release, by code.
        added: the synonyms a person added, as added_by_a_person gives them.

    Returns:
        The rows, and each name left out with the structures it names and the one kept ("" for
        none).
    """
    by_a_person: dict[str, Synonym] = {}
    for structure, synonym, origin in added:
        by_a_person.setdefault(synonym.casefold(), Synonym(structure, synonym, origin))
    rows = dict(by_a_person)
    left_out: list[dict[str, Any]] = []
    for key, found in sorted(_ncit_names(table, concepts).items()):
        structures = {row.structure for row in found}
        kept = by_a_person[key].structure if key in by_a_person else ""  # it stays
        clash = bool(structures - {kept}) if kept else len(structures) > 1
        if clash:
            named = sorted(structures | ({kept} if kept else set()))
            left_out.append({"synonym": key, "structures": named, "kept": kept})
        elif key not in rows:
            rows[key] = found[0]
    ordered = sorted(
        rows.values(), key=lambda row: (row.structure.casefold(), row.synonym.casefold())
    )
    return [row._asdict() for row in ordered], left_out


def _ncit_names(
    table: list[vocabulary.Term], concepts: dict[str, Concept]
) -> dict[str, list[Synonym]]:
    """The NCI Thesaurus names of the accepted rows' structures, by the name casefolded."""
    names: dict[str, list[Synonym]] = {}
    for term in table:
        if term.accepted and (concept := concepts.get(term.ncit)) is not None:
            origin = f"{vocabulary.NCIT_ORIGIN}{concept.code}"
            for name in dict.fromkeys((concept.name, *concept.synonyms)):
                row = Synonym(term.structure, name, origin)
                names.setdefault(name.casefold(), []).append(row)
    return names


def added_by_a_person(elsewhere: list[str]) -> list[Synonym]:
    """The bundled synonyms that a person added (origin radget).

    The others are rebuilt from the NCI Thesaurus. These rows are problems, by the file's line: one
    with an empty cell or an unknown origin, and a person's synonym that an earlier row gives to
    another structure.

    Args:
        elsewhere: the list the problems are added to.
    """
    if not vocabulary.SYNONYMS.exists():  # before the first promote
        return []
    added: list[Synonym] = []
    # each synonym of a person's, casefolded: its line and structure
    first_use: dict[str, tuple[int, str]] = {}
    file_name = vocabulary.SYNONYMS.name
    for line, (structure, synonym, origin) in vocabulary.read_rows(
        vocabulary.SYNONYMS, vocabulary.SYNONYM_COLUMNS, "term synonyms"
    ):
        if problem := vocabulary.synonym_row_problem(structure, synonym, origin):
            elsewhere.append(f"{file_name} line {line}: {problem}")
        elif origin == vocabulary.RADGET_ORIGIN:
            first_line, other = first_use.setdefault(synonym.casefold(), (line, structure))
            if other != structure:
                why = (
                    f"the synonym {synonym.casefold()!r} names two structures, {other!r} "
                    f"(line {first_line}) and {structure!r}"
                )
                elsewhere.append(f"{file_name} line {line}: {why}")
            else:
                added.append(Synonym(structure, synonym, origin))
    return added
