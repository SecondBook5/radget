"""The Python API of the generic modules: one function per command-line module, same name, same arguments.

    import radget
    radget.search(["lung"], modality="CT")
    radget.find("pediatric CT with hand-drawn thymus contours")
    radget.info("nsclc_radiogenomics")
    radget.manifest("tcga_luad")
    radget.download("tcga_luad", shard=0)
    radget.verify("tcga_luad", deep=True)
    radget.cite("tcga_luad", format="bibtex")
    radget.import_("ct_lymph_nodes", "CT_NIH_Annotations.zip")   (`radget import`; import is a keyword)
    radget.unpack("ct_lymph_nodes", "~/work/ct_nih_annotations")
    radget.catalog_mine("candidates.csv")    (`radget catalog mine`; also catalog_update, catalog_promote)
    radget.terms_draft("terms.tsv")          (`radget terms draft`; also terms_promote)

The source modules (radget.idc, radget.gdc, ...) are in source_api.py. Tabular results are DataFrames
(json=True gives a list of dicts); run results are dicts. verbose=False silences progress lines (they go
to stderr). Every function raises RadgetError with a clear message.
"""

from __future__ import annotations

import shlex
from pathlib import Path
from typing import Any

from radget import archives, catalog, curate, deps, imports, mine, pipeline, registry, termdraft, termpromote
from radget.cite import cite as cite_text
from radget.errors import RadgetError
from radget.find import collections as find_collections
from radget.find import notes as find_notes
from radget.find import search as find_search
from radget.layout import Paths
from radget.migrate import migrate as run_migration
from radget.output import configure, emit, log, note, save, table
from radget.registry import Dataset
from radget.words import read as read_words

PathLike = str | Path | None


def _saved(result: dict[str, Any], out: PathLike) -> dict[str, Any]:
    """Also write a run's result to out (JSON), as -o does on the command line."""
    if out:
        emit(result, out)
    return result


def _datasets(names: str | list[str], config: PathLike) -> list[Dataset]:
    names = [names] if isinstance(names, str) else names
    return [registry.get(n, config) for n in names]


def search(
    keywords: str | list[str] | None = None,
    modality: str | None = None,
    region: str | None = None,
    source: str | None = None,
    verified: bool = False,
    andor: str = "or",
    limit: int | None = None,
    config: PathLike = None,
    json: bool = False,
    out: PathLike = None,
    verbose: bool = True,
) -> Any:
    """Search registered datasets and the bundled catalog of public radiology datasets.

    Args:
        keywords: one or more words matched in names, titles, summaries and MeSH terms.
        modality: CT, MR, PT, X-ray, US, NM, SM ...
        region: chest, brain, abdomen, pelvis, limbs ...
        source: only what radget can fetch from this source.
        verified: only catalog rows verified by the catalog's curators (registered datasets always show).
        andor: "or" (any keyword) or "and" (all keywords).
        limit: at most this many rows.
        config: another registry file.
        json: return a list of dicts instead of a DataFrame.
        out: also save the result (.csv or .json).
        verbose: print progress information.
    """
    configure(verbose)
    words = [keywords] if isinstance(keywords, str) else keywords
    pipeline.at_least(1, limit=limit)
    rows = catalog.search(registry.load(config), words, modality, region, source, verified, andor, limit)
    log(f"{len(rows)} matches" + (f": {catalog.credit(rows)}" if rows else ""))
    return table(rows, json, out)


