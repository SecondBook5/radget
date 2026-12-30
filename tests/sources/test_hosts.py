"""The hosts of hosted datasets: what each lists for a pinned repository, against stand-in answers.

Every name, commit and checksum here is made up.
"""

import hashlib

import pytest

from radget.errors import AccessRefused, SourceError
from radget.registry import Repository, WebFile
from radget.sources.hosts import checked_path, list_files, s3
from tests.http_fakes import FakeHTTP

COMMIT = "a" * 40
BLOB = "b" * 40
SHA = "c" * 64


@pytest.fixture
def web(monkeypatch):
    return FakeHTTP().install(monkeypatch)


# ---- Hugging Face ----

HUB = Repository(key="imaging", host="huggingface", name="lab/scans", revision=COMMIT)
TREE = f"https://huggingface.co/api/datasets/lab/scans/tree/{COMMIT}"


def hub(web, pages, **described):
    """The Hub's answers: the repository, then its files in pages chained by a Link header."""
    said = {"sha": COMMIT, "gated": False, "cardData": {"license": "cc-by-4.0"}, **described}

    def get(url, params, headers):
        if url.endswith(f"/revision/{COMMIT}"):
            return said
        assert url.startswith(TREE), url
        return pages[int(url.partition("cursor=")[2] or 0)]

    def headers(url, params):
        number = int(url.partition("cursor=")[2] or 0) + 1
        return {"link": f'<{TREE}?cursor={number}>; rel="next"'} if number < len(pages) else {}

    web.get, web.headers = get, headers


def lfs(path, size=9):
    return {
        "type": "file",
        "path": path,
        "size": size,
        "oid": BLOB,
        "lfs": {"oid": SHA, "size": size},
    }


def small(path, size=3):
    return {"type": "file", "path": path, "size": size, "oid": BLOB}


def test_the_hub_lists_every_page_with_the_checksum_it_publishes(web):
    hub(
        web,
        [[lfs("images/a b.nii.gz"), {"type": "directory", "path": "images"}], [small("meta.json")]],
    )
    listing = list_files(HUB)
    big, little = listing.files
    assert (big.sha256, big.git_sha1) == (SHA, "")
    assert (little.sha256, little.git_sha1) == ("", BLOB)
    assert (
        big.url == f"https://huggingface.co/datasets/lab/scans/resolve/{COMMIT}/images/a%20b.nii.gz"
    )
    assert listing.revision == COMMIT and listing.details == {"licence": "cc-by-4.0"}


@pytest.mark.parametrize("gated", ["auto", "manual"])
def test_a_gated_repository_is_refused_with_where_to_ask(web, gated):
    hub(web, [[lfs("a")]], gated=gated)
    with pytest.raises(AccessRefused, match=r"gated.*huggingface.co/datasets/lab/scans"):
        list_files(HUB)


def test_a_repository_the_hub_hides_is_refused(web):
    def get(url, params, headers):
        raise AccessRefused("refused access (HTTP 401)")

    web.get = get
    with pytest.raises(AccessRefused, match="gated, private or does not exist"):
        list_files(HUB)


def test_the_hub_must_answer_the_pinned_commit(web):
    hub(web, [[lfs("a")]], sha="d" * 40)
    with pytest.raises(SourceError, match="another commit"):
        list_files(HUB)


def test_a_next_page_at_another_address_is_not_followed(web):
    hub(web, [[lfs("a")]])
    web.headers = lambda url, params: {"link": '<https://elsewhere.example/x>; rel="next"'}
    with pytest.raises(SourceError, match="another address"):
        list_files(HUB)


def test_a_file_without_a_checksum_is_refused(web):
    hub(web, [[{"type": "file", "path": "a", "size": 1, "oid": ""}]])
    with pytest.raises(SourceError, match="without a checksum"):
        list_files(HUB)


# ---- GitHub ----

GIT = Repository(key="labels", host="github", name="lab/labels", revision=COMMIT)


def blob(path, size=3, mode="100644"):
    return {"type": "blob", "path": path, "size": size, "sha": BLOB, "mode": mode}


def test_github_lists_the_tree_and_counts_what_is_not_a_file(web):
    web.get = lambda url, params, headers: {
        "tree": [
            blob("dataset/case_1/seg.nii.gz"),
            {"type": "tree", "path": "dataset", "sha": "d" * 40},
            blob("link", mode="120000"),
            {"type": "commit", "path": "module", "sha": "e" * 40, "mode": "160000"},
        ],
        "truncated": False,
    }
    listing = list_files(GIT)
    (file,) = listing.files
    assert file.git_sha1 == BLOB and listing.not_files == 2
    assert (
        file.url
        == f"https://raw.githubusercontent.com/lab/labels/{COMMIT}/dataset/case_1/seg.nii.gz"
    )


