"""NCBI Gene Expression Omnibus: the series matrix and supplementary files of a GEO series.

Endpoints: GEO accession display in text form (https://www.ncbi.nlm.nih.gov/geo/query/acc.cgi with
form=text) for the series and its samples, and the GEO download site over HTTPS
(https://ftp.ncbi.nlm.nih.gov/geo/series/<GSEnnn>/<GSE>/{matrix,suppl}/, laid out as described in
ftp.ncbi.nlm.nih.gov/geo/README.txt). GEO publishes no checksums, so each file's sha256 and size are
recorded at download time and verification checks against them. For the same reason a file is fetched from
NCBI's host only, over HTTPS all the way.

cases.csv links each GEO sample (GSM) to the imaging PatientID it carries, read from the sample field
the registry names (for example the sample title, or a pattern in the supplementary file name).
"""

from __future__ import annotations

import re
import uuid
from pathlib import Path
from typing import Any

from radget import http, links, manifests, provenance
from radget.errors import ConfigError, RadgetError, SourceError
from radget.layout import companion_relpath
from radget.registry import Companion, Dataset
from radget.sources.common import FileFetcher, by_accession, safe_ext, summary, unique

ACC = "https://www.ncbi.nlm.nih.gov/geo/query/acc.cgi"
DOWNLOAD = "https://ftp.ncbi.nlm.nih.gov/geo"
HOSTS = ("ftp.ncbi.nlm.nih.gov",)  # the only ones a file is fetched from
SERIES = r"GSE[0-9]+"  # a GEO series accession
GSE = re.compile(rf"^{SERIES}$")
COLUMNS = [*manifests.COLUMNS, "accession", "file_name"]

FETCHED = True  # radget lists and downloads this source's files
LINKS = True  # its manifests carry cases.csv, the patient-to-case table behind the link tables
PUBLIC_NAMES = False  # published file names: a supplementary file can be named after a patient


def current_release() -> str:
    """GEO has no numbered releases: manifests are named by the UTC date they were built."""
    return provenance.utc_date()


def series(accession: str) -> str:
    """The accession, when it names a GEO series: the only kind of GEO record radget reads."""
    if not GSE.match(accession):
        raise ConfigError(
            f"not a GEO series accession: {accession!r} (a series is GSE followed by digits, such as GSE103584; "
            "samples (GSM), datasets (GDS) and platforms (GPL) are not fetched: name the series they belong to)"
        )
    return accession


def series_url(accession: str) -> str:
    """https://ftp.ncbi.nlm.nih.gov/geo/series/<range>/<GSE>, range = accession with its last 3 digits as nnn."""
    digits = series(accession)[3:]
    prefix = f"GSE{digits[:-3]}nnn" if len(digits) > 3 else "GSEnnn"
    return f"{DOWNLOAD}/series/{prefix}/{accession}"


def soft(accession: str, target: str = "self") -> list[tuple[str, str]]:
    """(key, value) lines of a GEO record in SOFT text (target self, or gsm for its samples)."""
    text = http.get_text(f"{ACC}?acc={series(accession)}&targ={target}&form=text&view=brief")
    out = []
    for line in text.splitlines():
        if line.startswith(("!", "^")) and " = " in line:
            k, v = line.split(" = ", 1)
            out.append((k, v.strip()))
    if not out:
        raise SourceError(f"GEO returned no record for {accession}")
    return out


def https(url: str) -> str:
    """GEO's ftp:// links, served over HTTPS."""
    return re.sub(r"^ftp://ftp\.ncbi\.nlm\.nih\.gov", "https://ftp.ncbi.nlm.nih.gov", url)


def series_files(accession: str, folders: tuple[str, ...]) -> list[tuple[str, str]]:
    """(folder, URL) of the series matrix file(s) and the series supplementary files."""
    record = soft(accession)
    files = []
    if "matrix" in folders:
        platforms = [v for k, v in record if k == "!Series_platform_id"]
        names = (
            [f"{accession}_series_matrix.txt.gz"]
            if len(platforms) == 1
            else [f"{accession}-{p}_series_matrix.txt.gz" for p in platforms]
        )
        files += [("matrix", f"{series_url(accession)}/matrix/{n}") for n in names]
    if "suppl" in folders:
        files += [("suppl", https(v)) for k, v in record if k == "!Series_supplementary_file" and v != "NONE"]
    return files


