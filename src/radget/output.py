"""How results leave radget: JSON or CSV on the command line, DataFrames or dicts in Python.

Progress goes to stderr through the "radget" logger (silenced by -q / verbose=False), so that
stdout carries only the machine-readable result. A note, a line that qualifies a result (how a
search read its words, a caveat on its counts), goes to stderr too but survives -q: a caller who
parses stdout still gets it.
"""

from __future__ import annotations

import csv
import errno
import io
import json
import logging
import os
import re
import stat
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

from radget import provenance

logger = logging.getLogger("radget")
# What the shell has open already, perhaps with "> file" or ">> file"
OPEN_STREAM = re.compile(r"/dev/(stdout|stderr)|/(?:dev|proc/self)/fd/(\d+)")

PathLike = str | Path | None
Log = Callable[[str], None]  # takes one progress line


def configure(verbose: bool = True) -> None:
    """Send radget's log lines to stderr (INFO), or only warnings when not verbose."""
    if not logger.handlers:
        handler = logging.StreamHandler(sys.stderr)
        handler.setFormatter(logging.Formatter("%(message)s"))
        logger.addHandler(handler)
        logger.propagate = False
    logger.setLevel(logging.INFO if verbose else logging.WARNING)


def log(message: str) -> None:
    """One progress line on stderr, unless quiet."""
    logger.info(message)


def note(message: str) -> None:
    """One line on stderr that qualifies the result, shown even when quiet."""
    logger.warning(message)


def records_to_csv(records: list[dict[str, Any]]) -> str:
    """Flat dicts as CSV text. A list value is joined with ';'."""
    buffer = io.StringIO()
    fields: list[str] = []
    for record in records:
        fields.extend(key for key in record if key not in fields)
    writer = csv.DictWriter(buffer, fieldnames=fields or ["empty"], lineterminator="\n")
    writer.writeheader()
    for record in records:
        writer.writerow({key: _cell(value) for key, value in record.items()})
    return buffer.getvalue()


def _cell(value: Any) -> Any:
    return ";".join(map(str, value)) if isinstance(value, list | tuple) else value


def render(result: Any, as_csv: bool = False) -> str:
    """The text the command line prints for a result."""
    if isinstance(result, str):
        return result if result.endswith("\n") else result + "\n"
    if as_csv and isinstance(result, list):
        return records_to_csv(result)
    return json.dumps(result, indent=2, default=str) + "\n"


def private_file(out: PathLike) -> bool:
    """Whether save(private=True) leaves what it writes to out to its owner alone.

    It does in a file, new or not. A stream that is open, a pipe or a device goes where it leads.
    """
    if not out:
        return False
    path = Path(out)
    return not OPEN_STREAM.fullmatch(str(path)) and (path.is_file() or not path.exists())


def save(text: str, out: str | Path, private: bool = False) -> None:
    """Write text to a file the user names, replacing what it holds: whole, or not at all.

    A link is followed, a file that is there keeps its mode, and a pipe or a device (/dev/stdout)
    is written to as it is.

    Args:
        text: what to write.
        out: the file.
        private: the text can hold patient ids, so only its owner may read the file (mode 600).
            A stream or a device has no such mode: see private_file.

    Raises:
        PermissionError: the file cannot be written to, as everything radget downloads.
        OSError: the write fails.
    """
    path = Path(out)
    if stream := OPEN_STREAM.fullmatch(str(path)):
        sys.stdout.flush()
        number = {"stdout": 1, "stderr": 2}.get(stream[1]) or int(stream[2])
        with os.fdopen(os.dup(number), "w", encoding="utf-8") as fh:  # it goes on where it is
            fh.write(text)
        return
    if path.exists() and not path.is_file():
        path.write_text(text, encoding="utf-8")
        return
    path = Path(os.path.realpath(path))
    if not path.exists():
        provenance.write_text(path, text, private=private)
        return
    if not os.access(path, os.W_OK):  # a rename over it would still succeed, so ask first
        raise PermissionError(errno.EACCES, os.strerror(errno.EACCES), str(path))
    if not os.access(path.parent, os.W_OK):  # no temporary file can be made beside it
        if private:
            path.chmod(provenance.PRIVATE_FILE)
        path.write_text(text, encoding="utf-8")
        return
    mode = provenance.PRIVATE_FILE if private else stat.S_IMODE(path.stat().st_mode)
    provenance.write_text(path, text, private=not mode & stat.S_IROTH)
    path.chmod(mode)


def emit(
    result: Any, out: str | Path | None = None, as_csv: bool = False, private: bool = False
) -> None:
    """Print a result to stdout, or write it to out, for its owner alone when private."""
    text = render(result, as_csv)
    if out:
        save(text, out, private)
        log(f"written to {out}")
    else:
        sys.stdout.write(text)


def save_result(result: dict[str, Any], out: PathLike) -> dict[str, Any]:
    """Also write a run's result to out (JSON), as -o does on the command line."""
    if out:
        emit(result, out)
    return result


def table(
    records: list[dict[str, Any]],
    as_json: bool,
    out: str | Path | None = None,
    private: bool = False,
) -> Any:
    """The Python API's table: a DataFrame, or the records when as_json; also saved to out."""
    if out:
        path = Path(out)
        emit(records, path, as_csv=path.suffix.lower() == ".csv", private=private)
    if as_json:
        return records
    import pandas as pd

    return pd.DataFrame(records)
