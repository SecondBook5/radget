"""NCBI Gene Expression Omnibus: the series matrix and supplementary files of a GEO series.

- Records come from https://www.ncbi.nlm.nih.gov/geo/query/acc.cgi with form=text. Files
  come from https://ftp.ncbi.nlm.nih.gov/geo/series/<GSEnnn>/<GSE>/{matrix,suppl}/, a
  layout that geo/README.txt describes there.
- GEO publishes no checksums. So sha256 and size are recorded at download, and
  verification checks against them. For the same reason files come from NCBI's host only,
  over HTTPS all the way.
- cases.csv links each sample (GSM) to the imaging PatientID it carries. The registry
  names the sample field to read it from, such as the title.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from radget import provenance
from radget.cohort import links, manifests
from radget.cohort.layout import companion_relpath
from radget.errors import ConfigError, RadgetError, SourceError
from radget.fetching import http
from radget.registry import Companion, Dataset
from radget.sources.common import (
    FileFetcher,
    by_accession,
    case_row,
    manifest_row,
    safe_ext,
    summary,
    unique,
    url_object_id,
)

ACC = "https://www.ncbi.nlm.nih.gov/geo/query/acc.cgi"
DOWNLOAD = "https://ftp.ncbi.nlm.nih.gov/geo"
HOSTS = ("ftp.ncbi.nlm.nih.gov",)  # the only ones a file is fetched from
SERIES = r"GSE[0-9]+"  # a GEO series accession
GSE = re.compile(rf"^{SERIES}$")
COLUMNS = [*manifests.COLUMNS, "accession", "file_name"]

FETCHED = True  # radget lists and downloads this source's files
LINKS = True  # its manifests carry cases.csv, the patient-to-case table behind the link tables
PUBLIC_NAMES = False  # published file names: a supplementary file can be named after a patient


# ----------------------------------------------------------------------
# GEO records and files
# ----------------------------------------------------------------------


def current_release() -> str:
    """Today's UTC date, which names a manifest: GEO has no numbered releases."""
    return provenance.utc_date()


def series(accession: str) -> str:
    """The accession, after checking that it names a GEO series.

    A series is the only kind of GEO record radget reads.

    Raises:
        ConfigError: it is not a series accession.
    """
    if not GSE.match(accession):
        raise ConfigError(
            f"not a GEO series accession: {accession!r} (a series is GSE followed by digits, "
            "such as GSE103584; samples (GSM), datasets (GDS) and platforms (GPL) are not fetched: "
            "name the series they belong to)"
        )
    return accession


def series_url(accession: str) -> str:
    """The series' download folder. GSE103584, for one, lies under series/GSE103nnn/."""
    digits = series(accession)[3:]
    prefix = f"GSE{digits[:-3]}nnn" if len(digits) > 3 else "GSEnnn"
    return f"{DOWNLOAD}/series/{prefix}/{accession}"


def soft(accession: str, target: str = "self") -> list[tuple[str, str]]:
    """The lines of a GEO record in SOFT text, as (key, value) pairs.

    Args:
        accession: the series.
        target: "self" for the record of the series, "gsm" for those of its samples.

    Raises:
        ConfigError: it is not a series accession.
        SourceError: GEO returned no record.
    """
    text = http.get_text(f"{ACC}?acc={series(accession)}&targ={target}&form=text&view=brief")
    lines = []
    for line in text.splitlines():
        if line.startswith(("!", "^")) and " = " in line:
            key, value = line.split(" = ", 1)
            lines.append((key, value.strip()))
    if not lines:
        raise SourceError(f"GEO returned no record for {accession}")
    return lines


def https(url: str) -> str:
    """The HTTPS address of a file that GEO names by an ftp:// link."""
    return re.sub(r"^ftp://ftp\.ncbi\.nlm\.nih\.gov", "https://ftp.ncbi.nlm.nih.gov", url)


def series_files(accession: str, folders: tuple[str, ...]) -> list[tuple[str, str]]:
    """(folder, URL) of the files of a series in the folders asked for."""
    record = soft(accession)
    files = []
    if "matrix" in folders:
        platforms = [v for k, v in record if k == "!Series_platform_id"]
        if len(platforms) == 1:
            names = [f"{accession}_series_matrix.txt.gz"]
        else:
            names = [f"{accession}-{platform}_series_matrix.txt.gz" for platform in platforms]
        files += [("matrix", f"{series_url(accession)}/matrix/{name}") for name in names]
    if "suppl" in folders:
        files += [
            ("suppl", https(v))
            for k, v in record
            if k == "!Series_supplementary_file" and v != "NONE"
        ]
    return files


