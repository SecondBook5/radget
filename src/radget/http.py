"""Small HTTP client on the standard library: JSON requests and streamed downloads with retries.

Every request names radget and its version as the user agent and nothing about the user. An
Authorization header is sent to the URL it was given for and never forwarded to a redirect target.
A server that asks radget to slow down (HTTP 429, or 503) is waited for as long as its Retry-After says
(at most RETRY_AFTER_CAP seconds). A download from a server that serves byte ranges can resume a file
cut off mid-transfer (download(..., resume=True)), if the server still has the version it began.
status(..., public_only=True) asks only a host whose every address is public (never this machine or a
private network), and follows a redirect only to such a host.
A redirect from https to another scheme is never followed: anyone on the way could then change the answer.
content_length and download take hosts: the URL must then be on one of those hosts, and a redirect is
followed only to one of them, with the scheme of the request (HostNotAllowed otherwise, never retried).
"""

from __future__ import annotations

import hashlib
import http.client
import ipaddress
import json
import os
import re
import socket
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from radget.errors import AccessRefused, HostNotAllowed, RateLimited, SourceError

BLOCK = 1 << 20
SLOW_DOWN = (429, 503)  # Too Many Requests; Service Unavailable (often with Retry-After)
RETRY_AFTER_CAP = 300.0
# IPv6 addresses that stand for the IPv4 address in their last 32 bits: NAT64 (RFC 6052), IPv4-compatible (RFC 4291)
EMBEDDING = (ipaddress.IPv6Network("64:ff9b::/96"), ipaddress.IPv6Network("::/96"))
RANGE = re.compile(r"^bytes (\d+)-(\d+)/(\d+|\*)$")


def user_agent() -> str:
    """The User-Agent header value: radget/<version>."""
    from radget.provenance import radget_version

    return f"radget/{radget_version()}"


def _request(
    url: str, data: bytes | None, headers: dict[str, str] | None, method: str | None
) -> urllib.request.Request:
    hdrs = {"User-Agent": user_agent(), **(headers or {})}
    auth = hdrs.pop("Authorization", None)
    req = urllib.request.Request(url, data=data, method=method, headers=hdrs)
    if auth is not None:  # urllib copies ordinary headers onto redirects, even to another host
        req.add_unredirected_header("Authorization", auth)
    return req


def backoff(attempt: int) -> float:
    """Seconds to wait before attempt + 1 when the server gave no Retry-After."""
    return float(min(30, 5 * attempt))


def retry_after(e: urllib.error.HTTPError) -> float | None:
    """The Retry-After of an answer in seconds (capped), or None when it gives none in seconds."""
    value = e.headers.get("Retry-After") if e.headers is not None else None
    try:
        return min(RETRY_AFTER_CAP, max(0.0, float(value))) if value else None
    except ValueError:  # the HTTP-date form: wait the usual backoff instead
        return None


def _check_host(url: str, hosts: tuple[str, ...], scheme: str | None = None) -> None:
    """Raise HostNotAllowed unless url is on one of hosts, if any are named.

    A redirect from a request with the given scheme must keep it or, when no hosts are named, go from http to https.
    """
    parts = urllib.parse.urlsplit(url)
    if hosts and parts.hostname not in hosts:
        raise HostNotAllowed(f"host {parts.hostname!r} is not allowed (only {', '.join(hosts)})")
    if scheme is not None and parts.scheme != scheme and (hosts or scheme == "https"):
        raise HostNotAllowed(f"host {parts.hostname!r}: a redirect from {scheme} to {parts.scheme} is not followed")


class _Redirects(urllib.request.HTTPRedirectHandler):
    """Follows a redirect only as _check_host allows."""

    def __init__(self, hosts: tuple[str, ...]) -> None:
        self.hosts = hosts

    def redirect_request(
        self, req: urllib.request.Request, fp: Any, code: int, msg: str, headers: Any, newurl: str
    ) -> urllib.request.Request | None:
        try:
            _check_host(newurl, self.hosts, urllib.parse.urlsplit(req.full_url).scheme)
        except HostNotAllowed:
            fp.close()
            raise
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def shown(url: str, signed: bool = False) -> str:
    """What messages call a URL: the URL without its query or, for a signed one, its host alone.

    A signed URL's query is a credential, and its path can end in the file's published name, which can carry
    identifiers.
    """
    return f"https://{urllib.parse.urlsplit(url).hostname} (a signed URL)" if signed else url.split("?")[0]


