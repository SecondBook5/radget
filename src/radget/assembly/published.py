"""Read a published clinical table as rows of text: CSV, TSV, Biotab, JSON, Excel or Parquet.

Every cell stays as the source wrote it, because a cohort's provenance table quotes it. Nothing is
converted, trimmed of meaning or renamed, with one exception: a column name that occurs twice
(TCGA's histologic_diagnosis) gets #2 the second time.
"""

from __future__ import annotations

import csv
import io
import json
from collections import Counter
from pathlib import Path
from typing import Any

from radget.assembly import spreadsheet
from radget.errors import RadgetError

DELIMITERS = {".csv": ",", ".tsv": "\t", ".txt": "\t"}


def rows(path: Path, *, sheet: str = "", skip: int = 0) -> list[dict[str, str]]:
    """The rows of a table, keyed by its column names.

    Args:
        path: the file. Its suffix says its format.
        sheet: the sheet of a workbook (default: the first).
        skip: rows to leave out after the header, such as Biotab's two lines of aliases.

    Raises:
        RadgetError: the format is not one of these, or the file is not what its suffix says.
    """
    suffix = path.suffix.lower()
    if suffix in DELIMITERS:
        reader = csv.reader(io.StringIO(_decoded(path)), delimiter=DELIMITERS[suffix])
        found = _keyed(list(reader))
    elif suffix == ".xlsx":
        found = _keyed(spreadsheet.rows(path, sheet))
    elif suffix == ".json":
        found = _records(path)
    elif suffix == ".parquet":
        found = _parquet(path)
    else:
        raise RadgetError(f"radget does not read {suffix or 'files without a suffix'} tables")
    return found[skip:]


def _decoded(path: Path) -> str:
    """The text of a file in UTF-8, or in the Windows code page that some TCGA tables use."""
    content = path.read_bytes()
    try:
        return content.decode("utf-8-sig")
    except UnicodeDecodeError:
        return content.decode("cp1252", errors="replace")


def _keyed(grid: list[list[str]]) -> list[dict[str, str]]:
    """Rows as dicts by the names in the first one. Cells and names lose outer spaces."""
    if not grid:
        return []
    seen: Counter[str] = Counter()
    names = []
    for cell in grid[0]:
        name = cell.strip()
        seen[name] += 1
        names.append(f"{name}#{seen[name]}" if seen[name] > 1 else name)
    return [
        {
            name: (cells[place].strip() if place < len(cells) else "")
            for place, name in enumerate(names)
            if name
        }
        for cells in grid[1:]
        if any(cell.strip() for cell in cells)
    ]


def _records(path: Path) -> list[dict[str, str]]:
    content = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(content, list) or not all(isinstance(item, dict) for item in content):
        raise RadgetError("the JSON file is not a list of records")
    return [{name: _text(value) for name, value in item.items()} for item in content]


def _parquet(path: Path) -> list[dict[str, str]]:
    import duckdb

    found = duckdb.read_parquet(str(path))
    names = found.columns
    return [dict(zip(names, map(_text, row), strict=True)) for row in found.fetchall()]


def _text(value: Any) -> str:
    """A cell of a typed format as text. Nothing is ""."""
    if value is None:
        return ""
    return json.dumps(value) if isinstance(value, dict | list) else str(value)
