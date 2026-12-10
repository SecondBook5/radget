"""The source modules of the Python API: one function per source, with the command line's arguments.

    import radget
    radget.idc("tcga_luad")                       what IDC holds for a collection (counts only)
    radget.tcia("RIDER Lung CT", download=True)   fetch a TCIA collection into the standard layout
    radget.tcia("tcga-kirc-radiogenomics", files="*", download=True)   the plain files of a TCIA page
    radget.gdc("TCGA-LUAD")                       open-access files of a GDC project
    radget.zenodo("22688334")                     the files of one version of a Zenodo record
    radget.midrc("selection.csv")                 MIDRC data files listed by object id (MIDRC_CREDENTIALS)

Each one lists what the source holds, or with download=True fetches it into the standard layout as a dataset
defined on the fly (same manifests, verification and card as a registered dataset).
"""

from __future__ import annotations

import re
from collections import Counter
from pathlib import Path
from typing import Any

from radget import manifests, pipeline, registry
from radget.errors import AccessRefused, RadgetError
from radget.layout import Paths
from radget.output import configure, log, table
from radget.registry import Archive, Companion, Dataset, Group
from radget.sources.common import licence_terms

PathLike = str | Path | None


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", text.lower()).strip("_")


def _adhoc(source: str, accession: str, dataset_id: str | None, **kw: Any) -> Dataset:
    """A dataset defined on the fly by a source module (never one of the registry's); same layout as any other."""
    did = dataset_id or f"{source}_{_slug(accession)}"
    if not registry.ID.match(did):
        raise RadgetError(f"dataset id {did!r}: use lower case letters, digits and _")
    if did in registry.load():  # its folder is the registered dataset's: this run would replace its manifest
        raise RadgetError(
            f"{did} is a registered dataset: fetch it with radget manifest {did} and radget download {did}, "
            f"or give this download another --dataset-id"
        )
    default_root, _ = registry.settings()
    base: dict[str, Any] = {
        "dataset_id": did,
        "title": f"{source}:{accession}",
        "summary": f"Fetched with radget {source}",
        "source": source,
        "accession": accession,
        "release": "",
        "modalities": (),
        "body_regions": (),
        "licence": "as recorded per object in the manifest",
        "citation": "see the source",
        "dois": (),
        "papers": (),
        "catalog": (),
        "layout": "standard",
        "legacy": None,
        "shards": 1,
        "default_root": default_root,
    }
    return Dataset(**{**base, **kw})


def _only_this(ds: Dataset, paths: Paths, source: str, accession: str) -> None:
    """Refuse a folder that holds another accession of the source: one folder would mix the two."""
    for path in sorted((paths.manifests / source).glob("*/summary.json")):
        held = manifests.accession(manifests.read_summary(path.parent))
        if held and held.casefold() != accession.casefold():
            raise RadgetError(
                f"{ds.dataset_id} holds {source}:{held}; give another --dataset-id to fetch {source}:{accession}"
            )


def _rebuilding(held: Any, wanted: Any) -> str:
    built_for = f"for {held}" if held else "before radget recorded what a manifest selects"
    return f"the manifest was built {built_for}; rebuilding it for {wanted} (files already downloaded stay)"


