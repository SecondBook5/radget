"""MIDRC: data files of the Medical Imaging and Data Resource Center data commons (a Gen3 commons).

Endpoints (data.midrc.org, checked live on 2026-12-07):
    POST /user/credentials/api/access_token   {"api_key", "key_id"} of a Gen3 credentials file -> access_token
    POST /guppy/graphql                       the index: data_file(filter: {IN: {object_id: [...]}}) { ... }
    GET  /user/data/download/<object id>      {"url": a signed URL on open-data-midrc.s3.amazonaws.com}

A selection is a CSV whose object_id column lists MIDRC data_file object ids ("dg.MD1R/<uuid>", one
series zip each). The path of the credentials file comes only from MIDRC_CREDENTIALS; the key and the
tokens are never written, logged or printed. Tokens expire, so one is requested per run, and again
when the commons answers 401.

Each file is stored as <uuid><suffix> in images/<modality>/<uu>/<uuid>/, the uuid being the part of the
object id after "dg.MD1R/" (an object id holds a slash). MIDRC's file_name holds patient, study and
series ids, so it, the case ids and the DICOM UIDs stay in the private manifest shard and never become a
path or a log line. Each download is checked against MIDRC's size and MD5, and a transfer cut off midway
resumes where it stopped (the storage host serves byte ranges). Archives stay packed.

Only objects of MIDRC's open programs (Open, TCIA) are fetched; object ids the index does not know, or
that lie outside those programs, are refused and named (object ids are public pseudonymous GUIDs). MIDRC
has no numbered releases: a manifest is named by the UTC date of its build.
"""

from __future__ import annotations

import csv
import hashlib
import json
import os
import re
import threading
from collections.abc import Iterable
from pathlib import Path
from typing import Any

from radget import http, manifests
from radget.errors import AccessRefused, ConfigError, RadgetError, SourceError
from radget.hashing import sha256
from radget.layout import object_relpath
from radget.registry import Dataset
from radget.sources.common import FileFetcher, slug, summary

BASE = "https://data.midrc.org"
TOKEN_URL = f"{BASE}/user/credentials/api/access_token"
GUPPY = f"{BASE}/guppy/graphql"
DOWNLOAD = f"{BASE}/user/data/download"
STORAGE_HOSTS = ("open-data-midrc.s3.amazonaws.com",)
CREDENTIALS_VAR = "MIDRC_CREDENTIALS"
PREFIX = "dg.MD1R/"  # the prefix of every MIDRC data_file object id
OBJECT_ID = re.compile(r"^dg\.MD1R/([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})$")
MD5 = re.compile(r"^[0-9a-f]{32}$")
# The programs of MIDRC's open commons, as the index's auth_resource_path names them (2026-12-07).
OPEN_PROGRAMS = ("/programs/Open/", "/programs/TCIA/")
BATCH = 500  # object ids per index query
COLUMNS = [*manifests.COLUMNS, "midrc_object_id", "project_id", "file_name", "case_ids", "study_uid", "series_uid"]
PUBLIC_NAMES = False  # published file names: they hold patient, study and series ids
FIELDS = (
    "object_id file_name file_size md5sum modality series_description slice_thickness project_id license "
    "data_format case_ids study_uid series_uid auth_resource_path"
)
QUERY = "query ($ids: [String], $n: Int) { data_file(first: $n, filter: {IN: {object_id: $ids}}) { " + FIELDS + " } }"
TERMS_URL = "https://www.midrc.org/midrc-data-use-agreement"
TERMS_READ = "2026-12-07"
# Quoted from the MIDRC data use agreement for non-commercial research use (TERMS_URL, read on TERMS_READ),
# which MIDRC asks every user to accept when registering on data.midrc.org.
TERMS = (
    "the MIDRC Data Use Agreement (" + TERMS_URL + ", read " + TERMS_READ + "; accepted when registering on "
    "data.midrc.org), which grants 'a limited, personal, worldwide, non-exclusive, non-transferable, royalty-free "
    "license to view and use the MIDRC Data solely for your personal, Non-Commercial Research Purposes' (a "
    "commercial-use agreement exists separately) and says: 'You may not distribute, publish, or reproduce a copy "
    "of any portion or all of the MIDRC Data to others without specific prior written permission from the "
    "University.'; 'You will not make any attempt to re-identify any individual from the MIDRC Data.'; 'You will "
    "acknowledge your use of MIDRC Data in all oral or written presentations, disclosures, or publications arising "
    "from your use of the MIDRC Data'"
)
# MIDRC's own statement for data downloaded from its commons (https://www.midrc.org/midrc-acknowledgements,
# read 2026-12-07).
CITATION = (
    "The imaging and associated clinical data downloaded from MIDRC (The Medical Imaging and Data Resource "
    "Center) and used for research in this [publication/press release] was made possible by the National "
    "Institute of Biomedical Imaging and Bioengineering (NIBIB) of the National Institutes of Health under "
    "contract 75N92020D00021 and through The Advanced Research Projects Agency for Health (ARPA-H). "
    "https://data.midrc.org"
)
LICENCE = f"MIDRC Data Use Agreement ({TERMS_URL})"


