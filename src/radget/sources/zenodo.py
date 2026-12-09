"""Zenodo: the files of one published version of a Zenodo record, through the Zenodo REST API.

Endpoint: GET https://zenodo.org/api/records/<record id> ("Records", "Retrieve" in developers.zenodo.org).
It answers with the record's metadata (title, version, licence, access right, creators, DOIs, and whether
this is the latest version) and its files, each with its name, size, MD5 checksum ("md5:<hex>") and a
download link. Every version of a Zenodo record has a record id of its own, so the record id is the
release: a manifest names exactly one version, and a newer version needs a registry change, made on
purpose. A manifest build is one API request (Zenodo allows guests 60 a minute).

Files are filed into the registry entry's groups by name (exact names or glob patterns; the first group
that matches wins) and stored as <object id><suffix> in images/<group>/<uu>/<object id>/, where the
object id is uuid5(NAMESPACE_URL, download link). The original name stays in the private manifest. Each
download is checked against Zenodo's size and MD5, and a transfer cut off midway resumes where it stopped.
Only open records are fetched: a restricted or embargoed record is refused, never fetched.
"""

from __future__ import annotations

import re
import uuid
from fnmatch import fnmatchcase
from pathlib import Path
from typing import Any

from radget import http, manifests
from radget.errors import AccessRefused, ConfigError, RadgetError, SourceError
from radget.layout import object_relpath
from radget.registry import ZENODO_RECORD, Dataset
from radget.sources.common import FileFetcher, safe_ext, summary

API = "https://zenodo.org/api/records"
COLUMNS = [*manifests.COLUMNS, "file_name"]
PUBLIC_NAMES = True  # published file names: a record's page lists them
MD5 = re.compile(r"^[0-9a-f]{32}$")
LIMITS = (("nc", "non-commercial use only"), ("nd", "no derivatives"))


def record(record_id: str) -> dict[str, Any]:
    """One record version: metadata and files (GET /api/records/<id>).

    Raises:
        ConfigError: record_id is not a Zenodo record id.
        SourceError: Zenodo answered with something that is not a record.
    """
    if not ZENODO_RECORD.match(str(record_id)):
        raise ConfigError(f"not a Zenodo record id: {record_id!r} (the digits after zenodo.org/records/)")
    answer = http.get_json(f"{API}/{record_id}")
    if not isinstance(answer, dict) or not isinstance(answer.get("metadata"), dict) or "id" not in answer:
        raise SourceError(f"Zenodo returned no record for {record_id}")
    return answer


def record_id(rec: dict[str, Any]) -> str:
    """The record id Zenodo answered with (a concept record id resolves to its latest version)."""
    return str(rec["id"])


def licence_id(rec: dict[str, Any]) -> str:
    """The record's licence id (such as cc-by-4.0), or "" when the record states none."""
    lic = rec["metadata"].get("license")
    return str(lic.get("id", "") if isinstance(lic, dict) else lic or "")


def is_open(rec: dict[str, Any]) -> bool:
    """True when the record's files are open to anyone."""
    return bool(rec["metadata"].get("access_right") == "open")


def is_latest(rec: dict[str, Any]) -> bool | None:
    """Whether this is the latest version of the record (None when Zenodo does not say)."""
    versions = (rec["metadata"].get("relations") or {}).get("version") or [{}]
    last = versions[0].get("is_last")
    return None if last is None else bool(last)


def terms(rec: dict[str, Any]) -> str:
    """The record's terms that need an explicit confirmation before a download, or "" for none.

    Non-commercial or no-derivatives licences, and records that state no licence, need one.
    """
    lic = licence_id(rec)
    if not lic:
        return f"Zenodo record {record_id(rec)} states no licence"
    limits = [text for part, text in LIMITS if part in lic.lower().split("-")]
    return f"licence {lic}: {', '.join(limits)}" if limits else ""


def refusal(rec: dict[str, Any]) -> str:
    """Why a record that is not open is not fetched, and what to do."""
    m = rec["metadata"]
    return (
        f"Zenodo record {record_id(rec)} is {m.get('access_right', 'not open')}: its files are not open, and radget "
        f"fetches open files only. Access is by request to its owner on https://zenodo.org/records/{record_id(rec)}"
    )


def citation(rec: dict[str, Any]) -> str:
    """A citation built from the record: creators as Zenodo lists them, title, version, year, DOI."""
    m = rec["metadata"]
    names = "; ".join(str(c.get("name", "")) for c in m.get("creators", []))
    version = f" (version {m['version']})" if m.get("version") else ""
    year = str(m.get("publication_date", ""))[:4]
    return f"{names}. {m.get('title', '')}{version} [Data set]. Zenodo. {year}. https://doi.org/{rec.get('doi', '')}"