def _source_run(
    ds: Dataset,
    companion: bool,
    limit: int | None,
    workers: int,
    root: PathLike,
    confirmation: tuple[str, dict[str, str]] | None = None,
    *,
    accept_licence: bool = False,
    selection: dict[str, list[str]] | None = None,
    any_accession: bool = False,
    **source_args: Any,
) -> dict[str, Any]:
    """Build (or reuse) the manifest of an ad-hoc dataset, download it and verify it.

    An existing manifest is reused, so a rerun resumes, unless it was built for another selection (other
    --files, groups, extensions or data types), or does not say for which: it is then rebuilt, and the files
    already downloaded stay. selection is what the caller selects, as the source records it in summary.json
    (for images, when the dataset's groups do not say it all: a MIDRC selection file); accept_licence
    confirms a companion's terms. A folder that holds another accession of the source is refused, unless
    any_accession: the accession then names the request (a selection file, a pinned file), not a collection.
    """
    _, paths = pipeline.resolve(ds, root=root)
    if not any_accession:
        for source, accession in [(c.source, c.accession) for c in ds.companions] or [(ds.source, ds.accession)]:
            _only_this(ds, paths, source, accession)
    opts = pipeline.Options(workers=workers, limit=limit)
    built: Any
    if companion:  # reuse the latest manifests, so a rerun resumes
        existing = pipeline.companion_manifests(ds, paths)
        missing = pipeline.not_built(ds, existing)  # asked for now, but not by the run that built the others
        kept = [manifests.read_summary(p).get("selection") for _, p in existing]
        changed = selection is not None and any(k != selection for k in kept)
        if changed:
            log(_rebuilding(kept[0], selection))
        if existing and not changed and not missing:
            built = {pipeline.companion_label(s, p): str(p) for s, p in existing}
        else:
            built = pipeline.build_companions(ds, paths, force=bool(existing))
        got = pipeline.download_companions(ds, paths, opts, log=log, accept_licence=accept_licence)
    else:
        mdir = paths.manifest_dir(ds.source, pipeline.images_release(ds))
        exists = (mdir / "summary.json").exists()
        held = manifests.read_summary(mdir).get("selection") if exists else None
        wanted = selection if selection is not None else ds.selection(ds.download)
        if exists and held == wanted:
            built = {"manifest_dir": str(mdir), "reused": True}
        else:
            if exists:
                log(_rebuilding(held, wanted))
            built = pipeline.build_images(
                ds, paths, groups=list(ds.download), shards=1, release=None, force=exists, **source_args
            )
            built["rebuilt_for_new_selection"] = exists
        got = pipeline.download_images(ds, paths, opts, log=log, confirmation=confirmation)
    return {"dataset": ds.dataset_id, "manifest": built, "download": got, "verify": pipeline.verify(ds, paths, log=log)}


def idc(
    collection_id: str,
    download: bool = False,
    groups: str | list[str] | None = None,
    describe: bool = False,
    dataset_id: str | None = None,
    root: PathLike = None,
    limit: int | None = None,
    workers: int = 8,
    accept_licence: bool = False,
    json: bool = False,
    out: PathLike = None,
    verbose: bool = True,
) -> Any:
    """What IDC holds for a collection, by modality and analysis result.

    With describe, count the original series by body region, contrast phase and usability (read from
    series descriptions). With download, fetch its original-collection series (groups: modalities in lower
    case) into the standard layout. Series under a licence other than CC BY, or under none, need
    accept_licence=True.
    """
    configure(verbose)
    from radget.sources import idc as src

    if describe and not download:
        return table(src.describe(collection_id), json, out)
    rows = src.listing(collection_id)
    if not download:
        return table(rows, json, out)
    mods = sorted({r["modality"] for r in rows if not r["analysis_result_id"]})
    ars = tuple(sorted({r["analysis_result_id"] for r in rows if r["analysis_result_id"]}))
    grps = tuple(Group(m.lower(), modalities=(m,)) for m in mods) + (
        (Group("analysis", analysis_results=ars),) if ars else ()
    )
    ds = _adhoc(
        "idc", collection_id, dataset_id, groups=grps, release=registry.settings()[1].get("idc", ""), download=()
    )
    names = ds.select_groups(groups or [g.name for g in grps if not g.is_analysis])
    chosen = [ds.group(name) for name in names]
    stated: Counter[str] = Counter()
    for r in rows:
        if any(g.holds(r["modality"], r["analysis_result_id"]) for g in chosen):
            stated[r["licence"] or ""] += r["series"]
    return _fetch_series(ds, names, licence_terms("IDC", stated, "series"), accept_licence, limit, workers, root)


def _fetch_series(
    ds: Dataset, groups: list[str], terms: str, accept_licence: bool, limit: int | None, workers: int, root: PathLike
) -> dict[str, Any]:
    """Fetch some groups of an ad-hoc collection, once the terms of their series, if any, are confirmed."""
    ds = Dataset(**{**ds.__dict__, "download": tuple(groups), "confirm": terms})
    confirmation = pipeline.confirm(ds.dataset_id, ds.confirm, accept_licence)  # before any write
    return _source_run(ds, False, limit, workers, root, confirmation)


