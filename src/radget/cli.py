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
    radget catalog mine candidates.csv        radget catalog promote candidates.csv --execute
    radget terms draft terms.tsv              radget terms promote terms.tsv --reviewer NAME --execute

Results go to stdout as JSON (or CSV with --csv); progress goes to stderr (silenced by -q).
Exit status: 0 done, 1 a download or verification did not complete, 2 an error (the message says why).
"""

from __future__ import annotations

import argparse
import errno
import sys
from collections.abc import Callable
from typing import Any

from radget import __version__, api, source_api
from radget.cite import software_text
from radget.errors import LicenceNotAccepted, RadgetError
from radget.output import emit

WRITE_ERRORS = {errno.EACCES, errno.EPERM, errno.EROFS, errno.ENOENT, errno.ENOTDIR, errno.ENOSPC}
VERSION_NOTE = (
    f"Cite: {software_text()}\n"
    "Cite the datasets you use too: radget cite <dataset>. radget's design follows gget "
    "(Luebbert & Pachter, Bioinformatics 2023); radget cite prints both references."
)


def _out(p: argparse.ArgumentParser, csv: bool = False) -> None:
    p.add_argument("-o", "--out", help="write the result to this file instead of stdout")
    if csv:
        p.add_argument("-csv", "--csv", action="store_true", help="CSV instead of JSON")
    p.add_argument("-q", "--quiet", action="store_true", help="no progress information on stderr")


def _at_least(least: int) -> Callable[[str], int]:
    """An argument type: a whole number of at least least."""

    def parse(text: str) -> int:
        try:
            value = int(text)
        except ValueError:
            raise argparse.ArgumentTypeError(f"{text!r} is not a whole number") from None
        if value < least:
            raise argparse.ArgumentTypeError(f"{value} is less than {least}")
        return value

    return parse


def _where(p: argparse.ArgumentParser) -> None:
    p.add_argument("--root", help="cohort root (default: RADGET_ROOT, else the registry's [defaults] root)")
    p.add_argument("--data-root", help="images folder for this run instead of the layout's")
    p.add_argument("--manifest-root", help="manifests folder for this run instead of the layout's")
    p.add_argument("--config", help="another registry file (default: RADGET_CONFIG, else the bundled one)")
    p.add_argument("--release", help="manifest release to use (default: the registry's, or the latest built)")


def _accept(p: argparse.ArgumentParser) -> None:
    p.add_argument(
        "--accept-licence",
        action="store_true",
        help="confirm restrictive or unclear terms (non-commercial, no licence stated); recorded on the card",
    )


def _adhoc(p: argparse.ArgumentParser, accession: str, help_: str, optional: bool = False) -> None:
    if optional:
        p.add_argument(accession, nargs="?", help=help_)
    else:
        p.add_argument(accession, help=help_)
    p.add_argument("-d", "--download", action="store_true", help="fetch into the standard layout, not only list")
    p.add_argument("--dataset-id", help="folder name under the root (default: <source>_<accession>)")
    p.add_argument("--root", help="cohort root (default: RADGET_ROOT, else the registry's [defaults] root)")
    _out(p, csv=True)


def build_parser() -> argparse.ArgumentParser:
    """The argument parser of every module."""
    ap = argparse.ArgumentParser(
        prog="radget", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    ap.add_argument("-v", "--version", action="version", version=f"radget {__version__}\n{VERSION_NOTE}")
    sub = ap.add_subparsers(dest="module", required=True, metavar="module")

    p = sub.add_parser("search", help="search registered datasets and the radiology dataset catalog")
    p.add_argument("keywords", nargs="*", help="words matched in names, titles, summaries and MeSH terms")
    p.add_argument("-m", "--modality", help="CT, MR, PT, X-ray, US, NM, SM ...")
    p.add_argument("-r", "--region", help="chest, brain, abdomen, pelvis, limbs ...")
    p.add_argument("-s", "--source", help="only what radget can fetch from this source")
    p.add_argument("--verified", action="store_true", help="only catalog rows verified by its curators")
    p.add_argument("-ao", "--andor", choices=["or", "and"], default="or", help="any keyword (or) or all (and)")
    p.add_argument("-l", "--limit", type=_at_least(1), help="at most this many rows")
    p.add_argument("--config", help="another registry file")
    _out(p, csv=True)

    p = sub.add_parser(
        "find", help="find which IDC collections hold annotations of a structure, by method, age, contrast"
    )
    p.add_argument(
        "words", nargs="*", help="structure names or plain English; each argument is one phrase with --exact"
    )
    p.add_argument("-m", "--modality", help="modality of the annotated images: CT, MR, PT ...")
    p.add_argument("--method", choices=["manual", "semiautomatic", "automatic"], help="how the annotation was made")
    p.add_argument("--age-min", type=float, help="patients at least this many years old")
    p.add_argument("--age-max", type=float, help="patients at most this many years old")
    p.add_argument("--sex", choices=["F", "M"], help="patient sex")
    p.add_argument("--contrast", action="store_true", help="only images whose series records contrast in IDC")
    p.add_argument("--collection", nargs="+", help="only these IDC collections (give the words before it)")
    p.add_argument("--registered", action="store_true", help="only collections radget registers")
    p.add_argument("--exact", action="store_true", help="match the words as text inside IDC's own terms")
    p.add_argument("-ao", "--andor", choices=["or", "and"], default="or", help="any word (or) or all (and)")
    p.add_argument("-l", "--limit", type=_at_least(1), help="at most this many rows")
    p.add_argument("--config", help="another registry file")
    _out(p, csv=True)

    p = sub.add_parser("catalog", help="keep the search catalog current: update from upstream, mine PubMed, promote")
    actions = p.add_subparsers(dest="action", required=True, metavar="action")
    c = actions.add_parser(
        "update", help="the upstream catalog at a pinned commit: checked, compared, written on request"
    )
    c.add_argument("--ref", default="latest", help="commit, tag or branch of radiology_dataset_db (default: latest)")
    c.add_argument(
        "--execute", action="store_true", help="replace the bundled catalog (default: only show the changes)"
    )
    c.add_argument("--config", help="another registry file, whose catalog links are checked")
    _out(c)
    c = actions.add_parser("mine", help="PubMed papers the catalog lacks, written to a review file (nothing is added)")
    c.add_argument("review", help="the review file to write (.csv; it must not exist yet)")
    c.add_argument("--query", help="a PubMed query (default: the one that built the catalog)")
    c.add_argument("--mindate", help="earliest publication date: YYYY, YYYY/MM or YYYY/MM/DD")
    c.add_argument("--maxdate", help="latest publication date (default with --mindate: today)")
    c.add_argument(
        "--min-citations",
        type=_at_least(0),
        default=25,
        help="citations a paper older than the grace period needs (default 25)",
    )
    c.add_argument(
        "--grace-years",
        type=_at_least(0),
        default=1,
        help="papers from this many years back, or newer, need none (default 1)",
    )
    c.add_argument("--limit", type=_at_least(1), help="pilot: only the first N papers PubMed returns")
    c.add_argument("--no-check-links", action="store_true", help="do not ask the proposed dataset links")
    c.add_argument("-w", "--workers", type=_at_least(1), default=8, help="links checked in parallel (default 8)")
    _out(c)
    c = actions.add_parser("promote", help="add the rows you reviewed in a review file to the catalog")
    c.add_argument("review", help="review file (CSV in the catalog's columns) with verified set on the reviewed rows")
    c.add_argument("--execute", action="store_true", help="add them (default: only show what would be added)")
    _out(c)

    p = sub.add_parser("terms", help="keep radget find's term table current: draft what IDC's terms denote, promote")
    actions = p.add_subparsers(dest="action", required=True, metavar="action")
    c = actions.add_parser(
        "draft", help="what each IDC term not yet accepted denotes, from the NCI Thesaurus, in a review file"
    )
    c.add_argument("review", help="the review file to write (.tsv; it must not exist yet)")
    c.add_argument("--ncit", default="latest", help="NCI Thesaurus release, such as 26.11e (default: latest)")
    c.add_argument("--semantic", action="store_true", help="also SapBERT drafts for the terms nothing else matched")
    _out(c)
    c = actions.add_parser("promote", help="write the rows you reviewed in a review file to the term table")
    c.add_argument("review", help="review file written by radget terms draft, with accept set on the reviewed rows")
    c.add_argument("--reviewer", help="the name recorded as who accepted the rows (needed with --execute)")
    c.add_argument("--execute", action="store_true", help="write the table (default: only show what would be accepted)")
    _out(c)

    p = sub.add_parser("info", help="the dataset card of one or more datasets")
    p.add_argument("datasets", nargs="+", help="registered dataset ids")
    p.add_argument("--shell", action="store_true", help="KEY='value' lines for the Slurm wrappers (one dataset)")
    _where(p)
    _out(p, csv=True)

    p = sub.add_parser("list", help="the registered datasets")
    p.add_argument("-s", "--source", help="only datasets of this source")
    p.add_argument("--config", help="another registry file")
    _out(p, csv=True)

    p = sub.add_parser("manifest", help="build a dataset's versioned manifest")
    p.add_argument("dataset", help="registered dataset id")
    p.add_argument("-g", "--groups", help="comma-separated groups, or 'all' (default: the registry's download)")
    p.add_argument("--shards", type=_at_least(1), help="number of shards (default: the registry's)")
    p.add_argument("--companions", action="store_true", help="also build the molecular companions' manifests")
    p.add_argument("--no-images", action="store_true", help="skip the images manifest (with --companions)")
    p.add_argument("--force", action="store_true", help="rebuild an existing manifest (downloads are kept)")
    _where(p)
    _out(p)

    p = sub.add_parser("download", help="download a dataset from its manifest (resumable)")
    p.add_argument("dataset", help="registered dataset id")
    p.add_argument("--shard", type=_at_least(0), help="only this shard (the Slurm array task id)")
    p.add_argument("--limit", type=_at_least(1), help="pilot: only the first N objects of each shard")
    p.add_argument("-w", "--workers", type=_at_least(1), default=8, help="objects in parallel (default 8)")
    p.add_argument("--retries", type=_at_least(1), default=3, help="attempts per object (default 3)")
    p.add_argument("--s5-workers", type=_at_least(1), default=32, help="IDC: s5cmd workers per series (default 32)")
    p.add_argument("--timeout", type=_at_least(1), default=600, help="IDC: seconds per series attempt (default 600)")
    p.add_argument("--companions", action="store_true", help="also fetch the molecular companions and link tables")
    p.add_argument("--no-images", action="store_true", help="skip the images (with --companions or --extras)")
    p.add_argument("--extras", action="store_true", help="NLST: also fetch what TCIA has and IDC lacks")
    p.add_argument(
        "--refetch-mismatched",
        action="store_true",
        help="first remove objects the last deep verification found damaged (and still are), then fetch them again",
    )
    _accept(p)
    _where(p)
    _out(p)

    p = sub.add_parser("verify", help="check a download against its manifests")
    p.add_argument("dataset", help="registered dataset id")
    p.add_argument("--deep", action="store_true", help="file counts and exact bytes, or checksums")
    p.add_argument("-w", "--workers", type=_at_least(1), default=16, help="folders checked in parallel (default 16)")
    p.add_argument("--no-companions", action="store_true", help="only the images")
    p.add_argument("--no-images", action="store_true", help="only the companions")
    _where(p)
    _out(p)

    p = sub.add_parser("cite", help="citations and licences of datasets and their companions, and radget's")
    p.add_argument("datasets", nargs="*", help="registered dataset ids (none: radget's own citation)")
    p.add_argument("-f", "--format", choices=["text", "bibtex"], default="text")
    p.add_argument("--config", help="another registry file")
    _out(p)

    p = sub.add_parser("import", help="copy a file you already have into a dataset, checked by its checksum")
    p.add_argument("dataset", help="registered dataset id")
    p.add_argument("file", help="a manual companion's file, or a file of the dataset's download; copied, never run")
    p.add_argument("--companion", help="put the file in this manual companion (its accession)")
    p.add_argument("--expect-sha256", help="refuse the file unless its sha256 is this")
    _accept(p)
    _where(p)
    _out(p)

    p = sub.add_parser("unpack", help="check a downloaded ZIP archive, then extract it into a new, empty folder")
    p.add_argument("dataset", help="registered dataset id")
    p.add_argument("dest", help="a new or empty folder, outside the dataset's folders")
    p.add_argument("--file-name", help="which archive, by its published name or object id (when there are several)")
    _where(p)
    _out(p)

    p = sub.add_parser("setup", help="install or check what one source needs")
    p.add_argument("source", choices=["idc", "tcia", "synapse", "direct", "zenodo", "midrc", "geo", "gdc", "pdc"])
    p.add_argument("--check", action="store_true", help="only report; install nothing")
    p.add_argument("--reach", action="store_true", help="also try the source's public endpoint")
    _out(p)

    p = sub.add_parser("migrate", help="move a dataset from an older layout into the standard layout")
    p.add_argument("dataset", nargs="?", default="nlst", help="the dataset (default nlst)")
    p.add_argument("--execute", action="store_true", help="carry out the move (default: show the plan)")
    p.add_argument("--deep", action="store_true", help="deep verification before the move")
    p.add_argument("-w", "--workers", type=_at_least(1), default=16)
    p.add_argument("--root", help="cohort root of the standard layout")
    p.add_argument("--config", help="another registry file")
    _out(p)

    p = sub.add_parser("idc", help="NCI Imaging Data Commons: a collection's series")
    _adhoc(p, "collection_id", "IDC collection_id, such as tcga_luad")
    p.add_argument("-g", "--groups", help="with --download: comma-separated modality groups (default: all originals)")
    p.add_argument("--describe", action="store_true", help="count series by body region, contrast phase and usability")
    _accept(p)
    p.add_argument("--limit", type=_at_least(1), help="pilot: only the first N series")
    p.add_argument("-w", "--workers", type=_at_least(1), default=8)

    p = sub.add_parser("tcia", help="The Cancer Imaging Archive: what it holds, a collection's series, a page's files")
    _adhoc(
        p,
        "collection",
        "TCIA collection name, such as 'RIDER Lung CT'; with --files also an analysis result (none: list TCIA)",
        optional=True,
    )
    p.add_argument("-g", "--groups", help="with --download: comma-separated modality groups")
    p.add_argument(
        "--files",
        nargs="?",
        const="*",
        help="the page's other downloads instead of its series; optionally names or glob patterns (default: all)",
    )
    p.add_argument(
        "--aspera",
        action="store_true",
        help="with --files: also the files in the page's IBM Aspera packages (needs IBM's ascli, which you install)",
    )
    _accept(p)
    p.add_argument("--limit", type=_at_least(1), help="pilot: only the first N series or files")
    p.add_argument("-w", "--workers", type=_at_least(1), default=8)

    p = sub.add_parser("synapse", help="Synapse: files under a folder or project (SYNAPSE_AUTH_TOKEN)")
    _adhoc(p, "entity_id", "Synapse id, such as syn26722571")
    p.add_argument("--extensions", help="with --download: comma-separated file extensions, such as .nii.gz,.mha")
    p.add_argument("--limit", type=_at_least(1), help="pilot: only the first N files")
    p.add_argument("-w", "--workers", type=_at_least(1), default=8)

    p = sub.add_parser("geo", help="NCBI GEO: a series' matrix and supplementary files")
    _adhoc(p, "accession", "GEO series accession, such as GSE103584")
    p.add_argument("--link-field", default="title", help="sample field holding the imaging PatientID (default title)")
    p.add_argument("--link-pattern", default="", help="regex with one group that extracts it from that field")

    p = sub.add_parser("gdc", help="NCI Genomic Data Commons: a project's open-access files")
    _adhoc(p, "project_id", "GDC project id, such as TCGA-LUAD")
    p.add_argument("--data-types", help="with --download: comma-separated GDC data types")

    p = sub.add_parser("pdc", help="NCI Proteomic Data Commons: a study's files")
    _adhoc(p, "study_id", "PDC study id, such as PDC000153")
    p.add_argument("--data-categories", help="with --download: comma-separated categories (default Protein Assembly)")

    p = sub.add_parser("direct", help="one file from a URL or Google Drive (gdrive:<id>), pinned by sha256")
    _adhoc(p, "url", "https URL, or gdrive:<file id>")
    p.add_argument("--sha256", help="with --download: the expected sha256")
    p.add_argument("--size", type=_at_least(1), help="with --download: the expected size in bytes")
    p.add_argument("--file-name", help="with --download: the name to store it under")

    p = sub.add_parser("zenodo", help="Zenodo: the files of one version of a record")
    _adhoc(p, "record_id", "Zenodo record id, such as 22688334 (the digits after zenodo.org/records/)")
    p.add_argument("--files", help="with --download: comma-separated file names or glob patterns (default: all)")
    _accept(p)
    p.add_argument("--limit", type=_at_least(1), help="pilot: only the first N files")
    p.add_argument("-w", "--workers", type=_at_least(1), default=8)

    p = sub.add_parser("midrc", help="MIDRC data commons: data files listed by object id (MIDRC_CREDENTIALS)")
    _adhoc(p, "selection", "CSV with an object_id column of MIDRC data_file object ids (dg.MD1R/<uuid>)")
    _accept(p)
    p.add_argument("--limit", type=_at_least(1), help="pilot: only the first N files")
    p.add_argument("-w", "--workers", type=_at_least(1), default=8)
    return ap


def _where_kw(a: argparse.Namespace) -> dict[str, Any]:
    return {
        "root": a.root,
        "data_root": a.data_root,
        "manifest_root": a.manifest_root,
        "config": a.config,
        "release": a.release,
    }


def _status(result: Any) -> int:
    """1 when a download left failures or a verification did not pass, else 0."""
    if not isinstance(result, dict):
        return 0
    if result.get("passed") is False:
        return 1
    for key in ("verify", "extras"):
        if isinstance(result.get(key), dict) and result[key].get("passed") is False:
            return 1
    runs = []
    for key in ("images", "download"):
        part = result.get(key)
        if not isinstance(part, dict):
            continue
        # A download result lists its shard runs; a manifest result only counts its shards.
        for shards in (
            part.get("shards"),
            (part.get("images") or {}).get("shards") if isinstance(part.get("images"), dict) else None,
        ):
            if isinstance(shards, list):
                runs += shards
    comps = result.get("companions")
    if isinstance(comps, dict):
        if comps.get("not_built"):  # a companion source whose manifest build stopped was not fetched
            return 1
        runs += [s for shard_runs in comps.get("companions", {}).values() for s in shard_runs]
    if isinstance(result.get("import"), dict):  # radget import: one shard run
        runs.append(result["import"])
    return int(any(r.get("failed") or r.get("stopped") for r in runs))


def run(a: argparse.Namespace) -> tuple[Any, bool]:
    """Run one parsed module; returns (result, print as CSV)."""
    verbose = not a.quiet
    m = a.module
    csv = bool(getattr(a, "csv", False))
    calls: dict[str, Callable[[], Any]] = {
        "search": lambda: api.search(
            a.keywords or None,
            a.modality,
            a.region,
            a.source,
            a.verified,
            a.andor,
            a.limit,
            a.config,
            json=True,
            verbose=verbose,
        ),
        "find": lambda: api.find(
            a.words or None,
            a.modality,
            a.method,
            a.age_min,
            a.age_max,
            a.sex,
            a.contrast,
            a.collection,
            a.registered,
            a.exact,
            a.andor,
            a.limit,
            a.config,
            json=True,
            verbose=verbose,
        ),
        "catalog": lambda: {
            "update": lambda: api.catalog_update(a.ref, a.execute, a.config, verbose=verbose),
            "mine": lambda: api.catalog_mine(
                a.review,
                a.query,
                a.mindate,
                a.maxdate,
                a.min_citations,
                a.grace_years,
                a.limit,
                check_links=not a.no_check_links,
                workers=a.workers,
                verbose=verbose,
            ),
            "promote": lambda: api.catalog_promote(a.review, a.execute, verbose=verbose),
        }[a.action](),
        "terms": lambda: {
            "draft": lambda: api.terms_draft(a.review, a.ncit, a.semantic, verbose=verbose),
            "promote": lambda: api.terms_promote(a.review, a.reviewer, a.execute, verbose=verbose),
        }[a.action](),
        "info": lambda: (
            api.shell(a.datasets[0], **_where_kw(a))
            if a.shell
            else api.info(a.datasets, json=True, verbose=verbose, **_where_kw(a))
        ),
        "list": lambda: api.list_(a.source, a.config, json=True, verbose=verbose),
        "manifest": lambda: api.manifest(
            a.dataset,
            a.groups,
            a.shards,
            a.companions,
            images=not a.no_images,
            force=a.force,
            verbose=verbose,
            **_where_kw(a),
        ),
        "download": lambda: api.download(
            a.dataset,
            a.shard,
            a.limit,
            a.workers,
            a.retries,
            a.s5_workers,
            a.timeout,
            images=not a.no_images,
            companions=a.companions,
            extras=a.extras,
            accept_licence=a.accept_licence,
            refetch_mismatched=a.refetch_mismatched,
            verbose=verbose,
            **_where_kw(a),
        ),
        "verify": lambda: api.verify(
            a.dataset,
            a.deep,
            a.workers,
            companions=not a.no_companions,
            images=not a.no_images,
            verbose=verbose,
            **_where_kw(a),
        ),
        "cite": lambda: api.cite(a.datasets, a.format, a.config),
        "import": lambda: api.import_(
            a.dataset, a.file, a.companion, a.expect_sha256, a.accept_licence, verbose=verbose, **_where_kw(a)
        ),
        "unpack": lambda: api.unpack(a.dataset, a.dest, a.file_name, verbose=verbose, **_where_kw(a)),
        "setup": lambda: api.setup(a.source, a.check, a.reach, verbose=verbose),
        "migrate": lambda: api.migrate(a.dataset, a.execute, a.deep, a.workers, a.root, a.config, verbose=verbose),
        "idc": lambda: source_api.idc(
            a.collection_id,
            a.download,
            a.groups,
            describe=a.describe,
            dataset_id=a.dataset_id,
            root=a.root,
            limit=a.limit,
            workers=a.workers,
            accept_licence=a.accept_licence,
            json=True,
            verbose=verbose,
        ),
        "tcia": lambda: source_api.tcia(
            a.collection,
            a.download,
            a.groups,
            dataset_id=a.dataset_id,
            root=a.root,
            limit=a.limit,
            workers=a.workers,
            files=a.files,
            accept_licence=a.accept_licence,
            aspera=a.aspera,
            json=True,
            verbose=verbose,
        ),
        "synapse": lambda: source_api.synapse(
            a.entity_id, a.download, a.extensions, a.dataset_id, a.root, a.limit, a.workers, json=True, verbose=verbose
        ),
        "geo": lambda: source_api.geo(
            a.accession, a.download, a.link_field, a.link_pattern, a.dataset_id, a.root, json=True, verbose=verbose
        ),
        "gdc": lambda: source_api.gdc(
            a.project_id, a.download, a.data_types, a.dataset_id, a.root, json=True, verbose=verbose
        ),
        "pdc": lambda: source_api.pdc(
            a.study_id, a.download, a.data_categories, a.dataset_id, a.root, json=True, verbose=verbose
        ),
        "direct": lambda: source_api.direct(
            a.url, a.download, a.sha256, a.size, a.file_name, a.dataset_id, a.root, json=True, verbose=verbose
        ),
        "zenodo": lambda: source_api.zenodo(
            a.record_id,
            a.download,
            a.files,
            a.accept_licence,
            a.dataset_id,
            a.root,
            a.limit,
            a.workers,
            json=True,
            verbose=verbose,
        ),
        "midrc": lambda: source_api.midrc(
            a.selection,
            a.download,
            a.accept_licence,
            a.dataset_id,
            a.root,
            a.limit,
            a.workers,
            json=True,
            verbose=verbose,
        ),
    }
    return calls[m](), csv


def _agree(e: LicenceNotAccepted) -> bool:
    """Ask on the terminal (stderr) whether the user confirms the terms; only "yes" confirms."""
    sys.stderr.write(f"{e.subject}: {e.terms}.\nType yes to confirm that your use complies with these terms: ")
    sys.stderr.flush()
    return sys.stdin.readline().strip().lower() == "yes"


def run_confirming(a: argparse.Namespace) -> tuple[Any, bool]:
    """Run one module; on a terminal, ask once for terms that need confirmation (elsewhere the error stands)."""
    try:
        return run(a)
    except LicenceNotAccepted as e:
        if not sys.stdin.isatty() or not _agree(e):
            raise
        a.accept_licence = True
        return run(a)


def main(argv: list[str] | None = None) -> int:
    """Entry point of the radget command."""
    a = build_parser().parse_args(argv)
    try:
        result, csv = run_confirming(a)
    except RadgetError as e:
        print(f"radget {a.module}: {e}", file=sys.stderr)
        return 2
    except OSError as e:  # most often a folder that cannot be created: one line that says which and why
        where = f" ({e.filename})" if e.filename else ""
        hint = "; set RADGET_ROOT or pass --root to a folder you can write" if e.errno in WRITE_ERRORS else ""
        print(f"radget {a.module}: {e.strerror or e}{where}{hint}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        print("interrupted", file=sys.stderr)
        return 130
    try:
        emit(result, a.out, as_csv=csv)
    except OSError as e:
        if not a.out:
            raise
        print(f"radget {a.module}: cannot write {a.out}: {e.strerror or e}", file=sys.stderr)
        return 2
    return _status(result)


if __name__ == "__main__":
    sys.exit(main())
