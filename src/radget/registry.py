"""The dataset registry (datasets.toml): what each dataset is, where it comes from and what is fetched.

Library use:
    registry.get("tcga_luad") -> Dataset
    registry.load() -> {dataset_id: Dataset}

The registry is the package's data/datasets.toml unless RADGET_CONFIG (or a path argument) names
another file. Every check that can fail raises ConfigError with the key that is wrong.

A site (a cluster, say) keeps what is its own in a site file that RADGET_SITE names, outside the registry:
where data lands there ([defaults] root), and for a dataset it downloaded before radget had one layout, the
folders it lies in ([datasets.<id>] layout and legacy). A site file places data; it cannot change what a
dataset is, where it comes from or its licence.
"""

from __future__ import annotations

import hashlib
import os
import re
import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from radget.errors import ConfigError

DEFAULT_CONFIG = Path(__file__).resolve().parent / "data" / "datasets.toml"
IMAGE_SOURCES = ("idc", "tcia", "synapse", "direct", "zenodo", "midrc", "tcia_aspera")
ADHOC_ONLY = ("midrc",)  # sources defined by a selection file, fetched with their module, never registered
# manual: files the owner fetches and `radget import`s; tcia_files: the plain files of a TCIA page;
# tcia_aspera: the files in a TCIA page's IBM Aspera packages (an image source too, for a dataset TCIA holds so)
COMPANION_SOURCES = ("geo", "gdc", "pdc", "manual", "tcia_files", "tcia_aspera")
LAYOUTS = ("standard", "cohort_store", "cohort_store_files", "legacy_nlst")
ANALYSIS_GROUPS = ("expert", "ai")  # IDC analysis results are filed as made by people or by software
SLIDES = "SM"  # slide microscopy: kept in a group of its own so it can be switched on or off
ID = re.compile(r"^[a-z0-9][a-z0-9_]*$")  # dataset, group and analysis result ids
ACCESSION = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")  # companion accessions name folders
SOURCE_ACCESSION = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 ._-]*$")  # TCIA collection names have spaces
MODALITY = re.compile(r"^[A-Z][A-Z0-9]*$")
ZENODO_RECORD = re.compile(r"^[0-9]+$")  # the record id of one version
TCIA_SLUG = re.compile(r"^[a-z0-9][a-z0-9-]*$")  # the slug of a TCIA collection or analysis result page
RELEASE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
SHA256 = re.compile(r"^[0-9a-f]{64}$")
SENTENCE = re.compile(r"\S")  # a not_fetched entry says something
DATASET_KEYS = {
    "title",
    "summary",
    "source",
    "accession",
    "modalities",
    "body_regions",
    "licence",
    "citation",
    "dois",
    "pubmed",
    "catalog",
    "layout",
    "legacy",
    "shards",
    "download",
    "groups",
    "companions",
    "archive",
    "extras",
    "confirm",
    "not_fetched",
}
COMPANION_KEYS = {
    "source",
    "accession",
    "title",
    "licence",
    "citation",
    "dois",
    "pubmed",
    "data_types",
    "data_categories",
    "filters",
    "folders",
    "link",
    "origin",
    "file_name",
    "sha256",
    "bytes",
    "confirm",
    "files",
    "packages",
}
MANUAL_KEYS = {"origin", "file_name", "sha256", "bytes"}  # only manual companions take these
CONFIRMING = ("manual", "tcia_files", "tcia_aspera")  # companions whose terms a user may have to confirm
LEGACY_KEYS = ("data_root", "manifest_root", "logs")
SITE_ENV = "RADGET_SITE"  # names the site file
SITE_DATASET_KEYS = {"layout", "legacy"}  # all a site file may set for a dataset: where it already lies


def plain_file_name(name: str) -> bool:
    """Whether a file name is one visible path component: no separator or control character, no leading dot."""
    return bool(name) and name.isprintable() and not name.startswith(".") and not set(name) & {"/", "\\"}


def _in(ids: tuple[str, ...]) -> str:
    return "(" + ", ".join(f"'{i}'" for i in ids) + ")"


