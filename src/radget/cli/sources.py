"""The source commands: idc, tcia, synapse, geo, gdc, pdc, direct, zenodo and midrc."""

from __future__ import annotations

import argparse
from typing import Any

from radget.api import sources as source_api
from radget.cli.options import Subcommands, add_accept_licence, add_source_arguments, whole_number
from radget.cohort import pipeline


def _add_limit_and_workers(parser: argparse.ArgumentParser, limit_help: str) -> None:
    """Add --limit, for a pilot run, and --workers."""
    parser.add_argument("--limit", type=whole_number(1), help=limit_help)
    parser.add_argument("-w", "--workers", type=whole_number(1), default=pipeline.Options.workers)


# ----------------------------------------------------------------------
# IDC, TCIA and Synapse
# ----------------------------------------------------------------------


def add_idc(commands: Subcommands) -> None:
    """Add radget idc."""
    parser = commands.add_parser("idc", help="NCI Imaging Data Commons: a collection's series")
    add_source_arguments(parser, "collection_id", "IDC collection_id, such as tcga_luad")
    parser.add_argument(
        "-g",
        "--groups",
        help="with --download: comma-separated modality groups (default: all originals)",
    )
    parser.add_argument(
        "--describe",
        action="store_true",
        help="count series by body region, contrast phase and usability",
    )
    add_accept_licence(parser)
    _add_limit_and_workers(parser, "pilot: only the first N series")
    parser.set_defaults(handler=_idc)


def _idc(args: argparse.Namespace) -> Any:
    return source_api.idc(
        args.collection_id,
        download=args.download,
        groups=args.groups,
        describe=args.describe,
        dataset_id=args.dataset_id,
        root=args.root,
        limit=args.limit,
        workers=args.workers,
        accept_licence=args.accept_licence,
        json=True,
        verbose=not args.quiet,
    )


def add_tcia(commands: Subcommands) -> None:
    """Add radget tcia."""
    parser = commands.add_parser(
        "tcia",
        help="The Cancer Imaging Archive: what it holds, a collection's series, a page's files",
    )
    add_source_arguments(
        parser,
        "collection",
        "TCIA collection name, such as 'RIDER Lung CT'; with --files also an analysis result "
        "(none: list TCIA)",
        optional=True,
    )
    parser.add_argument("-g", "--groups", help="with --download: comma-separated modality groups")
    parser.add_argument(
        "--files",
        nargs="?",
        const="*",
        help="the page's other downloads instead of its series; "
        "optionally names or glob patterns (default: all)",
    )
    parser.add_argument(
        "--aspera",
        action="store_true",
        help="with --files: also the files in the page's IBM Aspera packages "
        "(needs IBM's ascli, which you install)",
    )
    add_accept_licence(parser)
    _add_limit_and_workers(parser, "pilot: only the first N series or files")
    parser.set_defaults(handler=_tcia)


def _tcia(args: argparse.Namespace) -> Any:
    return source_api.tcia(
        args.collection,
        download=args.download,
        groups=args.groups,
        dataset_id=args.dataset_id,
        root=args.root,
        limit=args.limit,
        workers=args.workers,
        files=args.files,
        accept_licence=args.accept_licence,
        aspera=args.aspera,
        json=True,
        verbose=not args.quiet,
    )


def add_synapse(commands: Subcommands) -> None:
    """Add radget synapse."""
    parser = commands.add_parser(
        "synapse", help="Synapse: files under a folder or project (SYNAPSE_AUTH_TOKEN)"
    )
    add_source_arguments(parser, "entity_id", "Synapse id, such as syn26722571")
    parser.add_argument(
        "--extensions",
        help="with --download: comma-separated file extensions, such as .nii.gz,.mha",
    )
    _add_limit_and_workers(parser, "pilot: only the first N files")
    parser.set_defaults(handler=_synapse)


def _synapse(args: argparse.Namespace) -> Any:
    return source_api.synapse(
        args.entity_id,
        download=args.download,
        extensions=args.extensions,
        dataset_id=args.dataset_id,
        root=args.root,
        limit=args.limit,
        workers=args.workers,
        json=True,
        verbose=not args.quiet,
    )


# ----------------------------------------------------------------------
# GEO, GDC and PDC
# ----------------------------------------------------------------------


def add_geo(commands: Subcommands) -> None:
    """Add radget geo."""
    parser = commands.add_parser("geo", help="NCBI GEO: a series' matrix and supplementary files")
    add_source_arguments(parser, "accession", "GEO series accession, such as GSE103584")
    parser.add_argument(
        "--link-field",
        default="title",
        help="sample field holding the imaging PatientID (default title)",
    )
    parser.add_argument(
        "--link-pattern", default="", help="regex with one group that extracts it from that field"
    )
    parser.set_defaults(handler=_geo)


