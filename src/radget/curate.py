"""Keeping the catalog current: `radget catalog update` and `radget catalog promote`.

update fetches data/radiology_db.csv of radiology_dataset_db as of a commit, tag or branch through the GitHub
REST API (GET /repos/{owner}/{repo}/commits with path and sha: the commit that last changed the file; for a ref
other than the latest, GET /repos/{owner}/{repo} and /compare/{commit}...{default branch}: the commit must be on
the default branch's history; GET /repos/{owner}/{repo}/license with ref: its licence and its text) and
raw.githubusercontent.com, checks that search can read it, and shows the rows added, removed and changed by
dataset name. A token in GITHUB_TOKEN (or GH_TOKEN) is sent to the API only, never stored or logged. Only with
execute does it replace the bundled file and its lock (commit, sha256, size, rows), and only when the file's
shape and licence are the ones radget ships, the licence text is the one NOTICE reproduces, no promoted row of
another paper shares a name with an upstream row, and every registry entry keeps its row. A promoted row whose
paper the new file has is superseded, and leaves the additions file.

promote reads a review file of `radget catalog mine` (radget.mine) and adds the rows a person reviewed, all or
nothing: verified 1 to data/radiology_db_additions.csv, in the catalog's columns, and verified 0 (rejected) to
data/radiology_db_rejected.csv, by PubMed id, which search never reads.
"""

from __future__ import annotations

import base64
import csv
import io
import os
import re
import tempfile
from collections import Counter
from collections.abc import Callable
from pathlib import Path
from typing import Any

from radget import catalog, hashing, http, provenance
from radget.catalog import COLUMNS, REQUIRED, VOCABULARY
from radget.errors import AccessRefused, RadgetError, SourceError
from radget.registry import Dataset

UPSTREAM = "pachterlab/radiology_dataset_db"
UPSTREAM_PATH = "data/radiology_db.csv"
UPSTREAM_LICENCE = "BSD-2-Clause"
GITHUB_API = f"https://api.github.com/repos/{UPSTREAM}"
RAW = f"https://raw.githubusercontent.com/{UPSTREAM}"
GITHUB_HEADERS = {"Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28"}
REF = re.compile(r"^[A-Za-z0-9._/-]{1,100}$")
SHA = re.compile(r"^[0-9a-f]{40}$")
TOKEN_VARS = ("GITHUB_TOKEN", "GH_TOKEN")
LICENCE_TEXT = re.compile(r"BSD 2-Clause License Copyright \(c\) .*?SUCH DAMAGE\.")
# Where the bundled file's commit and row count are named (the tests check them against the lock).
NAMES_COMMIT = ("NOTICE", "src/radget/data/README.md")
NAMES_ROWS = ("README.md", "docs/search.md", "src/radget/data/README.md")
Log = Callable[[str], None]


# ----------------------------------------------------------------------------- radget catalog update


def _frame(data: bytes, text: bool = False) -> Any:
    """A catalog file as a DataFrame (every cell as its text when text is True)."""
    import pandas as pd

    try:
        if text:
            return pd.read_csv(io.BytesIO(data), dtype=str, keep_default_na=False)
        return pd.read_csv(io.BytesIO(data))
    except (ValueError, UnicodeDecodeError) as e:
        raise RadgetError(f"the upstream catalog is not a readable CSV file: {e}") from e


def _not_whole(series: Any, allow_empty: bool) -> int:
    """How many cells of a column are not whole numbers (empty cells count unless allowed)."""
    import pandas as pd

    num = pd.to_numeric(series, errors="coerce")
    bad = (num.isna() & series.notna()) | (num.notna() & (num != num.round()))
    if not allow_empty:
        bad |= series.isna()
    return int(bad.sum())


def check(df: Any) -> list[str]:
    """What keeps a catalog file from replacing the bundled one: missing columns, values search cannot read."""
    missing = [c for c in REQUIRED if c not in df.columns]
    if missing:
        return [f"missing columns: {', '.join(missing)}"]
    if not len(df):
        return ["no rows"]
    problems = []
    for col, allow_empty in (("pmid", False), ("paper_year", False), ("num_images", True), ("num_patients", True)):
        if n := _not_whole(df[col], allow_empty):
            problems.append(f"{col}: {n} rows are not whole numbers")
    flags = df["verified"].dropna()
    if n := int((~flags.isin([0, 1])).sum()):
        problems.append(f"verified: {n} rows are neither 1, 0 nor empty")
    names = df["name"].astype(str).str.strip()
    if n := int((df["name"].isna() | (names == "")).sum()):
        problems.append(f"name: {n} rows have none")
    if n := int(names[df["name"].notna()].duplicated().sum()):
        problems.append(f"name: {n} rows repeat the name of another row")
    return problems


