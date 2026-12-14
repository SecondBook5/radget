"""IBM Aspera packages, listed and fetched with ascli, IBM's command-line tool.

Only IBM's programs speak Aspera. radget runs the ascli that the user installed
(https://github.com/IBM/aspera-cli). It never installs it, because ascli brings IBM's transfer
program, ascp, which is under IBM's licence. Four facts shape the code:
  * ascli acts on an argument that starts with @ (@file: reads a file, @ruby: runs code). A
    package's publisher chooses its file names, and any user of a machine can read a program's
    arguments. So the files to fetch go to ascli's standard input, as JSON, which it takes as is.
  * ascp writes the name of every file to the system log, unless it has a log folder of its own.
  * An error message of ascli can name files, so radget repeats only known words from it.
  * ascli lists TCIA's files as symbolic links, so whatever is not a folder is a file.
"""

from __future__ import annotations

import base64
import errno
import json
import re
import shutil
import subprocess
import sys
import threading
import urllib.parse
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from radget.errors import ConfigError, SourceError, Stopped

INSTALL = "https://ibm.github.io/aspera-cli/installation/"
# ascli says this when ascp, IBM's transfer program, is not installed
NO_ASCP = re.compile("No Aspera transfer module|ascp not found")
# ascp writes this for a file it could not transfer, even when others went through
FILE_ERROR = "FILEERROR"
# the only words of ascli's that radget repeats in an error
KNOWN = re.compile(
    "unable to connect|cannot connect|connection (?:refused|reset|timed out)|timed out|timeout|"
    "getaddrinfo|name resolution|certificate verify failed|network is unreachable|not authorized|"
    "unauthorized|forbidden|expired|not found|too many requests|"
    "session (?:initiation|establishment) failed|failed to authenticate|"
    "no space left|disk full|permission denied|read-only file system",
    re.IGNORECASE,
)
# what cmd.exe, which runs a batch file, would act on if a folder's name in an argument held it
CMD_ACTS_ON = re.compile(r"[&|<>^%]")
# why a program that did not start may start a moment later
PASSING = (errno.EAGAIN, errno.ENOMEM, errno.EMFILE, errno.ENFILE)
# a package link may hold nothing that a command shell would act on
PACKAGE_LINK = re.compile(r"https://[A-Za-z0-9.-]+/[A-Za-z0-9/_.-]*")
CONTEXT = re.compile(r"[A-Za-z0-9+/=_-]+")  # context, the one parameter that counts, is base64
# seconds: ascli asks for a package's folders one by one, which is slow
LISTING_TIMEOUT = 3600
# transfers at once: TCIA's server refuses some connections when there are many
SESSIONS = threading.BoundedSemaphore(2)


class FileFailed(SourceError):
    """The transfer worked, but one or more files did not. ascp does not say which."""


@dataclass(frozen=True)
class PackageFile:
    """One file of a package."""

    path: str
    bytes: int


def tool() -> str:
    """Where the user's ascli is.

    Raises:
        ConfigError: it is not on the PATH.
    """
    found = shutil.which("ascli")
    if found is None:
        raise ConfigError(
            "IBM Aspera packages need IBM's ascli, which is not on the PATH: "
            f"install it from {INSTALL} (radget does not, because it comes under IBM's licence)"
        )
    return found


def _check_folder(folder: Path) -> None:
    """Refuse a folder whose name the command line of a batch file cannot carry.

    On Windows `gem install` leaves ascli as ascli.bat. cmd.exe runs it, and would read part of such
    a name as a command of its own.

    Raises:
        ConfigError: ascli is a batch file and the folder's name holds one of those characters.
    """
    batch_file = sys.platform == "win32" and Path(tool()).suffix.lower() in (".bat", ".cmd")
    if batch_file and CMD_ACTS_ON.search(str(folder)):
        raise ConfigError(
            "ascli is a batch file here, which cannot be given a folder with & | < > ^ or % "
            "in its name: use a data root without them (--root or RADGET_ROOT)"
        )


