"""Read the cells of an Excel workbook (.xlsx) as text, with the standard library.

Clinical tables are plain grids, so this reads values only: shared and inline strings, numbers as
the file stores them, and booleans. Formulas give their stored result. Dates are not converted:
they come as Excel's day number.
"""

from __future__ import annotations

import re
import zipfile
from pathlib import Path
from typing import IO
from xml.etree import ElementTree

from radget.errors import RadgetError

LARGEST = 200_000_000  # bytes of one part unpacked; no clinical table comes near it
COLUMNS = 16_384  # the most that a sheet can have
CELLS = 20_000_000  # of one sheet, empty ones between others included
MAIN = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
RELATION = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id"
PACKAGE = "{http://schemas.openxmlformats.org/package/2006/relationships}"


def rows(path: Path, sheet: str = "") -> list[list[str]]:
    """The rows of one sheet, each cell as text ("" when empty), without rows that are all empty.

    Args:
        path: the workbook.
        sheet: the sheet's name (default: the first).

    Raises:
        RadgetError: the file is not a workbook, or has no such sheet.
    """
    try:
        with zipfile.ZipFile(path) as book:
            strings = _shared_strings(book)
            return _grid(_root(book, _sheet_part(book, sheet)), strings)
    except (zipfile.BadZipFile, ElementTree.ParseError, KeyError, ValueError, IndexError) as e:
        raise RadgetError(f"not a readable Excel workbook: {type(e).__name__}") from e


def _root(book: zipfile.ZipFile, part: str) -> ElementTree.Element:
    if book.getinfo(part).file_size > LARGEST:
        raise RadgetError(f"a part of the workbook unpacks to over {LARGEST // 10**6} MB")
    stream: IO[bytes]
    with book.open(part) as stream:
        content = stream.read(LARGEST)
    root: ElementTree.Element = ElementTree.fromstring(
        content, parser=ElementTree.XMLParser(target=_NoDoctype())
    )
    return root


class _NoDoctype(ElementTree.TreeBuilder):
    """Stops at a document type, whatever the encoding: it could declare entities."""

    def doctype(self, name: str, pubid: str | None, system: str | None) -> None:
        """Called before anything that the document type declares is read."""
        raise RadgetError("the workbook declares a document type, which no Excel file does")


def _shared_strings(book: zipfile.ZipFile) -> list[str]:
    if "xl/sharedStrings.xml" not in book.namelist():
        return []
    return [_text(item) for item in _root(book, "xl/sharedStrings.xml").iter(f"{MAIN}si")]


def _text(item: ElementTree.Element) -> str:
    """The text of a string, over its runs. Phonetic guides (rPh) are not part of it."""
    runs = [item.find(f"{MAIN}t"), *(run.find(f"{MAIN}t") for run in item.findall(f"{MAIN}r"))]
    return "".join(run.text or "" for run in runs if run is not None)


def _sheet_part(book: zipfile.ZipFile, sheet: str) -> str:
    """The part of the workbook that holds a sheet."""
    listed = {
        entry.attrib["name"]: entry.attrib[RELATION]
        for entry in _root(book, "xl/workbook.xml").iter(f"{MAIN}sheet")
    }
    if not listed or (sheet and sheet not in listed):
        raise RadgetError(f"the workbook has no sheet {sheet!r}: it has {', '.join(listed)}")
    wanted = listed[sheet] if sheet else next(iter(listed.values()))
    for relation in _root(book, "xl/_rels/workbook.xml.rels").iter(f"{PACKAGE}Relationship"):
        if relation.attrib["Id"] == wanted:
            target = relation.attrib["Target"]
            return target.lstrip("/") if target.startswith("/") else f"xl/{target}"
    raise RadgetError("the workbook does not say where its sheet is")


def _grid(sheet: ElementTree.Element, strings: list[str]) -> list[list[str]]:
    """The rows. A cell to the right of the first row, which names the columns, is left out.

    Raises:
        RadgetError: the rows have more cells, empty ones included, than any clinical table.
    """
    found: list[list[str]] = []
    total = 0
    for row in sheet.iter(f"{MAIN}row"):
        cells: dict[int, str] = {}
        column = -1
        for cell in row.iter(f"{MAIN}c"):
            column = _column(cell.attrib["r"]) if "r" in cell.attrib else column + 1
            if not found or column < len(found[0]):
                cells[column] = _value(cell, strings)
        if any(cells.values()):
            width = max(cells) + 1
            total += width
            if total > CELLS:
                raise RadgetError(f"the sheet has more than {CELLS:,} cells")
            found.append([cells.get(place, "") for place in range(width)])
    return found


def _column(reference: str) -> int:
    """The number of a cell's column, from 0: A1 is 0, AA7 is 26.

    Raises:
        ValueError: no sheet has a column that far out.
    """
    letters = re.match(r"[A-Z]+", reference)
    number = 0
    for letter in letters.group(0) if letters else "A":
        number = number * 26 + ord(letter) - 64
    if number > COLUMNS:
        raise ValueError(reference)
    return number - 1


def _value(cell: ElementTree.Element, strings: list[str]) -> str:
    kind = cell.attrib.get("t", "n")
    if kind == "inlineStr":
        inline = cell.find(f"{MAIN}is")
        return _text(inline) if inline is not None else ""
    value = cell.find(f"{MAIN}v")
    if value is None or value.text is None or kind == "e":  # e: an error such as #N/A
        return ""
    if kind == "s":
        return strings[int(value.text)]
    if kind == "b":
        return "True" if value.text == "1" else "False"
    return value.text
