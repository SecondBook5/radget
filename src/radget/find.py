"""radget find: which IDC collections hold annotations of a structure, with counts of patients and series.

One duckdb query over idc-index's `index` and IDC's annotation tables (seg_index, rtstruct_index, contrast_index),
fetched from the pinned idc-index-data release and checked against the release radget's term table was built from.
Each SEG series (with the image series it segments) and each RTSTRUCT series (with the image series it references)
is tested against the query's clauses and filters; the series that pass are counted per collection, analysis
result, annotation kind, method and image modality. Registered datasets are joined in Python.

Filters, besides the structures named:

- Method: from the SEG's AlgorithmType or the structure set's ROIGenerationAlgorithms, which IDC records per
  annotation series, not per structure. A series that does not say is "unknown", never manual.
- Age and sex: the annotated image's PatientAge (DICOM AS: nnnY, nnnM, nnnW or nnnD) and PatientSex. A zero age is
  unknown, as is anything else: IDC's adult trials and phantoms carry "000Y" where the age was removed. With an
  age filter only series whose image has a known age within it are counted; a row's `age_unknown` counts its
  patients with no known age on any series that passed the other filters, and Found.age_unknown those of every
  collection, rows that vanish included.
- Contrast: the image series records contrast in contrast_index, in a value other than one of NO_CONTRAST. A series
  whose record says only none is left out, though IDC v25 has arterial-phase series among them; so is an image
  with no record.

Counts only: no patient, study or series identifier leaves the query.
"""

from __future__ import annotations

import math
from collections.abc import Iterable
from dataclasses import dataclass
from difflib import get_close_matches
from typing import Any

from radget import terms
from radget.catalog import MODALITY_ALIASES
from radget.errors import RadgetError
from radget.registry import Dataset
from radget.sources import idc
from radget.words import Clause, Query
from radget.words import read as read_words

KEY = ("collection_id", "analysis_result_id", "annotation", "method", "image_modality")
# DICOM AS: the unit of a PatientAge, and how many of it make a year
AGE_UNITS = {"Y": 1, "M": 12, "W": 52.1775, "D": 365.25}
UNREGISTERED_RESULT = (
    "register it in datasets.toml first: radget fetches IDC analysis results only for registered datasets"
)
RTSTRUCT_NOTE = "RTSTRUCT counts are structure sets that name the structure; some may hold no contour for it."
METHOD_NOTE = (
    "the method is recorded for the annotation series (the SEG or the structure set), not for each structure; "
    "series that do not say are unknown, never counted as manual."
)
PAIRS_NOTE = (
    "IDC lists a SEG's segment types and anatomic regions separately, so a lesion and its site are paired within "
    "the series, not proven to be the same segment."
)
CONTRAST_NOTE = (
    "contrast keeps images whose series records a contrast agent or route in IDC; images with no record, or whose "
    "record says only none (NONE, W/O IV CONTRAST and the like), are left out, though some were taken with contrast."
)
# The values of contrast_index (ContrastBolusAgent, ContrastBolusIngredient, ContrastBolusRoute) that say no agent was
# given or none was recorded, upper-cased with runs of spaces as one, as IDC v25 holds them: NONE (written NONE, None,
# none), NO, NO ENTRY, W/O IV CONTRAST in three spellings, C-. A series whose values are all among them is not
# counted as contrast. In v25 that is 692 series, all with NONE, W/O IV CONTRAST or C- and no route; NO and NO ENTRY
# come only with the route IV (NO mostly on dynamic contrast-enhanced breast MR series), and stay. Not listed:
# "No    Gd(DTPA)", which names an agent (on post-gadolinium series), and 0 and NAC, which do not say none.
NO_CONTRAST = ("NONE", "NO", "NO ENTRY", "W/O IV CONTRAST", "W/O_IV_CONTRAST", "W/O_IV_CONTRASST", "C-")
CONTRAST_FIELDS = ("ContrastBolusAgent", "ContrastBolusIngredient", "ContrastBolusRoute")
NO_TERMS = "[]::VARCHAR[]"


@dataclass(frozen=True)
class Found:
    """What a search found: the rows, and with an age filter the patients it left out for want of a usable age.

    age_unknown counts the (collection, patient) pairs that passed every other filter but have no usable age (missing
    or zero) on any of their matching series, in any row, kept or not; age_unknown_collections the collections they
    are in. Both are 0 without an age filter.
    """

    rows: list[dict[str, Any]]
    age_unknown: int = 0
    age_unknown_collections: int = 0