def find(
    words: str | list[str] | None = None,
    modality: str | None = None,
    method: str | None = None,
    age_min: float | None = None,
    age_max: float | None = None,
    sex: str | None = None,
    contrast: bool = False,
    collection: str | list[str] | None = None,
    registered: bool = False,
    exact: bool = False,
    andor: str = "or",
    limit: int | None = None,
    config: PathLike = None,
    json: bool = False,
    out: PathLike = None,
    verbose: bool = True,
) -> Any:
    """Find which IDC collections hold annotations of a structure, by method, age, sex, contrast and modality.

    Counts patients and series per collection, annotation kind, method and image modality, with the command that
    fetches them. IDC's annotation tables (about 8 MB) are downloaded on the first run.

    Args:
        words: structure names or plain English ("pediatric CT with hand-drawn thymus contours"); each item of a
            list is one phrase with exact=True.
        modality: the modality of the annotated images: CT, MR, PT ...
        method: how the annotation was made: manual, semiautomatic or automatic.
        age_min: patients at least this many years old (an age filter leaves out patients with no usable age).
        age_max: patients at most this many years old.
        sex: F or M.
        contrast: only images whose series records a contrast agent or route in IDC; a record that says only none
            (NONE, W/O IV CONTRAST) does not count.
        collection: only these IDC collections, matched ignoring case, with dashes and spaces read as underscores
            (Pediatric-CT-SEG is pediatric_ct_seg); one IDC does not have stops the search.
        registered: only collections radget registers.
        exact: match the words as text inside IDC's own terms, with no synonyms and no reading of organ or kind.
        andor: "or" (any word) or "and" (every word in the same annotation series).
        limit: at most this many rows.
        config: another registry file.
        json: return a list of dicts instead of a DataFrame.
        out: also save the result (.csv or .json).
        verbose: print the count of matches (how the words were read and the caveats always print).
    """
    configure(verbose)
    pipeline.at_least(1, limit=limit)
    query = read_words(
        [words] if isinstance(words, str) else list(words or []),
        exact=exact,
        andor=andor,
        modality=modality,
        method=method,
        age_min=age_min,
        age_max=age_max,
        sex=sex,
        contrast=contrast,
        collections=find_collections([collection] if isinstance(collection, str) else collection or []),
        registered=registered,
    )
    found = find_search(registry.load(config), query, limit)
    # how the words were read, and the caveats, are part of the answer: they print even when quiet
    note("understood: " + " · ".join(query.understood))
    for caveat in (*query.notes, *find_notes(found, query)):
        note(f"note: {caveat}")
    log(f"{len(found.rows)} matches")
    return table(found.rows, json, out)


def _manifest_dir(ds: Dataset, paths: Paths, release: str | None) -> Path:
    """The images manifest folder of a release: the built one, else where it would be built today."""
    try:
        return pipeline.find_manifest(ds, paths, ds.source, release)
    except RadgetError:  # not built yet
        return paths.manifest_dir(ds.source, pipeline.images_release(ds, release))


def _pinned_release(ds: Dataset) -> str | None:
    """The release the registry pins: IDC's data release, an archive's sha256, a Zenodo record version."""
    return pipeline.pinned_release(ds) or None


def _info_record(ds: Dataset, paths: Paths, release: str | None) -> dict[str, Any]:
    from radget import card

    return {
        "dataset_id": ds.dataset_id,
        "title": ds.title,
        "summary": ds.summary,
        "source": ds.source,
        "accession": ds.accession,
        "release": _pinned_release(ds),
        "modalities": list(ds.modalities),
        "body_regions": list(ds.body_regions),
        "groups": ds.group_names,
        "download": list(ds.download),
        "not_fetched": list(ds.not_fetched),
        "shards": ds.shards,
        "licence": ds.licence,
        "licence_terms_to_confirm": ds.confirm or None,
        "citation": ds.citation,
        "dois": list(ds.dois),
        "pubmed": list(ds.papers),
        "layout": ds.layout,
        "companions": [
            {
                "source": c.source,
                "accession": c.accession,
                "title": c.title,
                "licence": c.licence,
                **({"origin": c.origin, "terms_to_confirm": c.confirm or None} if c.origin else {}),
                **({"terms_to_confirm": c.confirm} if c.confirm and not c.origin else {}),
            }
            for c in ds.companions
        ],
        "paths": {**paths.as_dict(), "manifest_dir": str(_manifest_dir(ds, paths, release))},
        "card": card.read(paths) or None,
    }


def info(
    datasets: str | list[str],
    release: str | None = None,
    root: PathLike = None,
    data_root: PathLike = None,
    manifest_root: PathLike = None,
    config: PathLike = None,
    json: bool = False,
    out: PathLike = None,
    verbose: bool = True,
) -> Any:
    """The dataset card of one or more registered datasets.

    Source, licence, citation, groups, folders (with the manifest folder of the release) and, once
    downloaded, the counts recorded in DATASET.json. The folder options work as in manifest and download.
    """
    configure(verbose)
    records = []
    for ds in _datasets(datasets, config):
        _, paths = pipeline.resolve(ds, root=root, data_root=data_root, manifest_root=manifest_root)
        records.append(_info_record(ds, paths, release))
    return table(records, json, out)


