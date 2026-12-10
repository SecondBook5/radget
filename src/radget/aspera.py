"""IBM Aspera packages, listed and fetched with IBM's own command-line tool, ascli.

Aspera moves files by a protocol that only IBM's programs speak. radget runs the ascli the user installed
(https://github.com/IBM/aspera-cli) and never installs it: it brings IBM's transfer program, ascp, which is
under IBM's licence. Checked against TCIA's server on 2026-12-09, with ascli 4.30.0: a run of ascli takes
some seconds to start and connect, and 100 small files in one run took 24 seconds.

Four things that the code below depends on:
  * ascli evaluates an argument that starts with @ (@file: reads a file, @ruby: runs code), and the publisher of a
    package chooses its file names; any user of a machine can also read a program's arguments. So the files to
    fetch go to ascli's standard input, as JSON, which it takes as it is;
  * ascp names every file it transfers in the system's log, unless it is given a folder for a log of its own;
  * what ascli says of an error can name files too, so an error repeats only words that are known;
  * ascli lists TCIA's files as symbolic links, so whatever is not a folder is a file.
"""

from __future__ import annotations

import base64
import errno
import json
import re
import shutil
import subprocess
import threading
import urllib.parse
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from radget.errors import ConfigError, SourceError, Stopped

INSTALL = "https://ibm.github.io/aspera-cli/installation/"
NO_ASCP = re.compile("No Aspera transfer module|ascp not found")  # IBM's transfer program is not installed
FILE_ERROR = "FILEERROR"  # what ascp says of a file it could not transfer, whatever became of the others
KNOWN = re.compile(  # what an error may repeat of ascli's words
    "unable to connect|cannot connect|connection (?:refused|reset|timed out)|timed out|timeout|getaddrinfo|"
    "name resolution|certificate verify failed|network is unreachable|not authorized|unauthorized|forbidden|expired|"
    "not found|too many requests|session (?:initiation|establishment) failed|failed to authenticate|"
    "no space left|disk full|permission denied|read-only file system",
    re.IGNORECASE,
)
PASSING = (errno.EAGAIN, errno.ENOMEM, errno.EMFILE, errno.ENFILE)  # why a program may start a moment later
PACKAGE_LINK = re.compile(r"https://[A-Za-z0-9.-]+/[A-Za-z0-9/_.-]*")  # nothing a command shell would interpret
CONTEXT = re.compile(r"[A-Za-z0-9+/=_-]+")  # a public link's one parameter that counts: base64
LISTING_TIMEOUT = 3600  # seconds; ascli asks for a package's folders one by one (104 of them took 55 seconds)
SESSIONS = threading.BoundedSemaphore(2)  # transfers at once: TCIA's server refused some connections of eight


class FileFailed(SourceError):
    """The transfer itself worked, but not for one or more of its files; ascp does not say which."""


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
            f"IBM Aspera packages need IBM's ascli, which is not on the PATH: install it from {INSTALL} "
            "(radget does not, because it comes under IBM's licence)"
        )
    return found


def _context(link: str) -> tuple[str, str]:
    """A public link without its parameters, and its context parameter."""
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
        return str(json.loads(base64.b64decode(_context(link)[1] + "=="))["package_id"])
    except (ValueError, KeyError, TypeError) as e:
        raise SourceError("not a link to a public Aspera package") from e


def _run(action: str, link: str, *args: str, said: str = "", timeout: float | None = None) -> str:
    """What ascli prints for one action on the package of a public link, with said on its standard input."""
    base, context = _context(link)
    try:
        done = subprocess.run(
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
    if done.returncode == 0:
        return done.stdout
    answer = done.stderr + done.stdout
    if NO_ASCP.search(answer):
        raise ConfigError("ascli has no transfer program: run ascli config ascp install, under IBM's licence")
    words = sorted({w.lower() for w in KNOWN.findall(answer)})
    why = f": {', '.join(words)}" if words else "; what it said is not shown, since it can name files"
    failed = FileFailed if FILE_ERROR in answer else SourceError
    raise failed(f"ascli failed (exit status {done.returncode}){why}")


def package_files(link: str) -> list[PackageFile]:
    """Every file of the package a public link leads to."""
    listing = _run("browse", link, '--query=@json:{"recursive":true}', "--format=json", timeout=LISTING_TIMEOUT)
    try:
        return [PackageFile(str(r["path"]), int(r["size"])) for r in json.loads(listing) if r["type"] != "directory"]
    except (ValueError, KeyError, TypeError) as e:
        raise SourceError("ascli's listing of the package could not be read") from e


def receive(link: str, paths: Sequence[str], folder: Path, stop: threading.Event | None = None) -> dict[str, Path]:
    """Fetch files of a package, no two of the same name, into a new folder in one transfer.

    Returns where in the folder ascli put each file, by the file's name.

    Raises:
        Stopped: stop was set before the transfer's turn came.
    """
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
            "--once-only=no",  # whatever the user's own ascli settings say
            "--transfer=@json:" + json.dumps({"ascp_args": ["-L", str(logs)]}),
            "--sources=@json:@stdin:",
            said=json.dumps(list(paths)),
        )
    return {p.name: p for p in received.rglob("*") if p.is_file() and not p.is_symlink()}
