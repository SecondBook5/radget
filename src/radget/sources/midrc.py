"""MIDRC: data files of the Medical Imaging and Data Resource Center's Gen3 data commons.

- A selection is a CSV whose object_id column lists data_file ids ("dg.MD1R/<uuid>", one
  series zip each). Only objects of the open programs, Open and TCIA, are fetched.
- The credentials file is named only by MIDRC_CREDENTIALS. The key and the tokens are
  never written, logged or printed.
- MIDRC's file names hold patient, study and series ids. So file names, case ids and DICOM
  UIDs stay in the private shard. A file is stored still packed, as
  images/<modality>/<uu>/<uuid>/<uuid><suffix>.
- MIDRC has no numbered releases, so the UTC date of its build names a manifest.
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

from radget.cohort import manifests
from radget.cohort.layout import object_relpath
from radget.errors import AccessRefused, ConfigError, RadgetError, SourceError
from radget.fetching import http
from radget.hashing import sha256
from radget.registry import Dataset
from radget.sources.common import (
    FileFetcher,
    bearer,
    capped_shards,
    manifest_row,
    slug,
    summary,
)

# Posting the credentials to TOKEN_URL gives an access_token. GUPPY answers data_file queries.
# DOWNLOAD/<object id> gives {"url": a signed URL on one of STORAGE_HOSTS}.
BASE = "https://data.midrc.org"
TOKEN_URL = f"{BASE}/user/credentials/api/access_token"
GUPPY = f"{BASE}/guppy/graphql"
DOWNLOAD = f"{BASE}/user/data/download"
STORAGE_HOSTS = ("open-data-midrc.s3.amazonaws.com",)
CREDENTIALS_VAR = "MIDRC_CREDENTIALS"
PREFIX = "dg.MD1R/"  # the prefix of every MIDRC data_file object id
OBJECT_ID = re.compile(r"^dg\.MD1R/([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})$")
MD5 = re.compile(r"^[0-9a-f]{32}$")
# The programs of MIDRC's open commons, as the index's auth_resource_path names them.
OPEN_PROGRAMS = ("/programs/Open/", "/programs/TCIA/")
BATCH = 500  # object ids per index query
COLUMNS = [
    *manifests.COLUMNS,
    "midrc_object_id",
    "project_id",
    "file_name",
    "case_ids",
    "study_uid",
    "series_uid",
]
PUBLIC_NAMES = False  # published file names: they hold patient, study and series ids
FIELDS = (
    "object_id file_name file_size md5sum modality series_description slice_thickness "
    "project_id license data_format case_ids study_uid series_uid auth_resource_path"
)
QUERY = (
    "query ($ids: [String], $n: Int) { data_file(first: $n, filter: {IN: {object_id: $ids}}) { "
    + FIELDS
    + " } }"
)
TERMS_URL = "https://www.midrc.org/midrc-data-use-agreement"
TERMS_READ = "2026-12-07"
# Quoted from the MIDRC data use agreement for non-commercial research use (TERMS_URL, read on
# TERMS_READ). MIDRC asks every user to accept it when registering on data.midrc.org.
TERMS = (
    f"the MIDRC Data Use Agreement ({TERMS_URL}, read {TERMS_READ}; accepted when registering on "
    "data.midrc.org), which grants 'a limited, personal, worldwide, non-exclusive, "
    "non-transferable, royalty-free license to view and use the MIDRC Data solely for your "
    "personal, Non-Commercial Research Purposes' (a commercial-use agreement exists separately) "
    "and says: 'You may not distribute, publish, or reproduce a copy of any portion or all of "
    "the MIDRC Data to others without specific prior written permission from the University.'; "
    "'You will not make any attempt to re-identify any individual from the MIDRC Data.'; 'You "
    "will acknowledge your use of MIDRC Data in all oral or written presentations, disclosures, "
    "or publications arising from your use of the MIDRC Data'"
)
# MIDRC's own statement for data downloaded from its commons
# (https://www.midrc.org/midrc-acknowledgements).
CITATION = (
    "The imaging and associated clinical data downloaded from MIDRC (The Medical Imaging and "
    "Data Resource Center) and used for research in this [publication/press release] was made "
    "possible by the National Institute of Biomedical Imaging and Bioengineering (NIBIB) of the "
    "National Institutes of Health under contract 75N92020D00021 and through The Advanced "
    "Research Projects Agency for Health (ARPA-H). https://data.midrc.org"
)
LICENCE = f"MIDRC Data Use Agreement ({TERMS_URL})"


# ----------------------------------------------------------------------
# Credentials and tokens
# ----------------------------------------------------------------------


def credentials() -> dict[str, str]:
    """api_key and key_id from the Gen3 credentials file that MIDRC_CREDENTIALS names.

    Raises:
        AccessRefused: the variable is not set.
        ConfigError: the file cannot be read or lacks the keys. Its content is never shown.
    """
    named = os.environ.get(CREDENTIALS_VAR, "").strip()
    if not named:
        raise AccessRefused(
            "MIDRC needs an API key: download a credentials file from data.midrc.org "
            f"(Profile, Create API key) and set {CREDENTIALS_VAR} to its path (read from the "
            "environment only, never stored)"
        )
    path = Path(named).expanduser()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise ConfigError(
            f"{CREDENTIALS_VAR} names a file that cannot be read as JSON ({path})"
        ) from None
    if not isinstance(data, dict) or not all(
        isinstance(data.get(k), str) and data[k] for k in ("api_key", "key_id")
    ):
        raise ConfigError(f"the file {CREDENTIALS_VAR} names has no api_key and key_id ({path})")
    return {"api_key": data["api_key"], "key_id": data["key_id"]}


def access_token() -> str:
    """A new access token, made with the credentials file. Tokens expire.

    Raises:
        AccessRefused: MIDRC refused the key: it expired or was revoked.
        SourceError: the answer holds no token.
    """
    try:
        answer = http.post_json(TOKEN_URL, credentials())
    except AccessRefused:
        raise AccessRefused(
            f"MIDRC refused the API key in the file {CREDENTIALS_VAR} names: it may have expired; "
            "create a new one on data.midrc.org"
        ) from None
    token = answer.get("access_token") if isinstance(answer, dict) else None
    if not isinstance(token, str) or not token:
        raise SourceError("MIDRC returned no access token")
    return token


# ----------------------------------------------------------------------
# The selection
# ----------------------------------------------------------------------


def read_selection(path: str | Path) -> list[str]:
    """The object ids of a selection CSV, sorted and without repeats.

    Args:
        path: a CSV file with a column object_id.

    Raises:
        ConfigError: there is no such file or column, no id, or a malformed id. A malformed
            value is named by its line number only, because it could be anything.
    """
    selection_csv = Path(path).expanduser()
    if not selection_csv.is_file():
        raise ConfigError(f"no selection file at {selection_csv}")
    values = _object_id_column(selection_csv)
    bad = [line for line, v in values if v and not OBJECT_ID.match(v)]
    if bad:
        shown = ", ".join(map(str, bad[:10])) + (" ..." if len(bad) > 10 else "")
        raise ConfigError(
            f"{selection_csv.name}: {len(bad)} object_id value(s) are not MIDRC object ids "
            f"({PREFIX}<uuid>), on line(s) {shown}"
        )
    ids = sorted({v for _, v in values if v})
    if not ids:
        raise ConfigError(f"{selection_csv.name} lists no object ids")
    return ids


def _object_id_column(selection_csv: Path) -> list[tuple[int, str]]:
    """(line number, value) of each row of a selection CSV's object_id column.

    Raises:
        ConfigError: the file is not a CSV text file, or has no such column.
    """
    try:
        with open(selection_csv, newline="", encoding="utf-8-sig") as fh:
            reader = csv.DictReader(fh)
            if "object_id" not in (reader.fieldnames or []):
                raise ConfigError(f"{selection_csv.name} has no object_id column")
            return [
                (line, (row.get("object_id") or "").strip())
                for line, row in enumerate(reader, start=2)
            ]
    except (UnicodeDecodeError, csv.Error):
        raise ConfigError(f"{selection_csv.name} is not a CSV text file: save it as CSV") from None


def selection_sha256(ids: Iterable[str]) -> str:
    """sha256 of the sorted object ids, one per line, whatever the file's layout."""
    return hashlib.sha256("\n".join(sorted(ids)).encode()).hexdigest()


