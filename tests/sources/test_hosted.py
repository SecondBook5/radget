"""Hosted datasets from manifest to clinical folder, over a stand-in Hugging Face, GitHub and web host.

Every case, file and checksum is made up.
"""

import hashlib
import json
import os
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import ClassVar

import pytest

from radget import api, cli, registry
from radget.cohort import manifests, reuse
from radget.cohort.layout import paths_for
from radget.errors import AccessRefused, LicenceNotAccepted, RadgetError, SourceError
from radget.fetching.placement import TransferFailed
from radget.hashing import git_blob_sha1
from radget.sources import hosted
from radget.sources.hosts import RemoteFile
from tests import registry_helpers
from tests.http_fakes import FakeHTTP

HUB, GIT = "a" * 40, "b" * 40
TABLE = b"case,event,days\n1,0,10\n"
KID = f"""
[datasets.kidfake]
title = "Kidney fake"
summary = "Made-up CT volumes with masks."
source = "hosted"
accession = "kidfake"
modalities = ["CT"]
body_regions = ["abdomen"]
licence = "CC BY-NC-SA 4.0"
confirm = "non-commercial use only"
citation = "Made up."
download = ["ct", "seg", "tables"]
clinical = ["meta.json", "outcome.csv"]
[datasets.kidfake.repositories]
imaging = {{ host = "huggingface", name = "lab/scans", revision = "{HUB}" }}
labels = {{ host = "github", name = "lab/labels", revision = "{GIT}" }}
web = {{ host = "https", files = [{{ name = "outcome.csv", url = "https://x.example/d?fileId=1", bytes = {len(TABLE)}, sha256 = "{hashlib.sha256(TABLE).hexdigest()}" }}] }}
[datasets.kidfake.groups]
ct = {{ from = "imaging", files = ["images/*.nii.gz"] }}
seg = {{ from = "labels", files = ["dataset/*/segmentation.nii.gz"] }}
meta = {{ from = "labels", files = ["dataset/meta.json"] }}
tables = {{ from = "web", files = ["*.csv"] }}
[datasets.kidfake.subjects]
patient = 'case_(\\d+)'
person = "kid:{{}}"
"""
# Its own table, and the images of kidfake
TWIN = f"""
[datasets.kidtwin]
title = "Kidney twin"
summary = "The same made-up CT volumes for another task."
source = "hosted"
accession = "kidtwin"
modalities = ["CT"]
body_regions = ["abdomen"]
licence = "CC BY 4.0"
citation = "Made up."
download = ["ct"]
[datasets.kidtwin.repositories]
scans = {{ host = "huggingface", name = "lab/scans", revision = "{HUB}" }}
[datasets.kidtwin.groups]
ct = {{ from = "scans", files = ["images/*.nii.gz"] }}
"""


def git_id(data):
    return hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()


class Repositories:
    """Two repositories in memory, answering as Hugging Face and GitHub do."""

    def __init__(self, web):
        self.web = web
        self.hub = {f"images/case_{n}.nii.gz": b"image %d" % n for n in (1, 2, 3)}
        self.hub["README.md"] = b"read me"
        self.git = {f"dataset/case_{n}/segmentation.nii.gz": b"mask %d" % n for n in (1, 2, 9)}
        self.git["dataset/meta.json"] = b'[{"case": 1}]'
        web.get = self.get
        web.files = {"https://x.example/d?fileId=1": TABLE}
        for path, data in self.hub.items():
            web.files[f"https://huggingface.co/datasets/lab/scans/resolve/{HUB}/{path}"] = data
        for path, data in self.git.items():
            web.files[f"https://raw.githubusercontent.com/lab/labels/{GIT}/{path}"] = data

    def get(self, url, params, headers):
        if "/revision/" in url:
            return {"sha": HUB, "gated": False}
        if "huggingface" in url:
            return [
                {
                    "type": "file",
                    "path": path,
                    "size": len(data),
                    "oid": git_id(data),
                    "lfs": {"oid": hashlib.sha256(data).hexdigest()},
                }
                for path, data in self.hub.items()
            ]
        return {
            "tree": [
                {
                    "type": "blob",
                    "mode": "100644",
                    "path": path,
                    "size": len(data),
                    "sha": git_id(data),
                }
                for path, data in self.git.items()
            ]
        }


