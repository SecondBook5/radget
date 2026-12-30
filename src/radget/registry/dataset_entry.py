"""Read one [datasets.<id>] table into a Dataset.

parse_dataset runs the checks in order, so the first problem of an entry is the one
reported.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from radget.errors import ConfigError
from radget.registry.companion_entry import CLINICAL_NAME, parse_companion
from radget.registry.facts import Facts
from radget.registry.facts_entry import check_names, parse_facts
from radget.registry.group_entry import parse_group
from radget.registry.models import (
    Archive,
    Companion,
    Dataset,
    Group,
    Obtain,
    Package,
    Repository,
)
from radget.registry.repository_entry import parse_obtain, parse_repositories, parse_subjects
from radget.registry.schema import (
    ADHOC_ONLY,
    DATASET_KEYS,
    ID,
    IMAGE_SOURCES,
    LAYOUTS,
    LEGACY_KEYS,
    MODALITY,
    SENTENCE,
    SHA256,
    SOURCE_ACCESSION,
    TCIA_SLUG,
    ZENODO_RECORD,
)
from radget.registry.site_settings import cohort_root
from radget.registry.values import (
    is_whole_number,
    plain_file_name,
    read_pubmed_ids,
    read_strings,
    read_text,
)


@dataclass(frozen=True)
class _Entry:
    """One [datasets.<id>] table being read."""

    dataset_id: str
    table: dict[str, Any]

    @property
    def where(self) -> str:
        """The table's name, as messages give it."""
        return f"[datasets.{self.dataset_id}]"


def parse_dataset(
    did: str, entry: object, defaults: dict[str, Any], releases: dict[str, str], digest: str
) -> Dataset:
    """One dataset of a registry file, checked.

    Args:
        did: the dataset's id.
        entry: its table as read from TOML.
        defaults: the [defaults] of the registry, with those of the site file.
        releases: the [releases] of the registry.
        digest: the sha256 of the registry and site files.

    Raises:
        ConfigError: the entry is malformed or contradicts itself.
    """
    checked = _dataset_entry(did, entry)
    table, where = checked.table, checked.where
    source = _image_source(checked)
    groups = _read_groups(checked, source=source)
    download = _read_download(checked, groups)
    shards = _read_shards(checked, defaults)
    layout = _read_layout(checked)
    legacy = _read_legacy_folders(checked, layout=layout)
    companions = _read_companions(checked, source=source, layout=layout)
    archive = _read_pinned_archive(checked, source=source)
    repositories = _read_repositories(checked, source=source, groups=groups)
    obtain = _read_obtain(checked, source=source)
    catalog = _read_catalog_rows(checked)
    _require_body_regions(checked)
    accession = _read_accession(checked, source=source)
    release = _registry_release(source, releases)
    extras = _read_extras(checked)
    root = cohort_root(defaults)
    return Dataset(
        dataset_id=did,
        title=read_text(table, "title", where),
        summary=read_text(table, "summary", where),
        source=source,
        accession=accession,
        release=release,
        modalities=read_strings(table.get("modalities"), f"{where} modalities", MODALITY),
        body_regions=read_strings(table["body_regions"], f"{where} body_regions", ID, empty=True),
        licence=read_text(table, "licence", where),
        citation=read_text(table, "citation", where),
        dois=read_strings(table.get("dois"), f"{where} dois", empty=True),
        papers=read_pubmed_ids(table.get("pubmed"), f"{where} pubmed"),
        catalog=catalog,
        layout=layout,
        legacy=legacy,
        groups=groups,
        download=download,
        shards=shards,
        default_root=root,
        companions=companions,
        archive=archive,
        extras=extras,
        registry_sha256=digest,
        confirm=read_text(table, "confirm", where, required=False),
        not_fetched=read_strings(
            table.get("not_fetched"), f"{where} not_fetched", SENTENCE, empty=True
        ),
        repositories=repositories,
        obtain=obtain,
        clinical=_read_clinical(checked, source=source),
        subjects=parse_subjects(table.get("subjects"), where),
        facts=_read_facts(checked, groups),
    )


# ----------------------------------------------------------------------
# What is fetched: source, groups, downloads and shards
# ----------------------------------------------------------------------


def _dataset_entry(dataset_id: str, table: object) -> _Entry:
    """The entry, after checking its id, that it is a table and that it has no other keys."""
    if not ID.match(dataset_id):
        raise ConfigError(f"dataset id {dataset_id!r}: use lower case letters, digits and _")
    where = f"[datasets.{dataset_id}]"
    if not isinstance(table, dict):
        raise ConfigError(f"{where} must be a table")
    unknown = set(table) - DATASET_KEYS
    if unknown:
        raise ConfigError(
            f"{where} has unknown keys {sorted(unknown)}; allowed: {sorted(DATASET_KEYS)}"
        )
    return _Entry(dataset_id, table)


