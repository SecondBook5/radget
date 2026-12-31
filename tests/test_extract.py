"""`radget unpack`: checked archives only, into a new empty folder, refusing anything that could escape it."""

import json
import stat
import sys
import zipfile

import pytest

from radget import api
from radget.cohort import extract
from radget.errors import IntegrityError, RadgetError
from tests import stand_in
from tests.sources.test_manual import config_with, make_zip

MEMBERS = {
    "case_a/": b"",
    "case_a/labels.nii.gz": b"mask a",
    "case_b/labels.nii.gz": b"mask b",
    "stations.csv": b"s",
}


@pytest.fixture
def imported(tmp_path):
    """A dataset whose manual companion holds a ZIP archive; returns its registry file."""
    config = config_with(tmp_path)
    archive = make_zip(tmp_path / "Fake_Annotations.zip", MEMBERS)
    api.import_("lungfake", archive, config=config, verbose=False)
    return config


def test_unpack_extracts_into_a_new_folder_and_lists_privately(tmp_path, imported):
    dest = tmp_path / "work" / "annotations"
    out = api.unpack("lungfake", dest, config=imported, verbose=False)
    assert (out["members"], out["files"], out["folders"]) == (4, 3, 1)
    assert (dest / "case_b" / "labels.nii.gz").read_bytes() == b"mask b"
    assert not (dest / "stations.csv").stat().st_mode & stat.S_IXUSR
    listing = dest / extract.LISTING
    assert stand_in.has_mode(listing, 0o600)
    record = json.loads(listing.read_text())
    assert record["schema"] == "radget.unpack/1" and record["file_name"] == "Fake_Annotations.zip"
    assert {m["name"] for m in record["listing"]} == {n for n in MEMBERS if not n.endswith("/")}
    assert "case_a" not in json.dumps(out)  # member names stay in the private listing
    assert not (tmp_path / "work" / "annotations.unpacking").exists()


def test_unpack_refuses_a_folder_that_is_not_empty_or_inside_the_dataset(tmp_path, imported):
    busy = tmp_path / "busy"
    busy.mkdir()
    (busy / "keep.txt").write_text("mine")
    with pytest.raises(RadgetError, match="not an empty folder"):
        api.unpack("lungfake", busy, config=imported, verbose=False)
    assert (busy / "keep.txt").read_text() == "mine"
    with pytest.raises(RadgetError, match="hold its downloads only"):
        api.unpack(
            "lungfake",
            tmp_path / "cohorts" / "lungfake" / "unpacked",
            config=imported,
            verbose=False,
        )
    empty = tmp_path / "empty"
    empty.mkdir()
    assert api.unpack("lungfake", empty, config=imported, verbose=False)["files"] == 3


def test_unpack_refuses_the_clinical_folder(tmp_path, imported):
    with pytest.raises(RadgetError, match="clinical"):
        api.unpack(
            "lungfake",
            tmp_path / "cohorts" / "lungfake" / "clinical" / "x",
            config=imported,
            verbose=False,
        )


def test_unpack_checks_the_archive_first(tmp_path, imported):
    (stored,) = (tmp_path / "cohorts" / "lungfake" / "companions" / "manual").glob("*/*/*/*/*.zip")
    stored.parent.chmod(0o755)
    stored.chmod(0o644)
    data = bytearray(stored.read_bytes())
    data[-30] ^= 0xFF  # same size, different content
    stored.write_bytes(bytes(data))
    with pytest.raises(
        IntegrityError, match=r"Fake_Annotations\.zip does not check out \(md5 differs\)"
    ):
        api.unpack("lungfake", tmp_path / "out", config=imported, verbose=False)
    assert not (tmp_path / "out").exists()


