"""Where every dataset lands on disk: the layout of data/layout.toml, filled in for one dataset.

Standard layout, the same for every source:

    <root>/<dataset_id>/
        DATASET.json                                   dataset card (no identifiers)
        images/<group>[/<analysis_result_id>]/<uu>/<object_id>/
        companions/<source>/<accession>/<group>/<uu>/<object_id>/
        manifests/<source>/<release>/                  shards, summary.json, ledger/, verification_<UTC>.json
        links/<source>_<accession>.csv                 imaging PatientID to molecular case (private)
        logs/

No path holds a patient, study or series identifier: the private mapping lives only in the manifests.
"""

from __future__ import annotations

import hashlib
import re
import tomllib
from dataclasses import dataclass
from functools import cache
from pathlib import Path
from typing import Any

from radget.errors import ConfigError
from radget.registry import Dataset

SPEC_FILE = Path(__file__).resolve().parent / "data" / "layout.toml"


@cache
def spec() -> dict[str, Any]:
    """The machine-readable layout definition (data/layout.toml)."""
    return tomllib.loads(SPEC_FILE.read_text())


def rule(name: str) -> re.Pattern[str]:
    """A compiled pattern from the layout rules."""
    return re.compile(str(spec()["rules"][name]))


def is_uuid(value: str) -> bool:
    """True for a lower-case canonical UUID."""
    return bool(rule("uuid").match(value))


def bucket(object_id: str) -> str:
    """The two-character folder (uu) that spreads objects: the start of a UUID, else of its sha256."""
    if is_uuid(object_id):
        return object_id[:2]
    return hashlib.sha256(object_id.encode()).hexdigest()[:2]


SAFE_TOKEN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")


def safe(token: str) -> str:
    """A path component, after checking it cannot leave its folder (no slash, no leading dot)."""
    if not SAFE_TOKEN.match(token) or ".." in token:
        raise ConfigError(f"unsafe path component {token!r}")
    return token


def object_relpath(group: str, object_id: str, subgroup: str | None = None) -> str:
    """Path of an image object relative to images/: <group>[/<subgroup>]/<uu>/<object_id>."""
    parts = [safe(group), *([safe(subgroup)] if subgroup else []), bucket(object_id), safe(object_id)]
    return "/".join(parts)


def companion_relpath(accession: str, group: str, object_id: str) -> str:
    """Path of a companion object relative to companions/<source>/: <accession>/<group>/<uu>/<object_id>."""
    return f"{safe(accession)}/{safe(group)}/{bucket(object_id)}/{safe(object_id)}"


def check_object_id(source: str, object_id: str) -> None:
    """Raise ConfigError unless object_id has the form the layout gives that source."""
    kind = spec()["rules"]["object_id"][source]
    if not rule(kind).match(object_id):
        raise ConfigError(f"{source} object id {object_id!r} is not a {kind} id")


@dataclass(frozen=True)
class Paths:
    """The folders of one dataset."""

    dataset_id: str
    layout: str
    dataset_dir: Path | None
    card: Path
    images: Path
    manifests: Path
    logs: Path
    companions: Path | None
    links: Path | None
    _templates: tuple[tuple[str, str], ...]

    def _fill(self, key: str, **values: str) -> Path:
        return Path(dict(self._templates)[key].format(**values))

    def manifest_dir(self, source: str, release: str) -> Path:
        """Folder of the manifest of one source and release."""
        if not rule("release").match(release):
            raise ConfigError(f"malformed release {release!r}")
        return self._fill("manifest_dir", source=source, release=release)

    def companion_root(self, source: str) -> Path:
        """companions/<source>/, the folder companion relpaths start from."""
        if self.companions is None:
            raise ConfigError(f"{self.dataset_id}: the {self.layout} layout has no companions folder")
        return self.companions / source

    def link_table(self, source: str, accession: str) -> Path:
        """links/<source>_<accession>.csv."""
        if self.links is None:
            raise ConfigError(f"{self.dataset_id}: the {self.layout} layout has no links folder")
        return self._fill("link_table", source=source, accession=accession)

    def as_dict(self) -> dict[str, str | None]:
        """The resolved folders as strings (for `radget layout` and the Slurm wrappers)."""
        return {
            "dataset_id": self.dataset_id,
            "layout": self.layout,
            "dataset_dir": str(self.dataset_dir) if self.dataset_dir else None,
            "card": str(self.card),
            "images": str(self.images),
            "manifests": str(self.manifests),
            "logs": str(self.logs),
            "companions": str(self.companions) if self.companions else None,
            "links": str(self.links) if self.links else None,
        }


def paths_for(
    ds: Dataset,
    root: Path | str | None = None,
    data_root: Path | str | None = None,
    manifest_root: Path | str | None = None,
    logs: Path | str | None = None,
) -> Paths:
    """Resolve a dataset's folders.

    Args:
        ds: the dataset.
        root: cohort root for the standard layout (default: RADGET_ROOT, else [defaults] root).
        data_root: use this images folder instead (one run; NLST's old NLST_DATA/IDC_DATA overrides).
        manifest_root: use this manifests folder instead.
        logs: use this log folder instead.
    """
    templates: dict[str, str] = dict(spec()["layouts"][ds.layout])
    values: dict[str, str] = {
        "root": str(Path(root).expanduser() if root else ds.default_root),
        "dataset_id": ds.dataset_id,
    }
    if ds.legacy:
        values |= {
            "data_root": str(ds.legacy["data_root"]),
            "manifest_root": str(ds.legacy["manifest_root"]),
            "logs_root": str(ds.legacy["logs"]),
        }
    overrides = {"images": data_root, "manifests": manifest_root, "logs": logs}
    resolved: dict[str, str] = {}
    for key, template in templates.items():
        if "{source}" in template:
            continue  # filled per call (manifest_dir, link_table)
        given = overrides.get(key)
        resolved[key] = str(Path(given).expanduser()) if given else template.format(**values, **resolved)
    late = {k: v for k, v in templates.items() if k not in resolved}
    for key in late:
        late[key] = (
            late[key].replace("{manifests}", resolved["manifests"]).replace("{links}", resolved.get("links", ""))
        )
    return Paths(
        dataset_id=ds.dataset_id,
        layout=ds.layout,
        dataset_dir=Path(resolved["dataset_dir"]) if resolved.get("dataset_dir") else None,
        card=Path(resolved["card"]),
        images=Path(resolved["images"]),
        manifests=Path(resolved["manifests"]),
        logs=Path(resolved["logs"]),
        companions=Path(resolved["companions"]) if resolved.get("companions") else None,
        links=Path(resolved["links"]) if resolved.get("links") else None,
        _templates=tuple(late.items()),
    )