def _image_source(entry: _Entry) -> str:
    source = read_text(entry.table, "source", entry.where)
    if source not in IMAGE_SOURCES:
        raise ConfigError(f"{entry.where}: source must be one of {IMAGE_SOURCES}")
    if source in ADHOC_ONLY:
        raise ConfigError(
            f"{entry.where}: a {source} dataset is a selection file, "
            f"fetched with radget {source} <file>"
        )
    return source


def _read_groups(entry: _Entry, *, source: str) -> tuple[Group, ...]:
    specs = entry.table.get("groups")
    if not isinstance(specs, dict) or not specs:
        raise ConfigError(f"{entry.where} needs a [datasets.{entry.dataset_id}.groups] table")
    groups = tuple(
        parse_group(did=entry.dataset_id, source=source, name=name, spec=spec)
        for name, spec in specs.items()
    )
    _check_no_overlap(groups, entry.where)
    return groups


def _check_no_overlap(groups: tuple[Group, ...], where: str) -> None:
    """No modality, analysis result or package may be named by two groups."""
    for kind in ("modalities", "analysis_results", "packages"):
        seen: dict[str, str] = {}
        for group in groups:
            for value in getattr(group, kind):
                item = value.title if isinstance(value, Package) else value
                if item in seen:
                    raise ConfigError(f"{where} {item} is in both {seen[item]} and {group.name}")
                seen[item] = group.name


def _read_download(entry: _Entry, groups: tuple[Group, ...]) -> tuple[str, ...]:
    download = read_strings(entry.table.get("download"), f"{entry.where} download", ID)
    defined = {group.name for group in groups}
    missing = [name for name in download if name not in defined]
    if missing:
        raise ConfigError(f"{entry.where} download names groups that are not defined: {missing}")
    return download


def _read_shards(entry: _Entry, defaults: dict[str, Any]) -> int:
    shards = entry.table.get("shards", defaults.get("shards", 1))
    if not is_whole_number(shards) or shards < 1:
        raise ConfigError(f"{entry.where} shards must be a whole number >= 1")
    return shards


# ----------------------------------------------------------------------
# Where it lies, and what is kept beside it
# ----------------------------------------------------------------------


def _read_layout(entry: _Entry) -> str:
    layout: str = entry.table.get("layout", "standard")
    if layout not in LAYOUTS:
        raise ConfigError(f"{entry.where} layout must be one of {LAYOUTS}")
    return layout


def _read_legacy_folders(entry: _Entry, *, layout: str) -> dict[str, Path] | None:
    if layout == "legacy_nlst":
        return _read_legacy(entry.dataset_id, entry.table.get("legacy"))
    if "legacy" in entry.table:
        raise ConfigError(f"{entry.where}: [legacy] paths only go with layout = 'legacy_nlst'")
    return None


def _read_legacy(dataset_id: str, spec: object) -> dict[str, Path]:
    where = f"[datasets.{dataset_id}.legacy]"
    if not isinstance(spec, dict) or set(spec) != set(LEGACY_KEYS):
        raise ConfigError(f"{where} needs exactly {LEGACY_KEYS}")
    folders = {}
    for key in LEGACY_KEYS:
        path = Path(str(spec[key]))
        if not path.is_absolute():
            raise ConfigError(f"{where} {key} must be an absolute path")
        folders[key] = path
    return folders


def _read_companions(entry: _Entry, *, source: str, layout: str) -> tuple[Companion, ...]:
    tables = entry.table.get("companions", [])
    companions = tuple(
        parse_companion(entry.dataset_id, i, table) for i, table in enumerate(tables)
    )
    if companions and layout == "legacy_nlst":
        raise ConfigError(f"{entry.where}: companions need the standard or cohort_store layout")
    if source == "tcia_aspera" and any(companion.source == source for companion in companions):
        raise ConfigError(
            f"{entry.where}: its images are IBM Aspera packages, so its companions cannot be"
        )
    if source == "hosted" and any(companion.source == source for companion in companions):
        raise ConfigError(
            f"{entry.where}: it is hosted, so its other files go in a group, not in a companion"
        )
    return companions


def _read_pinned_archive(entry: _Entry, *, source: str) -> Archive | None:
    archive = None
    if "archive" in entry.table:
        archive = _read_archive(entry.dataset_id, entry.table["archive"])
    if (source == "direct") != (archive is not None):
        raise ConfigError(
            f"{entry.where}: a direct dataset, and only a direct dataset, has an [archive] table"
        )
    return archive


