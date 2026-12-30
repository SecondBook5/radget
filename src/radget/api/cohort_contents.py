"""The Python API for a cohort that is made: report, query, download, verify and export.

Each function is radget cohort <action>. api.cohorts makes and lists cohorts.
"""

from __future__ import annotations

from collections import Counter
from pathlib import Path
from typing import Any

from radget import registry
from radget.api.cohorts import Words, cohorts_root, words
from radget.assembly import materialize, store
from radget.assembly import report as reporting
from radget.cohort import pipeline
from radget.errors import RadgetError
from radget.output import PathLike, configure, emit, log, private_file, save_result, table

__all__ = [
    "cohort_download",
    "cohort_export",
    "cohort_query",
    "cohort_report",
    "cohort_verify",
]


# ----------------------------------------------------------------------
# Report and query
# ----------------------------------------------------------------------


def cohort_report(
    name: str,
    markdown: bool = False,
    root: PathLike = None,
    config: PathLike = None,
    out: PathLike = None,
    verbose: bool = True,
) -> Any:
    """Describe a cohort in counts, before or after its images are downloaded.

    root, config, out and verbose are described in radget.api.

    Args:
        name: the cohort.
        markdown: return a page to read instead of a dict.

    Returns:
        People and records, unresolved overlaps, exams, modalities, contrast phases, what is known
        for how many people, outcomes by the moment their time starts, treatments, annotations,
        molecular and pathology pairing, download size, and cautions. No identifiers.

    Raises:
        RadgetError: there is no such cohort.
    """
    configure(verbose)
    where = cohorts_root(root, config)
    folder = store.existing(where, name)
    lock = store.read_lock(folder / store.LOCK)
    found = reporting.report(folder, lock, registry.load(config), where)
    result = reporting.markdown(found) if markdown else found
    if out:
        emit(result, out)
    return result


def cohort_query(
    name: str,
    sql: str,
    ids: bool = False,
    root: PathLike = None,
    config: PathLike = None,
    json: bool = False,
    out: PathLike = None,
    verbose: bool = True,
) -> Any:
    """Run a DuckDB query over a cohort's tables.

    Rows that name patients are given only when asked for: with ids, or in a file (out), which
    is private to you. A stream such as /dev/stdout is no such file.

    root, config, json, out and verbose are described in radget.api.

    Args:
        name: the cohort.
        sql: the query. The tables have their own names: patients, series, outcomes ...
        ids: whether the rows may name patients.

    Returns:
        The rows, as a table.

    Raises:
        RadgetError: there is no such cohort, DuckDB refuses the query, two columns have one
            name, or the rows name patients and neither ids nor a file is given.
    """
    import duckdb

    configure(verbose)
    shown = ids or private_file(out)
    with store.connect(store.existing(cohorts_root(root, config), name)) as db:
        known = set() if shown else store.known_ids(db)  # first, as a query can change the tables
        try:
            cursor = db.execute(sql)
            columns = [column[0] for column in cursor.description or []]
            if repeated := [name for name, count in Counter(columns).items() if count > 1]:
                raise RadgetError(
                    f"two columns are named {repeated[0]}, and only one could be shown: name them "
                    f"apart, as in SELECT a.{repeated[0]} AS first"
                )
            rows = [dict(zip(columns, row, strict=True)) for row in cursor.fetchall()]
        except duckdb.Error as e:
            raise RadgetError(f"DuckDB: {_said(e)}") from None
    if not shown and store.names_patients(known, rows):
        raise RadgetError(
            "the rows name patients: write them to a file with -o (Python: out), which only "
            "you can read, or give --ids (Python: ids=True) to show them"
        )
    return table(rows, json, out, private=True)


def _said(error: Exception) -> str:
    """What DuckDB says of a query. An error in the data, and not in the SQL, quotes a value."""
    import duckdb

    in_the_sql = (duckdb.ProgrammingError, duckdb.PermissionException)
    if isinstance(error, in_the_sql) and not isinstance(error, duckdb.InvalidInputException):
        return str(error)
    return f"{type(error).__name__} (its message can quote a value, and is left out)"


