"""The TCIA, Synapse and direct image sources, against a stand-in HTTP layer (nothing is downloaded)."""

import hashlib
import io
import json
import sys
import types
import uuid
import zipfile
from pathlib import Path

import pytest

from radget.api import sources as source_api
from radget.cohort import layout, manifests
from radget.errors import AccessRefused, RadgetError
from radget.fetching.placement import TransferFailed
from radget.registry import Archive, Dataset, Group
from radget.sources import direct, manual, synapse, tcia, tcia_nlst
from radget.sources.common import FileFetcher
from tests import fake_index
from tests.http_fakes import FakeHTTP


def dataset(source, accession, groups, download, **kw):
    base = {
        "dataset_id": f"toy_{source}",
        "title": "t",
        "summary": "s",
        "source": source,
        "accession": accession,
        "release": "",
        "modalities": ("CT",),
        "body_regions": ("chest",),
        "licence": "CC BY 4.0",
        "citation": "c",
        "dois": (),
        "papers": (),
        "catalog": (),
        "layout": "standard",
        "legacy": None,
        "groups": groups,
        "download": download,
        "shards": 1,
        "default_root": None,
    }
    return Dataset(**{**base, **kw})


def zip_of(files):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for name, data in files.items():
            z.writestr(name, data)
    return buf.getvalue()


# --- TCIA ---------------------------------------------------------------------------------------------

SERIES = [
    {
        "SeriesInstanceUID": "1.2.3.4.10",
        "StudyInstanceUID": "1.2.3.4.0.1",
        "PatientID": "FAKE-001",
        "Modality": "CT",
        "ImageCount": 2,
        "FileSize": 10,
        "LicenseName": "CC BY 4.0",
        "BodyPartExamined": "CHEST",
        "StudyDate": "2001-01-01",
    },
    {
        "SeriesInstanceUID": "1.2.3.4.11",
        "StudyInstanceUID": "1.2.3.4.0.1",
        "PatientID": "FAKE-001",
        "Modality": "SEG",
        "ImageCount": 1,
        "FileSize": 4,
        "LicenseName": "CC BY 4.0",
    },
]


@pytest.fixture
def tcia_http(monkeypatch):
    fake = FakeHTTP().install(monkeypatch)
    fake.get = lambda url, params, headers: SERIES if url.endswith("/getSeries") else []
    return fake


def test_tcia_manifest_uses_uuid5_folders_and_keeps_identifiers_private(tmp_path, tcia_http):
    ds = dataset(
        "tcia",
        "Toy Collection",
        (Group("ct", modalities=("CT",)), Group("seg", modalities=("SEG",))),
        ("ct", "seg"),
    )
    with fake_index.fixed_provenance():
        s = tcia.build_manifest(ds, tmp_path, groups=["ct", "seg"], shards=1, release="2026-01-02")
    assert tcia_http.calls[0][2] == {"Collection": "Toy Collection"}
    assert (s["objects"], s["files"], s["bytes"]) == (2, 3, 14)
    rows = list(manifests.rows(tmp_path, s))
    oid = str(uuid.uuid5(uuid.NAMESPACE_OID, "1.2.3.4.10"))
    ct = next(r for r in rows if r["group"] == "ct")
    assert ct["object_id"] == oid and ct["relpath"] == layout.object_relpath("ct", oid)
    assert "1.2.3.4.10" not in ct["relpath"] and ct["PatientID"] == "FAKE-001"
    assert "StudyDate" not in ct


def test_tcia_unlisted_modality_stops_the_build(tmp_path, tcia_http):
    ds = dataset("tcia", "Toy", (Group("ct", modalities=("CT",)),), ("ct",))
    with pytest.raises(RadgetError, match="SEG"):
        tcia.build_manifest(ds, tmp_path, groups=["ct"], shards=1, release="r")


