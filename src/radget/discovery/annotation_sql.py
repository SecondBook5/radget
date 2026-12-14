"""The duckdb query behind `radget find`.

It reads idc-index's `index` and IDC's annotation tables (seg_index, rtstruct_index and
contrast_index). Each SEG and RTSTRUCT series is tested against the query's clauses and filters.
Those that pass are counted per KEY: collection, analysis result, annotation kind, method and
image modality.
"""

from __future__ import annotations

import math

from radget.discovery import vocabulary
from radget.discovery.clauses import Clause
from radget.discovery.search_options import MODALITY_ALIASES, check_andor, modality_key
from radget.discovery.words import Query
from radget.errors import RadgetError

# ----------------------------------------------------------------------
# Columns and fixed values
# ----------------------------------------------------------------------


# the columns that tell the result rows apart
KEY = ("collection_id", "analysis_result_id", "annotation", "method", "image_modality")
# DICOM AS: the unit of a PatientAge, and how many of it make a year
AGE_UNITS = {"Y": 1, "M": 12, "W": 52.1775, "D": 365.25}
# The contrast_index values that say no agent was given, or none was recorded. They are compared
# in upper case with runs of spaces made one. A series is not counted as contrast when all its
# values (the CONTRAST_FIELDS) are among these, and an image with no record is not counted either.
#
# Some of those images were taken with contrast: IDC v25 has arterial-phase series whose record
# says only none. In IDC v25 this rule leaves out 692 series, all with NONE, W/O IV CONTRAST or C-
# and no route.
#
# NO and NO ENTRY come only with the route IV (NO mostly on dynamic contrast-enhanced breast MR),
# so those series stay in. Three values are not listed: "No    Gd(DTPA)" names an agent, and 0 and
# NAC do not say none.
NO_CONTRAST = (
    "NONE",
    "NO",
    "NO ENTRY",
    "W/O IV CONTRAST",
    "W/O_IV_CONTRAST",
    "W/O_IV_CONTRASST",
    "C-",
)
CONTRAST_FIELDS = ("ContrastBolusAgent", "ContrastBolusIngredient", "ContrastBolusRoute")
NO_TERMS = "[]::VARCHAR[]"
# SQL: an annotation series' methods (manual, semiautomatic, automatic), from the SQL list put in
# the braces. IDC records the method for a whole annotation series, not for each structure. A series
# that records none is "unknown", never manual.
METHODS_SQL = (
    "list_sort(list_distinct(["
    "CASE upper(trim(x)) WHEN 'SEMIAUTOMATED' THEN 'semiautomatic' ELSE lower(trim(x)) END "
    "FOR x IN {} IF trim(x) <> '']))"
)
SEG_METHODS_SQL = METHODS_SQL.format("string_split(coalesce(AlgorithmType, ''), ',')")
RTSTRUCT_METHODS_SQL = METHODS_SQL.format(f"coalesce(ROIGenerationAlgorithms, {NO_TERMS})")
# SQL: a row per SEG or RTSTRUCT series: its image series, methods and terms (vocabulary.SOURCES).
ANNOTATIONS_SQL = f"""SELECT 'SEG' AS annotation, SeriesInstanceUID AS series,
                   segmented_SeriesInstanceUID AS image,
                   {SEG_METHODS_SQL} AS methods,
                   coalesce(SegmentedPropertyType_CodeMeanings, {NO_TERMS}) AS seg_type,
                   coalesce(AnatomicRegion_CodeMeanings, {NO_TERMS}) AS seg_region,
                   {NO_TERMS} AS rtstruct
            FROM seg_index
            UNION ALL
            SELECT 'RTSTRUCT', SeriesInstanceUID, referenced_SeriesInstanceUID,
                   {RTSTRUCT_METHODS_SQL},
                   {NO_TERMS}, {NO_TERMS}, coalesce(ROINames, {NO_TERMS})
            FROM rtstruct_index"""


# ----------------------------------------------------------------------
# Clauses and filters
# ----------------------------------------------------------------------


def _sql_text(value: str) -> str:
    """A value as a SQL string literal. What the user types reaches the query only this way."""
    return "'" + value.replace("'", "''") + "'"


def _sql_list(values: frozenset[str] | set[str]) -> str:
    """A SQL list of strings, typed even when empty."""
    return f"[{', '.join(_sql_text(value) for value in sorted(values))}]::VARCHAR[]"


def _matched_terms_sql(clause: Clause) -> str:
    """SQL: the terms of a series that satisfy the clause; an empty list when it does not.

    A series holds its terms in three lists, named as in vocabulary.SOURCES.
    """
    parts = [
        f"list_intersect({source}, {_sql_list(wanted)})"
        for source in vocabulary.SOURCES
        if (wanted := {term for term_source, term in clause.terms if term_source == source})
    ]
    if clause.seg_pairs:
        types, regions = (_sql_list(terms) for terms in clause.seg_pairs)
        parts.append(
            "CASE "
            f"WHEN list_has_any(seg_type, {types}) AND list_has_any(seg_region, {regions}) "
            "THEN list_concat("
            f"list_intersect(seg_type, {types}), list_intersect(seg_region, {regions})) "
            f"ELSE {NO_TERMS} END"
        )
    return f"flatten([{', '.join(parts)}])" if parts else NO_TERMS