# --- credentials and tokens --------------------------------------------------------------------------------


def credentials() -> dict[str, str]:
    """api_key and key_id from the Gen3 credentials file that MIDRC_CREDENTIALS names.

    Raises:
        AccessRefused: the variable is not set.
        ConfigError: the file cannot be read or lacks the keys (its content is never shown).
    """
    where = os.environ.get(CREDENTIALS_VAR, "").strip()
    if not where:
        raise AccessRefused(
            f"MIDRC needs an API key: download a credentials file from data.midrc.org (Profile, Create API key) "
            f"and set {CREDENTIALS_VAR} to its path (read from the environment only, never stored)"
        )
    path = Path(where).expanduser()
    try:
        data = json.loads(path.read_text())
    except (OSError, ValueError):
        raise ConfigError(f"{CREDENTIALS_VAR} names a file that cannot be read as JSON ({path})") from None
    if not isinstance(data, dict) or not all(isinstance(data.get(k), str) and data[k] for k in ("api_key", "key_id")):
        raise ConfigError(f"the file {CREDENTIALS_VAR} names has no api_key and key_id ({path})")
    return {"api_key": data["api_key"], "key_id": data["key_id"]}


def access_token() -> str:
    """A fresh access token (they expire), from the credentials file.

    Raises:
        AccessRefused: MIDRC refused the key (expired or revoked: create a new one on data.midrc.org).
        SourceError: the answer holds no token.
    """
    try:
        answer = http.post_json(TOKEN_URL, credentials())
    except AccessRefused:
        raise AccessRefused(
            f"MIDRC refused the API key in the file {CREDENTIALS_VAR} names: it may have expired; create a new "
            "one on data.midrc.org"
        ) from None
    tok = answer.get("access_token") if isinstance(answer, dict) else None
    if not isinstance(tok, str) or not tok:
        raise SourceError("MIDRC returned no access token")
    return tok


