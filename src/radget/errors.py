"""Errors that radget reports to the user: each carries a message that says what to do next."""

from __future__ import annotations


class RadgetError(Exception):
    """A failure the user can act on; the command line prints the message and exits with status 2."""


class ConfigError(RadgetError):
    """The registry or a setting is missing something or contradicts itself."""


class SourceError(RadgetError):
    """A data source answered with an error or an unexpected response (code: the HTTP status, if any)."""

    def __init__(self, message: str, code: int | None = None) -> None:
        super().__init__(message)
        self.code = code


class RateLimited(SourceError):
    """The source asked radget to slow down (HTTP 429, or 503) and kept asking; wait retry_after seconds."""

    def __init__(self, message: str, code: int, retry_after: float) -> None:
        super().__init__(message, code)
        self.retry_after = retry_after


class HostNotAllowed(SourceError):
    """A URL, or a redirect on the way to it, leads to a host other than those the caller allows."""


class AccessRefused(RadgetError):
    """The data is controlled-access, or the credentials do not grant access; radget does not fetch it."""


class Stopped(RadgetError):
    """The run was told to stop (SIGTERM, Ctrl-C, an access refusal) before this object was started."""


class IntegrityError(RadgetError):
    """A manifest, file or checksum differs from what was recorded."""


class LicenceNotAccepted(RadgetError):
    """Data under restrictive or unclear terms, whose terms the user has not confirmed yet."""

    def __init__(self, subject: str, terms: str) -> None:
        super().__init__(
            f"{subject} is under terms that need your explicit confirmation ({terms}): rerun with "
            "--accept-licence once your use complies (Python: accept_licence=True; Slurm: IDC_ACCEPT_LICENCE=1)"
        )
        self.subject = subject
        self.terms = terms
