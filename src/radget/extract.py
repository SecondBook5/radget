"""Extract a ZIP archive into a new, empty folder, safely, and record what came out.

Downloads stay as delivered; extraction is a separate step, only on request (`radget unpack`). Before
anything is written, every member is checked: an absolute path, a ".." component, a backslash, a symbolic
link, a duplicate name (after normalising "./" and "//"), a name that is both a file and a folder, an
encrypted member or a compression method Python cannot read refuses the whole archive (no partial "zip
slip"), and the archive must fit in the free space. Members are extracted into <dest>.unpacking and the
folder is renamed to <dest> only when every member has been read back with its CRC checked; on any failure
that folder is removed. Nothing is made executable and nothing extracted is run. Inner names can carry
identifiers, so no message names a member (they count them), and the member listing (names, sizes, CRCs)
goes only to <dest>/UNPACKED.json, mode 600.
"""

from __future__ import annotations

import importlib.util
import os
import posixpath
import re
import shutil
import stat
import zipfile
from pathlib import Path
from typing import Any

from radget import provenance
from radget.errors import IntegrityError, RadgetError
from radget.hashing import BLOCK

SCHEMA = "radget.unpack/1"
LISTING = "UNPACKED.json"
DRIVE = re.compile(r"^[A-Za-z]:")
ENCRYPTED = 0x1  # general purpose bit 0: the member is encrypted


def methods() -> set[int]:
    """The compression methods this Python can read (stored always; the others need their module)."""
    found = {zipfile.ZIP_STORED}
    candidates = [(zipfile.ZIP_DEFLATED, "zlib"), (zipfile.ZIP_BZIP2, "bz2"), (zipfile.ZIP_LZMA, "lzma")]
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
    return ""


def count_members(archive: Path, name: str) -> int:
    """The number of members of a ZIP archive, read from its central directory (nothing is extracted).

    Raises:
        RadgetError: the file is not a readable ZIP archive (name is how the message calls it).
    """
    try:
        if zipfile.is_zipfile(archive):
            with zipfile.ZipFile(archive) as zf:
                return len(zf.infolist())
    except (zipfile.BadZipFile, zipfile.LargeZipFile, OSError, ValueError):
        pass
    raise RadgetError(
        f"{name} is not a ZIP archive (a share may have served a web page instead of the file): download it "
        "again and compare its size with the one the share shows"
    )


def checked_members(zf: zipfile.ZipFile) -> list[zipfile.ZipInfo]:
    """The archive's members after the safety checks.

    Raises:
        IntegrityError: a member is unsafe or cannot be read (the reasons are counted; member names are not
            shown).
    """
    infos = zf.infolist()
    readable = methods()
    problems: dict[str, int] = {}
    seen: set[str] = set()
    files: set[str] = set()
    folders: set[str] = set()
    for info in infos:
        key = posixpath.normpath(info.filename.rstrip("/")) if info.filename else ""
        why = unsafe(info.filename)
        if not why and stat.S_ISLNK(info.external_attr >> 16):
            why = "a symbolic link"
        if not why and info.flag_bits & ENCRYPTED:
            why = "encryption"
        if not why and info.compress_type not in readable:
            why = f"a compression method Python cannot read ({info.compress_type})"
        if not why and key in seen:
            why = "a duplicate name"
        if not why and key == LISTING:
            why = f"the name {LISTING}, which radget writes"
        seen.add(key)
        (folders if info.is_dir() else files).add(key)
        parts = key.split("/")
        folders.update("/".join(parts[:k]) for k in range(1, len(parts)))
        if why:
            problems[why] = problems.get(why, 0) + 1
    clash = len(files & folders)
    if clash:
        problems["a name that is both a file and a folder"] = clash
    if problems:
        counts = "; ".join(f"{n} with {why}" for why, n in sorted(problems.items()))
        raise IntegrityError(f"the archive is refused, nothing was extracted: {len(infos)} members, {counts}")
    return infos


