"""Pieces shared by the single-file sources (GEO, GDC, PDC, Synapse, Zenodo, manual): names, summaries, the fetcher."""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable, Mapping
from pathlib import Path
from typing import Any

from radget import http, provenance
from radget.errors import HostNotAllowed, SourceError
from radget.registry import Companion
from radget.transfer import Placed, TransferFailed, stored_path

# CC BY, which asks for no confirmation; any other licence, or none, does. By its short name (IDC, TCIA's site API)
# or its full one (TCIA's series API).
OPEN_LICENCE = re.compile(r"^(CC BY|Creative Commons Attribution) \d\.\d( (International|Unported))?( License)?$")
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


def licence_terms(source: str, stated: Mapping[str, int], things: str) -> str:
    """The terms that need an explicit confirmation before a download, or "" for none.

    Every licence other than CC BY, and an object the source states no licence for, needs one.

    Args:
        source: the name of the source, such as TCIA.
        stated: how many of the objects to download are under each licence ("" when none is stated).
        things: what the objects are called: "file(s)", "series".
    """
    named = sorted(x for x in stated if x and not OPEN_LICENCE.match(x))
    asks = [f"{source} states licence {', '.join(named)}"] if named else []
    asks += [f"{source} states no licence for {stated['']} {things}"] if stated.get("") else []
    return "; ".join(asks)


def by_accession(comps: list[Companion], selects: Callable[[Companion], Iterable[str]]) -> dict[str, list[str]]:
    """The selection of a source's companions, as its summary.json records it: what each accession selects.

    A rerun of a source module compares it with what it is asked for, to know whether to rebuild the manifest.
    """
    found: dict[str, set[str]] = {}
    for c in comps:
        found.setdefault(c.accession, set()).update(selects(c))
    return {accession: sorted(values) for accession, values in found.items()}


# Seconds a file transfer may wait for an answer or a block before the attempt is given up (and resumed,
# where the source serves ranges). File hosts answer at once; a GDC connection that stalls stays silent for good.
STALL = 120
# Connections one attempt at an object may make before the server answers: the GDC resets 13 to 45% of
# them (curl's too), and another connection costs seconds, where a failed object costs a rerun. A source that
# signs its URLs (resolve) connects once per attempt: each attempt signs a fresh URL, and a second connection
# with an old one could find it expired (HTTP 403, which stops the whole run).
CONNECTIONS = 3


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
        dest = stored_path(row, part)
        try:
            url = self.resolve(row) if self.resolve else row["url"]
            got = http.download(
                url,
                dest,
                timeout=STALL,
                retries=1,
                resume=self.resumable,
                hosts=self.hosts,
                connections=1 if self.resolve else CONNECTIONS,
                signed=self.resolve is not None,
            )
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