def diff(old: bytes, new: bytes) -> dict[str, Any]:
    """Rows added, removed and changed between two catalog files, by dataset name."""
    a, b = _frame(old, text=True), _frame(new, text=True)
    rows_a = {r["name"]: r for r in a.to_dict("records")}
    rows_b = {r["name"]: r for r in b.to_dict("records")}
    shared = [c for c in b.columns if c in a.columns]
    changed, per_column = [], Counter[str]()
    for name in sorted(rows_a.keys() & rows_b.keys()):
        cols = [c for c in shared if rows_a[name][c] != rows_b[name][c]]
        if cols:
            changed.append({"name": name, "columns": cols})
            per_column.update(cols)
    return {
        "rows_before": len(a),
        "rows_after": len(b),
        "added": sorted(rows_b.keys() - rows_a.keys()),
        "removed": sorted(rows_a.keys() - rows_b.keys()),
        "changed": changed,
        "changed_columns": dict(sorted(per_column.items())),
        "columns_added": [c for c in b.columns if c not in a.columns],
        "columns_removed": [c for c in a.columns if c not in b.columns],
    }


def _github(path: str, params: dict[str, str], not_found: str | None) -> Any:
    """A GitHub REST API answer about the upstream repository; None (or not_found raised) when there is none.

    A token in GITHUB_TOKEN or GH_TOKEN goes in the Authorization header, which radget's HTTP client never
    forwards to a redirect target; it is not stored or logged.
    """
    token = next((t for t in map(os.environ.get, TOKEN_VARS) if t), None)
    headers = GITHUB_HEADERS | ({"Authorization": f"Bearer {token}"} if token else {})
    try:
        return http.get_json(f"{GITHUB_API}/{path}".rstrip("/"), params, headers=headers, timeout=60)
    except AccessRefused as e:
        why = (
            "is the token in GITHUB_TOKEN or GH_TOKEN valid?"
            if token
            else "most often for its limit of 60 requests an hour without a token: set GITHUB_TOKEN, or wait and rerun"
        )
        raise RadgetError(f"GitHub refused the request: {why}") from e
    except SourceError as e:
        if e.code not in (404, 422):
            raise
        if not_found is None:
            return None
        raise RadgetError(not_found) from e


def resolve(ref: str = "latest") -> tuple[str, str]:
    """The commit that last changed the upstream catalog file as of ref (a commit, tag or branch, or "latest").

    Returns:
        The full commit id and its date (UTC, ISO 8601).
    """
    if ref != "latest" and not REF.match(ref):
        raise RadgetError(f"{ref!r} is not a commit, tag or branch name")
    params = {"path": UPSTREAM_PATH, "per_page": "1", **({} if ref == "latest" else {"sha": ref})}
    found = _github("commits", params, f"{UPSTREAM} has no commit, tag or branch {ref!r}")
    if not isinstance(found, list) or not found:
        raise RadgetError(f"{UPSTREAM} has no {UPSTREAM_PATH} as of {ref!r}")
    try:
        commit, date = str(found[0]["sha"]), str(found[0]["commit"]["committer"]["date"])
    except (KeyError, TypeError) as e:
        raise SourceError(f"GitHub answered without a commit id for {ref!r}") from e
    if not SHA.match(commit):
        raise SourceError(f"GitHub answered with {commit[:50]!r} as the commit id for {ref!r}")
    if ref != "latest":
        _on_default_branch(commit)
    return commit, date


def _on_default_branch(commit: str) -> None:
    """Refuse a commit that is not on the history of upstream's default branch (one from a fork, say).

    GitHub serves the commits of every fork through the parent repository's URLs.
    """
    repo = _github("", {}, f"{UPSTREAM} is not on GitHub")
    branch = repo.get("default_branch") if isinstance(repo, dict) else None
    if not isinstance(branch, str) or not REF.match(branch):
        raise SourceError(f"GitHub answered without the default branch of {UPSTREAM}")
    found = _github(f"compare/{commit}...{branch}", {"per_page": "1"}, None)
    if not isinstance(found, dict) or found.get("status") not in ("ahead", "identical"):
        raise RadgetError(
            f"{commit[:7]} is not on the history of {UPSTREAM}'s {branch} branch: radget takes the catalog only "
            "from commits the Pachter Lab merged"
        )


