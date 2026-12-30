"""radget.fetching.http against a local server: the user agent, refusals, no credentials on redirects, resumed downloads
and rate limits."""

import hashlib
import io
import json
import socket
import struct
import sys
import threading
import time
from http import client
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import ClassVar

import pytest

from radget.errors import AccessRefused, HostNotAllowed, RateLimited, SourceError
from radget.fetching import http, placement, transfer
from radget.sources import common
from radget.sources.common import FileFetcher


class Handler(BaseHTTPRequestHandler):
    seen: ClassVar[list[tuple[str, str | None, str | None]]] = []

    def do_GET(self):
        Handler.seen.append(
            (self.path, self.headers.get("Authorization"), self.headers.get("User-Agent"))
        )
        if self.path == "/redirect":
            self.send_response(302)
            self.send_header("Location", "/elsewhere")
            self.end_headers()
            return
        if self.path == "/away":
            self.away()
            return
        if self.path == "/other-scheme":  # the same host, over https instead of http
            self.send_response(302)
            self.send_header(
                "Location", f"https://127.0.0.1:{self.server.server_address[1]}/elsewhere"
            )
            self.end_headers()
            return
        if self.path == "/absolute":  # the same host, over http
            self.send_response(302)
            self.send_header(
                "Location", f"http://127.0.0.1:{self.server.server_address[1]}/elsewhere"
            )
            self.end_headers()
            return
        if self.path == "/refused":
            self.send_response(403)
            self.end_headers()
            return
        body = json.dumps({"path": self.path}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_HEAD(self):
        if self.path == "/away":
            self.away()
            return
        self.send_response(200)
        self.send_header("Content-Length", "7")
        self.end_headers()

    def away(self):
        """A redirect to this server under another host name (localhost instead of 127.0.0.1)."""
        self.send_response(302)
        self.send_header("Location", f"http://localhost:{self.server.server_address[1]}/elsewhere")
        self.end_headers()

    def log_message(self, *args):
        pass


@pytest.fixture
def server():
    Handler.seen = []
    srv = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=srv.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{srv.server_address[1]}"
    srv.shutdown()
    srv.server_close()


def test_authorization_is_not_forwarded_to_a_redirect_target(server):
    answer = http.get_json(
        f"{server}/redirect", headers={"Authorization": "Bearer not-a-real-token"}
    )
    assert answer == {"path": "/elsewhere"}
    (first, auth1, agent), (second, auth2, _) = Handler.seen
    assert (first, auth1) == ("/redirect", "Bearer not-a-real-token")
    assert (second, auth2) == ("/elsewhere", None)
    assert agent == f"radget/{http.user_agent().split('/', 1)[1]}"


def test_refusal_and_content_length(server):
    with pytest.raises(AccessRefused, match="HTTP 403"):
        http.get_json(f"{server}/refused", retries=1)
    assert http.content_length(f"{server}/x", retries=1) == 7


def test_status_follows_redirects_reports_errors_and_raises_without_an_answer(server):
    assert http.status(f"{server}/x") == 200
    assert http.status(f"{server}/redirect", "GET") == 200 and Handler.seen[-1][0] == "/elsewhere"
    assert http.status(f"{server}/refused", "GET") == 403
    assert http.get_text(f"{server}/q", params={"a": "1 2"}) == '{"path": "/q?a=1+2"}'
    with pytest.raises(SourceError):
        http.status("http://127.0.0.1:9/closed", timeout=2)


def _reads_0177_as_decimal() -> bool:
    try:
        return socket.getaddrinfo("0177.0.0.1", 80)[0][-1][0] != "127.0.0.1"
    except socket.gaierror:  # Windows has no such host, so nothing connects to it
        return False


# 0177.0.0.1 is this machine where the resolver reads the first part as octal, as Linux does. macOS
# reads it as 177.0.0.1, a public address, and would connect there.
OCTAL_LOOPBACK = pytest.param(
    "http://0177.0.0.1/",
    False,
    marks=pytest.mark.skipif(_reads_0177_as_decimal(), reason="this resolver reads 0177 as 177"),
)


@pytest.mark.parametrize(
    ("url", "ok"),
    [
        ("https://dataset.example/x", True),
        ("http://8.8.8.8/x", True),
        ("https://inside.example/x", False),  # a name that resolves to this machine
        ("https://half.example/x", False),  # one public address and one private one
        ("https://mapped.example/x", False),  # an IPv4-mapped IPv6 address of this machine
        ("https://nowhere.example/x", False),  # does not resolve
        ("http://127.1/", False),
        ("http://0x7f000001/", False),
        ("http://2130706433/", False),
        OCTAL_LOOPBACK,
        ("http://localhost./x", False),
        ("http://203.0.113.9/x", False),  # documentation range: not a public address
        ("http://10.1.2.3/x", False),
        ("http://169.254.169.254/latest", False),
        ("http://[::1]:8000/", False),
        ("http://[64:ff9b::8.8.8.8]/", True),  # NAT64: the IPv6 form of an IPv4 address
        ("http://[64:ff9b::127.0.0.1]/", False),
        ("http://[64:ff9b::a9fe:a9fe]/", False),  # 169.254.169.254
        ("http://[::10.1.2.3]/", False),  # IPv4-compatible
        ("http://[::127.0.0.1]/", False),
        ("ftp://dataset.example/x", False),
        ("https:///nohost", False),
        ("https://dataset.example:port/x", False),
    ],
)
def test_public_hosts_are_judged_by_every_address_they_resolve_to(monkeypatch, url, ok):
    resolve = socket.getaddrinfo
    names = {
        "dataset.example": ["8.8.4.4"],
        "inside.example": ["127.0.0.1"],
        "half.example": ["8.8.4.4", "10.0.0.7"],
        "mapped.example": ["::ffff:127.0.0.1"],
        "localhost.": ["::1"],  # as it resolves here: kept out of DNS
    }

    def fake(host, port, *args, **kwargs):
        if host in names:
            return [
                (socket.AF_INET, socket.SOCK_STREAM, 6, "", (a, port)) for a in names[host]
            ]  # family unread
        if host.endswith(".example"):
            raise socket.gaierror("no such name")
        return resolve(
            host, port, *args, **kwargs
        )  # numeric forms only: resolved without the network

    monkeypatch.setattr(http.socket, "getaddrinfo", fake)
    assert http.public(url) is ok


def test_public_only_asks_no_private_host_and_follows_no_redirect_to_one(server, monkeypatch):
    with pytest.raises(SourceError, match="not a public host"):
        http.status(f"{server}/x", "GET", public_only=True)  # the server is on 127.0.0.1
    assert Handler.seen == []
    monkeypatch.setattr(http, "public", lambda url: not url.endswith("/elsewhere"))
    monkeypatch.setattr(http, "public_address", lambda address: True)  # the server is on 127.0.0.1
    with pytest.raises(SourceError, match="not a public host"):
        http.status(f"{server}/redirect", "GET", public_only=True)
    assert [s[0] for s in Handler.seen] == ["/redirect"]
    assert http.status(f"{server}/x", "GET", public_only=True) == 200


@pytest.mark.parametrize("scheme", ["http", "https"])
def test_a_name_that_resolves_elsewhere_once_it_was_checked_is_not_asked(
    server, monkeypatch, scheme
):
    """A DNS answer that changes between the check and the connection (DNS rebinding)."""
    resolve = socket.getaddrinfo
    port = int(server.rsplit(":", 1)[1])
    answers = ["8.8.4.4"]  # what the check is told; the connection is told this machine

    def fake(host, asked, *args, **kwargs):
        if host == "rebind.example":
            return [
                (
                    socket.AF_INET,
                    socket.SOCK_STREAM,
                    6,
                    "",
                    (answers.pop(0) if answers else "127.0.0.1", asked),
                )
            ]
        return resolve(host, asked, *args, **kwargs)

    monkeypatch.setattr(http.socket, "getaddrinfo", fake)
    with pytest.raises(SourceError, match=r"rebind\.example.*127\.0\.0\.1 is not a public address"):
        http.status(f"{scheme}://rebind.example:{port}/x", "GET", public_only=True, timeout=5)
    assert not answers and Handler.seen == []


def test_no_redirect_from_https_to_http_is_followed(server, tmp_path, monkeypatch):
    class Unencrypted(
        client.HTTPConnection
    ):  # so that the local server can stand in for an https one
        def __init__(self, *args, context=None, **kwargs):
            super().__init__(*args, **kwargs)

    monkeypatch.setattr(client, "HTTPSConnection", Unencrypted)
    monkeypatch.setattr(
        "time.sleep", lambda _: pytest.fail("a refused redirect must not be retried")
    )
    https = server.replace("http://", "https://")
    for ask in (lambda url: http.download(url, tmp_path / "f"), http.get_text):
        with pytest.raises(HostNotAllowed, match="a redirect from https to http is not followed"):
            ask(f"{https}/absolute")
    assert {s[0] for s in Handler.seen} == {"/absolute"} and not (tmp_path / "f").exists()
    assert http.get_json(f"{https}/redirect") == {"path": "/elsewhere"}  # https to https is
    assert http.get_json(f"{server}/absolute") == {"path": "/elsewhere"}  # and http to http


def test_hosts_restrict_the_url_and_every_redirect(server, tmp_path, monkeypatch):
    monkeypatch.setattr("time.sleep", lambda _: pytest.fail("a refused host must not be retried"))
    here = ("127.0.0.1",)
    assert http.content_length(f"{server}/x", hosts=here) == 7
    assert (
        http.download(f"{server}/redirect", tmp_path / "same", hosts=here).bytes > 0
    )  # same host: followed
    with pytest.raises(HostNotAllowed, match="localhost"):
        http.content_length(f"{server}/away", hosts=here)
    with pytest.raises(HostNotAllowed, match="localhost"):
        http.download(f"{server}/away", tmp_path / "f", hosts=here)
    assert not (tmp_path / "f").exists()
    with pytest.raises(HostNotAllowed, match=r"127\.0\.0\.1"):
        http.content_length(f"{server}/x", hosts=("example.org",))
    assert http.content_length(
        f"{server}/away"
    )  # without hosts the redirect is followed, as before
    with pytest.raises(HostNotAllowed, match="from http to https is not followed"):
        http.download(f"{server}/other-scheme", tmp_path / "s", hosts=here)
    assert not (tmp_path / "s").exists()


def test_get_json_headers_gives_the_body_and_lower_case_header_names(server):
    body, headers = http.get_json_headers(f"{server}/x")
    assert body == {"path": "/x"} and headers["content-type"] == "application/json"


# --- resumed downloads and rate limits -------------------------------------------------------------------

DATA = bytes(range(256)) * 40  # 10,240 bytes


class Ranged(BaseHTTPRequestHandler):
    """Serves DATA at /file; the first answer is cut off halfway (mode 'drop'), and Range is honoured.

    mode 'data' serves other bytes, and 'headers' (ETag, Last-Modified) name their version, which If-Range asks for.
    """

    mode: ClassVar[dict[str, object]] = {}
    seen: ClassVar[list[str | None]] = []
    conditions: ClassVar[list[str | None]] = []  # the If-Range of each request
    hold: ClassVar[threading.Event] = (
        threading.Event()
    )  # a stalled answer waits on it (time.sleep is stubbed)

    def do_GET(self):
        rng = self.headers.get("Range")
        Ranged.seen.append(rng)
        condition = self.headers.get("If-Range")
        Ranged.conditions.append(condition)
        data, version = self.mode.get("data", DATA), self.mode.get("headers", {})
        if len(Ranged.seen) <= int(
            self.mode.get("reset", 0)
        ):  # as the GDC does to 13 to 45% of requests
            self.connection.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("ii", 1, 0))
            self.connection.close()
            self.wfile = io.BytesIO()  # nothing left to flush
            self.close_connection = True
            return
        if self.path == "/missing":
            self.send_response(404)
            self.end_headers()
            return
        if self.path == "/busy":
            if len(Ranged.seen) <= int(self.mode.get("busy", 1)):
                self.send_response(429)
                self.send_header("Retry-After", "7")
                self.end_headers()
                return
            body = b'{"ok": true}'
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        if condition is not None and condition not in version.values():
            rng = None  # the file is not the version asked for: all of it is sent
        start = int(rng.split("=")[1].rstrip("-")) if rng else 0
        if rng and start >= len(data):
            self.send_response(416)
            self.send_header("Content-Range", f"bytes */{len(data)}")
            self.end_headers()
            return
        if rng and self.mode.get("ranges", True):
            self.send_response(206)
            self.send_header("Content-Range", f"bytes {start}-{len(data) - 1}/{len(data)}")
            body = data[start:]
        else:
            self.send_response(200)
            body = data
        for name, value in version.items():
            self.send_header(name, value)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        if self.mode.get("drop") and len(Ranged.seen) == 1:
            self.wfile.write(body[: len(body) // 2])  # then the connection closes: cut off midway
            self.close_connection = True
            return
        if self.mode.get("stall") and len(Ranged.seen) == 1:
            self.wfile.write(body[: len(body) // 2])
            self.wfile.flush()
            Ranged.hold.wait(
                float(self.mode["stall"])
            )  # then nothing: the connection hangs, still open
            self.close_connection = True
            return
        self.wfile.write(body)

    def log_message(self, *args):
        pass


@pytest.fixture
def ranged(monkeypatch):
    waits = []
    monkeypatch.setattr(http.time, "sleep", waits.append)
    Ranged.seen, Ranged.conditions, Ranged.mode, Ranged.hold = [], [], {}, threading.Event()
    srv = ThreadingHTTPServer(("127.0.0.1", 0), Ranged)
    thread = threading.Thread(target=srv.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{srv.server_address[1]}", waits
    Ranged.hold.set()
    srv.shutdown()
    srv.server_close()


def test_a_download_cut_off_midway_resumes_from_where_it_stopped(ranged, tmp_path):
    url, _ = ranged
    Ranged.mode = {"drop": True}
    got = http.download(f"{url}/file", tmp_path / "f", retries=2, resume=True)
    assert (tmp_path / "f").read_bytes() == DATA and got.bytes == len(DATA)
    assert (
        got.md5 == hashlib.md5(DATA).hexdigest() and got.sha256 == hashlib.sha256(DATA).hexdigest()
    )
    assert Ranged.seen == [None, f"bytes={len(DATA) // 2}-"]
    assert Ranged.conditions == [None, None]  # the server named no version to ask for


MONDAY, TUESDAY = "Mon, 05 Jan 2026 00:00:00 GMT", "Tue, 06 Jan 2026 00:00:00 GMT"
VERSIONS = [  # (the headers of the first version, those of the second, what a resume of the first asks for)
    (
        {"ETag": '"one"', "Last-Modified": MONDAY},
        {"ETag": '"two"', "Last-Modified": MONDAY},
        '"one"',
    ),
    ({"Last-Modified": MONDAY}, {"Last-Modified": TUESDAY}, MONDAY),
    (
        {"ETag": 'W/"one"', "Last-Modified": MONDAY},
        {"ETag": 'W/"two"', "Last-Modified": TUESDAY},
        MONDAY,
    ),
]


@pytest.mark.parametrize(("first", "second", "asked"), VERSIONS)
def test_a_file_replaced_between_two_runs_is_never_mixed(ranged, tmp_path, first, second, asked):
    """Same URL, same size, no published checksum: only the version tells that the file is another one."""
    url, _ = ranged
    row = {**file_row(url), "md5": ""}
    fetcher, final = FileFetcher("r", resumable=True), tmp_path / row["relpath"]

    def place():
        return placement.place(row, tmp_path, fetcher, 1, threading.Event(), lambda *_: None)[0]

    Ranged.mode = {"drop": True, "headers": first}
    assert place() == "failed"
    kept = final.with_name(final.name + ".partial") / row["stored_name"]
    assert kept.read_bytes() == DATA[: len(DATA) // 2]
    replaced = DATA[::-1]
    Ranged.mode = {"data": replaced, "headers": second}
    assert place() == "ok"
    assert [p.read_bytes() for p in final.iterdir()] == [
        replaced
    ]  # all of the second, and no other file
    assert Ranged.seen[1:] == [f"bytes={len(DATA) // 2}-"] and Ranged.conditions[1:] == [asked]


@pytest.mark.parametrize(("version", "asked"), [(first, asked) for first, _, asked in VERSIONS])
def test_a_file_that_is_still_the_same_resumes(ranged, tmp_path, version, asked):
    url, _ = ranged
    Ranged.mode = {"drop": True, "headers": version}
    got = http.download(f"{url}/file", tmp_path / "f", retries=2, resume=True)
    assert got.bytes == len(DATA) and [p.read_bytes() for p in tmp_path.iterdir()] == [DATA]
    assert Ranged.seen == [None, f"bytes={len(DATA) // 2}-"] and Ranged.conditions == [None, asked]


def test_a_version_header_that_cannot_be_sent_back_is_not_kept(ranged, tmp_path):
    url, _ = ranged
    Ranged.mode = {"drop": True, "headers": {"ETag": '"caf\u00e9"'}}
    got = http.download(f"{url}/file", tmp_path / "f", retries=2, resume=True)
    assert got.bytes == len(DATA) and Ranged.conditions == [None, None]


@pytest.mark.parametrize("note", [b"\xff\xfe", b"\0" * 12], ids=["undecodable", "blank"])
def test_a_file_whose_version_note_a_crash_damaged_starts_over(ranged, tmp_path, note):
    """The crash may have damaged what was downloaded too, and no rerun could get past the note."""
    url, _ = ranged
    (tmp_path / "f").write_bytes(b"x" * 10)
    http.version_file(tmp_path / "f").write_bytes(note)
    got = http.download(f"{url}/file", tmp_path / "f", retries=1, resume=True)
    assert got.bytes == len(DATA) and [p.read_bytes() for p in tmp_path.iterdir()] == [DATA]
    assert Ranged.seen == [None] and Ranged.conditions == [None]


def test_no_error_of_a_signed_url_shows_it(tmp_path):
    """A URL that cannot be asked for is named in full by Python's own error: its query is a credential."""
    with pytest.raises(SourceError) as e:
        http.download(
            "https://host.example/PATIENT FAKE.tsv?Signature=SECRET",
            tmp_path / "f",
            retries=1,
            signed=True,
        )
    assert "host.example (path not shown): InvalidURL" in str(e.value)
    assert "SECRET" not in str(e.value) and "FAKE" not in str(e.value)


def test_without_resume_a_cut_off_download_starts_over(ranged, tmp_path):
    url, _ = ranged
    Ranged.mode = {"drop": True}
    assert http.download(f"{url}/file", tmp_path / "f", retries=2).bytes == len(DATA)
    assert Ranged.seen == [None, None]


def test_a_failed_download_removes_only_a_file_it_created(ranged, tmp_path):
    url, _ = ranged
    Ranged.mode = {"drop": True}
    with pytest.raises(SourceError):
        http.download(f"{url}/file", tmp_path / "made", retries=1)
    assert not (tmp_path / "made").exists()
    mine = tmp_path / "mine"
    mine.write_text("here before")
    with pytest.raises(SourceError, match="HTTP 404"):
        http.download(f"{url}/missing", mine, retries=2)
    assert mine.read_text() == "here before"


@pytest.mark.parametrize(("held", "mode"), [(b"x" * 100, {"ranges": False}), (DATA + b"extra", {})])
def test_a_resume_the_server_does_not_continue_starts_over(ranged, tmp_path, held, mode):
    url, _ = ranged
    Ranged.mode = mode  # it ignores Range (200), or the file held is already longer (416)
    (tmp_path / "f").write_bytes(held)
    got = http.download(f"{url}/file", tmp_path / "f", retries=2, resume=True)
    assert (tmp_path / "f").read_bytes() == DATA and got.md5 == hashlib.md5(DATA).hexdigest()


def test_rate_limits_are_waited_for_as_long_as_asked(ranged):
    url, waits = ranged
    Ranged.mode = {"busy": 2}
    assert http.get_json(f"{url}/busy", retries=3) == {"ok": True}
    assert waits == [7.0, 7.0]
    Ranged.seen, Ranged.mode = [], {"busy": 5}
    with pytest.raises(RateLimited) as e:
        http.get_json(f"{url}/busy", retries=2)
    assert e.value.retry_after == 7.0 and e.value.code == 429


def file_row(url, path="/file"):
    oid = "00000000-0000-4000-8000-000000000003"
    row = {
        "object_id": oid,
        "relpath": f"files/00/{oid}",
        "stored_name": f"{oid}.bin",
        "group": "files",
    }
    return row | {
        "bytes": str(len(DATA)),
        "md5": hashlib.md5(DATA).hexdigest(),
        "url": f"{url}{path}",
    }


def test_a_zenodo_style_fetch_resumes_inside_the_transfer_loop(ranged, tmp_path, monkeypatch):
    url, _ = ranged
    monkeypatch.setattr(transfer.time, "sleep", lambda s: None)
    Ranged.mode = {"drop": True}
    row = file_row(url)
    placed = []
    status, got, err = placement.place(
        row,
        tmp_path,
        FileFetcher("r", resumable=True),
        2,
        threading.Event(),
        lambda r, p: placed.append(p),
    )
    assert (status, err) == ("ok", "") and got.sha256 == hashlib.sha256(DATA).hexdigest()
    assert (tmp_path / row["relpath"] / row["stored_name"]).read_bytes() == DATA
    assert Ranged.seen == [None, f"bytes={len(DATA) // 2}-"]


def test_a_stalled_file_transfer_is_given_up_and_tried_again(ranged, tmp_path, monkeypatch):
    """A connection that sends nothing for STALL seconds is dropped and tried again, not waited on for 600 s."""
    url, _ = ranged
    monkeypatch.setattr(transfer.time, "sleep", lambda s: None)
    monkeypatch.setattr(common, "STALL", 0.3)
    Ranged.mode = {"stall": 1.5}
    row = file_row(url)
    began = time.monotonic()
    status, _, err = placement.place(
        row, tmp_path, FileFetcher("r", resumable=True), 2, threading.Event(), print
    )
    assert (status, err) == (
        "ok",
        "",
    ) and time.monotonic() - began < 1.2  # not the 1.5 s of the stall
    assert (tmp_path / row["relpath"] / row["stored_name"]).read_bytes() == DATA
    assert (
        len(Ranged.seen) == 2
    )  # the block in flight when it stalled is lost, so the file starts over


def test_a_reset_connection_is_tried_again_within_one_attempt(ranged, tmp_path):
    """The GDC resets many of its connections: one object attempt survives two resets in a row."""
    url, waits = ranged
    Ranged.mode = {"reset": 2}
    (tmp_path / "p").mkdir()
    placed = FileFetcher("r").fetch(file_row(url), tmp_path / "p")
    assert placed.bytes == len(DATA) and len(Ranged.seen) == 3 and len(waits) == 2


def test_a_missing_file_is_asked_for_once_per_attempt(ranged, tmp_path):
    url, waits = ranged
    (tmp_path / "p").mkdir()
    with pytest.raises(placement.TransferFailed, match="HTTP 404"):
        FileFetcher("r").fetch(file_row(url, "/missing"), tmp_path / "p")
    assert len(Ranged.seen) == 1 and waits == []


def test_a_signed_url_is_asked_for_once_per_attempt(ranged, tmp_path):
    """A source that signs each URL (PDC) gets a fresh one per attempt; a second connection could find it expired."""
    url, _ = ranged
    Ranged.mode = {"reset": 1}
    (tmp_path / "p").mkdir()
    reset = "forcibly closed" if sys.platform == "win32" else "reset"  # each system's words
    with pytest.raises(placement.TransferFailed, match=reset):
        FileFetcher("r", resolve=lambda row: row["url"]).fetch(file_row(url), tmp_path / "p")
    assert len(Ranged.seen) == 1