def contrasted_series_sql() -> str:
    """SQL: the series of contrast_index that record contrast (see NO_CONTRAST)."""
    fields = ", ".join(f"coalesce({field}, {NO_TERMS})" for field in CONTRAST_FIELDS)
    values = f"list_concat({fields})"
    said = r"upper(regexp_replace(trim(v), '\s+', ' ', 'g'))"
    return (
        "SELECT SeriesInstanceUID "
        f"FROM (SELECT SeriesInstanceUID, unnest({values}) AS v FROM contrast_index) "
        f"WHERE trim(v) <> '' AND NOT list_contains({_sql_list(set(NO_CONTRAST))}, {said})"
    )


def _filter_conditions(query: Query) -> list[str]:
    """SQL: the conditions of every filter but age.

    In them, t is a hit (an annotation series), a is that series in `index`, and i is the image it
    annotates, in `index` too.
    """
    conditions = []
    if query.method:
        conditions.append(f"list_contains(t.methods, {_sql_text(query.method.lower())})")
    if query.modality:
        wanted = modality_key(query.modality)
        modalities = sorted(MODALITY_ALIASES.get(wanted, {wanted}))
        conditions.append(f"i.Modality IN ({', '.join(_sql_text(name) for name in modalities)})")
    if query.sex:
        conditions.append(f"i.PatientSex = {_sql_text(query.sex.upper())}")
    if query.contrast:
        conditions.append(f"i.SeriesInstanceUID IN ({contrasted_series_sql()})")
    if query.collections:
        wanted_ids = ", ".join(_sql_text(name.lower()) for name in query.collections)
        conditions.append(f"lower(a.collection_id) IN ({wanted_ids})")
    return conditions


def _age_condition(query: Query) -> str:
    """SQL: whether a series counts under the age filter; TRUE when there is none.

    With an age filter, a series counts only if its image has a known age within the bounds.

    Raises:
        RadgetError: a bound is not a number.
    """
    bounds = [bound for bound in (query.age_min, query.age_max) if bound is not None]
    if not all(math.isfinite(bound) for bound in bounds):
        raise RadgetError("an age bound must be a number of years")
    if not bounds:
        return "TRUE"
    conditions = ["age IS NOT NULL"]
    if query.age_min is not None:
        conditions.append(f"age >= {float(query.age_min)!r}")
    if query.age_max is not None:
        conditions.append(f"age <= {float(query.age_max)!r}")
    return " AND ".join(conditions)


# ----------------------------------------------------------------------
# The whole query
# ----------------------------------------------------------------------


def _found_sql(conditions: list[str]) -> str:
    """SQL: each hit with its collection, patient, image series and age in years.

    The hits are filtered by the conditions. The age is the PatientAge of the annotated image, in
    DICOM's AS form (nnnY, nnnM, nnnW or nnnD). A zero age is unknown, and so is any other text:
    IDC's adult trials and phantoms carry "000Y" where the age was removed.
    """
    divisor = " ".join(f"WHEN '{unit}' THEN {per_year}" for unit, per_year in AGE_UNITS.items())
    return f"""SELECT a.collection_id, a.analysis_result_id, t.annotation,
                   CASE WHEN len(t.methods) = 0 THEN 'unknown'
                        ELSE array_to_string(t.methods, ', ') END AS method,
                   i.Modality AS image_modality, t.terms, a.PatientID AS patient, t.series,
                   a.series_size_MB AS series_mb, i.SeriesInstanceUID AS image,
                   i.series_size_MB AS image_mb,
                   [a.license_short_name, i.license_short_name] AS licences,
                   CASE WHEN regexp_full_match(i.PatientAge, '[0-9]{{3}}[YMWD]')
                             AND left(i.PatientAge, 3) <> '000'
                        THEN CAST(left(i.PatientAge, 3) AS DOUBLE)
                             / CASE right(i.PatientAge, 1) {divisor} END
                   END AS age
            FROM hits t
            JOIN "index" a ON a.SeriesInstanceUID = t.series
            LEFT JOIN "index" i ON i.SeriesInstanceUID = t.image
            {"WHERE " + " AND ".join(conditions) if conditions else ""}"""


def counting_query(query: Query) -> str:
    """The whole query: a row of counts per KEY, and one per collection for age_unknown."""
    check_andor(query.andor)
    matched = [_matched_terms_sql(clause) for clause in query.clauses]
    names = [f"m{i}" for i in range(len(matched))]  # the column of each clause's matched terms
    columns = "".join(f", {sql} AS {name}" for name, sql in zip(names, matched, strict=True))
    hit = f" {query.andor.upper()} ".join(f"len({name}) > 0" for name in names) or "TRUE"
    every = f"flatten([{', '.join(names)}])" if names else NO_TERMS
    conditions = _filter_conditions(query)
    keep = _age_condition(query)
    key = ", ".join(KEY)
    return f"""
        WITH annotations AS (
            {ANNOTATIONS_SQL}
        ),
        tested AS (SELECT *{columns} FROM annotations),
        hits AS (
            SELECT annotation, series, image, methods, {every} AS terms FROM tested WHERE {hit}
        ),
        found AS (
            {_found_sql(conditions)}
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
               count(DISTINCT patient)
                 - count(DISTINCT patient) FILTER (WHERE age IS NOT NULL) AS age_unknown,
               list_sort(list_distinct(flatten(list(licences) FILTER (WHERE keep)))) AS licences
        FROM kept
        GROUP BY GROUPING SETS (({key}), (collection_id))
        HAVING grouping(annotation) = 1 OR count(DISTINCT patient) FILTER (WHERE keep) > 0"""