@dataclass(frozen=True)
class Package:
    """One reviewed IBM Aspera package of a TCIA page: its title there, the number of its files and their bytes."""

    title: str
    files: int
    bytes: int


@dataclass(frozen=True)
class Group:
    """One folder of a dataset: IDC modalities or analysis results, or files by extension, name or package."""

    name: str
    modalities: tuple[str, ...] = ()
    analysis_results: tuple[str, ...] = ()
    parent: str | None = None  # Synapse folder the files are listed from
    extensions: tuple[str, ...] = ()  # Synapse file name endings that belong to this group
    files: tuple[str, ...] = ()  # Zenodo file names or glob patterns that belong to this group
    packages: tuple[Package, ...] = ()  # the Aspera packages whose files belong to this group

    @property
    def is_analysis(self) -> bool:
        """True for an expert/ai group; its folders carry the analysis_result_id."""
        return bool(self.analysis_results)

    def holds(self, modality: str | None, analysis_result: str | None) -> bool:
        """Whether a series belongs here: by its analysis result or, for an original one, by its modality."""
        if analysis_result:
            return analysis_result in self.analysis_results
        return not self.is_analysis and modality in self.modalities

    def condition(self) -> str:
        """The SQL condition (on IDC's index table) for a series to belong to this group."""
        if self.is_analysis:
            return f"analysis_result_id IN {_in(self.analysis_results)}"
        if len(self.modalities) == 1:
            return f"Modality = '{self.modalities[0]}' AND analysis_result_id IS NULL"
        return f"Modality IN {_in(self.modalities)} AND analysis_result_id IS NULL"


@dataclass(frozen=True)
class PinnedFile:
    """One reviewed file of a TCIA page: its published name, exact size and sha256."""

    name: str
    bytes: int
    sha256: str


@dataclass(frozen=True)
class Companion:
    """Data kept next to a dataset's images: files from GEO, the GDC, the PDC or a TCIA page, or a manual import."""

    source: str
    accession: str
    title: str
    licence: str
    citation: str
    dois: tuple[str, ...] = ()
    papers: tuple[int, ...] = ()
    data_types: tuple[str, ...] = ()  # GDC data_type values
    data_categories: tuple[str, ...] = ()  # PDC data_category values
    filters: tuple[tuple[str, tuple[str, ...]], ...] = ()  # GDC case fields and accepted values
    folders: tuple[str, ...] = ()  # GEO series folders: matrix, suppl
    link_field: str = ""  # GEO sample field that holds the imaging PatientID
    link_pattern: str = ""  # optional regex whose first group extracts it
    origin: str = ""  # manual: where the owner gets the file (it is never fetched by radget)
    file_name: str = ""  # manual: the file's published name
    sha256: str = ""  # manual: the file's sha256, once known (an import of another file is refused)
    bytes: int = 0  # manual: its size, once known
    confirm: str = ""  # manual, tcia_files, tcia_aspera: terms to confirm before an import or a download
    files: tuple[PinnedFile, ...] = ()  # tcia_files: the page's reviewed files, pinned
    packages: tuple[Package, ...] = ()  # tcia_aspera: the page's reviewed packages
    patterns: tuple[str, ...] = ()  # tcia_files and tcia_aspera, ad hoc only: names or globs that narrow the files


@dataclass(frozen=True)
class Archive:
    """One file published outside an archive service, pinned by sha256 and size.

    Raises:
        ConfigError: file_name, which the file is stored under, is not a plain file name.
    """

    file_name: str
    sha256: str
    bytes: int
    url: str = ""
    gdrive_id: str = ""

    def __post_init__(self) -> None:
        if not plain_file_name(self.file_name):
            raise ConfigError(f"{self.file_name!r} is not a plain file name (no folder, no leading dot)")


