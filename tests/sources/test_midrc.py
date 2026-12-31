"""The MIDRC source, against a stand-in HTTP layer that answers like data.midrc.org (checked live on 2026-12-07).

The token, index and download answers have the shape the live commons gave; every object id, file name, case
id and UID here is made up (object ids under dg.MD1R/fa4ef00d-..., UIDs under 1.2.3.4). Nothing is downloaded.
"""

import hashlib
import json
import re
import urllib.parse

import pytest

from radget import cli, provenance, registry
from radget.api import sources as source_api
from radget.cohort.layout import bucket
from radget.errors import AccessRefused, ConfigError, LicenceNotAccepted, RadgetError
from radget.fetching.placement import TransferFailed
from radget.sources import midrc
from tests.http_fakes import FakeHTTP
from tests.registry_helpers import write as write_registry

STORAGE = "https://open-data-midrc.s3.amazonaws.com"
SECRET = "fake-api-key-never-shown"


def oid(k):
    """A made-up MIDRC object id."""
    return f"dg.MD1R/fa4ef00d-aaaa-4bbb-8ccc-fa4ef00d{k:04x}"


def record(
    k, data, project="Open-R1", path="/programs/Open/projects/R1", modality="CT", licence=None
):
    """An index record of the shape guppy answers with, for an object holding data."""
    return {
        "object_id": oid(k),
        "file_name": f"FAKE-CASE-{k}/1.2.3.4.{k}/1.2.3.4.{k}.1.zip",
        "file_size": len(data),
        "md5sum": hashlib.md5(data).hexdigest(),
        "modality": modality,
        "series_description": "made-up chest series",
        "slice_thickness": 1.25,
        "project_id": project,
        "license": licence or [],
        "data_format": "DCM",
        "case_ids": [f"FAKE-CASE-{k}"],
        "study_uid": [f"1.2.3.4.{k}"],
        "series_uid": f"1.2.3.4.{k}.1",
        "auth_resource_path": path,
    }


class Commons:
    """data.midrc.org in miniature: tokens, the index, signed URLs and the storage host."""

    def __init__(self, monkeypatch, tmp_path, objects):
        self.fake = FakeHTTP().install(monkeypatch)
        self.records = {r["object_id"]: r for r, _ in objects}
        self.tokens = 0
        self.expired = set()  # tokens the download endpoint refuses (401)
        self.signed_host = STORAGE
        self.fake.post = self.post
        self.fake.get = self.get
        for r, data in objects:
            self.fake.files[self.url(r["object_id"])] = data
        creds = tmp_path / "midrc_credentials.json"
        creds.write_text(json.dumps({"api_key": SECRET, "key_id": "fake-key-id"}))
        monkeypatch.setenv(midrc.CREDENTIALS_VAR, str(creds))

    def url(self, object_id):
        return f"{self.signed_host}/{midrc.uuid_of(object_id)}?X-Amz-Signature=made-up"

    def post(self, url, payload, headers):
        if url == midrc.TOKEN_URL:
            assert payload == {"api_key": SECRET, "key_id": "fake-key-id"}
            self.tokens += 1
            return {"access_token": f"token-{self.tokens}"}
        assert url == midrc.GUPPY and headers["Authorization"].startswith("Bearer token-")
        ids = payload["variables"]["ids"]
        assert payload["variables"]["n"] == len(ids) and "object_id: $ids" in payload["query"]
        return {"data": {"data_file": [self.records[i] for i in ids if i in self.records]}}

    def get(self, url, params, headers):
        tok = headers["Authorization"].removeprefix("Bearer ")
        if tok in self.expired:
            raise AccessRefused(f"{url} refused access (HTTP 401)")
        object_id = urllib.parse.unquote(url.removeprefix(midrc.DOWNLOAD + "/"))
        if object_id not in self.records:
            raise RadgetError(f"{url}: HTTP 404")
        return {"url": self.url(object_id)}


DATA = {1: b"PK\x03\x04 made-up series one", 2: b"PK\x03\x04 made-up series two, longer"}


@pytest.fixture
def commons(monkeypatch, tmp_path):
    return Commons(monkeypatch, tmp_path, [(record(k, d), d) for k, d in DATA.items()])


def selection(tmp_path, ids, name="selection.csv", extra=""):
    path = tmp_path / name
    path.write_text("object_id,note\n" + "".join(f"{i},{extra}\n" for i in ids))
    return path


def written(tmp_path):
    """Every text file under tmp_path except the private manifest shards, and the credentials file."""
    out = []
    for p in tmp_path.rglob("*"):
        if (
            p.is_file()
            and not re.match(r"shard_\d+\.csv$", p.name)
            and p.name != "midrc_credentials.json"
        ):
            out.append(p.read_text(errors="ignore"))
    return "\n".join(out)


