"""DATASET.json, the dataset card: what was fetched, from where, under which licence, and when.

The card holds no identifiers, only counts, so it can be shared. It is rewritten (atomically) after a
manifest build, a download task and a verification. It records the configuration it was written under:
the sha256 of the registry file and of the dataset's own settings.
"""

from __future__ import annotations

import dataclasses
import hashlib
import json
from pathlib import Path
from typing import Any

from radget import manifests, provenance
from radget.hashing import sha256
from radget.layout import Paths
from radget.registry import Dataset

SCHEMA = "radget.dataset/1"


def _manifests(ds: Dataset, paths: Paths) -> list[Path]:
    if ds.layout == "legacy_nlst":
        mdir = paths.manifest_dir(ds.source, ds.release)
        return [mdir] if (mdir / "summary.json").exists() else []
    return sorted(p.parent for p in paths.manifests.glob("*/*/summary.json"))


def _release(summary: dict[str, Any]) -> str:
    return str(summary["idc_data_version"] if manifests.is_idc(summary) else summary["release"])


def _groups(summary: dict[str, Any]) -> dict[str, dict[str, Any]]:
    out = {}
    for g, v in summary.get("by_group", {}).items():
        if manifests.is_idc(summary):
            out[g] = {"objects": v["series"], "files": v["files"], "size_TB": v["size_TB"]}
            if "bytes" in v:  # older manifests (NLST's of 2026-11-16) have size_TB only
                out[g]["bytes"] = v["bytes"]
        else:
            out[g] = {"objects": v["objects"], "files": v["files"], "bytes": v["bytes"]}
    return out


# Settings added to the registry after 0.1.0. While unset they are left out of the digest, so an entry that
# does not use them keeps the digest recorded in the cards written before they existed.
LATER = {
    "dataset": ("confirm", "not_fetched"),
    "groups": ("files", "packages"),
    "companions": ("origin", "file_name", "sha256", "bytes", "confirm", "files", "patterns", "packages"),
}


def _unset(value: object) -> bool:
    return value in ("", 0, ()) and not isinstance(value, bool)


def dataset_sha256(ds: Dataset) -> str:
    """sha256 of the dataset's settings (everything in its registry entry; not the cohort root)."""
    fields = {k: v for k, v in dataclasses.asdict(ds).items() if k not in ("default_root", "registry_sha256")}
    for key in LATER["dataset"]:
        if _unset(fields.get(key)):
            del fields[key]
    for part in ("groups", "companions"):
        fields[part] = tuple(
            {k: v for k, v in item.items() if not (k in LATER[part] and _unset(v))} for item in fields[part]
        )
    return hashlib.sha256(json.dumps(fields, sort_keys=True, default=str).encode()).hexdigest()


def read(paths: Paths) -> dict[str, Any]:
    """The card on disk, or an empty dict."""
    return json.loads(paths.card.read_text()) if paths.card.exists() else {}


def write(
    ds: Dataset,
    paths: Paths,
    *,
    images: Path | None = None,
    retrieved_utc: str | None = None,
    verification: dict[str, Any] | None = None,
    confirmation: tuple[str, dict[str, str]] | None = None,
) -> dict[str, Any]:
    """Rewrite DATASET.json from the registry entry and the manifests on disk.

    Args:
        ds: the dataset.
        paths: its folders.
        images: the images manifest that downloads use, whose release and groups the card shows (default, and
            when it is not built: the most recently built manifest of the dataset's source).
        retrieved_utc: when the last object was placed, set by a verification that passed.
        verification: the latest verification summary to record.
        confirmation: (what, {terms, confirmed_utc}): a user's confirmation of restrictive or unclear terms,
            kept with the earlier ones.

    Returns:
        The card as written.
    """
    old = read(paths)
    confirmations = dict(old.get("licence_confirmations") or {})
    if confirmation is not None:
        confirmations[confirmation[0]] = confirmation[1]
    found: list[dict[str, Any]] = []
    own: dict[Path, dict[str, Any]] = {}  # the manifests of the dataset's own source
    for mdir in _manifests(ds, paths):
        summary = manifests.read_summary(mdir)
        source = "idc" if manifests.is_idc(summary) else summary["source"]
        base = paths.dataset_dir or paths.manifests
        found.append(
            {
                "source": source,
                "release": _release(summary),
                "path": str(mdir.relative_to(base)) if mdir.is_relative_to(base) else str(mdir),
                "summary_sha256": sha256(mdir / "summary.json"),
                "created_utc": summary["created_utc"],
                "objects": summary.get("series", summary.get("objects")),
            }
        )
        if source == ds.source:
            own[mdir] = summary
    used = images if images in own else max(own, key=lambda m: (own[m]["created_utc"], m), default=None)
    card = {
        "schema": SCHEMA,
        "dataset_id": ds.dataset_id,
        "title": ds.title,
        "source": ds.source,
        "accession": ds.accession,
        "release": _release(own[used]) if used is not None else ds.release or None,
        "layout": ds.layout,
        "retrieved_utc": retrieved_utc or old.get("retrieved_utc"),
        "licence": ds.licence,
        "licence_terms_to_confirm": ds.confirm or None,
        "licence_confirmations": confirmations,
        "citation": ds.citation,
        "dois": list(ds.dois),
        "pubmed": list(ds.papers),
        "not_fetched": list(ds.not_fetched),
        "groups": _groups(own[used]) if used is not None else {},
        "manifests": found,
        "companions": [
            {
                "source": c.source,
                "accession": c.accession,
                "title": c.title,
                "licence": c.licence,
                "citation": c.citation,
                "dois": list(c.dois),
                **({"origin": c.origin} if c.origin else {}),
            }
            for c in ds.companions
        ],
        "last_verification": verification or old.get("last_verification"),
        "registry_sha256": ds.registry_sha256 or None,
        "dataset_entry_sha256": dataset_sha256(ds),
        "radget_version": provenance.radget_version(),
        "radget_commit": provenance.repo_commit(),
        "updated_utc": provenance.utc_now(),
    }
    provenance.write_json(paths.card, card)
    return card