def test_tcia_fetcher_checks_count_and_bytes(tmp_path, tcia_http):
    url = f"{tcia.BASE}/getImage?SeriesInstanceUID=1.2.3.4.10"
    tcia_http.files[url] = zip_of({"x/1-1.dcm": b"12345", "x/1-2.dcm": b"67890", "LICENSE": b"l"})
    row = {"object_id": "o", "url": url, "files": "2", "bytes": "10", "group": "ct"}
    part = tmp_path / "o.partial"
    part.mkdir()
    placed = tcia.Fetcher("r").fetch(row, part)
    assert (placed.files, placed.bytes) == (2, 10)
    assert sorted(p.name for p in part.iterdir()) == ["1-1.dcm", "1-2.dcm"]
    part2 = tmp_path / "p.partial"
    part2.mkdir()
    with pytest.raises(TransferFailed, match="zip has 2 files / 10 B"):
        tcia.Fetcher("r").fetch({**row, "bytes": "11"}, part2)


@pytest.mark.parametrize("second", [b"67890", b"678901234567890"])
def test_a_series_zip_with_two_members_of_one_name_fails(tmp_path, tcia_http, second):
    """Unpacked flat, the second would overwrite the first: the ZIP's count is right, the folder's is not."""
    url = f"{tcia.BASE}/getImage?SeriesInstanceUID=1.2.3.4.10"
    tcia_http.files[url] = zip_of({"a/1-1.dcm": b"12345", "b/1-1.dcm": second})
    row = {"object_id": "o", "url": url, "files": "2", "bytes": str(5 + len(second)), "group": "ct"}
    part = tmp_path / "o.partial"
    part.mkdir()
    with pytest.raises(TransferFailed, match=rf"1 files / {len(second)} B on disk") as e:
        tcia.Fetcher("r").fetch(row, part)
    assert not e.value.retry and "1-1" not in str(e.value)  # the same ZIP again would not help


def test_a_name_without_public_series_points_to_the_files_of_its_page(tcia_http):
    tcia_http.get = lambda url, params, headers: []
    with pytest.raises(
        RadgetError, match=r'no public series .*radget tcia "tcga-kirc-radiogenomics" --files'
    ):
        tcia.listing("tcga-kirc-radiogenomics")


def test_tcia_listing_has_counts_only(tcia_http):
    got = tcia.listing("Toy")
    assert [g["modality"] for g in got] == ["CT", "SEG"]
    assert not any("PatientID" in g for g in got)


def test_nlst_pinned_file_that_changed_is_kept_aside(tmp_path, monkeypatch):
    fake = FakeHTTP().install(monkeypatch)
    fake.files["https://example.invalid/a.csv"] = b"new content"
    pins = tmp_path / "pins.tsv"
    pins.write_text(
        "# c\nname\tbytes\tsha256\turl\tnote\n"
        f"a.csv\t3\t{hashlib.sha256(b'old').hexdigest()}\thttps://example.invalid/a.csv\tx\n"
    )
    out = tcia_nlst.fetch_nlst_extras(
        tmp_path / "dest", "v25", pins=pins, skip_series=True, log=lambda _: None
    )
    assert out["passed"] is False
    assert (tmp_path / "dest" / "tcia" / "files" / "a.csv.unexpected").exists()


# --- Synapse ------------------------------------------------------------------------------------------

FILES = {
    "syn100": ("vol_1.2.840.99.nii.gz", b"volume!"),
    "syn101": ("seg.mha", b"mask"),
    "syn102": ("seg.yml", b"y"),
}