def default_dataset_id(ids: Iterable[str]) -> str:
    """The dataset id of a selection: midrc_ and 12 hex digits of its sha256."""
    return f"midrc_{selection_sha256(ids)[:12]}"


def uuid_of(object_id: str) -> str:
    """The uuid part of a MIDRC object id, which names the object's folder and file."""
    found = OBJECT_ID.match(object_id)
    if not found:
        raise SourceError(f"not a MIDRC object id: {object_id!r}")
    return found.group(1)


# ----------------------------------------------------------------------
# The index
# ----------------------------------------------------------------------


def query(ids: list[str], tok: str) -> list[dict[str, Any]]:
    """The index records of the object ids that the index knows, BATCH ids per request."""
    found: list[dict[str, Any]] = []
    for start in range(0, len(ids), BATCH):
        batch = ids[start : start + BATCH]
        request = {"query": QUERY, "variables": {"ids": batch, "n": len(batch)}}
        answer = http.post_json(GUPPY, request, headers=bearer(tok))
        if (
            not isinstance(answer, dict)
            or answer.get("errors")
            or not isinstance(answer.get("data"), dict)
        ):
            raise SourceError("MIDRC's index did not answer the data_file query")
        answered = answer["data"].get("data_file") or []
        found += [record for record in answered if isinstance(record, dict)]
    return found


