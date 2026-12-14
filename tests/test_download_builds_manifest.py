"""`radget download` on a dataset that has no manifest yet: it builds one first, except in an array task."""

import pytest

from radget import api
from radget.errors import LicenceNotAccepted, RadgetError
from tests.http_fakes import FakeHTTP
from tests.sources.test_zenodo import serve, tiny_record, tiny_registry


@pytest.fixture
def zenodo_http(monkeypatch):
    rec, served = tiny_record()
    fake = serve(FakeHTTP().install(monkeypatch), {"900001": rec})
    fake.files.update(served)
    return fake


def manifests_of(tmp_path):
    return sorted((tmp_path / "cohorts").glob("tiny_zenodo/manifests/*/*/summary.json"))


def test_download_builds_the_manifest_it_lacks(tmp_path, zenodo_http):
    config = tiny_registry(tmp_path)
    got = api.download("tiny_zenodo", config=config, verbose=False)
    assert got["images"]["shards"][0]["ok"] == 2
    assert [p.parent.name for p in manifests_of(tmp_path)] == ["900001"]
    assert api.verify("tiny_zenodo", deep=True, config=config, verbose=False)["passed"]


def test_download_leaves_a_built_manifest_alone(tmp_path, zenodo_http):
    config = tiny_registry(tmp_path)
    api.manifest("tiny_zenodo", config=config, verbose=False)
    before = manifests_of(tmp_path)[0].read_bytes()
    api.download("tiny_zenodo", config=config, verbose=False)
    assert manifests_of(tmp_path)[0].read_bytes() == before


def test_one_array_task_never_builds_the_manifest(tmp_path, zenodo_http):
    """The tasks of an array start together and would write the same files."""
    config = tiny_registry(tmp_path)
    with pytest.raises(RadgetError, match="radget manifest"):
        api.download("tiny_zenodo", shard=0, config=config, verbose=False)
    assert manifests_of(tmp_path) == [] and zenodo_http.calls == []


def test_a_named_release_is_not_built(tmp_path, zenodo_http):
    """A release asked for by name is one already listed: today's listing must not be filed under it."""
    config = tiny_registry(tmp_path)
    with pytest.raises(RadgetError, match="radget manifest"):
        api.download("tiny_zenodo", release="900000", config=config, verbose=False)
    assert manifests_of(tmp_path) == [] and zenodo_http.calls == []


def test_nothing_is_built_before_the_terms_are_confirmed(tmp_path, monkeypatch):
    rec, served = tiny_record(licence="cc-by-nc-4.0")
    fake = serve(FakeHTTP().install(monkeypatch), {"900001": rec})
    fake.files.update(served)
    config = tiny_registry(
        tmp_path, licence="CC BY-NC 4.0 (cc-by-nc-4.0)", confirm="non-commercial use only"
    )
    with pytest.raises(LicenceNotAccepted):
        api.download("tiny_zenodo", config=config, verbose=False)
    assert manifests_of(tmp_path) == [] and fake.calls == []
    api.download("tiny_zenodo", accept_licence=True, config=config, verbose=False)
    assert len(manifests_of(tmp_path)) == 1


def test_the_size_is_said_before_the_first_byte(tmp_path, zenodo_http, caplog):
    """radget manifest was where a user saw how big a dataset is; building it for them must still say so."""
    api.download("tiny_zenodo", config=tiny_registry(tmp_path), verbose=True)
    said = caplog.messages
    size = next(i for i, message in enumerate(said) if " objects, " in message)
    fetched = next(i for i, message in enumerate(said) if message.startswith("done:"))
    assert "2 objects, " in said[size] and " GB, " in said[size] and size < fetched
