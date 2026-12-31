"""Extract a ZIP archive into a new, empty folder, safely, and record what came out.

Downloads stay as delivered: this runs only on request (`radget unpack`). The rules:
  * Every member is checked before anything is written. An absolute path, "..", a backslash, a
    symbolic link, a duplicate name (once "./" and "//" are normalised, and on Windows and macOS
    whatever the case), a name that is both a file and a folder, encryption or an unreadable
    compression method refuses the whole archive. So does a lack of space.
  * Members go into <dest>.unpacking. It is renamed to <dest> only when every member has been read
    back with its CRC checked, and removed if one fails. Nothing is made executable or run.
  * Inner names can carry identifiers, so messages only count members. Their names go only to
    <dest>/UNPACKED.json, mode 600.
  * A caller may leave members out (`skip`). They are checked like the rest, so an unsafe one still
    refuses the archive, but they are neither written nor listed.
"""

from __future__ import annotations

import importlib.util
import os
import posixpath
import re
import shutil
import stat
import sys
import zipfile
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from radget import provenance
from radget.errors import IntegrityError, RadgetError, long_path_hint
from radget.hashing import BLOCK

SCHEMA = "radget.unpack/1"
LISTING = "UNPACKED.json"
DRIVE = re.compile(r"^[A-Za-z]:")
# What Windows cannot store as written: a part of a name with one of these characters (a ":" writes
# into a stream of another file) or a last dot or space (dropped), or a device such as NUL or COM1.
WINDOWS_UNSTORABLE = re.compile(r'[<>:"|?*\x00-\x1f]|[. ]$')
WINDOWS_DEVICE = re.compile(r"(CON|PRN|AUX|NUL|CONIN\$|CONOUT\$|(COM|LPT)[0-9¹²³]) *(\..*)?", re.I)
ENCRYPTED = 0x1  # general purpose bit 0: the member is encrypted


# ----------------------------------------------------------------------
# Safety checks
# ----------------------------------------------------------------------


def methods() -> set[int]:
    """The compression methods this Python can read. All but "stored" need a module."""
    found = {zipfile.ZIP_STORED}
    candidates = [
        (zipfile.ZIP_DEFLATED, "zlib"),
        (zipfile.ZIP_BZIP2, "bz2"),
        (zipfile.ZIP_LZMA, "lzma"),
    ]
    if hasattr(zipfile, "ZIP_ZSTANDARD"):  # Python 3.14
        candidates.append((zipfile.ZIP_ZSTANDARD, "compression.zstd"))
    for method, module in candidates:
        try:
            if importlib.util.find_spec(module) is not None:
                found.add(method)
        except ImportError:  # the parent package is missing
            continue
    return found


def unsafe(name: str) -> str:
    """Why a member name could write outside the destination folder, or "" when it cannot."""
    if not name or "\x00" in name:
        return "an empty name"
    if name.startswith("/") or DRIVE.match(name):
        return "an absolute path"
    if "\\" in name:
        return "a backslash in its name"
    if ".." in name.split("/"):
        return "a '..' component"
    if sys.platform == "win32" and _windows_cannot_store(name):
        return "a name Windows cannot store"
    return ""


def _windows_cannot_store(name: str) -> bool:
    return any(
        WINDOWS_UNSTORABLE.search(part) or WINDOWS_DEVICE.fullmatch(part)
        for part in name.split("/")
        if part not in ("", ".")
    )


def _name_to_check(info: zipfile.ZipInfo) -> str:
    """A member's name as the archive has it.

    On Windows, zipfile turns a backslash into "/" as it reads, so there the original is checked.
    """
    if os.sep == "\\" and "\\" in info.orig_filename:
        return info.orig_filename
    return info.filename


def count_members(archive: Path, name: str) -> int:
    """The number of members of a ZIP archive, read without extracting it.

    Raises:
        RadgetError: the file is not a readable ZIP archive. name is what the message calls it.
    """
    try:
        if zipfile.is_zipfile(archive):
            with zipfile.ZipFile(archive) as opened:
                return len(opened.infolist())
    except (zipfile.BadZipFile, zipfile.LargeZipFile, OSError, ValueError):
        pass
    raise RadgetError(
        f"{name} is not a ZIP archive (a share may have served a web page instead of the file): "
        "download it again and compare its size with the one the share shows"
    )


def checked_members(zf: zipfile.ZipFile) -> list[zipfile.ZipInfo]:
    """The archive's members, once they all pass the safety checks.

    Raises:
        IntegrityError: a member is unsafe or cannot be read. The reasons are counted and no member
            is named.
    """
    members = zf.infolist()
    problems = _count_problems(members)
    if problems:
        counts = "; ".join(f"{count} with {why}" for why, count in sorted(problems.items()))
        raise IntegrityError(
            f"the archive is refused, nothing was extracted: {len(members)} members, {counts}"
        )
    return members