def shell(
    dataset: str,
    release: str | None = None,
    root: PathLike = None,
    data_root: PathLike = None,
    manifest_root: PathLike = None,
    config: PathLike = None,
) -> str:
    """A dataset's settings as KEY='value' lines, for the Slurm wrappers (config.sh evals them)."""
    ds = registry.get(dataset, config)
    _, paths = pipeline.resolve(ds, root=root, data_root=data_root, manifest_root=manifest_root)
    values = {
        "COLL_ID": ds.dataset_id,
        "COLL_SOURCE": ds.source,
        "COLL_IDC_VERSION": ds.release,
        "COLL_DATA": str(paths.images),
        "COLL_MANIFEST_ROOT": str(paths.manifests),
        "COLL_LOGS": str(paths.logs),
        "COLL_GROUPS": ",".join(ds.download),
        "COLL_SHARDS": str(ds.shards),
        "COLL_LAYOUT": ds.layout,
        "COLL_MANIFEST": str(_manifest_dir(ds, paths, release)),
    }
    return "\n".join(f"{k}={shlex.quote(v)}" for k, v in values.items())


def list_(
    source: str | None = None, config: PathLike = None, json: bool = False, out: PathLike = None, verbose: bool = True
) -> Any:
    """The registered datasets (optionally of one source), one row each."""
    configure(verbose)
    rows = [
        {
            "dataset_id": d.dataset_id,
            "title": d.title,
            "source": d.source,
            "accession": d.accession,
            "release": _pinned_release(d),
            "download": list(d.download),
            "licence": d.licence,
            "companions": [f"{c.source}:{c.accession}" for c in d.companions],
            "layout": d.layout,
        }
        for d in registry.load(config).values()
        if source in (None, d.source)
    ]
    return table(rows, json, out)


def manifest(
    dataset: str | Dataset,
    groups: str | list[str] | None = None,
    shards: int | None = None,
    companions: bool = False,
    images: bool = True,
    release: str | None = None,
    force: bool = False,
    root: PathLike = None,
    data_root: PathLike = None,
    manifest_root: PathLike = None,
    config: PathLike = None,
    out: PathLike = None,
    verbose: bool = True,
) -> dict[str, Any]:
    """Build the versioned manifest of a dataset.

    With companions, also the manifests of its molecular companions; images=False builds only those.
    """
    configure(verbose)
    pipeline.at_least(1, shards=shards)
    ds, paths = pipeline.resolve(dataset, config=config, root=root, data_root=data_root, manifest_root=manifest_root)
    result: dict[str, Any] = {"dataset": ds.dataset_id}
    if images and ds.source in registry.IMAGE_SOURCES:
        result["images"] = pipeline.build_images(
            ds, paths, groups=ds.select_groups(groups), shards=shards, release=release, force=force
        )
        log(f"{ds.dataset_id}: images manifest written to {result['images']['manifest_dir']}")
    if companions:
        result["companions"] = pipeline.build_companions(ds, paths, force=force, log=log)
    return _saved(result, out)