def test_unpack_needs_an_archive_and_names_the_choices(tmp_path):
    config = config_with(tmp_path)
    with pytest.raises(RadgetError, match="manifests list no ZIP archive"):
        api.unpack("lungfake", tmp_path / "out", config=config, verbose=False)
    api.import_("lungfake", make_zip(tmp_path / "a.zip", {"x": b"1"}), config=config, verbose=False)
    with pytest.raises(
        RadgetError, match=r"lists no archive 'nope.zip'; it lists \['Fake_Annotations.zip'\]"
    ):
        api.unpack("lungfake", tmp_path / "out", file_name="nope.zip", config=config, verbose=False)
    assert api.unpack("lungfake", tmp_path / "out", config=config, verbose=False)["files"] == 1


def test_an_imported_archive_that_went_missing_says_to_import_it(tmp_path):
    config = config_with(tmp_path)
    archive = make_zip(tmp_path / "Fake_Annotations.zip", MEMBERS)
    api.import_("lungfake", archive, config=config, verbose=False)
    (stored,) = (tmp_path / "cohorts" / "lungfake" / "companions" / "manual").glob("*/*/*/*")
    stored.chmod(0o755)
    for f in stored.iterdir():
        f.chmod(0o644)
        f.unlink()
    with pytest.raises(
        RadgetError, match=r"Fake_Annotations\.zip is not downloaded yet: download .* radget import"
    ):
        api.unpack("lungfake", tmp_path / "out", config=config, verbose=False)


@pytest.mark.parametrize(
    ("name", "why"),
    [
        ("../escape.txt", "'..' component"),
        ("a/../../escape.txt", "'..' component"),
        ("/etc/escape.txt", "absolute path"),
        ("C:/escape.txt", "absolute path"),
        ("a\\..\\escape.txt", "backslash"),
        (extract.LISTING, "which radget writes"),
    ],
)
def test_unsafe_members_refuse_the_whole_archive(tmp_path, name, why):
    archive = tmp_path / "evil.zip"
    with zipfile.ZipFile(archive, "w") as z:
        z.writestr("fine.txt", b"ok")
        member = zipfile.ZipInfo("member")
        member.filename = name  # as it is: ZipInfo itself turns a Windows "\\" into "/"
        z.writestr(member, b"bad")
    dest = tmp_path / "dest"
    with pytest.raises(IntegrityError, match=why):
        extract.extract(archive, dest, {})
    assert not dest.exists() and not (tmp_path / "dest.unpacking").exists()
    assert not (tmp_path / "escape.txt").exists()


def test_symbolic_links_and_duplicates_are_refused(tmp_path):
    archive = tmp_path / "links.zip"
    with zipfile.ZipFile(archive, "w") as z:
        link = zipfile.ZipInfo("link")
        link.external_attr = (stat.S_IFLNK | 0o777) << 16
        z.writestr(link, "/etc/passwd")
    with pytest.raises(IntegrityError, match="symbolic link"):
        extract.extract(archive, tmp_path / "d1", {})
    dup = tmp_path / "dup.zip"
    with (
        pytest.warns(UserWarning),
        zipfile.ZipFile(dup, "w") as z,
    ):  # zipfile itself warns about duplicates
        z.writestr("a.txt", b"1")
        z.writestr("a.txt", b"2")
    with pytest.raises(IntegrityError, match="duplicate"):
        extract.extract(dup, tmp_path / "d2", {})


def test_a_damaged_member_leaves_nothing_behind(tmp_path):
    archive = tmp_path / "crc.zip"
    with zipfile.ZipFile(archive, "w", compression=zipfile.ZIP_STORED) as z:
        z.writestr("data.bin", b"A" * 64)
    raw = bytearray(archive.read_bytes())
    raw[raw.index(b"A" * 64)] = ord("B")  # the stored bytes no longer match their CRC
    archive.write_bytes(bytes(raw))
    with pytest.raises(
        IntegrityError, match=r"published\.zip is damaged: member 1 of 1 does not read back"
    ) as e:
        extract.extract(archive, tmp_path / "out", {}, "published.zip")
    assert (
        "data.bin" not in str(e.value) and e.value.__cause__ is None
    )  # member names stay out of messages
    assert not (tmp_path / "out").exists() and not (tmp_path / "out.unpacking").exists()