def _count_problems(members: list[zipfile.ZipInfo]) -> dict[str, int]:
    """Count the members that each reason to refuse the archive applies to."""
    readable = methods()
    problems: dict[str, int] = {}
    seen: set[str] = set()
    files: set[str] = set()
    folders: set[str] = set()
    for info in members:
        key = _key(info)
        # a folder spelled in two ways is one folder there, and no clash
        name = key if info.is_dir() else _as_the_system_sees(key)
        why = _why_refused(info, key=name, seen=seen, readable=readable)
        seen.add(name)
        key = _as_the_system_sees(key)
        (folders if info.is_dir() else files).add(key)
        parts = key.split("/")
        folders.update("/".join(parts[:k]) for k in range(1, len(parts)))
        if why:
            problems[why] = problems.get(why, 0) + 1
    clash = len(files & folders)
    if clash:
        problems["a name that is both a file and a folder"] = clash
    return problems


def _as_the_system_sees(key: str) -> str:
    """A member's normalised name as this system tells files apart.

    Windows and macOS take names that differ by case only as one file.
    """
    return key.casefold() if sys.platform in ("win32", "darwin") else key


def _why_refused(info: zipfile.ZipInfo, *, key: str, seen: set[str], readable: set[int]) -> str:
    """The first reason one member refuses the archive, or "" when it has none.

    key is the member's normalised name and seen those of the members before it.
    """
    why = unsafe(_name_to_check(info))
    if not why and stat.S_ISLNK(info.external_attr >> 16):
        why = "a symbolic link"
    if not why and info.flag_bits & ENCRYPTED:
        why = "encryption"
    if not why and info.compress_type not in readable:
        why = f"a compression method Python cannot read ({info.compress_type})"
    if not why and key in seen:
        why = "a duplicate name"
    if not why and _as_the_system_sees(key) == _as_the_system_sees(LISTING):
        why = f"the name {LISTING}, which radget writes"
    return why


# ----------------------------------------------------------------------
# Extraction
# ----------------------------------------------------------------------


@dataclass(frozen=True)
class _Extraction:
    """One archive being extracted: its checked members and where they go."""

    members: list[zipfile.ZipInfo]  # all of the archive's, as checked
    written: list[zipfile.ZipInfo]  # those of them that are written: all but the ones left out
    work: Path  # where the members are written
    dest: Path  # what work is renamed to once every member is written
    name: str  # what messages call the archive
    where: str  # what the message about missing space calls the folder dest lies in

    @property
    def size(self) -> int:
        """The bytes of the members that are written, unpacked."""
        return sum(info.file_size for info in self.written)


def extract(
    archive: Path,
    dest: Path,
    record: dict[str, Any],
    label: str = "",
    skip: Callable[[str], bool] | None = None,
    where: str = "",
) -> dict[str, Any]:
    """Extract archive into dest (new, or an empty folder) and write the listing.

    Args:
        archive: the ZIP file.
        dest: the destination folder.
        record: what UNPACKED.json says about the archive (dataset, object id, published
            file_name, checksum, ...). The file is private.
        label: what messages call the archive (default: the file's own name).
        skip: says for a member's name, as the archive has it, whether to leave it out. A member
            left out is still checked, so an unsafe one still refuses the archive, but it is
            neither written nor listed, and nor is a folder that holds only members left out.
        where: what the message about missing space calls the folder that dest lies in (default:
            its path). A caller that extracts an archive found inside another passes a name
            without a member's in it.

    Returns:
        The counts of what was written (members, files, folders, bytes), how many members were
        left out (skipped, 0 without skip) and the paths of dest and the listing.

    Raises:
        RadgetError: dest is not empty, the file is not a ZIP archive or could not be read, the
            space is short, or writing failed.
        IntegrityError: a member is unsafe or does not read back (its CRC, a damaged archive).
    """
    name = label or archive.name
    dest = Path(dest).expanduser()
    work = _work_folder(archive, dest=dest, name=name)
    with _open_archive(archive, name) as opened:
        members = checked_members(opened)
        extraction = _Extraction(
            members=members,
            written=_written(members, skip),
            work=work,
            dest=dest,
            name=name,
            where=where or str(dest.parent),
        )
        work.mkdir(parents=True)
        try:
            _write_members(opened, extraction)
        except BaseException:
            # only this call's incomplete output, never the user's files
            shutil.rmtree(work, ignore_errors=True)
            raise
    return _list_and_place(extraction, record)


def _written(
    members: list[zipfile.ZipInfo], skip: Callable[[str], bool] | None
) -> list[zipfile.ZipInfo]:
    """The members to write: all but those skip accepts and the folders that would stay empty.

    A folder member is dropped when something is under it in the archive but nothing that is
    written. A folder that is empty in the archive stays.
    """
    if skip is None:
        return list(members)
    kept = [info for info in members if not skip(info.filename)]
    occupied = _parents(members)  # folders with a member under them, whether it is kept or not
    leaves = [info for info in kept if not info.is_dir() or _key(info) not in occupied]
    filled = _parents(leaves)  # folders with something written under them
    return [
        info
        for info in kept
        if not (info.is_dir() and _key(info) in occupied and _key(info) not in filled)
    ]


