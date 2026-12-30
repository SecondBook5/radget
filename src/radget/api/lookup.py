"""The Python API's lookups: search, find, info, list and cite.

None of them downloads a dataset's files. Arguments that many of them take, such as config and
out, are described in radget.api.
"""

from __future__ import annotations

import shlex
from pathlib import Path
from typing import Any

from radget import registry
from radget.citations import cite as cite_text
from radget.cohort import card, dataset_manifests, pipeline
from radget.cohort.layout import Paths
from radget.discovery import catalog, facts_filter
from radget.discovery.annotation_search import Found
from radget.discovery.annotation_search import collections as find_collections
from radget.discovery.annotation_search import notes as find_notes
from radget.discovery.annotation_search import search as find_search
from radget.discovery.words import Query
from radget.discovery.words import read as read_words
from radget.errors import RadgetError
from radget.output import PathLike, configure, log, note, save, table
from radget.registry import Companion, Dataset


def as_list(value: str | list[str] | None) -> list[str]:
    """One name or many, as a list."""
    return [value] if isinstance(value, str) else list(value or [])


def _registered(names: str | list[str], config: PathLike) -> list[Dataset]:
    """The registered datasets of one id or a list of ids."""
    return registry.get_all(as_list(names), config)


# ----------------------------------------------------------------------
# Search and find
# ----------------------------------------------------------------------


def search(
    keywords: str | list[str] | None = None,
    modality: str | None = None,
    region: str | None = None,
    source: str | None = None,
    verified: bool = False,
    andor: str = "or",
    limit: int | None = None,
    disease: str | None = None,
    endpoint: str | None = None,
    annotation: str | None = None,
    phase: str | None = None,
    min_patients: int | None = None,
    access: str | None = None,
    clinical: bool = False,
    molecular: bool = False,
    pathology: bool = False,
    longitudinal: bool = False,
    config: PathLike = None,
    json: bool = False,
    out: PathLike = None,
    verbose: bool = True,
) -> Any:
    """Search registered datasets and the bundled catalog of public radiology datasets.

    The arguments from disease to longitudinal read what each registered dataset is documented to
    hold. The catalog does not record it, so with any of them only registered datasets are found,
    and each row says how the dataset fits. config, json, out and verbose are described in
    radget.api.

    Args:
        keywords: one or more words matched in names, titles, summaries and MeSH terms.
        modality: CT, MR, PT, X-ray, US, NM, SM ...
        region: chest, brain, abdomen, pelvis, limbs ...
        source: only what radget can fetch from this source.
        verified: only catalog rows verified by the catalog's curators. Registered datasets
            always show.
        andor: "or" (any keyword) or "and" (all keywords).
        limit: at most this many rows.
        disease: a disease by any usual name. A wider term finds the narrower ones.
        endpoint: a documented outcome, such as OS, DFS or progression.
        annotation: a kind (mask, contour, box, point, score, dose, map) or a structure.
        phase: a contrast phase, such as arterial.
        min_patients: at least this many patients.
        access: open, terms (a licence to confirm) or request (only its owner gives it out).
        clinical: only datasets with clinical tables.
        molecular: only datasets with molecular companions.
        pathology: only datasets with slides.
        longitudinal: only datasets documented to follow patients over time.

    Returns:
        The matching rows, as a table.

    Raises:
        RadgetError: an argument is not valid.
    """
    configure(verbose)
    words = [keywords] if isinstance(keywords, str) else keywords
    pipeline.at_least(1, limit=limit, min_patients=min_patients)
    needs = facts_filter.Needs(
        disease=disease,
        endpoint=endpoint,
        annotation=annotation,
        phase=phase,
        min_patients=min_patients,
        access=access,
        clinical=clinical,
        molecular=molecular,
        pathology=pathology,
        longitudinal=longitudinal,
    )
    datasets = registry.load(config)
    if needs:
        facts_filter.check(needs)
        for unknown in facts_filter.undocumented(needs, datasets.values()):
            log(f"no registered dataset documents {unknown}")
        datasets = {k: ds for k, ds in datasets.items() if facts_filter.matches(ds, needs)}
    rows = catalog.search(
        datasets,
        keywords=words,
        modality=modality,
        region=region,
        source=source,
        verified=verified,
        andor=andor,
        limit=limit,
        registered_only=bool(needs),
    )
    if needs:
        rows = [row | facts_filter.described(datasets[row["radget_dataset"]]) for row in rows]
        log("only registered datasets: the literature catalog does not record these facts")
    message = f"{len(rows)} matches"
    if rows:
        message += f": {catalog.credit(rows)}"
    log(message)
    return table(rows, json, out)