# --- the selection ------------------------------------------------------------------------------------


def test_a_selection_is_its_sorted_unique_object_ids(tmp_path):
    path = tmp_path / "s.csv"
    path.write_text(f"﻿object_id\n {oid(2)} \n{oid(1)}\n\n{oid(2)}\n", encoding="utf-8")
    assert midrc.read_selection(path) == [oid(1), oid(2)]
    reordered = selection(tmp_path, [oid(1), oid(2)], "other.csv", extra="kept for me")
    assert midrc.default_dataset_id(midrc.read_selection(reordered)) == midrc.default_dataset_id(
        [oid(2), oid(1)]
    )
    digest = hashlib.sha256(f"{oid(1)}\n{oid(2)}".encode()).hexdigest()
    assert midrc.default_dataset_id([oid(2), oid(1)]) == f"midrc_{digest[:12]}"


def test_a_malformed_selection_is_refused_by_line_number_never_by_value(tmp_path):
    path = tmp_path / "s.csv"
    path.write_text(f"object_id\n{oid(1)}\nFAKE-MRN-123\n{midrc.uuid_of(oid(2))}\n")
    with pytest.raises(ConfigError, match=r"2 object_id value\(s\) .* on line\(s\) 3, 4") as e:
        midrc.read_selection(path)
    assert "FAKE-MRN" not in str(e.value)
    (tmp_path / "t.csv").write_text("series\nx\n")
    with pytest.raises(ConfigError, match="no object_id column"):
        midrc.read_selection(tmp_path / "t.csv")
    (tmp_path / "u.csv").write_text("object_id\n\n")
    with pytest.raises(ConfigError, match="lists no object ids"):
        midrc.read_selection(tmp_path / "u.csv")
    with pytest.raises(ConfigError, match="no selection file"):
        midrc.read_selection(tmp_path / "missing.csv")


# --- credentials --------------------------------------------------------------------------------------


def test_credentials_come_from_the_environment_only_and_are_never_shown(monkeypatch, tmp_path):
    monkeypatch.delenv(midrc.CREDENTIALS_VAR, raising=False)
    with pytest.raises(AccessRefused, match="set MIDRC_CREDENTIALS"):
        midrc.credentials()
    bad = tmp_path / "bad.json"
    bad.write_text(json.dumps({"api_key": SECRET}))
    monkeypatch.setenv(midrc.CREDENTIALS_VAR, str(bad))
    with pytest.raises(ConfigError, match="no api_key and key_id") as e:
        midrc.credentials()
    assert SECRET not in str(e.value)
    bad.write_text("{ not json " + SECRET)
    with pytest.raises(ConfigError, match="cannot be read as JSON") as e:
        midrc.credentials()
    assert SECRET not in str(e.value)


def test_a_refused_key_says_to_make_a_new_one(monkeypatch, tmp_path, commons):
    def refuse(url, payload, headers):
        raise AccessRefused(f"{url} refused access (HTTP 401)")

    commons.fake.post = refuse
    with pytest.raises(AccessRefused, match="may have expired") as e:
        midrc.access_token()
    assert SECRET not in str(e.value)


# --- listing ------------------------------------------------------------------------------------------


def test_listing_shows_the_objects_without_file_names_case_ids_or_uids(tmp_path, commons):
    rows = source_api.midrc(selection(tmp_path, [oid(2), oid(1)]), json=True, verbose=False)
    assert [r["object_id"] for r in rows] == [oid(1), oid(2)]
    assert set(rows[0]) == {
        "object_id",
        "modality",
        "series_description",
        "slice_thickness",
        "file_size",
        "md5",
        "project_id",
        "licence",
    }
    assert (rows[0]["modality"], rows[0]["file_size"], rows[0]["md5"]) == ("CT", len(DATA[1]), True)
    assert (
        rows[0]["licence"] == midrc.LICENCE
    )  # the index states none: the data use agreement applies
    assert "FAKE-CASE" not in json.dumps(rows) and "1.2.3.4" not in json.dumps(rows)


def test_a_licence_the_index_states_is_kept(monkeypatch, tmp_path):
    rec = record(1, DATA[1], licence=["https://creativecommons.org/licenses/by-nc/4.0/"])
    Commons(monkeypatch, tmp_path, [(rec, DATA[1])])
    (row,) = source_api.midrc(selection(tmp_path, [oid(1)]), json=True, verbose=False)
    assert row["licence"] == "https://creativecommons.org/licenses/by-nc/4.0/"


