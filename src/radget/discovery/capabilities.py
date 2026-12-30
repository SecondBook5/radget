"""The capability matrix: what radget supports for each registered dataset, computed.

Every column is read from the registry or the source modules, so the matrix cannot say more than
the code does. The last three columns are records of real acquisitions (data/evidence.csv, the
output of `radget check --csv`): the day a maintainer built the manifest from the live service,
the groups whose smallest file was downloaded and matched, and the groups only listed. An empty
date means that nobody has recorded one.
"""

from __future__ import annotations

import csv
import functools
from importlib import resources
from typing import Any

from radget.discovery import diseases, facts_filter
from radget.registry import Annotation, Dataset

# What a downloaded file is compared with, beyond its size. Hosts of a hosted dataset are below.
CHECKED_AGAINST = {
    "idc": "size and file count of each series",
    "tcia": "size and file count of each series",
    "tcia_aspera": "size; sha256 recorded at download",
    "synapse": "published MD5",
    "direct": "sha256 pinned in the registry",
    "zenodo": "published MD5",
    "midrc": "published MD5",
    "authorized": "sha256 of the user's own copy",
}
HOST_CHECKS = {
    "huggingface": "published sha256 or git blob id",
    "github": "published git blob id",
    "zenodo": "published MD5",
    "https": "checksum pinned in the registry",
    "s3": "size and ETag; sha256 recorded at download",
}


@functools.cache
def evidence() -> dict[str, list[dict[str, str]]]:
    """The recorded checks of each dataset, a row per group."""
    text = resources.files("radget.data").joinpath("evidence.csv").read_text("utf-8")
    found: dict[str, list[dict[str, str]]] = {}
    for row in csv.DictReader(text.splitlines()):
        found.setdefault(row["dataset"], []).append(row)
    return found


def _checks(ds: Dataset) -> str:
    """What the dataset's files are checked against."""
    if ds.source == "hosted":
        hosts = dict.fromkeys(repository.host for repository in ds.repositories)
        return "; ".join(f"{host}: {HOST_CHECKS[host]}" for host in hosts)
    return CHECKED_AGAINST[ds.source]


def _annotation(annotation: Annotation) -> str:
    return f"{annotation.kind}: {', '.join(annotation.of)} ({annotation.made})"


def of(ds: Dataset) -> dict[str, Any]:
    """One row of the matrix."""
    facts = facts_filter.facts_of(ds)
    checked = evidence().get(ds.dataset_id, [])
    kinds = {annotation.kind for annotation in facts.annotations}
    return {
        "dataset": ds.dataset_id,
        "title": ds.title,
        "integration": "curated",
        "source": ds.source,
        "hosts": [repository.host for repository in ds.repositories],
        "access": ds.access,
        "automatic_download": ds.access != "request",
        "licence": ds.licence,
        "checked_against": _checks(ds),
        "diseases": diseases.names(facts.diseases),
        "body_regions": list(ds.body_regions),
        "modalities": list(ds.modalities),
        "counts": dict(facts.counts),
        "groups": list(ds.group_names),
        "default_groups": list(ds.download),
        "phases": list(facts.phases),
        "annotations": [_annotation(annotation) for annotation in facts.annotations]
        + [kind for kind in facts_filter.annotation_kinds(ds) if kind not in kinds],
        "clinical_files": facts_filter.clinical_files(ds),
        "clinical_categories": [category for category, _ in facts.variables],
        "endpoints": [
            endpoint.name + (f" (from {endpoint.origin})" if endpoint.time else "")
            for endpoint in facts.endpoints
        ],
        "molecular": [
            f"{companion.source}:{companion.accession}"
            for companion in ds.companions
            if companion.source in facts_filter.MOLECULAR
        ],
        "pathology": facts_filter.has_pathology(ds),
        "overlaps": [f"{r.dataset}: {r.kind} ({r.status})" for r in facts.related],
        "cautions": list(facts.cautions),
        "not_fetched": list(ds.not_fetched),
        "checked": max((row["date"] for row in checked), default=None),
        "downloads_checked": [row["group"] for row in checked if row["result"] == "ok"],
        "only_listed": [row["group"] for row in checked if row["result"] != "ok"],
    }
