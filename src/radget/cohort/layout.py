"""Where every dataset lands on disk: the layout of data/layout.toml, filled in for one dataset.

Standard layout, the same for every source:

    <root>/<dataset_id>/
        DATASET.json                        dataset card (no identifiers)
        images/<group>[/<analysis_result_id>]/<uu>/<object_id>/
        companions/<source>/<accession>/<group>/<uu>/<object_id>/
        manifests/<source>/<release>/       shards, summary.json, ledger/, verification_<UTC>.json
        links/<source>_<accession>.csv      imaging PatientID to molecular case (private)
        clinical/                           clinical tables under their published names
        logs/

No path holds a patient, study or series identifier: the private mapping lives only in the
manifests.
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

SPEC_FILE = Path(__file__).resolve().parents[1] / "data" / "layout.toml"


# ----------------------------------------------------------------------
# Names and relative paths
# ----------------------------------------------------------------------


@cache
def spec() -> dict[str, Any]:
    """The layout definition in data/layout.toml."""
    return tomllib.loads(SPEC_FILE.read_text(encoding="utf-8"))


def rule(name: str) -> re.Pattern[str]:
    """A compiled pattern from the layout rules."""
    return re.compile(str(spec()["rules"][name]))


def is_uuid(value: str) -> bool:
    """True for a lower-case canonical UUID."""
    return bool(rule("uuid").match(value))


def bucket(object_id: str) -> str:
    """The two-character folder (uu) that spreads objects over folders.

    It is the start of a UUID, else the start of the id's sha256.
    """
    if is_uuid(object_id):
        return object_id[:2]
    return hashlib.sha256(object_id.encode()).hexdigest()[:2]


SAFE_TOKEN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")


def safe(token: str) -> str:
    """A path component, once checked to stay in its folder: no slash, no leading dot."""
    if not SAFE_TOKEN.match(token) or ".." in token:
        raise ConfigError(f"unsafe path component {token!r}")
    return token


def object_relpath(group: str, object_id: str, subgroup: str | None = None) -> str:
    """Path of an image object relative to images/: <group>[/<subgroup>]/<uu>/<object_id>."""
    parts = [safe(group)]
    if subgroup:
        parts.append(safe(subgroup))
    parts += [bucket(object_id), safe(object_id)]
    return "/".join(parts)


def companion_relpath(accession: str, group: str, object_id: str) -> str:
    """A companion object's path under companions/<source>/: accession, group, uu, object id."""
    return f"{safe(accession)}/{safe(group)}/{bucket(object_id)}/{safe(object_id)}"


def check_object_id(source: str, object_id: str) -> None:
    """Raise ConfigError unless object_id has the form the layout gives that source."""
    kind = spec()["rules"]["object_id"][source]
    if not rule(kind).match(object_id):
        raise ConfigError(f"{source} object id {object_id!r} is not a {kind} id")


# ----------------------------------------------------------------------
# The folders of one dataset
# ----------------------------------------------------------------------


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
    clinical: Path | None
    _templates: tuple[tuple[str, str], ...]  # still to fill, per source and accession

    def _fill(self, key: str, **values: str) -> Path:
        return Path(dict(self._templates)[key].format(**values))

    def manifest_dir(self, source: str, release: str) -> Path:
        """The folder of the manifest of one source and release."""
        if not rule("release").match(release):
            raise ConfigError(f"malformed release {release!r}")
        return self._fill("manifest_dir", source=source, release=release)

    def companion_root(self, source: str) -> Path:
        """companions/<source>/, the folder companion relpaths start from."""
        if self.companions is None:
            raise ConfigError(
                f"{self.dataset_id}: the {self.layout} layout has no companions folder"
            )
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
            "clinical": str(self.clinical) if self.clinical else None,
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
        data_root: use this images folder instead, for one run (what NLST_DATA and IDC_DATA set).
        manifest_root: use this manifests folder instead.
        logs: use this log folder instead.

    Returns:
        The folders.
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
    folders: dict[str, str] = {}
    for key, template in templates.items():
        if "{source}" in template:
            continue  # filled per call (manifest_dir, link_table)
        given = overrides.get(key)
        if given:
            folders[key] = str(Path(given).expanduser())
        else:
            folders[key] = template.format(**values, **folders)
    per_source = {
        key: template.replace("{manifests}", folders["manifests"]).replace(
            "{links}", folders.get("links", "")
        )
        for key, template in templates.items()
        if key not in folders
    }
    return Paths(
        dataset_id=ds.dataset_id,
        layout=ds.layout,
        dataset_dir=_folder(folders, "dataset_dir"),
        card=Path(folders["card"]),
        images=Path(folders["images"]),
        manifests=Path(folders["manifests"]),
        logs=Path(folders["logs"]),
        companions=_folder(folders, "companions"),
        links=_folder(folders, "links"),
        clinical=_folder(folders, "clinical"),
        _templates=tuple(per_source.items()),
    )


def _folder(folders: dict[str, str], key: str) -> Path | None:
    """A folder that a layout may not have."""
    return Path(folders[key]) if folders.get(key) else None
