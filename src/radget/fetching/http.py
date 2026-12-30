"""A small HTTP client on the standard library: JSON requests and streamed downloads with retries.

Rules that hold for every request:
  * The user agent names radget and its version. It says nothing about the user.
  * An Authorization header goes to the URL it was given for, never on to a redirect target.
  * A redirect from https to another scheme is not followed, because anyone on the way could then
    change the answer.
  * A server that asks radget to slow down (HTTP 429 or 503) gets the wait its Retry-After names,
    at most RETRY_AFTER_CAP seconds.
  * A caller can limit a request to named hosts, or to hosts whose every address is public.
"""

from __future__ import annotations

import http.client
import ipaddress
import json
import socket
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable
from pathlib import Path
from typing import Any

from radget.errors import AccessRefused, ConfigError, HostNotAllowed, RateLimited, SourceError
from radget.fetching.partial_file import Fetched, PartialFile, version_file

SLOW_DOWN = (429, 503)  # Too Many Requests; Service Unavailable (often with Retry-After)
REQUEST_TIMEOUT = 120  # seconds to wait for the answer to a JSON or text request
RETRIES = 3  # tries at one request or one file
RETRY_AFTER_CAP = 300.0
# IPv6 addresses that stand for the IPv4 address in their last 32 bits:
# NAT64 (RFC 6052) and IPv4-compatible (RFC 4291)
EMBEDDING = (ipaddress.IPv6Network("64:ff9b::/96"), ipaddress.IPv6Network("::/96"))
# What callers use. Fetched and version_file come from partial_file.
__all__ = [
    "Fetched",
    "backoff",
    "content_length",
    "download",
    "get_json",
    "get_json_headers",
    "get_text",
    "post_json",
    "public",
    "public_address",
    "retry_after",
    "shown",
    "status",
    "user_agent",
    "version_file",
]


# ----------------------------------------------------------------------
# Requests
# ----------------------------------------------------------------------


def user_agent() -> str:
    """The User-Agent header value: radget/<version>."""
    from radget.provenance import radget_version

    return f"radget/{radget_version()}"


def _request(
    url: str,
    method: str,
    *,
    headers: dict[str, str] | None = None,
    data: bytes | None = None,
) -> urllib.request.Request:
    sent = {"User-Agent": user_agent(), **(headers or {})}
    auth = sent.pop("Authorization", None)
    try:
        request = urllib.request.Request(url, data=data, method=method, headers=sent)
    except ValueError:
        raise ConfigError(
            f"not an address radget can fetch (one starts with https://): {shown(url)}"
        ) from None
    if auth is not None:  # urllib copies ordinary headers onto redirects, even to another host
        request.add_unredirected_header("Authorization", auth)
    return request


def backoff(attempt: int) -> float:
    """Seconds to wait before the next try when the server named no wait."""
    return float(min(30, 5 * attempt))


def retry_after(e: urllib.error.HTTPError) -> float | None:
    """The wait that an answer's Retry-After asks for, in seconds, at most RETRY_AFTER_CAP.

    None when there is no Retry-After, or it gives a date instead of seconds.
    """
    value = e.headers.get("Retry-After") if e.headers is not None else None
    try:
        return min(RETRY_AFTER_CAP, max(0.0, float(value))) if value else None
    except ValueError:  # the HTTP-date form: wait the usual backoff instead
        return None


# ----------------------------------------------------------------------
# Allowed hosts and redirects
# ----------------------------------------------------------------------


def _check_host(url: str, hosts: tuple[str, ...], scheme: str | None = None) -> None:
    """Raise HostNotAllowed unless url is on one of hosts, when any are named.

    scheme is given for a redirect: it is the scheme of the request. The redirect must keep it. Only
    when no hosts are named may http become https.
    """
    parts = urllib.parse.urlsplit(url)
    if hosts and parts.hostname not in hosts:
        raise HostNotAllowed(f"host {parts.hostname!r} is not allowed (only {', '.join(hosts)})")
    if scheme is not None and parts.scheme != scheme and (hosts or scheme == "https"):
        raise HostNotAllowed(
            f"host {parts.hostname!r}: a redirect from {scheme} to {parts.scheme} is not followed"
        )