def download(
    dataset: str | Dataset,
    shard: int | None = None,
    limit: int | None = None,
    workers: int = 8,
    retries: int = 3,
    s5_workers: int = 32,
    timeout: int = 600,
    images: bool = True,
    companions: bool = False,
    extras: bool = False,
    accept_licence: bool = False,
    refetch_mismatched: bool = False,
    release: str | None = None,
    root: PathLike = None,
    data_root: PathLike = None,
    manifest_root: PathLike = None,
    config: PathLike = None,
    out: PathLike = None,
    verbose: bool = True,
) -> dict[str, Any]:
    """Download a dataset from its manifest: one shard (a Slurm array task) or all of them; resumable.

    With companions, also its molecular companions (and the link tables); with extras, NLST's TCIA
    extras; images=False skips the images. A dataset under restrictive or unclear terms (its registry
    entry's confirm), or a fetched companion under such terms, is downloaded only with accept_licence=True,
    which the dataset card records. With
    refetch_mismatched, objects that the last verification listed as mismatch (and that a deep check still
    finds so) are removed first, recorded in ledger/removed.tsv, and fetched again. What the dataset's registry
    entry says radget does not fetch (not_fetched) is logged and returned under that key.
    """
    configure(verbose)
    ds, paths = pipeline.resolve(dataset, config=config, root=root, data_root=data_root, manifest_root=manifest_root)
    if shard is not None and (companions or extras):
        raise RadgetError("--shard is for the images of one array task; fetch companions and extras in their own run")
    pipeline.at_least(0, shard=shard)
    opts = pipeline.Options(
        workers=workers,
        retries=retries,
        s5_workers=s5_workers,
        timeout=timeout,
        limit=limit,
        refetch_mismatched=refetch_mismatched,
    )
    result: dict[str, Any] = {"dataset": ds.dataset_id}
    if ds.not_fetched:  # said before anything is fetched, and kept in the result
        result["not_fetched"] = list(ds.not_fetched)
        for sentence in ds.not_fetched:
            log(f"{ds.dataset_id}: not fetched: {sentence}")
    fetch_images = images and ds.source in registry.IMAGE_SOURCES
    # Every set of terms is asked for before anything is fetched, so one confirmation covers only what was shown.
    pending = ([(ds.dataset_id, ds.confirm)] if fetch_images else []) + (
        pipeline.companion_terms(ds) if companions else []
    )
    confirmed = dict(pipeline.confirm_all(ds.dataset_id, pending, accept_licence))
    if fetch_images:
        confirmation = (ds.dataset_id, confirmed[ds.dataset_id]) if ds.dataset_id in confirmed else None
        result["images"] = pipeline.download_images(
            ds, paths, opts, shard=shard, release=release, log=log, confirmation=confirmation
        )
    if companions:
        result["companions"] = pipeline.download_companions(ds, paths, opts, log=log, accept_licence=accept_licence)
    if extras:
        if "tcia_pins" not in ds.extras:
            raise RadgetError(f"{ds.dataset_id} has no extras")
        if ds.layout != "legacy_nlst":  # they are written beside the legacy folders: inputs/tcia, dicom/ct_tcia
            raise RadgetError(f"{ds.dataset_id}'s TCIA extras are only written next to its legacy folders")
        from radget.sources.tcia import DATA, fetch_nlst_extras

        result["extras"] = fetch_nlst_extras(paths.images.parent, ds.release, DATA / ds.extras["tcia_pins"], log=log)
    return _saved(result, out)


def verify(
    dataset: str | Dataset,
    deep: bool = False,
    workers: int = 16,
    companions: bool = True,
    images: bool = True,
    release: str | None = None,
    root: PathLike = None,
    data_root: PathLike = None,
    manifest_root: PathLike = None,
    config: PathLike = None,
    out: PathLike = None,
    verbose: bool = True,
) -> dict[str, Any]:
    """Check a download against its manifests; reports counts (never identifiers) and link counts.

    companions=False checks only the images; images=False only the companions. Once any companion has been
    built, one whose manifest is missing fails the verification (not_built).
    """
    configure(verbose)
    ds, paths = pipeline.resolve(dataset, config=config, root=root, data_root=data_root, manifest_root=manifest_root)
    pipeline.at_least(1, workers=workers)
    result = pipeline.verify(
        ds, paths, deep=deep, workers=workers, release=release, companions=companions, images=images, log=log
    )
    return _saved(result, out)


