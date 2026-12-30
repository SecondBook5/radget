"""Where a cohort lives, and how its tables are written, checked and queried.

    <root>/cohorts/<name>/              mode 700: the tables hold patient ids
        cohort.toml                     the recipe as it was applied
        cohort.lock.json                what the cohort was made from; no identifiers
        tables/<table>.parquet
        manifests/<dataset>/<group>/    ordinary radget manifests of the cohort's objects

The objects themselves lie in the folders of their datasets, so cohorts share them.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
from collections.abc import Iterator
from pathlib import Path, PurePosixPath
from typing import Any

from radget import provenance
from radget.assembly import schema
from radget.assembly.recipes import NAME
from radget.errors import IntegrityError, RadgetError

FOLDER = "cohorts"
RECIPE = "cohort.toml"
LOCK = "cohort.lock.json"
TABLES = "tables"
IDS = {"patient_id", "person_id", "case_id", "sample_id"}  # columns that name a patient
LISTED = re.compile(r"[\s,;|/]+")  # what a query can put between the ids it joins
MANIFESTS = "manifests"
# What a manifest's folder holds: the manifest, its download ledger and its verifications
OF_MANIFEST = re.compile(
    r"(summary\.json|shard_\d+\.csv|cases\.csv|incomplete\.csv|"
    r"verification_\d{4}-\d\d-\d\dT\d{6}Z\.json|"
    r"ledger/(shard_\d+(\.failed)?|removed)\.tsv)"
    r"(\.[0-9a-f]{16}\.tmp)?"  # what a killed run was writing
)
DTYPES = {
    schema.TEXT: "string",
    schema.WHOLE: "Int64",
    schema.NUMBER: "Float64",
    schema.FLAG: "boolean",
}


def folder(root: Path, name: str) -> Path:
    """The folder of a cohort.

    Raises:
        RadgetError: the name is not one a cohort can have.
    """
    if not NAME.fullmatch(name):
        raise RadgetError(f"a cohort's name has only a-z, 0-9 and -, not {name!r}")
    return root / FOLDER / name


def existing(root: Path, name: str) -> Path:
    """The folder of a cohort that has been created.

    Raises:
        RadgetError: there is none.
    """
    path = folder(root, name)
    if not (path / LOCK).is_file():
        raise RadgetError(f"no cohort {name} under {root / FOLDER}: radget cohort create {name}")
    return path


def names(root: Path) -> list[str]:
    """The cohorts created under a root."""
    found = (path.parent.name for path in (root / FOLDER).glob(f"*/{LOCK}"))
    return sorted(name for name in found if NAME.fullmatch(name))  # not one still being built


# ----------------------------------------------------------------------
# Replacing a cohort
# ----------------------------------------------------------------------


def staging(target: Path) -> Path:
    """An empty private folder beside the cohort's, to build it in."""
    path = target.with_name(f".{target.name}.partial-{os.getpid()}")
    if path.exists():
        shutil.rmtree(path)
    if not target.parent.exists():
        provenance.private_dir(target.parent)
    return provenance.private_dir(path)


def _tables_of(target: Path) -> set[str]:
    """The tables radget writes, and those the lockfile lists: another version named them so."""
    try:
        listed = json.loads((target / LOCK).read_text(encoding="utf-8"))["tables"]
    except (OSError, ValueError, KeyError, TypeError):
        listed = {}
    return {*schema.tables(), *(listed if isinstance(listed, dict) else {})}


def _is_ours(path: PurePosixPath, tables: set[str]) -> bool:
    """Whether radget writes a file of this path inside a cohort's folder."""
    if len(path.parts) == 1:
        return path.name in (RECIPE, LOCK)
    if path.parts[0] == TABLES:
        return len(path.parts) == 2 and path.stem in tables and path.suffix == ".parquet"
    inside = "/".join(path.parts[3:])  # after manifests/<dataset>/<group>/
    return path.parts[0] == MANIFESTS and bool(OF_MANIFEST.fullmatch(inside))


def _holds(path: Path) -> bool:
    """Whether a path is a file or a link, and not only a folder of them."""
    return path.is_symlink() or not path.is_dir()