@dataclass(frozen=True)
class Dataset:
    """One registered dataset."""

    dataset_id: str
    title: str
    summary: str
    source: str
    accession: str
    release: str
    modalities: tuple[str, ...]
    body_regions: tuple[str, ...]
    licence: str
    citation: str
    dois: tuple[str, ...]
    papers: tuple[int, ...]
    catalog: tuple[tuple[str, int], ...]
    layout: str
    legacy: dict[str, Path] | None
    groups: tuple[Group, ...]
    download: tuple[str, ...]
    shards: int
    default_root: Path
    companions: tuple[Companion, ...] = ()
    archive: Archive | None = None
    extras: dict[str, str] = field(default_factory=dict)
    registry_sha256: str = ""  # of the registry file this entry was read from ("" for ad-hoc datasets)
    confirm: str = ""  # restrictive or unclear terms: `radget download` asks for an explicit confirmation
    not_fetched: tuple[str, ...] = ()  # parts of the dataset that exist elsewhere and its download leaves out, and why

    @property
    def group_names(self) -> list[str]:
        """Group names in registry order (the order of the IDC manifest query's CASE)."""
        return [g.name for g in self.groups]

    @property
    def analysis_groups(self) -> set[str]:
        """Names of the groups whose folders include the analysis_result_id."""
        return {g.name for g in self.groups if g.is_analysis}

    def group(self, name: str) -> Group:
        """The group of that name."""
        for g in self.groups:
            if g.name == name:
                return g
        raise ConfigError(f"{self.dataset_id} has no group {name!r}; groups: {', '.join(self.group_names)}")

    def selection(self, groups: list[str] | tuple[str, ...]) -> dict[str, list[str]]:
        """What the named groups select: modalities, analysis results, extensions, file patterns or packages."""
        return {
            g.name: [*g.modalities, *g.analysis_results, *g.extensions, *g.files, *(p.title for p in g.packages)]
            for g in self.groups
            if g.name in groups
        }

    def select_groups(self, groups: str | list[str] | tuple[str, ...] | None) -> list[str]:
        """Resolve a group selection: None for the defaults, "all", or names (a list or comma separated)."""
        if groups is None:
            return list(self.download)
        names = [groups] if isinstance(groups, str) else list(groups)
        names = [n.strip() for item in names for n in item.split(",") if n.strip()]
        if names == ["all"]:
            return self.group_names
        unknown = [n for n in names if n not in self.group_names]
        if unknown:
            raise ConfigError(f"unknown group(s): {sorted(unknown)}; choose from {self.group_names} or 'all'")
        return names


def _strings(value: object, where: str, pattern: re.Pattern[str] | None = None, empty: bool = False) -> tuple[str, ...]:
    if value is None and empty:
        return ()
    if not isinstance(value, list) or (not value and not empty) or not all(isinstance(v, str) for v in value):
        raise ConfigError(f"{where} must be a {'' if empty else 'non-empty '}list of strings")
    bad = [v for v in value if pattern is not None and not pattern.match(v)]
    if bad:
        raise ConfigError(f"{where} has malformed entries: {bad}")
    if len(set(value)) != len(value):
        raise ConfigError(f"{where} lists an entry twice")
    return tuple(value)


def _text(entry: dict[str, Any], key: str, where: str, required: bool = True) -> str:
    value = entry.get(key, "")
    if not isinstance(value, str) or (required and not value.strip()):
        raise ConfigError(f"{where} needs {key} (a non-empty string)")
    return value


def _ints(value: object, where: str) -> tuple[int, ...]:
    if value is None:
        return ()
    if not isinstance(value, list) or not all(isinstance(v, int) and not isinstance(v, bool) for v in value):
        raise ConfigError(f"{where} must be a list of PubMed ids (integers)")
    return tuple(value)


def _size(value: object, where: str) -> int:
    if not isinstance(value, int) or isinstance(value, bool) or value < 0:
        raise ConfigError(f"{where} must be a size in bytes (a whole number)")
    return value


