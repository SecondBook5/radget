"""Verification must not pass what it has not seen: empty folders, another pin, a release that was never listed."""

import hashlib
import textwrap

import pytest

from radget import api
from radget.api import sources as source_api
from radget.errors import RadgetError
from radget.fetching.verification import Expect, check
from tests import fake_index, registry_helpers
from tests.sources.test_companions import GEO_COMPANION, geo_http  # noqa: F401 - a fixture
from tests.sources.test_tcia_synapse_direct import zip_of


def test_an_empty_folder_is_missing_even_without_deep(tmp_path):
    (tmp_path / "series").mkdir()
    assert check(tmp_path / "series", Expect(files=2, bytes=10), deep=False)[0] == "missing"
    (tmp_path / "series" / "a.dcm").write_bytes(b"x")
    assert (
        check(tmp_path / "series", Expect(files=2, bytes=10), deep=False)[0] == "ok"
    )  # counts are for deep


def test_a_file_fetched_under_another_pin_does_not_pass(tmp_path):
    payload = tmp_path / "toy.zip"
    payload.write_bytes(zip_of({"a.txt": b"hello"}))
    how = {
        "download": True,
        "size": payload.stat().st_size,
        "file_name": "toy.zip",
        "root": tmp_path / "cohorts",
    }
    good = hashlib.sha256(payload.read_bytes()).hexdigest()
    assert source_api.direct(payload.as_uri(), sha256=good, verbose=False, **how)["verify"][
        "passed"
    ]
    other = source_api.direct(payload.as_uri(), sha256="0" * 64, verbose=False, **how)
    assert not other["verify"]["passed"]


def test_a_release_that_was_never_listed_cannot_pass(tmp_path, geo_http, monkeypatch):  # noqa: F811
    monkeypatch.setattr("time.sleep", lambda _: None)
    config = registry_helpers.write(
        tmp_path / "d.toml",
        tmp_path / "cohorts",
        registry_helpers.LUNGFAKE.replace(
            "[datasets.noncommercial]",
            textwrap.dedent(GEO_COMPANION) + "\n[datasets.noncommercial]",
        ),
    )
    with fake_index.fixed_provenance():
        api.download("lungfake", companions=True, images=False, config=config, verbose=False)
        assert api.verify("lungfake", config=config, images=False, verbose=False)["passed"]
        with pytest.raises(RadgetError, match="no manifest"):
            api.verify("lungfake", release="v1", config=config, verbose=False)