def _read_archive(dataset_id: str, spec: object) -> Archive:
    where = f"[datasets.{dataset_id}.archive]"
    allowed = {"url", "gdrive_id", "file_name", "sha256", "bytes"}
    if not isinstance(spec, dict) or set(spec) - allowed:
        raise ConfigError(f"{where} takes url or gdrive_id, file_name, sha256 and bytes")
    if bool(spec.get("url")) == bool(spec.get("gdrive_id")):
        raise ConfigError(f"{where} needs exactly one of url and gdrive_id")
    if not isinstance(spec.get("sha256"), str) or not SHA256.match(spec["sha256"]):
        raise ConfigError(f"{where} needs sha256 (64 lower-case hex characters)")
    size = spec.get("bytes")
    if not is_whole_number(size) or size < 1:
        raise ConfigError(f"{where} needs bytes (the exact size)")
    name = read_text(spec, "file_name", where)
    if not plain_file_name(name):
        raise ConfigError(f"{where}: file_name must be a plain file name")
    return Archive(
        file_name=name,
        sha256=spec["sha256"],
        bytes=size,
        url=str(spec.get("url", "")),
        gdrive_id=str(spec.get("gdrive_id", "")),
    )


def _read_repositories(
    entry: _Entry, *, source: str, groups: tuple[Group, ...]
) -> tuple[Repository, ...]:
    """The pinned repositories of a hosted dataset: every group is in one, and each is used."""
    if source != "hosted":
        if "repositories" in entry.table:
            raise ConfigError(f"{entry.where}: repositories only go with source = 'hosted'")
        return ()
    repositories = parse_repositories(entry.table.get("repositories"), entry.where)
    named = {repository.key for repository in repositories}
    used = {group.repository for group in groups}
    if used != named:
        raise ConfigError(
            f"{entry.where}: groups take files from {sorted(used)}, but the repositories are "
            f"{sorted(named)}"
        )
    return repositories


def _read_obtain(entry: _Entry, *, source: str) -> Obtain | None:
    """How the user gets an authorized dataset, whose terms they must always confirm."""
    if source != "authorized":
        if "obtain" in entry.table:
            raise ConfigError(f"{entry.where}: obtain only goes with source = 'authorized'")
        return None
    if not str(entry.table.get("confirm", "")).strip():
        raise ConfigError(f"{entry.where}: an authorized dataset needs confirm (its terms)")
    return parse_obtain(entry.table.get("obtain"), entry.where)


# The sources whose images manifest lists published files by name, so some can be clinical tables.
_FILE_SOURCES = ("zenodo", "hosted", "authorized")


def _read_clinical(entry: _Entry, *, source: str) -> tuple[str, ...]:
    if "clinical" in entry.table and source not in _FILE_SOURCES:
        raise ConfigError(f"{entry.where}: clinical only goes with a source in {_FILE_SOURCES}")
    return read_strings(
        entry.table.get("clinical"), f"{entry.where} clinical", CLINICAL_NAME, empty=True
    )


# ----------------------------------------------------------------------
# Descriptive values
# ----------------------------------------------------------------------


def _read_facts(entry: _Entry, groups: tuple[Group, ...]) -> Facts | None:
    facts = parse_facts(entry.table.get("facts"), entry.where)
    check_names(facts, {group.name for group in groups}, entry.where)
    return facts


def _read_catalog_rows(entry: _Entry) -> tuple[tuple[str, int], ...]:
    catalog = entry.table.get("catalog", [])
    if not isinstance(catalog, list) or not all(
        isinstance(row, dict) and set(row) == {"name", "pubmed"} and isinstance(row["pubmed"], int)
        for row in catalog
    ):
        raise ConfigError(f"{entry.where} catalog must be a list of {{ name = ..., pubmed = ... }}")
    return tuple((str(row["name"]), int(row["pubmed"])) for row in catalog)


def _require_body_regions(entry: _Entry) -> None:
    if "body_regions" not in entry.table:
        raise ConfigError(
            f"{entry.where} needs body_regions (an empty list when the source does not name them)"
        )


def _read_accession(entry: _Entry, *, source: str) -> str:
    accession = read_text(entry.table, "accession", entry.where)
    if not SOURCE_ACCESSION.match(accession):
        raise ConfigError(f"{entry.where}: malformed accession {accession!r}")
    if source == "zenodo" and not ZENODO_RECORD.match(accession):
        raise ConfigError(
            f"{entry.where}: a zenodo accession is the record id of one version (digits only)"
        )
    if source == "tcia_aspera" and not TCIA_SLUG.match(accession):
        raise ConfigError(
            f"{entry.where}: a tcia_aspera accession is the slug of a TCIA page "
            "(lower case, digits and -)"
        )
    return accession


def _registry_release(source: str, releases: dict[str, str]) -> str:
    """The release that [releases] names for a source. IDC must have one."""
    release = releases.get(source, "")
    if source == "idc" and not release:
        raise ConfigError("[releases] needs idc = 'vNN'")
    return release


def _read_extras(entry: _Entry) -> dict[str, str]:
    extras = entry.table.get("extras", {})
    if not isinstance(extras, dict) or not all(isinstance(v, str) for v in extras.values()):
        raise ConfigError(f"{entry.where} extras must be a table of strings")
    return dict(extras)