def refuse_foreign(target: Path) -> None:
    """Refuse to replace a cohort folder that holds something radget did not put there.

    The whole folder is looked at, as all of it is removed. A link in it is the user's.

    Raises:
        RadgetError: it does, or it is a link or a file.
    """
    if target.is_symlink() or not target.is_dir():
        raise RadgetError(
            f"{target} is a link or a file, not a folder that radget made: move it first. To keep "
            f"cohorts on another disk, let {target.parent} be the link"
        )
    tables = _tables_of(target)
    held = (path.relative_to(target) for path in target.rglob("*") if _holds(path))
    foreign = sorted(
        path.as_posix() for path in held if not _is_ours(PurePosixPath(path.as_posix()), tables)
    )
    if foreign:
        more = f" and {len(foreign) - 5} more" if len(foreign) > 5 else ""
        raise RadgetError(
            f"{target} also holds {', '.join(foreign[:5])}{more}, which radget did not write: "
            "move it first"
        )


def put_in_place(built: Path, target: Path, *, force: bool) -> None:
    """Move a finished cohort into its place. An earlier one is removed only after that.

    The ledgers of its downloads are kept for the groups that the new cohort has too: they hold
    the only checksum of some files.

    Raises:
        RadgetError: another run created it meanwhile, or it holds a file of the user's.
    """
    old = target.with_name(f".{target.name}.replaced-{os.getpid()}")
    if target.exists() or target.is_symlink():
        if not force:
            raise RadgetError(f"another run created {target} meanwhile: --force replaces it")
        refuse_foreign(target)
        for manifest in (built / MANIFESTS).glob("*/*"):
            ledger = target / manifest.relative_to(built) / "ledger"
            if ledger.is_dir():
                shutil.copytree(ledger, manifest / "ledger")
        target.rename(old)
    built.rename(target)
    if old.exists():
        shutil.rmtree(old)


# ----------------------------------------------------------------------
# Tables
# ----------------------------------------------------------------------


def _quoted(path: Path) -> str:
    return "'" + str(path).replace("'", "''") + "'"


def write_tables(target: Path, tables: dict[str, list[dict[str, Any]]]) -> dict[str, Any]:
    """Write every table as Parquet. Returns {table: rows and sha256 of the content}.

    The rows are sorted, so the same content always has the same hash.
    """
    import duckdb

    provenance.private_dir(target)
    written = {}
    with duckdb.connect() as connection:
        for name, columns in schema.tables().items():
            rows = sorted(
                (tuple(row.get(column) for column in columns) for row in tables[name]),
                key=lambda row: tuple((value is not None, str(value)) for value in row),
            )
            _write_parquet(connection, target / f"{name}.parquet", rows, columns)
            written[name] = {"rows": len(rows), "sha256": _content(rows, list(columns))}
    return written


def _write_parquet(
    connection: Any, path: Path, rows: list[tuple[Any, ...]], columns: dict[str, str]
) -> None:
    import pandas as pd

    frame = pd.DataFrame(rows, columns=list(columns), dtype=object)
    frame = frame.astype({name: DTYPES[kind] for name, kind in columns.items()})
    typed = ", ".join(f'CAST("{name}" AS {kind}) AS "{name}"' for name, kind in columns.items())
    connection.register("part", frame)
    connection.execute(
        f"COPY (SELECT {typed} FROM part) TO {_quoted(path)} (FORMAT parquet, COMPRESSION zstd)"
    )
    connection.unregister("part")
    path.chmod(provenance.PRIVATE_FILE)


def _content(rows: list[tuple[Any, ...]], columns: list[str]) -> str:
    """A hash of the values alone, the same whatever version of DuckDB writes the file.

    The cohort's own name is left out: the same patients under another name are the same content.
    """
    kept = [place for place, column in enumerate(columns) if column != "cohort"]
    digest = hashlib.sha256()
    for whole in rows:
        row = [whole[place] for place in kept]
        plain = [
            float(v) if isinstance(v, int | float) and not isinstance(v, bool) else v for v in row
        ]
        digest.update(json.dumps(plain, ensure_ascii=False).encode() + b"\n")
    return digest.hexdigest()


def connect(cohort: Path) -> Any:
    """A DuckDB connection with the cohort's tables in memory, and no access to files.

    Raises:
        IntegrityError: a table is missing or cannot be read.
    """
    connection = database(cohort)
    connection.execute("SET enable_external_access = false")
    return connection


