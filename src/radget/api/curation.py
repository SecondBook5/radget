"""The Python API of the maintainers' tools: radget catalog <action> and radget terms <action>.

The functions are also importable from radget and radget.api, where out and verbose are
described.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from radget import registry
from radget.curation import catalog_mining, catalog_updates, term_drafting, term_promotion
from radget.output import PathLike, configure, log, save_result

# Defaults of catalog_mine, which the command line also shows in its help.
MIN_CITATIONS = 25
GRACE_YEARS = 1
LINK_WORKERS = 8


def catalog_update(
    ref: str = "latest",
    execute: bool = False,
    config: PathLike = None,
    out: PathLike = None,
    verbose: bool = True,
) -> dict[str, Any]:
    """Check the upstream catalog at a commit against the bundled one. Write it only on request.

    This is radget catalog update. Without execute nothing is written.

    Args:
        ref: a commit, tag or branch of radiology_dataset_db, or "latest" (its default branch).
        execute: replace the bundled catalog and its lock file.
        config: another registry file, whose catalog links must keep their rows.

    Returns:
        The changes, any problems and what to do next.

    Raises:
        RadgetError: the catalog cannot be read or written.
    """
    configure(verbose)
    result = catalog_updates.update(registry.load(config), ref=ref, execute=execute, log=log)
    return save_result(result, out)


def catalog_mine(
    review: str | Path,
    query: str | None = None,
    mindate: str | None = None,
    maxdate: str | None = None,
    min_citations: int = MIN_CITATIONS,
    grace_years: int = GRACE_YEARS,
    limit: int | None = None,
    check_links: bool = True,
    workers: int = LINK_WORKERS,
    out: PathLike = None,
    verbose: bool = True,
) -> dict[str, Any]:
    """Write the PubMed papers the catalog lacks to a new review file. Add nothing to the catalog.

    This is radget catalog mine. A person then fills in each dataset's fields, sets verified and
    runs catalog_promote.

    Args:
        review: the review file to write (.csv). Neither it nor its provenance record (.json)
            may exist.
        query: a PubMed query (default: the one radiology_dataset_db built the catalog with).
        mindate: earliest publication date: YYYY, YYYY/MM or YYYY/MM/DD.
        maxdate: latest publication date (default with mindate: today).
        min_citations: citations a paper older than the grace period needs (NIH iCite).
        grace_years: papers from this many years back, or newer, need none.
        limit: pilot: only the first N papers PubMed returns.
        check_links: ask each proposed dataset link whether it answers.
        workers: links checked in parallel.

    Returns:
        A summary of what was written.

    Raises:
        RadgetError: the review file exists, or PubMed or iCite cannot be read.
    """
    configure(verbose)
    result = catalog_mining.mine(
        Path(review),
        query=query,
        mindate=mindate,
        maxdate=maxdate,
        min_citations=min_citations,
        grace_years=grace_years,
        limit=limit,
        check_links=check_links,
        workers=workers,
        log=log,
    )
    return save_result(result, out)


def catalog_promote(
    review: str | Path, execute: bool = False, out: PathLike = None, verbose: bool = True
) -> dict[str, Any]:
    """Check the reviewed rows of a review file. Add them to the catalog on request.

    This is radget catalog promote. A reviewed row has verified 1 or 0. Without execute nothing
    is written. With it, every reviewed row must pass.

    Args:
        review: a review file written by catalog_mine, or any CSV file in the catalog's columns.
        execute: add the reviewed rows to the catalog's additions.

    Returns:
        What would be added, or was, and the problems found.

    Raises:
        RadgetError: the file cannot be used, or a row does not pass.
    """
    configure(verbose)
    return save_result(catalog_updates.promote(Path(review), execute=execute, log=log), out)


def terms_draft(
    review: str | Path,
    ncit: str = "latest",
    semantic: bool = False,
    out: PathLike = None,
    verbose: bool = True,
) -> dict[str, Any]:
    """Draft what each IDC term not yet accepted denotes, into a new review file.

    This is radget terms draft, for maintainers (pip install -e ".[terms]" in a clone). The
    drafts come from the NCI Thesaurus. radget's term table does not change.

    Args:
        review: the review file to write (.tsv). Neither it nor its provenance record (.json)
            may exist.
        ncit: the NCI Thesaurus release to draft from, such as 26.11e, or "latest".
        semantic: also draft with SapBERT the terms nothing else matched (the semantic extra).

    Returns:
        A summary of what was drafted.

    Raises:
        RadgetError: the review file exists, or a source cannot be read.
    """
    configure(verbose)
    result = term_drafting.draft(Path(review), ncit_version=ncit, semantic=semantic, log=log)
    return save_result(result, out)


def terms_promote(
    review: str | Path,
    reviewer: str | None = None,
    execute: bool = False,
    out: PathLike = None,
    verbose: bool = True,
) -> dict[str, Any]:
    """Check the reviewed rows of a review file. Write them to the term table on request.

    This is radget terms promote, for maintainers. The term table is the one radget find reads.
    Without execute nothing is written. With it, every row must pass, and the table, its
    synonyms and its lock are written, in a clone of radget only.

    Args:
        review: a review file written by terms_draft (.tsv), with its provenance record (.json)
            beside it.
        reviewer: the name recorded as who accepted the rows (needed with execute).
        execute: write the term table, its synonyms and its lock, and record the accepted
            patterns.

    Returns:
        What would be accepted, or was, and the problems found.

    Raises:
        RadgetError: the file cannot be used, or a row does not pass.
    """
    configure(verbose)
    result = term_promotion.promote(Path(review), reviewer=reviewer, execute=execute, log=log)
    return save_result(result, out)
