"""DATASET.json, the dataset card: what was fetched, from where, under which licence, and when.

The card holds counts and no identifiers, so it can be shared. It is rewritten (atomically) after a
manifest build, a download task and a verification. It records the sha256 of the registry file and
of the dataset's own settings, which show the configuration it was written under.
"""

from __future__ import annotations

import dataclasses
import hashlib
import json
from pathlib import Path
from typing import Any

from radget import provenance
from radget.cohort import manifests
from radget.cohort.layout import Paths
from radget.hashing import sha256
from radget.registry import Dataset

SCHEMA = "radget.dataset/1"


# ----------------------------------------------------------------------
# What the card is built from
# ----------------------------------------------------------------------


def _manifest_folders(ds: Dataset, paths: Paths) -> list[Path]:
    """The folders of the built manifests that the card lists."""
    if ds.layout == "legacy_nlst":
        manifest_dir = paths.manifest_dir(ds.source, ds.release)
        return [manifest_dir] if manifests.is_built(manifest_dir) else []
    found = paths.manifests.glob("*/*/summary.json")
    return sorted(summary_file.parent for summary_file in found)


def _groups(summary: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """The objects, files and size of each group of a manifest."""
    by_group = summary.get("by_group", {})
    if manifests.is_idc(summary):
        return {group: _idc_group(counts) for group, counts in by_group.items()}
    return {
        group: {
            "objects": counts["objects"],
            "files": counts["files"],
            "bytes": counts["bytes"],
        }
        for group, counts in by_group.items()
    }


def _idc_group(counts: dict[str, Any]) -> dict[str, Any]:
    """The counts of one group of an IDC manifest."""
    group = {
        "objects": counts["series"],
        "files": counts["files"],
        "size_TB": counts["size_TB"],
    }
    if "bytes" in counts:  # some manifests record size_TB only
        group["bytes"] = counts["bytes"]
    return group


# These settings are left out of the digest while they are unset. So a new setting in the registry
# format does not change the digest of an entry that does not use it.
OMITTED_WHEN_UNSET = {
    "dataset": ("confirm", "not_fetched"),
    "groups": ("files", "packages"),
    "companions": (
        "origin",
        "file_name",
        "sha256",
        "bytes",
        "confirm",
        "files",
        "patterns",
        "packages",
    ),
}


def _unset(value: object) -> bool:
    # False equals 0, but it is a setting
    return value in ("", 0, ()) and not isinstance(value, bool)


def dataset_sha256(ds: Dataset) -> str:
    """The sha256 of the dataset's registry entry. The cohort root is not part of it."""
    fields = {
        k: v
        for k, v in dataclasses.asdict(ds).items()
        if k not in ("default_root", "registry_sha256")
    }
    for key in OMITTED_WHEN_UNSET["dataset"]:
        if _unset(fields.get(key)):
            del fields[key]
    for part in ("groups", "companions"):
        fields[part] = tuple(
            {k: v for k, v in item.items() if not (k in OMITTED_WHEN_UNSET[part] and _unset(v))}
            for item in fields[part]
        )
    return hashlib.sha256(json.dumps(fields, sort_keys=True, default=str).encode()).hexdigest()


# ----------------------------------------------------------------------
# The card on disk
# ----------------------------------------------------------------------


def read(paths: Paths) -> dict[str, Any]:
    """The card on disk, or an empty dict."""
    return json.loads(paths.card.read_text(encoding="utf-8")) if paths.card.exists() else {}


def _built_manifests(
    ds: Dataset, paths: Paths
) -> tuple[list[dict[str, Any]], dict[Path, dict[str, Any]]]:
    """Every built manifest as the card lists it.

    Also returns the summaries of the manifests of the dataset's own source, by folder.
    """
    listed: list[dict[str, Any]] = []
    own: dict[Path, dict[str, Any]] = {}
    base = paths.dataset_dir or paths.manifests
    for manifest_dir in _manifest_folders(ds, paths):
        summary = manifests.read_summary(manifest_dir)
        source = manifests.source_of(summary)
        shown = manifest_dir
        if manifest_dir.is_relative_to(base):
            shown = manifest_dir.relative_to(base)
        listed.append(
            {
                "source": source,
                "release": str(manifests.release_of(summary)),
                "path": shown.as_posix(),
                "summary_sha256": sha256(manifest_dir / "summary.json"),
                "created_utc": summary["created_utc"],
                "objects": summary.get("series", summary.get("objects")),
            }
        )
        if source == ds.source:
            own[manifest_dir] = summary
    return listed, own


def _shown_manifest(images: Path | None, own: dict[Path, dict[str, Any]]) -> Path | None:
    """The manifest whose release and groups the card shows.

    That is images when it is built, else the newest of the dataset's source.
    """
    if images in own:
        return images
    return max(
        own, key=lambda manifest_dir: (own[manifest_dir]["created_utc"], manifest_dir), default=None
    )


def _companion_entries(ds: Dataset) -> list[dict[str, Any]]:
    """The companions as the card lists them."""
    return [
        {
            "source": companion.source,
            "accession": companion.accession,
            "title": companion.title,
            "licence": companion.licence,
            "citation": companion.citation,
            "dois": list(companion.dois),
            **({"origin": companion.origin} if companion.origin else {}),
        }
        for companion in ds.companions
    ]


def verification_record(
    reports: list[dict[str, Any]], *, deep: bool, passed: bool, left: dict[str, list[str]]
) -> dict[str, Any]:
    """What the card keeps of one verification."""
    return {
        "checked_utc": reports[0]["checked_utc"],
        "deep": deep,
        "passed": passed,
        "objects": {
            f"{report['source']}:{report['release']}": (
                f"{report['complete']}/{report['objects_expected']}"
            )
            for report in reports
        },
        **left,
    }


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
        images: the images manifest that downloads use, whose release and groups the card shows.
            When it is not given or not built, the card shows the newest manifest of the dataset's
            source.
        retrieved_utc: when the last object was placed. A verification that passed gives it.
        verification: the latest verification to record.
        confirmation: (subject, {terms, confirmed_utc}), a user's confirmation of restrictive or
            unclear terms. It is kept with the earlier ones.

    Returns:
        The card as written.
    """
    old = read(paths)
    confirmations = dict(old.get("licence_confirmations") or {})
    if confirmation is not None:
        subject, record = confirmation
        confirmations[subject] = record
    listed, own = _built_manifests(ds, paths)
    shown = _shown_manifest(images, own)
    summary = own[shown] if shown is not None else None
    card = {
        "schema": SCHEMA,
        "dataset_id": ds.dataset_id,
        "title": ds.title,
        "source": ds.source,
        "accession": ds.accession,
        "release": (
            str(manifests.release_of(summary)) if summary is not None else ds.release or None
        ),
        "layout": ds.layout,
        "retrieved_utc": retrieved_utc or old.get("retrieved_utc"),
        "licence": ds.licence,
        "licence_terms_to_confirm": ds.confirm or None,
        "licence_confirmations": confirmations,
        "citation": ds.citation,
        "dois": list(ds.dois),
        "pubmed": list(ds.papers),
        "not_fetched": list(ds.not_fetched),
        "groups": _groups(summary) if summary is not None else {},
        "manifests": listed,
        "companions": _companion_entries(ds),
        "last_verification": verification or old.get("last_verification"),
        "registry_sha256": ds.registry_sha256 or None,
        "dataset_entry_sha256": dataset_sha256(ds),
        "radget_version": provenance.radget_version(),
        "radget_commit": provenance.repo_commit(),
        "updated_utc": provenance.utc_now(),
    }
    provenance.write_json(paths.card, card)
    return card