def database(cohort: Path, path: Path | str = ":memory:") -> Any:
    """A DuckDB database of the cohort's tables, in memory or in a new file.

    Raises:
        IntegrityError: a table is missing or cannot be read.
    """
    import duckdb

    connection = duckdb.connect(str(path))
    for name in schema.tables():
        table = cohort / TABLES / f"{name}.parquet"
        try:
            connection.execute(
                f'CREATE TABLE "{name}" AS SELECT * FROM read_parquet({_quoted(table)})'
            )
        except duckdb.Error as e:
            connection.close()
            raise IntegrityError(f"{table} cannot be read: {type(e).__name__}") from e
    return connection


def changed_tables(cohort: Path, lock: dict[str, Any]) -> list[str]:
    """The tables whose content differs from what the lockfile records."""
    connection = connect(cohort)
    changed = []
    with connection:
        for name, recorded in lock["tables"].items():
            found = connection.execute(f'SELECT * FROM "{name}"')
            columns = [column[0] for column in found.description]
            if _content(found.fetchall(), columns) != recorded["sha256"]:
                changed.append(name)
    return changed


# ----------------------------------------------------------------------
# The lockfile
# ----------------------------------------------------------------------


def read_lock(path: Path) -> dict[str, Any]:
    """A lockfile, of a cohort here or of one that somebody shared.

    Raises:
        RadgetError: it is not one.
    """
    try:
        lock = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, RecursionError) as e:
        raise RadgetError(f"{path} is not a cohort lockfile: {type(e).__name__}") from e
    if not isinstance(lock, dict) or lock.get("schema") != LOCK_SCHEMA:
        raise RadgetError(f"{path} is not a cohort lockfile of this radget")
    if wrong := sorted(key for key, kind in LOCK_KEYS.items() if type(lock.get(key)) is not kind):
        raise RadgetError(f"{path} is damaged: {', '.join(wrong)} missing or of another type")
    if not _is_whole(lock):
        raise RadgetError(f"{path} is damaged: it lacks what a lockfile says of a cohort")
    return lock


def _is_whole(lock: dict[str, Any]) -> bool:
    """Whether the entries of a lockfile hold what is read from them."""
    return (
        all(isinstance(lock["recipe"].get(key), str) for key in ("title", "version"))
        and isinstance(lock["people"].get("unique"), int)
        and all(
            isinstance(t, dict) and isinstance(t.get("sha256"), str)
            for t in lock["tables"].values()
        )
        and all(
            isinstance(entry, dict)
            and not DATASET_KEYS - entry.keys()
            and isinstance(entry["dataset_id"], str)
            and isinstance(entry["clinical_tables"], list)
            for entry in lock["datasets"]
        )
    )


LOCK_SCHEMA = "radget.cohort/1"
LOCK_KEYS = {
    "cohort": str,
    "created_utc": str,
    "harmonization": dict,
    "recipe": dict,
    "datasets": list,
    "people": dict,
    "tables": dict,
}
DATASET_KEYS = {
    "dataset_id",
    "status",
    "problems",
    "release",
    "access",
    "licence",
    "patients_considered",
    "patients_included",
    "clinical_tables",
    "objects",
}


def object_digest(ids: list[str], checksums: dict[str, str]) -> str:
    """A hash of some objects: their ids and the checksums their publisher gives."""
    lines = sorted(f"{object_id} {checksums.get(object_id, '')}" for object_id in ids)
    return hashlib.sha256("\n".join(lines).encode()).hexdigest()


def known_ids(connection: Any) -> set[str]:
    """Every id of a patient, a case or a sample in the cohort's tables."""
    known: set[str] = set()
    for name, columns in schema.tables().items():
        for column in columns.keys() & IDS:
            found = connection.execute(f'SELECT DISTINCT "{column}" FROM "{name}"').fetchall()
            known.update(str(value) for (value,) in found if value is not None)
    return known


def names_patients(known: set[str], rows: list[dict[str, Any]]) -> bool:
    """Whether a value of the rows is, or lists, one of the known ids."""
    return any(
        text in known or not known.isdisjoint(LISTED.split(text))
        for row in rows
        for text in _texts(list(row.values()))
    )


def _texts(value: Any) -> Iterator[str]:
    """Every text in a value of a query, which can be a list or a struct."""
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        yield from _texts([*value, *value.values()])
    elif isinstance(value, (list, tuple)):
        for one in value:
            yield from _texts(one)