def extract(archive: Path, dest: Path, record: dict[str, Any], label: str = "") -> dict[str, Any]:
    """Extract archive into dest (new, or an empty folder); returns counts and writes the listing.

    Args:
        archive: the ZIP file.
        dest: the destination folder.
        record: what to say about the archive in UNPACKED.json, which is private (dataset, object id, published
            file_name, checksum, ...).
        label: what messages call the archive (default: the file's own name).

    Raises:
        RadgetError: dest is not empty, the file is not a ZIP archive, the space is short, or writing failed.
        IntegrityError: an unsafe member, or a member that does not read back (its CRC, a damaged archive).
    """
    name = label or archive.name
    dest = Path(dest).expanduser()
    if dest.exists() and (not dest.is_dir() or any(dest.iterdir())):
        raise RadgetError(f"{dest} exists and is not an empty folder: unpack into a new, empty folder")
    if not zipfile.is_zipfile(archive):
        raise RadgetError(f"{name} is not a ZIP archive; radget unpacks ZIP archives only")
    work = dest.with_name(dest.name + ".unpacking")
    if work.exists():
        raise RadgetError(f"{work} is left over from an earlier attempt; remove it, then rerun")
    try:
        zf = zipfile.ZipFile(archive)
    except (zipfile.BadZipFile, zipfile.LargeZipFile, OSError, ValueError):
        raise IntegrityError(f"{name} is damaged: its member list cannot be read; nothing was extracted") from None
    with zf:
        infos = checked_members(zf)
        need = sum(i.file_size for i in infos)
        work.mkdir(parents=True)
        k = 0
        try:
            free = shutil.disk_usage(work).free
            if need > free:
                raise RadgetError(f"the archive holds {need} bytes, but only {free} are free under {dest.parent}")
            root = work.resolve()
            for info in infos:
                k += 1  # which member a failure is reported at (by number: names can carry identifiers)
                target = (root / info.filename).resolve()
                if not target.is_relative_to(root):  # cannot happen after checked_members; kept as a last guard
                    raise IntegrityError("a member would land outside the destination folder")
                if info.is_dir():
                    target.mkdir(parents=True, exist_ok=True)
                    continue
                target.parent.mkdir(parents=True, exist_ok=True)
                with zf.open(info) as src, open(target, "xb") as out:  # CRC checked as the member is read
                    shutil.copyfileobj(src, out, BLOCK)
        except (RadgetError, KeyboardInterrupt, SystemExit):
            shutil.rmtree(work, ignore_errors=True)  # our own incomplete output, never the user's files
            raise
        except (zipfile.BadZipFile, zipfile.LargeZipFile, RuntimeError, NotImplementedError, EOFError, ValueError):
            shutil.rmtree(work, ignore_errors=True)
            raise IntegrityError(
                f"{name} is damaged: member {k} of {len(infos)} does not read back; nothing was kept"
            ) from None
        except OSError as e:  # the message and e.filename would name the member
            shutil.rmtree(work, ignore_errors=True)
            raise RadgetError(
                f"writing member {k} of {len(infos)} of {name} failed ({e.strerror or type(e).__name__}); "
                "nothing was kept"
            ) from None
        except BaseException:
            shutil.rmtree(work, ignore_errors=True)
            raise
    files = [i for i in infos if not i.is_dir()]
    counts = {"members": len(infos), "files": len(files), "folders": len(infos) - len(files), "bytes": need}
    listing = {
        "schema": SCHEMA,
        **record,
        "unpacked_utc": provenance.utc_now(),
        "radget_version": provenance.radget_version(),
        **counts,
        "listing": [{"name": i.filename, "bytes": i.file_size, "crc32": f"{i.CRC:08x}"} for i in files],
    }
    provenance.write_json(work / LISTING, listing, private=True)
    if dest.exists():
        dest.rmdir()  # empty, checked above
    os.rename(work, dest)
    return {**counts, "dest": str(dest), "listing": str(dest / LISTING)}
