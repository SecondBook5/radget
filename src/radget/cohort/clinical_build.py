"""Build a dataset's clinical folder from its checked downloads, check it, and rebuild it.

The folder is derived: the downloads stay as they are, and the folder holds copies of the clinical
files under their published names (an archive extracted into a folder named after it), with
README.txt for people and CLINICAL.json for programs. The rules:

  * One file at a time: a file that is missing, fails its checksum, has a name that cannot be used
    or that clashes with an earlier one, or cannot be extracted is left out with the reason; the
    others are placed.
  * Names clash when macOS or Windows would take them for one: compared without regard to case or
    to how an accent is written. README.txt and CLINICAL.json take their names first.
  * A new folder is built as `clinical.building` beside it, made read-only, then swapped in; the
    old one goes only when its CLINICAL.json lists every file in it. A folder radget did not make
    is never removed, and a leftover of an interrupted build is refused, not removed.
  * Members of an archive keep the names the archive gives them. Those names are written only to
    the private CLINICAL.json and UNPACKED.json: never to README.txt, a log line or the result.
"""

from __future__ import annotations

import contextlib
import json
import os
import shutil
from pathlib import Path
from typing import TYPE_CHECKING, Any

from radget import provenance
from radget.cohort import extract
from radget.cohort.clinical_unpack import folded, unpack_nested
from radget.errors import IntegrityError, RadgetError
from radget.hashing import BLOCK, make_read_only, md5_and_sha256, remove_read_only
from radget.output import Log

if TYPE_CHECKING:
    from radget.cohort.clinical import ClinicalFile
    from radget.cohort.layout import Paths
    from radget.registry import Dataset

SCHEMA = "radget.clinical/1"
RECORD = "CLINICAL.json"
README = "README.txt"
BUILDING = ".building"  # the new folder, beside the old one, until it is swapped in
REPLACED = ".replaced"  # the old folder, while the new one is swapped in
ZIP = ".zip"
LEFTOVERS = "__MACOSX/, .DS_Store, Thumbs.db and files named ._<name>"
# Where a file left out was stopped: by its name, its download, its content as it was placed (an
# archive that extract refuses: the same again until the download changes), or by a failure as it
# was placed that may not happen again (the system's, such as a full disk, or a copy that differs
# from the download that was just checked)
NAME, DOWNLOAD, CONTENT, PLACING = "name", "download", "content", "placing"


def build(
    ds: Dataset, paths: Paths, files: list[ClinicalFile], *, force: bool, log: Log
) -> dict[str, Any]:
    """Build the clinical folder from the files, unless it is current; see clinical.build.

    Raises:
        RadgetError: the layout has no clinical folder, a leftover of an interrupted build lies
            beside it, or the folder was not made by radget. Also when the system failed (the
            folder could not be written or swapped in): then the old folder stays, and the
            message gives the system's reason alone, as the path it names may hold a member's.
    """
    try:
        return _build(ds, paths, files, force=force, log=log)
    except OSError as e:
        raise RadgetError(
            f"the clinical folder could not be made ({e.strerror or type(e).__name__}); "
            f"what was there before is kept as it was: run {again(ds)} to try again"
        ) from None


def _build(
    ds: Dataset, paths: Paths, files: list[ClinicalFile], *, force: bool, log: Log
) -> dict[str, Any]:
    folder = paths.clinical
    if not files:
        _log_none(ds, folder, log)
        return _result(ds, folder, "none", 0, [])
    if folder is None:
        raise RadgetError(
            f"{ds.dataset_id}: the {ds.layout} layout names no clinical folder; "
            "add a clinical key to the layout"
        )
    _refuse_leftovers(ds, folder)
    record = _own_record(ds, folder)
    if record is not None and not force and _is_current(record, files, folder):
        left_out = [_public(entry) for entry in record["left_out"]]
        log(
            f"{ds.dataset_id}: clinical folder {folder} is current: "
            f"{len(record['placed'])} placed, {len(left_out)} left out"
        )
        return _result(ds, folder, "current", len(record["placed"]), left_out)
    placed, left_out = _build_and_swap(ds, files, folder, log)
    log(
        f"{ds.dataset_id}: clinical folder {folder}: {len(placed)} placed, {len(left_out)} left out"
    )
    for entry in left_out:
        log(f"{ds.dataset_id}: left out {entry['name']}: {entry['reason']}")
    return _result(ds, folder, "built", len(placed), [_public(entry) for entry in left_out])


