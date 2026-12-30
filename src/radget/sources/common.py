"""What the source modules share: names, licence terms, rows, summaries and fetchers."""

from __future__ import annotations

import re
import uuid
from collections.abc import Callable, Iterable, Mapping
from pathlib import Path
from typing import Any

from radget import provenance
from radget.errors import HostNotAllowed, SourceError
from radget.fetching import http
from radget.fetching.placement import Placed, TransferFailed, stored_path
from radget.registry import Companion, Dataset

# A CC BY licence needs no confirmation. Any other licence does, and so does none. IDC and TCIA's
# site API give the short name of a licence, TCIA's series API the full one.
OPEN_LICENCE = re.compile(
    r"^(CC BY|Creative Commons Attribution) \d\.\d( (International|Unported))?( License)?$"
)
EXT = re.compile(r"^\.[A-Za-z0-9]{1,10}(\.gz|\.bz2|\.xz|\.zip)?$")
# The packages whose versions a summary.json records unless a source names others.
OWN_PACKAGES = ("radget",)


# ----------------------------------------------------------------------
# Names and ids
# ----------------------------------------------------------------------


def safe_ext(name: str) -> str:
    """The file type suffix of a provider's file name, such as ".maf.gz" or ".tsv".

    The rest of a name can carry identifiers. So only the last suffix is kept, or the last two
    for a compressed file, and only if it looks like a file type.

    Returns:
        The suffix with its dot, or "" when the name has none that looks like a file type.
    """
    base = name.rsplit("/", 1)[-1]
    parts = base.split(".")
    if len(parts) < 2:
        return ""
    keep = 2 if parts[-1].lower() in ("gz", "bz2", "xz", "zip") and len(parts) > 2 else 1
    extension = "." + ".".join(parts[-keep:])
    return extension if EXT.match(extension) else ""


def slug(text: str) -> str:
    """A group name made from a provider's category.

    "Gene Expression Quantification" gives gene_expression_quantification. A category with no
    letter or digit gives "files".
    """
    return re.sub(r"[^a-z0-9]+", "_", text.lower()).strip("_") or "files"


def unique(rows: list[dict[str, Any]], key: str = "object_id") -> list[dict[str, Any]]:
    """The rows, keeping only the first of those that share a key."""
    seen: set[Any] = set()
    kept = []
    for row in rows:
        if row[key] not in seen:
            seen.add(row[key])
            kept.append(row)
    return kept


def summary(
    ds_id: str, source: str, accessions: list[str], release: str, api: str, **extra: Any
) -> dict[str, Any]:
    """The descriptive part of the summary.json of a source whose objects are single files.

    Args:
        ds_id: the dataset's id.
        source: the source's name, such as geo.
        accessions: what the manifest lists at the provider.
        release: the name of the manifest.
        api: the address the listing came from.
        **extra: the source's own fields, added after these.
    """
    return {
        "dataset": ds_id,
        "source": source,
        "accession": ",".join(accessions),
        "accessions": accessions,
        "release": release,
        "api": api,
        "packages": provenance.package_versions(OWN_PACKAGES),
        "repo_commit": provenance.repo_commit(),
        "created_utc": provenance.utc_now(),
        **extra,
    }


def url_object_id(url: str) -> str:
    """The id, and folder name, of a file known by its address: uuid5 of the URL."""
    return str(uuid.uuid5(uuid.NAMESPACE_URL, url))


def bearer(token: str) -> dict[str, str]:
    """The Authorization header that sends a token."""
    return {"Authorization": f"Bearer {token}"}


# ----------------------------------------------------------------------
# Rows and summaries
# ----------------------------------------------------------------------


