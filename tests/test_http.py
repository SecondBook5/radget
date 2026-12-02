"""radget.http against a local server: the user agent, refusals, no credentials on redirects, resumed downloads
and rate limits."""

import hashlib
import io
import json
import socket
import struct
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import ClassVar

import pytest

from radget import http, transfer
from radget.errors import AccessRefused, HostNotAllowed, RateLimited, SourceError
from radget.sources import common
from radget.sources.common import FileFetcher


class Handler(BaseHTTPRequestHandler):
    seen: ClassVar[list[tuple[str, str | None, str | None]]] = []

    def do_GET(self):
        Handler.seen.append((self.path, self.headers.get("Authorization"), self.headers.get("User-Agent")))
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
            self.send_header("Location", f"https://127.0.0.1:{self.server.server_address[1]}/elsewhere")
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
    answer = http.get_json(f"{server}/redirect", headers={"Authorization": "Bearer not-a-real-token"})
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
        ("http://0177.0.0.1/", False),
        ("http://localhost./x", False),
        ("http://203.0.113.9/x", False),  # documentation range: not a public address
        ("http://10.1.2.3/x", False),
        ("http://169.254.169.254/latest", False),
        ("http://[::1]:8000/", False),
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
            return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (a, port)) for a in names[host]]  # family unread
        if host.endswith(".example"):
            raise socket.gaierror("no such name")
        return resolve(host, port, *args, **kwargs)  # numeric forms only: resolved without the network

    monkeypatch.setattr(http.socket, "getaddrinfo", fake)
    assert http.public(url) is ok


def test_public_only_asks_no_private_host_and_follows_no_redirect_to_one(server, monkeypatch):
    with pytest.raises(SourceError, match="not a public host"):
        http.status(f"{server}/x", "GET", public_only=True)  # the server is on 127.0.0.1
    assert Handler.seen == []
    monkeypatch.setattr(http, "public", lambda url: not url.endswith("/elsewhere"))
    with pytest.raises(SourceError, match="not a public host"):
        http.status(f"{server}/redirect", "GET", public_only=True)
    assert [s[0] for s in Handler.seen] == ["/redirect"]
    assert http.status(f"{server}/x", "GET", public_only=True) == 200


def test_hosts_restrict_the_url_and_every_redirect(server, tmp_path, monkeypatch):
    monkeypatch.setattr("time.sleep", lambda _: pytest.fail("a refused host must not be retried"))
    here = ("127.0.0.1",)
    assert http.content_length(f"{server}/x", hosts=here) == 7
    assert http.download(f"{server}/redirect", tmp_path / "same", hosts=here).bytes > 0  # same host: followed
    with pytest.raises(HostNotAllowed, match="localhost"):
        http.content_length(f"{server}/away", hosts=here)
    with pytest.raises(HostNotAllowed, match="localhost"):
        http.download(f"{server}/away", tmp_path / "f", hosts=here)
    assert not (tmp_path / "f").exists()
    with pytest.raises(HostNotAllowed, match=r"127\.0\.0\.1"):
        http.content_length(f"{server}/x", hosts=("example.org",))
    assert http.content_length(f"{server}/away")  # without hosts the redirect is followed, as before
    with pytest.raises(HostNotAllowed, match="from http to https is not followed"):
        http.download(f"{server}/other-scheme", tmp_path / "s", hosts=here)
    assert not (tmp_path / "s").exists()


def test_get_json_headers_gives_the_body_and_lower_case_header_names(server):
    body, headers = http.get_json_headers(f"{server}/x")
    assert body == {"path": "/x"} and headers["content-type"] == "application/json"


# --- resumed downloads and rate limits -------------------------------------------------------------------

DATA = bytes(range(256)) * 40  # 10,240 bytes


