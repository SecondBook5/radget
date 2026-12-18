"""The registry's records: a Dataset, its groups and archive, and its companions."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from radget.errors import ConfigError
from radget.registry.values import plain_file_name


def _sql_list(ids: tuple[str, ...]) -> str:
    return "(" + ", ".join(f"'{i}'" for i in ids) + ")"


# ----------------------------------------------------------------------
# Groups of a dataset
# ----------------------------------------------------------------------


@dataclass(frozen=True)
class Package:
    """One reviewed IBM Aspera package of a TCIA page: title, file count and bytes."""

    title: str
    files: int
    bytes: int


@dataclass(frozen=True)
class Group:
    """One folder of a dataset: IDC modalities or analysis results, or files of one kind."""

    name: str
    modalities: tuple[str, ...] = ()
    analysis_results: tuple[str, ...] = ()
    parent: str | None = None  # Synapse folder the files are listed from
    extensions: tuple[str, ...] = ()  # Synapse file name endings that belong to this group
    files: tuple[str, ...] = ()  # Zenodo file names or glob patterns that belong to this group
    packages: tuple[Package, ...] = ()  # the Aspera packages whose files belong to this group

    @property
    def is_analysis(self) -> bool:
        """Whether this is an expert or ai group, filed by analysis_result_id."""
        return bool(self.analysis_results)

    def holds(self, modality: str | None, analysis_result: str | None) -> bool:
        """Whether a series belongs here: by its analysis result, else by its modality."""
        if analysis_result:
            return analysis_result in self.analysis_results
        return not self.is_analysis and modality in self.modalities

    def condition(self) -> str:
        """The SQL condition on IDC's index table that picks this group's series."""
        if self.is_analysis:
            return f"analysis_result_id IN {_sql_list(self.analysis_results)}"
        if len(self.modalities) == 1:
            return f"Modality = '{self.modalities[0]}' AND analysis_result_id IS NULL"
        return f"Modality IN {_sql_list(self.modalities)} AND analysis_result_id IS NULL"


# ----------------------------------------------------------------------
# Companions and archives
# ----------------------------------------------------------------------


@dataclass(frozen=True)
class PinnedFile:
    """One reviewed file of a TCIA page: its published name, exact size and sha256."""

    name: str
    bytes: int
    sha256: str


@dataclass(frozen=True)
class Companion:
    """Data kept beside a dataset's images: from GEO, the GDC, the PDC, a TCIA page or an import."""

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
    confirm: str = ""  # manual, tcia_files, tcia_aspera: terms to confirm before fetching
    files: tuple[PinnedFile, ...] = ()  # tcia_files: the page's reviewed files, pinned
    packages: tuple[Package, ...] = ()  # tcia_aspera: the page's reviewed packages
    # Which of its files are clinical: None = the source's own rule, () = none, else file names or
    # globs (fnmatch, case-sensitive)
    clinical: tuple[str, ...] | None = None
    # tcia_files and tcia_aspera, ad hoc only: names or globs that narrow the files
    patterns: tuple[str, ...] = ()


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
            raise ConfigError(
                f"{self.file_name!r} is not a plain file name (no folder, no leading dot)"
            )


# ----------------------------------------------------------------------
# Datasets
# ----------------------------------------------------------------------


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
    # sha256 of the registry files this entry was read from, "" for an ad hoc dataset
    registry_sha256: str = ""
    # Restrictive or unclear terms: `radget download` asks for an explicit confirmation.
    confirm: str = ""
    # Parts of the dataset that exist elsewhere and its download leaves out, and why.
    not_fetched: tuple[str, ...] = ()

    @property
    def group_names(self) -> list[str]:
        """Group names in registry order (the order of the IDC manifest query's CASE)."""
        return [group.name for group in self.groups]

    @property
    def analysis_groups(self) -> set[str]:
        """Names of the groups whose folders include the analysis_result_id."""
        return {group.name for group in self.groups if group.is_analysis}

    def group(self, name: str) -> Group:
        """The group of that name.

        Raises:
            ConfigError: the dataset has no such group.
        """
        for candidate in self.groups:
            if candidate.name == name:
                return candidate
        raise ConfigError(
            f"{self.dataset_id} has no group {name!r}; groups: {', '.join(self.group_names)}"
        )

    def selection(self, groups: list[str] | tuple[str, ...]) -> dict[str, list[str]]:
        """What each named group selects: modalities, results, extensions, patterns or packages."""
        # A pinned archive is another file if its sha256 differs.
        pin = [f"sha256:{self.archive.sha256}"] if self.archive is not None else []
        return {
            group.name: [
                *group.modalities,
                *group.analysis_results,
                *group.extensions,
                *group.files,
                *(package.title for package in group.packages),
                *pin,
            ]
            for group in self.groups
            if group.name in groups
        }

    def select_groups(self, groups: str | list[str] | tuple[str, ...] | None) -> list[str]:
        """The names of the groups that a selection means.

        Args:
            groups: None for the defaults, "all", or names (a list or comma separated).

        Raises:
            ConfigError: a name is not a group of the dataset.
        """
        if groups is None:
            return list(self.download)
        names = [groups] if isinstance(groups, str) else list(groups)
        names = [name.strip() for item in names for name in item.split(",") if name.strip()]
        if names == ["all"]:
            return self.group_names
        unknown = [name for name in names if name not in self.group_names]
        if unknown:
            raise ConfigError(
                f"unknown group(s): {sorted(unknown)}; choose from {self.group_names} or 'all'"
            )
        return names
