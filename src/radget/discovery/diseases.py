"""The disease vocabulary (data/diseases.toml): names, wider terms and synonyms.

A registry entry names its diseases by key. A search may use any name, and a search for a wider
term finds the narrower ones: kidney cancer finds a cohort of clear cell renal cell carcinoma.
"""

from __future__ import annotations

import difflib
import functools
import re
import tomllib
from collections.abc import Iterable
from dataclasses import dataclass
from importlib import resources

from radget.errors import ConfigError, RadgetError

KEYS = {"name", "parents", "synonyms"}


@dataclass(frozen=True)
class Disease:
    """One disease: its key, the name people read, its wider terms and its other names."""

    key: str
    name: str
    parents: tuple[str, ...] = ()
    synonyms: tuple[str, ...] = ()


def _plain(text: str) -> str:
    """A name for comparison: lower case, with single spaces for hyphens and the like."""
    return " ".join(re.findall(r"[a-z0-9]+", text.lower().replace("tumour", "tumor")))


@functools.cache
def load() -> dict[str, Disease]:
    """The vocabulary, by key.

    Raises:
        ConfigError: the file names an unknown parent, or gives one name to two diseases.
    """
    text = resources.files("radget.data").joinpath("diseases.toml").read_text("utf-8")
    found = {}
    for key, entry in tomllib.loads(text).items():
        if set(entry) - KEYS or not entry.get("name"):
            raise ConfigError(f"diseases.toml: {key} takes only {sorted(KEYS)}, and needs a name")
        found[key] = Disease(
            key, entry["name"], tuple(entry.get("parents", ())), tuple(entry.get("synonyms", ()))
        )
    for disease in found.values():
        if set(disease.parents) - set(found):
            raise ConfigError(f"diseases.toml: {disease.key} has an unknown parent")
    _names(found)
    return found


def _names(vocabulary: dict[str, Disease]) -> dict[str, str]:
    """The key each name stands for."""
    names: dict[str, str] = {}
    for disease in vocabulary.values():
        for text in (disease.key, disease.name, *disease.synonyms):
            if names.setdefault(_plain(text), disease.key) != disease.key:
                raise ConfigError(f"diseases.toml: {text!r} names two diseases")
    return names


def _near(plain: str, names: dict[str, str]) -> list[str]:
    """The diseases with a name, or a word of a name, that is spelled almost like this."""
    close = difflib.get_close_matches(plain, names, 4)
    words = {word for name in names for word in name.split() if len(word) > 3}
    alike = set(difflib.get_close_matches(plain, words, 1))
    close += [name for name in names if alike & set(name.split())]
    return list(dict.fromkeys(names[name] for name in close))[:6]


def resolve(text: str) -> str:
    """The key of the disease a user named.

    Raises:
        RadgetError: the vocabulary has no such name. The message gives the nearest ones.
    """
    names = _names(load())
    key = names.get(_plain(text))
    if key is None:
        near = _near(_plain(text), names)
        hint = f"; did you mean {', '.join(near)}?" if near else ""
        raise RadgetError(f"no disease {text!r} in radget's vocabulary{hint}")
    return key


def narrower(key: str) -> set[str]:
    """The disease and every narrower one."""
    found = {key}
    while True:
        more = {d.key for d in load().values() if set(d.parents) & found} - found
        if not more:
            return found
        found |= more


@functools.cache
def meant(text: str) -> frozenset[str]:
    """The disease a user named and every narrower one, by key. A search asks it per dataset.

    Raises:
        RadgetError: the vocabulary has no such name.
    """
    return frozenset(narrower(resolve(text)))


def names(keys: Iterable[str]) -> list[str]:
    """The names people read."""
    vocabulary = load()
    return [vocabulary[key].name for key in keys]
