"""The registered Zenodo records against the live Zenodo API (opt-in: RADGET_LIVE_ZENODO=1).

The other Zenodo tests use recorded answers (tests/fixtures/zenodo) and VERIFIED, both taken from the API
on 2026-11-17, so they cannot notice a record that changed since. This one asks Zenodo, one request per
record, nothing downloaded: a new version, a changed licence, or a removed or replaced file makes it fail.
Run it before a release and when a registered record is in doubt.
"""

import os

import pytest

from radget import registry
from radget.cohort import manifests
from radget.errors import AccessRefused
from radget.sources import zenodo
from tests.sources.test_zenodo import VERIFIED

live = pytest.mark.skipif(
    os.environ.get("RADGET_LIVE_ZENODO") != "1",
    reason="set RADGET_LIVE_ZENODO=1 to ask the live Zenodo API",
)


@live
@pytest.mark.parametrize("did", sorted(VERIFIED))
def test_a_registered_record_is_unchanged_on_zenodo(did, tmp_path):
    ds = registry.get(did)
    summary = zenodo.build_manifest(
        ds, tmp_path, groups=ds.group_names, shards=1, release=ds.accession
    )
    rows = {
        r["file_name"]: (r["group"], int(r["bytes"]), r["md5"])
        for r in manifests.rows(tmp_path, summary)
    }
    assert rows == VERIFIED[did]
    assert summary["latest_version"] is True, (
        f"{did}: Zenodo has a newer version of record {ds.accession}"
    )
    assert summary["record_licence"] and summary["record_licence"] in ds.licence


@live
def test_the_restricted_record_is_still_refused(tmp_path):
    ds = registry.get("rad_chestct")
    with pytest.raises(AccessRefused, match="restricted"):
        zenodo.build_manifest(ds, tmp_path, groups=ds.group_names, shards=1, release=ds.accession)
    assert not (tmp_path / "summary.json").exists()


def test_every_registered_zenodo_record_is_covered():  # offline: a new entry needs its VERIFIED files
    registered = {d.dataset_id for d in registry.load().values() if d.source == "zenodo"}
    assert registered == set(VERIFIED) | {"rad_chestct"}
