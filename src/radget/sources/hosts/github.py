"""GitHub repositories at one commit: the git tree lists the files, raw addresses serve them.

A tree gives each file's size and git blob id, which is checked after the download. A tree too
large for one answer is read folder by folder. Without an account GitHub answers 60 questions an
hour from one address, so a build asks as few as it can. A file kept in Git LFS is only a pointer
here: the fetcher recognises one and refuses it.
"""

from __future__ import annotations

import re
import urllib.parse
from typing import Any

from radget.errors import AccessRefused, SourceError
from radget.fetching import http
from radget.registry import Repository
from radget.sources.hosts import Listing, RemoteFile, checked_path, checked_size

API = "https://api.github.com/repos"
RAW = "https://raw.githubusercontent.com"
SHA1 = re.compile(r"^[0-9a-f]{40}$")
FILE_MODES = ("100644", "100755")  # ordinary files; 120000 is a link, 160000 a submodule


def _ask(address: str, params: dict[str, str] | None = None) -> dict[str, Any]:
    """One answer of the API. GitHub says 403 for "too many questions" as well as for "no"."""
    try:
        answer = http.get_json(address, params)
    except AccessRefused as e:
        raise SourceError(
            f"{e}: GitHub answers 60 questions an hour without an account, so try again within "
            "the hour; if it still refuses, the repository is not public"
        ) from e
    if not isinstance(answer, dict):
        raise SourceError(f"{address}: GitHub gave an unexpected answer")
    return answer


def list_files(repository: Repository) -> Listing:
    """Every file of the pinned commit.

    Raises:
        SourceError: the listing is malformed or incomplete.
    """
    files: list[RemoteFile] = []
    not_files = 0
    for path, entry in _entries(repository.name, repository.revision):
        if entry.get("type") == "blob" and entry.get("mode") in FILE_MODES:
            files.append(_file(repository, path, entry))
        elif entry.get("type") != "tree":
            not_files += 1
    return Listing(api=API, files=files, not_files=not_files, revision=repository.revision)


def _entries(name: str, tree: str) -> list[tuple[str, dict[str, Any]]]:
    """(path, entry) of everything in a tree, read whole or, when GitHub cuts it, by folder."""
    whole = _tree(name, tree, recursive=True)
    if not whole.get("truncated"):
        return [(str(entry.get("path", "")), entry) for entry in whole["tree"]]
    level = _tree(name, tree, recursive=False)
    if level.get("truncated"):
        raise SourceError(f"GitHub cannot list a folder of {name} in full")
    found = []
    for entry in level["tree"]:
        path = str(entry.get("path", ""))
        found.append((path, entry))
        if entry.get("type") == "tree":
            inner = _entries(name, str(entry.get("sha", "")))
            found += [(f"{path}/{below}", child) for below, child in inner]
    return found


def _tree(name: str, tree: str, *, recursive: bool) -> dict[str, Any]:
    answer = _ask(f"{API}/{name}/git/trees/{tree}", {"recursive": "1"} if recursive else None)
    if not isinstance(answer.get("tree"), list):
        raise SourceError(f"GitHub did not list the files of {name}")
    return answer


def _file(repository: Repository, path: str, entry: dict[str, Any]) -> RemoteFile:
    where = f"GitHub's {repository.name}"
    if not SHA1.match(str(entry.get("sha", ""))):
        raise SourceError(f"{where} lists a file without its blob id")
    path = checked_path(path, where)
    return RemoteFile(
        path=path,
        bytes=checked_size(entry.get("size"), where),
        url=f"{RAW}/{repository.name}/{repository.revision}/{urllib.parse.quote(path)}",
        git_sha1=str(entry["sha"]),
    )