def _tcia_files(
    name: str,
    patterns: tuple[str, ...],
    aspera: bool,
    accept_licence: bool,
    dataset_id: str | None,
    root: PathLike,
    limit: int | None,
    workers: int,
) -> dict[str, Any]:
    """Fetch the plain files of one TCIA page, with aspera its packages' files too, as an ad-hoc dataset."""
    from radget.aspera import tool
    from radget.sources import tcia_aspera
    from radget.sources import tcia_files as src

    page = src.find(name)
    found = src.downloads(page)
    wanted = [d for d in found if d.fetched and src.matches(d, patterns)]
    packages = tcia_aspera.packages(found) if aspera else []
    if aspera and not packages:
        raise RadgetError(f"TCIA's {page.kind} {page.slug} has no IBM Aspera package: leave --aspera out")
    if packages:
        tool()  # before any write
    elif not wanted:
        raise src.nothing_to_fetch(page, sum(d.fetched for d in found), [d for d in found if not d.fetched], patterns)
    comps = tuple(
        Companion(
            source=source,
            accession=page.slug,
            title=f"{page.title} (TCIA {page.kind})",
            licence="as TCIA states per file",
            citation=f"https://doi.org/{page.doi}" if page.doi else "see the source",
            dois=(page.doi,) if page.doi else (),
            patterns=patterns,
            confirm=src.terms(asked),
        )
        for source, asked in (("tcia_files", wanted), ("tcia_aspera", packages))
        if asked
    )
    ds = _adhoc("tcia_files", page.slug, dataset_id, groups=(), download=(), companions=comps)
    pipeline.confirm_all(ds.dataset_id, pipeline.companion_terms(ds), accept_licence)  # before any write
    selection = {page.slug: list(patterns)}
    return _source_run(ds, True, limit, workers, root, accept_licence=accept_licence, selection=selection)


def tcia(
    collection: str | None = None,
    download: bool = False,
    groups: str | list[str] | None = None,
    dataset_id: str | None = None,
    root: PathLike = None,
    limit: int | None = None,
    workers: int = 8,
    files: str | list[str] | None = None,
    accept_licence: bool = False,
    aspera: bool = False,
    json: bool = False,
    out: PathLike = None,
    verbose: bool = True,
) -> Any:
    """What TCIA holds: all of it, a collection's DICOM series, or the plain files of one of its pages.

    With no collection: every TCIA collection and analysis result. With a collection: its series by modality,
    and with download, those series. With files ("*", or names and glob patterns): the other downloads of the
    collection's or analysis result's page (found by slug or short title), each with its status, and with
    download, the files radget fetches of them; with aspera, the files in the page's IBM Aspera packages too,
    through the ascli you installed. Series or files under a licence other than CC BY, or under none, need
    accept_licence=True.
    """
    configure(verbose)
    from radget.sources import tcia as src
    from radget.sources import tcia_aspera, tcia_files

    if aspera and files is None:
        raise RadgetError("--aspera goes with --files: it adds the files in the page's IBM Aspera packages")
    if collection is None:
        if download or files is not None:
            raise RadgetError("name a TCIA collection or analysis result")
        return table(tcia_files.catalog(), json, out)
    if files is not None:
        names = files.split(",") if isinstance(files, str) else files
        patterns = tuple(n.strip() for n in names if n.strip()) or ("*",)
        if not download:
            listed = tcia_files.listing(collection, patterns)
            return table(tcia_aspera.listing(listed, patterns) if aspera else listed, json, out)
        return _tcia_files(collection, patterns, aspera, accept_licence, dataset_id, root, limit, workers)
    found = src.public_series(collection)
    rows = src.counts(collection, found)
    if not download:
        return table(rows, json, out)
    grps = tuple(Group(str(r["modality"]).lower(), modalities=(str(r["modality"]),)) for r in rows)
    ds = _adhoc("tcia", collection, dataset_id, groups=grps, download=())
    names = ds.select_groups(groups or [g.name for g in grps])
    chosen = [ds.group(name) for name in names]
    stated = Counter(
        str(r.get("LicenseName") or "") for r in found if any(g.holds(str(r.get("Modality")), None) for g in chosen)
    )
    return _fetch_series(ds, names, licence_terms("TCIA", stated, "series"), accept_licence, limit, workers, root)