def test_only_zip_archives_are_unpacked(tmp_path):
    plain = tmp_path / "0379bb33.zip"  # stored under its object id
    plain.write_text("not an archive")
    with pytest.raises(RadgetError, match=r"^CT_NIH_Annotations\.zip is not a ZIP archive"):
        extract.extract(plain, tmp_path / "out", {}, "CT_NIH_Annotations.zip")


def patched(path, member_offsets, field, value):
    """Rewrite one 2-byte field of every local and central header (flags: 6/8, method: 8/10)."""
    raw = bytearray(path.read_bytes())
    local, central = member_offsets[field]
    for sig, off in ((b"PK\x03\x04", local), (b"PK\x01\x02", central)):
        start = 0
        while (i := raw.find(sig, start)) != -1:
            raw[i + off : i + off + 2] = value.to_bytes(2, "little")
            start = i + 4
    path.write_bytes(bytes(raw))
    return path


FIELDS = {"flags": (6, 8), "method": (8, 10)}


@pytest.mark.parametrize(
    ("field", "value", "why"),
    [("flags", 0x1, "encryption"), ("method", 9, r"a compression method Python cannot read \(9\)")],
)
def test_encrypted_members_and_unreadable_methods_are_refused_first(tmp_path, field, value, why):
    archive = make_zip(tmp_path / "x.zip", {"FAKE-001/mask.nii": b"m" * 50})
    patched(archive, FIELDS, field, value)  # 9 is Deflate64, which Windows uses for large archives
    with pytest.raises(IntegrityError, match=f"1 members, 1 with {why}") as e:
        extract.extract(archive, tmp_path / "out", {})
    assert "FAKE-001" not in str(e.value)
    assert not (tmp_path / "out").exists() and not (tmp_path / "out.unpacking").exists()


@pytest.mark.parametrize(
    ("names", "why"),
    [
        (["FAKE-001/a.nii", "FAKE-001/./a.nii"], "a duplicate name"),
        (["FAKE-001/a.nii", "FAKE-001//a.nii"], "a duplicate name"),
        (["FAKE-001", "FAKE-001/a.nii"], "a name that is both a file and a folder"),
    ],
)
def test_names_that_collide_once_normalised_are_refused(tmp_path, names, why):
    archive = tmp_path / "alias.zip"
    with zipfile.ZipFile(archive, "w") as z:
        for k, name in enumerate(names):
            z.writestr(zipfile.ZipInfo(name), f"{k}".encode())
    with pytest.raises(IntegrityError, match=why) as e:
        extract.extract(archive, tmp_path / "out", {})
    assert "FAKE-001" not in str(e.value) and not (tmp_path / "out.unpacking").exists()


@pytest.mark.parametrize(
    ("error", "kind", "fragment"),
    [
        (
            RuntimeError("File 'FAKE-001/mask.nii' is encrypted"),
            IntegrityError,
            "does not read back",
        ),
        (
            NotImplementedError("That compression method is not supported"),
            IntegrityError,
            "does not read back",
        ),
        (
            OSError(28, "No space left on device", "/x/FAKE-001/mask.nii"),
            RadgetError,
            "No space left on device",
        ),
    ],
)
def test_failures_while_writing_name_no_member_and_leave_nothing(
    tmp_path, monkeypatch, error, kind, fragment
):
    archive = make_zip(tmp_path / "x.zip", {"FAKE-001/mask.nii": b"m"})

    def fail(*_a, **_k):
        raise error

    monkeypatch.setattr(extract.shutil, "copyfileobj", fail)
    with pytest.raises(kind, match=fragment) as e:
        extract.extract(archive, tmp_path / "out", {})
    assert "FAKE-001" not in str(e.value) and "member 1 of 1" in str(e.value)
    assert not (tmp_path / "out").exists() and not (tmp_path / "out.unpacking").exists()


