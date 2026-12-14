"""Arguments that several commands share."""

from __future__ import annotations

import argparse
from collections.abc import Callable
from typing import Any

type Subcommands = argparse._SubParsersAction[argparse.ArgumentParser]


def whole_number(least: int) -> Callable[[str], int]:
    """An argument type that takes a whole number no smaller than least."""

    def parse(text: str) -> int:
        try:
            value = int(text)
        except ValueError:
            raise argparse.ArgumentTypeError(f"{text!r} is not a whole number") from None
        if value < least:
            raise argparse.ArgumentTypeError(f"{value} is less than {least}")
        return value

    return parse


def add_output(parser: argparse.ArgumentParser, csv: bool = False) -> None:
    """Add --out and --quiet, and --csv for a command whose result is a table."""
    parser.add_argument("-o", "--out", help="write the result to this file instead of stdout")
    if csv:
        parser.add_argument("-csv", "--csv", action="store_true", help="CSV instead of JSON")
    parser.add_argument(
        "-q", "--quiet", action="store_true", help="no progress information on stderr"
    )


def add_folders(parser: argparse.ArgumentParser) -> None:
    """Add the options that say where a registered dataset is and which release of it."""
    parser.add_argument(
        "--root", help="cohort root (default: RADGET_ROOT, else the registry's [defaults] root)"
    )
    parser.add_argument("--data-root", help="images folder for this run instead of the layout's")
    parser.add_argument(
        "--manifest-root", help="manifests folder for this run instead of the layout's"
    )
    parser.add_argument(
        "--config", help="another registry file (default: RADGET_CONFIG, else the bundled one)"
    )
    parser.add_argument(
        "--release", help="manifest release to use (default: the registry's, or the latest built)"
    )


def folder_arguments(args: argparse.Namespace) -> dict[str, Any]:
    """The values of add_folders, as keyword arguments of the Python API."""
    return {
        "root": args.root,
        "data_root": args.data_root,
        "manifest_root": args.manifest_root,
        "config": args.config,
        "release": args.release,
    }


def add_accept_licence(parser: argparse.ArgumentParser) -> None:
    """Add --accept-licence."""
    parser.add_argument(
        "--accept-licence",
        action="store_true",
        help="confirm restrictive or unclear terms (non-commercial, no licence stated); "
        "recorded on the card",
    )


def add_source_arguments(
    parser: argparse.ArgumentParser, accession: str, help_: str, optional: bool = False
) -> None:
    """Add what every source command takes: the accession, --download, where to put it, output."""
    if optional:
        parser.add_argument(accession, nargs="?", help=help_)
    else:
        parser.add_argument(accession, help=help_)
    parser.add_argument(
        "-d",
        "--download",
        action="store_true",
        help="fetch into the standard layout, not only list",
    )
    parser.add_argument(
        "--dataset-id", help="folder name under the root (default: <source>_<accession>)"
    )
    parser.add_argument(
        "--root", help="cohort root (default: RADGET_ROOT, else the registry's [defaults] root)"
    )
    add_output(parser, csv=True)