def _open(
    req: urllib.request.Request, timeout: float, retries: int, hosts: tuple[str, ...] = (), signed: bool = False
) -> Any:
    where = shown(req.full_url, signed)
    _check_host(req.full_url, hosts)  # HostNotAllowed is raised at once: another attempt would lead there again
    ask = urllib.request.build_opener(_Redirects(hosts)).open
    for attempt in range(1, retries + 1):
        wait = backoff(attempt)
        try:
            return ask(req, timeout=timeout)
        except urllib.error.HTTPError as e:
            if e.code in (401, 403):
                raise AccessRefused(f"{where} refused access (HTTP {e.code})") from e
            if e.code in SLOW_DOWN:
                wait = retry_after(e) or wait
                if attempt == retries:
                    raise RateLimited(f"{where}: HTTP {e.code} {e.reason} (asked to wait)", e.code, wait) from e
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
    timeout: float = 120,
    retries: int = 3,
) -> Any:
    """GET a URL (with query parameters) and parse the JSON body."""
    return get_json_headers(url, params, headers, timeout, retries)[0]


def get_json_headers(
    url: str,
    params: dict[str, str] | None = None,
    headers: dict[str, str] | None = None,
    timeout: float = 120,
    retries: int = 3,
) -> tuple[Any, dict[str, str]]:
    """GET a URL (with query parameters): the parsed JSON body, and the answer's headers (names in lower case)."""
    if params:
        url = f"{url}?{urllib.parse.urlencode(params)}"
    with _open(_request(url, None, headers, "GET"), timeout, retries) as r:
        return json.loads(r.read().decode()), {k.lower(): v for k, v in r.headers.items()}


def post_json(
    url: str, payload: Any, headers: dict[str, str] | None = None, timeout: float = 120, retries: int = 3
) -> Any:
    """POST a JSON payload and parse the JSON body of the answer."""
    body = json.dumps(payload).encode()
    hdrs = {"Content-Type": "application/json", **(headers or {})}
    with _open(_request(url, body, hdrs, "POST"), timeout, retries) as r:
        return json.loads(r.read().decode())


def get_text(url: str, params: dict[str, str] | None = None, timeout: float = 120, retries: int = 3) -> str:
    """GET a URL (with query parameters) and return the body as text."""
    if params:
        url = f"{url}?{urllib.parse.urlencode(params)}"
    with _open(_request(url, None, None, "GET"), timeout, retries) as r:
        return str(r.read().decode(errors="replace"))


def public_address(address: str) -> bool:
    """Whether an IP address is public; one that stands for an IPv4 address is only if that one is too."""
    ip = ipaddress.ip_address(address.split("%", 1)[0])  # drop an IPv6 zone
    if isinstance(ip, ipaddress.IPv6Address):
        if ip.ipv4_mapped:
            return ip.ipv4_mapped.is_global
        if any(ip in network for network in EMBEDDING):
            return ip.is_global and ipaddress.IPv4Address(int(ip) & 0xFFFFFFFF).is_global
    return ip.is_global


def public(url: str) -> bool:
    """Whether a URL is http(s) to a host whose every address is public, as the host resolves now.

    Loopback, private, link-local, reserved and documentation addresses are not public, whatever form the host
    takes (127.1, 0x7f000001, a name that resolves to 127.0.0.1, an IPv6 address that stands for an IPv4 one). A
    host that does not resolve is not public either.
    """
    parts = urllib.parse.urlsplit(url)
    try:
        host, port = parts.hostname, parts.port
    except ValueError:  # a port that is not a number
        return False
    if parts.scheme not in ("http", "https") or not host:
        return False
    try:
        found = socket.getaddrinfo(host, port or (443 if parts.scheme == "https" else 80), type=socket.SOCK_STREAM)
    except (OSError, UnicodeError):  # the name does not resolve, or is not one
        return False
    return bool(found) and all(public_address(str(sockaddr[0])) for *_, sockaddr in found)