@pytest.fixture
def web(monkeypatch):
    return FakeHTTP().install(monkeypatch)


@pytest.fixture
def repositories(web):
    return Repositories(web)


@pytest.fixture
def config(tmp_path):
    return registry_helpers.write(tmp_path / "datasets.toml", tmp_path / "root", KID, TWIN)


def rows_of(config, dataset="kidfake"):
    ds = registry.get(dataset, config)
    folder = paths_for(ds).manifest_dir("hosted", hosted.pinned_release(ds))
    return list(manifests.rows(folder, manifests.read_summary(folder)))


def downloads(web):
    return [call[1] for call in web.calls if call[0] == "DOWNLOAD"]


# ---- the manifest ----


def test_one_manifest_lists_files_of_several_hosts_with_their_published_checksums(
    config, repositories
):
    built = api.manifest("kidfake", groups="all", config=config)["images"]
    assert {g: n["objects"] for g, n in built["by_group"].items()} == {
        "ct": 3,
        "meta": 1,
        "seg": 3,
        "tables": 1,
    }
    assert built["checked_against"] == {"published sha256": 4, "published git_sha1": 4}
    assert built["outside_groups"] == {"imaging": 1, "labels": 0, "web": 0}  # the README is counted
    assert built["repositories"]["imaging"]["revision"] == HUB
    for row in rows_of(config):
        assert (
            row["path"] not in row["relpath"] and "case" not in row["relpath"] + row["stored_name"]
        )


def test_cases_without_a_mask_or_an_image_are_counted_and_stay_listed(config, repositories):
    built = api.manifest("kidfake", config=config)["images"]
    assert built["cases"] == {
        "ct": {"cases": 3, "without": {"seg": 1}},
        "seg": {"cases": 3, "without": {"ct": 1}},
    }
    assert built["by_group"]["ct"]["objects"] == built["by_group"]["seg"]["objects"] == 3


def test_only_the_repositories_of_the_groups_asked_for_are_asked(config, repositories, web):
    api.manifest("kidfake", groups="tables", config=config)
    assert web.calls == []


def test_the_release_follows_the_pins(config, repositories, tmp_path):
    ds = registry.get("kidfake", config)
    moved = registry_helpers.write(tmp_path / "moved.toml", tmp_path, KID.replace(GIT, "c" * 40))
    assert hosted.pinned_release(ds).startswith("pins-")
    assert hosted.pinned_release(registry.get("kidfake", moved)) != hosted.pinned_release(ds)
    with pytest.raises(RadgetError, match="the digest of its pins"):
        api.manifest("kidfake", config=config, release="v2")


def test_a_group_that_matches_nothing_stops_the_build(repositories, tmp_path):
    wrong = KID.replace("images/*.nii.gz", "scans/*.nii.gz")
    config = registry_helpers.write(tmp_path / "r.toml", tmp_path / "root", wrong)
    with pytest.raises(RadgetError, match="no file of its repositories fits ct"):
        api.manifest("kidfake", config=config)


def test_a_host_that_refuses_stops_the_build(config, web):
    def get(url, params, headers):
        raise AccessRefused("refused access (HTTP 403)")

    web.get = get
    with pytest.raises(AccessRefused, match="gated"):
        api.manifest("kidfake", groups="ct", config=config)
    with pytest.raises(SourceError, match="GitHub"):
        api.manifest("kidfake", groups="seg", config=config)


# ---- download, verify, resume ----


def test_a_download_is_checked_verified_and_never_repeated(config, repositories, web):
    with pytest.raises(LicenceNotAccepted):
        api.download("kidfake", config=config)
    got = api.download("kidfake", config=config, accept_licence=True)
    assert got["images"]["shards"][0]["ok"] == 7 and got["images"]["shards"][0]["failed"] == 0
    assert api.verify("kidfake", deep=True, config=config)["passed"]
    before = len(downloads(web))
    again = api.download("kidfake", config=config, accept_licence=True)
    assert again["images"]["shards"][0]["skipped"] == 7 and len(downloads(web)) == before


