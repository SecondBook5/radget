"""Manifests: shard CSVs plus summary.json with the sha256 of every shard, the same for every source.

A manifest is built once per dataset, source and release, and is never edited: the downloader and the
verifier refuse a shard whose sha256 differs from summary.json. Shard CSVs map object folders to private
identifiers (PatientID and the like), so they are written mode 600 and never leave the cluster.

IDC manifests keep the exact format of the manifests that downloaded NLST (their own columns, and no
schema key in summary.json). Manifests of the other sources share the columns below.
"""

from __future__ import annotations

import csv
import io
import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

from radget.errors import IntegrityError, RadgetError
from radget.hashing import sha256
from radget.provenance import write_json, write_text
from radget.registry import COMPANION_SOURCES

SCHEMA = "radget.manifest/1"
# Columns of every non-IDC manifest. files/bytes are what the object folder must hold; md5 and sha256
# are the provider's checksum or the pinned one (empty when the provider gives none: the download then
# records sha256 in the ledger, and verification checks against that).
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


def shard_name(k: int) -> str:
    """shard_NNN.csv."""
    return f"shard_{k:03d}.csv"


def write_shards(out: Path, rows: list[dict[str, Any]], columns: list[str], shards: int, key: str) -> dict[str, str]:
    """Write rows round-robin into shard CSVs sorted by key; returns {shard file: sha256}.

    Old shard files in the folder are removed first, so a rebuild leaves no stale shard behind.
    """
    import pandas as pd

    out.mkdir(parents=True, exist_ok=True)
    for old in out.glob("shard_*.csv"):
        old.unlink()
    df = pd.DataFrame(rows, columns=columns).sort_values(key).reset_index(drop=True)
    df["_shard"] = df.index % shards
    hashes = {}
    for k, part in df.groupby("_shard"):
        path = out / shard_name(int(k))
        write_text(path, part[columns].to_csv(index=False), private=True)
        hashes[path.name] = sha256(path)
    return hashes


def write_summary(out: Path, summary: dict[str, Any]) -> None:
    """Write summary.json (indent 2, trailing newline), the format the IDC manifests always had."""
    (out / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")


def already_built(out: Path, dataset_id: str, *, companions: bool = False) -> RadgetError:
    """The error for a manifest that exists: what downloads what it lists, and what --force would do to it."""
    options, replaced = (" --companions", "a new one") if companions else ("", "one of only the groups now asked for")
    return RadgetError(
        f"{out}/summary.json exists: `radget download {dataset_id}{options}` fetches what it lists; --force REPLACES "
        f"it with {replaced} (files already downloaded stay)"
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
        summary: fields that describe the build; counts and shard hashes are added here.
        columns: shard columns (COLUMNS plus source-specific private columns).
        force: replace an existing manifest in the same folder.
        private_tables: extra CSVs written mode 600 next to the shards, by file name.
        companions: whether these are companions, for a source that can also be a dataset's images (default:
            whether the source is a companion source).

    Returns:
        The summary as written.
    """
    if (out / "summary.json").exists() and not force:
        if companions is None:
            companions = summary.get("source") in COMPANION_SOURCES
        raise already_built(out, str(summary.get("dataset")), companions=companions)
    if not rows:
        raise RadgetError(f"nothing selected for {out}")
    if shards < 1 or shards > len(rows):
        raise RadgetError(f"{len(rows)} objects selected but {shards} shards asked for; use 1 to {len(rows)}")
    ids = [r["object_id"] for r in rows]
    if len(set(ids)) != len(ids):
        raise RadgetError("duplicate object ids in the manifest")
    cols = columns or COLUMNS
    hashes = write_shards(out, rows, cols, shards, "object_id")
    for name, table in (private_tables or {}).items():
        write_csv(out / name, table, private=True)
    by_group: dict[str, dict[str, int]] = {}
    for r in rows:
        g = by_group.setdefault(str(r["group"]), {"objects": 0, "files": 0, "bytes": 0})
        g["objects"] += 1
        g["files"] += int(r["files"])
        g["bytes"] += int(r["bytes"] or 0)
    full = {
        "schema": SCHEMA,
        **summary,
        "shards": shards,
        "objects": len(rows),
        "files": sum(int(r["files"]) for r in rows),
        "bytes": sum(int(r["bytes"] or 0) for r in rows),
        "by_group": dict(sorted(by_group.items())),
        "licences": sorted({str(r["licence"]) for r in rows if r.get("licence")}),
        "shard_sha256": hashes,
    }
    write_json(out / "summary.json", full)
    return full


def write_csv(path: Path, rows: list[dict[str, Any]], private: bool = False) -> None:
    """Write a list of dicts as CSV (columns from the first row); mode 600 when private."""
    fields = list(rows[0]) if rows else ["empty"]
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=fields)
    w.writeheader()
    w.writerows(rows)
    write_text(path, buf.getvalue(), private=private)


def read_csv(path: Path) -> list[dict[str, str]]:
    """Read a CSV into a list of dicts."""
    with open(path, newline="") as fh:
        return list(csv.DictReader(fh))


def read_summary(mdir: Path) -> dict[str, Any]:
    """summary.json of a manifest folder.

    Raises:
        RadgetError: there is no manifest there yet.
    """
    path = mdir / "summary.json"
    if not path.exists():
        raise RadgetError(f"no manifest at {mdir}: build it first (radget manifest)")
    data: dict[str, Any] = json.loads(path.read_text())
    return data


def is_idc(summary: dict[str, Any]) -> bool:
    """True for a manifest in the IDC format (the one NLST was downloaded with)."""
    return "idc_data_version" in summary and "schema" not in summary


def accession(summary: dict[str, Any]) -> str:
    """The accession the manifest lists ("" when it does not say): a collection, a record, a project."""
    return str(summary.get("collection" if is_idc(summary) else "accession") or "")


def check_shards(mdir: Path, summary: dict[str, Any]) -> list[Path]:
    """The shard files, after checking that they are exactly those summary.json lists, unchanged.

    Raises:
        IntegrityError: a shard is missing, extra or changed.
    """
    shards = sorted(mdir.glob("shard_*.csv"))
    if sorted(p.name for p in shards) != sorted(summary["shard_sha256"]):
        raise IntegrityError("shard files on disk differ from the list in summary.json")
    bad = [p.name for p in shards if sha256(p) != summary["shard_sha256"][p.name]]
    if bad:
        raise IntegrityError(f"shard files changed since the manifest was built: {bad}")
    return shards


def check_shard(shard: Path, summary: dict[str, Any]) -> None:
    """Raise IntegrityError unless one shard matches its sha256 in summary.json."""
    if summary["shard_sha256"].get(shard.name) != sha256(shard):
        raise IntegrityError(f"{shard} does not match the sha256 in summary.json; rebuild the manifest, don't edit it")


def rows(mdir: Path, summary: dict[str, Any]) -> Iterator[dict[str, str]]:
    """Every row of every (checked) shard."""
    for shard in check_shards(mdir, summary):
        yield from read_csv(shard)


def latest(source_dir: Path) -> Path | None:
    """The most recently built manifest under manifests/<source>/, or None."""
    built = [(read_summary(p.parent).get("created_utc", ""), p.parent) for p in source_dir.glob("*/summary.json")]
    return max(built)[1] if built else None