class _PublicPeer(http.client.HTTPConnection):
    """A connection that is closed, before anything is sent, if the address it reached is not public.

    public() judges the addresses a name resolves to; by the time of the connection it may resolve to another.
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
    """Opens http URLs over _PublicPeer, unless a proxy is set: the address reached is then the proxy's."""

    def http_open(self, req: urllib.request.Request) -> Any:
        proxied = "http" in urllib.request.getproxies()
        return self.do_open(http.client.HTTPConnection if proxied else _PublicPeer, req)


class _PublicHTTPS(urllib.request.HTTPSHandler):
    """Opens https URLs over _PublicPeerTLS, unless a proxy is set: the address reached is then the proxy's."""

    def https_open(self, req: urllib.request.Request) -> Any:
        proxied = "https" in urllib.request.getproxies()
        return self.do_open(http.client.HTTPSConnection if proxied else _PublicPeerTLS, req)


class _PublicRedirects(urllib.request.HTTPRedirectHandler):
    """Follows a redirect only to an http(s) host whose every address is public."""

    def redirect_request(
        self, req: urllib.request.Request, fp: Any, code: int, msg: str, headers: Any, newurl: str
    ) -> urllib.request.Request | None:
        if not public(newurl):
            fp.close()
            raise urllib.error.URLError(f"redirected to {urllib.parse.urlsplit(newurl).hostname!r}, not a public host")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def status(url: str, method: str = "HEAD", timeout: float = 30, public_only: bool = False) -> int:
    """The HTTP status of one request to a URL, redirects followed, without reading the body.

    With public_only, nothing is asked unless the URL is http(s) to a public host (see public) and the address
    reached is public, and a redirect is followed only to such a host.

    Raises:
        SourceError: no answer came (the name does not resolve, the connection fails or times out), or with
            public_only the URL or a redirect leads to a host that is not public.
    """
    if public_only and not public(url):
        raise SourceError(f"{urllib.parse.urlsplit(url).hostname!r} is not a public host: not asked")
    ask: Callable[..., Any] = urllib.request.urlopen
    if public_only:
        ask = urllib.request.build_opener(_PublicRedirects, _PublicHTTP, _PublicHTTPS).open
    try:
        with ask(_request(url, None, None, method), timeout=timeout) as r:
            return int(r.status)
    except urllib.error.HTTPError as e:
        return int(e.code)
    except (urllib.error.URLError, OSError, http.client.HTTPException, ValueError) as e:
        raise SourceError(f"{url.split('?')[0]}: {e}") from e


def content_length(url: str, timeout: float = 60, retries: int = 3, hosts: tuple[str, ...] = ()) -> int | None:
    """Content-Length of a URL from a HEAD request, or None when the server does not give it.

    With hosts, the URL and every redirect must be on one of them (HostNotAllowed otherwise).
    """
    with _open(_request(url, None, None, "HEAD"), timeout, retries, hosts) as r:
        value = r.headers.get("Content-Length")
    return int(value) if value is not None else None


@dataclass(frozen=True)
class Fetched:
    """A downloaded file: its size and checksums."""

    bytes: int
    md5: str
    sha256: str


def _prefix(dest: Path) -> tuple[Any, Any, int]:
    """md5, sha256 and size of what a partial file already holds (empty hashes when there is none)."""
    m, s, n = hashlib.md5(usedforsecurity=False), hashlib.sha256(), 0
    if dest.is_file():
        with open(dest, "rb") as fh:
            for block in iter(lambda: fh.read(BLOCK), b""):
                m.update(block)
                s.update(block)
                n += len(block)
    return m, s, n


def continues(answer: Any, start: int) -> bool:
    """True when an answer to "Range: bytes=<start>-" is 206 Partial Content starting exactly at start."""
    match = RANGE.match(str(answer.headers.get("Content-Range", "")))
    return getattr(answer, "status", 200) == 206 and match is not None and int(match.group(1)) == start


def version_file(dest: Path) -> Path:
    """Where a resumable download notes which version of the file dest holds a part of, until dest is whole."""
    return dest.with_name(dest.name + ".version")


def version(answer: Any) -> str:
    """What names the version of the file an answer carries: a strong ETag, else Last-Modified ("" for neither)."""
    etag = str(answer.headers.get("ETag") or "")
    name = etag if etag and not etag.startswith("W/") else str(answer.headers.get("Last-Modified") or "")
    return name if name.isascii() and name.isprintable() else ""  # it must fit in a request header


