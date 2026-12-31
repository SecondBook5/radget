"""Cohort recipes: which datasets, and what each patient must have. One TOML file each.

radget ships some in data/recipes/. A user's own is the same file, given by its path, so a study can
publish the definition of its cohort. Every recipe has a version, which the lockfile records.
"""

from __future__ import annotations

import json
import math
import re
import tomllib
from collections.abc import Iterable
from dataclasses import asdict, dataclass, fields, replace
from pathlib import Path
from typing import Any

from radget.assembly import vocabulary
from radget.discovery import diseases, facts_filter
from radget.discovery.facts_filter import Needs
from radget.errors import ConfigError, RadgetError
from radget.registry import Dataset

FOLDER = Path(__file__).resolve().parents[1] / "data" / "recipes"
SCHEMA = 1
NAME = re.compile(r"[a-z0-9][a-z0-9-]{0,63}")
SEGMENTATION = ("", "any", "expert")
SELECT_KINDS = {"str | None": str, "int | None": int, "bool": bool}  # how Needs writes them
NAMED = {str: "a text", int: "a whole number", bool: "true or false"}


type Values = tuple[tuple[str, tuple[str, ...]], ...]  # (concept, the values that count)


@dataclass(frozen=True)
class Criteria:
    """What one patient's records must show. An empty criterion passes everyone."""

    modalities: tuple[str, ...] = ()  # at least one of these
    all_modalities: tuple[str, ...] = ()  # every one of these
    diseases: tuple[str, ...] = ()  # at least one of these, or a narrower one, by any name
    outcomes: tuple[str, ...] = ()  # each with a known event and time
    known: tuple[str, ...] = ()  # concepts with a value
    values: Values = ()  # concept: one of these values
    treatments: tuple[str, ...] = ()  # at least one of these types
    segmentation: str = ""  # any, or expert: not made by software alone
    molecular: bool = False
    pathology: bool = False
    min_timepoints: int = 0  # days with a radiology exam
    min_phases: int = 0  # contrast phases of CT or MR
    exam_before: str = ""  # an exam before this event: diagnosis or treatment
    exam_after: str = ""  # an exam after this event
    within_days: int = 0  # how far from the event such an exam is at most


@dataclass(frozen=True)
class Recipe:
    """A named, versioned definition of a cohort."""

    name: str
    version: str
    title: str
    description: str = ""
    datasets: tuple[str, ...] = ()  # in order: the first that has a person speaks for them
    select: tuple[tuple[str, Any], ...] = ()  # or datasets chosen by what the registry documents
    include: Criteria = Criteria()
    exclude: Criteria = Criteria()  # a patient who meets any of these is left out
    notes: tuple[str, ...] = ()

    @property
    def required(self) -> Criteria:
        """What a patient must show. A disease that chose the datasets is asked of each patient."""
        disease = dict(self.select).get("disease")
        if disease is None or self.include.diseases:
            return self.include
        return replace(self.include, diseases=(disease,))

    def as_dict(self) -> dict[str, Any]:
        """The recipe as a TOML file or lockfile holds it, without what is empty."""
        plain: dict[str, Any] = {"schema": SCHEMA}
        for name, value in asdict(self).items():
            if name in ("include", "exclude"):
                value = {key: _plain(key, part) for key, part in value.items() if part}
            elif name == "select":
                value = dict(value)
            if value:
                plain[name] = list(value) if isinstance(value, tuple) else value
        return plain


def _plain(key: str, value: Any) -> Any:
    if key == "values":
        return {concept: list(allowed) for concept, allowed in value}
    return list(value) if isinstance(value, tuple) else value


# ----------------------------------------------------------------------
# Reading
# ----------------------------------------------------------------------


def bundled() -> list[Recipe]:
    """The recipes radget ships, by name."""
    return [load(path) for path in sorted(FOLDER.glob("*.toml"))]


def find(name: str | Path) -> Recipe | None:
    """The recipe of this name, or in this file. None when radget ships none of the name.

    Raises:
        RadgetError: the path ends in .toml and there is no such file.
    """
    text = str(name)
    if text.endswith(".toml"):
        path = Path(name).expanduser()
        if not path.is_file():
            raise RadgetError(f"no recipe file at {path}")
        return load(path)
    path = FOLDER / f"{text}.toml"
    return load(path) if NAME.fullmatch(text) and path.is_file() else None


def load(path: Path) -> Recipe:
    """Read and check one recipe file.

    Raises:
        ConfigError: it is not a recipe, or has an unknown key, concept, modality or value.
    """
    try:
        raw = tomllib.loads(path.read_text(encoding="utf-8"))
    except (tomllib.TOMLDecodeError, UnicodeDecodeError) as e:
        raise ConfigError(f"{path.name}: {e}") from e
    return parse(raw, path.name)


