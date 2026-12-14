"""radget catalog update: fetch the upstream catalog file, check it, and replace the bundled one.

The file is taken as of a commit, tag or branch, through the GitHub REST API and
raw.githubusercontent.com. Without execute, the rows added, removed and changed are only shown. A
token in GITHUB_TOKEN (or GH_TOKEN) is sent to the API only, and is never stored or logged.
"""

from __future__ import annotations

import base64
import os
import re
import tempfile
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any, NamedTuple

from radget import hashing, provenance
from radget.curation.catalog_checks import check, diff, read_catalog
from radget.curation.catalog_promotion import promote, read_rows, row_problems
from radget.discovery import catalog
from radget.discovery.catalog import COLUMNS
from radget.errors import AccessRefused, RadgetError, SourceError
from radget.fetching import http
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
# The files that name the bundled file's commit and row count; the tests check them against the
# lock.
NAMES_COMMIT = ("NOTICE", "src/radget/data/README.md")
NAMES_ROWS = ("README.md", "docs/search.md", "src/radget/data/README.md")
Log = Callable[[str], None]
# check, diff, promote and row_problems live in the modules beside this one; they are part of this
# module's interface too.
__all__ = [
    "check",
    "diff",
    "licence_at",
    "licence_texts",
    "promote",
    "resolve",
    "row_problems",
    "update",
]


# ----------------------------------------------------------------------
# The upstream repository on GitHub
# ----------------------------------------------------------------------


def _github(path: str, params: dict[str, str], not_found: str | None) -> Any:
    """The GitHub REST API's answer about the upstream repository.

    When GitHub has none, raise RadgetError(not_found), or return None if not_found is None. A token
    from GITHUB_TOKEN or GH_TOKEN goes in the Authorization header. radget's HTTP client never
    forwards that header to a redirect target, and the token is not stored or logged.
    """
    token = next((value for value in map(os.environ.get, TOKEN_VARS) if value), None)
    headers = GITHUB_HEADERS | ({"Authorization": f"Bearer {token}"} if token else {})
    try:
        return http.get_json(
            f"{GITHUB_API}/{path}".rstrip("/"), params, headers=headers, timeout=60
        )
    except AccessRefused as e:
        why = (
            "is the token in GITHUB_TOKEN or GH_TOKEN valid?"
            if token
            else (
                "most often for its limit of 60 requests an hour without a token: set "
                "GITHUB_TOKEN, or wait and rerun"
            )
        )
        raise RadgetError(f"GitHub refused the request: {why}") from e
    except SourceError as e:
        if e.code not in (404, 422):
            raise
        if not_found is None:
            return None
        raise RadgetError(not_found) from e


