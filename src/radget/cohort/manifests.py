"""Manifests: shard CSVs and a summary.json with each shard's sha256, the same for every source.

A manifest is built once per dataset, source and release, and is never edited: the downloader and
the verifier refuse a shard whose sha256 differs from summary.json. Shard CSVs map object folders
to private identifiers (PatientID and the like), so they are written mode 600 and never leave the
cluster. IDC manifests have their own columns and no schema key in summary.json. All other
manifests share COLUMNS.
"""

from __future__ import annotations

import csv
import io
import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

from radget.errors import IntegrityError, RadgetError
from radget.hashing import git_blob_sha1, sha256
from radget.provenance import write_json, write_text
from radget.registry import COMPANION_SOURCES

SCHEMA = "radget.manifest/1"
# Columns of every non-IDC manifest. files and bytes are what the object folder must hold. md5 and
# sha256 are the provider's checksum or the pinned one, and are empty when there is none. The
# download then records the sha256 in the ledger, and verification checks against that.
COLUMNS = [
    "object_id",
    "relpath",
    "stored_name",
    "group",
    "files",
    "bytes",
    "md5",
    "sha256",
    "url",
    "version",
    "licence",
]


# ----------------------------------------------------------------------
# A row
# ----------------------------------------------------------------------


def published_checksum(row: dict[str, str]) -> str:
    """The publisher's checksum of a row's file, with its kind, or "" when it gives none."""
    for kind in ("sha256", "md5", "git_sha1"):
        if row.get(kind):
            return f"{kind}:{row[kind]}"
    return ""


def has_checksums(row: dict[str, str], file: Path, *, md5: str, sha256: str) -> bool:
    """Whether a file, whose md5 and sha256 are given, has every checksum the row states."""
    return (
        (row.get("md5") or md5) == md5
        and (row.get("sha256") or sha256) == sha256
        and (not row.get("git_sha1") or git_blob_sha1(file) == row["git_sha1"])
    )


# ----------------------------------------------------------------------
# Writing
# ----------------------------------------------------------------------


def shard_name(k: int) -> str:
    """shard_NNN.csv."""
    return f"shard_{k:03d}.csv"


def write_shards(
    out: Path, rows: list[dict[str, Any]], columns: list[str], shards: int, key: str
) -> dict[str, str]:
    """Write rows, sorted by key, round-robin into shard CSVs. Returns {shard file: sha256}.

    Old shard files in the folder are removed first, so a rebuild leaves none behind.
    """
    import pandas as pd

    out.mkdir(parents=True, exist_ok=True)
    for old in out.glob("shard_*.csv"):
        old.unlink()
    table = pd.DataFrame(rows, columns=columns).sort_values(key).reset_index(drop=True)
    table["_shard"] = table.index % shards
    hashes = {}
    for k, part in table.groupby("_shard"):
        path = out / shard_name(int(k))
        write_text(path, part[columns].to_csv(index=False, lineterminator="\n"), private=True)
        hashes[path.name] = sha256(path)
    return hashes


def write_summary(out: Path, summary: dict[str, Any]) -> None:
    """Write summary.json in the format of the IDC manifests: indent 2, a last newline."""
    text = json.dumps(summary, indent=2) + "\n"
    (out / "summary.json").write_text(text, encoding="utf-8", newline="\n")


def already_built(out: Path, dataset_id: str, *, companions: bool = False) -> RadgetError:
    """The error for a manifest that is already there: how to fetch it, what --force does."""
    if companions:
        options, replaced = " --companions", "a new one"
    else:
        options, replaced = "", "one of only the groups now asked for"
    return RadgetError(
        f"{out}/summary.json exists: `radget download {dataset_id}{options}` "
        f"fetches what it lists; --force REPLACES it with {replaced} "
        "(files already downloaded stay)"
    )


def build(
    out: Path,
    rows: list[dict[str, Any]],
    *,
    shards: int,
    summary: dict[str, Any],
    columns: list[str] | None = None,
    force: bool = False,
    private_tables: dict[str, list[dict[str, Any]]] | None = None,
    companions: bool | None = None,
) -> dict[str, Any]:
    """Write a non-IDC manifest: shards, private side tables (such as cases.csv) and summary.json.

    Args:
        out: the manifest folder (manifests/<source>/<release>/).
        rows: one dict per object, with at least the COLUMNS.
        shards: number of shards (at most the number of rows).
        summary: fields that describe the build. Counts and shard hashes are added to them.
        columns: shard columns (COLUMNS plus the private columns of a source).
        force: replace an existing manifest in the same folder.
        private_tables: extra CSVs written mode 600 next to the shards, by file name.
        companions: whether these are companions, for a source that can also be a dataset's images
            (default: whether the source is a companion source).

    Returns:
        The summary as written.

    Raises:
        RadgetError: a manifest is there already, nothing is selected, the number of shards does not
            fit or two objects share an id.
    """
    if is_built(out) and not force:
        if companions is None:
            companions = summary.get("source") in COMPANION_SOURCES
        raise already_built(out, str(summary.get("dataset")), companions=companions)
    _check_selection(out, rows, shards)
    hashes = write_shards(out, rows, columns=columns or COLUMNS, shards=shards, key="object_id")
    for name, table in (private_tables or {}).items():
        write_csv(out / name, table, private=True)
    by_group = _totals_by_group(rows)
    full = {
        "schema": SCHEMA,
        **summary,
        "shards": shards,
        "objects": len(rows),
        "files": sum(int(row["files"]) for row in rows),
        "bytes": sum(int(row["bytes"] or 0) for row in rows),
        "by_group": dict(sorted(by_group.items())),
        "licences": sorted({str(row["licence"]) for row in rows if row.get("licence")}),
        "shard_sha256": hashes,
    }
    write_json(out / "summary.json", full)
    return full


