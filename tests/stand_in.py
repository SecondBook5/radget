"""Stand-in programs that a test puts on PATH in place of s5cmd or ascli, and file modes across systems."""

import stat
import sys
from pathlib import Path


def program(folder: Path, name: str, source: str) -> Path:
    """Write a program that runs this Python source; returns the file that a search of PATH finds.

    Windows does not run a script by its first line, so there the program is a .cmd file, as the
    ascli that `gem install` leaves there is a batch file.
    """
    if sys.platform == "win32":
        script = folder / f"{name}_stand_in.py"
        script.write_text(source, encoding="utf-8")
        found = folder / f"{name}.cmd"
        found.write_text(f'@"{sys.executable}" "{script}" %*\n')
        return found
    found = folder / name
    found.write_text(f"#!{sys.executable}\n{source}")
    found.chmod(0o755)
    return found


def has_mode(path: Path, mode: int) -> bool:
    """Whether path has exactly these permission bits.

    Windows has no such bits, only read-only; there a folder's access list keeps others out, and
    this says True.
    """
    return sys.platform == "win32" or stat.S_IMODE(path.stat().st_mode) == mode


def kept_from_others(path: Path) -> bool:
    """Whether the group and others have no permission bit on path (True on Windows, see has_mode)."""
    return sys.platform == "win32" or not path.stat().st_mode & 0o077