def _group(did: str, source: str, name: str, spec: object) -> Group:
    where = f"[datasets.{did}.groups] {name}"
    if not ID.match(name):
        raise ConfigError(f"{where}: group names are lower case letters, digits and _")
    if not isinstance(spec, dict):
        raise ConfigError(f"{where} must be a table")
    if source in ("idc", "tcia"):
        if source == "tcia" and "analysis_results" in spec:
            raise ConfigError(f"{where}: TCIA groups take modalities only")
        if set(spec) - {"modalities", "analysis_results"} or len(spec) != 1:
            raise ConfigError(f"{where} needs exactly one of: modalities = [...], analysis_results = [...]")
        if "analysis_results" in spec:
            if name not in ANALYSIS_GROUPS:
                raise ConfigError(f"{where}: analysis results go in a group named {' or '.join(ANALYSIS_GROUPS)}")
            return Group(name, analysis_results=_strings(spec["analysis_results"], where, ID))
        if name in ANALYSIS_GROUPS:
            raise ConfigError(f"{where}: the names {ANALYSIS_GROUPS} are kept for analysis results")
        modalities = _strings(spec["modalities"], where, MODALITY)
        if SLIDES in modalities and len(modalities) > 1:
            raise ConfigError(f"{where}: put {SLIDES} (slide microscopy) in a group of its own")
        return Group(name, modalities=modalities)
    if source == "synapse":
        if set(spec) != {"parent", "extensions"}:
            raise ConfigError(f"{where} needs parent = 'syn...' and extensions = [...]")
        parent = spec["parent"]
        if not isinstance(parent, str) or not re.fullmatch(r"syn[0-9]+", parent):
            raise ConfigError(f"{where}: parent must be a Synapse id such as syn123")
        return Group(name, parent=parent, extensions=_strings(spec["extensions"], where, re.compile(r"^\.[a-z0-9.]+$")))
    if source == "zenodo":
        if set(spec) != {"files"}:
            raise ConfigError(f"{where} needs files = [...] (file names or glob patterns such as '*.zip')")
        return Group(name, files=_strings(spec["files"], where, re.compile(r"^[^/\n]+$")))
    if source == "tcia_aspera":
        if set(spec) != {"packages"}:
            raise ConfigError(f"{where} needs packages = [...] (IBM Aspera packages of the TCIA page)")
        return Group(name, packages=_packages(spec["packages"], where))
    if spec:
        raise ConfigError(f"{where}: {source} groups take no settings")
    return Group(name)


def _pinned(value: object, where: str) -> tuple[PinnedFile, ...]:
    if value is None:
        return ()
    if not isinstance(value, list) or not all(
        isinstance(f, dict) and set(f) == {"name", "bytes", "sha256"} for f in value
    ):
        raise ConfigError(f"{where}: files entries are {{ name = ..., bytes = ..., sha256 = ... }}")
    out = []
    for f in value:
        name, size, digest = f["name"], f["bytes"], f["sha256"]
        if not isinstance(name, str) or not plain_file_name(name):
            raise ConfigError(f"{where}: a files name must be a plain file name")
        if not isinstance(size, int) or isinstance(size, bool) or size < 1:
            raise ConfigError(f"{where}: a files entry needs bytes (the exact size)")
        if not isinstance(digest, str) or not SHA256.match(digest):
            raise ConfigError(f"{where}: a files sha256 must be 64 lower-case hex characters")
        out.append(PinnedFile(name, size, digest))
    if len({f.name for f in out}) != len(out):
        raise ConfigError(f"{where} lists a file twice")
    return tuple(out)


def _packages(value: object, where: str) -> tuple[Package, ...]:
    """The packages an entry names (none when it has no such key); files and bytes are what a build checks."""
    if value is None:
        return ()
    if not isinstance(value, list) or not all(
        isinstance(p, dict)
        and set(p) == {"title", "files", "bytes"}
        and isinstance(p["title"], str)
        and p["title"].strip()
        and all(isinstance(p[k], int) and not isinstance(p[k], bool) and p[k] > 0 for k in ("files", "bytes"))
        for p in value
    ):
        raise ConfigError(f"{where}: packages entries are {{ title = ..., files = <how many>, bytes = <in all> }}")
    if len({p["title"] for p in value}) != len(value):
        raise ConfigError(f"{where} lists a package twice")
    return tuple(Package(p["title"], p["files"], p["bytes"]) for p in value)


