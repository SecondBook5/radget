"""A dataset's clinical files: which of its downloaded files they are, and whether each is placed.

radget keeps downloads under object ids, archives still packed. Here the dataset's manifests are
read to find the files that hold clinical tables, so that the clinical folder can offer them under
their published names. A file is clinical by the rule of its source:

- `tcia_files`: TCIA types the file as clinical data.
- `gdc`: a project's table (a `.txt` of the clinical supplement). The per-patient XML files carry
  a case barcode in their names, so they are left out.
- NLST: the one file that its extras pin as clinical.
- Any companion: the registry names them (`clinical = [...]`), and its names replace the rule.

Whatever the rule, a file from a source whose names can carry identifiers is taken only if its
name holds no case barcode.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from radget.cohort import clinical_build, manifests
from radget.cohort.dataset_manifests import companion_manifests, source_module
from radget.cohort.layout import Paths
from radget.errors import ConfigError, RadgetError
from radget.fetching.verification import Expect, check, expect, ledger_checksums
from radget.output import Log
from radget.registry import Companion, Dataset, clinical_matches

# The download types of a TCIA page that mean clinical data, as snake_case groups of tcia_files:
# clinical_data, clinical_data_other, analysis_results_clinical_data, ... but not nonclinical_data.
CLINICAL_DATA = re.compile(r"(^|_)clinical_data(_|$)")
# A TCGA or TARGET case barcode, such as TCGA-05-4244: a patient identifier.
BARCODE = re.compile(r"[A-Za-z0-9]+-[A-Za-z0-9]{2}-[A-Za-z0-9]{4}")
# The source name of NLST's pinned file: the extras are not a companion.
EXTRAS = "nlst_extras"
GDC_GROUP = "clinical_supplement"
# The clinical folder's records (see clinical_build)
SCHEMA = clinical_build.SCHEMA
RECORD = clinical_build.RECORD
README = clinical_build.README


@dataclass(frozen=True)
class ClinicalFile:
    """One clinical file of a dataset: its published name, where it lies and how it checks out."""

    source: str  # the companion's source, or EXTRAS
    accession: str
    name: str  # the published name, as written into the clinical folder
    path: Path  # the downloaded file
    origin: str  # where it lies, relative to the dataset's folders (POSIX, no identifiers)
    object_id: str  # "" for NLST's extras
    licence: str
    bytes: int
    sha256: str  # "" when the source gives only md5
    md5: str
    problem: str  # "" when placed and matching its checksum, else why not, and what to run


# ----------------------------------------------------------------------
# The rule
# ----------------------------------------------------------------------


def is_clinical(source: str, companion: Companion | None, row: dict[str, str]) -> bool:
    """Whether a manifest row's file is a clinical file.

    A companion that names its clinical files decides by those names. Otherwise the rule of the
    source decides, and a source that has none has no clinical files. In every case a source whose
    file names can carry identifiers gives no file whose name holds a case barcode.

    Args:
        source: the source of the manifest the row is from.
        companion: the dataset's companion that the row belongs to, or None when not found.
        row: the manifest row (its group and file name are read).

    Returns:
        Whether the file is clinical.
    """
    name = _published_name(row)
    if companion is not None and companion.clinical is not None:
        chosen = any(clinical_matches(name, entry) for entry in companion.clinical)
    else:
        chosen = _by_source_rule(source, row, name)
    return chosen and bool(source_module(source).PUBLIC_NAMES or not BARCODE.search(name))


def _published_name(row: dict[str, str]) -> str:
    return row.get("file_name") or row.get("stored_name", "")


def _by_source_rule(source: str, row: dict[str, str], name: str) -> bool:
    """The rule of a source that has one: TCIA's type, or the GDC's project tables."""
    if source == "tcia_files":
        return bool(CLINICAL_DATA.search(row.get("group", "")))
    if source == "gdc":
        return row.get("group") == GDC_GROUP and name.lower().endswith(".txt")
    return False


# ----------------------------------------------------------------------
# What a download holds
# ----------------------------------------------------------------------


def listed(ds: Dataset, paths: Paths) -> list[ClinicalFile]:
    """The dataset's clinical files, each checked against its checksum, in a fixed order.

    A file that is not placed or does not match is listed too, with its problem. Nothing is
    changed on disk.

    Args:
        ds: the dataset.
        paths: its folders.

    Returns:
        The files, sorted by source, accession and name.

    Raises:
        IntegrityError: a shard of a manifest differs from its summary.json.
        ConfigError: the dataset's extras pin a clinical file that its table of pins does not list.
    """
    companions = _companions_by_key(ds)
    found = []
    for source, mdir in companion_manifests(ds, paths):
        summary = manifests.read_summary(mdir)
        recorded = ledger_checksums(mdir)
        for row in manifests.rows(mdir, summary):
            accession = row.get("accession") or row["relpath"].split("/", 1)[0]
            if is_clinical(source, companions.get((source, accession)), row):
                found.append(_downloaded(ds, paths, source, accession, row, recorded))
    found += _nlst_extras(ds, paths)
    return sorted(found, key=lambda file: (file.source, file.accession, file.name))


def _companions_by_key(ds: Dataset) -> dict[tuple[str, str], Companion]:
    """The dataset's companions by (source, accession), the first where two share them."""
    keyed: dict[tuple[str, str], Companion] = {}
    for companion in ds.companions:
        keyed.setdefault((companion.source, companion.accession), companion)
    return keyed