def resolve(ref: str = "latest") -> tuple[str, str]:
    """The commit that last changed the upstream catalog file, as of ref.

    It asks GET /repos/{owner}/{repo}/commits with path and sha.

    Args:
        ref: a commit, tag or branch, or "latest".

    Returns:
        The full commit id and its date (UTC, ISO 8601).

    Raises:
        RadgetError: ref is not such a name, upstream has none such, or it is not on the history of
            upstream's default branch.
        SourceError: GitHub did not answer with a commit id.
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
    """Refuse a commit that is not on the history of upstream's default branch.

    GitHub serves the commits of every fork through the parent repository's URLs, so a commit id
    alone may come from a fork. It asks GET /repos/{owner}/{repo} and /compare/{commit}...{branch}.
    """
    repo = _github("", {}, f"{UPSTREAM} is not on GitHub")
    branch = repo.get("default_branch") if isinstance(repo, dict) else None
    if not isinstance(branch, str) or not REF.match(branch):
        raise SourceError(f"GitHub answered without the default branch of {UPSTREAM}")
    found = _github(f"compare/{commit}...{branch}", {"per_page": "1"}, None)
    if not isinstance(found, dict) or found.get("status") not in ("ahead", "identical"):
        raise RadgetError(
            f"{commit[:7]} is not on the history of {UPSTREAM}'s {branch} branch: radget takes the "
            "catalog only from commits the Pachter Lab merged"
        )


def licence_at(commit: str) -> tuple[str | None, str]:
    """The upstream repository's licence file at a commit, as GitHub gives it.

    It asks GET /repos/{owner}/{repo}/license with ref.

    Args:
        commit: the commit.

    Returns:
        The SPDX id (None when GitHub names none) and the file's text (empty when GitHub gives
        none).
    """
    found = _github("license", {"ref": commit}, None)
    if not isinstance(found, dict):
        return None, ""
    spdx = (found.get("license") or {}).get("spdx_id")
    content = found.get("content")
    text = base64.b64decode(content).decode(errors="replace") if isinstance(content, str) else ""
    return (str(spdx) if spdx else None), text


def licence_texts(text: str) -> set[str]:
    """The BSD 2-Clause licences that a text reproduces, with whitespace collapsed.

    Each runs from its title to its last sentence.
    """
    return set(LICENCE_TEXT.findall(" ".join(text.split())))


def _notice_problem(commit: str, licence: str) -> str | None:
    """Why NOTICE does not reproduce upstream's licence text at a commit.

    None when it does, or when there is no NOTICE to compare with.
    """
    tree = catalog.source_tree()
    # An installed copy has no NOTICE beside the package; execute is refused there anyway.
    if tree is None:
        return None
    if licence_texts(licence) & licence_texts((tree / "NOTICE").read_text(encoding="utf-8")):
        return None
    holder = next(
        (line.strip() for line in licence.splitlines() if line.strip().startswith("Copyright")),
        "none",
    )
    return (
        f"the licence text of {UPSTREAM} at {commit[:7]} (copyright line: {holder[:100]!r}) is not "
        "the one NOTICE reproduces: reproduce it in NOTICE and src/radget/curation/pubmed.py, then "
        "run update again"
    )


# ----------------------------------------------------------------------
# What stands against an update
# ----------------------------------------------------------------------


class _Additions(NamedTuple):
    """The promoted rows set against a new upstream file."""

    kept: Any  # the promoted rows that stay, as a DataFrame
    superseded: set[int]  # the PubMed ids of the promoted rows the file has now
    clashes: list[str]  # the problems of the names that two rows would share


def _against_additions(new: Any) -> _Additions:
    """The promoted rows set against a new upstream file.

    A promoted row is superseded when the new file has its paper: upstream now curates it. A
    promoted row of another paper clashes when the new file uses its name, since two rows would
    then share one name.
    """
    promoted = catalog.additions()
    pmids = promoted["pmid"].astype(int)
    gone = pmids.isin(set(new["pmid"].astype(int)))
    names = {str(name).casefold() for name in new["name"]}
    clashing = ~gone & promoted["name"].astype(str).str.casefold().isin(names)
    clashes = [
        f"{catalog.ADDITIONS.name}: {name!r} (PubMed {pmid}) is also the name of a row of the new "
        "file"
        for name, pmid in zip(promoted["name"][clashing], pmids[clashing], strict=True)
    ]
    return _Additions(promoted[~gone], {int(pmid) for pmid in pmids[gone]}, clashes)


def _lost_links(datasets: dict[str, Dataset], frame: Any) -> list[str]:
    """The registry's catalog entries (name, PubMed id) with no row in a catalog file."""
    rows = set(zip(frame["name"], frame["pmid"].astype(int), strict=True))
    return [
        f"{dataset.dataset_id}: {name} (PubMed {pmid})"
        for dataset in datasets.values()
        for name, pmid in dataset.catalog
        if (name, pmid) not in rows
    ]


# ----------------------------------------------------------------------
# radget catalog update
# ----------------------------------------------------------------------


def _download(commit: str) -> tuple[bytes, http.Fetched]:
    """The upstream catalog file at a commit, and what the download says of it."""
    with tempfile.TemporaryDirectory() as tmp:
        dest = Path(tmp) / "radiology_db.csv"
        fetched = http.download(f"{RAW}/{commit}/{UPSTREAM_PATH}", dest, timeout=120)
        return dest.read_bytes(), fetched


@dataclass
class _Candidate:
    """The upstream file at one commit, and what stands against taking it."""

    commit: str
    committed: str
    data: bytes
    fetched: http.Fetched
    rows: Any  # the file as a DataFrame
    licence: str | None
    problems: list[str]
    kept: Any  # the promoted rows that stay
    superseded: set[int]  # the PubMed ids of the promoted rows the file has now


def _candidate(ref: str, log: Log) -> _Candidate:
    """Fetch the upstream file as of ref and check that it can replace the bundled one."""
    commit, committed = resolve(ref)
    log(f"{UPSTREAM}: {UPSTREAM_PATH} last changed in {commit[:7]} ({committed}) as of {ref}")
    data, fetched = _download(commit)
    new = read_catalog(data)
    problems = check(new)
    licence, licence_file = licence_at(commit)
    if licence != UPSTREAM_LICENCE:
        problems.append(
            f"the repository's licence at {commit[:7]} is {licence or 'not stated'}, not "
            f"{UPSTREAM_LICENCE}"
        )
    if why := _notice_problem(commit, licence_file):
        problems.append(why)
    kept, superseded = catalog.additions(), set[int]()
    if not problems:
        kept, superseded, clashes = _against_additions(new)
        problems += clashes
    return _Candidate(
        commit=commit,
        committed=committed,
        data=data,
        fetched=fetched,
        rows=new,
        licence=licence,
        problems=problems,
        kept=kept,
        superseded=superseded,
    )


