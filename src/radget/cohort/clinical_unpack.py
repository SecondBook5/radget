"""Open the ZIP archives that a clinical archive holds, up to three levels deep.

NLST's clinical package is a ZIP archive that holds a ZIP archive whose tables are each zipped
again (`canc.csv.zip`). `extract.extract` opens one archive; this opens the ones inside it too.

  * The archiver's leftovers (`__MACOSX`, `.DS_Store`, `Thumbs.db`, `desktop.ini`, and the
    AppleDouble files `._<name>` that macOS adds) are not data: they are not written.
  * A member that is a ZIP archive is extracted into a folder beside it, named after it without
    `.zip`, and the archive stays. The top archive is level 1; archives are opened down to level
    `MAX_DEPTH`, and one found below that refuses the item, so a hostile archive cannot recurse
    forever.
  * A `<stem>.<ext>.zip` (`canc.csv.zip`) that holds one file becomes that one file, named
    `<stem>.<ext>`, with no listing: the archive, kept beside it, is where it came from.
  * A name that is taken (compared without regard to case: macOS and Windows take `A.csv` and
    `a.csv` as one file) refuses the item rather than replace what is there.
  * Inner names can carry identifiers, so messages call a nested archive by its place ("archive 2
    of 5 inside <label>") and never name a member, nor print a path that has one in it: a failure
    of the system (an OSError, whose text holds a path) is reported by its reason alone.
  * If anything fails, nothing of this call stays.
"""

from __future__ import annotations

import contextlib
import os
import posixpath
import secrets
import shutil
import unicodedata
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from radget.cohort import extract
from radget.errors import IntegrityError, RadgetError, long_path_hint

MAX_DEPTH = 3
ZIP = ".zip"
LEFTOVER_NAMES = (".DS_Store", "Thumbs.db", "desktop.ini")
LEFTOVER_FILES = frozenset(name.casefold() for name in LEFTOVER_NAMES)
APPLEDOUBLE = "._"  # how the name of the file of a macOS file's resource fork starts
LEFTOVERS = f"__MACOSX/, {', '.join(LEFTOVER_NAMES)} and files named {APPLEDOUBLE}<name>"


def is_leftover(name: str) -> bool:
    """Whether a member name, as the archive has it, is an archiver's leftover.

    That is a name with a `__MACOSX` part, or one whose last part is `.DS_Store`, `Thumbs.db` or
    `desktop.ini` (any case) or starts with `._` (an AppleDouble file, which macOS adds beside a
    file when it writes to a disk that cannot hold the file's extra data). A folder member ends in
    "/" and a name may start with "./": both are normalised.
    """
    parts = [part.casefold() for part in posixpath.normpath(name.rstrip("/")).split("/")]
    last = parts[-1]
    return "__macosx" in parts or last in LEFTOVER_FILES or last.startswith(APPLEDOUBLE)


@dataclass(frozen=True)
class _Item:
    """The item being opened: where the top archive goes and what its messages call it."""

    root: Path  # the top archive's destination
    record: dict[str, Any]  # what each listing says about the top archive
    label: str  # what messages call it


def unpack_nested(archive: Path, dest: Path, record: dict[str, Any], label: str) -> list[str]:
    """Extract archive into dest, then the archives it holds, down to level MAX_DEPTH.

    Args:
        archive: the top ZIP archive.
        dest: a new folder, or an empty one.
        record: what each folder's UNPACKED.json says about the top archive (private, mode 600). A
            nested archive's says the same and where it lay (`nested_in`: the path of the archive
            relative to dest).
        label: what messages call the item. It must not name a member.

    Returns:
        Every file written under dest (POSIX paths relative to it), the listings included. A
        nested archive is kept, beside the folder or the one file it became.

    Raises:
        RadgetError: dest is not empty, an archive cannot be opened (see extract.extract) or the
            system failed (the message gives its reason, never a path).
        IntegrityError: an archive is unsafe or damaged, a member named as a ZIP archive is not
            one, one lies deeper than MAX_DEPTH, or two members would land under one name.
            Nothing written by this call stays.
    """
    dest = Path(dest).expanduser()
    made = _topmost_missing(dest)  # folders that this call creates on the way to dest
    placed = False
    try:
        extract.extract(archive, dest, record, label=label, skip=is_leftover)
        placed = True
        _open_inside(_Item(root=dest, record=record, label=label), dest, depth=1, name=label)
        return sorted(path.relative_to(dest).as_posix() for path in _files_under(dest))
    except BaseException as e:
        _discard(dest, made, placed)
        if isinstance(e, OSError):  # its text and filename would name the member it hit
            raise RadgetError(
                f"{label} could not be unpacked ({e.strerror or type(e).__name__}); "
                f"nothing of it was kept{long_path_hint(e)}"
            ) from None
        raise