def _downloaded(
    ds: Dataset,
    paths: Paths,
    source: str,
    accession: str,
    row: dict[str, str],
    recorded: dict[str, str],
) -> ClinicalFile:
    """One clinical file of a companion manifest, checked."""
    area = paths.companion_root(source)
    exp = expect(row, idc=False, recorded=recorded)
    status, note = check(area / row["relpath"], exp, deep=True)
    stored = area / row["relpath"] / row["stored_name"]
    return ClinicalFile(
        source=source,
        accession=accession,
        name=_published_name(row),
        path=stored,
        origin=stored.relative_to(area.parent.parent).as_posix(),  # companions/<source>/...
        object_id=row["object_id"],
        licence=row.get("licence", ""),
        bytes=int(row["bytes"]),
        sha256=exp.sha256,
        md5=row.get("md5", ""),
        problem=_problem(ds, source, status, note),
    )


def _problem(ds: Dataset, source: str, status: str, note: str) -> str:
    """What is wrong with a downloaded file, and what to run about it ("" when nothing is)."""
    if status == "ok":
        return ""
    fetched = source_module(source).FETCHED
    if status == "missing":
        if fetched:
            return f"not downloaded yet: radget download {ds.dataset_id} --companions"
        return f"not imported yet: radget import {ds.dataset_id} <file>"
    if fetched:
        return (
            f"does not match its checksum ({note}): radget verify {ds.dataset_id} --deep, "
            f"then radget download {ds.dataset_id} --companions --refetch-mismatched"
        )
    return (
        f"does not match its checksum ({note}): "
        f"radget import {ds.dataset_id} <file> with your copy of it"
    )


# ----------------------------------------------------------------------
# NLST's clinical package
# ----------------------------------------------------------------------


def _nlst_extras(ds: Dataset, paths: Paths) -> list[ClinicalFile]:
    """NLST's pinned clinical file, where `radget download nlst --extras` puts it, or none.

    Only the legacy layout has it: the extras are written beside its older folders.
    """
    name = ds.extras.get("clinical")
    if not name or ds.layout != "legacy_nlst":
        return []
    pin = _pin(ds, name)
    folder = paths.images.parent / "tcia" / "files"
    exp = Expect(files=1, bytes=int(pin["bytes"]), stored_name=name, sha256=pin["sha256"])
    status, note = check(folder, exp, deep=True)
    return [
        ClinicalFile(
            source=EXTRAS,
            accession=ds.accession,
            name=name,
            path=folder / name,
            origin=f"tcia/files/{name}",
            object_id="",
            licence=ds.licence,
            bytes=exp.bytes,
            sha256=exp.sha256,
            md5="",
            problem=_extras_problem(ds, status, note),
        )
    ]