@pytest.mark.parametrize(
    ("path", "content"),
    [
        (
            f"https://huggingface.co/datasets/lab/scans/resolve/{HUB}/images/case_1.nii.gz",
            b"image X",
        ),
        (
            f"https://raw.githubusercontent.com/lab/labels/{GIT}/dataset/case_1/segmentation.nii.gz",
            b"mask X",
        ),
        ("https://x.example/d?fileId=1", TABLE + b"more"),
    ],
)
def test_a_file_that_is_not_the_published_one_is_never_placed(
    config, repositories, web, path, content
):
    web.files[path] = content
    run = api.download("kidfake", config=config, accept_licence=True, retries=1)["images"][
        "shards"
    ][0]
    assert (run["ok"], run["failed"]) == (6, 1)
    report = api.verify("kidfake", deep=True, config=config)
    assert not report["passed"] and report["reports"][0]["missing"] == 1


def test_a_deep_verification_compares_the_git_blob_id(config, repositories):
    api.download("kidfake", config=config, accept_licence=True)
    row = next(row for row in rows_of(config) if row["group"] == "seg")
    folder = paths_for(registry.get("kidfake", config)).images / row["relpath"]
    file = folder / row["stored_name"]
    os.chmod(file, 0o644)
    file.write_bytes(b"mask ?")
    report = api.verify("kidfake", deep=True, config=config)
    assert report["reports"][0]["mismatch"] == 1


def test_a_git_lfs_pointer_is_not_taken_for_the_file(tmp_path):
    pointer = b"version https://git-lfs.github.com/spec/v1\noid sha256:00\nsize 5\n"
    file = tmp_path / "f"
    file.write_bytes(pointer)
    assert git_blob_sha1(file) == git_id(pointer)
    with pytest.raises(TransferFailed, match="only its pointer") as e:
        hosted.check_git({"git_sha1": git_id(pointer)}, file)
    assert not e.value.retry and not file.exists()


class Bucket(BaseHTTPRequestHandler):
    """One S3 object, served in ranges, for If-Match with its ETag only."""

    body = b"0123456789"
    seen: ClassVar[list[dict]] = []

    def do_GET(self):
        Bucket.seen.append(
            {"range": self.headers.get("Range"), "match": self.headers.get("If-Match")}
        )
        if self.headers.get("If-Match") not in (None, '"v1"'):
            self.send_response(412)
            self.end_headers()
            return
        start = int((self.headers.get("Range") or "bytes=0-")[6:-1])
        self.send_response(206 if start else 200)
        if start:
            self.send_header("Content-Range", f"bytes {start}-9/10")
        self.send_header("Content-Length", str(10 - start))
        self.send_header("ETag", '"v1"')
        self.end_headers()
        self.wfile.write(self.body[start:])

    def log_message(self, *args):
        pass


@pytest.fixture
def object_url():
    server = ThreadingHTTPServer(("127.0.0.1", 0), Bucket)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    Bucket.seen.clear()
    yield f"http://127.0.0.1:{server.server_address[1]}/o"
    server.shutdown()
    server.server_close()


def test_an_s3_object_resumes_and_is_refused_once_replaced(tmp_path, object_url):
    row = {"object_id": "o", "stored_name": "o.h5", "url": object_url, "bytes": "10", "etag": "v1"}
    (tmp_path / "o.h5").write_bytes(b"01234")
    placed = hosted.fetcher("r", None).fetch(row, tmp_path)
    assert placed.sha256 == hashlib.sha256(Bucket.body).hexdigest()
    assert Bucket.seen == [{"range": "bytes=5-", "match": '"v1"'}]
    (tmp_path / "o.h5").unlink()
    with pytest.raises(TransferFailed, match="412"):
        hosted.fetcher("r", None).fetch({**row, "etag": "v0"}, tmp_path)


def test_a_bucket_pinned_again_gives_the_new_file_not_the_one_already_here(tmp_path):
    """Same address, same size: only the ETag tells the two files apart."""
    ds = registry.get("kidfake", registry_helpers.write(tmp_path / "r.toml", tmp_path, KID))
    rows = [
        hosted._row(
            RemoteFile(path="a.h5", bytes=5, url="https://b.example/a.h5", etag=etag),
            ds.repositories[0],
            group="ct",
            release="r",
            ds=ds,
        )
        for etag in ("one", "two", "one")
    ]
    assert rows[0]["relpath"] == rows[2]["relpath"] != rows[1]["relpath"]
    assert rows[0]["checked_against"] == "size only"