def _companion(did: str, k: int, entry: object) -> Companion:
    where = f"[[datasets.{did}.companions]] #{k + 1}"
    if not isinstance(entry, dict):
        raise ConfigError(f"{where} must be a table")
    unknown = set(entry) - COMPANION_KEYS
    if unknown:
        raise ConfigError(f"{where} has unknown keys {sorted(unknown)}")
    source = _text(entry, "source", where)
    if source not in COMPANION_SOURCES:
        raise ConfigError(f"{where}: source must be one of {COMPANION_SOURCES}")
    accession = _text(entry, "accession", where)
    if not ACCESSION.match(accession):
        raise ConfigError(f"{where}: malformed accession {accession!r}")
    filters = entry.get("filters", {})
    if not isinstance(filters, dict):
        raise ConfigError(f"{where}: filters must be a table of field = [values]")
    link = entry.get("link", {})
    if not isinstance(link, dict) or set(link) - {"field", "pattern"}:
        raise ConfigError(f"{where}: link must be {{ field = ..., pattern = ... }}")
    c = Companion(
        source=source,
        accession=accession,
        title=_text(entry, "title", where),
        licence=_text(entry, "licence", where),
        citation=_text(entry, "citation", where),
        dois=_strings(entry.get("dois"), f"{where} dois", empty=True),
        papers=_ints(entry.get("pubmed"), f"{where} pubmed"),
        data_types=_strings(entry.get("data_types"), f"{where} data_types", empty=True),
        data_categories=_strings(entry.get("data_categories"), f"{where} data_categories", empty=True),
        filters=tuple((key, _strings(v, f"{where} filters.{key}")) for key, v in filters.items()),
        folders=_strings(entry.get("folders"), f"{where} folders", empty=True),
        link_field=str(link.get("field", "")),
        link_pattern=str(link.get("pattern", "")),
        origin=_text(entry, "origin", where, required=source == "manual"),
        file_name=_text(entry, "file_name", where, required=False),
        sha256=_text(entry, "sha256", where, required=False),
        bytes=_size(entry.get("bytes", 0), f"{where} bytes"),
        confirm=_text(entry, "confirm", where, required=False),
        files=_pinned(entry.get("files"), where),
        packages=_packages(entry.get("packages"), where),
    )
    if source != "manual" and set(entry) & MANUAL_KEYS:
        raise ConfigError(f"{where}: {sorted(set(entry) & MANUAL_KEYS)} only go with source = 'manual'")
    if source not in CONFIRMING and "confirm" in entry:
        raise ConfigError(f"{where}: confirm only goes with source = 'manual', 'tcia_files' or 'tcia_aspera'")
    if source != "tcia_files" and "files" in entry:
        raise ConfigError(f"{where}: files only goes with source = 'tcia_files'")
    if source != "tcia_aspera" and "packages" in entry:
        raise ConfigError(f"{where}: packages only goes with source = 'tcia_aspera'")
    if source in ("tcia_files", "tcia_aspera") and not TCIA_SLUG.match(accession):
        raise ConfigError(f"{where}: a {source} accession is the slug of a TCIA page (lower case, digits and -)")
    if source == "tcia_files" and not c.files:
        raise ConfigError(
            f"{where}: a tcia_files companion lists files = [{{ name = ..., bytes = ..., sha256 = ... }}]"
        )
    if source == "tcia_aspera" and not c.packages:
        raise ConfigError(
            f"{where}: a tcia_aspera companion lists packages = [{{ title = ..., files = ..., bytes = ... }}]"
        )
    if source == "manual":
        if c.file_name and not plain_file_name(c.file_name):
            raise ConfigError(f"{where}: file_name must be a plain file name")
        if c.sha256 and not SHA256.match(c.sha256):
            raise ConfigError(f"{where}: sha256 must be 64 lower-case hex characters")
    if source == "gdc" and not c.data_types:
        raise ConfigError(f"{where}: a gdc companion lists data_types")
    if source == "pdc" and not c.data_categories:
        raise ConfigError(f"{where}: a pdc companion lists data_categories")
    if source == "geo":
        if not c.link_field or set(c.folders) - {"matrix", "suppl"} or not c.folders:
            raise ConfigError(f"{where}: a geo companion needs folders (matrix, suppl) and link.field")
        if c.link_pattern:
            try:
                if re.compile(c.link_pattern).groups != 1:
                    raise ConfigError(f"{where}: link.pattern needs exactly one group")
            except re.error as e:
                raise ConfigError(f"{where}: link.pattern is not a valid regex: {e}") from e
    return c