def synapse(
    entity_id: str,
    download: bool = False,
    extensions: str | list[str] | None = None,
    dataset_id: str | None = None,
    root: PathLike = None,
    limit: int | None = None,
    workers: int = 8,
    json: bool = False,
    out: PathLike = None,
    verbose: bool = True,
) -> Any:
    """Files under a Synapse folder or project, by extension (needs SYNAPSE_AUTH_TOKEN).

    With download and extensions, fetch the files with these extensions.
    """
    configure(verbose)
    from radget.sources import synapse as src

    if not download:
        return table(src.listing(entity_id), json, out)
    named = extensions.split(",") if isinstance(extensions, str) else extensions or ()
    exts = tuple(e.strip().lower() for e in named if e.strip())
    if not exts:
        raise RadgetError("name the file extensions to fetch, for example --extensions .nii.gz,.mha")
    ds = _adhoc(
        "synapse",
        entity_id,
        dataset_id,
        groups=(Group("files", parent=entity_id, extensions=exts), Group("other", parent=entity_id)),
        download=("files",),
    )
    result = _source_run(ds, False, limit, workers, root)
    left = result["manifest"].get("files_left_out")
    if left:
        log(f"{left} file(s) under {entity_id} have another extension and are left out")
    return result


def direct(
    url: str,
    download: bool = False,
    sha256: str | None = None,
    size: int | None = None,
    file_name: str | None = None,
    dataset_id: str | None = None,
    root: PathLike = None,
    json: bool = False,
    out: PathLike = None,
    verbose: bool = True,
) -> Any:
    """The size of a file at a URL (or gdrive:<id>); with download, fetch it, pinned by sha256 and size."""
    configure(verbose)
    from radget.sources import direct as src

    if not download:
        return table(src.listing(url), json, out)
    if not (sha256 and size and file_name):
        raise RadgetError("a direct download is pinned: give --sha256, --size and --file-name")
    pipeline.at_least(1, size=size)
    gid = url[len("gdrive:") :] if url.startswith("gdrive:") else ""
    archive = Archive(file_name, sha256, size, url="" if gid else url, gdrive_id=gid)
    ds = _adhoc(
        "direct",
        dataset_id or _slug(file_name),
        dataset_id or f"direct_{_slug(file_name)}",
        groups=(Group("archive"),),
        download=("archive",),
        archive=archive,
    )
    return _source_run(ds, False, None, 1, root, any_accession=True)


def zenodo(
    record_id: str,
    download: bool = False,
    files: str | list[str] | None = None,
    accept_licence: bool = False,
    dataset_id: str | None = None,
    root: PathLike = None,
    limit: int | None = None,
    workers: int = 8,
    json: bool = False,
    out: PathLike = None,
    verbose: bool = True,
) -> Any:
    """One version of a Zenodo record: title, version, licence, access, DOI and its files with sizes and MD5s.

    With download, fetch its files (or those whose names match files: names or glob patterns) into the
    standard layout, checked against Zenodo's MD5. Restricted records are refused; a non-commercial,
    no-derivatives or unstated licence needs accept_licence=True.
    """
    configure(verbose)
    from radget.sources import zenodo as src

    if not download:
        return table(src.listing(record_id), json, out)
    rec = src.record(record_id)
    if not src.is_open(rec):
        raise AccessRefused(src.refusal(rec))
    rid = src.record_id(rec)
    patterns = tuple(files.split(",") if isinstance(files, str) else files or ("*",))
    ds = _adhoc(
        "zenodo",
        rid,
        dataset_id,
        title=str(rec["metadata"].get("title", f"zenodo:{rid}")),
        licence=src.licence_id(rec) or "not stated in the Zenodo record",
        citation=src.citation(rec),
        dois=(str(rec.get("doi", "")),) if rec.get("doi") else (),
        groups=(Group("files", files=tuple(p.strip() for p in patterns)), Group("other", files=("*",))),
        download=("files",),
        confirm=src.terms(rec),
    )
    confirmation = pipeline.confirm(ds.dataset_id, ds.confirm, accept_licence)
    return _source_run(ds, False, limit, workers, root, confirmation, rec=rec)


