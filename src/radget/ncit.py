"""The NCI Thesaurus FLAT file: where a release is, how to fetch it, and how to read it.

Checked 2026-12-08 (release 26.11e) against https://evs.nci.nih.gov/ftp1/NCI_Thesaurus/ReadMe.txt and the EVS
downloads page, https://evs.nci.nih.gov/thesaurus-downloads, which builds its links from the same folder:

- The current release: <BASE>/Thesaurus_<version>.FLAT.zip, with <BASE>/ReadMe.txt, whose first line is the
  version ("26.11e"). The folder also keeps the two releases before it.
- Archived releases: <BASE>/archive/<version>_Release/Thesaurus_<version>.FLAT.zip for this year's (the current
  one included), and <BASE>/archive/<year>/<version>_Release/Thesaurus_<version>.FLAT.zip for earlier years'
  (archive/2025/25.12e_Release/). Versions are YY.MM and a letter: 26.11e, 25.12e.
- The server answers a path it does not hold with its downloads page (HTTP 200, text/html), not 404, so what
  arrives is taken only if it is a ZIP archive holding Thesaurus.txt; otherwise the next place is tried.
- Thesaurus.txt (92,646,156 bytes in 26.11e, UTF-8, all but 912 bytes ASCII): one concept per line, no header,
  nine tab-separated fields: code, concept IRI, parents, synonyms, definition, display name, concept status,
  semantic type, concept in subset. A field holding several entries separates them with "|". The first synonym
  is the concept's preferred name; the display name, status and subsets may be empty; there is always a semantic
  type. Parents are the stated is-a parents; part-of relations are not in this file.
- Licence: Creative Commons Attribution 4.0 (<BASE>/ThesaurusTermsofUse.htm).
"""

from __future__ import annotations

import io
import re
import zipfile
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from radget import http
from radget.errors import RadgetError, SourceError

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

    name is its display name, else its preferred name; synonyms list its names with the preferred name first, each
    once; parents are the codes of its is-a parents.
    """

    code: str
    name: str
    synonyms: tuple[str, ...]
    parents: tuple[str, ...]
    semantic_types: tuple[str, ...]


def _entries(field: str) -> tuple[str, ...]:
    """The entries of a field, in order, each once."""
    return tuple(dict.fromkeys(e for e in field.split("|") if e))


def parse(lines: Iterable[str]) -> dict[str, Concept]:
    """The concepts of the FLAT file's lines, by code; retired and obsolete concepts are left out.

    Raises:
        RadgetError: a line does not have the file's nine fields.
    """
    out = {}
    for n, line in enumerate(lines, 1):
        line = line.rstrip("\r\n")
        if not line:
            continue
        fields = line.split("\t")
        if len(fields) != FIELDS:
            raise RadgetError(f"NCI Thesaurus line {n}: expected {FIELDS} tab-separated fields, found {len(fields)}")
        code, _, parents, synonyms, _, display, status, types, _ = fields
        if any(s in LEFT_OUT for s in status.split("|")):
            continue
        names = _entries(synonyms)
        out[code] = Concept(code, display or (names[0] if names else code), names, _entries(parents), _entries(types))
    return out


def read(path: Path) -> dict[str, Concept]:
    """The concepts of a FLAT release as fetch downloads it (the zip), read without unpacking it to disk."""
    try:
        with zipfile.ZipFile(path) as z:
            if MEMBER not in z.namelist():
                raise RadgetError(f"{path.name} holds no {MEMBER}: it is not an NCI Thesaurus FLAT release")
            with z.open(MEMBER) as raw:
                return parse(io.TextIOWrapper(raw, encoding="utf-8"))
    except (OSError, zipfile.BadZipFile, UnicodeDecodeError) as e:
        raise RadgetError(f"cannot read the NCI Thesaurus file {path.name}: {e}") from None


def descendants(concepts: dict[str, Concept], roots: Iterable[str]) -> set[str]:
    """The codes of the roots and of every concept below them by is-a."""
    children: dict[str, list[str]] = {}
    for c in concepts.values():
        for p in c.parents:
            children.setdefault(p, []).append(c.code)
    found: set[str] = set()
    todo = list(roots)
    while todo:
        code = todo.pop()
        if code not in found:
            found.add(code)
            todo += children.get(code, [])
    return found


def urls(version: str) -> list[str]:
    """Where a release's FLAT file may be, in the order they are tried (see the module docstring)."""
    name = f"Thesaurus_{version}.FLAT.zip"
    return [
        f"{BASE}/{name}",
        f"{BASE}/archive/{version}_Release/{name}",
        f"{BASE}/archive/20{version[:2]}/{version}_Release/{name}",
    ]


def latest(dest: Path) -> str:
    """The current release's version, from the first line of its ReadMe.txt (downloaded into dest, then removed)."""
    path = dest / "ReadMe.txt"
    try:
        http.download(f"{BASE}/ReadMe.txt", path, hosts=HOSTS)
        first = path.read_text(encoding="utf-8", errors="replace").partition("\n")[0].strip()
    finally:
        path.unlink(missing_ok=True)
    if not VERSION.fullmatch(first):
        raise RadgetError(f"the NCI Thesaurus's ReadMe.txt does not start with a version: {first[:40]!r}")
    return first


def _flat(path: Path) -> bool:
    """Whether a file is a ZIP archive holding the FLAT file."""
    try:
        with zipfile.ZipFile(path) as z:
            return MEMBER in z.namelist()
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
        raise RadgetError(f"{version!r} is not an NCI Thesaurus version (such as 26.11e) or 'latest'")
    path = dest / f"Thesaurus_{version}.FLAT.zip"
    for url in urls(version):
        try:
            got = http.download(url, path, hosts=HOSTS)
        except SourceError as e:
            if e.code != 404:  # HostNotAllowed and other failures stop here
                raise
            continue
        if _flat(path):
            return {"version": version, "file": path.name, "url": url, "sha256": got.sha256, "bytes": got.bytes}
    path.unlink(missing_ok=True)
    raise RadgetError(f"there is no NCI Thesaurus release {version} at {BASE} (current or archive)")