def test_a_tree_github_cuts_is_read_folder_by_folder(web):
    folder = "f" * 40

    def get(url, params, headers):
        if url.endswith(COMMIT) and params:
            return {"tree": [blob("top.txt")], "truncated": True}
        if url.endswith(COMMIT):
            return {"tree": [blob("top.txt"), {"type": "tree", "path": "deep", "sha": folder}]}
        assert url.endswith(folder)
        return {"tree": [blob("in.txt")], "truncated": False}

    web.get = get
    assert [f.path for f in list_files(GIT).files] == ["top.txt", "deep/in.txt"]


def test_a_refusal_of_github_names_its_hourly_limit(web):
    def get(url, params, headers):
        raise AccessRefused("refused access (HTTP 403)")

    web.get = get
    with pytest.raises(SourceError, match="60 questions an hour"):
        list_files(GIT)


# ---- S3 ----


def page(objects, token=""):
    """One answer of ListObjectsV2."""
    items = "".join(
        f"<Contents><Key>{key}</Key><Size>{size}</Size><ETag>&quot;{etag}&quot;</ETag></Contents>"
        for key, size, etag in objects
    )
    more = f"<NextContinuationToken>{token}</NextContinuationToken>" if token else ""
    return (
        '<?xml version="1.0"?><ListBucketResult xmlns="http://s3.amazonaws.com/doc/2006-03-01/">'
        f"<IsTruncated>{'true' if token else 'false'}</IsTruncated>{items}{more}</ListBucketResult>"
    )


PAGES = {
    "": page([("scans/", 0, "x"), ("scans/a.h5", 5, "e1-2")], token="more"),
    "more": page([("scans/b c.h5", 6, "e2")]),
}


def bucket(web):
    web.text = lambda url, params: PAGES[params.get("continuation-token", "")]


def pinned(revision, name="open-scans"):
    return Repository(
        key="s", host="s3", name=name, region="us-west-2", prefix="scans/", revision=revision
    )


def test_a_bucket_is_listed_to_its_last_page_and_its_digest_is_the_pin(web):
    bucket(web)
    now = s3.current("open-scans", "us-west-2", "scans/")
    assert [f.path for f in now.files] == [
        "scans/a.h5",
        "scans/b c.h5",
    ]  # the folder mark is no file
    assert now.revision == hashlib.sha256(b"scans/a.h5\t5\te1-2\nscans/b c.h5\t6\te2\n").hexdigest()
    listing = list_files(pinned(now.revision))
    assert listing.files[1].url == "https://open-scans.s3.us-west-2.amazonaws.com/scans/b%20c.h5"
    assert "Authorization" not in str(web.calls)


def test_an_etag_is_never_taken_for_a_checksum(web):
    bucket(web)
    for file in s3.current("open-scans", "us-west-2").files:
        assert file.etag and not (file.md5 or file.sha256 or file.git_sha1)


def test_a_bucket_that_changed_since_its_review_is_refused(web):
    bucket(web)
    with pytest.raises(SourceError, match="changed since it was reviewed"):
        list_files(pinned("0" * 64))


def test_a_closed_bucket_and_a_wrong_region_say_what_is_wrong(web):
    def closed(url, params):
        raise AccessRefused("refused access (HTTP 403)")

    web.text = closed
    with pytest.raises(AccessRefused, match=r"does not let everyone list it.*no AWS credentials"):
        s3.current("closed", "us-west-2")

    def moved(url, params):
        raise SourceError("HTTP 301", 301)

    web.text = moved
    with pytest.raises(SourceError, match=r"is not in us-west-2.*correct its region"):
        s3.current("moved", "us-west-2")


@pytest.mark.parametrize(
    ("body", "why"),
    [
        ('<!DOCTYPE x [<!ENTITY a "b">]><x/>', "not one S3 writes"),
        ("<html>", "not XML"),
        ("<other/>", "not a listing"),
        (page([("a", "many", "e")]), "without its size"),
        (page([("../a", 1, "e")]), "not a plain relative one"),
        (page([("a", 1, "e")]).replace("false", "true"), "stops in the middle"),
    ],
)
def test_a_malformed_listing_is_refused(web, body, why):
    web.text = lambda url, params: body
    with pytest.raises(SourceError, match=why):
        s3.current("open-scans", "us-west-2")


def test_a_bucket_name_with_a_dot_goes_in_the_path():
    assert s3.endpoint("a.b", "eu-west-1") == "https://s3.eu-west-1.amazonaws.com/a.b"


# ---- pinned addresses, and paths ----


def test_pinned_addresses_are_listed_without_asking_anyone(web):
    file = WebFile(name="t.csv", url="https://x.example/d?fileId=1", bytes=4, md5="d" * 32)
    (listed,) = list_files(Repository(key="r", host="https", files=(file,))).files
    assert (listed.path, listed.url, listed.md5) == ("t.csv", file.url, file.md5)
    assert web.calls == []


@pytest.mark.parametrize(
    "path", ["", "/a", "a//b", "../a", "a/../b", "./a", "a\\b", "a\nb", "a/", None, 3]
)
def test_a_path_that_could_leave_its_folder_is_refused(path):
    with pytest.raises(SourceError, match="plain relative"):
        checked_path(path, "a host")