def test_a_failed_download_names_the_host_and_not_the_case(tmp_path, object_url):
    address = object_url.replace("/o", "/case_1/o")
    row = {"object_id": "o", "stored_name": "o.h5", "url": address, "bytes": "10", "etag": "v0"}
    with pytest.raises(TransferFailed) as e:
        hosted.fetcher("r", None).fetch(row, tmp_path)
    assert "412" in str(e.value) and "case_1" not in str(e.value)


# ---- radget check ----


def test_check_downloads_the_smallest_file_of_each_group_and_nothing_else(
    config, repositories, web, tmp_path
):
    kept = tmp_path / "kept"
    rows = api.check(
        "kidfake", accept_licence=True, config=config, root=kept, json=True, verbose=False
    )
    assert {r["group"]: (r["objects"], r["result"]) for r in rows} == {
        "ct": (3, "ok"),
        "seg": (3, "ok"),
        "meta": (1, "ok"),
        "tables": (1, "ok"),
    }
    assert len(downloads(web)) == 4
    assert not (tmp_path / "root" / "kidfake").exists()  # the user's own download is not touched


def test_check_says_which_groups_were_too_large_to_try(config, repositories, web, monkeypatch):
    from radget.cohort import check

    monkeypatch.setattr(check, "row_bytes", lambda row: int(row["bytes"]) * 1_000_000)
    rows = api.check(
        "kidfake", accept_licence=True, max_mb=8, config=config, json=True, verbose=False
    )
    results = {r["group"]: (r["result"], r["tried_MB"] is None) for r in rows}
    assert results["ct"] == ("ok", False)
    assert results["tables"] == ("not tried", True)
    assert "over 8 MB" in next(r["note"] for r in rows if r["group"] == "tables")


def test_check_reports_a_file_that_is_not_what_was_published(config, repositories, web):
    path = f"https://raw.githubusercontent.com/lab/labels/{GIT}/dataset/meta.json"
    web.files[path] = b"[{'case': 2}]"
    rows = api.check("kidfake", accept_licence=True, config=config, json=True, verbose=False)
    assert {r["group"] for r in rows if r["result"] == "failed"} == {"meta"}
    asked = ["check", "kidfake", "--accept-licence", "--config", str(config), "-q"]
    assert cli.main(asked) == 1


# ---- the clinical folder, from the files already downloaded ----


def test_clinical_tables_among_the_images_are_placed_without_a_second_download(
    config, repositories, web
):
    got = api.download("kidfake", config=config, accept_licence=True)
    folder = paths_for(registry.get("kidfake", config)).clinical
    assert got["images"]["clinical"]["placed"] == 1  # meta.json is in a group not asked for
    assert (folder / "outcome.csv").read_bytes() == TABLE
    assert downloads(web).count("https://x.example/d?fileId=1") == 1
    api.manifest("kidfake", groups="all", force=True, config=config)
    late = api.clinical("kidfake", config=config)
    assert late["left_out"] == [
        {
            "name": "meta.json",
            "source": "hosted",
            "reason": "not downloaded yet: radget download kidfake",
        }
    ]
    api.download("kidfake", config=config, accept_licence=True)
    assert json.loads((folder / "meta.json").read_text()) == [{"case": 1}]


# ---- files another dataset already holds ----


def twin_file(config, name="case_1.nii.gz"):
    row = next(row for row in rows_of(config, "kidtwin") if row["file_name"] == name)
    return paths_for(registry.get("kidtwin", config)).images / row["relpath"] / row["stored_name"]


def test_a_file_another_dataset_holds_is_shared_not_downloaded(config, repositories, web):
    api.download("kidfake", config=config, accept_licence=True)
    before = len(downloads(web))
    got = api.download("kidtwin", config=config)["images"]
    assert got["reused"] == 3 and len(downloads(web)) == before
    assert twin_file(config).stat().st_nlink == 2  # one copy on the disk
    assert api.verify("kidtwin", deep=True, config=config)["passed"]