def search(datasets: dict[str, Dataset], query: Query, limit: int | None = None) -> Found:
    """Count the IDC annotations that satisfy the query, most patients first; at most limit rows.

    One row per collection, analysis result, annotation kind, method and image modality (see the module doc). With
    registered, only the rows radget's registry fetches, and the patients left out by age in registered collections.

    Raises:
        RadgetError: one of IDC's annotation tables could not be fetched, or it is not the one radget's term
            table was built from.
    """
    c = idc.client()
    for name in idc.ANNOTATION_TABLES:
        c.fetch_index(name)
    check_arrived(c)
    terms.check_idc_tables(idc.table_files(c, idc.ANNOTATION_TABLES))
    result = c.sql_query(_sql(query)).to_dict("records")
    by_collection: dict[str, Dataset] = {}
    for d in datasets.values():
        if d.source == "idc":
            by_collection.setdefault(d.accession, d)
    rows = [_row(r, query, by_collection.get(r["collection_id"])) for r in result if not r["whole_collection"]]
    if query.registered:
        rows = [r for r in rows if r["radget_dataset"] is not None]
    rows.sort(key=lambda r: (-r["patients"], *(r[k] or "" for k in KEY)))
    unknown = [
        int(r["age_unknown"])
        for r in result
        if r["whole_collection"] and r["age_unknown"] and (not query.registered or r["collection_id"] in by_collection)
    ]
    if not _aged(query):
        unknown = []
    return Found(rows if limit is None else rows[:limit], sum(unknown), len(unknown))


def collections(values: Iterable[str]) -> tuple[str, ...]:
    """IDC's id of each collection named, matched ignoring case, with dashes and spaces read as underscores.

    TCIA's Pediatric-CT-SEG is IDC's pediatric_ct_seg.

    Raises:
        RadgetError: a value names no collection of IDC's index. The error gives the closest ids and, for a value
            that radget find reads as a word, says that the words go before --collection, which takes every value
            after it.
    """
    wanted = list(values)
    if not wanted:
        return ()
    ids = idc.client().sql_query('SELECT DISTINCT collection_id FROM "index"')["collection_id"]
    by_key = {_collection_key(i): i for i in ids if isinstance(i, str)}
    unknown = [v for v in wanted if _collection_key(v) not in by_key]
    if unknown:
        said = []
        for value in unknown:
            close = get_close_matches(_collection_key(value), by_key, n=3, cutoff=0.6)
            said.append(f"{value!r}" + (f" (closest: {', '.join(by_key[k] for k in close)})" if close else ""))
        message = f"IDC has no collection {', '.join(said)}"
        if read := [repr(v) for v in unknown if _is_word(v)]:
            are = "is a word" if len(read) == 1 else "are words"
            message += (
                f"; {', '.join(read)} {are} radget find reads: give the words before --collection, "
                "which takes every value after it"
            )
        raise RadgetError(message)
    return tuple(dict.fromkeys(by_key[_collection_key(v)] for v in wanted))


def _collection_key(value: str) -> str:
    """A collection's name as collections() compares it: lower case, dashes and spaces as underscores."""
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
    out = []
    if query.clauses and any(r["annotation"] == "RTSTRUCT" for r in found.rows):
        out.append(RTSTRUCT_NOTE)
    if query.method:
        out.append(METHOD_NOTE)
    if any(c.seg_pairs for c in query.clauses):
        out.append(PAIRS_NOTE)
    if query.contrast:
        out.append(CONTRAST_NOTE)
    if _aged(query) and (n := found.age_unknown):
        m = found.age_unknown_collections
        out.append(
            f"age filter: {n:,} patient{'s' * (n != 1)} in {m} collection{'s' * (m != 1)} "
            f"{'have' if n != 1 else 'has'} no usable age (missing, or recorded as zero) "
            f"and {'were' if n != 1 else 'was'} left out"
        )
    return out


def _aged(query: Query) -> bool:
    """Whether the query filters by age."""
    return query.age_min is not None or query.age_max is not None


def check_arrived(c: Any) -> None:
    """Refuse an annotation table that sql_query cannot name (radget terms draft checks the same).

    idc-index's IDCClient.fetch_index logs and returns when its download fails.
    """
    import duckdb

    for name in idc.ANNOTATION_TABLES:
        try:
            c.sql_query(f"SELECT 1 FROM {name} LIMIT 0")
        except duckdb.Error as e:
            first = str(e).partition("\n")[0]
            raise RadgetError(
                f"could not fetch IDC's {name} ({first}): run radget find once with network access; "
                "later runs use the cached copy"
            ) from e


def _text(value: str) -> str:
    """A SQL string literal: what the user gives reaches the query only this way."""
    return "'" + value.replace("'", "''") + "'"


def _texts(values: frozenset[str] | set[str]) -> str:
    """A SQL list of strings, typed even when empty."""
    return f"[{', '.join(_text(v) for v in sorted(values))}]::VARCHAR[]"