def _archive(did: str, spec: object) -> Archive:
    where = f"[datasets.{did}.archive]"
    if not isinstance(spec, dict) or set(spec) - {"url", "gdrive_id", "file_name", "sha256", "bytes"}:
        raise ConfigError(f"{where} takes url or gdrive_id, file_name, sha256 and bytes")
    if bool(spec.get("url")) == bool(spec.get("gdrive_id")):
        raise ConfigError(f"{where} needs exactly one of url and gdrive_id")
    if not isinstance(spec.get("sha256"), str) or not SHA256.match(spec["sha256"]):
        raise ConfigError(f"{where} needs sha256 (64 lower-case hex characters)")
    size = spec.get("bytes")
    if not isinstance(size, int) or isinstance(size, bool) or size < 1:
        raise ConfigError(f"{where} needs bytes (the exact size)")
    name = _text(spec, "file_name", where)
    if not plain_file_name(name):
        raise ConfigError(f"{where}: file_name must be a plain file name")
    return Archive(name, spec["sha256"], size, str(spec.get("url", "")), str(spec.get("gdrive_id", "")))


def _legacy(did: str, spec: object) -> dict[str, Path]:
    where = f"[datasets.{did}.legacy]"
    if not isinstance(spec, dict) or set(spec) != set(LEGACY_KEYS):
        raise ConfigError(f"{where} needs exactly {LEGACY_KEYS}")
    out = {}
    for key in LEGACY_KEYS:
        path = Path(str(spec[key]))
        if not path.is_absolute():
            raise ConfigError(f"{where} {key} must be an absolute path")
        out[key] = path
    return out


