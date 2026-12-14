"""Errors that radget reports to the user. Each message says what to do next."""

from __future__ import annotations

import os
import sys

# Windows makes no folder with a longer path, and opens no file with one of 260, unless long paths
# are enabled for the system.
WINDOWS_PATH_LIMIT = 248


def long_path_hint(e: BaseException) -> str:
    """What to add to an error about a path longer than Windows allows, else "".

    Windows calls such a path not found, which says nothing about what to change.
    """
    name = getattr(e, "filename", None)
    if sys.platform != "win32" or not isinstance(name, str):
        return ""
    missing = isinstance(e, FileNotFoundError) or getattr(e, "winerror", None) == 206
    length = len(os.path.abspath(name))
    if not missing or length < WINDOWS_PATH_LIMIT:
        return ""
    return (
        f" (this path is {length} characters long, more than Windows allows unless long paths are "
        "enabled: use a shorter data root, --root or RADGET_ROOT)"
    )


class RadgetError(Exception):
    """A failure the user can act on: the command line prints it and exits with status 2."""


class ConfigError(RadgetError):
    """The registry or a setting is missing something or contradicts itself."""


class SourceError(RadgetError):
    """A data source sent an error or an unexpected response. code is the HTTP status, if any."""

    def __init__(self, message: str, code: int | None = None) -> None:
        super().__init__(message)
        self.code = code


class RateLimited(SourceError):
    """The source kept asking radget to slow down (HTTP 429 or 503)."""

    def __init__(self, message: str, code: int, retry_after: float) -> None:
        super().__init__(message, code)
        self.retry_after = retry_after


class HostNotAllowed(SourceError):
    """A URL, or a redirect on the way to it, leads to a host other than those the caller allows."""


class AccessRefused(RadgetError):
    """The data is controlled-access, or the credentials give no access: it is not fetched."""


class Stopped(RadgetError):
    """The run was told to stop (SIGTERM, Ctrl-C, access refusal) before this object started."""


class IntegrityError(RadgetError):
    """A manifest, file or checksum differs from what was recorded."""


class LicenceNotAccepted(RadgetError):
    """The user has not confirmed the restrictive or unclear terms that data is under."""

    def __init__(self, subject: str, terms: str) -> None:
        super().__init__(
            f"{subject} is under terms that need your explicit confirmation ({terms}): rerun with "
            "--accept-licence once your use complies (Python: accept_licence=True; "
            "Slurm: IDC_ACCEPT_LICENCE=1)"
        )
        self.subject = subject
        self.terms = terms
