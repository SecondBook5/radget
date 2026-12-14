"""The checks a catalog file must pass, and the differences between two of them."""

from __future__ import annotations

import io
from collections import Counter
from typing import Any

from radget.discovery.catalog import REQUIRED
from radget.errors import RadgetError


def read_catalog(data: bytes, cells_as_text: bool = False) -> Any:
    """A catalog file as a DataFrame. With cells_as_text, every cell is kept as its text."""
    import pandas as pd

    try:
        if cells_as_text:
            return pd.read_csv(io.BytesIO(data), dtype=str, keep_default_na=False)
        return pd.read_csv(io.BytesIO(data))
    except (ValueError, UnicodeDecodeError) as e:
        raise RadgetError(f"the upstream catalog is not a readable CSV file: {e}") from e


def _not_whole(series: Any, allow_empty: bool) -> int:
    """How many cells of a column are not whole numbers (empty cells count unless allowed)."""
    import pandas as pd

    numbers = pd.to_numeric(series, errors="coerce")
    bad = (numbers.isna() & series.notna()) | (numbers.notna() & (numbers != numbers.round()))
    if not allow_empty:
        bad |= series.isna()
    return int(bad.sum())


def check(df: Any) -> list[str]:
    """Why a catalog file cannot replace the bundled one; an empty list when it can."""
    missing = [column for column in REQUIRED if column not in df.columns]
    if missing:
        return [f"missing columns: {', '.join(missing)}"]
    if not len(df):
        return ["no rows"]
    return _value_problems(df) + _name_problems(df)


def _value_problems(frame: Any) -> list[str]:
    """What is wrong with the numbers and the verified flags of a catalog file."""
    problems = []
    for column, allow_empty in (
        ("pmid", False),
        ("paper_year", False),
        ("num_images", True),
        ("num_patients", True),
    ):
        if count := _not_whole(frame[column], allow_empty):
            problems.append(f"{column}: {count} rows are not whole numbers")
    flags = frame["verified"].dropna()
    if count := int((~flags.isin([0, 1])).sum()):
        problems.append(f"verified: {count} rows are neither 1, 0 nor empty")
    return problems


def _name_problems(frame: Any) -> list[str]:
    """What is wrong with the dataset names of a catalog file: each row needs one of its own."""
    problems = []
    names = frame["name"].astype(str).str.strip()
    if count := int((frame["name"].isna() | (names == "")).sum()):
        problems.append(f"name: {count} rows have none")
    if count := int(names[frame["name"].notna()].duplicated().sum()):
        problems.append(f"name: {count} rows repeat the name of another row")
    return problems


def diff(old: bytes, new: bytes) -> dict[str, Any]:
    """Rows added, removed and changed between two catalog files, by dataset name."""
    before = read_catalog(old, cells_as_text=True)
    after = read_catalog(new, cells_as_text=True)
    before_rows = {row["name"]: row for row in before.to_dict("records")}
    after_rows = {row["name"]: row for row in after.to_dict("records")}
    shared = [column for column in after.columns if column in before.columns]
    changed, per_column = [], Counter[str]()
    for name in sorted(before_rows.keys() & after_rows.keys()):
        differing = [
            column for column in shared if before_rows[name][column] != after_rows[name][column]
        ]
        if differing:
            changed.append({"name": name, "columns": differing})
            per_column.update(differing)
    return {
        "rows_before": len(before),
        "rows_after": len(after),
        "added": sorted(after_rows.keys() - before_rows.keys()),
        "removed": sorted(before_rows.keys() - after_rows.keys()),
        "changed": changed,
        "changed_columns": dict(sorted(per_column.items())),
        "columns_added": [column for column in after.columns if column not in before.columns],
        "columns_removed": [column for column in before.columns if column not in after.columns],
    }