# ----------------------------------------------------------------------
# Download, verify and export
# ----------------------------------------------------------------------


def cohort_download(
    name: str,
    groups: Words = None,
    limit: int | None = None,
    workers: int = pipeline.Options.workers,
    retries: int = pipeline.Options.retries,
    refetch_mismatched: bool = False,
    accept_licence: bool = False,
    root: PathLike = None,
    config: PathLike = None,
    out: PathLike = None,
    verbose: bool = True,
) -> dict[str, Any]:
    """Download some groups of images for a cohort's patients. A rerun resumes.

    Files go to the folders of their datasets, so cohorts and radget download share them.

    root, config, out and verbose are described in radget.api.

    Args:
        name: the cohort.
        groups: the groups, such as ct,seg. cohort_report lists them with their sizes.
        limit: pilot: only the first N objects of each dataset and group.
        workers: objects in parallel.
        retries: attempts per object.
        refetch_mismatched: first remove the objects that the last cohort_verify(deep=True) listed
            as damaged and that still are, to download them again.
        accept_licence: confirm the datasets' terms.

    Returns:
        The runs of each dataset and group.

    Raises:
        RadgetError: no group is given, none has it, or the disk has too little room.
    """
    configure(verbose)
    where = cohorts_root(root, config)
    folder = store.existing(where, name)
    wanted = words(groups)
    if not wanted:
        there = ", ".join(sorted(materialize.groups_of(folder)))
        raise RadgetError(f"say which groups to download with --groups: {there}")
    runs = materialize.download(
        folder,
        store.read_lock(folder / store.LOCK),
        list(wanted),
        registry.load(config),
        where,
        pipeline.Options(
            workers=workers, retries=retries, limit=limit, refetch_mismatched=refetch_mismatched
        ),
        accept_licence=accept_licence,
        log=log,
    )
    return save_result({"cohort": name, "cohort_objects": runs}, out)


def cohort_verify(
    name: str,
    groups: Words = None,
    deep: bool = False,
    workers: int = 16,
    root: PathLike = None,
    config: PathLike = None,
    out: PathLike = None,
    verbose: bool = True,
) -> dict[str, Any]:
    """Check a cohort's tables against its lockfile, and its images against their manifests.

    root, config, out and verbose are described in radget.api.

    Args:
        name: the cohort.
        groups: the groups to check (default: every group with an object here).
        deep: also check file counts and exact bytes, or checksums.
        workers: folders checked in parallel.

    Returns:
        passed, the tables that changed, a report for each dataset and group, and the groups of
        which nothing is here.

    Raises:
        RadgetError: there is no such cohort or group.
    """
    configure(verbose)
    pipeline.at_least(1, workers=workers)
    where = cohorts_root(root, config)
    folder = store.existing(where, name)
    result = materialize.verify(
        folder,
        store.read_lock(folder / store.LOCK),
        list(words(groups)),
        registry.load(config),
        where,
        deep=deep,
        workers=workers,
        log=log,
    )
    return save_result(result, out)


def cohort_export(
    name: str,
    to: PathLike = None,
    format: str = "parquet",
    root: PathLike = None,
    config: PathLike = None,
    out: PathLike = None,
    verbose: bool = True,
) -> dict[str, Any]:
    """Copy a cohort's tables, recipe and lockfile to a new folder. They hold patient ids.

    root, config, out and verbose are described in radget.api.

    Args:
        name: the cohort.
        to: the folder to make (default: <name>-<format> in the current folder).
        format: parquet, csv, or duckdb for one database file.

    Returns:
        The folder and the names of its files.

    Raises:
        RadgetError: there is no such cohort, or the folder exists.
    """
    configure(verbose)
    folder = store.existing(cohorts_root(root, config), name)
    target = Path(to).expanduser() if to else Path(f"{name}-{format}")
    written = materialize.export(folder, name, target, format)
    result = {"cohort": name, "folder": str(target), "files": [path.name for path in written]}
    return save_result(result, out)