def _dataset(did: str, entry: object, defaults: dict[str, Any], releases: dict[str, str], digest: str) -> Dataset:
    where = f"[datasets.{did}]"
    if not ID.match(did):
        raise ConfigError(f"dataset id {did!r}: use lower case letters, digits and _")
    if not isinstance(entry, dict):
        raise ConfigError(f"{where} must be a table")
    unknown = set(entry) - DATASET_KEYS
    if unknown:
        raise ConfigError(f"{where} has unknown keys {sorted(unknown)}; allowed: {sorted(DATASET_KEYS)}")
    source = _text(entry, "source", where)
    if source not in IMAGE_SOURCES:
        raise ConfigError(f"{where}: source must be one of {IMAGE_SOURCES}")
    if source in ADHOC_ONLY:
        raise ConfigError(f"{where}: a {source} dataset is a selection file, fetched with radget {source} <file>")
    if not isinstance(entry.get("groups"), dict) or not entry["groups"]:
        raise ConfigError(f"{where} needs a [datasets.{did}.groups] table")
    groups = tuple(_group(did, source, name, spec) for name, spec in entry["groups"].items())
    for kind in ("modalities", "analysis_results", "packages"):
        seen: dict[str, str] = {}
        for g in groups:
            for item in (i.title if isinstance(i, Package) else i for i in getattr(g, kind)):
                if item in seen:
                    raise ConfigError(f"{where} {item} is in both {seen[item]} and {g.name}")
                seen[item] = g.name
    download = _strings(entry.get("download"), f"{where} download", ID)
    missing = [d for d in download if d not in {g.name for g in groups}]
    if missing:
        raise ConfigError(f"{where} download names groups that are not defined: {missing}")
    shards = entry.get("shards", defaults.get("shards", 1))
    if not isinstance(shards, int) or isinstance(shards, bool) or shards < 1:
        raise ConfigError(f"{where} shards must be a whole number >= 1")
    layout = entry.get("layout", "standard")
    if layout not in LAYOUTS:
        raise ConfigError(f"{where} layout must be one of {LAYOUTS}")
    legacy = _legacy(did, entry.get("legacy")) if layout == "legacy_nlst" else None
    if layout != "legacy_nlst" and "legacy" in entry:
        raise ConfigError(f"{where}: [legacy] paths only go with layout = 'legacy_nlst'")
    companions = tuple(_companion(did, k, c) for k, c in enumerate(entry.get("companions", [])))
    if companions and layout == "legacy_nlst":
        raise ConfigError(f"{where}: companions need the standard or cohort_store layout")
    if source == "tcia_aspera" and any(c.source == source for c in companions):
        raise ConfigError(f"{where}: its images are IBM Aspera packages, so its companions cannot be")
    archive = _archive(did, entry["archive"]) if "archive" in entry else None
    if (source == "direct") != (archive is not None):
        raise ConfigError(f"{where}: a direct dataset, and only a direct dataset, has an [archive] table")
    catalog = entry.get("catalog", [])
    if not isinstance(catalog, list) or not all(
        isinstance(c, dict) and set(c) == {"name", "pubmed"} and isinstance(c["pubmed"], int) for c in catalog
    ):
        raise ConfigError(f"{where} catalog must be a list of {{ name = ..., pubmed = ... }}")
    if "body_regions" not in entry:
        raise ConfigError(f"{where} needs body_regions (an empty list when the source does not name them)")
    accession = _text(entry, "accession", where)
    if not SOURCE_ACCESSION.match(accession):
        raise ConfigError(f"{where}: malformed accession {accession!r}")
    if source == "zenodo" and not ZENODO_RECORD.match(accession):
        raise ConfigError(f"{where}: a zenodo accession is the record id of one version (digits only)")
    if source == "tcia_aspera" and not TCIA_SLUG.match(accession):
        raise ConfigError(f"{where}: a tcia_aspera accession is the slug of a TCIA page (lower case, digits and -)")
    release = releases.get(source, "")
    if source == "idc" and not release:
        raise ConfigError("[releases] needs idc = 'vNN'")
    extras = entry.get("extras", {})
    if not isinstance(extras, dict) or not all(isinstance(v, str) for v in extras.values()):
        raise ConfigError(f"{where} extras must be a table of strings")
    root = _root(defaults)
    return Dataset(
        dataset_id=did,
        title=_text(entry, "title", where),
        summary=_text(entry, "summary", where),
        source=source,
        accession=accession,
        release=release,
        modalities=_strings(entry.get("modalities"), f"{where} modalities", MODALITY),
        body_regions=_strings(entry["body_regions"], f"{where} body_regions", ID, empty=True),
        licence=_text(entry, "licence", where),
        citation=_text(entry, "citation", where),
        dois=_strings(entry.get("dois"), f"{where} dois", empty=True),
        papers=_ints(entry.get("pubmed"), f"{where} pubmed"),
        catalog=tuple((str(c["name"]), int(c["pubmed"])) for c in catalog),
        layout=layout,
        legacy=legacy,
        groups=groups,
        download=download,
        shards=shards,
        default_root=root,
        companions=companions,
        archive=archive,
        extras=dict(extras),
        registry_sha256=digest,
        confirm=_text(entry, "confirm", where, required=False),
        not_fetched=_strings(entry.get("not_fetched"), f"{where} not_fetched", SENTENCE, empty=True),
    )


def _root(defaults: dict[str, Any]) -> Path:
    """The cohort root: RADGET_ROOT, else [defaults] root (the site file's, else the registry's); ~ is home."""
    root = os.environ.get("RADGET_ROOT") or defaults.get("root")
    if not isinstance(root, str) or not Path(root).expanduser().is_absolute():
        raise ConfigError("[defaults] root (or RADGET_ROOT) must be an absolute path (~ for the home folder)")
    return Path(root).expanduser()