def midrc(
    selection: str | Path,
    download: bool = False,
    accept_licence: bool = False,
    dataset_id: str | None = None,
    root: PathLike = None,
    limit: int | None = None,
    workers: int = 8,
    json: bool = False,
    out: PathLike = None,
    verbose: bool = True,
) -> Any:
    """MIDRC data files listed by object id in a selection CSV (column object_id; needs MIDRC_CREDENTIALS).

    Lists each object's modality, series description, slice thickness, size, project and licence. With
    download, fetch them into the standard layout, checked against MIDRC's size and MD5; MIDRC's data use
    agreement needs accept_licence=True. Object ids that MIDRC's index does not know, or that are not open
    access, are refused and named. The dataset id defaults to midrc_<first 12 hex of the selection's sha256>.
    """
    configure(verbose)
    from radget.sources import midrc as src

    if not download:
        return table(src.listing(selection), json, out)
    ids = src.read_selection(selection)
    digest = src.selection_sha256(ids)
    did = dataset_id or src.default_dataset_id(ids)
    ds = _adhoc(
        "midrc",
        digest[:12],
        did,
        title=f"MIDRC selection of {len(ids)} data file(s)",
        summary=f"Fetched with radget midrc from a selection of {len(ids)} object id(s)",
        licence=src.LICENCE,
        citation=src.CITATION,
        groups=(),
        download=(),
        confirm=src.TERMS,
    )
    confirmation = pipeline.confirm(ds.dataset_id, ds.confirm, accept_licence)  # before any request
    recs = src.records(ids)
    mods = sorted({str(r.get("modality") or "other") for r in recs})
    grps = tuple(Group(src.group_of({"modality": m}), modalities=(m,)) for m in mods)
    ds = Dataset(**{**ds.__dict__, "groups": grps, "download": tuple(g.name for g in grps)})
    picked = {"object_ids_sha256": [digest]}
    return _source_run(
        ds,
        False,
        limit,
        workers,
        root,
        confirmation,
        selection=picked,
        any_accession=True,
        selection_file=selection,
        recs=recs,
    )


def _companion_source(
    source: str,
    accession: str,
    download: bool,
    dataset_id: str | None,
    root: PathLike,
    json: bool,
    out: PathLike,
    **comp: Any,
) -> Any:
    from radget.sources import gdc, geo, pdc

    mod = {"geo": geo, "gdc": gdc, "pdc": pdc}[source]
    if not download:
        return table(mod.listing(accession), json, out)
    c = Companion(
        source=source,
        accession=accession,
        title=f"{source}:{accession}",
        licence="as stated by the provider",
        citation="see the source",
        **comp,
    )
    ds = _adhoc(source, accession, dataset_id, groups=(), download=(), companions=(c,))
    return _source_run(ds, True, None, 8, root, selection=mod.selection([c]))


def geo(
    accession: str,
    download: bool = False,
    link_field: str = "title",
    link_pattern: str = "",
    dataset_id: str | None = None,
    root: PathLike = None,
    json: bool = False,
    out: PathLike = None,
    verbose: bool = True,
) -> Any:
    """A GEO series (title, samples, files and sizes); with download, fetch its matrix and supplementary files."""
    configure(verbose)
    return _companion_source(
        "geo",
        accession,
        download,
        dataset_id,
        root,
        json,
        out,
        folders=("matrix", "suppl"),
        link_field=link_field,
        link_pattern=link_pattern,
    )


def gdc(
    project_id: str,
    download: bool = False,
    data_types: str | list[str] | None = None,
    dataset_id: str | None = None,
    root: PathLike = None,
    json: bool = False,
    out: PathLike = None,
    verbose: bool = True,
) -> Any:
    """Open-access files of a GDC project by data type; with download and data_types, fetch them."""
    configure(verbose)
    types = tuple(data_types.split(",") if isinstance(data_types, str) else data_types or ())
    if download and not types:
        raise RadgetError("name the GDC data types to fetch, for example --data-types 'Gene Expression Quantification'")
    return _companion_source("gdc", project_id, download, dataset_id, root, json, out, data_types=types)


def pdc(
    study_id: str,
    download: bool = False,
    data_categories: str | list[str] | None = None,
    dataset_id: str | None = None,
    root: PathLike = None,
    json: bool = False,
    out: PathLike = None,
    verbose: bool = True,
) -> Any:
    """Files of a PDC study, by data category.

    With download, fetch the named categories (default: Protein Assembly, the processed reports).
    """
    configure(verbose)
    cats = tuple(
        data_categories.split(",") if isinstance(data_categories, str) else data_categories or ("Protein Assembly",)
    )
    return _companion_source("pdc", study_id, download, dataset_id, root, json, out, data_categories=cats)