def import_(
    dataset: str | Dataset,
    file: str | Path,
    companion: str | None = None,
    expect_sha256: str | None = None,
    accept_licence: bool = False,
    release: str | None = None,
    root: PathLike = None,
    data_root: PathLike = None,
    manifest_root: PathLike = None,
    config: PathLike = None,
    out: PathLike = None,
    verbose: bool = True,
) -> dict[str, Any]:
    """Copy a file you already have into a dataset: a manual companion's file, or a file of its download.

    A file whose size and checksum equal those of a file in the dataset's built images manifest (a Zenodo
    zip you fetched elsewhere, say) is placed as that file, so the download skips it. Any other file goes to
    the dataset's manual companion: refused if its sha256 differs from expect_sha256 or the registry's pin,
    or if a .zip is not a ZIP archive. The file is copied (never moved, unpacked or run), with a manifest or
    ledger line and a deep check, as for a download. Terms that need confirmation need accept_licence=True.
    On the command line this is `radget import`.

    Args:
        dataset: the registered dataset.
        file: the local file.
        companion: the manual companion's accession (the file then goes to it).
        expect_sha256: refuse the file unless its sha256 is this.
        accept_licence: confirm the dataset's or companion's terms (restrictive or unclear licence).
        release: the images manifest to match the file against (default: the registry's, or the latest).
        root: cohort root.
        data_root: images folder instead of the layout's.
        manifest_root: manifests folder instead of the layout's.
        config: another registry file.
        out: also save the result (JSON).
        verbose: print progress information.
    """
    configure(verbose)
    ds, paths = pipeline.resolve(dataset, config=config, root=root, data_root=data_root, manifest_root=manifest_root)
    result = imports.import_file(
        ds,
        paths,
        file,
        companion=companion,
        expect_sha256=expect_sha256,
        accept_licence=accept_licence,
        release=release,
        log=log,
    )
    return _saved(result, out)


def unpack(
    dataset: str | Dataset,
    dest: str | Path,
    file_name: str | None = None,
    release: str | None = None,
    root: PathLike = None,
    data_root: PathLike = None,
    manifest_root: PathLike = None,
    config: PathLike = None,
    out: PathLike = None,
    verbose: bool = True,
) -> dict[str, Any]:
    """Check one of a dataset's ZIP archives against its checksum, then extract it into a new, empty folder.

    The whole archive is refused, before anything is written, if a member has an absolute path, a ".."
    component, a backslash, is a symbolic link, a duplicate, encrypted, or packed with a method Python cannot
    read. The member listing, and the archive's published name, go to <dest>/UNPACKED.json (mode 600). The result
    has counts and the archive's object id, and its published name only where the source's names are public.

    Args:
        dataset: the registered dataset.
        dest: a new or empty folder outside the dataset's folders.
        file_name: which archive, by its published name or its object id, when the dataset holds several.
        release: the images manifest the archive is listed in (default: the registry's, or the latest).
        root: cohort root.
        data_root: images folder instead of the layout's.
        manifest_root: manifests folder instead of the layout's.
        config: another registry file.
        out: also save the result (JSON).
        verbose: print progress information.
    """
    configure(verbose)
    ds, paths = pipeline.resolve(dataset, config=config, root=root, data_root=data_root, manifest_root=manifest_root)
    return _saved(archives.unpack(ds, paths, dest, file_name=file_name, release=release, log=log), out)


def cite(
    datasets: str | list[str] | None = None, format: str = "text", config: PathLike = None, out: PathLike = None
) -> str:
    """Citations and licences of datasets, their companions and source archives, then radget's (text or BibTeX).

    With no datasets (or "radget"), radget's own citation and the acknowledgement of gget.
    """
    names = [datasets] if isinstance(datasets, str) else list(datasets or [])
    text = cite_text(_datasets([n for n in names if n != "radget"], config), format)
    if out:
        save(text, out)
    return text


def setup(
    source: str, check: bool = False, reach: bool = False, out: PathLike = None, verbose: bool = True
) -> dict[str, Any]:
    """Install (or with check, only report) what one source needs."""
    configure(verbose)
    return _saved(deps.setup(source, check=check, reach=reach), out)


def migrate(
    dataset: str = "nlst",
    execute: bool = False,
    deep: bool = False,
    workers: int = 16,
    root: PathLike = None,
    config: PathLike = None,
    out: PathLike = None,
    verbose: bool = True,
) -> dict[str, Any]:
    """Plan (or with execute, carry out) moving a dataset from an older layout into the standard layout.

    The older layouts: NLST's legacy folders, and the folders nlst_download used for other IDC collections.
    """
    configure(verbose)
    pipeline.at_least(1, workers=workers)
    result = run_migration(registry.get(dataset, config), root=root, execute=execute, deep=deep, workers=workers)
    return _saved(result, out)


