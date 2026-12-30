"""Read what a hosted or an authorized dataset says of its files: repositories, obtain, subjects."""

from __future__ import annotations

import re
import urllib.parse
from typing import Any

from radget.errors import ConfigError
from radget.registry.models import Obtain, Repository, Subjects, WebFile
from radget.registry.schema import (
    BUCKET,
    COMMIT,
    HOSTS,
    ID,
    MD5,
    OWNER_NAME,
    REGION,
    RELEASE,
    SHA256,
    ZENODO_RECORD,
)
from radget.registry.values import is_whole_number, plain_file_name, read_text

# What name and revision look like at each host, and what a message calls them.
_NAMES = {
    "huggingface": (OWNER_NAME, "<owner>/<name>"),
    "github": (OWNER_NAME, "<owner>/<name>"),
    "s3": (BUCKET, "a bucket name"),
    "zenodo": (ZENODO_RECORD, "the record id of one version (digits only)"),
}
_REVISIONS = {
    "huggingface": (COMMIT, "a full commit (40 hex characters), as a branch or tag can move"),
    "github": (COMMIT, "a full commit (40 hex characters), as a branch or tag can move"),
    "s3": (SHA256, "the sha256 of the reviewed listing (64 hex characters)"),
}


def parse_repositories(tables: object, where: str) -> tuple[Repository, ...]:
    """The repositories of a hosted dataset, each checked against what its host needs.

    Raises:
        ConfigError: there is none, or one is malformed or not pinned.
    """
    if not isinstance(tables, dict) or not tables:
        raise ConfigError(f"{where} needs a repositories table: <key> = {{ host = ..., ... }}")
    return tuple(parse_repository(key, table, where) for key, table in tables.items())


def parse_repository(key: str, table: object, where: str) -> Repository:
    """One pinned repository. key is what the groups call it."""
    where = f"{where} repositories.{key}"
    if not ID.match(key) or not isinstance(table, dict):
        raise ConfigError(f"{where} must be a table with a lower-case key")
    host = table.get("host")
    if host not in HOSTS:
        raise ConfigError(f"{where}: host must be one of {tuple(HOSTS)}")
    required, optional = HOSTS[host]
    given = set(table) - {"host"}
    if required - given or given - required - optional:
        raise ConfigError(
            f"{where}: a {host} repository takes {sorted(required)}"
            + (f" and may take {sorted(optional)}" if optional else "")
        )
    for field, patterns in (("name", _NAMES), ("revision", _REVISIONS)):
        if host in patterns:
            pattern, wanted = patterns[host]
            if not pattern.match(str(table.get(field, ""))):
                raise ConfigError(f"{where}: {field} must be {wanted}")
    region = read_text(table, "region", where, required=False)
    if host == "s3" and not REGION.match(region):
        raise ConfigError(f"{where}: region must be an AWS region such as us-west-2")
    return Repository(
        key=key,
        host=host,
        name=read_text(table, "name", where, required=False),
        revision=read_text(table, "revision", where, required=False),
        region=region,
        prefix=read_text(table, "prefix", where, required=False),
        files=read_web_files(table.get("files"), where),
    )


def read_web_files(value: object, where: str) -> tuple[WebFile, ...]:
    """Files at https addresses, each pinned by its size and an md5 or sha256.

    Raises:
        ConfigError: an entry is malformed or has no checksum, or a name repeats.
    """
    if value is None:
        return ()
    if not isinstance(value, list) or not value:
        raise ConfigError(f"{where}: files must be a list of {{ name, url, bytes, sha256 or md5 }}")
    files = tuple(_read_web_file(entry, where) for entry in value)
    if len({file.name for file in files}) != len(files):
        raise ConfigError(f"{where} lists a file twice")
    return files


def _read_web_file(entry: object, where: str) -> WebFile:
    if not isinstance(entry, dict) or set(entry) - {"name", "url", "bytes", "md5", "sha256"}:
        raise ConfigError(f"{where}: a file is {{ name, url, bytes, sha256 or md5 }}")
    name, url = str(entry.get("name", "")), str(entry.get("url", ""))
    if not plain_file_name(name):
        raise ConfigError(f"{where}: a file's name must be a plain file name")
    parts = urllib.parse.urlsplit(url)
    if parts.scheme != "https" or not parts.hostname or parts.username is not None:
        raise ConfigError(f"{where}: {name} needs an https url without a user name")
    if not is_whole_number(entry.get("bytes")) or entry["bytes"] < 1:
        raise ConfigError(f"{where}: {name} needs bytes (the exact size)")
    md5, sha256 = str(entry.get("md5", "")), str(entry.get("sha256", ""))
    if not (md5 or sha256) or (md5 and not MD5.match(md5)) or (sha256 and not SHA256.match(sha256)):
        raise ConfigError(f"{where}: {name} needs an md5 or a sha256, in lower-case hex")
    return WebFile(name=name, url=url, bytes=entry["bytes"], md5=md5, sha256=sha256)


def parse_obtain(table: object, where: str) -> Obtain:
    """How the user gets an authorized dataset.

    Raises:
        ConfigError: the table is malformed.
    """
    where = f"{where} obtain"
    if not isinstance(table, dict) or set(table) != {"url", "how", "version"}:
        raise ConfigError(f"{where} must be {{ url = ..., how = ..., version = ... }}")
    version = read_text(table, "version", where)
    if not RELEASE.match(version):
        raise ConfigError(f"{where}: version names a folder: letters, digits, '.', '_' and '-'")
    url = read_text(table, "url", where)
    if not url.startswith("https://"):
        raise ConfigError(f"{where}: url must start with https://")
    return Obtain(url=url, how=read_text(table, "how", where), version=version)


def parse_subjects(table: object, where: str) -> Subjects | None:
    """How the files name their patients, or None when the dataset does not say.

    Raises:
        ConfigError: a pattern is not a regex with one group, or person has no single {}.
    """
    if table is None:
        return None
    where = f"{where} subjects"
    if not isinstance(table, dict) or set(table) - {"patient", "exam", "person"}:
        raise ConfigError(f"{where} takes patient, person and exam")
    subjects = Subjects(
        patient=_read_pattern(table, "patient", where),
        person=read_text(table, "person", where),
        exam=_read_pattern(table, "exam", where) if "exam" in table else "",
    )
    if subjects.person.count("{}") != 1:
        raise ConfigError(f"{where}: person holds one {{}}, for the patient id")
    return subjects


def _read_pattern(table: dict[str, Any], key: str, where: str) -> str:
    pattern = read_text(table, key, where)
    try:
        groups = re.compile(pattern).groups
    except re.error as e:
        raise ConfigError(f"{where}: {key} is not a valid regex: {e}") from e
    if groups != 1:
        raise ConfigError(f"{where}: {key} needs exactly one group, the id")
    return pattern