def again(ds: Dataset) -> str:
    """The command that builds the folder again: radget clinical, for a registered dataset.

    radget clinical finds only registered datasets. One that a source command defined (such as
    radget tcia <page> --files --download) is built again by that command, run again.
    """
    if ds.registry_sha256:
        return f"radget clinical {ds.dataset_id}"
    return f"the radget command that downloaded {ds.dataset_id}"


def _log_none(ds: Dataset, folder: Path | None, log: Log) -> None:
    """Say that the dataset has no clinical files, and whether a folder of radget's is there.

    Such a folder was built from files the dataset no longer has: stale, but never removed.
    """
    if folder is not None and folder.is_dir() and _read_record(folder / RECORD) is not None:
        log(
            f"{ds.dataset_id}: no clinical files, but the clinical folder {folder} is there: "
            "it is stale (it no longer matches the dataset's clinical files) and is left as it "
            "is; remove it if you do not need it"
        )
    else:
        log(f"{ds.dataset_id}: no clinical files, so no clinical folder")


def _result(
    ds: Dataset, folder: Path | None, state: str, placed: int, left_out: list[dict[str, str]]
) -> dict[str, Any]:
    return {
        "dataset": ds.dataset_id,
        "folder": str(folder) if folder is not None else None,
        "state": state,
        "placed": placed,
        "left_out": left_out,
        "passed": not left_out,
    }


def _public(entry: dict[str, Any]) -> dict[str, str]:
    """What the result says of a file left out: its published name, source and the reason."""
    return {key: str(entry.get(key, "")) for key in ("name", "source", "reason")}


def _beside(folder: Path, suffix: str) -> Path:
    return folder.with_name(folder.name + suffix)


# ----------------------------------------------------------------------
# Whose folder it is, and whether it is current
# ----------------------------------------------------------------------


def _refuse_leftovers(ds: Dataset, folder: Path) -> None:
    """Refuse to start while a folder of an interrupted build lies beside the clinical folder.

    Raises:
        RadgetError: one does. It may be another radget's build, still running, or hold the only
            copy of the old folder, so it stays.
    """
    unless_running = "if no other radget is running on this dataset"
    building = _beside(folder, BUILDING)
    if os.path.lexists(building):
        raise RadgetError(
            f"{building} is left over from an interrupted build of the clinical folder: "
            f"{unless_running}, remove it, then run {again(ds)}"
        )
    replaced = _beside(folder, REPLACED)
    if os.path.lexists(replaced):
        raise RadgetError(
            f"{replaced} holds the clinical folder as it was before an interrupted build, and "
            f"is its only copy when {folder.name}/ is missing: {unless_running}, move it back "
            f"to {folder.name}/ or remove it, then run {again(ds)}"
        )


def _own_record(ds: Dataset, folder: Path) -> dict[str, Any] | None:
    """The CLINICAL.json of the folder, or None when there is no folder yet.

    Raises:
        RadgetError: the folder was not made by radget: it is not a plain folder, its
            CLINICAL.json is missing or not radget's, or it holds a file that CLINICAL.json does
            not list.
    """
    if not os.path.lexists(folder):
        return None
    record = None
    if folder.is_dir() and not folder.is_symlink():
        record = _read_record(folder / RECORD)
    if record is None or not _entries(folder) <= {RECORD, *record["files"]}:
        raise RadgetError(
            f"{folder} was not made by radget (it has no {RECORD} of radget's that lists "
            f"every file in it): radget never removes it; move it away, then run {again(ds)}"
        )
    return record