def samples(accession: str) -> list[dict[str, list[str]]]:
    """Every sample of a series as {field: [values]} (fields without the !Sample_ prefix)."""
    out: list[dict[str, list[str]]] = []
    for k, v in soft(accession, "gsm"):
        if k == "^SAMPLE":
            out.append({"geo_accession": [v]})
        elif k.startswith("!Sample_") and out:
            out[-1].setdefault(k[len("!Sample_") :], []).append(v)
    return out


def sample_cases(comp: Companion, found: list[dict[str, list[str]]]) -> list[dict[str, str]]:
    """cases.csv rows: each sample's imaging PatientID, read from the companion's link field."""
    rows = []
    for s in found:
        values = [v for f, vs in s.items() if f == comp.link_field or f.startswith(comp.link_field + "_") for v in vs]
        key = next((k for k in (links.link_key(comp, v) for v in values) if k), "")
        gsm = s["geo_accession"][0]
        rows.append({"accession": comp.accession, "patient_key": key, "case_id": gsm, "sample_ids": gsm})
    return rows


def selection(comps: list[Companion]) -> dict[str, list[str]]:
    """What each companion selects: its folders, and the field and pattern its patients are read with (cases.csv)."""
    return by_accession(comps, lambda c: (*c.folders, f"link field {c.link_field}", f"link pattern {c.link_pattern}"))


def build_manifest(
    ds: Dataset, comps: list[Companion], out: Path, *, release: str, force: bool = False
) -> dict[str, Any]:
    """The GEO manifest (series matrix and supplementary files, sizes from HEAD requests) and cases.csv."""
    rows, cases = [], []
    for comp in comps:
        for folder, url in series_files(comp.accession, comp.folders):
            oid = str(uuid.uuid5(uuid.NAMESPACE_URL, url))
            name = url.rsplit("/", 1)[-1]
            size = http.content_length(url, hosts=HOSTS)
            if not size:  # verification compares sizes, so a file of unknown size could never pass
                raise SourceError(f"GEO gave no size for {comp.accession} {folder}/{oid}; try again later")
            rows.append(
                {
                    "object_id": oid,
                    "relpath": companion_relpath(comp.accession, folder, oid),
                    "stored_name": oid + safe_ext(name),
                    "group": folder,
                    "files": 1,
                    "bytes": size,
                    "md5": "",
                    "sha256": "",
                    "url": url,
                    "version": release,
                    "licence": comp.licence,
                    "accession": comp.accession,
                    "file_name": name,
                }
            )
        cases += sample_cases(comp, samples(comp.accession))
    if not rows:
        raise RadgetError(f"GEO lists no files for {[c.accession for c in comps]}")
    info = summary(
        ds.dataset_id,
        "geo",
        [c.accession for c in comps],
        release,
        DOWNLOAD,
        samples={c.accession: sum(r["accession"] == c.accession for r in cases) for c in comps},
        selection=selection(comps),
    )
    return manifests.build(
        out, unique(rows), shards=1, summary=info, columns=COLUMNS, force=force, private_tables={"cases.csv": cases}
    )


def fetcher(release: str, opts: Any) -> FileFetcher:
    """GEO files download over HTTPS; their sha256 is recorded in the ledger."""
    return FileFetcher(release, hosts=HOSTS)


def listing(accession: str) -> list[dict[str, Any]]:
    """A GEO series: title, type, platforms, sample count and its files with sizes."""
    record = soft(accession)

    def get(key: str) -> list[str]:
        return [v for k, v in record if k == key]

    base = {
        "accession": accession,
        "title": (get("!Series_title") or [""])[0],
        "type": "; ".join(get("!Series_type")),
        "platforms": get("!Series_platform_id"),
        "samples": len(get("!Series_sample_id")),
        "pubmed": get("!Series_pubmed_id"),
    }
    return [
        {**base, "folder": f, "file": u.rsplit("/", 1)[-1], "bytes": http.content_length(u, hosts=HOSTS)}
        for f, u in series_files(accession, ("matrix", "suppl"))
    ]
