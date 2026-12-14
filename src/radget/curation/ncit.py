"""The NCI Thesaurus FLAT file: where a release is, how to fetch it, and how to read it.

This describes release 26.11e, following https://evs.nci.nih.gov/ftp1/NCI_Thesaurus/ReadMe.txt
and the downloads page https://evs.nci.nih.gov/thesaurus-downloads (licence: Creative Commons
Attribution 4.0, <BASE>/ThesaurusTermsofUse.htm):

- The current release is <BASE>/Thesaurus_<version>.FLAT.zip. The first line of <BASE>/ReadMe.txt
  is its version: YY.MM and a letter.
- Archived releases are under <BASE>/archive/<version>_Release/ (this year's) and
  <BASE>/archive/<year>/<version>_Release/ (earlier years').
- A path the server does not hold gets its downloads page (HTTP 200), not 404. So a file is taken
  only if it is a ZIP archive holding Thesaurus.txt.
- Thesaurus.txt is UTF-8, one concept per line, no header, with nine tab-separated fields: code,
  IRI, parents, synonyms, definition, display name, status, semantic type, subsets.
- "|" separates the entries of a field. The first synonym is the preferred name. Display name,
  status and subsets may be empty. Parents are is-a parents only.
"""

from __future__ import annotations

import io
import re
import zipfile
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from radget.errors import RadgetError, SourceError
from radget.fetching import http

HOSTS = ("evs.nci.nih.gov",)
BASE = "https://evs.nci.nih.gov/ftp1/NCI_Thesaurus"
MEMBER = "Thesaurus.txt"
VERSION = re.compile(r"\d{2}\.\d{2}[a-z]")
FIELDS = 9
# concept status values whose concepts are left out: no longer, or not yet, part of the terminology
LEFT_OUT = ("Retired_Concept", "Obsolete_Concept")


@dataclass(frozen=True)
class Concept:
    """One concept of the NCI Thesaurus.

    name is its display name, or its preferred name if it has none. synonyms holds its names, each
    once, the preferred name first. parents are the codes of its is-a parents.
    """

    code: str
    name: str
    synonyms: tuple[str, ...]
    parents: tuple[str, ...]
    semantic_types: tuple[str, ...]


def _entries(field: str) -> tuple[str, ...]:
    """The entries of a "|"-separated field, in order, each once."""
    return tuple(dict.fromkeys(entry for entry in field.split("|") if entry))


def parse(lines: Iterable[str]) -> dict[str, Concept]:
    """The concepts of the FLAT file's lines, by code; retired and obsolete concepts are left out.

    Raises:
        RadgetError: a line does not have the file's nine fields.
    """
    concepts = {}
    for number, line in enumerate(lines, 1):
        line = line.rstrip("\r\n")
        if not line:
            continue
        fields = line.split("\t")
        if len(fields) != FIELDS:
            raise RadgetError(
                f"NCI Thesaurus line {number}: expected {FIELDS} tab-separated fields, found "
                f"{len(fields)}"
            )
        code, _, parents, synonyms, _, display, status, types, _ = fields
        if any(value in LEFT_OUT for value in status.split("|")):
            continue
        names = _entries(synonyms)
        concepts[code] = Concept(
            code=code,
            name=display or (names[0] if names else code),
            synonyms=names,
            parents=_entries(parents),
            semantic_types=_entries(types),
        )
    return concepts


def read(path: Path) -> dict[str, Concept]:
    """The concepts of a FLAT release as fetch downloads it (a zip), read without unpacking."""
    try:
        with zipfile.ZipFile(path) as archive:
            if MEMBER not in archive.namelist():
                raise RadgetError(
                    f"{path.name} holds no {MEMBER}: it is not an NCI Thesaurus FLAT release"
                )
            with archive.open(MEMBER) as raw:
                return parse(io.TextIOWrapper(raw, encoding="utf-8"))
    except (OSError, zipfile.BadZipFile, UnicodeDecodeError) as e:
        raise RadgetError(f"cannot read the NCI Thesaurus file {path.name}: {e}") from None


def descendants(concepts: dict[str, Concept], roots: Iterable[str]) -> set[str]:
    """The codes of the roots and of every concept below them by is-a."""
    children: dict[str, list[str]] = {}
    for concept in concepts.values():
        for parent in concept.parents:
            children.setdefault(parent, []).append(concept.code)
    found: set[str] = set()
    todo = list(roots)
    while todo:
        code = todo.pop()
        if code not in found:
            found.add(code)
            todo += children.get(code, [])
    return found


def urls(version: str) -> list[str]:
    """Where a release's FLAT file may be, in the order to try (see the module docstring)."""
    name = f"Thesaurus_{version}.FLAT.zip"
    return [
        f"{BASE}/{name}",
        f"{BASE}/archive/{version}_Release/{name}",
        f"{BASE}/archive/20{version[:2]}/{version}_Release/{name}",
    ]


def latest(dest: Path) -> str:
    """The current release's version, from the first line of its ReadMe.txt."""
    path = dest / "ReadMe.txt"
    try:
        http.download(f"{BASE}/ReadMe.txt", path, hosts=HOSTS)
        first = path.read_text(encoding="utf-8", errors="replace").partition("\n")[0].strip()
    finally:
        path.unlink(missing_ok=True)
    if not VERSION.fullmatch(first):
        raise RadgetError(
            f"the NCI Thesaurus's ReadMe.txt does not start with a version: {first[:40]!r}"
        )
    return first


def _flat(path: Path) -> bool:
    """Whether a file is a ZIP archive holding the FLAT file."""
    try:
        with zipfile.ZipFile(path) as archive:
            return MEMBER in archive.namelist()
    except (OSError, zipfile.BadZipFile):
        return False


def fetch(version: str, dest: Path) -> dict[str, Any]:
    """Download a release's FLAT file (a version such as 26.11e, or "latest") into the folder dest.

    Returns:
        {"version", "file", "url", "sha256", "bytes"}: the file is dest/<file>.

    Raises:
        HostNotAllowed: a URL, or a redirect, leads to a host other than HOSTS.
        RadgetError: not a version, no such release, or the download failed.
    """
    dest.mkdir(parents=True, exist_ok=True)
    if version == "latest":
        version = latest(dest)
    if not VERSION.fullmatch(version):
        raise RadgetError(
            f"{version!r} is not an NCI Thesaurus version (such as 26.11e) or 'latest'"
        )
    path = dest / f"Thesaurus_{version}.FLAT.zip"
    for url in urls(version):
        try:
            downloaded = http.download(url, path, hosts=HOSTS)
        except SourceError as e:
            if e.code != 404:  # HostNotAllowed and other failures stop here
                raise
            continue
        if _flat(path):
            return {
                "version": version,
                "file": path.name,
                "url": url,
                "sha256": downloaded.sha256,
                "bytes": downloaded.bytes,
            }
    path.unlink(missing_ok=True)
    raise RadgetError(f"there is no NCI Thesaurus release {version} at {BASE} (current or archive)")