def manifest_row(
    *,
    object_id: str,
    relpath: str,
    stored_name: str,
    group: str,
    size: int,
    version: str | int,
    licence: str,
    files: int = 1,
    md5: str = "",
    sha256: str = "",
    url: str = "",
    **own_columns: Any,
) -> dict[str, Any]:
    """One row of a manifest: the columns every source shares, then the source's own.

    IDC manifests have columns of their own and are not built with this.

    Args:
        object_id: the object's id, unique in the manifest.
        relpath: the object's folder, relative to the folder the source's objects go in.
        stored_name: the file's name in that folder, "" when the download is unpacked.
        group: the group the object belongs to.
        size: the bytes the folder must hold (the bytes column).
        version: the release of the manifest, or the provider's version of the file.
        licence: the licence of the object.
        files: the number of files the folder must hold.
        md5: the provider's MD5, "" when it gives none.
        sha256: the pinned sha256, "" when there is none.
        url: where to fetch the file, "" when the fetcher asks for it at download.
        **own_columns: the source's own columns.
    """
    return {
        "object_id": object_id,
        "relpath": relpath,
        "stored_name": stored_name,
        "group": group,
        "files": files,
        "bytes": size,
        "md5": md5,
        "sha256": sha256,
        "url": url,
        "version": version,
        "licence": licence,
        **own_columns,
    }


def case_row(
    accession: str, patient_key: str, case_id: str, sample_ids: Iterable[str]
) -> dict[str, str]:
    """One row of cases.csv. patient_key is the imaging PatientID the case carries."""
    return {
        "accession": accession,
        "patient_key": patient_key,
        "case_id": case_id,
        "sample_ids": ";".join(sorted(set(sample_ids))),
    }


def capped_shards(shards: int, rows: list[Any]) -> int:
    """The number of shards asked for, but no more than there are rows."""
    return min(shards, max(len(rows), 1))


def image_summary(
    ds: Dataset,
    source: str,
    release: str,
    *,
    groups: list[str],
    api: str = "",
    packages: tuple[str, ...] = OWN_PACKAGES,
    **extra: Any,
) -> dict[str, Any]:
    """The descriptive part of the summary.json of a dataset's images, for sources other than IDC.

    Args:
        ds: the dataset.
        source: the source's name.
        release: the name of the manifest.
        groups: the groups the manifest lists.
        api: the address the listing came from, left out when "".
        packages: the installed packages whose versions are recorded.
        **extra: the source's own fields, added after these.
    """
    identity = {
        "dataset": ds.dataset_id,
        "source": source,
        "accession": ds.accession,
        "release": release,
    }
    if api:
        identity["api"] = api
    return {
        **identity,
        "packages": provenance.package_versions(packages),
        "repo_commit": provenance.repo_commit(),
        "created_utc": provenance.utc_now(),
        "groups": groups,
        "selection": ds.selection(groups),
        **extra,
    }


# ----------------------------------------------------------------------
# Terms and selections
# ----------------------------------------------------------------------


def licence_terms(source: str, stated: Mapping[str, int], things: str) -> str:
    """The terms a user has to confirm before a download, or "" when there are none.

    Every licence other than CC BY needs a confirmation. So does an object with no licence.

    Args:
        source: the name of the source, such as TCIA.
        stated: how many objects to download are under each licence. "" counts those with none.
        things: what the objects are called, such as "file(s)" or "series".
    """
    named = sorted(licence for licence in stated if licence and not OPEN_LICENCE.match(licence))
    asks = []
    if named:
        asks.append(f"{source} states licence {', '.join(named)}")
    if stated.get(""):
        asks.append(f"{source} states no licence for {stated['']} {things}")
    return "; ".join(asks)


def by_accession(
    comps: list[Companion], selects: Callable[[Companion], Iterable[str]]
) -> dict[str, list[str]]:
    """What a source's companions select under each accession, as summary.json records it.

    A rerun compares this with what it is asked for, to know whether to rebuild the manifest.

    Args:
        comps: the companions of one source.
        selects: gives what one companion selects.

    Returns:
        What is selected under each accession, sorted and without repeats.
    """
    found: dict[str, set[str]] = {}
    for companion in comps:
        found.setdefault(companion.accession, set()).update(selects(companion))
    return {accession: sorted(values) for accession, values in found.items()}


# ----------------------------------------------------------------------
# Fetchers
# ----------------------------------------------------------------------


# Seconds a transfer may wait for an answer or for the next block. A stalled connection does not
# recover, so the attempt is then given up. A source that serves byte ranges resumes the file.
STALL = 120
# Connections one attempt may make before the server answers. The GDC often resets one. Another
# connection costs seconds, while a failed object costs a rerun. A source that signs its URLs
# connects only once per attempt. A second connection could find the URL expired, and the HTTP 403
# that follows would stop the whole run.
CONNECTIONS = 3