def site_file() -> tuple[dict[str, Any], bytes]:
    """The settings of the site file that RADGET_SITE names, and its bytes; ({}, b"") when there is none.

    Raises:
        ConfigError: the file cannot be read, or holds more than a site may set.
    """
    named = os.environ.get(SITE_ENV)
    if not named:
        return {}, b""
    p = Path(named).expanduser()
    try:
        data = p.read_bytes()
        raw = tomllib.loads(data.decode())
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError) as e:
        raise ConfigError(f"cannot read the site file {p} ({SITE_ENV}): {e}") from e
    defaults, datasets = raw.get("defaults", {}), raw.get("datasets", {})
    if set(raw) - {"defaults", "datasets"} or not isinstance(defaults, dict) or not isinstance(datasets, dict):
        raise ConfigError(f"the site file {p} may only hold [defaults] and [datasets.<id>] tables")
    if set(defaults) - {"root", "shards"}:
        raise ConfigError(f"the site file {p}: [defaults] may only hold root and shards")
    for did, entry in datasets.items():
        if not isinstance(entry, dict) or set(entry) - SITE_DATASET_KEYS:
            raise ConfigError(
                f"the site file {p}: [datasets.{did}] may only set {sorted(SITE_DATASET_KEYS)} (where a dataset "
                "already lies); what a dataset is belongs to the registry"
            )
    return {"defaults": defaults, "datasets": datasets, "path": str(p)}, data


def config_path(path: Path | str | None = None) -> Path:
    """The registry file: the argument, else RADGET_CONFIG, else the bundled datasets.toml."""
    return Path(path or os.environ.get("RADGET_CONFIG") or DEFAULT_CONFIG)


def load(path: Path | str | None = None) -> dict[str, Dataset]:
    """Read and check every dataset in a registry file.

    Args:
        path: the TOML file (default: RADGET_CONFIG, else the bundled datasets.toml).

    Returns:
        Datasets by id, in file order.

    Raises:
        ConfigError: the file is missing or malformed, or contradicts itself.
    """
    p = config_path(path)
    try:
        data = p.read_bytes()
        raw = tomllib.loads(data.decode())
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError) as e:
        raise ConfigError(f"cannot read {p}: {e}") from e
    site, site_data = site_file()
    digest = hashlib.sha256(data + site_data).hexdigest()  # of the registry and, when one is in force, the site file
    unknown = set(raw) - {"schema_version", "defaults", "releases", "datasets"}
    if unknown:
        raise ConfigError(f"{p}: unknown top-level keys {sorted(unknown)}")
    if raw.get("schema_version") != 1:
        raise ConfigError(f"{p}: schema_version must be 1")
    defaults = raw.get("defaults", {})
    if not isinstance(defaults, dict) or set(defaults) - {"root", "shards"}:
        raise ConfigError(f"{p}: [defaults] may only hold root and shards")
    releases = raw.get("releases", {})
    if not isinstance(releases, dict) or not all(isinstance(v, str) and RELEASE.match(v) for v in releases.values()):
        raise ConfigError(f"{p}: [releases] must map sources to release names such as 'v25'")
    datasets = raw.get("datasets")
    if not isinstance(datasets, dict) or not datasets:
        raise ConfigError(f"{p}: no [datasets.<id>] tables")
    defaults = {**defaults, **site.get("defaults", {})}
    placed = site.get("datasets", {})
    absent = sorted(set(placed) - set(datasets))
    if absent:
        raise ConfigError(f"the site file {site['path']} places {absent}, which {p} does not register")
    merged = {
        did: {**entry, **placed.get(did, {})} if isinstance(entry, dict) else entry for did, entry in datasets.items()
    }
    return {did: _dataset(did, entry, defaults, releases, digest) for did, entry in merged.items()}


def settings(path: Path | str | None = None) -> tuple[Path, dict[str, str]]:
    """The cohort root (RADGET_ROOT, else the site file's or the registry's [defaults] root) and [releases]."""
    p = config_path(path)
    try:
        raw = tomllib.loads(p.read_text())
    except (OSError, tomllib.TOMLDecodeError) as e:
        raise ConfigError(f"cannot read {p}: {e}") from e
    site, _ = site_file()
    root = _root({**raw.get("defaults", {}), **site.get("defaults", {})})
    return root, dict(raw.get("releases", {}))


def get(dataset_id: str, path: Path | str | None = None) -> Dataset:
    """One dataset from the registry.

    Raises:
        ConfigError: the dataset is not registered, or the file is malformed.
    """
    datasets = load(path)
    if dataset_id not in datasets:
        raise ConfigError(f"{dataset_id!r} is not in {config_path(path)}; registered: {', '.join(datasets)}")
    return datasets[dataset_id]