def catalog_update(
    ref: str = "latest", execute: bool = False, config: PathLike = None, out: PathLike = None, verbose: bool = True
) -> dict[str, Any]:
    """The upstream catalog as of a commit: checked, compared with the bundled one, and written only on request.

    `radget catalog update`. Without execute nothing is written.

    Args:
        ref: a commit, tag or branch of radiology_dataset_db, or "latest" (its default branch).
        execute: replace the bundled catalog and its lock file.
        config: another registry file, whose catalog links must keep their rows.
        out: also save the result (JSON).
        verbose: print progress information.
    """
    configure(verbose)
    return _saved(curate.update(registry.load(config), ref, execute=execute, log=log), out)


def catalog_mine(
    review: str | Path,
    query: str | None = None,
    mindate: str | None = None,
    maxdate: str | None = None,
    min_citations: int = 25,
    grace_years: int = 1,
    limit: int | None = None,
    check_links: bool = True,
    workers: int = 8,
    out: PathLike = None,
    verbose: bool = True,
) -> dict[str, Any]:
    """PubMed papers that the catalog lacks, written to a new review file; nothing is added to the catalog.

    `radget catalog mine`. A person fills in the dataset's fields, sets verified, then runs catalog_promote.

    Args:
        review: the review file to write (.csv); it, and its provenance record (.json), must not exist.
        query: a PubMed query (default: the one radiology_dataset_db built the catalog with).
        mindate: earliest publication date, YYYY, YYYY/MM or YYYY/MM/DD.
        maxdate: latest publication date (default with mindate: today).
        min_citations: citations a paper older than the grace period needs (NIH iCite).
        grace_years: papers from this many years back, or newer, need none.
        limit: pilot: only the first N papers PubMed returns.
        check_links: ask each proposed dataset link whether it answers.
        workers: links checked in parallel.
        out: also save the result (JSON).
        verbose: print progress information.
    """
    configure(verbose)
    result = mine.mine(
        Path(review),
        query=query,
        mindate=mindate,
        maxdate=maxdate,
        min_citations=min_citations,
        grace_years=grace_years,
        limit=limit,
        check_links=check_links,
        workers=workers,
        log=log,
    )
    return _saved(result, out)


def catalog_promote(
    review: str | Path, execute: bool = False, out: PathLike = None, verbose: bool = True
) -> dict[str, Any]:
    """The rows of a review file that a person reviewed (verified 1 or 0), checked; added to the catalog on request.

    `radget catalog promote`. Without execute nothing is written; with it, every reviewed row must pass.

    Args:
        review: a review file written by catalog_mine (or any CSV file in the catalog's columns).
        execute: add the reviewed rows to the catalog's additions.
        out: also save the result (JSON).
        verbose: print progress information.
    """
    configure(verbose)
    return _saved(curate.promote(Path(review), execute=execute, log=log), out)


def terms_draft(
    review: str | Path, ncit: str = "latest", semantic: bool = False, out: PathLike = None, verbose: bool = True
) -> dict[str, Any]:
    """What each IDC term not yet accepted denotes, drafted from the NCI Thesaurus into a new review file.

    `radget terms draft`, for maintainers (pip install -e ".[terms]" in a clone). radget's term table does not change.

    Args:
        review: the review file to write (.tsv); it, and its provenance record (.json), must not exist.
        ncit: the NCI Thesaurus release to draft from, such as 26.11e, or "latest".
        semantic: also draft with SapBERT the terms nothing else matched (the semantic extra).
        out: also save the result (JSON).
        verbose: print progress information.
    """
    configure(verbose)
    return _saved(termdraft.draft(Path(review), ncit, semantic, log=log), out)


def terms_promote(
    review: str | Path,
    reviewer: str | None = None,
    execute: bool = False,
    out: PathLike = None,
    verbose: bool = True,
) -> dict[str, Any]:
    """The rows of a review file that a person reviewed, checked; written to radget find's term table on request.

    `radget terms promote`, for maintainers. Without execute nothing is written; with it, every row must pass, and
    the term table, its synonyms and its lock are written, in a clone of radget only.

    Args:
        review: a review file written by terms_draft (.tsv), with its provenance record (.json) beside it.
        reviewer: the name recorded as who accepted the rows (needed with execute).
        execute: write the term table, its synonyms and its lock, and record the accepted patterns.
        out: also save the result (JSON).
        verbose: print progress information.
    """
    configure(verbose)
    return _saved(termpromote.promote(Path(review), reviewer, execute, log=log), out)