def _print_reading(query: Query, found: Found) -> None:
    """Print how the words were read, and the caveats.

    Both are part of the answer, so they print even when quiet.
    """
    note("understood: " + " · ".join(query.understood))
    for caveat in (*query.notes, *find_notes(found, query)):
        note(f"note: {caveat}")


def find(
    words: str | list[str] | None = None,
    modality: str | None = None,
    method: str | None = None,
    age_min: float | None = None,
    age_max: float | None = None,
    sex: str | None = None,
    contrast: bool = False,
    collection: str | list[str] | None = None,
    registered: bool = False,
    exact: bool = False,
    andor: str = "or",
    limit: int | None = None,
    config: PathLike = None,
    json: bool = False,
    out: PathLike = None,
    verbose: bool = True,
) -> Any:
    """Find which IDC collections hold annotations of a structure.

    The search can be narrowed by method, age, sex, contrast and modality. It counts patients
    and series per collection, annotation kind, method and image modality, and gives the
    command that fetches them. The first run downloads IDC's annotation tables (about 8 MB).

    config, json and out are described in radget.api.

    Args:
        words: structure names or plain English ("pediatric CT with hand-drawn thymus
            contours"). With exact=True each item of a list is one phrase.
        modality: the modality of the annotated images: CT, MR, PT ...
        method: how the annotation was made: manual, semiautomatic or automatic.
        age_min: patients at least this many years old. An age filter leaves out patients with
            no usable age.
        age_max: patients at most this many years old.
        sex: F or M.
        contrast: only images whose series records a contrast agent or route in IDC. A record
            that says only none (NONE, W/O IV CONTRAST) does not count.
        collection: only these IDC collections. Case is ignored, and dashes and spaces count as
            underscores (Pediatric-CT-SEG is pediatric_ct_seg). A name IDC does not have stops
            the search.
        registered: only collections radget registers.
        exact: match the words as text inside IDC's own terms, with no synonyms and no reading
            of organ or kind.
        andor: "or" (any word) or "and" (every word in the same annotation series).
        limit: at most this many rows.
        verbose: print the count of matches. How the words were read and the caveats print
            either way.

    Returns:
        The matching rows, as a table.

    Raises:
        RadgetError: an argument or a collection is not valid.
    """
    configure(verbose)
    pipeline.at_least(1, limit=limit)
    query = read_words(
        as_list(words),
        exact=exact,
        andor=andor,
        modality=modality,
        method=method,
        age_min=age_min,
        age_max=age_max,
        sex=sex,
        contrast=contrast,
        collections=find_collections(as_list(collection)),
        registered=registered,
    )
    found = find_search(registry.load(config), query, limit)
    _print_reading(query, found)
    log(f"{len(found.rows)} matches")
    return table(found.rows, json, out)


# ----------------------------------------------------------------------
# Info, shell and list
# ----------------------------------------------------------------------


def _manifest_dir(ds: Dataset, paths: Paths, release: str | None) -> Path:
    """The folder of a release's images manifest, whether or not it is built."""
    try:
        return dataset_manifests.find_manifest(ds, paths, ds.source, release)
    except RadgetError:  # not built yet
        return paths.manifest_dir(ds.source, dataset_manifests.images_release(ds, release))


def _pinned_release(ds: Dataset) -> str | None:
    """The release the registry pins: IDC's data release, a sha256 or a Zenodo version."""
    return dataset_manifests.pinned_release(ds) or None


def _companion_record(companion: Companion) -> dict[str, Any]:
    """What info shows of one companion."""
    record: dict[str, Any] = {
        "source": companion.source,
        "accession": companion.accession,
        "title": companion.title,
        "licence": companion.licence,
    }
    if companion.origin:
        record["origin"] = companion.origin
        record["terms_to_confirm"] = companion.confirm or None
    elif companion.confirm:
        record["terms_to_confirm"] = companion.confirm
    return record


def _info_record(ds: Dataset, paths: Paths, release: str | None) -> dict[str, Any]:
    """The card of one dataset, as info returns it."""
    return {
        "dataset_id": ds.dataset_id,
        "title": ds.title,
        "summary": ds.summary,
        "source": ds.source,
        "accession": ds.accession,
        "release": _pinned_release(ds),
        "modalities": list(ds.modalities),
        "body_regions": list(ds.body_regions),
        "groups": ds.group_names,
        "download": list(ds.download),
        "not_fetched": list(ds.not_fetched),
        "documented": facts_filter.documented(ds),
        "shards": ds.shards,
        "licence": ds.licence,
        "licence_terms_to_confirm": ds.confirm or None,
        "citation": ds.citation,
        "dois": list(ds.dois),
        "pubmed": list(ds.papers),
        "layout": ds.layout,
        "companions": [_companion_record(companion) for companion in ds.companions],
        "paths": {**paths.as_dict(), "manifest_dir": str(_manifest_dir(ds, paths, release))},
        "card": card.read(paths) or None,
    }


