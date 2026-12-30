"""The commands that look at repositories and at radget itself: discover, capabilities, check."""

from __future__ import annotations

import argparse
from typing import Any

from radget import api
from radget.cli.options import Subcommands, add_accept_licence, add_output, whole_number


def add_discover(commands: Subcommands) -> None:
    """Add radget discover."""
    parser = commands.add_parser(
        "discover", help="list what a whole repository holds, and what of it radget registers"
    )
    parser.add_argument("repository", help="idc, tcia, aws, huggingface or zenodo")
    parser.add_argument(
        "words",
        nargs="*",
        help="only collections with all of these words (needed for the last two)",
    )
    parser.add_argument(
        "--unregistered", action="store_true", help="only what radget does not register"
    )
    parser.add_argument("-l", "--limit", type=whole_number(1), help="at most this many rows")
    parser.add_argument("--config", help="another registry file")
    add_output(parser, csv=True)
    parser.set_defaults(handler=_discover)


def _discover(args: argparse.Namespace) -> Any:
    return api.discover(
        args.repository,
        args.words,
        unregistered=args.unregistered,
        limit=args.limit,
        config=args.config,
        json=True,
        verbose=not args.quiet,
    )


def add_capabilities(commands: Subcommands) -> None:
    """Add radget capabilities."""
    parser = commands.add_parser(
        "capabilities", help="what radget supports for each registered dataset, as a table"
    )
    parser.add_argument("datasets", nargs="*", help="registered dataset ids (default: all)")
    parser.add_argument("--config", help="another registry file")
    add_output(parser, csv=True)
    parser.set_defaults(handler=_capabilities)


def _capabilities(args: argparse.Namespace) -> Any:
    return api.capabilities(args.datasets, config=args.config, json=True, verbose=not args.quiet)


def add_check(commands: Subcommands) -> None:
    """Add radget check."""
    parser = commands.add_parser(
        "check", help="try a dataset: build its manifest and download one small file of each group"
    )
    parser.add_argument("datasets", nargs="+", help="registered dataset ids")
    parser.add_argument(
        "--max-mb",
        type=whole_number(1),
        default=100,
        help="skip a group whose smallest file is larger than this (default: 100)",
    )
    parser.add_argument(
        "--companions", action="store_true", help="also try the clinical and molecular companions"
    )
    parser.add_argument(
        "--root", help="keep the files under this folder (default: a temporary one, removed after)"
    )
    add_accept_licence(parser)
    parser.add_argument("--config", help="another registry file")
    add_output(parser, csv=True)
    parser.set_defaults(handler=_check)


def _check(args: argparse.Namespace) -> Any:
    return api.check(
        args.datasets,
        accept_licence=args.accept_licence,
        max_mb=args.max_mb,
        companions=args.companions,
        root=args.root,
        config=args.config,
        json=True,
        verbose=not args.quiet,
    )