def parse(raw: dict[str, Any], where: str) -> Recipe:
    """A recipe from its TOML or lockfile form. where names it in errors."""
    if not isinstance(raw, dict) or raw.get("schema") != SCHEMA:
        raise ConfigError(f"{where}: schema must be {SCHEMA}")
    known = {field.name for field in fields(Recipe)}
    if unknown := set(raw) - known - {"schema"}:
        raise ConfigError(f"{where}: unknown keys {sorted(unknown)}")
    if missing := {"name", "version", "title"} - set(raw):
        raise ConfigError(f"{where}: missing {sorted(missing)}")
    recipe = Recipe(
        name=str(raw["name"]),
        version=str(raw["version"]),
        title=str(raw["title"]),
        description=str(raw.get("description", "")),
        datasets=_texts(raw.get("datasets", ()), f"{where}: datasets"),
        select=_select(raw.get("select", {}), where),
        include=_criteria(raw.get("include", {}), where),
        exclude=_criteria(raw.get("exclude", {}), where),
        notes=_texts(raw.get("notes", ()), f"{where}: notes"),
    )
    check(recipe, where)
    return recipe


def _select(raw: Any, where: str) -> tuple[tuple[str, Any], ...]:
    if not isinstance(raw, dict):
        raise ConfigError(f"{where}: [select] must be a table")
    kinds = {field.name: SELECT_KINDS[str(field.type)] for field in fields(Needs)}
    kinds["modality"] = str
    if unknown := set(raw) - set(kinds):
        raise ConfigError(f"{where}: [select] has unknown keys {sorted(unknown)}")
    for name, value in raw.items():
        if type(value) is not kinds[name]:
            raise ConfigError(f"{where}: [select] {name} must be {NAMED[kinds[name]]}")
    return tuple(raw.items())


def _criteria(raw: Any, where: str) -> Criteria:
    if not isinstance(raw, dict):
        raise ConfigError(f"{where}: the criteria must be a table")
    known = {field.name: field.default for field in fields(Criteria)}
    if unknown := set(raw) - set(known):
        raise ConfigError(f"{where}: unknown criteria {sorted(unknown)}")
    given: dict[str, Any] = {}
    for name, value in raw.items():
        if name == "values":
            table = value if isinstance(value, dict) else {name: value}
            given[name] = tuple(
                (concept, _texts(allowed, f"{where}: {concept}"))
                for concept, allowed in table.items()
            )
        elif isinstance(known[name], tuple):
            given[name] = _texts(value, f"{where}: {name}")
        elif type(value) is type(known[name]):
            given[name] = value
        else:
            raise ConfigError(f"{where}: {name} must be {NAMED[type(known[name])]}")
        if (name.startswith("min_") or name == "within_days") and value < 0:
            raise ConfigError(f"{where}: {name} cannot be below 0")
    return Criteria(**given)


def _texts(value: Any, where: str) -> tuple[str, ...]:
    """A list of texts. A lone text is refused: its letters would be taken for a list."""
    if not isinstance(value, list | tuple) or not all(
        isinstance(item, str | int | float) for item in value
    ):
        raise ConfigError(f'{where} must be a list, such as ["a", "b"]')
    return tuple(str(item) for item in value)


def check(recipe: Recipe, where: str) -> None:
    """Refuse a recipe that no patient could be judged by.

    Raises:
        ConfigError: the name is not usable as a folder, or a criterion names something unknown.
    """
    if not NAME.fullmatch(recipe.name):
        raise ConfigError(f"{where}: a cohort's name has only a-z, 0-9 and -, not {recipe.name!r}")
    if bool(recipe.datasets) == bool(recipe.select):
        raise ConfigError(f"{where}: give either datasets or [select], what to choose them by")
    for criteria in (recipe.include, recipe.exclude):
        _check_words(criteria, where)


def _check_words(criteria: Criteria, where: str) -> None:
    """Check the words of the criteria against the vocabulary."""
    rules = vocabulary.load()
    concepts = rules.concepts
    endpoints = {outcome.endpoint: None for table in rules.maps for outcome in table.outcomes}
    asked = {
        "outcome": (criteria.outcomes, tuple(endpoints)),
        "modality": ((*criteria.modalities, *criteria.all_modalities), vocabulary.MODALITIES),
        "concept": ((*criteria.known, *(name for name, _ in criteria.values)), tuple(concepts)),
        "treatment": (criteria.treatments, vocabulary.TREATMENT_TYPES),
        "segmentation": ((criteria.segmentation,), SEGMENTATION),
        "event": ((criteria.exam_before, criteria.exam_after), ("", *vocabulary.EVENTS)),
    }
    for what, (words, allowed) in asked.items():
        for word in words:
            if word not in allowed:
                known = ", ".join(filter(None, allowed))
                raise ConfigError(f"{where}: {word!r} is no {what} radget knows: {known}")
    if criteria.within_days and not (criteria.exam_before or criteria.exam_after):
        raise ConfigError(f"{where}: within_days needs exam_before or exam_after: days from what?")
    for name in criteria.diseases:
        diseases.resolve(name)
    for name, values in criteria.values:
        allowed = concepts[name].values
        if concepts[name].kind == "number":
            _check_numbers(name, values, where)
        if allowed and (wrong := set(values) - set(allowed)):
            raise ConfigError(
                f"{where}: {name} is one of {', '.join(allowed)}, not {', '.join(sorted(wrong))}"
            )