def is_open(rec: dict[str, Any]) -> bool:
    """Whether the object belongs to one of MIDRC's open programs."""
    return str(rec.get("auth_resource_path") or "").startswith(OPEN_PROGRAMS)


def licence_of(rec: dict[str, Any]) -> str:
    """The licence the index states for an object, else the data use agreement."""
    stated = rec.get("license")
    values = [stated] if isinstance(stated, str) else list(stated or [])
    values = [str(v) for v in values if v and v != "no data"]
    return "; ".join(values) if values else LICENCE


def records(ids: list[str], tok: str | None = None) -> list[dict[str, Any]]:
    """The checked index records of a selection, in the order of its ids.

    Object ids are public pseudonymous GUIDs, so refused objects are named.

    Args:
        ids: the object ids.
        tok: an access token. By default a new one is asked for.

    Raises:
        RadgetError: some object ids are not in the index.
        AccessRefused: some objects are not open access.
        SourceError: a record has no size or MD5.
    """
    tok = tok or access_token()
    found_by_id = {str(record.get("object_id")): record for record in query(ids, tok)}
    missing = [wanted for wanted in ids if wanted not in found_by_id]
    if missing:
        raise RadgetError(
            f"{len(missing)} object id(s) are not in MIDRC's index: {', '.join(missing)}"
        )
    closed = [wanted for wanted in ids if not is_open(found_by_id[wanted])]
    if closed:
        raise AccessRefused(
            f"{len(closed)} object(s) are not in MIDRC's open commons, and radget fetches "
            "open data only: " + ", ".join(closed)
        )
    for wanted in ids:
        record = found_by_id[wanted]
        md5 = str(record.get("md5sum") or "")
        if not isinstance(record.get("file_size"), int) or not MD5.match(md5):
            raise SourceError(f"MIDRC's index gives no size or MD5 for {wanted}")
    return [found_by_id[wanted] for wanted in ids]


def listing(selection: str | Path) -> list[dict[str, Any]]:
    """The objects of a selection: modality, description, thickness, size, project and licence.

    No file name, case id or DICOM UID is listed.
    """
    ids = read_selection(selection)
    return [
        {
            "object_id": record["object_id"],
            "modality": record.get("modality"),
            "series_description": record.get("series_description"),
            "slice_thickness": record.get("slice_thickness"),
            "file_size": record["file_size"],
            "md5": bool(record.get("md5sum")),
            "project_id": record.get("project_id"),
            "licence": licence_of(record),
        }
        for record in records(ids)
    ]


def group_of(rec: dict[str, Any]) -> str:
    """The group and folder name of an object: its modality in lower case."""
    return slug(str(rec.get("modality") or "other"))


# ----------------------------------------------------------------------
# Manifest and fetcher
# ----------------------------------------------------------------------


def pinned_release(ds: Dataset) -> str | None:
    """None: MIDRC has no numbered releases, so the build date names a manifest."""
    return None