def _read_record(path: Path) -> dict[str, Any] | None:
    """A CLINICAL.json of this schema, or None when the file is not one."""
    if path.is_symlink() or not path.is_file():
        return None
    try:
        record = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(record, dict) or record.get("schema") != SCHEMA:
        return None
    files, placed, left_out = record.get("files"), record.get("placed"), record.get("left_out")
    if not (isinstance(files, list) and all(isinstance(name, str) for name in files)):
        return None
    for entries in (placed, left_out):
        if not (isinstance(entries, list) and all(isinstance(e, dict) for e in entries)):
            return None
    return record


def _entries(folder: Path) -> set[str]:
    """Everything under folder that is not a folder (links to folders too), as POSIX paths."""
    found = set()
    for here, folders, names in os.walk(folder):
        linked = [name for name in folders if os.path.islink(os.path.join(here, name))]
        for name in [*names, *linked]:
            found.add(Path(here, name).relative_to(folder).as_posix())
    return found


def _is_current(record: dict[str, Any], files: list[ClinicalFile], folder: Path) -> bool:
    """Whether the folder holds what a build would make now, and nothing has gone from it.

    A file refused for its name or its download must be left out for the same reason. Every other
    file must be the one recorded (same name, object and checksums), placed or refused for its
    content; so an archive that is refused is not tried again until its download changes or the
    build is forced. A file left out by a failure that may not happen again (PLACING) makes the
    folder not current, so that it is tried again.
    """
    if any(entry.get("stage") == PLACING for entry in record["left_out"]):
        return False
    expected_out, expected = [], []
    for file, reason, _ in _sorted_out(files):
        if reason:
            expected_out.append((file.name, reason))
        else:
            expected.append((file.name, file.object_id, file.sha256, file.md5))
    failed = [entry for entry in record["left_out"] if entry.get("stage") == CONTENT]
    recorded_out = [
        (str(entry.get("name")), str(entry.get("reason")))
        for entry in record["left_out"]
        if entry.get("stage") != CONTENT
    ]
    recorded = [_identity(entry) for entry in [*record["placed"], *failed]]
    entries = {RECORD, *record["files"]}
    return (
        sorted(recorded_out) == sorted(expected_out)
        and sorted(recorded) == sorted(expected)
        and _entries(folder) == entries
    )


def _identity(entry: dict[str, Any]) -> tuple[str, str, str, str]:
    """What makes a file the same file: its name, object and checksums."""
    name, object_id = str(entry.get("name")), str(entry.get("object_id"))
    return name, object_id, str(entry.get("sha256")), str(entry.get("md5"))


# ----------------------------------------------------------------------
# Building
# ----------------------------------------------------------------------