class _Redirects(urllib.request.HTTPRedirectHandler):
    """Follows a redirect only as _check_host allows."""

    def __init__(self, hosts: tuple[str, ...]) -> None:
        self.hosts = hosts

    def redirect_request(
        self,
        request: urllib.request.Request,
        answer: Any,
        code: int,
        message: str,
        headers: Any,
        new_url: str,
    ) -> urllib.request.Request | None:
        try:
            _check_host(new_url, self.hosts, urllib.parse.urlsplit(request.full_url).scheme)
        except HostNotAllowed:
            answer.close()
            raise
        return super().redirect_request(request, answer, code, message, headers, new_url)


def shown(url: str, signed: bool = False) -> str:
    """What messages call a URL: without its query, or its host alone when it is signed.

    The query of a signed URL is a credential. Its path can end in a published file name, which can
    carry identifiers, so a source can also ask for the host alone by calling its URLs signed.
    """
    if signed:
        return f"https://{urllib.parse.urlsplit(url).hostname} (path not shown)"
    return url.split("?")[0]


# ----------------------------------------------------------------------
# Sending and reading answers
# ----------------------------------------------------------------------


def _open(
    request: urllib.request.Request,
    *,
    timeout: float,
    retries: int,
    hosts: tuple[str, ...] = (),
    signed: bool = False,
) -> Any:
    """Send a request and return the answer, trying again after a failure that may pass."""
    where = shown(request.full_url, signed)
    # HostNotAllowed is raised at once: another attempt would lead there again
    _check_host(request.full_url, hosts)
    ask = urllib.request.build_opener(_Redirects(hosts)).open
    for attempt in range(1, retries + 1):
        wait = backoff(attempt)
        try:
            return ask(request, timeout=timeout)
        except urllib.error.HTTPError as e:
            if e.code in (401, 403):
                raise AccessRefused(f"{where} refused access (HTTP {e.code})") from e
            if e.code in SLOW_DOWN:
                wait = retry_after(e) or wait
                if attempt == retries:
                    raise RateLimited(
                        f"{where}: HTTP {e.code} {e.reason} (asked to wait)", e.code, wait
                    ) from e
            elif e.code < 500 or attempt == retries:
                raise SourceError(f"{where}: HTTP {e.code} {e.reason}", e.code) from e
        except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
            if attempt == retries:
                raise SourceError(f"{where}: {e}") from e
        time.sleep(wait)
    raise SourceError(f"{where}: no response")  # pragma: no cover


def get_json(
    url: str,
    params: dict[str, str] | None = None,
    headers: dict[str, str] | None = None,
    timeout: float = REQUEST_TIMEOUT,
    retries: int = RETRIES,
) -> Any:
    """GET a URL (with query parameters) and parse the JSON body."""
    body, _ = get_json_headers(
        url, params=params, headers=headers, timeout=timeout, retries=retries
    )
    return body


def _with_query(url: str, params: dict[str, str] | None) -> str:
    return f"{url}?{urllib.parse.urlencode(params)}" if params else url


def _parsed(body: bytes, url: str) -> Any:
    try:
        return json.loads(body.decode())
    except ValueError as e:  # not JSON, or not text
        raise SourceError(f"{shown(url)}: the answer is not JSON (a maintenance page?)") from e


def get_json_headers(
    url: str,
    params: dict[str, str] | None = None,
    headers: dict[str, str] | None = None,
    timeout: float = REQUEST_TIMEOUT,
    retries: int = RETRIES,
) -> tuple[Any, dict[str, str]]:
    """GET a URL. Return its parsed JSON body and its headers, with lower-case names."""
    url = _with_query(url, params)
    request = _request(url, "GET", headers=headers)
    with _open(request, timeout=timeout, retries=retries) as answer:
        return _parsed(answer.read(), url), {k.lower(): v for k, v in answer.headers.items()}


def post_json(
    url: str,
    payload: Any,
    headers: dict[str, str] | None = None,
    timeout: float = REQUEST_TIMEOUT,
    retries: int = RETRIES,
) -> Any:
    """POST a JSON payload and parse the JSON body of the answer."""
    body = json.dumps(payload).encode()
    sent = {"Content-Type": "application/json", **(headers or {})}
    request = _request(url, "POST", headers=sent, data=body)
    with _open(request, timeout=timeout, retries=retries) as answer:
        return _parsed(answer.read(), url)


def get_text(
    url: str,
    params: dict[str, str] | None = None,
    timeout: float = REQUEST_TIMEOUT,
    retries: int = RETRIES,
) -> str:
    """GET a URL (with query parameters) and return the body as text."""
    url = _with_query(url, params)
    with _open(_request(url, "GET"), timeout=timeout, retries=retries) as answer:
        return str(answer.read().decode(errors="replace"))


