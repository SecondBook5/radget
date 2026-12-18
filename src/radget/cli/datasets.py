"""The commands for a dataset's files: manifest, download, verify, import, unpack and clinical.

migrate, which moves a dataset to the standard layout, and setup, which installs what a source
needs, are here too.
"""

from __future__ import annotations

import argparse
from typing import Any

from radget import api
from radget.api.datasets import CHECK_WORKERS
from radget.cli.options import (
    Subcommands,
    add_accept_licence,
    add_folders,
    add_output,
    folder_arguments,
    whole_number,
)
from radget.cohort import pipeline

# ----------------------------------------------------------------------
# Manifest
# ----------------------------------------------------------------------


def add_manifest(commands: Subcommands) -> None:
    """Add radget manifest."""
    parser = commands.add_parser("manifest", help="build a dataset's versioned manifest")
    parser.add_argument("dataset", help="registered dataset id")
    parser.add_argument(
        "-g", "--groups", help="comma-separated groups, or 'all' (default: the registry's download)"
    )
    parser.add_argument(
        "--shards", type=whole_number(1), help="number of shards (default: the registry's)"
    )
    parser.add_argument(
        "--companions", action="store_true", help="also build the molecular companions' manifests"
    )
    parser.add_argument(
        "--no-images", action="store_true", help="skip the images manifest (with --companions)"
    )
    parser.add_argument(
        "--force", action="store_true", help="rebuild an existing manifest (downloads are kept)"
    )
    add_folders(parser)
    add_output(parser)
    parser.set_defaults(handler=_manifest)


def _manifest(args: argparse.Namespace) -> Any:
    return api.manifest(
        args.dataset,
        groups=args.groups,
        shards=args.shards,
        companions=args.companions,
        images=not args.no_images,
        force=args.force,
        verbose=not args.quiet,
        **folder_arguments(args),
    )


# ----------------------------------------------------------------------
# Download
# ----------------------------------------------------------------------


def add_download(commands: Subcommands) -> None:
    """Add radget download."""
    parser = commands.add_parser(
        "download", help="download a dataset (lists it first if there is no manifest; resumable)"
    )
    parser.add_argument("dataset", help="registered dataset id")
    _add_transfer_options(parser)
    _add_content_options(parser)
    add_accept_licence(parser)
    add_folders(parser)
    add_output(parser)
    parser.set_defaults(handler=_download)


def _add_transfer_options(parser: argparse.ArgumentParser) -> None:
    """Add the options for how much to fetch, and how fast."""
    parser.add_argument(
        "--shard", type=whole_number(0), help="only this shard (the Slurm array task id)"
    )
    parser.add_argument(
        "--limit", type=whole_number(1), help="pilot: only the first N objects of each shard"
    )
    parser.add_argument(
        "-w",
        "--workers",
        type=whole_number(1),
        default=pipeline.Options.workers,
        help=f"objects in parallel (default {pipeline.Options.workers})",
    )
    parser.add_argument(
        "--retries",
        type=whole_number(1),
        default=pipeline.Options.retries,
        help=f"attempts per object (default {pipeline.Options.retries})",
    )
    parser.add_argument(
        "--s5-workers",
        type=whole_number(1),
        default=pipeline.Options.s5_workers,
        help=f"IDC: s5cmd workers per series (default {pipeline.Options.s5_workers})",
    )
    parser.add_argument(
        "--timeout",
        type=whole_number(1),
        default=pipeline.Options.timeout,
        help=f"IDC: seconds per series attempt (default {pipeline.Options.timeout})",
    )


def _add_content_options(parser: argparse.ArgumentParser) -> None:
    """Add the options for which parts of a dataset to fetch."""
    parser.add_argument(
        "--companions",
        action="store_true",
        help="also fetch the molecular companions and link tables",
    )
    parser.add_argument(
        "--no-images", action="store_true", help="skip the images (with --companions or --extras)"
    )
    parser.add_argument(
        "--extras", action="store_true", help="NLST: also fetch what TCIA has and IDC lacks"
    )
    parser.add_argument(
        "--refetch-mismatched",
        action="store_true",
        help="first remove objects the last deep verification found damaged (and still are), "
        "then fetch them again",
    )


def _download(args: argparse.Namespace) -> Any:
    return api.download(
        args.dataset,
        shard=args.shard,
        limit=args.limit,
        workers=args.workers,
        retries=args.retries,
        s5_workers=args.s5_workers,
        timeout=args.timeout,
        images=not args.no_images,
        companions=args.companions,
        extras=args.extras,
        accept_licence=args.accept_licence,
        refetch_mismatched=args.refetch_mismatched,
        verbose=not args.quiet,
        **folder_arguments(args),
    )


# ----------------------------------------------------------------------
# Verify, import, unpack and clinical
# ----------------------------------------------------------------------