def _matched(clause: Clause) -> str:
    """SQL: the terms of an annotation series that satisfy the clause, an empty list if it does not.

    The series' terms are in three lists named as terms.SOURCES: seg_type, seg_region and rtstruct.
    """
    parts = [
        f"list_intersect({source}, {_texts(wanted)})"
        for source in terms.SOURCES
        if (wanted := {term for s, term in clause.terms if s == source})
    ]
    if clause.seg_pairs:
        types, regions = (_texts(side) for side in clause.seg_pairs)
        parts.append(
            f"CASE WHEN list_has_any(seg_type, {types}) AND list_has_any(seg_region, {regions}) "
            f"THEN list_concat(list_intersect(seg_type, {types}), list_intersect(seg_region, {regions})) "
            f"ELSE {NO_TERMS} END"
        )
    return f"flatten([{', '.join(parts)}])" if parts else NO_TERMS


def _contrasted() -> str:
    """SQL: the series of contrast_index that record contrast, in a value that is not blank nor one of NO_CONTRAST."""
    values = f"list_concat({', '.join(f'coalesce({f}, {NO_TERMS})' for f in CONTRAST_FIELDS)})"
    said = r"upper(regexp_replace(trim(v), '\s+', ' ', 'g'))"
    return (
        f"SELECT SeriesInstanceUID FROM (SELECT SeriesInstanceUID, unnest({values}) AS v FROM contrast_index) "
        f"WHERE trim(v) <> '' AND NOT list_contains({_texts(set(NO_CONTRAST))}, {said})"
    )


def _sql(query: Query) -> str:
    """The query: a row of counts per KEY, and one per collection (whole_collection) for its age_unknown."""
    if query.andor not in ("or", "and"):
        raise RadgetError(f"-ao must be 'or' or 'and', not {query.andor!r}")
    matched = [_matched(clause) for clause in query.clauses]
    columns = "".join(f", {m} AS m{i}" for i, m in enumerate(matched))
    hit = f" {query.andor.upper()} ".join(f"len(m{i}) > 0" for i in range(len(matched))) or "TRUE"
    every = f"flatten([{', '.join(f'm{i}' for i in range(len(matched)))}])" if matched else NO_TERMS
    where = []
    if query.method:
        where.append(f"list_contains(t.methods, {_text(query.method.lower())})")
    if query.modality:
        wanted = query.modality.upper().replace(" ", "")
        where.append(f"i.Modality IN ({', '.join(_text(m) for m in sorted(MODALITY_ALIASES.get(wanted, {wanted})))})")
    if query.sex:
        where.append(f"i.PatientSex = {_text(query.sex.upper())}")
    if query.contrast:
        where.append(f"i.SeriesInstanceUID IN ({_contrasted()})")
    if query.collections:
        where.append(f"lower(a.collection_id) IN ({', '.join(_text(c.lower()) for c in query.collections)})")
    bounds = [b for b in (query.age_min, query.age_max) if b is not None]
    if not all(math.isfinite(b) for b in bounds):
        raise RadgetError("an age bound must be a number of years")
    age = " AND ".join(
        ["age IS NOT NULL"]
        + ([f"age >= {float(query.age_min)!r}"] if query.age_min is not None else [])
        + ([f"age <= {float(query.age_max)!r}"] if query.age_max is not None else [])
    )
    keep = age if bounds else "TRUE"
    divisor = " ".join(f"WHEN '{unit}' THEN {n}" for unit, n in AGE_UNITS.items())
    methods = (
        "list_sort(list_distinct([CASE upper(trim(x)) WHEN 'SEMIAUTOMATED' THEN 'semiautomatic' "
        "ELSE lower(trim(x)) END FOR x IN {} IF trim(x) <> '']))"
    )
    key = ", ".join(KEY)
    return f"""
        WITH annotations AS (
            SELECT 'SEG' AS annotation, SeriesInstanceUID AS series, segmented_SeriesInstanceUID AS image,
                   {methods.format("string_split(coalesce(AlgorithmType, ''), ',')")} AS methods,
                   coalesce(SegmentedPropertyType_CodeMeanings, {NO_TERMS}) AS seg_type,
                   coalesce(AnatomicRegion_CodeMeanings, {NO_TERMS}) AS seg_region,
                   {NO_TERMS} AS rtstruct
            FROM seg_index
            UNION ALL
            SELECT 'RTSTRUCT', SeriesInstanceUID, referenced_SeriesInstanceUID,
                   {methods.format(f"coalesce(ROIGenerationAlgorithms, {NO_TERMS})")},
                   {NO_TERMS}, {NO_TERMS}, coalesce(ROINames, {NO_TERMS})
            FROM rtstruct_index
        ),
        tested AS (SELECT *{columns} FROM annotations),
        hits AS (SELECT annotation, series, image, methods, {every} AS terms FROM tested WHERE {hit}),
        found AS (
            SELECT a.collection_id, a.analysis_result_id, t.annotation,
                   CASE WHEN len(t.methods) = 0 THEN 'unknown' ELSE array_to_string(t.methods, ', ') END AS method,
                   i.Modality AS image_modality, t.terms, a.PatientID AS patient, t.series,
                   a.series_size_MB AS series_mb, i.SeriesInstanceUID AS image, i.series_size_MB AS image_mb,
                   [a.license_short_name, i.license_short_name] AS licences,
                   CASE WHEN regexp_full_match(i.PatientAge, '[0-9]{{3}}[YMWD]') AND left(i.PatientAge, 3) <> '000'
                        THEN CAST(left(i.PatientAge, 3) AS DOUBLE) / CASE right(i.PatientAge, 1) {divisor} END
                   END AS age
            FROM hits t
            JOIN "index" a ON a.SeriesInstanceUID = t.series
            LEFT JOIN "index" i ON i.SeriesInstanceUID = t.image
            {"WHERE " + " AND ".join(where) if where else ""}
        ),
        kept AS (
            SELECT *, {keep} AS keep,
                   row_number() OVER (PARTITION BY {key}, image ORDER BY series) = 1 AS first_image
            FROM found
        )
        SELECT {key}, grouping(annotation) = 1 AS whole_collection,
               list_sort(list_distinct(flatten(list(terms) FILTER (WHERE keep)))) AS matched_terms,
               count(DISTINCT patient) FILTER (WHERE keep) AS patients,
               count(DISTINCT series) FILTER (WHERE keep) AS annotation_series,
               count(DISTINCT image) FILTER (WHERE keep) AS image_series,
               coalesce(sum(series_mb) FILTER (WHERE keep), 0)
                 + coalesce(sum(image_mb) FILTER (WHERE keep AND first_image), 0) AS mb,
               count(DISTINCT patient) - count(DISTINCT patient) FILTER (WHERE age IS NOT NULL) AS age_unknown,
               list_sort(list_distinct(flatten(list(licences) FILTER (WHERE keep)))) AS licences
        FROM kept
        GROUP BY GROUPING SETS (({key}), (collection_id))
        HAVING grouping(annotation) = 1 OR count(DISTINCT patient) FILTER (WHERE keep) > 0"""


