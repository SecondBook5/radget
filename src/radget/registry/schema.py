"""What a registry file may hold: source names, layouts, value patterns and table keys."""

from __future__ import annotations

import re

# hosted: files of outside repositories (HOSTS), each pinned. It is also a companion source.
# authorized: files the user gets from their owner and `radget import`s as a folder.
IMAGE_SOURCES = (
    "idc",
    "tcia",
    "synapse",
    "direct",
    "zenodo",
    "midrc",
    "tcia_aspera",
    "hosted",
    "authorized",
)
# Sources defined by a selection file, fetched with their module, never registered.
ADHOC_ONLY = ("midrc",)
# manual: files the owner fetches and `radget import`s.
# tcia_files: the plain files of a TCIA page.
# tcia_aspera: the files in a TCIA page's IBM Aspera packages. It is also an image source, for a
# dataset that TCIA holds this way.
COMPANION_SOURCES = ("geo", "gdc", "pdc", "manual", "tcia_files", "tcia_aspera", "hosted")
# What a [datasets.<id>.repositories] entry of each host must hold, and what it may.
HOSTS: dict[str, tuple[frozenset[str], frozenset[str]]] = {
    "huggingface": (frozenset({"name", "revision"}), frozenset()),
    "github": (frozenset({"name", "revision"}), frozenset()),
    "s3": (frozenset({"name", "region", "revision"}), frozenset({"prefix"})),
    "zenodo": (frozenset({"name"}), frozenset()),
    "https": (frozenset({"files"}), frozenset()),
}
LAYOUTS = ("standard", "cohort_store", "cohort_store_files", "legacy_nlst")
# IDC analysis results are filed as made by people or by software.
ANALYSIS_GROUPS = ("expert", "ai")
SLIDES = "SM"  # slide microscopy: kept in a group of its own so it can be switched on or off

ID = re.compile(r"^[a-z0-9][a-z0-9_]*$")  # dataset, group and analysis result ids
ACCESSION = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")  # companion accessions name folders
SOURCE_ACCESSION = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 ._-]*$")  # TCIA collection names have spaces
MODALITY = re.compile(r"^[A-Z][A-Z0-9]*$")
ZENODO_RECORD = re.compile(r"^[0-9]+$")  # the record id of one version
TCIA_SLUG = re.compile(r"^[a-z0-9][a-z0-9-]*$")  # the slug of a TCIA collection or result page
RELEASE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
SHA256 = re.compile(r"^[0-9a-f]{64}$")
MD5 = re.compile(r"^[0-9a-f]{32}$")
COMMIT = re.compile(r"^[0-9a-f]{40}$")  # a branch or tag can move, so only a full commit pins
OWNER_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*/[A-Za-z0-9][A-Za-z0-9._-]*$")
BUCKET = re.compile(r"^[a-z0-9][a-z0-9.-]{1,61}[a-z0-9]$")
REGION = re.compile(r"^[a-z]{2}(-[a-z]+)+-[0-9]$")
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
    "repositories",
    "obtain",
    "clinical",
    "subjects",
    "facts",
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
    "downloads",
    "clinical",
}
MANUAL_KEYS = {"origin", "file_name", "sha256", "bytes"}  # only manual companions take these
# Companions whose terms a user may have to confirm.
CONFIRMING = ("manual", "tcia_files", "tcia_aspera", "hosted")
LEGACY_KEYS = ("data_root", "manifest_root", "logs")

SITE_ENV = "RADGET_SITE"  # names the site file
SITE_DATASET_KEYS = {"layout", "legacy"}  # all a site file may set for a dataset: where it lies
