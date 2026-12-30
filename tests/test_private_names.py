"""Published file names that can carry identifiers stay in the private files: never in a message, log or result."""

import hashlib
import io
import json
import zipfile

import pytest

from radget import api
from radget.cohort import dataset_manifests, manifests
from radget.errors import AccessRefused, IntegrityError, RadgetError
from radget.fetching import http, placement
from radget.registry import COMPANION_SOURCES, IMAGE_SOURCES, Group
from radget.sources import synapse, tcia
from radget.sources.common import FileFetcher
from tests import stand_in
from tests.sources.test_tcia_synapse_direct import dataset

NAMES = {"syn1": "FAKE-PATIENT-0001_1.2.3.4.1.zip", "syn2": "FAKE-PATIENT-0002_1.2.3.4.2.zip"}
PRIVATE = ("FAKE-PATIENT", "1.2.3.4")


def private(text):
    return [p for p in PRIVATE if p in str(text)]


def packed(member="FAKE-PATIENT-0001/a.txt", data=b"hello"):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr(member, data)
    return buf.getvalue()


DATA = {"syn1": packed(), "syn2": packed(data=b"other")}  # of one size


@pytest.fixture
def ds(tmp_path):
    """A Synapse dataset of two ZIP archives, listed in a manifest, none downloaded."""
    made = dataset(
        "synapse",
        "syn100",
        (Group("files", parent="syn100"),),
        ("files",),
        default_root=tmp_path / "cohorts",
    )
    _, paths = dataset_manifests.resolve(made)
    rows = [
        {
            "object_id": oid,
            "relpath": f"files/{oid[:2]}/{oid}",
            "stored_name": f"{oid}.zip",
            "group": "files",
            "files": 1,
            "bytes": len(data),
            "md5": hashlib.md5(data).hexdigest(),
            "file_name": NAMES[oid],
        }
        for oid, data in DATA.items()
    ]
    info = {
        "dataset": made.dataset_id,
        "source": "synapse",
        "release": "2026-01-02",
        "created_utc": "2026-01-02",
    }
    columns = [*manifests.COLUMNS, "file_name"]
    manifests.build(
        paths.manifest_dir("synapse", "2026-01-02"), rows, shards=1, summary=info, columns=columns
    )
    return made


def copy_of(tmp_path, oid, data=None):
    """The file as the owner may have it: under its published name."""
    path = tmp_path / NAMES[oid]
    path.write_bytes(DATA[oid] if data is None else data)
    return path


def test_every_source_says_whether_its_file_names_are_public():
    public = {
        s
        for s in IMAGE_SOURCES + COMPANION_SOURCES
        if dataset_manifests.source_module(s).PUBLIC_NAMES
    }
    assert public == {"zenodo", "direct", "tcia_files", "manual", "hosted"}


def test_an_import_that_does_not_match_names_the_objects_by_id(ds, tmp_path):
    wrong = copy_of(tmp_path, "syn1", b"x" * len(DATA["syn1"]))
    with pytest.raises(IntegrityError, match=r"the file has the size of \['syn1', 'syn2'\]") as e:
        api.import_(ds, wrong, verbose=False)
    assert not private(e.value)
    with pytest.raises(IntegrityError, match="differs from the expected") as e:
        api.import_(ds, wrong, expect_sha256="0" * 64, verbose=False)
    assert not private(e.value)
    with pytest.raises(RadgetError, match=r"^the file is none of toy_synapse's files") as e:
        api.import_(ds, copy_of(tmp_path, "syn1", b"x"), verbose=False)
    assert not private(e.value)


def test_an_import_and_an_unpack_name_the_object_by_id(ds, tmp_path, capsys):
    with pytest.raises(RadgetError, match=r"holds \['syn1', 'syn2'\]") as e:
        api.unpack(ds, tmp_path / "out")
    assert "--file-name" in str(e.value) and not private(e.value)
    with pytest.raises(RadgetError, match="syn2 is not downloaded yet") as e:
        api.unpack(ds, tmp_path / "out", file_name="syn2")
    assert not private(e.value)
    with pytest.raises(
        RadgetError, match=r"no archive by that name; it lists \['syn1', 'syn2'\]"
    ) as e:
        api.unpack(ds, tmp_path / "out", file_name="FAKE-PATIENT-0009.zip")
    assert not private(e.value)
    for oid in DATA:
        got = api.import_(ds, copy_of(tmp_path, oid))
        assert got["verify"]["passed"] and got["object_id"] == oid and not private(json.dumps(got))
    got = api.unpack(
        ds, tmp_path / "one", file_name=NAMES["syn1"]
    )  # by its published name, or by its id
    also = api.unpack(ds, tmp_path / "two", file_name="syn2")
    assert (got["object_id"], also["object_id"]) == ("syn1", "syn2")
    assert not private(json.dumps([got, also])) and not private(capsys.readouterr().err)
    listing = tmp_path / "one" / "UNPACKED.json"  # private: the names are kept there
    assert json.loads(listing.read_text())["file_name"] == NAMES["syn1"]
    assert stand_in.has_mode(listing, 0o600)


