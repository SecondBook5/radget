"""Files at stable https addresses, each pinned in the registry by its size and a checksum.

For a repository without a listing radget can read, such as Science Data Bank. Nothing is asked
when a manifest is built, as the registry already holds what a listing would say.
"""

from __future__ import annotations

from radget.registry import Repository
from radget.sources.hosts import Listing, RemoteFile


def list_files(repository: Repository) -> Listing:
    """The pinned files."""
    return Listing(
        api="none: the registry pins each file",
        files=[
            RemoteFile(
                path=file.name, bytes=file.bytes, url=file.url, md5=file.md5, sha256=file.sha256
            )
            for file in repository.files
        ],
    )
