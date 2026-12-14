"""radget find: which IDC collections annotate a structure, with counts of patients and series.

The counts come from one duckdb query (radget.discovery.annotation_sql) over the annotation
tables of the pinned idc-index-data release. The tables must be the ones radget's term table was
built from. Only counts leave the query: no patient, study or series identifier.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from difflib import get_close_matches
from typing import Any

from radget.discovery import vocabulary
from radget.discovery.annotation_sql import KEY, counting_query
from radget.discovery.words import Query
from radget.discovery.words import read as read_words
from radget.errors import RadgetError
from radget.registry import Dataset
from radget.sources import idc_tables

UNREGISTERED_RESULT = (
    "register it in datasets.toml first: radget fetches IDC analysis results only for registered "
    "datasets"
)
RTSTRUCT_NOTE = (
    "RTSTRUCT counts are structure sets that name the structure; some may hold no contour for it."
)
METHOD_NOTE = (
    "the method is recorded for the annotation series (the SEG or the structure set), not for "
    "each structure; series that do not say are unknown, never counted as manual."
)
PAIRS_NOTE = (
    "IDC lists a SEG's segment types and anatomic regions separately, so a lesion and its site "
    "are paired within the series, not proven to be the same segment."
)
CONTRAST_NOTE = (
    "contrast keeps images whose series records a contrast agent or route in IDC; images with no "
    "record, or whose record says only none (NONE, W/O IV CONTRAST and the like), are left out, "
    "though some were taken with contrast."
)


# ----------------------------------------------------------------------
# Search
# ----------------------------------------------------------------------


@dataclass(frozen=True)
class Found:
    """What a search found: the rows, and how many patients an age filter left out.

    A patient is left out by age when none of their matching series, in any row, has a usable age
    (one that is neither missing nor zero). age_unknown counts these patients, each once in each
    collection, among those who passed every other filter. age_unknown_collections counts their
    collections. Both are 0 without an age filter.
    """

    rows: list[dict[str, Any]]
    age_unknown: int = 0
    age_unknown_collections: int = 0


def search(datasets: dict[str, Dataset], query: Query, limit: int | None = None) -> Found:
    """Count the IDC annotations that satisfy the query, most patients first.

    Args:
        datasets: the registry, which names the dataset that fetches a row.
        query: what to search for. With query.registered, only the rows radget's registry fetches
            are kept, and only registered collections count towards the patients left out by age.
        limit: at most this many rows.

    Returns:
        One row per collection, analysis result, annotation kind, method and image modality (KEY),
        with the patients an age filter left out.

    Raises:
        RadgetError: one of IDC's annotation tables could not be fetched, or it is not the one
            radget's term table was built from.
    """
    client = idc_tables.client()
    fetch_annotation_tables(client)
    vocabulary.check_idc_tables(idc_tables.table_files(client, idc_tables.ANNOTATION_TABLES))
    counted = client.sql_query(counting_query(query)).to_dict("records")
    by_collection = _idc_datasets(datasets)
    rows = [
        _row(record, query, by_collection.get(record["collection_id"]))
        for record in counted
        if not record["whole_collection"]
    ]
    if query.registered:
        rows = [row for row in rows if row["radget_dataset"] is not None]
    rows.sort(key=lambda row: (-row["patients"], *(row[k] or "" for k in KEY)))
    patients, collection_count = _left_out_by_age(counted, query, by_collection)
    return Found(
        rows if limit is None else rows[:limit],
        age_unknown=patients,
        age_unknown_collections=collection_count,
    )


def fetch_annotation_tables(client: Any) -> None:
    """Download IDC's annotation tables, and refuse to go on when one did not arrive."""
    for name in idc_tables.ANNOTATION_TABLES:
        client.fetch_index(name)
    check_arrived(client)


def check_arrived(c: Any) -> None:
    """Refuse to go on when an annotation table cannot be queried by name.

    idc-index's IDCClient.fetch_index only logs a failed download and returns, so this asks for
    each table.
    """
    import duckdb

    for name in idc_tables.ANNOTATION_TABLES:
        try:
            c.sql_query(f"SELECT 1 FROM {name} LIMIT 0")
        except duckdb.Error as e:
            first = str(e).partition("\n")[0]
            raise RadgetError(
                f"could not fetch IDC's {name} ({first}): run radget find once with network "
                "access; later runs use the cached copy"
            ) from e


def _idc_datasets(datasets: dict[str, Dataset]) -> dict[str, Dataset]:
    """The first registered IDC dataset of each collection."""
    by_collection: dict[str, Dataset] = {}
    for dataset in datasets.values():
        if dataset.source == "idc":
            by_collection.setdefault(dataset.accession, dataset)
    return by_collection


def _left_out_by_age(
    counted: list[dict[str, Any]], query: Query, registered: dict[str, Dataset]
) -> tuple[int, int]:
    """The values of Found.age_unknown and Found.age_unknown_collections.

    The query gives them in its whole_collection rows, one per collection.
    """
    if not query.filters_by_age:
        return 0, 0
    unknown = [
        int(record["age_unknown"])
        for record in counted
        if record["whole_collection"]
        and record["age_unknown"]
        and (not query.registered or record["collection_id"] in registered)
    ]
    return sum(unknown), len(unknown)


# ----------------------------------------------------------------------
# Output rows
# ----------------------------------------------------------------------


