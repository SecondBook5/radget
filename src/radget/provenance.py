"""What every record of radget shares: versions, commit, UTC times and private files."""

from __future__ import annotations

import datetime as dt
import functools
import json
import os
import secrets
import subprocess
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
from typing import Any

PRIVATE_FILE = 0o600
SHARED_FILE = 0o644
PRIVATE_DIR = 0o700


def utc_now() -> str:
    """The current UTC time in ISO 8601, to the second, ending in Z."""
    return dt.datetime.now(dt.UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def utc_date() -> str:
    """Today's UTC date (YYYY-MM-DD). It names the releases of sources without release numbers."""
    return dt.datetime.now(dt.UTC).strftime("%Y-%m-%d")


def utc_stamp(iso: str) -> str:
    """A UTC time as used in file names: without colons."""
    return iso.replace(":", "")


def radget_version() -> str:
    """The version of the code that runs. An editable install can carry an older one's metadata."""
    from radget import __version__

    return __version__


def package_versions(names: tuple[str, ...]) -> dict[str, str]:
    """Installed versions of the named distributions ("not installed" when absent)."""
    versions = {}
    for name in names:
        if name == "radget":
            versions[name] = radget_version()
            continue
        try:
            versions[name] = version(name)
        except PackageNotFoundError:
            versions[name] = "not installed"
    return versions


@functools.cache
def repo_commit() -> str:
    """The git commit of the radget source tree, with -dirty when it has uncommitted changes.

    An installed radget has none. A repository that git finds from there belongs to the project
    whose environment radget is in.
    """
    source_dir = Path(__file__).resolve().parent

    def git(*args: str) -> str:
        return subprocess.run(
            ["git", "-C", str(source_dir), *args],
            capture_output=True,
            encoding="utf-8",  # git writes paths in UTF-8
            errors="replace",
            check=True,
        ).stdout.strip()

    try:
        top = Path(git("rev-parse", "--show-toplevel"))
        if (top / "src" / "radget").resolve() == source_dir:
            return git("rev-parse", "HEAD") + ("-dirty" if git("status", "--porcelain") else "")
    except (OSError, subprocess.CalledProcessError):
        pass
    return "unknown (installed package)"


def write_json(path: Path, data: Any, private: bool = False) -> None:
    """Write JSON atomically (indent 2, trailing newline); mode 600 when private."""
    write_text(path, json.dumps(data, indent=2) + "\n", private=private)


def write_text(path: Path, text: str, private: bool = False) -> None:
    """Write a text file (UTF-8) atomically; mode 600 when private."""
    write_bytes(path, text.encode(), private=private)


def write_bytes(path: Path, data: bytes, private: bool = False) -> None:
    """Write a file atomically: the whole new content, or no change.

    A private file is mode 600 from the start.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    # a name of its own, as several array tasks can write the same file at once
    temporary = path.with_name(f"{path.name}.{secrets.token_hex(8)}.tmp")
    mode = PRIVATE_FILE if private else SHARED_FILE
    descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, mode)
    try:
        with os.fdopen(descriptor, "wb") as fh:
            fh.write(data)
        os.replace(temporary, path)
    except BaseException:
        temporary.unlink(missing_ok=True)
        raise


def private_dir(path: Path) -> Path:
    """Create a folder (and parents) and make it mode 700."""
    path.mkdir(mode=PRIVATE_DIR, parents=True, exist_ok=True)
    os.chmod(path, PRIVATE_DIR)  # mkdir leaves the mode of a folder that was already there
    return path