def test_an_archive_that_cannot_be_unpacked_is_named_by_its_id(ds, tmp_path, monkeypatch):
    for oid in DATA:
        api.import_(ds, copy_of(tmp_path, oid), verbose=False)
    monkeypatch.setattr("radget.cohort.extract.zipfile.is_zipfile", lambda _: False)
    with pytest.raises(RadgetError, match=r"syn1 is not a ZIP archive") as e:
        api.unpack(ds, tmp_path / "out", file_name="syn1", verbose=False)
    assert not private(e.value)
    monkeypatch.setattr(
        "radget.cohort.archives.check", lambda *a, **kw: ("mismatch", "md5 differs")
    )
    with pytest.raises(IntegrityError, match="syn1 does not check out") as e:
        api.unpack(ds, tmp_path / "out", file_name="syn1", verbose=False)
    assert not private(e.value)


SIGNED = f"https://storage.example.invalid/bucket/{NAMES['syn1']}?X-Signature=not-a-real-one"


@pytest.mark.parametrize("status", [404, 403])
def test_a_signed_url_that_fails_is_not_shown(tmp_path, monkeypatch, status):
    """Its path can end in the published name (Synapse, the PDC)."""

    def refuse(req, *args, **kwargs):
        raise http.urllib.error.HTTPError(req.full_url, status, "no", None, None)

    monkeypatch.setattr(
        http.urllib.request.OpenerDirector, "open", lambda self, *args, **kw: refuse(*args, **kw)
    )
    monkeypatch.setattr("time.sleep", lambda _: None)
    monkeypatch.setattr(synapse, "token", lambda: "not-a-real-token")
    monkeypatch.setattr(synapse, "presigned_url", lambda *_: SIGNED)
    row = {
        "object_id": "syn1",
        "stored_name": "syn1.zip",
        "bytes": "5",
        "md5": "",
        "file_handle_id": "h",
    }
    for fetcher in (FileFetcher("r", resolve=lambda _: SIGNED), synapse.Fetcher("r")):
        with pytest.raises((placement.TransferFailed, AccessRefused)) as e:
            fetcher.fetch(row, tmp_path)
        assert "storage.example.invalid" in str(e.value) and not private(e.value)
        assert "X-Signature" not in str(e.value)


@pytest.mark.parametrize(
    "error",
    [
        OSError(28, "No space left", "FAKE-PATIENT-0001.dcm"),
        RuntimeError("File 'FAKE-PATIENT' is encrypted"),
    ],
)
def test_a_tcia_series_that_cannot_be_unpacked_names_no_member(tmp_path, monkeypatch, error):
    def fail(*_):
        raise error

    monkeypatch.setattr(tcia.http, "download", lambda *a, **kw: None)
    monkeypatch.setattr(tcia, "extract_series", fail)
    with pytest.raises(placement.TransferFailed) as e:
        tcia.Fetcher("r").fetch(
            {"url": "https://example.invalid", "files": "1", "bytes": "1"}, tmp_path
        )
    assert not private(e.value)


def test_a_synapse_file_that_fits_no_group_is_named_by_its_file_type(tmp_path, monkeypatch):
    """Whatever follows the last dot of a name is not always its type."""
    monkeypatch.setattr(synapse, "token", lambda: "not-a-real-token")
    monkeypatch.setattr(
        synapse, "files_under", lambda *_: [{"id": "syn1", "name": "scan.FAKE-PATIENT-0001"}]
    )
    made = dataset(
        "synapse", "syn100", (Group("files", parent="syn100", extensions=(".mha",)),), ("files",)
    )
    with pytest.raises(RadgetError, match="fit no group") as e:
        synapse.build_manifest(made, tmp_path / "m", groups=["files"], shards=1, release="r")
    assert not private(e.value) and "(none)" in str(e.value)