@pytest.fixture
def syn(monkeypatch):
    monkeypatch.setenv("SYNAPSE_AUTH_TOKEN", "not-a-real-token")
    fake = FakeHTTP().install(monkeypatch)

    def post(url, payload, headers):
        assert headers["Authorization"] == "Bearer not-a-real-token"
        if url.endswith("/entity/children"):
            if payload["parentId"] == "syn1":
                if "nextPageToken" not in payload:
                    return {
                        "page": [
                            {
                                "id": "syn2",
                                "type": "org.sagebionetworks.repo.model.Folder",
                                "name": "f",
                            }
                        ],
                        "nextPageToken": "p2",
                    }
                return {
                    "page": [
                        {
                            "id": "syn100",
                            "type": "org.sagebionetworks.repo.model.FileEntity",
                            "name": FILES["syn100"][0],
                            "versionNumber": 3,
                        }
                    ]
                }
            return {
                "page": [
                    {
                        "id": i,
                        "type": "org.sagebionetworks.repo.model.FileEntity",
                        "name": FILES[i][0],
                        "versionNumber": 1,
                    }
                    for i in ("syn101", "syn102")
                ]
            }
        if url.endswith("/fileHandle/batch"):
            fh = payload["requestedFiles"][0]
            if fh["associateObjectId"] == "syn102":
                return {"requestedFiles": [{"failureCode": "UNAUTHORIZED"}]}
            return {
                "requestedFiles": [
                    {"preSignedURL": f"https://s3.example.invalid/{fh['associateObjectId']}"}
                ]
            }
        raise AssertionError(url)

    def get(url, params, headers):
        eid = url.split("/entity/")[1].split("/")[0]
        name, data = FILES[eid]
        return {
            "list": [
                {
                    "id": f"fh{eid}",
                    "contentSize": len(data),
                    "contentMd5": hashlib.md5(data).hexdigest(),
                    "fileName": name,
                },
                {"id": "prev", "isPreview": True},
            ]
        }

    fake.post, fake.get = post, get
    for eid, (_, data) in FILES.items():
        fake.files[f"https://s3.example.invalid/{eid}"] = data
    return fake


def syn_dataset(exts=((".nii.gz",), (".mha",), (".yml",))):
    groups = tuple(
        Group(n, parent="syn1", extensions=e)
        for n, e in zip(("volumes", "segs", "meta"), exts, strict=True)
    )
    return dataset("synapse", "syn1", groups, ("volumes", "segs", "meta"))


def test_synapse_token_is_required(tmp_path, monkeypatch):
    monkeypatch.delenv("SYNAPSE_AUTH_TOKEN", raising=False)
    with pytest.raises(AccessRefused, match="SYNAPSE_AUTH_TOKEN"):
        synapse.build_manifest(syn_dataset(), tmp_path, groups=["volumes"], shards=1, release="r")


def test_synapse_manifest_files_by_extension_under_synapse_ids(tmp_path, syn):
    with fake_index.fixed_provenance():
        s = synapse.build_manifest(
            syn_dataset(), tmp_path, groups=["volumes", "segs", "meta"], shards=1, release="r"
        )
    rows = {r["object_id"]: r for r in manifests.rows(tmp_path, s)}
    assert set(rows) == {"syn100", "syn101", "syn102"}
    assert rows["syn100"]["stored_name"] == "syn100.nii.gz" and rows["syn100"]["version"] == "3"
    assert (
        rows["syn100"]["file_name"] == FILES["syn100"][0]
    )  # the original name stays in the private manifest
    assert "1.2.840" not in rows["syn100"]["relpath"]
    assert not any(
        "not-a-real-token" in json.dumps(c) for c in syn.calls if c[0] != "POST" and c[0] != "GET"
    )


def test_synapse_unknown_extension_is_named_but_not_the_file(tmp_path, syn):
    with pytest.raises(RadgetError) as e:
        synapse.build_manifest(
            syn_dataset(((".nii.gz",), (".mha",), (".json",))),
            tmp_path,
            groups=["volumes"],
            shards=1,
            release="r",
        )
    assert ".yml" in str(e.value) and "seg.yml" not in str(e.value)


def test_synapse_extensions_choose_files_from_a_folder_that_holds_others(
    tmp_path, syn, monkeypatch
):
    said: list[str] = []
    monkeypatch.setattr(source_api, "log", said.append)
    got = source_api.synapse(
        "syn1", download=True, extensions=".NII.gz, .mha", root=tmp_path, verbose=False
    )
    assert got["download"]["shards"][0]["ok"] == 2 and got["verify"]["passed"]
    assert got["manifest"]["objects"] == 2 and got["manifest"]["files_left_out"] == 1
    assert "1 file(s) under syn1 have another extension and are left out" in said
    assert "seg.yml" not in json.dumps(got) and not any("seg.yml" in line for line in said)
    with (
        fake_index.fixed_provenance()
    ):  # a registered dataset's groups not asked for are counted too
        s = synapse.build_manifest(
            syn_dataset(), tmp_path / "m", groups=["segs"], shards=1, release="r"
        )
    assert (s["objects"], s["files_left_out"]) == (1, 2)