def licence_at(commit: str) -> tuple[str | None, str]:
    """The SPDX id GitHub gives the upstream repository's licence file at a commit, and the file's text.

    The id is None when GitHub names none, the text empty when GitHub gives none.
    """
    found = _github("license", {"ref": commit}, None)
    if not isinstance(found, dict):
        return None, ""
    spdx = (found.get("license") or {}).get("spdx_id")
    content = found.get("content")
    text = base64.b64decode(content).decode(errors="replace") if isinstance(content, str) else ""
    return (str(spdx) if spdx else None), text


def licence_texts(text: str) -> set[str]:
    """The BSD 2-Clause licences a text reproduces, from their title to their last sentence, whitespace collapsed."""
    return set(LICENCE_TEXT.findall(" ".join(text.split())))


def _notice_problem(commit: str, licence: str) -> str | None:
    """Why the upstream licence text at a commit is not one NOTICE reproduces; None when it is, or with no NOTICE."""
    tree = catalog.source_tree()
    if tree is None:  # an installed copy: NOTICE is not beside the package, and execute is refused anyway
        return None
    if licence_texts(licence) & licence_texts((tree / "NOTICE").read_text()):
        return None
    holder = next((line.strip() for line in licence.splitlines() if line.strip().startswith("Copyright")), "none")
    return (
        f"the licence text of {UPSTREAM} at {commit[:7]} (copyright line: {holder[:100]!r}) is not the one NOTICE "
        "reproduces: reproduce it in NOTICE and src/radget/pubmed.py, then run update again"
    )


def _against_additions(new: Any) -> tuple[Any, set[int], list[str]]:
    """The promoted rows set against a new upstream file: those that stay, the PubMed ids it supersedes, clashes.

    A promoted row whose paper the new file has is superseded (upstream now curates it). A promoted row of
    another paper whose name a row of the new file uses would give two rows one name: a clash.
    """
    extra = catalog.additions()
    pmids = extra["pmid"].astype(int)
    gone = pmids.isin(set(new["pmid"].astype(int)))
    names = {str(n).casefold() for n in new["name"]}
    clash = ~gone & extra["name"].astype(str).str.casefold().isin(names)
    clashes = [
        f"{catalog.ADDITIONS.name}: {n!r} (PubMed {p}) is also the name of a row of the new file"
        for n, p in zip(extra["name"][clash], pmids[clash], strict=True)
    ]
    return extra[~gone], {int(p) for p in pmids[gone]}, clashes


def _lost_links(datasets: dict[str, Dataset], df: Any) -> list[str]:
    """Registry catalog entries (name, PubMed id) that have no row in a catalog file."""
    rows = set(zip(df["name"], df["pmid"].astype(int), strict=True))
    return [
        f"{d.dataset_id}: {name} (PubMed {pmid})"
        for d in datasets.values()
        for name, pmid in d.catalog
        if (name, pmid) not in rows
    ]


