"""Pieces shared by the single-file sources (GEO, GDC, PDC, Synapse, Zenodo, manual): names, summaries, the fetcher."""

from __future__ import annotations

import re
from collections.abc import Callable
from pathlib import Path
from typing import Any

from radget import http, provenance
from radget.errors import HostNotAllowed, SourceError
from radget.transfer import Placed, TransferFailed

EXT = re.compile(r"^\.[A-Za-z0-9]{1,10}(\.gz|\.bz2|\.xz|\.zip)?$")


def safe_ext(name: str) -> str:
    """The file type suffix of a provider's file name (".maf.gz", ".tsv"), never more.

    The rest of the name can carry identifiers, so only the last one or two suffixes are kept, and only if
    they look like a file type.
    """
    base = name.rsplit("/", 1)[-1]
    parts = base.split(".")
    if len(parts) < 2:
        return ""
    keep = 2 if parts[-1].lower() in ("gz", "bz2", "xz", "zip") and len(parts) > 2 else 1
    ext = "." + ".".join(parts[-keep:])
    return ext if EXT.match(ext) else ""


def slug(text: str) -> str:
    """A group name from a provider's category: "Gene Expression Quantification" -> gene_expression_quantification."""
    return re.sub(r"[^a-z0-9]+", "_", text.lower()).strip("_") or "files"


def unique(rows: list[dict[str, Any]], key: str = "object_id") -> list[dict[str, Any]]:
    """Rows with duplicate keys dropped (the first one kept)."""
    seen: set[Any] = set()
    out = []
    for r in rows:
        if r[key] not in seen:
            seen.add(r[key])
            out.append(r)
    return out


def summary(ds_id: str, source: str, accessions: list[str], release: str, api: str, **extra: Any) -> dict[str, Any]:
    """The descriptive part of a single-file source's summary.json."""
    return {
        "dataset": ds_id,
        "source": source,
        "accession": ",".join(accessions),
        "accessions": accessions,
        "release": release,
        "api": api,
        "packages": provenance.package_versions(("radget",)),
        "repo_commit": provenance.repo_commit(),
        "created_utc": provenance.utc_now(),
        **extra,
    }


class FileFetcher:
    """Downloads one file per object; checks size and, where the manifest gives one, MD5 or a pinned sha256.

    resumable: the provider serves byte ranges, so a file cut off mid-transfer is kept and resumed (see
    transfer.place and http.download); a finished file that does not check out is removed, so the next
    attempt starts over. hosts: the only hosts the file, and any redirect on the way, may be fetched from.
    """

    ledger_header: tuple[str, ...] = ("object_id", "release", "files", "bytes", "completed_utc", "slurm_job", "sha256")
    failed_header: tuple[str, ...] = ("object_id", "group", "error")

    def __init__(
        self,
        release: str,
        resolve: Callable[[dict[str, str]], str] | None = None,
        *,
        resumable: bool = False,
        hosts: tuple[str, ...] = (),
    ) -> None:
        """Set up for one release; resolve turns a row into a fresh URL (signed URLs expire)."""
        self.release = release
        self.resolve = resolve
        self.resumable = resumable
        self.hosts = hosts

    def fetch(self, row: dict[str, str], part: Path) -> Placed:
        """Download into part/<stored_name> and check it."""
        dest = part / row["stored_name"]
        try:
            url = self.resolve(row) if self.resolve else row["url"]
            got = http.download(url, dest, retries=1, resume=self.resumable, hosts=self.hosts)
        except HostNotAllowed as e:  # another attempt would be redirected the same way
            raise TransferFailed(str(e), retry=False) from e
        except SourceError as e:
            raise TransferFailed.of(e) from e
        want = int(row["bytes"] or 0)
        if want and got.bytes < want:
            raise TransferFailed(f"bytes={got.bytes}/{want}")  # cut off: a resumable file continues from here
        if want and got.bytes > want:
            dest.unlink(missing_ok=True)
            raise TransferFailed(f"bytes={got.bytes}/{want}")
        if row.get("md5") and got.md5 != row["md5"]:
            dest.unlink(missing_ok=True)  # never resume from a file that does not check out
            raise TransferFailed("md5 differs from the provider's")
        if row.get("sha256") and got.sha256 != row["sha256"]:  # another attempt would fetch the same file
            dest.unlink(missing_ok=True)
            raise TransferFailed("sha256 differs from the pinned value (the published file changed?)", retry=False)
        return Placed(1, got.bytes, got.sha256)

    def ledger_row(self, row: dict[str, str], placed: Placed, now: str, job: str) -> tuple[str, ...]:
        """object_id, release, files, bytes, time, job, sha256."""
        return (row["object_id"], self.release, "1", str(placed.bytes), now, job, placed.sha256)

    def failed_row(self, row: dict[str, str], error: str) -> tuple[str, ...]:
        """object_id, group, error."""
        return (row["object_id"], row["group"], error)