def _build_and_swap(
    ds: Dataset, files: list[ClinicalFile], folder: Path, log: Log
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Place the files in a new folder beside the old one, then swap it in.

    If anything stops the build, the new folder is removed and the old one stays as it was.
    """
    building = _beside(folder, BUILDING)
    building.mkdir(parents=True)
    try:
        placed, left_out = _place_all(ds, files, building)
        _write_records(ds, building, placed, left_out)
        _make_all_read_only(building)
        _swap(building, folder, log)
    except BaseException:
        with contextlib.suppress(OSError):  # else it stays, and the next build refuses it
            if building.exists():
                remove_read_only(building)
        raise
    return placed, left_out


def _place_all(
    ds: Dataset, files: list[ClinicalFile], building: Path
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Place each file that can be, in order, and say why each of the others was left out.

    CLINICAL.json alone records, for a file left out, at which stage and which download it was.
    """
    placed, left_out = [], []
    for file, reason, stage in _sorted_out(files):
        if not reason:
            reason, stage = _place(ds, file, building)
        if reason:
            left_out.append(
                {
                    "name": file.name,
                    "source": file.source,
                    "reason": reason,
                    "stage": stage,
                    "object_id": file.object_id,
                    "sha256": file.sha256,
                    "md5": file.md5,
                }
            )
        else:
            placed.append(_placed_entry(file))
    return placed, left_out


def _sorted_out(files: list[ClinicalFile]) -> list[tuple[ClinicalFile, str, str]]:
    """Each file, why it is left out before it is placed ("" when it is not) and at which stage.

    Names are checked first, in order (so the second of two clashing names is the one refused),
    then downloads. Nothing is read from disk, so a check of the folder can do the same.
    """
    taken = {folded(README): README, folded(RECORD): RECORD}
    out = []
    for file in files:
        refused = _name_refused(file.name, taken)
        if refused:
            out.append((file, refused, NAME))
        else:
            out.append((file, file.problem, DOWNLOAD if file.problem else ""))
    return out


def _top_name(name: str) -> str:
    """The name a file takes at the top of the folder: an archive's, without .zip."""
    return name[: -len(ZIP)] if _is_archive(name) else name


def _is_archive(name: str) -> bool:
    return name.casefold().endswith(ZIP)


def _name_refused(name: str, taken: dict[str, str]) -> str:
    """Why a file's name cannot be placed ("" when it can). A name that can is taken."""
    top = _top_name(name)
    if "/" in name or not top.strip(".") or extract.unsafe(name) or extract.unsafe(top):
        return "its name cannot be used here as the name of a file or folder"
    earlier = taken.get(folded(top))
    if earlier is not None:
        return f"clashes with {earlier}"
    taken[folded(top)] = name
    return ""


def _place(ds: Dataset, file: ClinicalFile, building: Path) -> tuple[str, str]:
    """Copy or extract one file into the new folder.

    Returns:
        Why it could not be ("" when it was), and the stage: CONTENT when its content decided it
        (an IntegrityError), else PLACING. What it wrote is removed when it fails. A reason never
        holds a member's name or a path.
    """
    target = building / _top_name(file.name)
    there = os.path.lexists(target)  # never, as names are checked first; but never removed then
    try:
        if _is_archive(file.name):
            unpack_nested(file.path, target, _archive_record(ds, file), label=file.name)
        else:
            _copy_checked(ds, file, target)
        return "", ""
    except RadgetError as e:  # IntegrityError too: its message names no member
        reason = _without_paths(str(e), building, file)
        stage = CONTENT if isinstance(e, IntegrityError) else PLACING
    except OSError as e:  # its text and filename can name a member or a path
        reason, stage = f"could not be placed ({e.strerror or type(e).__name__})", PLACING
    except Exception as e:  # zlib.error and the like, escaping a damaged archive
        reason, stage = f"could not be read ({type(e).__name__})", PLACING
    if not there:
        _remove(target)
    return reason, stage


def _without_paths(message: str, building: Path, file: ClinicalFile) -> str:
    """A message with the new folder's path and the download's path put as relative names."""
    for path, name in (
        (file.path, file.origin),
        (building.resolve(), building.name),
        (building, building.name),
    ):
        message = message.replace(str(path), name)
    return message


def _remove(target: Path) -> None:
    """Remove what one file left in the new folder, if anything. Its name is its own."""
    if target.is_dir() and not target.is_symlink():
        remove_read_only(target)
    elif os.path.lexists(target):
        target.unlink()


def _copy_checked(ds: Dataset, file: ClinicalFile, target: Path) -> None:
    """Copy a file (never a link, never over another) and check the copy against its checksum.

    Raises:
        IntegrityError: there is no checksum to check the copy against.
        RadgetError: the copy does not match. The download matched as it was listed, so it
            changed while it was copied, or the copy was not written as read: a next build tries
            again.
    """
    with open(file.path, "rb") as source, open(target, "xb") as copy:
        shutil.copyfileobj(source, copy, BLOCK)
    md5, sha256 = md5_and_sha256(target)
    if file.sha256:
        matches = sha256 == file.sha256
    elif file.md5:
        matches = md5 == file.md5
    else:
        raise IntegrityError(f"{file.name} has no checksum to check its copy against")
    if not matches:
        then = (
            f"run radget verify {ds.dataset_id} --deep, then {again(ds)}"
            if ds.registry_sha256
            else f"run {again(ds)} again"
        )
        raise RadgetError(
            f"the copy of {file.name} does not match its checksum: the download changed while "
            f"it was copied; {then}"
        )


def _archive_record(ds: Dataset, file: ClinicalFile) -> dict[str, Any]:
    """What each UNPACKED.json of an archive says about it: where it came from."""
    return {
        "dataset": ds.dataset_id,
        "source": file.source,
        "accession": file.accession,
        "object_id": file.object_id,
        "file_name": file.name,
        "origin": file.origin,
        "sha256": file.sha256,
        "md5": file.md5,
    }


def _placed_entry(file: ClinicalFile) -> dict[str, Any]:
    return {
        "name": file.name,
        "kind": "archive" if _is_archive(file.name) else "file",
        "source": file.source,
        "accession": file.accession,
        "object_id": file.object_id,
        "origin": file.origin,
        "licence": file.licence,
        "bytes": file.bytes,
        "sha256": file.sha256,
        "md5": file.md5,
    }


# ----------------------------------------------------------------------
# The records, and the swap
# ----------------------------------------------------------------------


def _write_records(
    ds: Dataset, building: Path, placed: list[dict[str, Any]], left_out: list[dict[str, Any]]
) -> None:
    """Write README.txt, then CLINICAL.json listing every file in the folder (private)."""
    built = provenance.utc_now()
    version = provenance.radget_version()
    provenance.write_text(building / README, _readme(ds, built, version, placed, left_out))
    record = {
        "schema": SCHEMA,
        "dataset": ds.dataset_id,
        "built_utc": built,
        "radget_version": version,
        "radget_commit": provenance.repo_commit(),
        "placed": placed,
        "left_out": left_out,
        "files": sorted(_entries(building)),
    }
    provenance.write_json(building / RECORD, record, private=True)


def _readme(
    ds: Dataset,
    built: str,
    version: str,
    placed: list[dict[str, Any]],
    left_out: list[dict[str, Any]],
) -> str:
    """README.txt: what the folder is, and one line per file placed or left out.

    It names published files and where their downloads lie, never a member of an archive.
    """
    lines = [
        f"Clinical files of {ds.dataset_id}",
        "",
        f"Made by radget {version} on {built} from the dataset's checked downloads, which stay",
        "as they are. Every file here is a copy and read-only; an archive is extracted into the",
        "folder named after it. CLINICAL.json says the same for programs. To make it again:",
        f"{again(ds)} --force"
        if ds.registry_sha256
        else f"run {again(ds)} again: it remakes the folder once it is out of date.",
        "",
        f"Placed ({len(placed)}):",
    ]
    for entry in placed:
        checksum = f"sha256 {entry['sha256']}" if entry["sha256"] else f"md5 {entry['md5']}"
        into = (
            f" (extracted into {_top_name(entry['name'])}/)" if entry["kind"] == "archive" else ""
        )
        lines.append(f"  {entry['name']}{into}")
        lines.append(f"    from {entry['origin']} ({entry['source']})")
        lines.append(f"    licence {entry['licence']}, {checksum}")
    lines += ["", f"Left out ({len(left_out)}):"]
    lines += [f"  {entry['name']}: {entry['reason']}" for entry in left_out]
    lines += ["", f"Archivers' leftovers ({LEFTOVERS}) in archives were not written: not data."]
    return "\n".join(lines) + "\n"


def _make_all_read_only(folder: Path) -> None:
    """Take write permission from every file and folder under folder, and from folder."""
    for here, _, _ in os.walk(folder, topdown=False):
        make_read_only(Path(here))


def _swap(building: Path, folder: Path, log: Log) -> None:
    """Put the new folder in the old one's place, then remove the old one.

    The old one is set aside first and put back if the new one cannot take its place. If it
    cannot be removed afterwards, it stays beside as a leftover that the next build refuses.
    """
    replaced = _beside(folder, REPLACED)
    old = folder.exists()
    if old:
        os.rename(folder, replaced)
    try:
        os.rename(building, folder)
    except BaseException:
        if old:
            os.rename(replaced, folder)
        raise
    if old:
        try:
            remove_read_only(replaced)
        except OSError as e:
            log(
                f"the old clinical folder could not be removed ({e.strerror or type(e).__name__}): "
                f"remove {replaced}"
            )
