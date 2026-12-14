"""Zenodo: the files of one published version of a record, through the Zenodo REST API.

- Each version has its own record id, so the record id is the release. A newer version
  needs a change to the registry, made on purpose. A build is one request,
  GET /api/records/<record id>.
- Files go to groups by name, and the first group that matches wins. A file is stored
  under a uuid5 of its download link and checked against Zenodo's size and MD5.
- Only open records are fetched. A restricted or embargoed record is refused.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from fnmatch import fnmatchcase
from pathlib import Path
from typing import Any

from radget.cohort import manifests
from radget.cohort.layout import object_relpath
from radget.errors import AccessRefused, ConfigError, RadgetError, SourceError
from radget.fetching import http
from radget.registry import ZENODO_RECORD, Dataset, Group
from radget.sources.common import (
    FileFetcher,
    capped_shards,
    manifest_row,
    safe_ext,
    summary,
    url_object_id,
)

API = "https://zenodo.org/api/records"
COLUMNS = [*manifests.COLUMNS, "file_name"]
PUBLIC_NAMES = True  # published file names: a record's page lists them
MD5 = re.compile(r"^[0-9a-f]{32}$")
LIMITS = (("nc", "non-commercial use only"), ("nd", "no derivatives"))


# ----------------------------------------------------------------------
# The record
# ----------------------------------------------------------------------


def record(record_id: str) -> dict[str, Any]:
    """One record version, with its metadata and files.

    Raises:
        ConfigError: record_id is not a Zenodo record id.
        SourceError: Zenodo answered with something that is not a record.
    """
    if not ZENODO_RECORD.match(str(record_id)):
        raise ConfigError(
            f"not a Zenodo record id: {record_id!r} (the digits after zenodo.org/records/)"
        )
    answer = http.get_json(f"{API}/{record_id}")
    if (
        not isinstance(answer, dict)
        or not isinstance(answer.get("metadata"), dict)
        or "id" not in answer
    ):
        raise SourceError(f"Zenodo returned no record for {record_id}")
    return answer


def record_id(rec: dict[str, Any]) -> str:
    """The record id Zenodo answered with. A concept record id gives its latest one."""
    return str(rec["id"])


def licence_id(rec: dict[str, Any]) -> str:
    """The record's licence id, such as cc-by-4.0, or "" when it states none."""
    stated = rec["metadata"].get("license")
    return str(stated.get("id", "") if isinstance(stated, dict) else stated or "")


def is_open(rec: dict[str, Any]) -> bool:
    """True when the record's files are open to anyone."""
    return bool(rec["metadata"].get("access_right") == "open")


def is_latest(rec: dict[str, Any]) -> bool | None:
    """Whether this is the latest version of the record, None when Zenodo does not say."""
    versions = (rec["metadata"].get("relations") or {}).get("version") or [{}]
    last = versions[0].get("is_last")
    return None if last is None else bool(last)


def terms(rec: dict[str, Any]) -> str:
    """The terms a user has to confirm before a download, or "" when there are none.

    A non-commercial or no-derivatives licence needs a confirmation. So does no licence.
    """
    licence = licence_id(rec)
    if not licence:
        return f"Zenodo record {record_id(rec)} states no licence"
    limits = [text for part, text in LIMITS if part in licence.lower().split("-")]
    return f"licence {licence}: {', '.join(limits)}" if limits else ""


def refusal(rec: dict[str, Any]) -> str:
    """Why a record that is not open is not fetched, and what to do."""
    meta = rec["metadata"]
    return (
        f"Zenodo record {record_id(rec)} is {meta.get('access_right', 'not open')}: "
        "its files are not open, and radget fetches open files only. "
        f"Access is by request to its owner on https://zenodo.org/records/{record_id(rec)}"
    )


def citation(rec: dict[str, Any]) -> str:
    """A citation made from the record: creators, title, version, year and DOI."""
    meta = rec["metadata"]
    names = "; ".join(str(creator.get("name", "")) for creator in meta.get("creators", []))
    version = f" (version {meta['version']})" if meta.get("version") else ""
    year = str(meta.get("publication_date", ""))[:4]
    return (
        f"{names}. {meta.get('title', '')}{version} [Data set]. Zenodo. {year}. "
        f"https://doi.org/{rec.get('doi', '')}"
    )


def files(rec: dict[str, Any]) -> list[dict[str, Any]]:
    """name, bytes, md5 and url of every file of a record.

    Raises:
        SourceError: a file comes without an MD5 checksum or an https download link.
    """
    found = []
    for entry in rec.get("files") or []:
        algorithm, _, digest = str(entry.get("checksum", "")).partition(":")
        url = str((entry.get("links") or {}).get("self", ""))
        if algorithm != "md5" or not MD5.match(digest) or not url.startswith("https://"):
            raise SourceError(
                f"Zenodo record {record_id(rec)} lists a file "
                "without an MD5 checksum or download link"
            )
        found.append(
            {"name": str(entry["key"]), "bytes": int(entry["size"]), "md5": digest, "url": url}
        )
    return found


# ----------------------------------------------------------------------
# Manifest
# ----------------------------------------------------------------------


def pinned_release(ds: Dataset) -> str | None:
    """The record id of the version the registry pins."""
    return ds.accession


