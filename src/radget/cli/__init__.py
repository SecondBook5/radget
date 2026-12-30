"""radget command line: one entry point, one module per task, the same options for every source.

    radget search lung --modality CT          radget idc tcga_luad
    radget info nsclc_radiogenomics           radget tcia "RIDER Lung CT"
    radget list                               radget synapse syn26722571
    radget manifest tcga_luad                 radget geo GSE103584
    radget download tcga_luad --shard 0       radget gdc TCGA-LUAD
    radget verify tcga_luad --deep            radget pdc PDC000153
    radget cite tcga_luad --format bibtex     radget direct <url>
    radget setup idc                          radget zenodo 22688334
    radget import ct_lymph_nodes <file>       radget midrc selection.csv
    radget unpack ct_lymph_nodes <folder>     radget catalog update --ref latest
    radget migrate nlst                       radget find "pediatric CT thymus"
    radget clinical tcga_luad                 radget discover tcia kidney
    radget check kits23                       radget capabilities --csv
    radget cohort create renal-cancer         radget cohort report renal-cancer
    radget catalog mine candidates.csv        radget catalog promote candidates.csv --execute
    radget terms draft terms.tsv              radget terms promote terms.tsv --reviewer NAME \
--execute

Results go to stdout as JSON (or CSV with --csv); progress goes to stderr (silenced by -q).
Exit status: 0 done, 1 a download or verification did not complete (or radget clinical left a file \
out), 2 an error (the message says why).
"""

from __future__ import annotations

import argparse
import errno
import os
import sys
from typing import Any

from radget import __version__
from radget.citations import software_text
from radget.cli import cohort, curation, datasets, discover, lookup, sources
from radget.errors import LicenceNotAccepted, RadgetError, long_path_hint
from radget.output import emit

# An OSError with one of these usually means radget cannot write where it was told to.
WRITE_ERRORS = {errno.EACCES, errno.EPERM, errno.EROFS, errno.ENOENT, errno.ENOTDIR, errno.ENOSPC}
VERSION_NOTE = (
    f"Cite: {software_text()}\n"
    "Cite the datasets you use too: radget cite <dataset>. radget's design follows gget "
    "(Luebbert & Pachter, Bioinformatics 2023); radget cite prints both references."
)


# In the order the help lists them.
COMMANDS = (
    lookup.add_search,
    lookup.add_find,
    discover.add_discover,
    discover.add_capabilities,
    curation.add_catalog,
    curation.add_terms,
    lookup.add_info,
    lookup.add_list,
    datasets.add_manifest,
    datasets.add_download,
    datasets.add_verify,
    lookup.add_cite,
    cohort.add_cohort,
    datasets.add_import,
    datasets.add_unpack,
    datasets.add_clinical,
    discover.add_check,
    datasets.add_setup,
    datasets.add_migrate,
    sources.add_idc,
    sources.add_tcia,
    sources.add_synapse,
    sources.add_geo,
    sources.add_gdc,
    sources.add_pdc,
    sources.add_direct,
    sources.add_zenodo,
    sources.add_midrc,
)


# ----------------------------------------------------------------------
# The parser
# ----------------------------------------------------------------------


