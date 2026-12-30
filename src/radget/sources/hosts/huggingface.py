"""Hugging Face dataset repositories at one commit, through the public Hub API.

The tree of a commit comes in pages that a Link header chains. A large file (LFS) is listed with
its sha256 and a small one with its git blob id, so every file can be checked against the Hub's own
record. Files are fetched from the commit's resolve address, which redirects to a signed one that
lasts an hour: only the resolve address is kept. A gated or private repository is refused.
"""

from __future__ import annotations

import re
import urllib.parse
from typing import Any

from radget.errors import AccessRefused, SourceError
from radget.fetching import http
from radget.registry import COMMIT, SHA256, Repository
from radget.sources.hosts import Listing, RemoteFile, checked_path, checked_size

SITE = "https://huggingface.co"
API = f"{SITE}/api/datasets"
PAGE = "1000"  # the most files the Hub lists at once
NEXT = re.compile(r'<([^>]+)>\s*;\s*rel="next"')


def info(name: str, revision: str) -> dict[str, Any]:
    """What the Hub says of a dataset repository: its commit, licence, tags and gate.

    Raises:
        AccessRefused: the Hub does not show the repository to everyone.
        SourceError: the answer does not describe a repository.
    """
    try:
        answer = http.get_json(f"{API}/{name}/revision/{revision}")
    except AccessRefused as e:
        raise AccessRefused(_refusal(name)) from e
    if not isinstance(answer, dict) or not COMMIT.match(str(answer.get("sha", ""))):
        raise SourceError(f"Hugging Face described no dataset repository {name}")
    return answer


def _refusal(name: str) -> str:
    return (
        f"{name} is gated, private or does not exist: radget fetches only what Hugging Face gives "
        f"to everyone. Its owner grants access on {SITE}/datasets/{name}"
    )


def list_files(repository: Repository) -> Listing:
    """Every file of the pinned commit.

    Raises:
        AccessRefused: the repository is gated or private.
        SourceError: the listing is malformed, or a page of it is missing.
    """
    described = info(repository.name, repository.revision)
    if described.get("gated"):
        raise AccessRefused(_refusal(repository.name))
    if described["sha"] != repository.revision:
        raise SourceError(f"Hugging Face answered another commit of {repository.name}")
    address: str | None = f"{API}/{repository.name}/tree/{repository.revision}"
    params: dict[str, str] | None = {"recursive": "true", "limit": PAGE}
    files: list[RemoteFile] = []
    while address:
        page, headers = http.get_json_headers(address, params)
        if not isinstance(page, list):
            raise SourceError(f"Hugging Face did not list the files of {repository.name}")
        files += [_file(repository, entry) for entry in page if entry.get("type") == "file"]
        address, params = _next_page(headers.get("link", "")), None
    card = described.get("cardData") or {}
    return Listing(
        api=API,
        files=files,
        revision=repository.revision,
        details={"licence": card.get("license")},
    )


def _next_page(link: str) -> str | None:
    """The address of the next page that a Link header names, which must be the Hub's own."""
    found = NEXT.search(link)
    if found is None:
        return None
    if not found.group(1).startswith(f"{API}/"):
        raise SourceError("Hugging Face's listing continues at another address")
    return found.group(1)


def _file(repository: Repository, entry: dict[str, Any]) -> RemoteFile:
    """One file of a page: an LFS object by its sha256, any other by its git blob id."""
    where = f"Hugging Face's {repository.name}"
    path = checked_path(entry.get("path"), where)
    lfs = entry.get("lfs")
    sha256 = str(lfs.get("oid", "")) if isinstance(lfs, dict) else ""
    git_sha1 = "" if sha256 else str(entry.get("oid", ""))
    if not (SHA256.match(sha256) or COMMIT.match(git_sha1)):
        raise SourceError(f"{where} lists a file without a checksum")
    return RemoteFile(
        path=path,
        bytes=checked_size(entry.get("size"), where),
        url=file_url(repository, path),
        sha256=sha256,
        git_sha1=git_sha1,
    )


def file_url(repository: Repository, path: str) -> str:
    """The address of a file at the pinned commit."""
    return (
        f"{SITE}/datasets/{repository.name}/resolve/{repository.revision}/"
        f"{urllib.parse.quote(path)}"
    )