def test_unknown_and_closed_objects_are_refused_by_object_id(monkeypatch, tmp_path):
    closed = record(3, b"x", project="Closed-X", path="/programs/Sequestered/projects/X")
    Commons(monkeypatch, tmp_path, [(record(1, DATA[1]), DATA[1]), (closed, b"x")])
    with pytest.raises(
        RadgetError, match=re.escape(f"1 object id(s) are not in MIDRC's index: {oid(9)}")
    ):
        source_api.midrc(selection(tmp_path, [oid(1), oid(9)]), json=True, verbose=False)
    with pytest.raises(
        AccessRefused,
        match=re.escape(
            f"not in MIDRC's open commons, and radget fetches open data only: {oid(3)}"
        ),
    ):
        source_api.midrc(
            selection(tmp_path, [oid(1), oid(3)]),
            download=True,
            accept_licence=True,
            root=tmp_path / "c",
            verbose=False,
        )
    assert not (tmp_path / "c").exists()


def test_a_record_without_md5_is_refused(monkeypatch, tmp_path):
    rec = {**record(1, DATA[1]), "md5sum": ""}
    Commons(monkeypatch, tmp_path, [(rec, DATA[1])])
    with pytest.raises(RadgetError, match="no size or MD5"):
        source_api.midrc(selection(tmp_path, [oid(1)]), json=True, verbose=False)


# --- download, end to end -----------------------------------------------------------------------------


def test_the_terms_are_confirmed_before_any_request(tmp_path, commons):
    with pytest.raises(LicenceNotAccepted, match="MIDRC Data Use Agreement") as e:
        source_api.midrc(
            selection(tmp_path, [oid(1)]), download=True, root=tmp_path / "c", verbose=False
        )
    assert "Non-Commercial Research Purposes" in e.value.terms and "re-identify" in e.value.terms
    assert commons.fake.calls == [] and not (tmp_path / "c").exists()


def test_download_lands_in_the_standard_layout_checked_and_recorded(tmp_path, commons):
    sel = selection(tmp_path, [oid(2), oid(1)])
    out = source_api.midrc(
        sel, download=True, accept_licence=True, root=tmp_path / "c", verbose=False
    )
    did = midrc.default_dataset_id([oid(1), oid(2)])
    assert (
        out["dataset"] == did
        and out["verify"]["passed"]
        and out["download"]["shards"][0]["ok"] == 2
    )
    for k, data in DATA.items():
        u = midrc.uuid_of(oid(k))
        stored = tmp_path / "c" / did / "images" / "ct" / bucket(u) / u / f"{u}.zip"
        assert stored.read_bytes() == data
    today = provenance.utc_date()
    mdir = tmp_path / "c" / did / "manifests" / "midrc" / today
    summary = json.loads((mdir / "summary.json").read_text())
    assert summary["release"] == today and "no numbered releases" in summary["release_note"]
    assert summary["selection_file_sha256"] == hashlib.sha256(sel.read_bytes()).hexdigest()
    assert summary["selection_objects"] == 2 and summary["objects"] == 2
    assert (
        summary["selection_object_ids_sha256"]
        == hashlib.sha256(f"{oid(1)}\n{oid(2)}".encode()).hexdigest()
    )
    assert summary["terms"] == midrc.TERMS and summary["projects"] == ["Open-R1"]
    shard = (mdir / "shard_000.csv").read_text()
    assert "FAKE-CASE-1" in shard and oid(1) in shard  # the private mapping lives in the shard only
    assert "FAKE-CASE" not in written(tmp_path / "c") and "1.2.3.4" not in written(tmp_path / "c")
    assert "FAKE-CASE" not in json.dumps(out) and "1.2.3.4" not in json.dumps(out)
    card = json.loads((tmp_path / "c" / did / "DATASET.json").read_text(encoding="utf-8"))
    assert card["source"] == "midrc" and card["licence"] == midrc.LICENCE
    assert card["licence_confirmations"][did]["terms"] == midrc.TERMS
    assert card["citation"].startswith(
        "The imaging and associated clinical data downloaded from MIDRC"
    )
    downloads = [c for c in commons.fake.calls if c[0] == "DOWNLOAD"]
    assert len(downloads) == 2 and all(c[1].startswith(STORAGE) for c in downloads)
    assert (
        commons.tokens == 2
    )  # one for the index, one for the transfers: never stored between runs
    again = source_api.midrc(
        sel, download=True, accept_licence=True, root=tmp_path / "c", verbose=False
    )
    assert again["manifest"]["reused"] is True and again["download"]["shards"][0]["skipped"] == 2


