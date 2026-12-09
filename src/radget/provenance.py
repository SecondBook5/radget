"""Provenance shared by every record radget writes: versions, commit, UTC times, private files."""

from __future__ import annotations

import datetime as dt
import json
import os
import secrets
import subprocess
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
from typing import Any

PRIVATE_FILE = 0o600
PRIVATE_DIR = 0o700


def utc_now() -> str:
    """The current UTC time as ISO 8601 with a Z suffix, to the second."""
    return dt.datetime.now(dt.UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def utc_date() -> str:
    """The UTC date (YYYY-MM-DD): the release name of manifests from sources without numbered releases."""
    return dt.datetime.now(dt.UTC).strftime("%Y-%m-%d")


def utc_stamp(iso: str) -> str:
    """A UTC ISO time in the form used in file names (colons removed)."""
    return iso.replace(":", "")


def radget_version() -> str:
    """The installed radget version, or the source tree's when it is not installed."""
    try:
        return version("radget")
    except PackageNotFoundError:
        from radget import __version__

        return __version__


def package_versions(names: tuple[str, ...]) -> dict[str, str]:
    """Installed versions of the named distributions ("not installed" when absent)."""
    out = {}
    for name in names:
        try:
            out[name] = version(name)
        except PackageNotFoundError:
            out[name] = "not installed"
    return out


def repo_commit() -> str:
    """The git commit of the radget source tree, with -dirty when it has uncommitted changes.

    An installed radget has none: the repository git finds then is that of the project its environment is in.
    """
    src = Path(__file__).resolve().parent

    def git(*args: str) -> str:
        return subprocess.run(["git", "-C", str(src), *args], capture_output=True, text=True, check=True).stdout.strip()

    try:
        if (Path(git("rev-parse", "--show-toplevel")) / "src" / "radget").resolve() == src:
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
    """Write a file atomically, exactly as given; mode 600, from the start, when private."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.{secrets.token_hex(8)}.tmp")  # unique: array tasks race
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, PRIVATE_FILE if private else 0o644)
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
        os.replace(tmp, path)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise


def private_dir(path: Path) -> Path:
    """Create a folder (and parents) and make it mode 700."""
    path.mkdir(mode=PRIVATE_DIR, parents=True, exist_ok=True)
    os.chmod(path, PRIVATE_DIR)  # a folder that was there
    return path