@pytest.mark.parametrize("fails", ["link and copy", "reading the link"])
def test_a_file_held_elsewhere_that_cannot_be_read_is_downloaded(
    config, repositories, monkeypatch, fails
):
    api.download("kidfake", config=config, accept_licence=True)

    def refuse(source, target, *_, **__):
        if fails == "reading the link":
            raise PermissionError(13, "Permission denied")
        Path(target).write_bytes(b"ima")  # what a copy that broke off leaves
        raise PermissionError(13, "Permission denied")

    if fails == "link and copy":
        monkeypatch.setattr("radget.cohort.reuse.os.link", refuse)
        monkeypatch.setattr("radget.cohort.reuse.shutil.copyfile", refuse)
    else:
        monkeypatch.setattr("radget.cohort.reuse.md5_and_sha256", lambda p: refuse(p, p))
        monkeypatch.setattr("radget.cohort.reuse.sha256", lambda p: refuse(p, p))
    got = api.download("kidtwin", config=config)["images"]
    assert got["shards"][0]["ok"] == 3 and got["reused"] == 0
    assert twin_file(config).read_bytes() == b"image 1"
    held = api.verify("kidfake", deep=True, config=config)
    assert held["passed"]  # nothing was written into the other dataset's files
    (row,) = [row for row in rows_of(config) if row["file_name"] == "case_1.nii.gz"]
    theirs = paths_for(registry.get("kidfake", config)).images / row["relpath"] / row["stored_name"]
    assert not theirs.stat().st_mode & 0o222  # nor was it made writable


def test_a_check_replaces_no_manifest_that_is_there(config, repositories):
    api.manifest("kidfake", groups="ct", config=config)
    folder = paths_for(registry.get("kidfake", config)).dataset_dir
    before = {path: path.read_bytes() for path in folder.rglob("*") if path.is_file()}
    ask = {"config": config, "accept_licence": True, "verbose": False, "json": True}
    with pytest.raises(RadgetError, match="already holds a manifest of kidfake"):
        api.check("kidfake", root=folder.parent, **ask)
    assert {p: p.read_bytes() for p in folder.rglob("*") if p.is_file()} == before
    rows = api.check("kidfake", root=folder.parent / "elsewhere", **ask)
    assert {row["result"] for row in rows} == {"ok"}


def test_a_damaged_manifest_elsewhere_stops_no_sharing(config, repositories, web):
    api.download("kidfake", config=config, accept_licence=True)
    ds = registry.get("kidfake", config)
    folder = paths_for(ds).manifest_dir("hosted", hosted.pinned_release(ds))
    with open(folder / "shard_000.csv", "a", encoding="utf-8") as fh:
        fh.write("x\n")
    got = api.download("kidtwin", config=config)["images"]
    assert got["reused"] == 3  # each file is checked by its publisher's checksum


def test_a_link_left_by_a_killed_run_is_never_written_through(tmp_path):
    held, part = tmp_path / "held", tmp_path / "part"
    part.mkdir()
    held.write_bytes(b"theirs")
    held.chmod(0o444)  # as a placed file is; Windows removes no link to it as it stands
    os.link(held, part / "o.bin")

    class Inner:
        release, ledger_header, failed_header = "r", (), ()

        def fetch(self, row, part):
            assert not list(part.iterdir())
            (part / "o.bin").write_bytes(b"ours")

    row = {"object_id": "o", "stored_name": "o.bin", "bytes": "4", "sha256": "0"}
    reuse.SharingFetcher(Inner(), []).fetch(row, part)
    assert held.read_bytes() == b"theirs"


def test_a_damaged_file_elsewhere_is_downloaded_instead(config, repositories, web):
    api.download("kidfake", config=config, accept_licence=True)
    (row,) = [row for row in rows_of(config) if row["file_name"] == "case_1.nii.gz"]
    held = paths_for(registry.get("kidfake", config)).images / row["relpath"] / row["stored_name"]
    os.chmod(held, 0o644)
    held.write_bytes(b"image ?")
    got = api.download("kidtwin", config=config)["images"]
    assert got["reused"] == 2
    assert twin_file(config).read_bytes() == b"image 1"
    assert api.verify("kidtwin", deep=True, config=config)["passed"]