def test_synapse_fetch_checks_md5_and_refusal(tmp_path, syn):
    f = synapse.Fetcher("r")
    data = FILES["syn101"][1]
    row = {
        "object_id": "syn101",
        "file_handle_id": "fh",
        "stored_name": "syn101.mha",
        "bytes": str(len(data)),
        "md5": hashlib.md5(data).hexdigest(),
        "group": "segs",
    }
    part = tmp_path / "a"
    part.mkdir()
    assert f.fetch(row, part).bytes == len(data)
    with pytest.raises(TransferFailed, match="md5 differs"):
        f.fetch({**row, "md5": "0" * 32}, part)
    with pytest.raises(AccessRefused, match="conditions for use"):
        f.fetch({**row, "object_id": "syn102"}, part)


# --- direct -------------------------------------------------------------------------------------------


def test_direct_manifest_and_fetch_against_the_pin(tmp_path, monkeypatch):
    data = b"archive bytes"
    a = Archive(
        "toy.zip",
        hashlib.sha256(data).hexdigest(),
        len(data),
        url="https://example.invalid/toy.zip",
    )
    ds = dataset("direct", "toy", (Group("archive"),), ("archive",), archive=a)
    with fake_index.fixed_provenance():
        s = direct.build_manifest(
            ds, tmp_path / "m", groups=["archive"], shards=1, release="sha256-x"
        )
    r = next(iter(manifests.rows(tmp_path / "m", s)))
    assert r["object_id"] == str(uuid.uuid5(uuid.NAMESPACE_URL, a.url)) and r["sha256"] == a.sha256
    fake = FakeHTTP().install(monkeypatch)
    fake.files[a.url] = data
    part = tmp_path / "p"
    part.mkdir()
    assert direct.Fetcher("x").fetch(r, part).sha256 == a.sha256
    fake.files[a.url] = b"archive bytez"
    with pytest.raises(TransferFailed, match="sha256 differs"):
        direct.Fetcher("x").fetch(r, part)


@pytest.mark.parametrize(
    "name",
    [
        "../../outside.txt",
        "/nowhere/outside.txt",
        "a/b.zip",
        "a\\b.zip",
        ".bashrc",
        ".",
        "..",
        "a\0b.zip",
        "a\nb.zip",
    ],
)
def test_a_direct_download_takes_one_plain_file_name(tmp_path, name):
    """A name that is a path would have written the file there, and removed what is there when the transfer failed."""
    payload = tmp_path / "toy.zip"
    payload.write_bytes(b"bytes")
    for url in (payload.as_uri(), (tmp_path / "missing.zip").as_uri()):
        with pytest.raises(RadgetError, match="plain file name"):
            source_api.direct(
                url, True, "0" * 64, 5, name, dataset_id="toy", root=tmp_path / "c", verbose=False
            )
    assert sorted(p.name for p in tmp_path.iterdir()) == ["toy.zip"]  # no folder, no file


@pytest.mark.parametrize("name", ["../victim.txt", "{absolute}", "..", ""])
def test_a_fetcher_writes_only_in_its_part_folder(tmp_path, monkeypatch, name):
    """Whatever a manifest's stored_name says: the registry and the sources refuse such names before."""
    victim = tmp_path / "victim.txt"
    victim.write_text("keep me")
    fake = FakeHTTP().install(monkeypatch)
    fake.files["https://example.invalid/f"] = b"other"
    monkeypatch.setattr(synapse, "token", lambda: "not-a-real-token")
    monkeypatch.setattr(synapse, "presigned_url", lambda *_: "https://example.invalid/f")
    part = tmp_path / "part"
    part.mkdir()
    local = manual.inspect(victim)
    row = {
        "object_id": "o",
        "url": "https://example.invalid/f",
        "stored_name": name.format(absolute=victim),
    }
    row |= {"bytes": "5", "md5": "", "sha256": "", "group": "g", "file_handle_id": "h"}
    for fetcher in (
        FileFetcher("r"),
        direct.Fetcher("r"),
        synapse.Fetcher("r"),
        manual.Fetcher("r", local),
    ):
        with pytest.raises(TransferFailed, match="not a plain file name") as e:
            fetcher.fetch(row, part)
        assert not e.value.retry
    assert victim.read_text() == "keep me" and not list(part.iterdir())


