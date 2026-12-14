"""Where data lands: the cohort root, and the site file that RADGET_SITE names."""

from __future__ import annotations

import os
import tomllib
from pathlib import Path
from typing import Any

from radget.errors import ConfigError
from radget.registry.schema import SITE_DATASET_KEYS, SITE_ENV


def cohort_root(defaults: dict[str, Any]) -> Path:
    """RADGET_ROOT, else the [defaults] root of the site or registry file, with ~ as home.

    Raises:
        ConfigError: neither is an absolute path.
    """
    root = os.environ.get("RADGET_ROOT") or defaults.get("root")
    if not isinstance(root, str) or not Path(root).expanduser().is_absolute():
        raise ConfigError(
            "[defaults] root (or RADGET_ROOT) must be an absolute path (~ for the home folder)"
        )
    return Path(root).expanduser()


def site_file() -> tuple[dict[str, Any], bytes]:
    """The settings of the site file that RADGET_SITE names, and its bytes.

    Returns:
        The settings (defaults, datasets, path) and the file's bytes. Without a site file,
        ({}, b"").

    Raises:
        ConfigError: the file cannot be read, or holds more than a site may set.
    """
    named = os.environ.get(SITE_ENV)
    if not named:
        return {}, b""
    path = Path(named).expanduser()
    try:
        data = path.read_bytes()
        raw = tomllib.loads(data.decode())
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError) as e:
        raise ConfigError(f"cannot read the site file {path} ({SITE_ENV}): {e}") from e
    defaults, datasets = raw.get("defaults", {}), raw.get("datasets", {})
    _check_site_tables(path, raw, defaults, datasets)
    return {"defaults": defaults, "datasets": datasets, "path": str(path)}, data


def _check_site_tables(path: Path, raw: dict[str, Any], defaults: Any, datasets: Any) -> None:
    if (
        set(raw) - {"defaults", "datasets"}
        or not isinstance(defaults, dict)
        or not isinstance(datasets, dict)
    ):
        raise ConfigError(
            f"the site file {path} may only hold [defaults] and [datasets.<id>] tables"
        )
    if set(defaults) - {"root", "shards"}:
        raise ConfigError(f"the site file {path}: [defaults] may only hold root and shards")
    for dataset_id, entry in datasets.items():
        if not isinstance(entry, dict) or set(entry) - SITE_DATASET_KEYS:
            raise ConfigError(
                f"the site file {path}: [datasets.{dataset_id}] may only set "
                f"{sorted(SITE_DATASET_KEYS)} (where a dataset already lies); "
                "what a dataset is belongs to the registry"
            )