def files(rec: dict[str, Any]) -> list[dict[str, Any]]:
    """name, bytes, md5 and url of every file of a record.

    Raises:
        SourceError: a file comes without an MD5 checksum or an https download link.
    """
    out = []
    for f in rec.get("files") or []:
        algo, _, digest = str(f.get("checksum", "")).partition(":")
        url = str((f.get("links") or {}).get("self", ""))
        if algo != "md5" or not MD5.match(digest) or not url.startswith("https://"):
            raise SourceError(f"Zenodo record {record_id(rec)} lists a file without an MD5 checksum or download link")
        out.append({"name": str(f["key"]), "bytes": int(f["size"]), "md5": digest, "url": url})
    return out


def pinned_release(ds: Dataset) -> str | None:
    """The record id of the version the registry pins (every version of a record has an id of its own)."""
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
    """List the record's files with Zenodo's sizes and MD5s, filed into the dataset's groups by name.

    A file that fits no group stops the build (it is named: Zenodo file names are public), and so do a
    record whose licence differs from the registry's, and a record whose terms need a confirmation (see
    terms) when the entry asks for none. rec is the record when the caller has just fetched it.
    The groups' file patterns are recorded in summary.json (selection).
    """
    rec = rec if rec is not None else record(ds.accession)
    rid = record_id(rec)
    if rid != ds.accession:
        raise ConfigError(
            f"Zenodo answered record {rid} for {ds.accession} (a concept record id resolves to the latest "
            f"version): pin one version, accession = '{rid}'"
        )
    if release != rid:
        raise ConfigError(f"a Zenodo manifest's release is its record id ({rid}), not {release!r}")
    if not is_open(rec):
        raise AccessRefused(refusal(rec))
    lic = licence_id(rec)
    if lic and lic.lower() not in ds.licence.lower():
        raise RadgetError(
            f"Zenodo record {rid} is under {lic}, but [datasets.{ds.dataset_id}] licence says {ds.licence!r}; "
            "review the entry before fetching"
        )
    if terms(rec) and not ds.confirm:
        raise ConfigError(
            f"Zenodo record {rid}: {terms(rec)}, but [datasets.{ds.dataset_id}] has no confirm; add the terms "
            "to confirm, so a download asks for them"
        )
    rows: list[dict[str, Any]] = []
    unfit = []
    for f in files(rec):
        group = next((g for g in ds.groups if any(fnmatchcase(f["name"], p) for p in g.files)), None)
        if group is None:
            unfit.append(f["name"])
            continue
        if group.name not in groups:
            continue
        oid = str(uuid.uuid5(uuid.NAMESPACE_URL, f["url"]))
        rows.append(
            {
                "object_id": oid,
                "relpath": object_relpath(group.name, oid),
                "stored_name": oid + safe_ext(f["name"]),
                "group": group.name,
                "files": 1,
                "bytes": f["bytes"],
                "md5": f["md5"],
                "sha256": "",
                "url": f["url"],
                "version": release,
                "licence": ds.licence,
                "file_name": f["name"],
            }
        )
    if unfit:
        raise RadgetError(
            f"files of Zenodo record {rid} fit no group of [datasets.{ds.dataset_id}]: {sorted(unfit)}; "
            "add them to a group"
        )
    m = rec["metadata"]
    info = summary(
        ds.dataset_id,
        "zenodo",
        [rid],
        release,
        API,
        doi=rec.get("doi"),
        concept_doi=rec.get("conceptdoi"),
        concept_record=str(rec.get("conceptrecid", "")) or None,
        zenodo_version=m.get("version") or None,
        latest_version=is_latest(rec),
        publication_date=m.get("publication_date"),
        record_licence=lic or None,
        groups=groups,
        selection=ds.selection(groups),
    )
    return manifests.build(out, rows, shards=min(shards, max(len(rows), 1)), summary=info, columns=COLUMNS, force=force)


def fetcher(release: str, opts: Any) -> FileFetcher:
    """Zenodo files download over HTTPS, checked against Zenodo's size and MD5.

    Zenodo serves byte ranges (206 Partial Content with Content-Range, checked live on 2026-11-17), so a
    file cut off mid-transfer resumes where it stopped instead of starting over.
    """
    return FileFetcher(release, resumable=True)


def listing(accession: str) -> list[dict[str, Any]]:
    """A record version: title, version, licence, access, DOI, latest or not, and its files with sizes."""
    rec = record(accession)
    m = rec["metadata"]
    base = {
        "record": record_id(rec),
        "title": m.get("title"),
        "version": m.get("version"),
        "latest_version": is_latest(rec),
        "doi": rec.get("doi"),
        "concept_doi": rec.get("conceptdoi"),
        "licence": licence_id(rec) or None,
        "access": m.get("access_right"),
        "terms_to_confirm": terms(rec) or None,
    }
    found = files(rec)
    if not found:
        return [{**base, "file": None, "bytes": None, "md5": None}]
    return [{**base, "file": f["name"], "bytes": f["bytes"], "md5": f["md5"]} for f in found]