# ----------------------------------------------------------------------
# Public hosts
# ----------------------------------------------------------------------


def public_address(address: str) -> bool:
    """Whether an IP address is public.

    An IPv6 address that stands for an IPv4 address is public only if that one is public too.
    """
    parsed = ipaddress.ip_address(address.split("%", 1)[0])  # drop an IPv6 zone
    if isinstance(parsed, ipaddress.IPv6Address):
        if parsed.ipv4_mapped:
            return parsed.ipv4_mapped.is_global
        if any(parsed in network for network in EMBEDDING):
            embedded = ipaddress.IPv4Address(int(parsed) & 0xFFFFFFFF)
            return parsed.is_global and embedded.is_global
    return parsed.is_global


def public(url: str) -> bool:
    """Whether a URL is http(s) and every address of its host is public, as the host resolves now.

    Loopback, private, link-local, reserved and documentation addresses are not public, however they
    are written: 127.1, 0x7f000001, a name that resolves to 127.0.0.1, or an IPv6 address that
    stands for one of them. A host that does not resolve is not public either.
    """
    parts = urllib.parse.urlsplit(url)
    try:
        host, port = parts.hostname, parts.port
    except ValueError:  # a port that is not a number
        return False
    if parts.scheme not in ("http", "https") or not host:
        return False
    try:
        found = socket.getaddrinfo(
            host, port or (443 if parts.scheme == "https" else 80), type=socket.SOCK_STREAM
        )
    except (OSError, UnicodeError):  # the name does not resolve, or is not one
        return False
    return bool(found) and all(public_address(str(sockaddr[0])) for *_, sockaddr in found)


class _PublicPeer(http.client.HTTPConnection):
    """A connection that refuses an address that is not public, before anything is sent.

    public() checks what a name resolves to. By the time of the connection it may resolve to
    something else.
    """

    def connect(self) -> None:
        super().connect()
        peer = str(self.sock.getpeername()[0])
        if not public_address(peer):
            self.close()
            raise OSError(f"{self.host}: {peer} is not a public address")


class _PublicPeerTLS(http.client.HTTPSConnection, _PublicPeer):
    """The same over TLS: HTTPSConnection.connect connects as _PublicPeer does, then starts TLS."""


class _PublicHTTP(urllib.request.HTTPHandler):
    """Opens http URLs over _PublicPeer.

    With a proxy set, the address reached is the proxy's, so it is not checked.
    """

    def http_open(self, request: urllib.request.Request) -> Any:
        proxied = "http" in urllib.request.getproxies()
        return self.do_open(http.client.HTTPConnection if proxied else _PublicPeer, request)


class _PublicHTTPS(urllib.request.HTTPSHandler):
    """Opens https URLs over _PublicPeerTLS.

    With a proxy set, the address reached is the proxy's, so it is not checked.
    """

    def https_open(self, request: urllib.request.Request) -> Any:
        proxied = "https" in urllib.request.getproxies()
        return self.do_open(http.client.HTTPSConnection if proxied else _PublicPeerTLS, request)


class _PublicRedirects(urllib.request.HTTPRedirectHandler):
    """Follows a redirect only to an http(s) host whose every address is public."""

    def redirect_request(
        self,
        request: urllib.request.Request,
        answer: Any,
        code: int,
        message: str,
        headers: Any,
        new_url: str,
    ) -> urllib.request.Request | None:
        if not public(new_url):
            answer.close()
            raise urllib.error.URLError(
                f"redirected to {urllib.parse.urlsplit(new_url).hostname!r}, not a public host"
            )
        return super().redirect_request(request, answer, code, message, headers, new_url)


# ----------------------------------------------------------------------
# Status, sizes and files
# ----------------------------------------------------------------------


