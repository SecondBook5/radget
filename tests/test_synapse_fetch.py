"""The Synapse fetcher retries storage-host refusals of a pre-signed URL with a fresh URL."""

from pathlib import Path

import pytest

from radget.errors import AccessRefused
from radget.fetching.placement import TransferFailed
from radget.sources import synapse

ROW = {
    "object_id": "syn1",
    "file_handle_id": "7",
    "stored_name": "syn1.mha",
    "bytes": "3",
    "md5": "",
}


class _Got:
    bytes = 3
    md5 = ""
    sha256 = "abc"


@pytest.fixture
def fetcher(monkeypatch):
    monkeypatch.setattr(synapse.time, "sleep", lambda s: None)
    f = synapse.Fetcher.__new__(synapse.Fetcher)
    f._token = "t"
    f.release = "r"
    return f


def test_a_refused_presigned_url_is_retried_with_a_fresh_one(fetcher, monkeypatch, tmp_path: Path):
    urls = iter(["u1", "u2"])
    monkeypatch.setattr(synapse, "presigned_url", lambda *a: next(urls))
    calls = []

    def download(url, dest, retries, signed):
        calls.append(url)
        if url == "u1":
            raise AccessRefused("storage refused access (HTTP 403)")
        return _Got()

    monkeypatch.setattr(synapse.http, "download", download)
    placed = fetcher.fetch(ROW, tmp_path)
    assert calls == ["u1", "u2"] and placed.bytes == 3


def test_repeated_storage_refusals_fail_the_object_not_the_shard(
    fetcher, monkeypatch, tmp_path: Path
):
    monkeypatch.setattr(synapse, "presigned_url", lambda *a: "u")

    def download(url, dest, retries, signed):
        raise AccessRefused("storage refused access (HTTP 403)")

    monkeypatch.setattr(synapse.http, "download", download)
    with pytest.raises(TransferFailed):
        fetcher.fetch(ROW, tmp_path)


def test_a_refusal_from_synapse_itself_still_stops_the_shard(fetcher, monkeypatch, tmp_path: Path):
    def refused(*a):
        raise AccessRefused("Synapse refused syn1 (UNAUTHORIZED)")

    monkeypatch.setattr(synapse, "presigned_url", refused)
    with pytest.raises(AccessRefused):
        fetcher.fetch(ROW, tmp_path)
