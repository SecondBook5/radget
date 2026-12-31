"""The radget cohort commands: list, show, create, report, download, verify, export and query."""

from __future__ import annotations

import argparse
from collections.abc import Callable
from typing import Any

from radget import api
from radget.api.datasets import CHECK_WORKERS
from radget.assembly.materialize import FORMATS
from radget.assembly.vocabulary import EVENTS
from radget.cli.options import Subcommands, add_accept_licence, add_output, whole_number
from radget.cohort.pipeline import Options
from radget.output import private_file


def add_cohort(commands: Subcommands) -> None:
    """Add radget cohort <action>."""
    parser = commands.add_parser(
        "cohort",
        help="build a cohort of patients from several datasets, describe it, then download it",
    )
    actions = parser.add_subparsers(dest="action", required=True, metavar="action")
    for add_action in (
        _add_list,
        _add_show,
        _add_create,
        _add_report,
        _add_download,
        _add_verify,
        _add_export,
        _add_query,
    ):
        add_action(actions)


def _action(
    actions: Subcommands,
    name: str,
    handler: Callable[[argparse.Namespace], Any],
    help_: str,
    cohort: str | None = "the cohort's name",
) -> argparse.ArgumentParser:
    """An action's parser, with its cohort and the options that all of them take."""
    parser = actions.add_parser(name, help=help_)
    if cohort:
        parser.add_argument("name", help=cohort)
    parser.add_argument(
        "--root", help="cohort root (default: RADGET_ROOT, else the registry's [defaults] root)"
    )
    parser.add_argument("--config", help="another registry file")
    parser.set_defaults(handler=handler)
    return parser


def _shared(args: argparse.Namespace) -> dict[str, Any]:
    return {"root": args.root, "config": args.config, "verbose": not args.quiet}


# ----------------------------------------------------------------------
# list, show and create
# ----------------------------------------------------------------------


def _add_list(actions: Subcommands) -> None:
    parser = _action(
        actions, "list", _list, "the recipes radget ships and the cohorts created here", cohort=None
    )
    add_output(parser, csv=True)


def _list(args: argparse.Namespace) -> Any:
    return api.cohort_list(json=True, **_shared(args))


def _add_show(actions: Subcommands) -> None:
    parser = _action(
        actions,
        "show",
        _show,
        "a recipe as a TOML file, to read or to change",
        "a cohort, a recipe that radget ships, or a recipe file",
    )
    add_output(parser)


def _show(args: argparse.Namespace) -> Any:
    return api.cohort_show(args.name, **_shared(args))


def _add_create(actions: Subcommands) -> None:
    parser = _action(
        actions,
        "create",
        _create,
        "choose patients by their own records (downloads clinical tables, never images)",
        "the cohort's name; one of radget's recipes, or a new name",
    )
    parser.add_argument("--recipe", help="a recipe that radget ships, or a recipe file (.toml)")
    parser.add_argument("--datasets", help="registered dataset ids, comma-separated")
    parser.add_argument(
        "--disease",
        help="patients whose record shows this disease, of --datasets or of every dataset known "
        "to hold it",
    )
    parser.add_argument("--modality", help="patients with at least one of these: CT,MR ...")
    parser.add_argument(
        "--require-outcome", help="patients with a known event and time for each of these: OS ..."
    )
    parser.add_argument("--require-known", help="patients with a value for each of these variables")
    parser.add_argument(
        "--where",
        action="append",
        metavar="VARIABLE=VALUE",
        help="patients whose variable is this, or one of a|b (repeated for one variable: either)",
    )
    parser.add_argument(
        "--exclude",
        action="append",
        metavar="VARIABLE=VALUE",
        help="also leave out patients whose variable is this, or one of a|b (can be repeated)",
    )
    parser.add_argument("--treatment", help="patients with at least one of these treatment types")
    parser.add_argument(
        "--segmentation",
        choices=("any", "expert"),
        help="patients with a segmentation; expert: not one made by software alone",
    )
    parser.add_argument(
        "--molecular", action="store_true", help="patients with open molecular data"
    )
    parser.add_argument("--pathology", action="store_true", help="patients with a slide")
    parser.add_argument(
        "--min-timepoints", type=whole_number(1), help="patients with exams on this many days"
    )
    parser.add_argument(
        "--min-phases", type=whole_number(1), help="patients with this many contrast phases"
    )
    parser.add_argument(
        "--exam-before",
        choices=EVENTS,
        help="patients with an exam known to be before this, and only such exams",
    )
    parser.add_argument(
        "--exam-after", choices=EVENTS, help="the same, after this (with both: one of each)"
    )
    parser.add_argument(
        "--within-days", type=whole_number(1), help="how far from it such an exam is at most"
    )
    parser.add_argument("--lock", help="rebuild the cohort of this lockfile, and compare")
    parser.add_argument(
        "--offline", action="store_true", help="use only the tables that are here already"
    )
    parser.add_argument(
        "--force", action="store_true", help="replace a cohort of this name (images stay)"
    )
    add_accept_licence(parser)
    add_output(parser)