def status(url: str, method: str = "HEAD", timeout: float = 30, public_only: bool = False) -> int:
    """The HTTP status of one request to a URL. Redirects are followed and the body is not read.

    Args:
        url: what to ask.
        method: HEAD or GET.
        timeout: seconds to wait for an answer.
        public_only: ask only a public host (see public), at a public address, and follow a redirect
            only to such a host.

    Returns:
        The status code.

    Raises:
        SourceError: no answer came (the name does not resolve, or the connection fails or times
            out). With public_only, also when the URL or a redirect leads to a host that is not
            public.
    """
    if public_only and not public(url):
        raise SourceError(
            f"{urllib.parse.urlsplit(url).hostname!r} is not a public host: not asked"
        )
    ask: Callable[..., Any] = urllib.request.urlopen
    if public_only:
        ask = urllib.request.build_opener(_PublicRedirects, _PublicHTTP, _PublicHTTPS).open
    try:
        with ask(_request(url, method), timeout=timeout) as answer:
            return int(answer.status)
    except urllib.error.HTTPError as e:
        return int(e.code)
    except (urllib.error.URLError, OSError, http.client.HTTPException, ValueError) as e:
        raise SourceError(f"{shown(url)}: {e}") from e


def content_length(
    url: str, timeout: float = 60, retries: int = RETRIES, hosts: tuple[str, ...] = ()
) -> int | None:
    """The Content-Length of a URL, from a HEAD request, or None when the server does not give it.

    With hosts, the URL and every redirect must be on one of them (HostNotAllowed otherwise).
    """
    request = _request(url, "HEAD")
    with _open(request, timeout=timeout, retries=retries, hosts=hosts) as answer:
        value = answer.headers.get("Content-Length")
    return int(value) if value is not None else None


def download(
    url: str,
    dest: Path,
    headers: dict[str, str] | None = None,
    timeout: float = 600,
    retries: int = RETRIES,
    resume: bool = False,
    hosts: tuple[str, ...] = (),
    connections: int = 1,
    signed: bool = False,
) -> Fetched:
    """Stream a URL to a file, computing its md5 and sha256 on the way.

    Without resume, dest is overwritten. A failed transfer removes it if this call created it.

    With resume, what dest already holds is kept, and only the rest is asked for, with the header
    "Range: bytes=<size>-". The server must answer 206 with a Content-Range that starts there. A
    full answer (200) starts the file over. So does 416, which means that dest is already as long
    as the server's file, or longer. A failed transfer leaves dest, with a note of the server's
    version beside it (see version_file). The next request sends that version in If-Range, so a
    file that has changed on the server arrives whole. The checksums cover the whole file either
    way.

    Args:
        url: the file.
        dest: where to write it.
        headers: extra request headers.
        timeout: the longest wait, in seconds, for an answer or for any block of the file.
        retries: tries at the whole file.
        resume: keep and continue what dest holds.
        hosts: if given, the URL and every redirect must be on one of these.
        connections: connections that one try may make. A connection that fails before the server
            answers, or gets a 5xx error, is made again 5 s later, then 10 s later, and so on. Of
            the 4xx answers only 429 is asked again.
        signed: the URL is a signed one, and no message shows more of it than its host (see shown).

    Returns:
        The size and checksums of the file.

    Raises:
        AccessRefused: the server refused access (HTTP 401 or 403).
        HostNotAllowed: with hosts, the URL or a redirect leads to another host.
        RateLimited: the server kept asking radget to wait (HTTP 429 or 503).
        SourceError: the transfer failed after all retries.
    """
    partial = PartialFile(dest, resume)
    partial.drop_if_note_is_damaged()
    for attempt in range(1, retries + 1):
        asked = {**(headers or {}), **partial.read_back()}
        wait = backoff(attempt)
        try:
            request = _request(url, "GET", headers=asked)
            with _open(
                request, timeout=timeout, retries=connections, hosts=hosts, signed=signed
            ) as answer:
                partial.receive(answer)
            return partial.complete()
        except (AccessRefused, HostNotAllowed):
            raise
        except (SourceError, OSError, http.client.HTTPException) as e:
            if isinstance(e, RateLimited):
                wait = max(wait, e.retry_after)
            partial.discard_after(e)
            if attempt == retries:
                if isinstance(e, RateLimited):
                    raise
                raise _download_failed(e, url=url, signed=signed, retries=retries) from e
            time.sleep(wait)
    raise SourceError(f"{shown(url, signed)}: no response")  # pragma: no cover


def _download_failed(error: Exception, url: str, signed: bool, retries: int) -> SourceError:
    """The error of a download whose last attempt failed."""
    tries = f" after {retries} attempts" if retries > 1 else ""
    # an error that is not radget's own may quote the URL
    why = type(error).__name__ if signed and not isinstance(error, SourceError) else error
    return SourceError(f"download failed{tries}: {shown(url, signed)}: {why}")
