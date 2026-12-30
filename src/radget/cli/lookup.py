"""The commands that look things up: search, find, info, list and cite."""

from __future__ import annotations

import argparse
from typing import Any

from radget import api
from radget.cli.options import Subcommands, add_folders, add_output, folder_arguments, whole_number


def add_search(commands: Subcommands) -> None:
    """Add radget search."""
    parser = commands.add_parser(
        "search", help="search registered datasets and the radiology dataset catalog"
    )
    parser.add_argument(
        "keywords", nargs="*", help="words matched in names, titles, summaries and MeSH terms"
    )
    parser.add_argument("-m", "--modality", help="CT, MR, PT, X-ray, US, NM, SM ...")
    parser.add_argument("-r", "--region", help="chest, brain, abdomen, pelvis, limbs ...")
    parser.add_argument("-s", "--source", help="only what radget can fetch from this source")
    parser.add_argument(
        "--verified", action="store_true", help="only catalog rows verified by its curators"
    )
    parser.add_argument(
        "-ao", "--andor", choices=["or", "and"], default="or", help="any keyword (or) or all (and)"
    )
    parser.add_argument("-l", "--limit", type=whole_number(1), help="at most this many rows")
    _add_facts(parser)
    parser.add_argument("--config", help="another registry file")
    add_output(parser, csv=True)
    parser.set_defaults(handler=_search)


def _add_facts(parser: argparse.ArgumentParser) -> None:
    """Add the filters that read what registered datasets are documented to hold."""
    facts = parser.add_argument_group(
        "what a dataset is documented to hold", "with any of these, only registered datasets"
    )
    facts.add_argument("--disease", help="a disease by any usual name: kidney cancer, HCC ...")
    facts.add_argument("--endpoint", help="a documented outcome: OS, DFS, progression ...")
    facts.add_argument("--annotation", help="mask, contour, box, point, or a structure")
    facts.add_argument("--phase", help="a contrast phase: arterial, portal venous ...")
    facts.add_argument("--min-patients", type=whole_number(1), help="at least this many patients")
    facts.add_argument(
        "--access",
        choices=["open", "terms", "request"],
        help="open, with terms to confirm, or given out only on request",
    )
    facts.add_argument("--clinical", action="store_true", help="only with clinical tables")
    facts.add_argument("--molecular", action="store_true", help="only with molecular companions")
    facts.add_argument("--pathology", action="store_true", help="only with slides")
    facts.add_argument(
        "--longitudinal", action="store_true", help="only with follow-up of the same patients"
    )


def _search(args: argparse.Namespace) -> Any:
    return api.search(
        args.keywords or None,
        modality=args.modality,
        region=args.region,
        source=args.source,
        verified=args.verified,
        andor=args.andor,
        limit=args.limit,
        disease=args.disease,
        endpoint=args.endpoint,
        annotation=args.annotation,
        phase=args.phase,
        min_patients=args.min_patients,
        access=args.access,
        clinical=args.clinical,
        molecular=args.molecular,
        pathology=args.pathology,
        longitudinal=args.longitudinal,
        config=args.config,
        json=True,
        verbose=not args.quiet,
    )


def add_find(commands: Subcommands) -> None:
    """Add radget find."""
    parser = commands.add_parser(
        "find",
        help="find which IDC collections hold annotations of a structure, by method, age, contrast",
    )
    parser.add_argument(
        "words",
        nargs="*",
        help="structure names or plain English; each argument is one phrase with --exact",
    )
    parser.add_argument("-m", "--modality", help="modality of the annotated images: CT, MR, PT ...")
    parser.add_argument(
        "--method",
        choices=["manual", "semiautomatic", "automatic"],
        help="how the annotation was made",
    )
    parser.add_argument("--age-min", type=float, help="patients at least this many years old")
    parser.add_argument("--age-max", type=float, help="patients at most this many years old")
    parser.add_argument("--sex", choices=["F", "M"], help="patient sex")
    parser.add_argument(
        "--contrast", action="store_true", help="only images whose series records contrast in IDC"
    )
    parser.add_argument(
        "--collection", nargs="+", help="only these IDC collections (give the words before it)"
    )
    parser.add_argument(
        "--registered", action="store_true", help="only collections radget registers"
    )
    parser.add_argument(
        "--exact", action="store_true", help="match the words as text inside IDC's own terms"
    )
    parser.add_argument(
        "-ao", "--andor", choices=["or", "and"], default="or", help="any word (or) or all (and)"
    )
    parser.add_argument("-l", "--limit", type=whole_number(1), help="at most this many rows")
    parser.add_argument("--config", help="another registry file")
    add_output(parser, csv=True)
    parser.set_defaults(handler=_find)


def _find(args: argparse.Namespace) -> Any:
    return api.find(
        args.words or None,
        modality=args.modality,
        method=args.method,
        age_min=args.age_min,
        age_max=args.age_max,
        sex=args.sex,
        contrast=args.contrast,
        collection=args.collection,
        registered=args.registered,
        exact=args.exact,
        andor=args.andor,
        limit=args.limit,
        config=args.config,
        json=True,
        verbose=not args.quiet,
    )


def add_info(commands: Subcommands) -> None:
    """Add radget info."""
    parser = commands.add_parser("info", help="the dataset card of one or more datasets")
    parser.add_argument("datasets", nargs="+", help="registered dataset ids")
    parser.add_argument(
        "--shell",
        action="store_true",
        help="KEY='value' lines for the Slurm wrappers (one dataset)",
    )
    add_folders(parser)
    add_output(parser, csv=True)
    parser.set_defaults(handler=_info)


def _info(args: argparse.Namespace) -> Any:
    if args.shell:
        return api.shell(args.datasets[0], **folder_arguments(args))
    return api.info(args.datasets, json=True, verbose=not args.quiet, **folder_arguments(args))


def add_list(commands: Subcommands) -> None:
    """Add radget list."""
    parser = commands.add_parser("list", help="the registered datasets")
    parser.add_argument("-s", "--source", help="only datasets of this source")
    parser.add_argument("--config", help="another registry file")
    add_output(parser, csv=True)
    parser.set_defaults(handler=_list)


def _list(args: argparse.Namespace) -> Any:
    return api.list_(source=args.source, config=args.config, json=True, verbose=not args.quiet)


def add_cite(commands: Subcommands) -> None:
    """Add radget cite."""
    parser = commands.add_parser(
        "cite", help="citations and licences of datasets and their companions, and radget's"
    )
    parser.add_argument(
        "datasets", nargs="*", help="registered dataset ids (none: radget's own citation)"
    )
    parser.add_argument("-f", "--format", choices=["text", "bibtex"], default="text")
    parser.add_argument("--config", help="another registry file")
    add_output(parser)
    parser.set_defaults(handler=_cite)


def _cite(args: argparse.Namespace) -> Any:
    return api.cite(args.datasets, format=args.format, config=args.config)
