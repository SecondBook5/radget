"""One TCIA series on disk: the name of its folder, and the ZIP its files arrive in."""

from __future__ import annotations

import os
import shutil
import uuid
import zipfile
from pathlib import Path

from radget.fetching.placement import TransferFailed


def object_id(series_uid: str) -> str:
    """The id and folder name of a series: uuid5(NAMESPACE_OID, SeriesInstanceUID)."""
    return str(uuid.uuid5(uuid.NAMESPACE_OID, series_uid))


def extract_series(zpath: Path, part: Path, want_n: int, want_b: int) -> tuple[int, int]:
    """Unpack the DICOM files of a series ZIP into part, checking count and bytes twice.

    Args:
        zpath: the series ZIP, which lies in part.
        part: the folder the files go into, all at one level.
        want_n: the number of files TCIA states.
        want_b: the bytes TCIA states.

    Returns:
        The number of files and bytes on disk.

    Raises:
        TransferFailed: the ZIP, or what unpacking it left, differs from what TCIA states. Two
            members of one name, in two folders of the ZIP, leave one file.
    """
    with zipfile.ZipFile(zpath) as archive:
        members = [
            member
            for member in archive.infolist()
            if not member.is_dir() and member.filename.lower().endswith(".dcm")
        ]
        total = sum(member.file_size for member in members)
        if len(members) != want_n or total != want_b:
            raise TransferFailed(
                f"zip has {len(members)} files / {total} B, TCIA says {want_n} / {want_b}"
            )
        _unpack_flat(archive, members, part)
    sizes = [file.stat().st_size for file in part.iterdir() if file != zpath]
    if len(sizes) != want_n or sum(sizes) != want_b:  # another attempt would unpack the same ZIP
        raise TransferFailed(
            f"unpacking left {len(sizes)} files / {sum(sizes)} B on disk, "
            f"TCIA says {want_n} / {want_b} "
            "(members of the same name?)",
            retry=False,
        )
    return len(sizes), sum(sizes)


def _unpack_flat(archive: zipfile.ZipFile, members: list[zipfile.ZipInfo], folder: Path) -> None:
    """Write each member into the folder under its base name. A hidden name is refused."""
    for member in members:
        name = os.path.basename(member.filename)
        if not name or name.startswith("."):
            raise TransferFailed(
                f"unexpected zip member name in series ZIP ({len(name)} characters)"
            )
        with archive.open(member) as source, open(folder / name, "wb") as target:
            shutil.copyfileobj(source, target, 1 << 20)