def _context(link: str) -> tuple[str, str]:
    """Split a public link into its address and its context parameter.

    Raises:
        SourceError: it is not a link to a public package.
    """
    parts = urllib.parse.urlsplit(link)
    found = re.search(r"(?:^|&)context=([^&]*)", parts.query)
    context = urllib.parse.unquote(found[1]) if found else ""
    base = f"{parts.scheme}://{parts.netloc}{parts.path}"
    if not PACKAGE_LINK.fullmatch(base) or not CONTEXT.fullmatch(context):
        raise SourceError("not a link to a public Aspera package")
    return base, context


def package_id(link: str) -> str:
    """The id of the package a public link leads to."""
    try:
        _, context = _context(link)
        return str(json.loads(base64.b64decode(context + "=="))["package_id"])
    except (ValueError, KeyError, TypeError) as e:
        raise SourceError("not a link to a public Aspera package") from e


def _run(action: str, link: str, *args: str, said: str = "", timeout: float | None = None) -> str:
    """Run one ascli action on the package of a public link and return what it prints.

    said goes to its standard input.
    """
    base, context = _context(link)
    try:
        finished = subprocess.run(
            [tool(), "faspex5", "packages", action, f"--url={base}?context={context}", *args],
            input=said,
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            check=False,
        )
    except subprocess.TimeoutExpired:  # its own text holds the command, and so the link
        raise SourceError(f"ascli gave no answer in {timeout:.0f} seconds") from None
    except OSError as e:
        error = SourceError if e.errno in PASSING else ConfigError
        raise error(f"ascli does not start: {e.strerror}") from e
    if finished.returncode == 0:
        return finished.stdout
    raise _failure(finished.stderr + finished.stdout, finished.returncode)


def _failure(output: str, exit_status: int) -> ConfigError | SourceError:
    """The error for a failed ascli run, repeating only words that cannot name a file."""
    if NO_ASCP.search(output):
        return ConfigError(
            "ascli has no transfer program: run ascli config ascp install, under IBM's licence"
        )
    words = sorted({word.lower() for word in KNOWN.findall(output)})
    if words:
        why = f": {', '.join(words)}"
    else:
        why = "; what it said is not shown, since it can name files"
    failed = FileFailed if FILE_ERROR in output else SourceError
    return failed(f"ascli failed (exit status {exit_status}){why}")


def package_files(link: str) -> list[PackageFile]:
    """Every file of the package a public link leads to."""
    listing = _run(
        "browse", link, '--query=@json:{"recursive":true}', "--format=json", timeout=LISTING_TIMEOUT
    )
    try:
        return [
            PackageFile(path=str(entry["path"]), bytes=int(entry["size"]))
            for entry in json.loads(listing)
            if entry["type"] != "directory"
        ]
    except (ValueError, KeyError, TypeError) as e:
        raise SourceError("ascli's listing of the package could not be read") from e


def receive(
    link: str, paths: Sequence[str], folder: Path, stop: threading.Event | None = None
) -> dict[str, Path]:
    """Fetch files of a package into a new folder in one transfer.

    One run serves many files, as ascli takes seconds to start and connect.

    Args:
        link: the package's public link.
        paths: files of the package, no two of the same name.
        folder: a new folder for the files and ascp's log.
        stop: once set, a transfer still waiting for its turn is not started.

    Returns:
        Where in the folder ascli put each file, by the file's name.

    Raises:
        Stopped: stop was set before the transfer's turn came.
        ConfigError: ascli cannot be given this folder.
    """
    _check_folder(folder)
    with SESSIONS:
        if stop is not None and stop.is_set():
            raise Stopped("the run is stopping")
        received, logs = folder / "files", folder / "log"
        folder.mkdir(mode=0o700, parents=True)  # private: the published names can hold subject ids
        received.mkdir()
        logs.mkdir()
        _run(
            "receive",
            link,
            f"--to-folder={received}",
            "--once-only=no",  # overrides the user's own ascli settings
            "--transfer=@json:" + json.dumps({"ascp_args": ["-L", str(logs)]}),
            "--sources=@json:@stdin:",
            said=json.dumps(list(paths)),
        )
    return {
        path.name: path for path in received.rglob("*") if path.is_file() and not path.is_symlink()
    }
