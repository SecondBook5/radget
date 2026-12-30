"""The rows of IDC's index about a few collections, read once for a cohort of many datasets."""

from __future__ import annotations

from typing import Any

QUERIED = (  # the index's columns that a manifest is made from
    "crdc_series_uuid",
    "series_aws_url",
    "instanceCount",
    "series_size_MB",
    "Modality",
    "analysis_result_id",
    "series_init_idc_version",
    "series_revised_idc_version",
    "source_DOI",
    "license_short_name",
    "PatientID",
    "StudyInstanceUID",
    "SeriesInstanceUID",
)
HEADER_COLUMNS = (
    "PatientSex",
    "PatientAge",
    "StudyDate",
    "SeriesDescription",
    "Manufacturer",
    "ManufacturerModelName",
)


class Excerpt:
    """The index's rows of some collections, read once. It answers what the client is asked.

    The index has a million rows, and every query about one collection reads them all.
    """

    def __init__(self, index: Any, accessions: list[str]) -> None:
        import duckdb

        self._index = index
        listed = ", ".join(f"'{one}'" for one in accessions)
        rows = index.sql_query(
            f"SELECT {', '.join(('collection_id', *QUERIED, *HEADER_COLUMNS))} "
            f"FROM index WHERE collection_id IN ({listed})"
        )
        self._rows = duckdb.connect()  # a table of its own: a query of pandas is no faster
        self._rows.register("rows", rows)
        self._rows.execute('CREATE TABLE "index" AS SELECT * FROM rows')
        self._rows.unregister("rows")
        self._version = str(index.get_idc_version())

    def get_idc_version(self) -> str:
        """The data release of the index."""
        return self._version

    def sql_query(self, sql: str) -> Any:
        """The answer to a query about one of the collections."""
        return self._rows.query(sql).to_df()

    def __getattr__(self, name: str) -> Any:
        """Everything else is the client's, such as the table that links masks to images."""
        return getattr(self._index, name)