def build_parser() -> argparse.ArgumentParser:
    """The argument parser of every command."""
    parser = argparse.ArgumentParser(
        prog="radget", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument(
        "-v", "--version", action="version", version=f"radget {__version__}\n{VERSION_NOTE}"
    )
    commands = parser.add_subparsers(dest="module", required=True, metavar="module")
    for add_command in COMMANDS:
        add_command(commands)
    return parser


# ----------------------------------------------------------------------
# Exit status
# ----------------------------------------------------------------------


def _status(result: Any) -> int:
    """The exit status: 1 when a download, check or verification did not complete, else 0.

    radget clinical is a report of its own, and 1 says that it left a file out. The clinical
    folder that a download builds is nested in the download's result, which never reads it.
    """
    if isinstance(result, list):  # rows, of which only those of radget check have a result
        return int(any(_as_dict(row).get("result") == "failed" for row in result))
    if not isinstance(result, dict):
        return 0
    incomplete = (
        _verification_failed(result)
        or _companions_not_built(result)
        or _transfer_incomplete(result)
        or bool(result.get("incomplete"))  # a cohort with a dataset that could not be read whole
    )
    return int(incomplete)


def _as_dict(value: Any) -> dict[str, Any]:
    """The value if it is a dict, else an empty one. A result need not have every part."""
    return value if isinstance(value, dict) else {}


def _verification_failed(result: dict[str, Any]) -> bool:
    """Did a verification not pass? The result is a report itself, or holds one."""
    reports = [result, _as_dict(result.get("verify")), _as_dict(result.get("extras"))]
    return any(report.get("passed") is False for report in reports)


def _companions_not_built(result: dict[str, Any]) -> bool:
    """Did a companion's manifest build stop? Its files were then not fetched."""
    return bool(_as_dict(result.get("companions")).get("not_built"))


def _transfer_incomplete(result: dict[str, Any]) -> bool:
    """Did any shard run leave failed objects, or stop early?"""
    return any(run.get("failed") or run.get("stopped") for run in _shard_runs(result))


def _shard_runs(result: dict[str, Any]) -> list[Any]:
    """Every shard run of a result: of the images, the companions, a cohort and an import."""
    return [
        *_image_runs(result),
        *_companion_runs(result),
        *_cohort_runs(result),
        *_import_runs(result),
    ]


def _image_runs(result: dict[str, Any]) -> list[Any]:
    """The shard runs of the images, from radget download or from a source command."""
    runs: list[Any] = []
    for key in ("images", "download"):
        part = _as_dict(result.get(key))
        runs += _listed_shards(part) + _listed_shards(_as_dict(part.get("images")))
    return runs


def _listed_shards(part: dict[str, Any]) -> list[Any]:
    """The shard runs a part lists.

    A manifest result only counts its shards, so it lists none.
    """
    shards = part.get("shards")
    return shards if isinstance(shards, list) else []


def _companion_runs(result: dict[str, Any]) -> list[Any]:
    """The shard runs of the companions, which are listed per manifest."""
    per_manifest = _as_dict(result.get("companions")).get("companions", {})
    return [run for runs in per_manifest.values() for run in runs]


def _cohort_runs(result: dict[str, Any]) -> list[Any]:
    """The shard runs of a cohort's download, which are listed per dataset and group."""
    per_dataset = _as_dict(result.get("cohort_objects"))
    return [run for groups in per_dataset.values() for runs in groups.values() for run in runs]


def _import_runs(result: dict[str, Any]) -> list[Any]:
    """An import is one shard run."""
    return [result["import"]] if isinstance(result.get("import"), dict) else []


# ----------------------------------------------------------------------
# Running a command
# ----------------------------------------------------------------------


def run(args: argparse.Namespace) -> tuple[Any, bool]:
    """Run the parsed command. Returns its result, and whether to print it as CSV."""
    return args.handler(args), bool(getattr(args, "csv", False))


def _agree(e: LicenceNotAccepted) -> bool:
    """Ask on the terminal (stderr) whether the user confirms the terms. Only "yes" confirms."""
    sys.stderr.write(
        f"{e.subject}: {e.terms}.\nType yes to confirm that your use complies with these terms: "
    )
    sys.stderr.flush()
    return sys.stdin.readline().strip().lower() == "yes"


def run_confirming(args: argparse.Namespace) -> tuple[Any, bool]:
    """Run the command. On a terminal, ask once for terms that need confirmation.

    Without a terminal the error stands.
    """
    try:
        return run(args)
    except LicenceNotAccepted as e:
        if not sys.stdin.isatty() or not _agree(e):
            raise
        args.accept_licence = True
        return run(args)


def _utf8_output() -> None:
    """Write output in UTF-8 on Windows, which writes a redirected one in its own code page.

    That code page lacks most scripts. PYTHONIOENCODING, when set, still has its way.
    """
    reconfigure = getattr(sys.stdout, "reconfigure", None)
    if sys.platform == "win32" and reconfigure and not os.environ.get("PYTHONIOENCODING"):
        reconfigure(encoding="utf-8")


def main(argv: list[str] | None = None) -> int:
    """Entry point of the radget command."""
    _utf8_output()
    args = build_parser().parse_args(argv)
    try:
        result, csv = run_confirming(args)
    except RadgetError as e:
        print(f"radget {args.module}: {e}", file=sys.stderr)
        return 2
    # Most often a folder that cannot be created: one line that says which and why.
    except OSError as e:
        where = f" ({e.filename})" if e.filename else ""
        hint = (
            "; set RADGET_ROOT or pass --root to a folder you can write"
            if e.errno in WRITE_ERRORS
            else ""
        )
        hint = long_path_hint(e) or hint
        print(f"radget {args.module}: {e.strerror or e}{where}{hint}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        print("interrupted", file=sys.stderr)
        return 130
    try:
        emit(result, args.out, as_csv=csv, private=getattr(args, "private", False))
    except OSError as e:
        if not args.out:
            raise
        print(f"radget {args.module}: cannot write {args.out}: {e.strerror or e}", file=sys.stderr)
        return 2
    return _status(result)


if __name__ == "__main__":
    sys.exit(main())