def _readable(note: Path) -> bool:
    """Whether a version_file holds what version can give, or is not there."""
    try:
        text = note.read_bytes()
    except FileNotFoundError:
        return True
    return text.isascii() and text.decode("ascii").isprintable()


def download(
    url: str,
    dest: Path,
    headers: dict[str, str] | None = None,
    timeout: float = 600,
    retries: int = 3,
    resume: bool = False,
    hosts: tuple[str, ...] = (),
    connections: int = 1,
    signed: bool = False,
) -> Fetched:
    """Stream a URL to dest, hashing as it goes (md5 and sha256).

    timeout is the longest wait, in seconds, for an answer or for any block of the file. Each of the retries
    tries makes up to connections connections: one that fails before the server answers, or is answered
    with a 5xx error, is made again 5 and 10 s later; an HTTP 4xx answer never is.

    With hosts, the URL and every redirect must be on one of them: HostNotAllowed otherwise, at once. With
    signed, the URL is a signed one, and no message shows more of it than its host (see shown).

    Without resume, dest is overwritten; when the transfer fails, it is removed if this call created it. With
    resume, what dest already holds is kept: it is hashed again and only the rest is asked for ("Range:
    bytes=<size>-"). The answer must be 206 with a Content-Range that starts there; a full answer (200) starts
    the file over, and so does 416 (the file is already as long as the resource, or longer). A failed transfer
    leaves dest for the next attempt, and beside it the version the server sent (see version, version_file): the
    rest is asked for with If-Range, so a server whose file has changed since sends all of the new one. The
    checksums returned cover the whole file either way.

    Raises:
        AccessRefused: the server refused access (HTTP 401 or 403).
        HostNotAllowed: with hosts, the URL or a redirect leads to another host.
        RateLimited: the server kept asking radget to wait (HTTP 429 or 503).
        SourceError: the transfer failed after all retries.
    """
    created, noted = False, version_file(dest)
    if resume and not _readable(noted):  # a crash damaged the note, and perhaps dest too: start over
        dest.unlink(missing_ok=True)
        noted.unlink()
    for attempt in range(1, retries + 1):
        m, s, n = _prefix(dest) if resume else (hashlib.md5(usedforsecurity=False), hashlib.sha256(), 0)
        start = n
        hdrs = {**(headers or {}), **({"Range": f"bytes={start}-"} if start else {})}
        if start and noted.is_file() and (began := noted.read_text()):
            hdrs["If-Range"] = began
        wait = backoff(attempt)
        try:
            with _open(_request(url, None, hdrs, "GET"), timeout, connections, hosts, signed) as r:
                mode = "ab" if start and continues(r, start) else "wb"
                if mode == "wb" and start:  # the server sent the whole file: start over
                    m, s, n = hashlib.md5(usedforsecurity=False), hashlib.sha256(), 0
                length, got = r.headers.get("Content-Length"), 0
                created = created or not os.path.lexists(dest)
                with open(dest, mode) as fh:
                    if resume and mode == "wb":  # now that dest is empty: the note is never of another version
                        noted.write_text(version(r))
                    for block in iter(lambda: r.read(BLOCK), b""):
                        fh.write(block)
                        m.update(block)
                        s.update(block)
                        got += len(block)
                n += got
                if length is not None and got != int(length):  # the connection closed early, without an error
                    raise SourceError(f"cut off after {got} of {length} bytes")
            if resume:
                noted.unlink(missing_ok=True)
            return Fetched(n, m.hexdigest(), s.hexdigest())
        except (AccessRefused, HostNotAllowed):
            raise
        except (SourceError, OSError, http.client.HTTPException) as e:
            if isinstance(e, RateLimited):
                wait = max(wait, e.retry_after)
            if (created and not resume) or (resume and isinstance(e, SourceError) and e.code == 416):
                dest.unlink(missing_ok=True)
            if attempt == retries:
                if isinstance(e, RateLimited):
                    raise
                tries = f" after {retries} attempts" if retries > 1 else ""
                why = type(e).__name__ if signed and not isinstance(e, SourceError) else e  # it may quote the URL
                raise SourceError(f"download failed{tries}: {shown(url, signed)}: {why}") from e
            time.sleep(wait)
    raise SourceError(f"{shown(url, signed)}: no response")  # pragma: no cover