def update(
    datasets: dict[str, Dataset], ref: str = "latest", execute: bool = False, log: Log = print
) -> dict[str, Any]:
    """Fetch the upstream catalog file as of ref, check it, show what would change; replace the bundled one on execute.

    Nothing is written without execute, and execute is refused when the file's shape or licence is not the one
    radget ships, when a promoted row of another paper has the name of one of its rows, or when it drops a row
    the registry links to (upstream's or a promoted one). Promoted rows of papers the file has are removed.
    """
    import pandas as pd

    if execute:
        _require_source_tree("catalog update")
    commit, committed = resolve(ref)
    log(f"{UPSTREAM}: {UPSTREAM_PATH} last changed in {commit[:7]} ({committed}) as of {ref}")
    with tempfile.TemporaryDirectory() as tmp:
        dest = Path(tmp) / "radiology_db.csv"
        got = http.download(f"{RAW}/{commit}/{UPSTREAM_PATH}", dest, timeout=120)
        data = dest.read_bytes()
    new = _frame(data)
    problems = check(new)
    licence, licence_file = licence_at(commit)
    if licence != UPSTREAM_LICENCE:
        problems.append(
            f"the repository's licence at {commit[:7]} is {licence or 'not stated'}, not {UPSTREAM_LICENCE}"
        )
    if why := _notice_problem(commit, licence_file):
        problems.append(why)
    kept, superseded = catalog.additions(), set[int]()
    if not problems:
        kept, superseded, clashes = _against_additions(new)
        problems += clashes
    current, bundled = catalog.lock(), hashing.sha256(catalog.CATALOG)
    result: dict[str, Any] = {
        "repository": f"https://github.com/{UPSTREAM}",
        "ref": ref,
        "commit": commit,
        "committed": committed,
        "licence": licence,
        "sha256": got.sha256,
        "bytes": got.bytes,
        "rows": len(new),
        "bundled": {"commit": current.get("commit"), "sha256": bundled, "rows": int(current.get("rows", 0))},
        "unchanged": got.sha256 == bundled,
        "problems": problems,
        "superseded_additions": sorted(superseded),
        "registry_links_lost": [] if problems else _lost_links(datasets, pd.concat([new, kept])),
        "changes": None if problems else diff(catalog.CATALOG.read_bytes(), data),
        "applied": False,
    }
    if problems:
        log(f"the file at {commit[:7]} cannot replace the bundled catalog: {'; '.join(problems)}")
    if not execute:
        return result
    if problems or result["registry_links_lost"]:
        why = "; ".join(problems) or f"registry entries lose their rows: {'; '.join(result['registry_links_lost'])}"
        raise RadgetError(f"the catalog at {commit[:7]} was not written: {why}")
    if result["unchanged"] and current.get("commit") == commit:
        log("the bundled catalog is already this file at this commit")
        return result
    provenance.write_bytes(catalog.CATALOG, data)
    provenance.write_json(
        catalog.LOCK,
        {
            "repository": result["repository"],
            "path": UPSTREAM_PATH,
            "commit": commit,
            "committed": committed,
            "licence": licence,
            "sha256": got.sha256,
            "bytes": got.bytes,
            "rows": len(new),
            "recorded_utc": provenance.utc_now(),
        },
    )
    if superseded:
        stay = [r for r in _read_rows(catalog.ADDITIONS)[1] if int(r["pmid"]) not in superseded]
        catalog.write_rows(catalog.ADDITIONS, stay, COLUMNS)
        log(f"{len(superseded)} promoted rows are upstream rows now and left {catalog.ADDITIONS.name}")
    catalog.load.cache_clear()
    result["applied"] = True
    todo = []
    if str(current.get("commit", ""))[:7] != commit[:7]:
        todo.append(f"name commit {commit[:7]} ({committed[:10]}) in {' and '.join(NAMES_COMMIT)}")
    if current.get("rows") != len(new):
        todo.append(f"give the row count {len(new)} in {', '.join(NAMES_ROWS)}")
    if todo:
        result["next"] = "; ".join(todo) + " (the tests check them against the lock)"
    log(f"the bundled catalog is now {UPSTREAM_PATH} at {commit[:7]} ({len(new)} rows)")
    return result


# ----------------------------------------------------------------------------- radget catalog promote


def row_problems(row: dict[str, str]) -> list[str]:
    """What keeps a reviewed row of a review file out of the catalog (a rejected row needs only pmid and title)."""
    get = {c: (row.get(c) or "").strip() for c in COLUMNS}
    errs = []
    if get["verified"] not in ("0", "1"):
        errs.append("verified must be 1 (a public dataset, fields checked) or 0 (rejected)")
    if not get["pmid"].isdigit():
        errs.append("pmid is not a PubMed id")
    if not get["paper_title"]:
        errs.append("paper_title is empty")
    if get["verified"] == "0":
        return errs
    if not get["name"]:
        errs.append("name is empty")
    if not re.fullmatch(r"\d{4}", get["paper_year"]):
        errs.append("paper_year is not a year")
    for col, allowed in VOCABULARY.items():
        if bad := sorted(set(catalog.items(get[col])) - allowed):
            errs.append(f"{col} has {', '.join(bad)}; use {', '.join(sorted(allowed))}")
    for col in ("num_images", "num_patients"):
        if get[col] and not get[col].isdigit():
            errs.append(f"{col} must be a whole number or empty")
    if get["dataset_link"] and not re.match(r"https?://", get["dataset_link"]):
        errs.append("dataset_link must be an http(s) URL or empty")
    for col in ("link_works", "dataset_is_available"):
        if get[col] and get[col].upper() not in ("TRUE", "FALSE"):
            errs.append(f"{col} must be TRUE, FALSE or empty")
    return errs


def _read_rows(path: Path) -> tuple[list[str], list[dict[str, str]]]:
    try:
        with open(path, newline="", encoding="utf-8-sig") as fh:  # -sig: a spreadsheet may add a byte-order mark
            reader = csv.DictReader(fh)
            return list(reader.fieldnames or []), list(reader)
    except UnicodeDecodeError as e:
        raise RadgetError(
            f"{path} is not UTF-8 text (byte {e.start} is not): save it from the spreadsheet as CSV UTF-8, then "
            "run promote again"
        ) from e