def test_another_selection_under_the_same_dataset_id_rebuilds_the_manifest(tmp_path, commons):
    kw = {
        "download": True,
        "accept_licence": True,
        "dataset_id": "my_midrc",
        "root": tmp_path / "c",
        "verbose": False,
    }
    first = source_api.midrc(selection(tmp_path, [oid(1)], "a.csv"), **kw)
    assert first["download"]["shards"][0]["ok"] == 1
    second = source_api.midrc(selection(tmp_path, [oid(1), oid(2)], "b.csv"), **kw)
    assert second["manifest"]["rebuilt_for_new_selection"] is True
    assert (second["download"]["shards"][0]["ok"], second["download"]["shards"][0]["skipped"]) == (
        1,
        1,
    )
    assert second["verify"]["passed"]


def test_an_expired_token_is_renewed_once(tmp_path, commons):
    signer = midrc.Signer()
    row = {"object_id": midrc.uuid_of(oid(1)), "midrc_object_id": oid(1)}
    assert signer(row) == commons.url(oid(1)) and commons.tokens == 1
    commons.expired.add("token-1")
    assert signer(row) == commons.url(oid(1)) and commons.tokens == 2
    commons.expired.add("token-2")
    commons.expired.add("token-3")
    with pytest.raises(AccessRefused):
        signer(row)


def test_a_file_whose_md5_differs_is_not_placed(tmp_path, commons):
    commons.fake.files[commons.url(oid(1))] = (
        b"PK\x03\x04 tampered series on"  # same size, other bytes
    )
    row = {
        "object_id": midrc.uuid_of(oid(1)),
        "midrc_object_id": oid(1),
        "stored_name": "o.zip",
        "group": "ct",
        "bytes": str(len(DATA[1])),
        "md5": hashlib.md5(DATA[1]).hexdigest(),
    }
    part = tmp_path / "p"
    part.mkdir()
    with pytest.raises(TransferFailed, match="md5 differs"):
        midrc.fetcher("2026-12-07", None).fetch(row, part)
    assert not (part / "o.zip").exists()


def test_a_signed_url_on_another_host_is_not_followed(tmp_path, commons):
    commons.signed_host = "https://elsewhere.example"
    row = {
        "object_id": midrc.uuid_of(oid(1)),
        "midrc_object_id": oid(1),
        "stored_name": "o.zip",
        "group": "ct",
    }
    with pytest.raises(TransferFailed, match="not allowed"):
        midrc.fetcher("2026-12-07", None).fetch({**row, "bytes": "1", "md5": ""}, tmp_path)


def test_the_command_line_lists_and_downloads(tmp_path, commons, capsys):
    sel = str(selection(tmp_path, [oid(1)]))
    assert cli.main(["midrc", sel, "-q"]) == 0
    assert json.loads(capsys.readouterr().out)[0]["object_id"] == oid(1)
    root = str(tmp_path / "c")
    assert (
        cli.main(["midrc", sel, "--download", "--root", root, "-q"]) == 2
    )  # no terminal: the terms are not asked
    assert "--accept-licence" in capsys.readouterr().err
    code = cli.main(
        [
            "midrc",
            sel,
            "-d",
            "--accept-licence",
            "--root",
            root,
            "--dataset-id",
            "pilot",
            "-w",
            "1",
            "--limit",
            "1",
            "-q",
        ]
    )
    printed = capsys.readouterr()
    assert code == 0 and json.loads(printed.out)["verify"]["passed"]
    assert SECRET not in printed.out + printed.err and "token-" not in printed.out + printed.err
    assert "FAKE-CASE" not in printed.out + printed.err


def test_a_midrc_dataset_is_never_registered(tmp_path):
    entry = """
[datasets.some_midrc]
title = "x"
summary = "x"
source = "midrc"
accession = "x"
modalities = ["CT"]
body_regions = []
licence = "x"
citation = "x"
download = ["ct"]
[datasets.some_midrc.groups]
ct = {}
"""
    config = write_registry(tmp_path / "d.toml", tmp_path / "cohorts", entry)
    with pytest.raises(ConfigError, match="a midrc dataset is a selection file"):
        registry.load(config)
    with pytest.raises(ConfigError, match="built from a selection file"):
        midrc.build_manifest(
            registry.get("nlst"), tmp_path, groups=["ct"], shards=1, release="2026-12-07"
        )


def test_only_the_last_suffix_of_a_file_name_is_kept():
    assert midrc.suffix("FAKE-CASE-1/1.2.3.4.1/1.2.3.4.1.1.zip") == ".zip"
    assert (
        midrc.suffix("FAKE-CASE-1/1.2.3.4.1/1.2.3.4.1.1") == ".zip"
    )  # a UID fragment never becomes a suffix
    assert midrc.suffix("") == ".zip"