def _row(counted: dict[str, Any], query: Query, ds: Dataset | None) -> dict[str, Any]:
    """An output row from a row of the query, with the registered dataset of its collection."""
    text = {k: counted[k] if isinstance(counted[k], str) else None for k in KEY}
    row: dict[str, Any] = {
        **text,
        "matched_terms": [str(term) for term in counted["matched_terms"]],
        "patients": int(counted["patients"]),
        "annotation_series": int(counted["annotation_series"]),
        "image_series": int(counted["image_series"]),
        "gb": round(float(counted["mb"]) / 1000, 2),
    }
    if query.filters_by_age:
        row["age_unknown"] = int(counted["age_unknown"])
    row["licence"] = "; ".join(str(licence) for licence in counted["licences"])
    groups = _groups(ds, text) if ds is not None else None
    row["radget_dataset"] = ds.dataset_id if ds is not None and groups else None
    row["radget_groups"] = groups or []
    row["fetch"] = _fetch(text, ds, groups)
    return row


def _groups(ds: Dataset, row: dict[str, str | None]) -> list[str] | None:
    """The dataset's groups that fetch the row's annotations and images; None if one is missing.

    The annotations' group comes first. It holds the row's analysis result or, for the collection's
    own annotations, their modality (SEG or RTSTRUCT). The images' group holds the image modality.
    """
    names = [_group(ds, result=row["analysis_result_id"], modality=row["annotation"])]
    if row["image_modality"]:
        names.append(_group(ds, result=None, modality=row["image_modality"]))
    if None in names:
        return None
    return list(dict.fromkeys(name for name in names if name))


def _group(ds: Dataset, *, result: str | None, modality: str | None) -> str | None:
    """The group that holds the analysis result or, without one, the modality's series."""
    return next((group.name for group in ds.groups if group.holds(modality, result)), None)


def _fetch(row: dict[str, str | None], ds: Dataset | None, groups: list[str] | None) -> str:
    """The commands that fetch the row's series with radget, or what to do first.

    The command never has --force: pasted for a dataset that has a manifest, it would replace the
    manifest with one of these groups only.
    """
    if ds is not None and groups:
        return (
            f"radget manifest {ds.dataset_id} -g {','.join(groups)} && "
            f"radget download {ds.dataset_id}"
        )
    if row["analysis_result_id"]:
        return UNREGISTERED_RESULT
    kinds = [kind.lower() for kind in (row["annotation"], row["image_modality"]) if kind]
    return f"radget idc {row['collection_id']} --download -g {','.join(kinds)}"


# ----------------------------------------------------------------------
# Collections named and caveats
# ----------------------------------------------------------------------


def collections(values: Iterable[str]) -> tuple[str, ...]:
    """IDC's id of each collection named.

    Names are matched ignoring case, with dashes and spaces read as underscores: TCIA's
    Pediatric-CT-SEG is IDC's pediatric_ct_seg.

    Args:
        values: the names the user gave.

    Returns:
        The ids, each once, in the order given.

    Raises:
        RadgetError: a value names no collection of IDC's index. The error gives the closest ids
            and, for a value that radget find reads as a word, says that the words go before
            --collection, which takes every value after it.
    """
    wanted = list(values)
    if not wanted:
        return ()
    ids = idc_tables.client().sql_query('SELECT DISTINCT collection_id FROM "index"')[
        "collection_id"
    ]
    by_key = {
        _collection_key(collection_id): collection_id
        for collection_id in ids
        if isinstance(collection_id, str)
    }
    unknown = [value for value in wanted if _collection_key(value) not in by_key]
    if unknown:
        raise _unknown_collections(unknown, by_key)
    return tuple(dict.fromkeys(by_key[_collection_key(value)] for value in wanted))


def _unknown_collections(unknown: list[str], by_key: dict[str, str]) -> RadgetError:
    """The error that names every value that is no collection; by_key holds IDC's ids."""
    said = []
    for value in unknown:
        close = get_close_matches(_collection_key(value), by_key, n=3, cutoff=0.6)
        closest = f" (closest: {', '.join(by_key[key] for key in close)})" if close else ""
        said.append(f"{value!r}{closest}")
    message = f"IDC has no collection {', '.join(said)}"
    if read := [repr(value) for value in unknown if _is_word(value)]:
        are = "is a word" if len(read) == 1 else "are words"
        message += (
            f"; {', '.join(read)} {are} radget find reads: give the words before --collection, "
            "which takes every value after it"
        )
    return RadgetError(message)


def _collection_key(value: str) -> str:
    """A collection's name as collections() compares it."""
    return value.strip().lower().replace("-", "_").replace(" ", "_")


def _is_word(value: str) -> bool:
    """Whether radget find reads the value as words."""
    try:
        read_words([value])
    except RadgetError:
        return False
    return True


def notes(found: Found, query: Query) -> list[str]:
    """The caveats that apply to what this query found, for stderr."""
    caveats = []
    if query.clauses and any(row["annotation"] == "RTSTRUCT" for row in found.rows):
        caveats.append(RTSTRUCT_NOTE)
    if query.method:
        caveats.append(METHOD_NOTE)
    if any(clause.seg_pairs for clause in query.clauses):
        caveats.append(PAIRS_NOTE)
    if query.contrast:
        caveats.append(CONTRAST_NOTE)
    if query.filters_by_age and found.age_unknown:
        caveats.append(_age_note(found.age_unknown, found.age_unknown_collections))
    return caveats


def _age_note(patients: int, collection_count: int) -> str:
    """The caveat that an age filter left out patients with no usable age."""
    if patients == 1:
        noun, have, were = "patient", "has", "was"
    else:
        noun, have, were = "patients", "have", "were"
    place = "collection" if collection_count == 1 else "collections"
    return (
        f"age filter: {patients:,} {noun} in {collection_count} {place} {have} no usable age "
        f"(missing, or recorded as zero) and {were} left out"
    )