def _require_source_tree(command: str) -> None:
    """Refuse `radget <command> --execute` in an installed copy, whose bundled data the next upgrade would replace."""
    if catalog.source_tree() is None:
        raise RadgetError(
            f"radget {command} --execute changes files in radget's source (src/radget/data/), "
            "and this copy of radget is installed, not run from a clone: clone the repository, install it with "
            "pip install -e ., and run it there"
        )


def _append(path: Path, rows: list[dict[str, str]], columns: tuple[str, ...]) -> None:
    """Add rows to a catalog file, after the ones it holds."""
    kept = _read_rows(path)[1] if path.exists() else []
    catalog.write_rows(path, [*kept, *rows], columns)


def promote(review: Path, execute: bool = False, log: Log = print) -> dict[str, Any]:
    """The reviewed rows of a review file: verified 1 joins the catalog's additions, verified 0 its rejections.

    Rows whose verified cell is empty are pending and stay out. A paper the catalog already has, or that was
    rejected before, is skipped. Execute is all or nothing: one reviewed row with a problem stops it.
    """
    if execute:
        _require_source_tree("catalog promote")
    if not review.is_file():
        raise RadgetError(f"{review}: no such review file")
    fields, rows = _read_rows(review)
    rows = [{c: catalog.as_written(v) if isinstance(v, str) else v for c, v in row.items()} for row in rows]
    if missing := [c for c in COLUMNS if c not in fields]:
        raise RadgetError(f"{review} lacks catalog columns ({', '.join(missing)}): is it a radget catalog mine file?")
    df = catalog.load()
    known_pmids, rejected = {int(p) for p in df["pmid"]}, catalog.rejected()
    known_names = {str(n).casefold() for n in df["name"]}
    add: list[dict[str, str]] = []
    reject: list[dict[str, str]] = []
    already, already_rejected, problems, pmids, names = [], [], [], set(), set()
    pending, now = 0, provenance.utc_now()
    for line, row in enumerate(rows, start=2):
        flag, pmid = (row.get("verified") or "").strip(), (row.get("pmid") or "").strip()
        name = (row.get("name") or "").strip()
        if not flag:
            pending += 1
            continue
        if pmid.isdigit() and int(pmid) in known_pmids:
            already.append(f"{name or '(no name)'} (PubMed {pmid})")
            continue
        if pmid.isdigit() and int(pmid) in rejected:
            already_rejected.append(f"PubMed {pmid}")
            continue
        errs = row_problems(row)
        if pmid in pmids:
            errs.append("another reviewed row has this PubMed id")
        pmids.add(pmid)
        if flag != "0":
            if name and (name.casefold() in known_names or name.casefold() in names):
                errs.append(f"the catalog or another reviewed row already has a dataset named {name!r}")
            names.add(name.casefold())
        if errs:
            problems += [f"line {line} (PubMed {pmid or '?'}): {e}" for e in errs]
        elif flag == "1":
            add.append({c: (row.get(c) or "").strip() for c in COLUMNS})
        else:
            title, reason = (row.get("paper_title") or "").strip(), (row.get("Comments") or "").strip()
            reject.append({"pmid": pmid, "paper_title": title, "reason": reason, "date_rejected": now})
    result: dict[str, Any] = {
        "review": str(review),
        "rows": len(rows),
        "pending": pending,
        "to_add": [{"name": r["name"], "pmid": int(r["pmid"])} for r in add],
        "to_reject": [{"pmid": int(r["pmid"]), "paper_title": r["paper_title"]} for r in reject],
        "already_in_catalog": already,
        "already_rejected": already_rejected,
        "problems": problems,
        "applied": False,
    }
    if not execute:
        return result
    if problems:
        more = f" (and {len(problems) - 1} more)" if len(problems) > 1 else ""
        raise RadgetError(f"{review}: fix the reviewed rows first, nothing was added: {problems[0]}{more}")
    if add:
        _append(catalog.ADDITIONS, add, COLUMNS)
        log(f"added {len(add)} rows to {catalog.ADDITIONS.name}")
    if reject:
        _append(catalog.REJECTED, reject, catalog.REJECTED_COLUMNS)
        log(f"recorded {len(reject)} rejected papers in {catalog.REJECTED.name}")
    if add or reject:
        catalog.load.cache_clear()
        result["applied"] = True
    return result
