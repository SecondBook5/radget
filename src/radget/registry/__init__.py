"""The dataset registry: what each dataset is, where it comes from and what is fetched.

- registry.get("tcga_luad") gives one Dataset, and registry.load() gives
  {dataset_id: Dataset}.
- The file is the package's data/datasets.toml, unless RADGET_CONFIG or a path argument
  names another. A failed check raises ConfigError, which names what is wrong.
- A site, such as a cluster, may name a site file in RADGET_SITE. It sets where data
  lands, and where the datasets it already holds lie. It cannot change what a dataset is,
  its source or its licence.
"""

from __future__ import annotations

import hashlib
import os
import tomllib
from collections.abc import Iterable
from pathlib import Path
from typing import Any

from radget.errors import ConfigError
from radget.registry.dataset_entry import parse_dataset
from radget.registry.facts import (
    ANNOTATION_KINDS,
    CATEGORIES,
    Annotation,
    Endpoint,
    Facts,
    Relation,
)
from radget.registry.models import (
    Archive,
    Companion,
    Dataset,
    Group,
    Obtain,
    Package,
    PinnedFile,
    Repository,
    Subjects,
    WebFile,
)
from radget.registry.schema import (
    ACCESSION,
    ADHOC_ONLY,
    ANALYSIS_GROUPS,
    COMMIT,
    COMPANION_KEYS,
    COMPANION_SOURCES,
    CONFIRMING,
    DATASET_KEYS,
    HOSTS,
    ID,
    IMAGE_SOURCES,
    LAYOUTS,
    LEGACY_KEYS,
    MANUAL_KEYS,
    MODALITY,
    RELEASE,
    SENTENCE,
    SHA256,
    SITE_DATASET_KEYS,
    SITE_ENV,
    SLIDES,
    SOURCE_ACCESSION,
    TCIA_SLUG,
    ZENODO_RECORD,
)
from radget.registry.site_settings import cohort_root, site_file
from radget.registry.values import clinical_matches, path_matches, plain_file_name

__all__ = [
    "ACCESSION",
    "ADHOC_ONLY",
    "ANALYSIS_GROUPS",
    "ANNOTATION_KINDS",
    "CATEGORIES",
    "COMMIT",
    "COMPANION_KEYS",
    "COMPANION_SOURCES",
    "CONFIRMING",
    "DATASET_KEYS",
    "DEFAULT_CONFIG",
    "HOSTS",
    "ID",
    "IMAGE_SOURCES",
    "LAYOUTS",
    "LEGACY_KEYS",
    "MANUAL_KEYS",
    "MODALITY",
    "RELEASE",
    "SENTENCE",
    "SHA256",
    "SITE_DATASET_KEYS",
    "SITE_ENV",
    "SLIDES",
    "SOURCE_ACCESSION",
    "TCIA_SLUG",
    "ZENODO_RECORD",
    "Annotation",
    "Archive",
    "Companion",
    "Dataset",
    "Endpoint",
    "Facts",
    "Group",
    "Obtain",
    "Package",
    "PinnedFile",
    "Relation",
    "Repository",
    "Subjects",
    "WebFile",
    "clinical_matches",
    "config_path",
    "get",
    "load",
    "path_matches",
    "plain_file_name",
    "settings",
    "site_file",
]

DEFAULT_CONFIG = Path(__file__).resolve().parents[1] / "data" / "datasets.toml"


def config_path(path: Path | str | None = None) -> Path:
    """The registry file: the argument, else RADGET_CONFIG, else the bundled datasets.toml."""
    return Path(path or os.environ.get("RADGET_CONFIG") or DEFAULT_CONFIG)