def suffix(file_name: str) -> str:
    """The last suffix of a MIDRC file name, ".zip" when it has none.

    Only the suffix is kept, because the rest of the name holds DICOM UIDs.
    """
    parts = file_name.rsplit("/", 1)[-1].rsplit(".", 1)
    if len(parts) == 2 and re.fullmatch(r"[A-Za-z]{1,10}", parts[1]):
        return "." + parts[1].lower()
    return ".zip"


def _joined(value: Any) -> str:
    """A list as text joined by semicolons, any other value as text."""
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
    """Write the manifest of a selection, one row per series zip, with MIDRC's sizes and MD5s.

    summary.json records the selection file's sha256, the number of object ids and their
    sha256. It also says that the release is the build date. selection_file is the selection
    CSV. recs are its checked records, when the caller has just read them. See radget.sources
    for the other arguments.

    Raises:
        ConfigError: no selection file is given.
    """
    if selection_file is None:
        raise ConfigError(
            "a MIDRC manifest is built from a selection file: "
            "radget midrc <selection.csv> --download"
        )
    ids = read_selection(selection_file)
    recs = recs if recs is not None else records(ids)
    rows = [_object_row(record, release) for record in recs if group_of(record) in groups]
    digest = selection_sha256(ids)
    info = summary(
        ds_id=ds.dataset_id,
        source="midrc",
        accessions=[ds.accession],
        release=release,
        api=GUPPY,
        release_note=(
            "MIDRC has no numbered releases: the release is the UTC date of the manifest build"
        ),
        selection_file_sha256=sha256(Path(selection_file).expanduser()),
        selection_objects=len(ids),
        selection_object_ids_sha256=digest,
        projects=sorted({str(record.get("project_id")) for record in recs}),
        terms=TERMS,
        groups=groups,
        selection={"object_ids_sha256": [digest]},
    )
    return manifests.build(
        out, rows, shards=capped_shards(shards, rows), summary=info, columns=COLUMNS, force=force
    )


def _object_row(record: dict[str, Any], release: str) -> dict[str, Any]:
    """The manifest row of one index record. Identifiers go to the private columns."""
    group = group_of(record)
    file_uuid = uuid_of(str(record["object_id"]))
    file_name = str(record.get("file_name") or "")
    return manifest_row(
        object_id=file_uuid,
        relpath=object_relpath(group, file_uuid),
        stored_name=file_uuid + suffix(file_name),
        group=group,
        size=int(record["file_size"]),
        md5=str(record["md5sum"]),
        version=release,
        licence=licence_of(record),
        midrc_object_id=str(record["object_id"]),
        project_id=str(record.get("project_id") or ""),
        file_name=file_name,
        case_ids=_joined(record.get("case_ids")),
        study_uid=_joined(record.get("study_uid")),
        series_uid=_joined(record.get("series_uid")),
    )


class Signer:
    """Gives signed download URLs for manifest rows, with one access token per run.

    The token is renewed when MIDRC refuses it.
    """

    def __init__(self) -> None:
        """Read the credentials now, so a missing variable stops the run before any transfer."""
        credentials()
        self._token: str | None = None
        self._lock = threading.Lock()

    def _current_token(self, stale: str | None = None) -> str:
        """The run's token, made anew when there is none or it is the stale one."""
        with self._lock:
            if self._token is None or self._token == stale:
                self._token = access_token()
            return self._token

    def __call__(self, row: dict[str, str]) -> str:
        """A fresh signed URL for the row's object."""
        address = f"{DOWNLOAD}/{row['midrc_object_id']}"
        token = self._current_token()
        try:
            answer = http.get_json(address, headers=bearer(token), retries=2)
        except AccessRefused:  # the token expired mid-run: renew it once
            renewed = self._current_token(stale=token)
            answer = http.get_json(address, headers=bearer(renewed), retries=2)
        url = answer.get("url") if isinstance(answer, dict) else None
        if not isinstance(url, str) or not url.startswith("https://"):
            raise SourceError(f"MIDRC returned no signed URL for {row['object_id']}")
        return url


def fetcher(release: str, opts: Any) -> FileFetcher:
    """The downloader of MIDRC files: a new signed URL per attempt, checked by size and MD5.

    The storage host serves byte ranges, so a file cut off mid-transfer is resumed.
    """
    return FileFetcher(release, Signer(), resumable=True, hosts=STORAGE_HOSTS)