def _geo(args: argparse.Namespace) -> Any:
    return source_api.geo(
        args.accession,
        download=args.download,
        link_field=args.link_field,
        link_pattern=args.link_pattern,
        dataset_id=args.dataset_id,
        root=args.root,
        json=True,
        verbose=not args.quiet,
    )


def add_gdc(commands: Subcommands) -> None:
    """Add radget gdc."""
    parser = commands.add_parser(
        "gdc", help="NCI Genomic Data Commons: a project's open-access files"
    )
    add_source_arguments(parser, "project_id", "GDC project id, such as TCGA-LUAD")
    parser.add_argument("--data-types", help="with --download: comma-separated GDC data types")
    parser.set_defaults(handler=_gdc)


def _gdc(args: argparse.Namespace) -> Any:
    return source_api.gdc(
        args.project_id,
        download=args.download,
        data_types=args.data_types,
        dataset_id=args.dataset_id,
        root=args.root,
        json=True,
        verbose=not args.quiet,
    )


def add_pdc(commands: Subcommands) -> None:
    """Add radget pdc."""
    parser = commands.add_parser("pdc", help="NCI Proteomic Data Commons: a study's files")
    add_source_arguments(parser, "study_id", "PDC study id, such as PDC000153")
    parser.add_argument(
        "--data-categories",
        help="with --download: comma-separated categories (default Protein Assembly)",
    )
    parser.set_defaults(handler=_pdc)


def _pdc(args: argparse.Namespace) -> Any:
    return source_api.pdc(
        args.study_id,
        download=args.download,
        data_categories=args.data_categories,
        dataset_id=args.dataset_id,
        root=args.root,
        json=True,
        verbose=not args.quiet,
    )


# ----------------------------------------------------------------------
# A single URL, Zenodo and MIDRC
# ----------------------------------------------------------------------


def add_direct(commands: Subcommands) -> None:
    """Add radget direct."""
    parser = commands.add_parser(
        "direct", help="one file from a URL or Google Drive (gdrive:<id>), pinned by sha256"
    )
    add_source_arguments(parser, "url", "https URL, or gdrive:<file id>")
    parser.add_argument("--sha256", help="with --download: the expected sha256")
    parser.add_argument(
        "--size", type=whole_number(1), help="with --download: the expected size in bytes"
    )
    parser.add_argument("--file-name", help="with --download: the name to store it under")
    parser.set_defaults(handler=_direct)


def _direct(args: argparse.Namespace) -> Any:
    return source_api.direct(
        args.url,
        download=args.download,
        sha256=args.sha256,
        size=args.size,
        file_name=args.file_name,
        dataset_id=args.dataset_id,
        root=args.root,
        json=True,
        verbose=not args.quiet,
    )


def add_zenodo(commands: Subcommands) -> None:
    """Add radget zenodo."""
    parser = commands.add_parser("zenodo", help="Zenodo: the files of one version of a record")
    add_source_arguments(
        parser,
        "record_id",
        "Zenodo record id, such as 22688334 (the digits after zenodo.org/records/)",
    )
    parser.add_argument(
        "--files",
        help="with --download: comma-separated file names or glob patterns (default: all)",
    )
    add_accept_licence(parser)
    _add_limit_and_workers(parser, "pilot: only the first N files")
    parser.set_defaults(handler=_zenodo)


def _zenodo(args: argparse.Namespace) -> Any:
    return source_api.zenodo(
        args.record_id,
        download=args.download,
        files=args.files,
        accept_licence=args.accept_licence,
        dataset_id=args.dataset_id,
        root=args.root,
        limit=args.limit,
        workers=args.workers,
        json=True,
        verbose=not args.quiet,
    )


def add_midrc(commands: Subcommands) -> None:
    """Add radget midrc."""
    parser = commands.add_parser(
        "midrc", help="MIDRC data commons: data files listed by object id (MIDRC_CREDENTIALS)"
    )
    add_source_arguments(
        parser,
        "selection",
        "CSV with an object_id column of MIDRC data_file object ids (dg.MD1R/<uuid>)",
    )
    add_accept_licence(parser)
    _add_limit_and_workers(parser, "pilot: only the first N files")
    parser.set_defaults(handler=_midrc)


def _midrc(args: argparse.Namespace) -> Any:
    return source_api.midrc(
        args.selection,
        download=args.download,
        accept_licence=args.accept_licence,
        dataset_id=args.dataset_id,
        root=args.root,
        limit=args.limit,
        workers=args.workers,
        json=True,
        verbose=not args.quiet,
    )