def _discard(dest: Path, made: Path | None, placed: bool) -> None:
    """Remove what this call wrote, as far as the system lets it, and never raise.

    extract leaves nothing of its own when it raises, so dest holds the caller's files unless it
    was placed. Then the folders this call made go, or else what is in dest (which was empty).
    """
    if made is not None:
        shutil.rmtree(made, ignore_errors=True)
    elif placed:
        with contextlib.suppress(OSError):
            for child in dest.iterdir():
                if child.is_dir() and not child.is_symlink():
                    shutil.rmtree(child, ignore_errors=True)
                else:
                    child.unlink(missing_ok=True)


def _topmost_missing(path: Path) -> Path | None:
    """The outermost of path and its parents that does not exist yet, or None when path does."""
    missing = None
    while not path.exists() and path != path.parent:
        missing = path
        path = path.parent
    return missing


def _files_under(folder: Path) -> list[Path]:
    """Every file below folder, at any depth."""
    return [Path(here) / name for here, _, names in os.walk(folder) for name in names]


def _open_inside(item: _Item, folder: Path, depth: int, name: str) -> None:
    """Extract the archives in folder, which was extracted at this depth, and those inside them."""
    zips = sorted(
        path.relative_to(item.root).as_posix()
        for path in _files_under(folder)
        if path.name.casefold().endswith(ZIP)
    )
    if zips and depth >= MAX_DEPTH:
        raise IntegrityError(
            f"{item.label} holds archives nested deeper than {MAX_DEPTH}; nothing of it was placed"
        )
    for number, relative in enumerate(zips, start=1):
        _open_one(item, relative, depth, f"archive {number} of {len(zips)} inside {name}")


def _open_one(item: _Item, relative: str, depth: int, name: str) -> None:
    """Extract one nested archive beside itself, open what it holds, and fold a lone file.

    Raises:
        IntegrityError: the member is not a ZIP archive, though its name ends in .zip: its
            content decides that, so it is the same on every run.
    """
    zipped = item.root / relative
    with open(zipped, "rb") as opened:  # a failure to open it is the system's, not the content's
        if not zipfile.is_zipfile(opened):
            raise IntegrityError(f"{name} is not a ZIP archive, though its name ends in .zip")
    target = _target(item, zipped)
    record = {**item.record, "nested_in": relative}
    where = f"the destination of {item.label}"  # a path here would name the member's folder
    extract.extract(zipped, target, record, label=name, skip=is_leftover, where=where)
    _open_inside(item, target, depth + 1, name)
    stem, dot, extension = target.name.rpartition(".")
    if stem and dot and extension:  # the name has a suffix of its own: canc.csv
        _fold_a_lone_file(target)


def _target(item: _Item, zipped: Path) -> Path:
    """The folder a nested archive is extracted into, once nothing is in its way.

    Raises:
        IntegrityError: the archive's name leaves no name to use, or the name is taken.
    """
    name = zipped.name[: -len(ZIP)]
    if not name.strip(".") or extract.unsafe(name):
        raise IntegrityError(
            f"{item.label} holds an archive that would be unpacked under a name the system "
            "cannot use"
        )
    # extract works in "<name>.unpacking" and refuses it where it is, naming it
    taken = {folded(name), folded(f"{name}.unpacking")}
    if any(folded(entry.name) in taken for entry in zipped.parent.iterdir()):
        raise IntegrityError(f"two members of {item.label} would land under one name")
    return zipped.with_name(name)


def folded(name: str) -> str:
    """A name as the systems that take two spellings for one file see it.

    macOS and Windows ignore case, and macOS the way an accent is written (one character or two).
    """
    return unicodedata.normalize("NFC", name).casefold()


def _fold_a_lone_file(folder: Path) -> None:
    """Replace folder by the one file it holds besides its listing, if it holds just one.

    The file takes the folder's name, and the listing goes with the folder.
    """
    files = [path for path in _files_under(folder) if path != folder / extract.LISTING]
    if len(files) != 1:
        return
    aside = folder.with_name(f".{secrets.token_hex(8)}.single")  # the folder's name is the file's
    os.replace(files[0], aside)
    shutil.rmtree(folder)
    os.replace(aside, folder)