def _check_selection(out: Path, rows: list[dict[str, Any]], shards: int) -> None:
    """Refuse an empty selection, a number of shards that does not fit and a repeated id."""
    if not rows:
        raise RadgetError(f"nothing selected for {out}")
    if shards < 1 or shards > len(rows):
        raise RadgetError(
            f"{len(rows)} objects selected but {shards} shards asked for; use 1 to {len(rows)}"
        )
    ids = [row["object_id"] for row in rows]
    if len(set(ids)) != len(ids):
        raise RadgetError("duplicate object ids in the manifest")


def _totals_by_group(rows: list[dict[str, Any]]) -> dict[str, dict[str, int]]:
    """Objects, files and bytes of each group."""
    by_group: dict[str, dict[str, int]] = {}
    for row in rows:
        group = by_group.setdefault(str(row["group"]), {"objects": 0, "files": 0, "bytes": 0})
        group["objects"] += 1
        group["files"] += int(row["files"])
        group["bytes"] += int(row["bytes"] or 0)
    return by_group


def write_csv(path: Path, rows: list[dict[str, Any]], private: bool = False) -> None:
    """Write dicts as CSV, with the columns of the first one. Mode 600 when private."""
    fields = list(rows[0]) if rows else ["empty"]
    buffer = io.StringIO()
    writer = csv.DictWriter(buffer, fieldnames=fields)
    writer.writeheader()
    writer.writerows(rows)
    write_text(path, buffer.getvalue(), private=private)


# ----------------------------------------------------------------------
# Reading and checking
# ----------------------------------------------------------------------


def read_csv(path: Path) -> list[dict[str, str]]:
    """The rows of a CSV file, as dicts."""
    with open(path, newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def is_built(manifest_dir: Path) -> bool:
    """Whether a manifest has been built in this folder."""
    return (manifest_dir / "summary.json").exists()


def read_summary(mdir: Path) -> dict[str, Any]:
    """The summary.json of a manifest folder.

    Raises:
        RadgetError: there is no manifest there yet.
    """
    path = mdir / "summary.json"
    if not path.exists():
        raise RadgetError(f"no manifest at {mdir}: build it first (radget manifest)")
    summary: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    return summary


def is_idc(summary: dict[str, Any]) -> bool:
    """Whether a manifest is in the IDC format."""
    return "idc_data_version" in summary and "schema" not in summary


def release_of(summary: dict[str, Any]) -> str:
    """The release a manifest was built for. An IDC one calls it its IDC data version."""
    release: str = summary["idc_data_version"] if is_idc(summary) else summary["release"]
    return release


def source_of(summary: dict[str, Any]) -> str:
    """The source a manifest was built from. IDC manifests do not name theirs."""
    source: str = "idc" if is_idc(summary) else summary["source"]
    return source


def id_column(summary: dict[str, Any]) -> str:
    """The shard column that holds the object id."""
    return "crdc_series_uuid" if is_idc(summary) else "object_id"


def accession(summary: dict[str, Any]) -> str:
    """What the manifest lists (a collection, a record, a project), or "" when unsaid."""
    return str(summary.get("collection" if is_idc(summary) else "accession") or "")


def check_shards(mdir: Path, summary: dict[str, Any]) -> list[Path]:
    """The shard files, once shown to be exactly those that summary.json lists, unchanged.

    Raises:
        IntegrityError: a shard is missing, extra or changed.
    """
    shards = sorted(mdir.glob("shard_*.csv"))
    if sorted(shard.name for shard in shards) != sorted(summary["shard_sha256"]):
        raise IntegrityError("shard files on disk differ from the list in summary.json")
    bad = [shard.name for shard in shards if sha256(shard) != summary["shard_sha256"][shard.name]]
    if bad:
        raise IntegrityError(f"shard files changed since the manifest was built: {bad}")
    return shards


def check_shard(shard: Path, summary: dict[str, Any]) -> None:
    """Raise IntegrityError unless one shard matches its sha256 in summary.json."""
    if summary["shard_sha256"].get(shard.name) != sha256(shard):
        raise IntegrityError(
            f"{shard} does not match the sha256 in summary.json; "
            "rebuild the manifest, don't edit it"
        )


def rows(mdir: Path, summary: dict[str, Any]) -> Iterator[dict[str, str]]:
    """Every row of every shard, after the shards are checked."""
    for shard in check_shards(mdir, summary):
        yield from read_csv(shard)


def latest(source_dir: Path) -> Path | None:
    """The most recently built manifest under manifests/<source>/, or None."""
    built = [
        (read_summary(path.parent).get("created_utc", ""), path.parent)
        for path in source_dir.glob("*/summary.json")
    ]
    if not built:
        return None
    _, newest = max(built)
    return newest