def test_direct_google_drive_uses_gdown(tmp_path, monkeypatch):
    seen = {}

    def download(id, output, quiet):  # gdown's own argument names
        seen["id"] = id
        Path(output).write_bytes(b"drive")
        return output

    monkeypatch.setitem(sys.modules, "gdown", types.SimpleNamespace(download=download))
    row = {
        "object_id": "o",
        "url": direct.DRIVE_URL.format(id="abc"),
        "stored_name": "c.zip",
        "bytes": "5",
        "sha256": hashlib.sha256(b"drive").hexdigest(),
        "group": "archive",
    }
    part = tmp_path / "p"
    part.mkdir()
    assert direct.Fetcher("x").fetch(row, part).bytes == 5 and seen["id"] == "abc"


def test_direct_drive_errors_are_transfer_failures_and_a_changed_file_is_not_retried(
    tmp_path, monkeypatch
):
    class QuotaExceeded(Exception):  # gdown raises its own exception types
        pass

    def refuse(id, output, quiet):
        raise QuotaExceeded("too many users have viewed or downloaded this file")

    monkeypatch.setitem(sys.modules, "gdown", types.SimpleNamespace(download=refuse))
    row = {
        "object_id": "o",
        "url": direct.DRIVE_URL.format(id="abc"),
        "stored_name": "c.zip",
        "group": "archive",
    }
    part = tmp_path / "p"
    part.mkdir()
    with pytest.raises(TransferFailed, match="QuotaExceeded") as e:
        direct.Fetcher("x").fetch({**row, "bytes": "5", "sha256": "0" * 64}, part)
    assert e.value.retry

    def deliver(id, output, quiet):
        Path(output).write_bytes(b"drive")
        return output

    monkeypatch.setitem(sys.modules, "gdown", types.SimpleNamespace(download=deliver))
    with pytest.raises(TransferFailed, match="bytes=5/6") as e:  # cut off: retried
        direct.Fetcher("x").fetch({**row, "bytes": "6", "sha256": "0" * 64}, part)
    assert e.value.retry
    with pytest.raises(
        TransferFailed, match="sha256 differs"
    ) as e:  # a different file: not retried
        direct.Fetcher("x").fetch({**row, "bytes": "5", "sha256": "0" * 64}, part)
    assert not e.value.retry


def test_direct_download_end_to_end_from_a_local_file(tmp_path):
    payload = tmp_path / "toy.zip"
    payload.write_bytes(zip_of({"a.txt": b"hello"}))
    sha = hashlib.sha256(payload.read_bytes()).hexdigest()
    out = source_api.direct(
        payload.as_uri(),
        download=True,
        sha256=sha,
        size=payload.stat().st_size,
        file_name="toy.zip",
        root=tmp_path / "cohorts",
        verbose=False,
    )
    assert out["verify"]["passed"]
    ds_dir = tmp_path / "cohorts" / "direct_toy_zip"
    assert sorted(p.name for p in ds_dir.iterdir()) == ["DATASET.json", "images", "manifests"]
    stored = list((ds_dir / "images").glob("archive/*/*/toy.zip"))
    assert len(stored) == 1 and stored[0].read_bytes() == payload.read_bytes()
    again = source_api.direct(
        payload.as_uri(),
        download=True,
        sha256=sha,
        size=payload.stat().st_size,
        file_name="toy.zip",
        root=tmp_path / "cohorts",
        verbose=False,
    )
    assert again["download"]["shards"][0]["skipped"] == 1
    with pytest.raises(RadgetError, match="pinned"):
        source_api.direct(payload.as_uri(), download=True, verbose=False)
