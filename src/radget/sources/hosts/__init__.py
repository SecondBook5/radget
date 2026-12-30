"""The outside repositories a hosted dataset takes files from, one module per host.

Each module has list_files(repository), which lists every file of the pinned state of a repository
with its size and the checksum the host publishes. None needs an account: a repository that asks
for one is refused with the reason. An address in a listing is the pinned one, never the signed
address a host redirects to.
"""

from __future__ import annotations

import importlib
from dataclasses import dataclass, field
from typing import Any

from radget.errors import ConfigError, SourceError
from radget.registry import HOSTS, Repository


@dataclass(frozen=True)
class RemoteFile:
    """One file of a repository, with whichever checksum its host publishes.

    etag is only a version mark. An S3 ETag is not a checksum of the content in general (an upload
    in parts or an encrypted object has another), so it is never compared with one.
    """

    path: str
    bytes: int
    url: str
    md5: str = ""
    sha256: str = ""
    git_sha1: str = ""
    etag: str = ""


@dataclass(frozen=True)
class Listing:
    """Everything a host lists for one pinned repository."""

    api: str  # the address the listing came from
    files: list[RemoteFile]
    not_files: int = 0  # links and submodules, which are counted and never fetched
    revision: str = ""  # the state that was listed
    details: dict[str, Any] = field(default_factory=dict)


def list_files(repository: Repository) -> Listing:
    """The files of a pinned repository.

    Raises:
        AccessRefused: the host does not give it to everyone.
        SourceError: the host's answer is not a listing, or not of the pinned state.
    """
    if repository.host not in HOSTS:
        raise ConfigError(f"unknown host {repository.host!r}; choose from {tuple(HOSTS)}")
    module = importlib.import_module(f"radget.sources.hosts.{repository.host}")
    listing: Listing = module.list_files(repository)
    return listing


def checked_path(path: object, where: str) -> str:
    """A path from a listing, once shown to be a relative path that stays in its folder.

    Raises:
        SourceError: it is absolute, leads out of the repository or holds control characters.
    """
    text = path if isinstance(path, str) else ""
    parts = text.split("/")
    if not text.isprintable() or "\\" in text or any(part in ("", ".", "..") for part in parts):
        raise SourceError(f"{where} lists a file under a path that is not a plain relative one")
    return text


def checked_size(size: object, where: str) -> int:
    """A size from a listing.

    Raises:
        SourceError: it is not a whole number of bytes.
    """
    if not isinstance(size, int) or isinstance(size, bool) or size < 0:
        raise SourceError(f"{where} lists a file without its size")
    return size
