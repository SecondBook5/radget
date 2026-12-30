"""Checks of single values read from TOML: each returns the value, typed, or raises ConfigError.

Also the rule that matches a file name with a clinical entry, which the registry and the clinical
folder share.
"""

from __future__ import annotations

import re
from fnmatch import fnmatchcase
from typing import Any, TypeGuard

from radget.errors import ConfigError


def plain_file_name(name: str) -> bool:
    """Whether a name is a plain file name: no separator, control character or leading dot."""
    return (
        bool(name)
        and name.isprintable()
        and not name.startswith(".")
        and not set(name) & {"/", "\\"}
    )


def clinical_matches(name: str, entry: str) -> bool:
    """Whether a file name is the clinical entry, or matches it as a glob (case-sensitive).

    The registry checks its entries with this rule, and the clinical folder picks files with it.
    A name that holds glob characters, such as a[1].csv, matches itself.
    """
    return name == entry or fnmatchcase(name, entry)


def path_matches(path: str, pattern: str) -> bool:
    """Whether a path in a repository matches a pattern, folder by folder (case-sensitive).

    `*` stays within one folder, and a `**` part stands for any number of folders: images/*.nii.gz
    takes images/a.nii.gz but not images/old/a.nii.gz, which **/a.nii.gz takes.
    """
    return _parts_match(path.split("/"), pattern.split("/"))


def _parts_match(parts: list[str], wanted: list[str]) -> bool:
    if not wanted:
        return not parts
    if wanted[0] == "**":
        return any(_parts_match(parts[start:], wanted[1:]) for start in range(len(parts) + 1))
    return bool(parts) and fnmatchcase(parts[0], wanted[0]) and _parts_match(parts[1:], wanted[1:])


def is_whole_number(value: object) -> TypeGuard[int]:
    """Whether a value is an integer (a bool is not one)."""
    return isinstance(value, int) and not isinstance(value, bool)


def read_strings(
    value: object, where: str, pattern: re.Pattern[str] | None = None, empty: bool = False
) -> tuple[str, ...]:
    """A list of different strings, each matching pattern.

    empty also allows an empty list, or no list.
    """
    if value is None and empty:
        return ()
    if (
        not isinstance(value, list)
        or (not value and not empty)
        or not all(isinstance(v, str) for v in value)
    ):
        raise ConfigError(f"{where} must be a {'' if empty else 'non-empty '}list of strings")
    bad = [v for v in value if pattern is not None and not pattern.match(v)]
    if bad:
        raise ConfigError(f"{where} has malformed entries: {bad}")
    if len(set(value)) != len(value):
        raise ConfigError(f"{where} lists an entry twice")
    return tuple(value)


def read_text(entry: dict[str, Any], key: str, where: str, required: bool = True) -> str:
    """The string at entry[key], or "" when it is absent and not required."""
    value = entry.get(key, "")
    if not isinstance(value, str) or (required and not value.strip()):
        raise ConfigError(f"{where} needs {key} (a non-empty string)")
    return value


def read_pubmed_ids(value: object, where: str) -> tuple[int, ...]:
    """A list of PubMed ids, or none when the key is absent."""
    if value is None:
        return ()
    if not isinstance(value, list) or not all(is_whole_number(v) for v in value):
        raise ConfigError(f"{where} must be a list of PubMed ids (integers)")
    return tuple(value)


def read_size(value: object, where: str) -> int:
    """A size in bytes, 0 or more."""
    if not is_whole_number(value) or value < 0:
        raise ConfigError(f"{where} must be a size in bytes (a whole number)")
    return value