def build_manifest(
    ds: Dataset,
    out: Path,
    *,
    groups: list[str],
    shards: int,
    release: str,
    force: bool = False,
    rec: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Write the manifest of a record's files, with Zenodo's sizes and MD5s.

    The files go to the groups by name, and summary.json records the groups' patterns
    (selection). rec is the record, when the caller has just fetched it. See radget.sources
    for the other arguments.

    Raises:
        ConfigError: another record answered, or its terms need a confirmation the entry
            lacks.
        AccessRefused: the record is not open.
        RadgetError: its licence differs from the registry's, or a file fits no group. The
            file is named, because Zenodo file names are public.
    """
    rec = rec if rec is not None else record(ds.accession)
    request = _Request(ds=ds, record=rec, groups=groups, release=release)
    _check_record(request)
    rows = _file_rows(request)
    info = _record_summary(request)
    return manifests.build(
        out, rows, shards=capped_shards(shards, rows), summary=info, columns=COLUMNS, force=force
    )


@dataclass(frozen=True)
class _Request:
    """What one manifest is asked to list: some groups of a record version, for a dataset."""

    ds: Dataset
    record: dict[str, Any]  # as Zenodo answered it
    groups: list[str]
    release: str


def _check_record(request: _Request) -> None:
    """Raise unless the record is the pinned one, open, and under the entry's terms."""
    ds, answered, release = request.ds, request.record, request.release
    answered_id = record_id(answered)
    if answered_id != ds.accession:
        raise ConfigError(
            f"Zenodo answered record {answered_id} for {ds.accession} (a concept record id "
            f"resolves to the latest version): pin one version, accession = '{answered_id}'"
        )
    if release != answered_id:
        raise ConfigError(
            f"a Zenodo manifest's release is its record id ({answered_id}), not {release!r}"
        )
    if not is_open(answered):
        raise AccessRefused(refusal(answered))
    licence = licence_id(answered)
    if licence and licence.lower() not in ds.licence.lower():
        raise RadgetError(
            f"Zenodo record {answered_id} is under {licence}, but [datasets.{ds.dataset_id}] "
            f"licence says {ds.licence!r}; review the entry before fetching"
        )
    to_confirm = terms(answered)
    if to_confirm and not ds.confirm:
        raise ConfigError(
            f"Zenodo record {answered_id}: {to_confirm}, but [datasets.{ds.dataset_id}] has no "
            "confirm; add the terms to confirm, so a download asks for them"
        )


def _file_rows(request: _Request) -> list[dict[str, Any]]:
    """One row per file of the groups asked for. Every file must fit some group."""
    ds, answered = request.ds, request.record
    rows: list[dict[str, Any]] = []
    unfit = []
    for entry in files(answered):
        group = _group_of_file(ds, entry["name"])
        if group is None:
            unfit.append(entry["name"])
        elif group.name in request.groups:
            row = _file_row(entry, group=group.name, licence=ds.licence, release=request.release)
            rows.append(row)
    if unfit:
        raise RadgetError(
            f"files of Zenodo record {record_id(answered)} fit no group of "
            f"[datasets.{ds.dataset_id}]: {sorted(unfit)}; add them to a group"
        )
    return rows


def _group_of_file(ds: Dataset, name: str) -> Group | None:
    """The first group of the dataset whose patterns match the file name, or None."""
    for group in ds.groups:
        if any(fnmatchcase(name, pattern) for pattern in group.files):
            return group
    return None


def _file_row(entry: dict[str, Any], *, group: str, licence: str, release: str) -> dict[str, Any]:
    """The manifest row of one entry of files()."""
    file_id = url_object_id(entry["url"])
    return manifest_row(
        object_id=file_id,
        relpath=object_relpath(group, file_id),
        stored_name=file_id + safe_ext(entry["name"]),
        group=group,
        size=entry["bytes"],
        md5=entry["md5"],
        url=entry["url"],
        version=release,
        licence=licence,
        file_name=entry["name"],
    )


def _record_summary(request: _Request) -> dict[str, Any]:
    """The descriptive part of summary.json: which record version this is."""
    answered = request.record
    meta = answered["metadata"]
    return summary(
        ds_id=request.ds.dataset_id,
        source="zenodo",
        accessions=[record_id(answered)],
        release=request.release,
        api=API,
        doi=answered.get("doi"),
        concept_doi=answered.get("conceptdoi"),
        concept_record=str(answered.get("conceptrecid", "")) or None,
        zenodo_version=meta.get("version") or None,
        latest_version=is_latest(answered),
        publication_date=meta.get("publication_date"),
        record_licence=licence_id(answered) or None,
        groups=request.groups,
        selection=request.ds.selection(request.groups),
    )


# ----------------------------------------------------------------------
# Fetcher and listing
# ----------------------------------------------------------------------


def fetcher(release: str, opts: Any) -> FileFetcher:
    """The downloader of Zenodo files, checked against Zenodo's size and MD5.

    Zenodo serves byte ranges, so a file cut off mid-transfer is resumed.
    """
    return FileFetcher(release, resumable=True)


def listing(accession: str) -> list[dict[str, Any]]:
    """A record version: its metadata, terms and files with their sizes."""
    answered = record(accession)
    meta = answered["metadata"]
    version_fields = {
        "record": record_id(answered),
        "title": meta.get("title"),
        "version": meta.get("version"),
        "latest_version": is_latest(answered),
        "doi": answered.get("doi"),
        "concept_doi": answered.get("conceptdoi"),
        "licence": licence_id(answered) or None,
        "access": meta.get("access_right"),
        "terms_to_confirm": terms(answered) or None,
    }
    found = files(answered)
    if not found:
        return [{**version_fields, "file": None, "bytes": None, "md5": None}]
    return [
        {**version_fields, "file": entry["name"], "bytes": entry["bytes"], "md5": entry["md5"]}
        for entry in found
    ]