class Ranged(BaseHTTPRequestHandler):
    """Serves DATA at /file; the first answer is cut off halfway (mode 'drop'), and Range is honoured."""

    mode: ClassVar[dict[str, object]] = {}
    seen: ClassVar[list[str | None]] = []
    hold: ClassVar[threading.Event] = threading.Event()  # a stalled answer waits on it (time.sleep is stubbed)

    def do_GET(self):
        rng = self.headers.get("Range")
        Ranged.seen.append(rng)
        if len(Ranged.seen) <= int(self.mode.get("reset", 0)):  # as the GDC does to 13 to 45% of requests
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
        start = int(rng.split("=")[1].rstrip("-")) if rng else 0
        if rng and start >= len(DATA):
            self.send_response(416)
            self.send_header("Content-Range", f"bytes */{len(DATA)}")
            self.end_headers()
            return
        if rng and self.mode.get("ranges", True):
            self.send_response(206)
            self.send_header("Content-Range", f"bytes {start}-{len(DATA) - 1}/{len(DATA)}")
            body = DATA[start:]
        else:
            self.send_response(200)
            body = DATA
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        if self.mode.get("drop") and len(Ranged.seen) == 1:
            self.wfile.write(body[: len(body) // 2])  # then the connection closes: cut off midway
            self.close_connection = True
            return
        if self.mode.get("stall") and len(Ranged.seen) == 1:
            self.wfile.write(body[: len(body) // 2])
            self.wfile.flush()
            Ranged.hold.wait(float(self.mode["stall"]))  # then nothing: the connection hangs, still open
            self.close_connection = True
            return
        self.wfile.write(body)

    def log_message(self, *args):
        pass


@pytest.fixture
def ranged(monkeypatch):
    waits = []
    monkeypatch.setattr(http.time, "sleep", waits.append)
    Ranged.seen, Ranged.mode, Ranged.hold = [], {}, threading.Event()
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
    assert got.md5 == hashlib.md5(DATA).hexdigest() and got.sha256 == hashlib.sha256(DATA).hexdigest()
    assert Ranged.seen == [None, f"bytes={len(DATA) // 2}-"]


def test_without_resume_a_cut_off_download_starts_over(ranged, tmp_path):
    url, _ = ranged
    Ranged.mode = {"drop": True}
    assert http.download(f"{url}/file", tmp_path / "f", retries=2).bytes == len(DATA)
    assert Ranged.seen == [None, None]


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
    row = {"object_id": oid, "relpath": f"files/00/{oid}", "stored_name": f"{oid}.bin", "group": "files"}
    return row | {"bytes": str(len(DATA)), "md5": hashlib.md5(DATA).hexdigest(), "url": f"{url}{path}"}


def test_a_zenodo_style_fetch_resumes_inside_the_transfer_loop(ranged, tmp_path, monkeypatch):
    url, _ = ranged
    monkeypatch.setattr(transfer.time, "sleep", lambda s: None)
    Ranged.mode = {"drop": True}
    row = file_row(url)
    placed = []
    status, got, err = transfer.place(
        row, tmp_path, FileFetcher("r", resumable=True), 2, threading.Event(), lambda r, p: placed.append(p)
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
    status, _, err = transfer.place(row, tmp_path, FileFetcher("r", resumable=True), 2, threading.Event(), print)
    assert (status, err) == ("ok", "") and time.monotonic() - began < 1.2  # not the 1.5 s of the stall
    assert (tmp_path / row["relpath"] / row["stored_name"]).read_bytes() == DATA
    assert len(Ranged.seen) == 2  # the block in flight when it stalled is lost, so the file starts over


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
    with pytest.raises(transfer.TransferFailed, match="HTTP 404"):
        FileFetcher("r").fetch(file_row(url, "/missing"), tmp_path / "p")
    assert len(Ranged.seen) == 1 and waits == []


def test_a_signed_url_is_asked_for_once_per_attempt(ranged, tmp_path):
    """A source that signs each URL (PDC) gets a fresh one per attempt; a second connection could find it expired."""
    url, _ = ranged
    Ranged.mode = {"reset": 1}
    (tmp_path / "p").mkdir()
    with pytest.raises(transfer.TransferFailed, match="reset"):
        FileFetcher("r", resolve=lambda row: row["url"]).fetch(file_row(url), tmp_path / "p")
    assert len(Ranged.seen) == 1