def test_removing_one_of_two_shared_files_leaves_the_other_read_only(config, repositories):
    from radget.hashing import remove_read_only

    api.download("kidfake", config=config, accept_licence=True)
    api.download("kidtwin", config=config)
    (row,) = [row for row in rows_of(config) if row["file_name"] == "case_1.nii.gz"]
    remove_read_only(paths_for(registry.get("kidfake", config)).images / row["relpath"])
    left = twin_file(config)
    assert left.read_bytes() == b"image 1"
    if sys.platform != "win32":  # it removes no read-only file, and the two share their mode
        assert not left.stat().st_mode & 0o222


# ---- the registry entry ----


@pytest.mark.parametrize(
    ("old", "new", "why"),
    [
        (HUB, "main", "a full commit"),
        ('host = "github"', 'host = "gitlab"', "host must be one of"),
        ('name = "lab/scans"', 'name = "scans"', "<owner>/<name>"),
        ('from = "web"', 'from = "labels"', "the repositories are"),
        ("https://x.example", "http://x.example", "https url"),
        ("https://x.example", "https://me:pw@x.example", "without a user name"),
        ('"images/*.nii.gz"', '"../images/*.nii.gz"', "malformed"),
        ('"images/*.nii.gz"', '"/images/*.nii.gz"', "malformed"),
        ("case_(\\d+)", "case_\\d+", "exactly one group"),
        ('"kid:{}"', '"kid"', "holds one {}"),
        ('clinical = ["meta.json"', 'clinical = ["a/meta.json"', "malformed"),
    ],
)
def test_a_malformed_entry_is_refused(tmp_path, old, new, why):
    assert old in KID
    config = registry_helpers.write(tmp_path / "r.toml", tmp_path, KID.replace(old, new))
    with pytest.raises(RadgetError, match=why):
        registry.load(config)


def test_a_file_needs_a_checksum_and_a_bucket_its_region_and_digest(tmp_path):
    digest = f', sha256 = "{hashlib.sha256(TABLE).hexdigest()}"'
    config = registry_helpers.write(tmp_path / "r.toml", tmp_path, KID.replace(digest, ""))
    with pytest.raises(RadgetError, match="needs an md5 or a sha256"):
        registry.load(config)
    hub = f'host = "huggingface", name = "lab/scans", revision = "{HUB}"'
    for bucket, why in (
        ('host = "s3", name = "open-scans"', r"takes \['name', 'region', 'revision'\]"),
        (f'host = "s3", name = "open-scans", region = "us", revision = "{"0" * 64}"', "AWS region"),
        (f'host = "s3", name = "open-scans", region = "us-west-2", revision = "{HUB}"', "listing"),
    ):
        config = registry_helpers.write(tmp_path / "r.toml", tmp_path, KID.replace(hub, bucket))
        with pytest.raises(RadgetError, match=why):
            registry.load(config)


# ---- a companion at a pinned address ----

COMPANION = f"""
[[datasets.lungfake.companions]]
source = "hosted"
accession = "lungfake-tables"
title = "Outcomes"
licence = "CC BY 4.0"
citation = "Made up."
clinical = ["outcome.csv"]
downloads = [{{ name = "outcome.csv", url = "https://x.example/d?fileId=1", bytes = {len(TABLE)}, sha256 = "{hashlib.sha256(TABLE).hexdigest()}" }}]
"""


def test_a_companion_at_a_pinned_address_reaches_the_clinical_folder(tmp_path, repositories):
    lung = registry_helpers.LUNGFAKE.split("[datasets.noncommercial]")[0]
    config = registry_helpers.write(tmp_path / "r.toml", tmp_path / "root", lung, COMPANION)
    got = api.download("lungfake", images=False, companions=True, config=config)
    assert got["companions"]["clinical"]["placed"] == 1
    assert api.verify("lungfake", deep=True, images=False, config=config)["passed"]
    assert (
        paths_for(registry.get("lungfake", config)).clinical / "outcome.csv"
    ).read_bytes() == TABLE