def _auth(tok: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {tok}"}


# --- the selection -----------------------------------------------------------------------------------------


def read_selection(path: str | Path) -> list[str]:
    """The object ids of a selection CSV (column object_id), sorted and without duplicates.

    Raises:
        ConfigError: no such file, no object_id column, no ids, or malformed ids (named by row number only:
            a malformed value could be anything).
    """
    p = Path(path).expanduser()
    if not p.is_file():
        raise ConfigError(f"no selection file at {p}")
    with open(p, newline="", encoding="utf-8-sig") as fh:
        reader = csv.DictReader(fh)
        if "object_id" not in (reader.fieldnames or []):
            raise ConfigError(f"{p.name} has no object_id column")
        values = [(n, (row.get("object_id") or "").strip()) for n, row in enumerate(reader, start=2)]
    bad = [n for n, v in values if v and not OBJECT_ID.match(v)]
    if bad:
        shown = ", ".join(map(str, bad[:10])) + (" ..." if len(bad) > 10 else "")
        raise ConfigError(
            f"{p.name}: {len(bad)} object_id value(s) are not MIDRC object ids ({PREFIX}<uuid>), on line(s) {shown}"
        )
    ids = sorted({v for _, v in values if v})
    if not ids:
        raise ConfigError(f"{p.name} lists no object ids")
    return ids


def selection_sha256(ids: Iterable[str]) -> str:
    """sha256 of the sorted object ids, one per line: what a selection is, whatever its file looks like."""
    return hashlib.sha256("\n".join(sorted(ids)).encode()).hexdigest()


def default_dataset_id(ids: Iterable[str]) -> str:
    """midrc_<first 12 hex of the selection's sha256>."""
    return f"midrc_{selection_sha256(ids)[:12]}"


def uuid_of(object_id: str) -> str:
    """The uuid part of a MIDRC object id: the name of its folder and file."""
    m = OBJECT_ID.match(object_id)
    if not m:
        raise SourceError(f"not a MIDRC object id: {object_id!r}")
    return m.group(1)


# --- the index ---------------------------------------------------------------------------------------------


def query(ids: list[str], tok: str) -> list[dict[str, Any]]:
    """The index records of the given object ids (those the index knows), BATCH ids per request."""
    found: list[dict[str, Any]] = []
    for k in range(0, len(ids), BATCH):
        part = ids[k : k + BATCH]
        answer = http.post_json(GUPPY, {"query": QUERY, "variables": {"ids": part, "n": len(part)}}, headers=_auth(tok))
        if not isinstance(answer, dict) or answer.get("errors") or not isinstance(answer.get("data"), dict):
            raise SourceError("MIDRC's index did not answer the data_file query")
        found += [r for r in answer["data"].get("data_file") or [] if isinstance(r, dict)]
    return found


def is_open(rec: dict[str, Any]) -> bool:
    """True when the object belongs to one of MIDRC's open programs."""
    return str(rec.get("auth_resource_path") or "").startswith(OPEN_PROGRAMS)


def licence_of(rec: dict[str, Any]) -> str:
    """The object's licence as the index states it, else the data use agreement."""
    lic = rec.get("license")
    values = [lic] if isinstance(lic, str) else list(lic or [])
    values = [str(v) for v in values if v and v != "no data"]
    return "; ".join(values) if values else LICENCE


def records(ids: list[str], tok: str | None = None) -> list[dict[str, Any]]:
    """The checked index records of a selection, in the order of ids.

    Raises:
        RadgetError: some object ids are not in the index (named).
        AccessRefused: some objects are not open access (named).
        SourceError: a record has no size or MD5.
    """
    tok = tok or access_token()
    got = {str(r.get("object_id")): r for r in query(ids, tok)}
    missing = [i for i in ids if i not in got]
    if missing:
        raise RadgetError(f"{len(missing)} object id(s) are not in MIDRC's index: {', '.join(missing)}")
    closed = [i for i in ids if not is_open(got[i])]
    if closed:
        raise AccessRefused(
            f"{len(closed)} object(s) are not in MIDRC's open commons, and radget fetches open data only: "
            + ", ".join(closed)
        )
    for i in ids:
        r = got[i]
        if not isinstance(r.get("file_size"), int) or not MD5.match(str(r.get("md5sum") or "")):
            raise SourceError(f"MIDRC's index gives no size or MD5 for {i}")
    return [got[i] for i in ids]


def listing(selection: str | Path) -> list[dict[str, Any]]:
    """The objects of a selection: modality, series description, slice thickness, size, MD5 given, project, licence.

    No file name, case id or DICOM UID is listed.
    """
    ids = read_selection(selection)
    return [
        {
            "object_id": r["object_id"],
            "modality": r.get("modality"),
            "series_description": r.get("series_description"),
            "slice_thickness": r.get("slice_thickness"),
            "file_size": r["file_size"],
            "md5": bool(r.get("md5sum")),
            "project_id": r.get("project_id"),
            "licence": licence_of(r),
        }
        for r in records(ids)
    ]


def group_of(rec: dict[str, Any]) -> str:
    """The group (folder) of an object: its modality in lower case."""
    return slug(str(rec.get("modality") or "other"))


# --- manifest and fetcher ----------------------------------------------------------------------------------


def pinned_release(ds: Dataset) -> str | None:
    """None: MIDRC has no numbered releases, so a manifest is named by the UTC date it was built."""
    return None


def suffix(file_name: str) -> str:
    """The last suffix of MIDRC's file name (".zip"), never more: the rest of the name holds DICOM UIDs."""
    last = file_name.rsplit("/", 1)[-1].rsplit(".", 1)
    return "." + last[1].lower() if len(last) == 2 and re.fullmatch(r"[A-Za-z]{1,10}", last[1]) else ".zip"


def _joined(value: Any) -> str:
    return ";".join(map(str, value)) if isinstance(value, list) else str(value or "")


def build_manifest(
    ds: Dataset,
    out: Path,
    *,
    groups: list[str],
    shards: int,
    release: str,
    force: bool = False,
    selection_file: str | Path | None = None,
    recs: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """List the selection's objects with MIDRC's sizes and MD5s, one row per series zip.

    selection_file is the selection CSV; recs its checked index records, when the caller has just read them.
    summary.json records the selection file's sha256, the sha256 of its sorted object ids, the number of
    objects, and that the release is the build date.
    """
    if selection_file is None:
        raise ConfigError("a MIDRC manifest is built from a selection file: radget midrc <selection.csv> --download")
    ids = read_selection(selection_file)
    recs = recs if recs is not None else records(ids)
    rows = []
    for r in recs:
        group = group_of(r)
        if group not in groups:
            continue
        oid = uuid_of(str(r["object_id"]))
        rows.append(
            {
                "object_id": oid,
                "relpath": object_relpath(group, oid),
                "stored_name": oid + suffix(str(r.get("file_name") or "")),
                "group": group,
                "files": 1,
                "bytes": int(r["file_size"]),
                "md5": str(r["md5sum"]),
                "sha256": "",
                "url": "",
                "version": release,
                "licence": licence_of(r),
                "midrc_object_id": str(r["object_id"]),
                "project_id": str(r.get("project_id") or ""),
                "file_name": str(r.get("file_name") or ""),
                "case_ids": _joined(r.get("case_ids")),
                "study_uid": _joined(r.get("study_uid")),
                "series_uid": _joined(r.get("series_uid")),
            }
        )
    digest = selection_sha256(ids)
    info = summary(
        ds.dataset_id,
        "midrc",
        [ds.accession],
        release,
        GUPPY,
        release_note="MIDRC has no numbered releases: the release is the UTC date of the manifest build",
        selection_file_sha256=sha256(Path(selection_file).expanduser()),
        selection_objects=len(ids),
        selection_object_ids_sha256=digest,
        projects=sorted({str(r.get("project_id")) for r in recs}),
        terms=TERMS,
        groups=groups,
        selection={"object_ids_sha256": [digest]},
    )
    return manifests.build(out, rows, shards=min(shards, max(len(rows), 1)), summary=info, columns=COLUMNS, force=force)


class Signer:
    """Signed download URLs for manifest rows; one access token per run, renewed when MIDRC answers 401."""

    def __init__(self) -> None:
        """Read the credentials now, so a missing variable stops the run before any transfer."""
        credentials()
        self._token: str | None = None
        self._lock = threading.Lock()

    def _current(self, stale: str | None = None) -> str:
        with self._lock:
            if self._token is None or self._token == stale:
                self._token = access_token()
            return self._token

    def __call__(self, row: dict[str, str]) -> str:
        """A fresh signed URL for the row's object."""
        where = f"{DOWNLOAD}/{row['midrc_object_id']}"
        tok = self._current()
        try:
            answer = http.get_json(where, headers=_auth(tok), retries=2)
        except AccessRefused:  # the token expired mid-run: renew it once
            answer = http.get_json(where, headers=_auth(self._current(stale=tok)), retries=2)
        url = answer.get("url") if isinstance(answer, dict) else None
        if not isinstance(url, str) or not url.startswith("https://"):
            raise SourceError(f"MIDRC returned no signed URL for {row['object_id']}")
        return url


def fetcher(release: str, opts: Any) -> FileFetcher:
    """MIDRC files download through a fresh signed URL per attempt, checked against MIDRC's size and MD5.

    The storage host serves byte ranges (206 Partial Content with Content-Range, checked live on 2026-12-07),
    so a file cut off mid-transfer resumes where it stopped.
    """
    return FileFetcher(release, Signer(), resumable=True, hosts=STORAGE_HOSTS)
