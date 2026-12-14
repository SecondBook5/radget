"""The molecular sources of the Python API: GEO, GDC and PDC, the files that accompany imaging.

Each function lists what its source holds, or with download=True fetches it. All three can also
be imported from radget and radget.api.sources. The arguments and return values they share are
described in radget.api.
"""

from __future__ import annotations

import re
from typing import Any

from radget.api import adhoc
from radget.cohort import dataset_manifests
from radget.errors import RadgetError
from radget.output import PathLike, configure, table
from radget.registry import Companion


def _fetch_companion(
    source: str,
    accession: str,
    *,
    dataset_id: str | None,
    root: PathLike,
    named: adhoc.NamesAsked | None = None,
    **companion_settings: Any,
) -> dict[str, Any]:
    """Fetch from GEO, GDC or PDC, as the only companion of an ad-hoc dataset."""
    companion = Companion(
        source=source,
        accession=accession,
        title=f"{source}:{accession}",
        licence="as stated by the provider",
        citation="see the source",
        **companion_settings,
    )
    ds = adhoc.define(
        source, accession, dataset_id=dataset_id, groups=(), download=(), companions=(companion,)
    )
    selection = dataset_manifests.source_module(source).selection([companion])
    return adhoc.fetch_companions(ds, root=root, selection=selection, named=named)


def _check_link_pattern(link_pattern: str) -> None:
    """Refuse a pattern that is not a regular expression with one group."""
    if not link_pattern:
        return
    try:
        groups = re.compile(link_pattern).groups
    except re.error as e:
        raise RadgetError(f"--link-pattern is not a regular expression: {e}") from None
    if groups != 1:
        raise RadgetError(
            f"--link-pattern needs exactly one ( ) group, the imaging PatientID: it has {groups}"
        )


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
    """A GEO series: title, samples, files and sizes.

    With download, its matrix and supplementary files are fetched.

    download, dataset_id, root, json, out, verbose and the return value are described in
    radget.api.

    Args:
        accession: GEO series accession, such as GSE103584.
        link_field: the sample field that holds the imaging PatientID.
        link_pattern: regex with one group that extracts the PatientID from that field.

    Raises:
        RadgetError: the request cannot be carried out.
    """
    configure(verbose)
    _check_link_pattern(link_pattern)
    from radget.sources import geo as geo_source

    if not download:
        return table(geo_source.listing(accession), json, out)
    return _fetch_companion(
        "geo",
        accession,
        dataset_id=dataset_id,
        root=root,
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
    """Open-access files of a GDC project, by data type.

    download, dataset_id, root, json, out, verbose and the return value are described in
    radget.api.

    Args:
        project_id: GDC project id, such as TCGA-LUAD.
        data_types: GDC data types, comma-separated or a list. download needs them.

    Raises:
        RadgetError: the request cannot be carried out.
    """
    configure(verbose)
    types = adhoc.split_items(data_types)
    if download and not types:
        raise RadgetError(
            "name the GDC data types to fetch, for example "
            "--data-types 'Gene Expression Quantification'"
        )
    from radget.sources import gdc as gdc_source

    if not download:
        return table(gdc_source.listing(project_id), json, out)
    return _fetch_companion(
        "gdc",
        project_id,
        dataset_id=dataset_id,
        root=root,
        named=adhoc.NamesAsked(column="data_type", what="data types", asked=types),
        data_types=types,
    )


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

    download, dataset_id, root, json, out, verbose and the return value are described in
    radget.api.

    Args:
        study_id: PDC study id, such as PDC000153.
        data_categories: categories, comma-separated or a list (default: Protein Assembly, the
            processed reports).

    Raises:
        RadgetError: the request cannot be carried out.
    """
    configure(verbose)
    asked = adhoc.split_items(data_categories)
    from radget.sources import pdc as pdc_source

    if not download:
        return table(pdc_source.listing(study_id), json, out)
    return _fetch_companion(
        "pdc",
        study_id,
        dataset_id=dataset_id,
        root=root,
        named=adhoc.NamesAsked(column="data_category", what="data categories", asked=asked),
        data_categories=asked or ("Protein Assembly",),
    )
