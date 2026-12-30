"""Read one [[datasets.<id>.companions]] table.

The checks run in this order. First the table and its keys, source and accession. Then
each value. Then keys that do not go with the source. Last, what the source needs.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from typing import Any

from radget.errors import ConfigError
from radget.registry.group_entry import read_packages
from radget.registry.models import Companion, PinnedFile
from radget.registry.repository_entry import read_web_files
from radget.registry.schema import (
    ACCESSION,
    COMPANION_KEYS,
    COMPANION_SOURCES,
    CONFIRMING,
    MANUAL_KEYS,
    SHA256,
    TCIA_SLUG,
)
from radget.registry.values import (
    clinical_matches,
    is_whole_number,
    plain_file_name,
    read_pubmed_ids,
    read_size,
    read_strings,
    read_text,
)


def parse_companion(did: str, k: int, entry: object) -> Companion:
    """The companion at position k, counted from 0, of a dataset, checked.

    Raises:
        ConfigError: the table is malformed or lacks what its source needs.
    """
    where = f"[[datasets.{did}.companions]] #{k + 1}"
    table = _companion_table(entry, where)
    source, accession = _source_and_accession(table, where)
    companion = _read_companion(table, source=source, accession=accession, where=where)
    _check_keys_go_with_source(table, source, where)
    check = _SOURCE_CHECKS.get(source)
    if check:
        check(companion, where)
    _check_clinical_names(companion, where)
    return companion


# ----------------------------------------------------------------------
# Reading the values
# ----------------------------------------------------------------------


def _companion_table(entry: object, where: str) -> dict[str, Any]:
    if not isinstance(entry, dict):
        raise ConfigError(f"{where} must be a table")
    unknown = set(entry) - COMPANION_KEYS
    if unknown:
        raise ConfigError(f"{where} has unknown keys {sorted(unknown)}")
    return entry


def _source_and_accession(table: dict[str, Any], where: str) -> tuple[str, str]:
    source = read_text(table, "source", where)
    if source not in COMPANION_SOURCES:
        raise ConfigError(f"{where}: source must be one of {COMPANION_SOURCES}")
    accession = read_text(table, "accession", where)
    if not ACCESSION.match(accession):
        raise ConfigError(f"{where}: malformed accession {accession!r}")
    return source, accession


def _read_companion(table: dict[str, Any], *, source: str, accession: str, where: str) -> Companion:
    filters = table.get("filters", {})
    if not isinstance(filters, dict):
        raise ConfigError(f"{where}: filters must be a table of field = [values]")
    link = table.get("link", {})
    if not isinstance(link, dict) or set(link) - {"field", "pattern"}:
        raise ConfigError(f"{where}: link must be {{ field = ..., pattern = ... }}")
    return Companion(
        source=source,
        accession=accession,
        title=read_text(table, "title", where),
        licence=read_text(table, "licence", where),
        citation=read_text(table, "citation", where),
        dois=read_strings(table.get("dois"), f"{where} dois", empty=True),
        papers=read_pubmed_ids(table.get("pubmed"), f"{where} pubmed"),
        data_types=read_strings(table.get("data_types"), f"{where} data_types", empty=True),
        data_categories=read_strings(
            table.get("data_categories"), f"{where} data_categories", empty=True
        ),
        filters=tuple(
            (field, read_strings(values, f"{where} filters.{field}"))
            for field, values in filters.items()
        ),
        folders=read_strings(table.get("folders"), f"{where} folders", empty=True),
        link_field=str(link.get("field", "")),
        link_pattern=str(link.get("pattern", "")),
        origin=read_text(table, "origin", where, required=source == "manual"),
        file_name=read_text(table, "file_name", where, required=False),
        sha256=read_text(table, "sha256", where, required=False),
        bytes=read_size(table.get("bytes", 0), f"{where} bytes"),
        confirm=read_text(table, "confirm", where, required=False),
        files=_read_pinned_files(table.get("files"), where),
        packages=read_packages(table.get("packages"), where),
        downloads=read_web_files(table.get("downloads"), where),
        clinical=_read_clinical(table, where),
    )


# A file name or a glob of one: no "/" (no folder) and no line break (\Z, since $ lets a name
# end with one)
CLINICAL_NAME = re.compile(r"^[^/\n]+\Z")


def _read_clinical(table: dict[str, Any], where: str) -> tuple[str, ...] | None:
    """The names or globs that say which files are clinical: None when the key is absent."""
    if "clinical" not in table:
        return None
    return read_strings(table["clinical"], f"{where} clinical", CLINICAL_NAME, empty=True)


def _read_pinned_files(value: object, where: str) -> tuple[PinnedFile, ...]:
    if value is None:
        return ()
    if not isinstance(value, list) or not all(
        isinstance(item, dict) and set(item) == {"name", "bytes", "sha256"} for item in value
    ):
        raise ConfigError(f"{where}: files entries are {{ name = ..., bytes = ..., sha256 = ... }}")
    pinned = tuple(_read_pinned_file(item, where) for item in value)
    if len({file.name for file in pinned}) != len(pinned):
        raise ConfigError(f"{where} lists a file twice")
    return pinned


def _read_pinned_file(entry: dict[str, Any], where: str) -> PinnedFile:
    name, size, digest = entry["name"], entry["bytes"], entry["sha256"]
    if not isinstance(name, str) or not plain_file_name(name):
        raise ConfigError(f"{where}: a files name must be a plain file name")
    if not is_whole_number(size) or size < 1:
        raise ConfigError(f"{where}: a files entry needs bytes (the exact size)")
    if not isinstance(digest, str) or not SHA256.match(digest):
        raise ConfigError(f"{where}: a files sha256 must be 64 lower-case hex characters")
    return PinnedFile(name=name, bytes=size, sha256=digest)


# ----------------------------------------------------------------------
# Checks by source
# ----------------------------------------------------------------------


def _check_keys_go_with_source(table: dict[str, Any], source: str, where: str) -> None:
    if source != "manual" and set(table) & MANUAL_KEYS:
        raise ConfigError(
            f"{where}: {sorted(set(table) & MANUAL_KEYS)} only go with source = 'manual'"
        )
    if source not in CONFIRMING and "confirm" in table:
        raise ConfigError(
            f"{where}: confirm only goes with source = "
            + ", ".join(f"'{name}'" for name in CONFIRMING)
        )
    if source != "tcia_files" and "files" in table:
        raise ConfigError(f"{where}: files only goes with source = 'tcia_files'")
    if source != "tcia_aspera" and "packages" in table:
        raise ConfigError(f"{where}: packages only goes with source = 'tcia_aspera'")
    if source != "hosted" and "downloads" in table:
        raise ConfigError(f"{where}: downloads only goes with source = 'hosted'")


def _pinned_names(companion: Companion) -> tuple[str, ...]:
    """The names of the files a companion pins, none for a source that pins no file name."""
    if companion.source == "manual":
        return (companion.file_name,) if companion.file_name else ()
    names = [file.name for file in companion.files]
    return (*names, *(file.name for file in companion.downloads))


def _check_clinical_names(companion: Companion, where: str) -> None:
    """Where the companion pins its files, each clinical entry is one of them or matches one."""
    pinned = _pinned_names(companion)
    if not pinned:
        return
    for entry in companion.clinical or ():
        if not any(clinical_matches(name, entry) for name in pinned):
            raise ConfigError(
                f"{where}: clinical entry {entry!r} is not one of its pinned files "
                "(a name, or a glob that matches one)"
            )


def _check_page_slug(companion: Companion, where: str) -> None:
    if not TCIA_SLUG.match(companion.accession):
        raise ConfigError(
            f"{where}: a {companion.source} accession is the slug of a TCIA page "
            "(lower case, digits and -)"
        )


def _check_tcia_files(companion: Companion, where: str) -> None:
    _check_page_slug(companion, where)
    if not companion.files:
        raise ConfigError(
            f"{where}: a tcia_files companion lists "
            "files = [{ name = ..., bytes = ..., sha256 = ... }]"
        )


def _check_tcia_aspera(companion: Companion, where: str) -> None:
    _check_page_slug(companion, where)
    if not companion.packages:
        raise ConfigError(
            f"{where}: a tcia_aspera companion lists "
            "packages = [{ title = ..., files = ..., bytes = ... }]"
        )


def _check_hosted(companion: Companion, where: str) -> None:
    if not companion.downloads:
        raise ConfigError(
            f"{where}: a hosted companion lists "
            "downloads = [{ name = ..., url = ..., bytes = ..., sha256 = ... }]"
        )


def _check_manual(companion: Companion, where: str) -> None:
    if companion.file_name and not plain_file_name(companion.file_name):
        raise ConfigError(f"{where}: file_name must be a plain file name")
    if companion.sha256 and not SHA256.match(companion.sha256):
        raise ConfigError(f"{where}: sha256 must be 64 lower-case hex characters")


def _check_gdc(companion: Companion, where: str) -> None:
    if not companion.data_types:
        raise ConfigError(f"{where}: a gdc companion lists data_types")


def _check_pdc(companion: Companion, where: str) -> None:
    if not companion.data_categories:
        raise ConfigError(f"{where}: a pdc companion lists data_categories")


def _check_geo(companion: Companion, where: str) -> None:
    folders = companion.folders
    if not companion.link_field or set(folders) - {"matrix", "suppl"} or not folders:
        raise ConfigError(f"{where}: a geo companion needs folders (matrix, suppl) and link.field")
    if companion.link_pattern:
        try:
            if re.compile(companion.link_pattern).groups != 1:
                raise ConfigError(f"{where}: link.pattern needs exactly one group")
        except re.error as e:
            raise ConfigError(f"{where}: link.pattern is not a valid regex: {e}") from e


_SOURCE_CHECKS: dict[str, Callable[[Companion, str], None]] = {
    "tcia_files": _check_tcia_files,
    "tcia_aspera": _check_tcia_aspera,
    "hosted": _check_hosted,
    "manual": _check_manual,
    "gdc": _check_gdc,
    "pdc": _check_pdc,
    "geo": _check_geo,
}