def _row(r: dict[str, Any], query: Query, ds: Dataset | None) -> dict[str, Any]:
    """An output row from a row of the query, with the registered dataset (if any) that holds the collection."""
    text = {k: r[k] if isinstance(r[k], str) else None for k in KEY}
    row: dict[str, Any] = {
        **text,
        "matched_terms": [str(t) for t in r["matched_terms"]],
        "patients": int(r["patients"]),
        "annotation_series": int(r["annotation_series"]),
        "image_series": int(r["image_series"]),
        "gb": round(float(r["mb"]) / 1000, 2),
    }
    if _aged(query):
        row["age_unknown"] = int(r["age_unknown"])
    row["licence"] = "; ".join(str(x) for x in r["licences"])
    groups = _groups(ds, text) if ds is not None else None
    row["radget_dataset"] = ds.dataset_id if ds is not None and groups else None
    row["radget_groups"] = groups or []
    row["fetch"] = _fetch(text, ds, groups)
    return row


def _groups(ds: Dataset, row: dict[str, str | None]) -> list[str] | None:
    """The dataset's groups that fetch the row's annotations and images, in that order; None if one is missing.

    The annotations' group holds their analysis result or, for the collection's own, their modality (SEG or
    RTSTRUCT); the images' group holds the image modality.
    """
    names = [_group(ds, row["analysis_result_id"], row["annotation"])]
    if row["image_modality"]:
        names.append(_group(ds, None, row["image_modality"]))
    if None in names:
        return None
    return list(dict.fromkeys(n for n in names if n))


def _group(ds: Dataset, result: str | None, modality: str | None) -> str | None:
    """The dataset's group that holds the analysis result or, without one, the original series of the modality."""
    return next((g.name for g in ds.groups if g.holds(modality, result)), None)


def _fetch(row: dict[str, str | None], ds: Dataset | None, groups: list[str] | None) -> str:
    """The commands that fetch the row's series with radget, or what to do first.

    Never with --force: pasted for a dataset that has a manifest, it would replace it with these groups only.
    """
    if ds is not None and groups:
        return f"radget manifest {ds.dataset_id} -g {','.join(groups)} && radget download {ds.dataset_id}"
    if row["analysis_result_id"]:
        return UNREGISTERED_RESULT
    kinds = [k.lower() for k in (row["annotation"], row["image_modality"]) if k]
    return f"radget idc {row['collection_id']} --download -g {','.join(kinds)}"