def _key(info: zipfile.ZipInfo) -> str:
    """A member's normalised name, the one the checks compare."""
    return posixpath.normpath(info.filename.rstrip("/")) if info.filename else ""


def _parents(members: Iterable[zipfile.ZipInfo]) -> set[str]:
    """The folders (normalised names) that at least one of the members is under."""
    folders: set[str] = set()
    for info in members:
        parts = _key(info).split("/")
        folders.update("/".join(parts[:k]) for k in range(1, len(parts)))
    return folders


def _work_folder(archive: Path, *, dest: Path, name: str) -> Path:
    """Check dest and the archive, and return the folder to write the members into."""
    if dest.exists() and (not dest.is_dir() or any(dest.iterdir())):
        raise RadgetError(
            f"{dest} exists and is not an empty folder: unpack into a new, empty folder"
        )
    if not zipfile.is_zipfile(archive):
        raise RadgetError(f"{name} is not a ZIP archive; radget unpacks ZIP archives only")
    work = dest.with_name(dest.name + ".unpacking")
    if work.exists():
        raise RadgetError(f"{work} is left over from an earlier attempt; remove it, then rerun")
    return work


def _open_archive(archive: Path, name: str) -> zipfile.ZipFile:
    """Open the archive and read its member list.

    Raises:
        IntegrityError: the member list is damaged.
        RadgetError: the system could not read the file (a failing disk, a share gone stale). The
            archive may be sound, so this is not called damaged; the message gives the system's
            reason, never the path, which a member's name may be in.
    """
    try:
        return zipfile.ZipFile(archive)
    except OSError as e:
        raise RadgetError(
            f"{name} could not be read ({e.strerror or type(e).__name__}); nothing was "
            f"extracted{long_path_hint(e)}"
        ) from None
    except (zipfile.BadZipFile, zipfile.LargeZipFile, ValueError):
        raise IntegrityError(
            f"{name} is damaged: its member list cannot be read; nothing was extracted"
        ) from None


def _write_members(opened: zipfile.ZipFile, extraction: _Extraction) -> None:
    """Write every member into the work folder, once their bytes are known to fit.

    An error says how many members were reached, never which, as names can carry identifiers.
    """
    members, name = extraction.written, extraction.name
    number = 0
    try:
        need, free = extraction.size, shutil.disk_usage(extraction.work).free
        if need > free:
            raise RadgetError(
                f"the archive holds {need} bytes, but only {free} are free under {extraction.where}"
            )
        root = extraction.work.resolve()
        for info in members:
            number += 1
            _write_member(opened, info, root)
    except (
        zipfile.BadZipFile,
        zipfile.LargeZipFile,
        RuntimeError,
        NotImplementedError,
        EOFError,
        ValueError,
    ):
        raise IntegrityError(
            f"{name} is damaged: member {number} of {len(members)} does not read back; "
            "nothing was kept"
        ) from None
    except OSError as e:  # str(e) and e.filename would name the member
        raise RadgetError(
            f"writing member {number} of {len(members)} of {name} failed "
            f"({e.strerror or type(e).__name__}); nothing was kept{long_path_hint(e)}"
        ) from None


def _write_member(opened: zipfile.ZipFile, info: zipfile.ZipInfo, root: Path) -> None:
    """Write one member, a file or a folder, under root."""
    target = (root / info.filename).resolve()
    if not target.is_relative_to(root):  # cannot happen after checked_members; kept as a last guard
        raise IntegrityError("a member would land outside the destination folder")
    if info.is_dir():
        target.mkdir(parents=True, exist_ok=True)
        return
    target.parent.mkdir(parents=True, exist_ok=True)
    # the CRC is checked as the member is read
    with opened.open(info) as source, open(target, "xb") as written:
        shutil.copyfileobj(source, written, BLOCK)


def _list_and_place(extraction: _Extraction, record: dict[str, Any]) -> dict[str, Any]:
    """Write the listing into the work folder, rename it to dest and return the counts."""
    work, dest, written = extraction.work, extraction.dest, extraction.written
    files = [info for info in written if not info.is_dir()]
    counts = {
        "members": len(written),
        "files": len(files),
        "folders": len(written) - len(files),
        "bytes": extraction.size,
        "skipped": len(extraction.members) - len(written),
    }
    listing = {
        "schema": SCHEMA,
        **record,
        "unpacked_utc": provenance.utc_now(),
        "radget_version": provenance.radget_version(),
        **counts,
        "listing": [
            {"name": info.filename, "bytes": info.file_size, "crc32": f"{info.CRC:08x}"}
            for info in files
        ],
    }
    provenance.write_json(work / LISTING, listing, private=True)
    if dest.exists():
        dest.rmdir()  # it is empty, as checked before anything was written
    os.rename(work, dest)
    return {**counts, "dest": str(dest), "listing": str(dest / LISTING)}