def info(
    datasets: str | list[str],
    release: str | None = None,
    root: PathLike = None,
    data_root: PathLike = None,
    manifest_root: PathLike = None,
    config: PathLike = None,
    json: bool = False,
    out: PathLike = None,
    verbose: bool = True,
) -> Any:
    """The dataset card of one or more registered datasets.

    It gives the source, licence, citation, groups and folders. Once a dataset is downloaded,
    it also gives the counts recorded in DATASET.json.

    root, data_root, manifest_root, config, json, out and verbose are described in radget.api.

    Args:
        datasets: one or more registered dataset ids.
        release: the manifest release whose folder to show (default: the registry's).

    Returns:
        One record per dataset, as a table.

    Raises:
        RadgetError: a dataset is not registered.
    """
    configure(verbose)
    records = []
    for ds in _registered(datasets, config):
        _, paths = dataset_manifests.resolve(
            ds, root=root, data_root=data_root, manifest_root=manifest_root
        )
        records.append(_info_record(ds, paths, release))
    return table(records, json, out)


def shell(
    dataset: str,
    release: str | None = None,
    root: PathLike = None,
    data_root: PathLike = None,
    manifest_root: PathLike = None,
    config: PathLike = None,
) -> str:
    """A dataset's settings as KEY='value' lines, which the Slurm wrappers' config.sh evaluates.

    root, data_root, manifest_root and config are described in radget.api.

    Args:
        dataset: a registered dataset id.
        release: the manifest release whose folder to give (default: the registry's).

    Returns:
        One shell-quoted line per setting.

    Raises:
        RadgetError: the dataset is not registered.
    """
    ds = registry.get(dataset, config)
    _, paths = dataset_manifests.resolve(
        ds, root=root, data_root=data_root, manifest_root=manifest_root
    )
    values = {
        "COLL_ID": ds.dataset_id,
        "COLL_SOURCE": ds.source,
        "COLL_IDC_VERSION": ds.release,
        "COLL_DATA": str(paths.images),
        "COLL_MANIFEST_ROOT": str(paths.manifests),
        "COLL_LOGS": str(paths.logs),
        "COLL_GROUPS": ",".join(ds.download),
        "COLL_SHARDS": str(ds.shards),
        "COLL_LAYOUT": ds.layout,
        "COLL_MANIFEST": str(_manifest_dir(ds, paths, release)),
    }
    return "\n".join(f"{k}={shlex.quote(v)}" for k, v in values.items())


def _list_row(ds: Dataset) -> dict[str, Any]:
    return {
        "dataset_id": ds.dataset_id,
        "title": ds.title,
        "source": ds.source,
        "accession": ds.accession,
        "release": _pinned_release(ds),
        "download": list(ds.download),
        "licence": ds.licence,
        "companions": [f"{companion.source}:{companion.accession}" for companion in ds.companions],
        "layout": ds.layout,
    }


def list_(
    source: str | None = None,
    config: PathLike = None,
    json: bool = False,
    out: PathLike = None,
    verbose: bool = True,
) -> Any:
    """The registered datasets, one row each.

    config, json, out and verbose are described in radget.api.

    Args:
        source: only datasets of this source.

    Returns:
        The datasets, as a table.
    """
    configure(verbose)
    rows = [_list_row(ds) for ds in registry.load(config).values() if source in (None, ds.source)]
    return table(rows, json, out)


# ----------------------------------------------------------------------
# Cite
# ----------------------------------------------------------------------


def cite(
    datasets: str | list[str] | None = None,
    format: str = "text",
    config: PathLike = None,
    out: PathLike = None,
) -> str:
    """Citations and licences of datasets, their companions and source archives, then radget's.

    config is described in radget.api.

    Args:
        datasets: registered dataset ids. With none, or "radget", radget's own citation and the
            acknowledgement of gget.
        format: "text" or "bibtex".
        out: also save the text to this file.

    Returns:
        The citations as one string.

    Raises:
        RadgetError: a dataset is not registered.
    """
    names = [name for name in as_list(datasets) if name != "radget"]
    text = cite_text(_registered(names, config), format)
    if out:
        save(text, out)
    return text
