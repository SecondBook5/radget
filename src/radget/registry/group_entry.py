"""Read one entry of a [datasets.<id>.groups] table. Its keys depend on the source."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from radget.errors import ConfigError
from radget.registry.models import Group, Package
from radget.registry.schema import ANALYSIS_GROUPS, ID, MODALITY, SLIDES
from radget.registry.values import is_whole_number, read_strings


@dataclass(frozen=True)
class _GroupTable:
    """One entry of a [datasets.<id>.groups] table being read."""

    name: str
    spec: dict[str, Any]
    where: str  # the entry, as messages give it


def parse_group(did: str, source: str, name: str, spec: object) -> Group:
    """One group of a dataset, checked against what its source allows.

    Args:
        did: the dataset's id.
        source: the source of the dataset's images.
        name: the group's name.
        spec: the group's table as read from TOML.

    Raises:
        ConfigError: the name or the settings are not what the source takes.
    """
    where = f"[datasets.{did}.groups] {name}"
    if not ID.match(name):
        raise ConfigError(f"{where}: group names are lower case letters, digits and _")
    if not isinstance(spec, dict):
        raise ConfigError(f"{where} must be a table")
    table = _GroupTable(name=name, spec=spec, where=where)
    if source in ("idc", "tcia"):
        return _series_group(table, source=source)
    if source == "synapse":
        return _synapse_group(table)
    if source == "zenodo":
        return _zenodo_group(table)
    if source == "tcia_aspera":
        return _package_group(table)
    if source in ("hosted", "authorized"):
        return _path_group(table, source=source)
    if spec:
        raise ConfigError(f"{where}: {source} groups take no settings")
    return Group(name)


def _series_group(table: _GroupTable, *, source: str) -> Group:
    """An IDC or TCIA group: modalities, or (IDC only) analysis results."""
    if source == "tcia" and "analysis_results" in table.spec:
        raise ConfigError(f"{table.where}: TCIA groups take modalities only")
    if set(table.spec) - {"modalities", "analysis_results"} or len(table.spec) != 1:
        raise ConfigError(
            f"{table.where} needs exactly one of: modalities = [...], analysis_results = [...]"
        )
    if "analysis_results" in table.spec:
        return _analysis_group(table)
    return _modality_group(table)


def _analysis_group(table: _GroupTable) -> Group:
    if table.name not in ANALYSIS_GROUPS:
        raise ConfigError(
            f"{table.where}: analysis results go in a group named {' or '.join(ANALYSIS_GROUPS)}"
        )
    results = read_strings(table.spec["analysis_results"], table.where, ID)
    return Group(table.name, analysis_results=results)


def _modality_group(table: _GroupTable) -> Group:
    if table.name in ANALYSIS_GROUPS:
        raise ConfigError(
            f"{table.where}: the names {ANALYSIS_GROUPS} are kept for analysis results"
        )
    modalities = read_strings(table.spec["modalities"], table.where, MODALITY)
    if SLIDES in modalities and len(modalities) > 1:
        raise ConfigError(f"{table.where}: put {SLIDES} (slide microscopy) in a group of its own")
    return Group(table.name, modalities=modalities)


def _synapse_group(table: _GroupTable) -> Group:
    if set(table.spec) != {"parent", "extensions"}:
        raise ConfigError(f"{table.where} needs parent = 'syn...' and extensions = [...]")
    parent = table.spec["parent"]
    if not isinstance(parent, str) or not re.fullmatch(r"syn[0-9]+", parent):
        raise ConfigError(f"{table.where}: parent must be a Synapse id such as syn123")
    pattern = re.compile(r"^\.[a-z0-9.]+$")
    extensions = read_strings(table.spec["extensions"], table.where, pattern)
    return Group(table.name, parent=parent, extensions=extensions)


def _zenodo_group(table: _GroupTable) -> Group:
    if set(table.spec) != {"files"}:
        raise ConfigError(
            f"{table.where} needs files = [...] (file names or glob patterns such as '*.zip')"
        )
    names = read_strings(table.spec["files"], table.where, re.compile(r"^[^/\n]+$"))
    return Group(table.name, files=names)


# A path or a glob of one: relative, with no empty, "." or ".." part
_PATH_PATTERN = re.compile(r"^(?!/)(?!(?:.*/)?\.{0,2}(?:/|\Z))[^\\\n]+\Z")


def _path_group(table: _GroupTable, *, source: str) -> Group:
    """A hosted group: paths in one of the repositories. An authorized one: paths in a folder."""
    keys = {"from", "files"} if source == "hosted" else {"files"}
    if set(table.spec) != keys:
        raise ConfigError(
            f"{table.where} needs {' and '.join(sorted(keys))}: files = [...] are paths or globs "
            "such as 'images/*.nii.gz' ('**' stands for any folders)"
            + (", from = '<a key of repositories>'" if source == "hosted" else "")
        )
    repository = table.spec.get("from", "")
    if not isinstance(repository, str):
        raise ConfigError(f"{table.where}: from must be a key of repositories")
    return Group(
        table.name,
        files=read_strings(table.spec["files"], table.where, _PATH_PATTERN),
        repository=repository,
    )


def _package_group(table: _GroupTable) -> Group:
    if set(table.spec) != {"packages"}:
        raise ConfigError(
            f"{table.where} needs packages = [...] (IBM Aspera packages of the TCIA page)"
        )
    return Group(table.name, packages=read_packages(table.spec["packages"], table.where))


def read_packages(value: object, where: str) -> tuple[Package, ...]:
    """The Aspera packages an entry names, or none when it has no such key.

    Raises:
        ConfigError: an entry is not a title with its file and byte counts, or a title repeats.
    """
    if value is None:
        return ()
    if not isinstance(value, list) or not all(_is_package_entry(entry) for entry in value):
        raise ConfigError(
            f"{where}: packages entries are {{ title = ..., files = <how many>, bytes = <in all> }}"
        )
    if len({entry["title"] for entry in value}) != len(value):
        raise ConfigError(f"{where} lists a package twice")
    return tuple(
        Package(title=entry["title"], files=entry["files"], bytes=entry["bytes"]) for entry in value
    )


def _is_package_entry(entry: object) -> bool:
    """Whether an entry is exactly a title and positive numbers of files and bytes."""
    return (
        isinstance(entry, dict)
        and set(entry) == {"title", "files", "bytes"}
        and isinstance(entry["title"], str)
        and bool(entry["title"].strip())
        and all(is_whole_number(entry[k]) and entry[k] > 0 for k in ("files", "bytes"))
    )
