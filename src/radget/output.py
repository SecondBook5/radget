"""How results leave radget: JSON or CSV on the command line, DataFrames or dicts in Python.

Progress goes to stderr through the "radget" logger (silenced by -q / verbose=False), so that stdout carries
only the machine-readable result. A note, a line that qualifies a result (how a search read its words, a caveat on
its counts), goes to stderr too but survives -q: a caller who parses stdout still gets it.
"""

from __future__ import annotations

import csv
import io
import json
import logging
import sys
from pathlib import Path
from typing import Any

logger = logging.getLogger("radget")


def configure(verbose: bool = True) -> None:
    """Send radget's log lines to stderr (INFO), or only warnings when not verbose."""
    if not logger.handlers:
        handler = logging.StreamHandler(sys.stderr)
        handler.setFormatter(logging.Formatter("%(message)s"))
        logger.addHandler(handler)
        logger.propagate = False
    logger.setLevel(logging.INFO if verbose else logging.WARNING)


def log(message: str) -> None:
    """One progress line on stderr (unless quiet)."""
    logger.info(message)


def note(message: str) -> None:
    """One line on stderr that qualifies the result, shown even when quiet."""
    logger.warning(message)


def records_to_csv(records: list[dict[str, Any]]) -> str:
    """A list of flat dicts as CSV text (lists joined with ';')."""
    buf = io.StringIO()
    fields: list[str] = []
    for r in records:
        fields.extend(k for k in r if k not in fields)
    w = csv.DictWriter(buf, fieldnames=fields or ["empty"], lineterminator="\n")
    w.writeheader()
    for r in records:
        w.writerow({k: ";".join(map(str, v)) if isinstance(v, list | tuple) else v for k, v in r.items()})
    return buf.getvalue()


def render(result: Any, as_csv: bool = False) -> str:
    """The text the command line prints for a result."""
    if isinstance(result, str):
        return result if result.endswith("\n") else result + "\n"
    if as_csv and isinstance(result, list):
        return records_to_csv(result)
    return json.dumps(result, indent=2, default=str) + "\n"


def emit(result: Any, out: str | Path | None = None, as_csv: bool = False) -> None:
    """Print a result to stdout, or write it to out."""
    text = render(result, as_csv)
    if out:
        Path(out).parent.mkdir(parents=True, exist_ok=True)
        Path(out).write_text(text)
        log(f"written to {out}")
    else:
        sys.stdout.write(text)


def table(records: list[dict[str, Any]], as_json: bool, out: str | Path | None = None) -> Any:
    """Python API return for tabular results: a DataFrame, or the records when as_json; saved to out."""
    if out:
        p = Path(out)
        emit(records, p, as_csv=p.suffix.lower() == ".csv")
    if as_json:
        return records
    import pandas as pd

    return pd.DataFrame(records)
