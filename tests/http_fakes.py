"""A stand-in for radget.fetching.http: answers from Python callables and in-memory files, records every call."""

import hashlib
import urllib.parse
from pathlib import Path

from radget.errors import AccessRefused, HostNotAllowed, SourceError
from radget.fetching import http


class FakeHTTP:
    def __init__(self):
        self.get = None  # callable(url, params, headers) -> JSON
        self.headers = (
            lambda url, params: {}
        )  # the answer's headers (lower-case names), for get_json_headers
        self.post = None  # callable(url, payload, headers) -> JSON
        self.text = {}  # url -> str, or callable(url, params) -> str
        self.files = {}  # url -> bytes (download and HEAD)
        self.statuses = {}  # url -> {"HEAD": status, "GET": status} for status(); a missing url does not answer
        self.refuse = set()  # urls that answer 403
        self.not_public = (
            set()
        )  # urls whose host public() finds not public (other http(s) urls are public)
        self.off_host = (
            set()
        )  # urls that redirect to another host: asked with hosts, they raise HostNotAllowed
        self.gone = {}  # url -> the HTTP status (404, 403, ...) it answers to HEAD and GET instead of a file
        self.calls = []

    def install(self, monkeypatch):
        names = (
            "get_json",
            "get_json_headers",
            "post_json",
            "get_text",
            "content_length",
            "download",
            "status",
        )
        for name in (*names, "public"):
            monkeypatch.setattr(http, name, getattr(self, name))
        return self

    def get_json(self, url, params=None, headers=None, **_):
        self.calls.append(("GET", url, params, headers))
        return self.get(url, params or {}, headers or {})

    def get_json_headers(self, url, params=None, headers=None, **_):
        return self.get_json(url, params, headers), self.headers(url, params or {})

    def post_json(self, url, payload, headers=None, **_):
        self.calls.append(("POST", url, payload, headers))
        return self.post(url, payload, headers or {})

    def get_text(self, url, params=None, **_):
        self.calls.append(("TEXT", url, params, None))
        if callable(self.text):
            return self.text(url, params or {})
        if url not in self.text:
            raise SourceError(f"{url}: HTTP 404")
        return self.text[url]

    def status(self, url, method="HEAD", **_):
        self.calls.append(("STATUS", url, method, None))
        if url not in self.statuses:
            raise SourceError(f"{url}: no answer")
        return self.statuses[url][method]

    def public(self, url):
        return url.startswith(("http://", "https://")) and url not in self.not_public

    def _stay(self, url, hosts):
        """What the real client does with hosts: the URL must be on one of them, and so must every redirect."""
        if hosts and (url in self.off_host or urllib.parse.urlsplit(url).hostname not in hosts):
            raise HostNotAllowed(f"{url.split('?')[0]}: host 'elsewhere.example' is not allowed")
        if url in self.gone:
            if self.gone[url] in (401, 403):
                raise AccessRefused(f"{url.split('?')[0]} refused access (HTTP {self.gone[url]})")
            raise SourceError(f"{url.split('?')[0]}: HTTP {self.gone[url]}", self.gone[url])

    def content_length(self, url, hosts=(), **_):
        self.calls.append(("HEAD", url, None, None))
        self._stay(url, hosts)
        return len(self.files[url]) if url in self.files else None

    def download(self, url, dest: Path, headers=None, hosts=(), **_):
        self.calls.append(("DOWNLOAD", url, None, headers))
        self._stay(url, hosts)
        if url in self.refuse:
            raise AccessRefused(f"{url.split('?')[0]} refused access (HTTP 403)")
        if url not in self.files:
            raise SourceError(f"{url.split('?')[0]}: HTTP 404")
        data = self.files[url]
        Path(dest).write_bytes(data)
        return http.Fetched(
            len(data), hashlib.md5(data).hexdigest(), hashlib.sha256(data).hexdigest()
        )