def _report(
    candidate: _Candidate, *, ref: str, current: dict[str, Any], datasets: dict[str, Dataset]
) -> dict[str, Any]:
    """What update returns, before anything is written. current is the bundled file's lock."""
    import pandas as pd

    bundled = hashing.sha256(catalog.CATALOG)
    problems = candidate.problems
    return {
        "repository": f"https://github.com/{UPSTREAM}",
        "ref": ref,
        "commit": candidate.commit,
        "committed": candidate.committed,
        "licence": candidate.licence,
        "sha256": candidate.fetched.sha256,
        "bytes": candidate.fetched.bytes,
        "rows": len(candidate.rows),
        "bundled": {
            "commit": current.get("commit"),
            "sha256": bundled,
            "rows": int(current.get("rows", 0)),
        },
        "unchanged": candidate.fetched.sha256 == bundled,
        "problems": problems,
        "superseded_additions": sorted(candidate.superseded),
        "registry_links_lost": []
        if problems
        else _lost_links(datasets, pd.concat([candidate.rows, candidate.kept])),
        "changes": None if problems else diff(catalog.CATALOG.read_bytes(), candidate.data),
        "applied": False,
    }


def _refuse_unwritable(result: dict[str, Any]) -> None:
    """Refuse to write a file with problems, or one that drops a row the registry links to."""
    problems = result["problems"]
    if problems or result["registry_links_lost"]:
        why = (
            "; ".join(problems)
            or f"registry entries lose their rows: {'; '.join(result['registry_links_lost'])}"
        )
        raise RadgetError(f"the catalog at {result['commit'][:7]} was not written: {why}")


def _write_catalog(candidate: _Candidate, result: dict[str, Any], log: Log) -> None:
    """Replace the bundled file and its lock, and remove the superseded promoted rows."""
    provenance.write_bytes(catalog.CATALOG, candidate.data)
    provenance.write_json(
        catalog.LOCK,
        {
            "repository": result["repository"],
            "path": UPSTREAM_PATH,
            "commit": candidate.commit,
            "committed": candidate.committed,
            "licence": candidate.licence,
            "sha256": candidate.fetched.sha256,
            "bytes": candidate.fetched.bytes,
            "rows": len(candidate.rows),
            "recorded_utc": provenance.utc_now(),
        },
    )
    if superseded := candidate.superseded:
        _, promoted = read_rows(catalog.ADDITIONS)
        stay = [row for row in promoted if int(row["pmid"]) not in superseded]
        catalog.write_rows(catalog.ADDITIONS, stay, COLUMNS)
        log(
            f"{len(superseded)} promoted rows are upstream rows now and left "
            f"{catalog.ADDITIONS.name}"
        )


def _left_to_edit(candidate: _Candidate, current: dict[str, Any]) -> list[str]:
    """What a person still edits: the files that name the commit or the row count."""
    todo = []
    commit, rows = candidate.commit, len(candidate.rows)
    if str(current.get("commit", ""))[:7] != commit[:7]:
        todo.append(
            f"name commit {commit[:7]} ({candidate.committed[:10]}) in {' and '.join(NAMES_COMMIT)}"
        )
    if current.get("rows") != rows:
        todo.append(f"give the row count {rows} in {', '.join(NAMES_ROWS)}")
    return todo


def update(
    datasets: dict[str, Dataset], ref: str = "latest", execute: bool = False, log: Log = print
) -> dict[str, Any]:
    """Fetch the upstream catalog file as of ref, check it and show what would change.

    With execute, replace the bundled file and its lock, and drop the promoted rows of papers that
    the new file has. Nothing is written without execute.

    Args:
        datasets: the registry, whose catalog entries must keep their rows.
        ref: a commit, tag or branch of the upstream repository, or "latest".
        execute: write the file.
        log: progress lines.

    Returns:
        The commit, the file's licence, sha256 and size, the rows added, removed and changed, every
        problem, and whether the file was written.

    Raises:
        RadgetError: ref cannot be resolved. With execute, also when:

            - this copy of radget is installed;
            - the file's shape or licence (its text included) is not the one radget ships;
            - a promoted row of another paper has the name of one of its rows;
            - it drops a row that the registry links to.
    """
    if execute:
        catalog.require_source_tree("catalog update")
    candidate = _candidate(ref, log)
    current = catalog.lock()
    result = _report(candidate, ref=ref, current=current, datasets=datasets)
    commit, rows = candidate.commit, len(candidate.rows)
    if candidate.problems:
        why = "; ".join(candidate.problems)
        log(f"the file at {commit[:7]} cannot replace the bundled catalog: {why}")
    if not execute:
        return result
    _refuse_unwritable(result)
    if result["unchanged"] and current.get("commit") == commit:
        log("the bundled catalog is already this file at this commit")
        return result
    _write_catalog(candidate, result, log)
    catalog.load.cache_clear()
    result["applied"] = True
    if todo := _left_to_edit(candidate, current):
        result["next"] = "; ".join(todo) + " (the tests check them against the lock)"
    log(f"the bundled catalog is now {UPSTREAM_PATH} at {commit[:7]} ({rows} rows)")
    return result