def load(path: Path | str | None = None) -> dict[str, Dataset]:
    """Read and check every dataset of a registry file.

    Args:
        path: the TOML file (default: RADGET_CONFIG, else the bundled datasets.toml).

    Returns:
        Datasets by id, in file order.

    Raises:
        ConfigError: the file is missing or malformed, or contradicts itself.
    """
    registry_file = config_path(path)
    try:
        data = registry_file.read_bytes()
        raw = tomllib.loads(data.decode())
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError) as e:
        raise ConfigError(f"cannot read {registry_file}: {e}") from e
    site, site_data = site_file()
    # One digest of the registry file and of the site file, when there is one.
    digest = hashlib.sha256(data + site_data).hexdigest()
    _check_top_level(registry_file, raw)
    defaults = {**raw.get("defaults", {}), **site.get("defaults", {})}
    releases = raw.get("releases", {})
    entries = _placed_by_site(registry_file, raw["datasets"], site)
    datasets = {
        dataset_id: parse_dataset(
            did=dataset_id, entry=entry, defaults=defaults, releases=releases, digest=digest
        )
        for dataset_id, entry in entries.items()
    }
    _check_relations(datasets)
    return datasets


def _check_relations(datasets: dict[str, Dataset]) -> None:
    """Every related dataset is registered, and is not the dataset itself."""
    for dataset_id, ds in datasets.items():
        for relation in ds.facts.related if ds.facts else ():
            if relation.dataset not in datasets or relation.dataset == dataset_id:
                raise ConfigError(
                    f"[datasets.{dataset_id}] facts: related dataset {relation.dataset!r} "
                    "is not another registered dataset"
                )


def _check_top_level(path: Path, raw: dict[str, Any]) -> None:
    """Check the tables of the registry file itself, before any dataset is read."""
    unknown = set(raw) - {"schema_version", "defaults", "releases", "datasets"}
    if unknown:
        raise ConfigError(f"{path}: unknown top-level keys {sorted(unknown)}")
    if raw.get("schema_version") != 1:
        raise ConfigError(f"{path}: schema_version must be 1")
    defaults = raw.get("defaults", {})
    if not isinstance(defaults, dict) or set(defaults) - {"root", "shards"}:
        raise ConfigError(f"{path}: [defaults] may only hold root and shards")
    releases = raw.get("releases", {})
    if not isinstance(releases, dict) or not all(
        isinstance(v, str) and RELEASE.match(v) for v in releases.values()
    ):
        raise ConfigError(f"{path}: [releases] must map sources to release names such as 'v25'")
    datasets = raw.get("datasets")
    if not isinstance(datasets, dict) or not datasets:
        raise ConfigError(f"{path}: no [datasets.<id>] tables")


def _placed_by_site(path: Path, datasets: dict[str, Any], site: dict[str, Any]) -> dict[str, Any]:
    """The dataset tables, with what the site file sets for them."""
    placed = site.get("datasets", {})
    absent = sorted(set(placed) - set(datasets))
    if absent:
        raise ConfigError(
            f"the site file {site['path']} places {absent}, which {path} does not register"
        )
    return {
        dataset_id: {**entry, **placed.get(dataset_id, {})} if isinstance(entry, dict) else entry
        for dataset_id, entry in datasets.items()
    }


def settings(path: Path | str | None = None) -> tuple[Path, dict[str, str]]:
    """The cohort root and the registry's [releases].

    The root is RADGET_ROOT, else the site file's [defaults] root, else the registry's.

    Raises:
        ConfigError: a file cannot be read, or no usable root is set.
    """
    registry_file = config_path(path)
    try:
        raw = tomllib.loads(registry_file.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError) as e:
        raise ConfigError(f"cannot read {registry_file}: {e}") from e
    site, _ = site_file()
    root = cohort_root({**raw.get("defaults", {}), **site.get("defaults", {})})
    return root, dict(raw.get("releases", {}))


def get(dataset_id: str, path: Path | str | None = None) -> Dataset:
    """One dataset of the registry.

    Raises:
        ConfigError: the dataset is not registered, or the file is malformed.
    """
    return get_all([dataset_id], path)[0]


def get_all(dataset_ids: Iterable[str], path: Path | str | None = None) -> list[Dataset]:
    """Several datasets of the registry, which is read once.

    Raises:
        ConfigError: one is not registered, or the file is malformed.
    """
    datasets = load(path)
    for dataset_id in (ids := list(dataset_ids)):
        if dataset_id not in datasets:
            raise ConfigError(
                f"{dataset_id!r} is not in {config_path(path)}; registered: {', '.join(datasets)}"
            )
    return [datasets[dataset_id] for dataset_id in ids]