def _check_numbers(name: str, values: tuple[str, ...], where: str) -> None:
    """Refuse a condition on a number that no value could meet, such as >60."""
    for value in values:
        try:
            number = float(value)
        except ValueError:
            number = math.nan
        # + 0.0 makes -0 a plain 0
        if not math.isfinite(number) or value != f"{number + 0.0:g}":
            raise ConfigError(
                f"{where}: {name} is a number and is compared as written, such as 60 or 60.5, not "
                f"{value!r}. For a range, query the cohort's tables"
            )


# ----------------------------------------------------------------------
# Changing and writing
# ----------------------------------------------------------------------


def changed(
    recipe: Recipe,
    *,
    include: dict[str, Any],
    exclude: Values = (),
    datasets: tuple[str, ...] = (),
    select: dict[str, Any] | None = None,
) -> Recipe:
    """A recipe with some of its criteria replaced, which its version then says.

    Args:
        recipe: the recipe.
        include: criteria to set, by name. An empty one leaves the recipe's.
        exclude: values that also leave a patient out, besides those the recipe names.
        datasets: datasets to use instead.
        select: what to choose datasets by instead.
    """
    made = replace(
        recipe,
        include=_with(recipe.include, include),
        exclude=_with(recipe.exclude, {"values": _added(recipe.exclude, exclude)}),
    )
    if datasets:
        made = replace(made, datasets=datasets, select=())
    elif select:
        made = replace(made, datasets=(), select=tuple(select.items()))
    return made if made == recipe else replace(made, version=f"{recipe.version}+changed")


def _added(criteria: Criteria, given: Values) -> Values:
    """Given values together with those of the criteria: an exclusion is never lost."""
    before = dict(criteria.values)
    return tuple(
        (concept, tuple(dict.fromkeys((*before.get(concept, ()), *refused))))
        for concept, refused in given
    )


def _with(criteria: Criteria, given: dict[str, Any]) -> Criteria:
    """Criteria with those given in place. Values of other concepts stay."""
    kept = {key: value for key, value in given.items() if value}
    if "values" in kept:
        kept["values"] = tuple((dict(criteria.values) | dict(kept["values"])).items())
    return replace(criteria, **kept)


def to_toml(recipe: Recipe) -> str:
    """The recipe as a TOML file."""
    plain = recipe.as_dict()
    tables = {key: plain.pop(key) for key in ("select", "include", "exclude") if key in plain}
    lines = [f"{key} = {_toml(value)}" for key, value in plain.items()]
    for name, table in tables.items():
        lines += ["", f"[{name}]", *(f"{key} = {_toml(value)}" for key, value in table.items())]
    return "\n".join(lines) + "\n"


def _toml(value: Any) -> str:
    """A string, number, boolean, list or table as TOML. JSON writes the first four the same."""
    if isinstance(value, dict):
        inside = ", ".join(f"{json.dumps(key)} = {_toml(part)}" for key, part in value.items())
        return f"{{ {inside} }}"
    if isinstance(value, list | tuple):
        return f"[{', '.join(map(_toml, value))}]"
    return json.dumps(value, ensure_ascii=False).replace("\x7f", "\\u007f")  # TOML forbids it bare


def datasets_of(recipe: Recipe, registry: dict[str, Dataset]) -> list[Dataset]:
    """The datasets of a recipe, in its order, or those that its [select] finds.

    Raises:
        RadgetError: one is not registered, or none is found.
    """
    if recipe.datasets:
        return listed(recipe.datasets, registry)
    select = dict(recipe.select)
    modality = select.pop("modality", None)
    needs = Needs(**select)
    facts_filter.check(needs)
    found = [
        ds
        for ds in registry.values()
        if facts_filter.matches(ds, needs) and (modality is None or modality in ds.modalities)
    ]
    if not found:
        raise RadgetError(f"no registered dataset is documented to have {dict(recipe.select)}")
    return found


def listed(names: Iterable[str], registry: dict[str, Dataset]) -> list[Dataset]:
    """The registered datasets of these ids, in this order.

    Raises:
        RadgetError: one is not registered.
    """
    wanted = list(dict.fromkeys(names))
    if unknown := [name for name in wanted if name not in registry]:
        raise RadgetError(f"not registered in radget: {', '.join(unknown)}")
    return [registry[name] for name in wanted]