def _create(args: argparse.Namespace) -> Any:
    return api.cohort_create(
        args.name,
        recipe=args.recipe,
        datasets=args.datasets,
        disease=args.disease,
        modality=args.modality,
        require_outcome=args.require_outcome,
        require_known=args.require_known,
        where=args.where,
        exclude=args.exclude,
        treatment=args.treatment,
        segmentation=args.segmentation,
        molecular=args.molecular,
        pathology=args.pathology,
        min_timepoints=args.min_timepoints,
        min_phases=args.min_phases,
        exam_before=args.exam_before,
        exam_after=args.exam_after,
        within_days=args.within_days,
        lock=args.lock,
        accept_licence=args.accept_licence,
        offline=args.offline,
        force=args.force,
        **_shared(args),
    )


# ----------------------------------------------------------------------
# report and query
# ----------------------------------------------------------------------


def _add_report(actions: Subcommands) -> None:
    parser = _action(
        actions, "report", _report, "what the cohort holds, in counts, and what its images weigh"
    )
    parser.add_argument("--markdown", action="store_true", help="a page to read instead of JSON")
    add_output(parser)


def _report(args: argparse.Namespace) -> Any:
    return api.cohort_report(args.name, markdown=args.markdown, **_shared(args))


def _add_query(actions: Subcommands) -> None:
    parser = _action(actions, "query", _query, "run a DuckDB query over the cohort's tables")
    parser.add_argument("sql", help="the query, such as: SELECT * FROM outcomes")
    parser.add_argument(
        "--ids",
        action="store_true",
        help="show rows that name patients (default: only in a file, with -o)",
    )
    add_output(parser, csv=True)
    parser.set_defaults(private=True)


def _query(args: argparse.Namespace) -> Any:
    shown = args.ids or private_file(args.out)  # cli.main writes the file, for its owner alone
    return api.cohort_query(args.name, args.sql, ids=shown, json=True, **_shared(args))


# ----------------------------------------------------------------------
# download, verify and export
# ----------------------------------------------------------------------


def _add_download(actions: Subcommands) -> None:
    parser = _action(
        actions, "download", _download, "download groups of images for the cohort's patients"
    )
    parser.add_argument("--groups", help="the groups, comma-separated: ct,seg (needed)")
    parser.add_argument(
        "--limit", type=whole_number(1), help="pilot: the first N objects of each group"
    )
    parser.add_argument(
        "--workers",
        type=whole_number(1),
        default=Options.workers,
        help=f"objects in parallel (default: {Options.workers})",
    )
    parser.add_argument(
        "--retries",
        type=whole_number(1),
        default=Options.retries,
        help=f"attempts per object (default: {Options.retries})",
    )
    parser.add_argument(
        "--refetch-mismatched",
        action="store_true",
        help="download again what the last cohort verify --deep found damaged",
    )
    add_accept_licence(parser)
    add_output(parser)


def _download(args: argparse.Namespace) -> Any:
    return api.cohort_download(
        args.name,
        groups=args.groups,
        limit=args.limit,
        workers=args.workers,
        retries=args.retries,
        refetch_mismatched=args.refetch_mismatched,
        accept_licence=args.accept_licence,
        **_shared(args),
    )


def _add_verify(actions: Subcommands) -> None:
    parser = _action(
        actions, "verify", _verify, "check the cohort's tables and the images that are here"
    )
    parser.add_argument("--groups", help="only these groups (default: those with images here)")
    parser.add_argument(
        "--deep", action="store_true", help="also check file counts, bytes and checksums"
    )
    parser.add_argument(
        "--workers",
        type=whole_number(1),
        default=CHECK_WORKERS,
        help=f"folders in parallel (default: {CHECK_WORKERS})",
    )
    add_output(parser)


def _verify(args: argparse.Namespace) -> Any:
    return api.cohort_verify(
        args.name, groups=args.groups, deep=args.deep, workers=args.workers, **_shared(args)
    )


def _add_export(actions: Subcommands) -> None:
    parser = _action(
        actions, "export", _export, "copy the cohort's tables to a new folder (they hold ids)"
    )
    parser.add_argument("--to", help="the folder to make (default: ./<name>-<format>)")
    parser.add_argument(
        "--format",
        choices=FORMATS,
        default=FORMATS[0],
        help="parquet (default), csv, or duckdb for one database file",
    )
    add_output(parser)


def _export(args: argparse.Namespace) -> Any:
    return api.cohort_export(args.name, to=args.to, format=args.format, **_shared(args))