def test_the_archive_must_fit(tmp_path, monkeypatch):
    archive = make_zip(tmp_path / "big.zip", {"x.bin": b"x" * 100})
    monkeypatch.setattr(extract.shutil, "disk_usage", lambda p: type("U", (), {"free": 10})())
    with pytest.raises(RadgetError, match="only 10 are free"):
        extract.extract(archive, tmp_path / "out", {})
    assert not (tmp_path / "out.unpacking").exists()


@pytest.mark.parametrize(
    "name",
    [
        "NUL",  # the null device: what is written there is gone
        "case/con",
        "case/COM1.txt",
        "case/ends in a dot.",
        "ends in a space /mask",
        "case/mask:stream",  # a stream of the file "mask", which no listing of the folder shows
        "case/what?.txt",
    ],
)
def test_names_windows_cannot_store_as_written_refuse_the_archive_there(tmp_path, name):
    archive = make_zip(tmp_path / "x.zip", {"fine.txt": b"ok", name: b"mask"})
    dest = tmp_path / "dest"
    if sys.platform != "win32":
        extract.extract(archive, dest, {})
        assert (dest / name).read_bytes() == b"mask"
        return
    with pytest.raises(IntegrityError, match="2 members, 1 with a name Windows cannot store"):
        extract.extract(archive, dest, {})
    assert not dest.exists() and not (tmp_path / "dest.unpacking").exists()


@pytest.mark.parametrize("platform", ["win32", "darwin"])
def test_a_member_cannot_take_the_listings_place(tmp_path, monkeypatch, platform):
    """On Windows and macOS names differing by case only are one file, which the listing replaces."""
    monkeypatch.setattr(sys, "platform", platform)
    archive = make_zip(tmp_path / "x.zip", {extract.LISTING.lower(): b"mask"})
    with pytest.raises(IntegrityError, match="which radget writes"):
        extract.extract(archive, tmp_path / "dest", {})


@pytest.mark.parametrize("platform", ["win32", "darwin"])
@pytest.mark.parametrize(
    ("names", "why"),
    [
        (["FAKE-001/a.nii", "FAKE-001/A.NII"], "a duplicate name"),
        (["FAKE-001/a.nii", "fake-001/a.nii"], "a duplicate name"),
        (["FAKE-001/a", "FAKE-001/A/b.nii"], "a name that is both a file and a folder"),
    ],
)
def test_names_that_are_one_file_there_are_refused_before_writing(
    tmp_path, monkeypatch, platform, names, why
):
    monkeypatch.setattr(sys, "platform", platform)
    archive = make_zip(tmp_path / "x.zip", dict.fromkeys(names, b"mask"))
    with pytest.raises(IntegrityError, match=f"nothing was extracted: 2 members, .*{why}") as e:
        extract.extract(archive, tmp_path / "dest", {})
    assert "FAKE-001" not in str(e.value) and not (tmp_path / "dest").exists()


@pytest.mark.parametrize("platform", ["win32", "darwin"])
def test_a_folder_spelled_in_two_ways_is_one_folder_there(tmp_path, monkeypatch, platform):
    monkeypatch.setattr(sys, "platform", platform)
    archive = make_zip(tmp_path / "x.zip", {"D/": b"", "d/": b"", "D/a.nii": b"1", "d/b.nii": b"2"})
    assert extract.extract(archive, tmp_path / "dest", {})["files"] == 2


@pytest.mark.skipif(sys.platform != "linux", reason="Windows and macOS take the two names as one")
def test_where_case_counts_a_member_named_like_the_listing_is_kept(tmp_path):
    archive = make_zip(tmp_path / "x.zip", {extract.LISTING.lower(): b"mask"})
    extract.extract(archive, tmp_path / "dest", {})
    assert (tmp_path / "dest" / extract.LISTING.lower()).read_bytes() == b"mask"


def leftover(name):
    return "__MACOSX" in name.split("/") or name.rsplit("/", 1)[-1] == ".DS_Store"


