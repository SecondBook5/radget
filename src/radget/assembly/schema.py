"""The tables of a cohort and their columns: one place that the writer, report and docs share."""

from __future__ import annotations

from radget.assembly import vocabulary

TEXT, WHOLE, NUMBER, FLAG = "VARCHAR", "BIGINT", "DOUBLE", "BOOLEAN"
WHO = {"dataset_id": TEXT, "patient_id": TEXT, "person_id": TEXT}
# When an exam was made. Days are below 0 before the event. A side is before, after or same day.
_WHEN = {
    **{
        column: kind
        for event in vocabulary.EVENTS
        for column, kind in ((f"days_from_{event}", WHOLE), (f"side_of_{event}", TEXT))
    },
    "timing_source": TEXT,
}

_FIXED: dict[str, dict[str, str]] = {
    "datasets": {
        "dataset_id": TEXT,
        "place": WHOLE,  # its order in the recipe
        "title": TEXT,
        "status": TEXT,
        "problems": TEXT,
        "source": TEXT,
        "accession": TEXT,
        "release": TEXT,
        "access": TEXT,
        "licence": TEXT,
        "dois": TEXT,
    },
    "patients": {**WHO, "speaks_for_person": FLAG},
    "cohort_memberships": {
        "cohort": TEXT,
        **WHO,
        "included": FLAG,
        "speaks_for_person": FLAG,
        "unmet": TEXT,
    },
    "studies": {
        **WHO,
        "study_id": TEXT,
        "study_date": TEXT,
        "modalities": TEXT,
        "series": WHOLE,
        **_WHEN,
    },
    "series": {
        **WHO,
        "study_id": TEXT,
        "series_id": TEXT,
        "object_id": TEXT,
        "modality": TEXT,
        "contrast_phase": TEXT,
        "description": TEXT,
        "manufacturer": TEXT,
        "scanner": TEXT,
        "listed_in": TEXT,
        **_WHEN,
    },
    "files": {
        **WHO,
        "object_id": TEXT,
        "source": TEXT,
        "group_name": TEXT,
        "kind": TEXT,
        "series_id": TEXT,
        "relpath": TEXT,
        "files": WHOLE,
        "bytes": WHOLE,
        "checksum": TEXT,
        "licence": TEXT,
    },
    "diagnoses": {**WHO},
    "diseases": {
        **WHO,
        "disease": TEXT,
        "name": TEXT,
        "evidence": TEXT,  # the patient's own record, or stated of every patient
        "original_value": TEXT,
        "source_file": TEXT,
        "source_column": TEXT,
        "transformation": TEXT,
    },
    "treatments": {
        **WHO,
        "type": TEXT,
        "agent": TEXT,
        "start_days": NUMBER,
        "time_origin": TEXT,
        "original_type": TEXT,
        "source_file": TEXT,
        "transformation": TEXT,
    },
    "outcomes": {
        **WHO,
        "endpoint": TEXT,
        "event": FLAG,
        "time_days": NUMBER,
        "time_origin": TEXT,
        "definition": TEXT,
        "original_event": TEXT,
        "original_time": TEXT,
        "original_unit": TEXT,
        "event_column": TEXT,
        "time_column": TEXT,
        "source_file": TEXT,
        "transformation": TEXT,
        "missingness": TEXT,
    },
    "annotations": {
        **WHO,
        "kind": TEXT,
        "made": TEXT,
        "group_name": TEXT,
        "analysis_result": TEXT,
        "series_id": TEXT,
        "annotates_series_id": TEXT,
        "object_id": TEXT,
    },
    "biospecimens": {
        **WHO,
        "source": TEXT,
        "accession": TEXT,
        "case_id": TEXT,
        "sample_id": TEXT,
    },
    "molecular_profiles": {
        **WHO,
        "source": TEXT,
        "accession": TEXT,
        "case_id": TEXT,
        "samples": WHOLE,
    },
    "pathology": {**WHO, "series_id": TEXT, "object_id": TEXT, "files": WHOLE, "bytes": WHOLE},
    "provenance": {
        **WHO,
        "table_name": TEXT,
        "concept": TEXT,
        "value": TEXT,
        "original_value": TEXT,
        "source_file": TEXT,
        "source_column": TEXT,
        "transformation": TEXT,
        "unit": TEXT,
        "definition": TEXT,
        "time_origin": TEXT,
        "missingness": TEXT,
        "harmonization_version": TEXT,
    },
    "identity_mappings": {**WHO, "rule": TEXT, "status": TEXT},
    "dataset_overlaps": {
        "dataset_a": TEXT,
        "dataset_b": TEXT,
        "relation": TEXT,
        "status": TEXT,
        "resolved": FLAG,
        "resolved_by": TEXT,
        "note": TEXT,
    },
}


def tables() -> dict[str, dict[str, str]]:
    """{table: {column: DuckDB type}}. patients and diagnoses have a column per concept."""
    found = {name: dict(columns) for name, columns in _FIXED.items()}
    for concept in vocabulary.load().concepts.values():
        found[concept.table][concept.name] = NUMBER if concept.kind == "number" else TEXT
    return found