def add_verify(commands: Subcommands) -> None:
    """Add radget verify."""
    parser = commands.add_parser("verify", help="check a download against its manifests")
    parser.add_argument("dataset", help="registered dataset id")
    parser.add_argument(
        "--deep", action="store_true", help="file counts and exact bytes, or checksums"
    )
    parser.add_argument(
        "-w",
        "--workers",
        type=whole_number(1),
        default=CHECK_WORKERS,
        help=f"folders checked in parallel (default {CHECK_WORKERS})",
    )
    parser.add_argument("--no-companions", action="store_true", help="only the images")
    parser.add_argument("--no-images", action="store_true", help="only the companions")
    add_folders(parser)
    add_output(parser)
    parser.set_defaults(handler=_verify)


def _verify(args: argparse.Namespace) -> Any:
    return api.verify(
        args.dataset,
        deep=args.deep,
        workers=args.workers,
        companions=not args.no_companions,
        images=not args.no_images,
        verbose=not args.quiet,
        **folder_arguments(args),
    )


def add_import(commands: Subcommands) -> None:
    """Add radget import."""
    parser = commands.add_parser(
        "import", help="copy a file you already have into a dataset, checked by its checksum"
    )
    parser.add_argument("dataset", help="registered dataset id")
    parser.add_argument(
        "file",
        help="a manual companion's file, or a file of the dataset's download; copied, never run",
    )
    parser.add_argument("--companion", help="put the file in this manual companion (its accession)")
    parser.add_argument("--expect-sha256", help="refuse the file unless its sha256 is this")
    add_accept_licence(parser)
    add_folders(parser)
    add_output(parser)
    parser.set_defaults(handler=_import)


def _import(args: argparse.Namespace) -> Any:
    return api.import_(
        args.dataset,
        args.file,
        companion=args.companion,
        expect_sha256=args.expect_sha256,
        accept_licence=args.accept_licence,
        verbose=not args.quiet,
        **folder_arguments(args),
    )


def add_unpack(commands: Subcommands) -> None:
    """Add radget unpack."""
    parser = commands.add_parser(
        "unpack", help="check a downloaded ZIP archive, then extract it into a new, empty folder"
    )
    parser.add_argument("dataset", help="registered dataset id")
    parser.add_argument("dest", help="a new or empty folder, outside the dataset's folders")
    parser.add_argument(
        "--file-name",
        help="which archive, by its published name or object id (when there are several)",
    )
    add_folders(parser)
    add_output(parser)
    parser.set_defaults(handler=_unpack)


def _unpack(args: argparse.Namespace) -> Any:
    return api.unpack(
        args.dataset,
        args.dest,
        file_name=args.file_name,
        verbose=not args.quiet,
        **folder_arguments(args),
    )


def add_clinical(commands: Subcommands) -> None:
    """Add radget clinical."""
    parser = commands.add_parser(
        "clinical",
        help="make a dataset's clinical folder from its downloaded clinical files, or check it",
    )
    parser.add_argument("dataset", help="registered dataset id")
    parser.add_argument(
        "--force", action="store_true", help="build the folder again even when it is current"
    )
    add_folders(parser)
    add_output(parser)
    parser.set_defaults(handler=_clinical)


def _clinical(args: argparse.Namespace) -> Any:
    return api.clinical(
        args.dataset, force=args.force, verbose=not args.quiet, **folder_arguments(args)
    )


# ----------------------------------------------------------------------
# Setup and migrate
# ----------------------------------------------------------------------


def add_setup(commands: Subcommands) -> None:
    """Add radget setup."""
    parser = commands.add_parser("setup", help="install or check what one source needs")
    parser.add_argument(
        "source",
        choices=["idc", "tcia", "synapse", "direct", "zenodo", "midrc", "geo", "gdc", "pdc"],
    )
    parser.add_argument("--check", action="store_true", help="only report; install nothing")
    parser.add_argument(
        "--reach", action="store_true", help="also try the source's public endpoint"
    )
    add_output(parser)
    parser.set_defaults(handler=_setup)


def _setup(args: argparse.Namespace) -> Any:
    return api.setup(args.source, check=args.check, reach=args.reach, verbose=not args.quiet)


def add_migrate(commands: Subcommands) -> None:
    """Add radget migrate."""
    parser = commands.add_parser(
        "migrate", help="move a dataset from an older layout into the standard layout"
    )
    parser.add_argument("dataset", nargs="?", default="nlst", help="the dataset (default nlst)")
    parser.add_argument(
        "--execute", action="store_true", help="carry out the move (default: show the plan)"
    )
    parser.add_argument("--deep", action="store_true", help="deep verification before the move")
    parser.add_argument("-w", "--workers", type=whole_number(1), default=CHECK_WORKERS)
    parser.add_argument("--root", help="cohort root of the standard layout")
    parser.add_argument("--config", help="another registry file")
    add_output(parser)
    parser.set_defaults(handler=_migrate)


def _migrate(args: argparse.Namespace) -> Any:
    return api.migrate(
        args.dataset,
        execute=args.execute,
        deep=args.deep,
        workers=args.workers,
        root=args.root,
        config=args.config,
        verbose=not args.quiet,
    )
