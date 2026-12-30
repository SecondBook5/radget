"""The files of one version of a Zenodo record, for a dataset that also takes files from elsewhere.

A dataset that lies wholly in one record uses the zenodo source itself.
"""

from __future__ import annotations

from radget.errors import AccessRefused, SourceError
from radget.registry import Repository
from radget.sources import zenodo
from radget.sources.hosts import Listing, RemoteFile, checked_path


def list_files(repository: Repository) -> Listing:
    """Every file of the pinned record version, with Zenodo's MD5.

    Raises:
        AccessRefused: the record is not open.
        SourceError: another record answered.
    """
    record = zenodo.record(repository.name)
    if zenodo.record_id(record) != repository.name:
        raise SourceError(
            f"Zenodo answered record {zenodo.record_id(record)} for {repository.name}: pin the "
            "record id of one version"
        )
    if not zenodo.is_open(record):
        raise AccessRefused(zenodo.refusal(record))
    where = f"Zenodo record {repository.name}"
    return Listing(
        api=zenodo.API,
        files=[
            RemoteFile(
                path=checked_path(entry["name"], where),
                bytes=entry["bytes"],
                url=entry["url"],
                md5=entry["md5"],
            )
            for entry in zenodo.files(record)
        ],
        revision=repository.name,
        details={
            "licence": zenodo.licence_id(record) or None,
            "latest_version": zenodo.is_latest(record),
        },
    )