def samples(accession: str) -> list[dict[str, list[str]]]:
    """Every sample of a series as {field: [values]}, fields without the !Sample_ prefix."""
    found: list[dict[str, list[str]]] = []
    for key, value in soft(accession, "gsm"):
        if key == "^SAMPLE":
            found.append({"geo_accession": [value]})
        elif key.startswith("!Sample_") and found:
            found[-1].setdefault(key.removeprefix("!Sample_"), []).append(value)
    return found


# ----------------------------------------------------------------------
# Manifest, fetcher and listing
# ----------------------------------------------------------------------


def sample_cases(comp: Companion, found: list[dict[str, list[str]]]) -> list[dict[str, str]]:
    """The rows of cases.csv: one per sample, with the imaging PatientID it carries.

    The PatientID is read from the sample field the companion names. It is "" when none is
    found.
    """
    rows = []
    for sample in found:
        values = [
            value
            for field, field_values in sample.items()
            if field == comp.link_field or field.startswith(comp.link_field + "_")
            for value in field_values
        ]
        keys = (links.link_key(comp, value) for value in values)
        patient_key = next((key for key in keys if key), "")
        sample_id = sample["geo_accession"][0]
        rows.append(case_row(comp.accession, patient_key, sample_id, [sample_id]))
    return rows


def selection(comps: list[Companion]) -> dict[str, list[str]]:
    """What each companion selects: its folders, and how it reads the patients."""
    return by_accession(
        comps,
        lambda comp: (
            *comp.folders,
            f"link field {comp.link_field}",
            f"link pattern {comp.link_pattern}",
        ),
    )


def build_manifest(
    ds: Dataset, comps: list[Companion], out: Path, *, release: str, force: bool = False
) -> dict[str, Any]:
    """Write the manifest of GEO companions, with their series matrix and supplementary files.

    cases.csv is written beside it. See radget.sources for the arguments.

    Raises:
        RadgetError: GEO lists no files for the series.
        SourceError: GEO returned no record, or no size for a file.
    """
    rows, cases = [], []
    for companion in comps:
        for folder, url in series_files(companion.accession, companion.folders):
            rows.append(_file_row(companion, folder=folder, url=url, release=release))
        cases += sample_cases(companion, samples(companion.accession))
    accessions = [companion.accession for companion in comps]
    if not rows:
        raise RadgetError(f"GEO lists no files for {accessions}")
    sample_counts = {
        accession: sum(case["accession"] == accession for case in cases) for accession in accessions
    }
    info = summary(
        ds_id=ds.dataset_id,
        source="geo",
        accessions=accessions,
        release=release,
        api=DOWNLOAD,
        samples=sample_counts,
        selection=selection(comps),
    )
    return manifests.build(
        out,
        unique(rows),
        shards=1,
        summary=info,
        columns=COLUMNS,
        force=force,
        private_tables={"cases.csv": cases},
    )


def _file_row(companion: Companion, *, folder: str, url: str, release: str) -> dict[str, Any]:
    """The manifest row of one file of a series, with the size GEO's server gives."""
    file_id = url_object_id(url)
    name = url.rsplit("/", 1)[-1]
    size = http.content_length(url, hosts=HOSTS)
    if not size:  # verification compares sizes, so a file of unknown size could never pass
        raise SourceError(
            f"GEO gave no size for {companion.accession} {folder}/{file_id}; try again later"
        )
    return manifest_row(
        object_id=file_id,
        relpath=companion_relpath(companion.accession, folder, file_id),
        stored_name=file_id + safe_ext(name),
        group=folder,
        size=size,
        url=url,
        version=release,
        licence=companion.licence,
        accession=companion.accession,
        file_name=name,
    )


def fetcher(release: str, opts: Any) -> FileFetcher:
    """The downloader of GEO files. The ledger records their sha256."""
    return FileFetcher(release, hosts=HOSTS)


def listing(accession: str) -> list[dict[str, Any]]:
    """A GEO series: title, type, platforms, sample count and each file with its size."""
    record = soft(accession)

    def values_of(key: str) -> list[str]:
        return [v for k, v in record if k == key]

    series_fields = {
        "accession": accession,
        "title": (values_of("!Series_title") or [""])[0],
        "type": "; ".join(values_of("!Series_type")),
        "platforms": values_of("!Series_platform_id"),
        "samples": len(values_of("!Series_sample_id")),
        "pubmed": values_of("!Series_pubmed_id"),
    }
    return [
        {
            **series_fields,
            "folder": folder,
            "file": url.rsplit("/", 1)[-1],
            "bytes": http.content_length(url, hosts=HOSTS),
        }
        for folder, url in series_files(accession, ("matrix", "suppl"))
    ]