def test_skipped_members_are_checked_but_not_written(tmp_path):
    archive = make_zip(
        tmp_path / "a.zip", {"t.csv": b"x", "__MACOSX/._t.csv": b"y", "d/.DS_Store": b"z"}
    )
    got = extract.extract(archive, tmp_path / "out", record={}, skip=leftover)
    assert (got["files"], got["skipped"]) == (1, 2)
    assert sorted(p.name for p in (tmp_path / "out").iterdir()) == ["UNPACKED.json", "t.csv"]
    listing = json.loads((tmp_path / "out" / extract.LISTING).read_text())
    assert [m["name"] for m in listing["listing"]] == ["t.csv"]


def test_a_skipped_member_that_is_unsafe_still_refuses_the_archive(tmp_path):
    archive = make_zip(tmp_path / "a.zip", {"t.csv": b"x", "__MACOSX/../evil": b"y"})
    with pytest.raises(IntegrityError):
        extract.extract(
            archive, tmp_path / "out", record={}, skip=lambda n: n.startswith("__MACOSX")
        )
    assert not (tmp_path / "out").exists() and not (tmp_path / "out.unpacking").exists()


def test_the_counts_describe_what_was_written(tmp_path):
    archive = make_zip(
        tmp_path / "a.zip",
        {"d/": b"", "d/t.csv": b"abc", "__MACOSX/": b"", "__MACOSX/._t.csv": b"yy", "u.csv": b"z"},
    )
    got = extract.extract(archive, tmp_path / "out", record={}, skip=leftover)
    assert (got["members"], got["files"], got["folders"], got["bytes"], got["skipped"]) == (
        3,
        2,
        1,
        4,
        2,
    )
    assert not (tmp_path / "out" / "__MACOSX").exists()


def test_a_folder_member_that_holds_only_skipped_members_is_not_created(tmp_path):
    archive = make_zip(
        tmp_path / "a.zip",
        {
            "t.csv": b"x",
            "d/": b"",
            "d/e/": b"",
            "d/e/.DS_Store": b"z",
            "keep/": b"",
            "keep/.DS_Store": b"z",
            "keep/f.csv": b"f",
            "empty/": b"",
        },
    )
    got = extract.extract(archive, tmp_path / "out", record={}, skip=leftover)
    out = tmp_path / "out"
    assert sorted(p.name for p in out.iterdir()) == ["UNPACKED.json", "empty", "keep", "t.csv"]
    assert [p.name for p in (out / "keep").iterdir()] == ["f.csv"]
    assert (got["files"], got["folders"], got["skipped"]) == (2, 2, 4)


def test_without_skip_nothing_is_left_out(tmp_path):
    archive = make_zip(tmp_path / "a.zip", {"t.csv": b"x", "__MACOSX/._t.csv": b"y"})
    got = extract.extract(archive, tmp_path / "out", record={})
    assert (got["files"], got["skipped"]) == (2, 0)
    assert (tmp_path / "out" / "__MACOSX" / "._t.csv").read_bytes() == b"y"


def test_an_archive_the_system_cannot_read_is_not_called_damaged(tmp_path, monkeypatch):
    archive = make_zip(tmp_path / "0379bb33.zip", MEMBERS)

    def unreadable(*args, **kw):
        raise OSError(5, "Input/output error", "/site/case_a/labels.nii.gz")

    monkeypatch.setattr(zipfile, "ZipFile", unreadable)
    with pytest.raises(RadgetError) as e:
        extract.extract(archive, tmp_path / "out", {}, "published.zip")
    assert not isinstance(e.value, IntegrityError)  # the archive may be fine: try again later
    assert str(e.value).startswith("published.zip could not be read (Input/output error)")
    assert "case_a" not in str(e.value) and "/site/" not in str(e.value)
    assert e.value.__cause__ is None
    assert not (tmp_path / "out").exists() and not (tmp_path / "out.unpacking").exists()