def _pin(ds: Dataset, name: str) -> dict[str, str]:
    """The row of the table of pinned NLST files that pins the named file.

    Raises:
        ConfigError: the extras name no table of pins, or the table does not pin the file.
    """
    from radget.sources import tcia_nlst

    table = ds.extras.get("tcia_pins")
    pins = tcia_nlst.read_pins(tcia_nlst.DATA / table) if table else []
    pin = next((row for row in pins if row["name"] == name), None)
    if pin is None:
        raise ConfigError(
            f"{ds.dataset_id}'s clinical file is not in its table of pinned files: "
            "reinstall radget, or correct the registry's extras"
        )
    return pin


def _extras_problem(ds: Dataset, status: str, note: str) -> str:
    """What is wrong with NLST's pinned file, and what to run about it ("" when nothing is)."""
    again = f"radget download {ds.dataset_id} --extras"
    if status == "ok":
        return ""
    if status == "missing":
        return f"not downloaded yet: {again}"
    return f"does not match its checksum ({note}): {again}"


# ----------------------------------------------------------------------
# The folder
# ----------------------------------------------------------------------


def build(ds: Dataset, paths: Paths, *, force: bool = False, log: Log = print) -> dict[str, Any]:
    """Build the dataset's clinical folder from its checked downloads, unless it is current.

    Each clinical file that matches its checksum is copied (an archive extracted) under its
    published name; the others are left out, with the reason. The folder is current when it holds
    what a build would make now and nothing else; then nothing is written. So a file left out for
    its content (an archive that is refused) is tried again only when its download changes, or
    with force; one left out for its name or its download, once that changes; and one left out by
    a failure that may not happen again (the system's, or a copy that differed) by the next build.
    A new folder replaces the old one only when the old one's CLINICAL.json lists every file in
    it. See clinical_build.

    Args:
        ds: the dataset.
        paths: its folders.
        force: rebuild the folder even when it is current.
        log: where the summary and a line per file left out go.

    Returns:
        The dataset, the folder, its state ("built", "current", or "none" when the dataset has
        no clinical file), how many files were placed, those left out (name, source, reason) and
        whether none was ("passed").

    Raises:
        RadgetError: the folder was not made by radget, a leftover of an interrupted build lies
            beside it, the layout has no clinical folder, or the system failed as the folder was
            written or swapped in (the old folder stays). Also as listed raises.
        OSError: a manifest could not be read.
    """
    return clinical_build.build(ds, paths, listed(ds, paths), force=force, log=log)


def after_download(ds: Dataset, paths: Paths, log: Log = print) -> dict[str, Any]:
    """Build the clinical folder at the end of a download, whatever happens.

    A download's own result and exit status never depend on this step, so a failure of it is
    logged in one line and returned, not raised. The message is radget's own, or what the system
    says of a failure of its own, or for a failure that radget did not expect only its type: never
    a path or a name, which may identify a patient.

    Args:
        ds: the dataset.
        paths: its folders.
        log: where the summary, a line per file left out, or the failure goes.

    Returns:
        What build returns, or {"error": the message} when the folder could not be made.
    """
    next_step = ""
    try:
        return build(ds, paths, log=log)
    except RadgetError as e:
        message = str(e)  # says what to do next
    except OSError as e:
        message = e.strerror or type(e).__name__
        next_step = f": run {clinical_build.again(ds)} to try again"
    except Exception as e:  # a bug must not undo a download that is complete
        message = f"unexpected {type(e).__name__}"
        next_step = ": this is a bug in radget, please report it"
    log(f"{ds.dataset_id}: clinical folder not built: {message}{next_step}")
    return {"error": message}
