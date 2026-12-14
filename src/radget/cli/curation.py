"""The commands that keep the search catalog and radget find's term table current."""

from __future__ import annotations

import argparse
from typing import Any

from radget import api
from radget.api.curation import GRACE_YEARS, LINK_WORKERS, MIN_CITATIONS
from radget.cli.options import Subcommands, add_output, whole_number


def add_catalog(commands: Subcommands) -> None:
    """Add radget catalog <action>."""
    parser = commands.add_parser(
        "catalog",
        help="keep the search catalog current: update from upstream, mine PubMed, promote",
    )
    actions = parser.add_subparsers(dest="action", required=True, metavar="action")
    _add_catalog_update(actions)
    _add_catalog_mine(actions)
    _add_catalog_promote(actions)


def _add_catalog_update(actions: Subcommands) -> None:
    parser = actions.add_parser(
        "update",
        help="the upstream catalog at a pinned commit: checked, compared, written on request",
    )
    parser.add_argument(
        "--ref",
        default="latest",
        help="commit, tag or branch of radiology_dataset_db (default: latest)",
    )
    parser.add_argument(
        "--execute",
        action="store_true",
        help="replace the bundled catalog (default: only show the changes)",
    )
    parser.add_argument("--config", help="another registry file, whose catalog links are checked")
    add_output(parser)
    parser.set_defaults(handler=_catalog_update)


def _catalog_update(args: argparse.Namespace) -> Any:
    return api.catalog_update(
        args.ref, execute=args.execute, config=args.config, verbose=not args.quiet
    )


def _add_catalog_mine(actions: Subcommands) -> None:
    parser = actions.add_parser(
        "mine", help="PubMed papers the catalog lacks, written to a review file (nothing is added)"
    )
    parser.add_argument("review", help="the review file to write (.csv; it must not exist yet)")
    parser.add_argument("--query", help="a PubMed query (default: the one that built the catalog)")
    parser.add_argument("--mindate", help="earliest publication date: YYYY, YYYY/MM or YYYY/MM/DD")
    parser.add_argument("--maxdate", help="latest publication date (default with --mindate: today)")
    parser.add_argument(
        "--min-citations",
        type=whole_number(0),
        default=MIN_CITATIONS,
        help=f"citations a paper older than the grace period needs (default {MIN_CITATIONS})",
    )
    parser.add_argument(
        "--grace-years",
        type=whole_number(0),
        default=GRACE_YEARS,
        help=f"papers from this many years back, or newer, need none (default {GRACE_YEARS})",
    )
    parser.add_argument(
        "--limit", type=whole_number(1), help="pilot: only the first N papers PubMed returns"
    )
    parser.add_argument(
        "--no-check-links", action="store_true", help="do not ask the proposed dataset links"
    )
    parser.add_argument(
        "-w",
        "--workers",
        type=whole_number(1),
        default=LINK_WORKERS,
        help=f"links checked in parallel (default {LINK_WORKERS})",
    )
    add_output(parser)
    parser.set_defaults(handler=_catalog_mine)


def _catalog_mine(args: argparse.Namespace) -> Any:
    return api.catalog_mine(
        args.review,
        query=args.query,
        mindate=args.mindate,
        maxdate=args.maxdate,
        min_citations=args.min_citations,
        grace_years=args.grace_years,
        limit=args.limit,
        check_links=not args.no_check_links,
        workers=args.workers,
        verbose=not args.quiet,
    )


def _add_catalog_promote(actions: Subcommands) -> None:
    parser = actions.add_parser(
        "promote", help="add the rows you reviewed in a review file to the catalog"
    )
    parser.add_argument(
        "review",
        help="review file (CSV in the catalog's columns) with verified set on the reviewed rows",
    )
    parser.add_argument(
        "--execute", action="store_true", help="add them (default: only show what would be added)"
    )
    add_output(parser)
    parser.set_defaults(handler=_catalog_promote)


def _catalog_promote(args: argparse.Namespace) -> Any:
    return api.catalog_promote(args.review, execute=args.execute, verbose=not args.quiet)


def add_terms(commands: Subcommands) -> None:
    """Add radget terms <action>."""
    parser = commands.add_parser(
        "terms",
        help="keep radget find's term table current: draft what IDC's terms denote, promote",
    )
    actions = parser.add_subparsers(dest="action", required=True, metavar="action")
    _add_terms_draft(actions)
    _add_terms_promote(actions)


def _add_terms_draft(actions: Subcommands) -> None:
    parser = actions.add_parser(
        "draft",
        help="what each IDC term not yet accepted denotes, from the NCI Thesaurus, "
        "in a review file",
    )
    parser.add_argument("review", help="the review file to write (.tsv; it must not exist yet)")
    parser.add_argument(
        "--ncit", default="latest", help="NCI Thesaurus release, such as 26.11e (default: latest)"
    )
    parser.add_argument(
        "--semantic",
        action="store_true",
        help="also SapBERT drafts for the terms nothing else matched",
    )
    add_output(parser)
    parser.set_defaults(handler=_terms_draft)


def _terms_draft(args: argparse.Namespace) -> Any:
    return api.terms_draft(
        args.review, ncit=args.ncit, semantic=args.semantic, verbose=not args.quiet
    )


def _add_terms_promote(actions: Subcommands) -> None:
    parser = actions.add_parser(
        "promote", help="write the rows you reviewed in a review file to the term table"
    )
    parser.add_argument(
        "review",
        help="review file written by radget terms draft, with accept set on the reviewed rows",
    )
    parser.add_argument(
        "--reviewer", help="the name recorded as who accepted the rows (needed with --execute)"
    )
    parser.add_argument(
        "--execute",
        action="store_true",
        help="write the table (default: only show what would be accepted)",
    )
    add_output(parser)
    parser.set_defaults(handler=_terms_promote)


def _terms_promote(args: argparse.Namespace) -> Any:
    return api.terms_promote(
        args.review, reviewer=args.reviewer, execute=args.execute, verbose=not args.quiet
    )
