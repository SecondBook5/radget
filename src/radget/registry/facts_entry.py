"""Read a [datasets.<id>.facts] table into Facts."""

from __future__ import annotations

import datetime
import re
from collections.abc import Callable
from typing import Any

from radget.errors import ConfigError
from radget.registry.facts import (
    ANNOTATION_KINDS,
    ANNOTATION_METHODS,
    CATEGORIES,
    RELATION_KINDS,
    RELATION_STATUSES,
    Annotation,
    Endpoint,
    Facts,
    Relation,
)
from radget.registry.schema import ID, SENTENCE
from radget.registry.values import is_whole_number, read_strings, read_text

DISEASE = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")
KEYS = {
    "checked",
    "diseases",
    "everyone_has",
    "counts",
    "phases",
    "annotations",
    "variables",
    "endpoints",
    "related",
    "cautions",
}


def parse_facts(table: object, where: str) -> Facts | None:
    """The facts of one dataset, checked, or None when it has none.

    Raises:
        ConfigError: the table is malformed. Whether its groups and related datasets exist is
            checked by check_names and by the registry.
    """
    if table is None:
        return None
    where = f"{where} facts"
    if not isinstance(table, dict) or set(table) - KEYS:
        raise ConfigError(f"{where} must be a table with only {sorted(KEYS)}")
    checked = table.get("checked")
    if not isinstance(checked, datetime.date):
        raise ConfigError(f"{where} needs checked = YYYY-MM-DD, the day its sources were read")
    return Facts(
        checked=checked.isoformat(),
        diseases=read_strings(table.get("diseases"), f"{where} diseases", DISEASE, empty=True),
        everyone_has=read_strings(
            table.get("everyone_has"), f"{where} everyone_has", DISEASE, empty=True
        ),
        counts=_read_counts(table.get("counts", {}), where),
        phases=read_strings(table.get("phases"), f"{where} phases", SENTENCE, empty=True),
        annotations=_each(table, "annotations", _read_annotation, where),
        variables=_read_variables(table.get("variables", {}), where),
        endpoints=_each(table, "endpoints", _read_endpoint, where),
        related=_each(table, "related", _read_relation, where),
        cautions=read_strings(table.get("cautions"), f"{where} cautions", SENTENCE, empty=True),
    )


def check_names(facts: Facts | None, groups: set[str], where: str) -> None:
    """Raise ConfigError when an annotation names a group the dataset does not have."""
    for annotation in facts.annotations if facts else ():
        if annotation.group and annotation.group not in groups:
            raise ConfigError(f"{where} facts: no group {annotation.group!r} for an annotation")


def _each[T](
    table: dict[str, Any], key: str, read: Callable[[dict[str, Any], str], T], where: str
) -> tuple[T, ...]:
    """The entries of a list of tables, each read."""
    entries = table.get(key, [])
    if not isinstance(entries, list) or not all(isinstance(entry, dict) for entry in entries):
        raise ConfigError(f"{where} {key} must be a list of tables")
    return tuple(read(entry, f"{where} {key} #{number}") for number, entry in enumerate(entries, 1))


def _only(entry: dict[str, Any], keys: set[str], where: str) -> None:
    if set(entry) - keys:
        raise ConfigError(f"{where} has unknown keys {sorted(set(entry) - keys)}")


def _one_of(entry: dict[str, Any], key: str, allowed: tuple[str, ...], where: str) -> str:
    value = read_text(entry, key, where)
    if value not in allowed:
        raise ConfigError(f"{where}: {key} must be one of {allowed}")
    return value


def _read_counts(value: object, where: str) -> tuple[tuple[str, int], ...]:
    if not isinstance(value, dict) or not all(
        ID.match(unit) and is_whole_number(count) and count > 0 for unit, count in value.items()
    ):
        raise ConfigError(f"{where} counts must be a table of unit = how many")
    return tuple(value.items())


def _read_variables(value: object, where: str) -> tuple[tuple[str, tuple[str, ...]], ...]:
    if not isinstance(value, dict) or set(value) - set(CATEGORIES):
        raise ConfigError(f"{where} variables must be a table with only {CATEGORIES}")
    return tuple(
        (category, read_strings(value[category], f"{where} variables.{category}", SENTENCE))
        for category in CATEGORIES
        if category in value
    )


def _read_annotation(entry: dict[str, Any], where: str) -> Annotation:
    _only(entry, {"of", "kind", "made", "group"}, where)
    return Annotation(
        of=read_strings(entry.get("of"), f"{where} of", SENTENCE),
        kind=_one_of(entry, "kind", ANNOTATION_KINDS, where),
        made=_one_of(entry, "made", ANNOTATION_METHODS, where),
        group=read_text(entry, "group", where, required=False),
    )


def _read_endpoint(entry: dict[str, Any], where: str) -> Endpoint:
    _only(entry, {"name", "event", "time", "unit", "origin", "file", "note"}, where)
    timed = bool(entry.get("time"))
    return Endpoint(
        name=read_text(entry, "name", where),
        event=read_text(entry, "event", where),
        time=read_text(entry, "time", where, required=False),
        unit=read_text(entry, "unit", where, required=timed),
        origin=read_text(entry, "origin", where, required=timed),
        file=read_text(entry, "file", where),
        note=read_text(entry, "note", where, required=False),
    )


def _read_relation(entry: dict[str, Any], where: str) -> Relation:
    _only(entry, {"dataset", "kind", "status", "note"}, where)
    dataset = read_text(entry, "dataset", where)
    if not ID.match(dataset):
        raise ConfigError(f"{where}: dataset must be a registered dataset id")
    return Relation(
        dataset=dataset,
        kind=_one_of(entry, "kind", RELATION_KINDS, where),
        status=_one_of(entry, "status", RELATION_STATUSES, where),
        note=read_text(entry, "note", where),
    )