class ObjectFetcher:
    """The base of fetchers that place one object at a time: ledger and failed rows."""

    ledger_header: tuple[str, ...] = (
        "object_id",
        "release",
        "files",
        "bytes",
        "completed_utc",
        "slurm_job",
        "sha256",
    )
    failed_header: tuple[str, ...] = ("object_id", "group", "error")

    def __init__(self, release: str) -> None:
        self.release = release

    def ledger_row(
        self, row: dict[str, str], placed: Placed, now: str, job: str
    ) -> tuple[str, ...]:
        """The ledger line of a placed object, in the order of ledger_header."""
        return (row["object_id"], self.release, "1", str(placed.bytes), now, job, placed.sha256)

    def failed_row(self, row: dict[str, str], error: str) -> tuple[str, ...]:
        """The failed-list line of an object, in the order of failed_header."""
        return (row["object_id"], row["group"], error)


class FileFetcher(ObjectFetcher):
    """Downloads one file per object and checks its size, MD5 and sha256 where the row has them.

    resolve turns a row into a fresh URL, for a source that signs its URLs. resumable says
    that the provider serves byte ranges, so a file cut off mid-transfer is kept and resumed
    (see placement.place and http.download). A finished file that does not check out is removed,
    so the next attempt starts over. hosts, when given, are the only hosts the file may come
    from, redirects included.
    """

    def __init__(
        self,
        release: str,
        resolve: Callable[[dict[str, str]], str] | None = None,
        *,
        resumable: bool = False,
        hosts: tuple[str, ...] = (),
    ) -> None:
        super().__init__(release)
        self.resolve = resolve
        self.resumable = resumable
        self.hosts = hosts

    def fetch(self, row: dict[str, str], part: Path) -> Placed:
        """Download into part/<stored_name> and check it."""
        dest = stored_path(row, part)
        got = self._download(row, dest)
        _check_download(row, dest, got)
        return Placed(1, got.bytes, got.sha256)

    names_shown = True  # whether a message may show the path of a file's address

    def headers(self, row: dict[str, str]) -> dict[str, str] | None:
        """Extra headers for the request of a row's file. A source may add some."""
        return None

    def _download(self, row: dict[str, str], dest: Path) -> http.Fetched:
        """Fetch the row's file to dest. An error of the source fails the attempt."""
        try:
            url = self.resolve(row) if self.resolve else row["url"]
            return http.download(
                url,
                dest,
                headers=self.headers(row),
                timeout=STALL,
                retries=1,
                resume=self.resumable,
                hosts=self.hosts,
                connections=1 if self.resolve else CONNECTIONS,
                signed=self.resolve is not None or not self.names_shown,
            )
        except HostNotAllowed as e:  # another attempt would be redirected the same way
            raise TransferFailed(str(e), retry=False) from e
        except SourceError as e:
            raise TransferFailed.of(e) from e


def _check_download(row: dict[str, str], dest: Path, got: http.Fetched) -> None:
    """Raise unless the downloaded file has the size and checksums that its row states.

    A file that is too short is kept, so that a resumable transfer goes on from there. A wrong
    file is removed, so that no attempt resumes from it.
    """
    expected_size = int(row["bytes"] or 0)
    if expected_size and got.bytes < expected_size:
        raise TransferFailed(f"bytes={got.bytes}/{expected_size}")
    if expected_size and got.bytes > expected_size:
        dest.unlink(missing_ok=True)
        raise TransferFailed(f"bytes={got.bytes}/{expected_size}")
    if row.get("md5") and got.md5 != row["md5"]:
        dest.unlink(missing_ok=True)
        raise TransferFailed("md5 differs from the provider's")
    if row.get("sha256") and got.sha256 != row["sha256"]:
        # Another attempt would fetch the same file.
        dest.unlink(missing_ok=True)
        raise TransferFailed(
            "sha256 differs from the pinned value (the published file changed?)", retry=False
        )
