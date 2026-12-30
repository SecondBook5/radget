"""Public S3 buckets, read without an account and without signing.

A bucket has no commit, so its pin is the digest of its listing: the sha256 of every object's key,
size and ETag. A listing with another digest is refused, because the publisher changed something
that has not been reviewed. An ETag is only a version mark (see hosts.RemoteFile): downloads send
it in If-Match, so an object replaced after the listing is refused, and the sha256 recorded at the
download is radget's own.
"""

from __future__ import annotations

import hashlib
import urllib.parse
import xml.etree.ElementTree as ET

from radget.errors import AccessRefused, SourceError
from radget.fetching import http
from radget.registry import Repository
from radget.sources.hosts import Listing, RemoteFile, checked_path

NAMESPACE = "{http://s3.amazonaws.com/doc/2006-03-01/}"
MOVED = (301, 307, 400)  # what S3 answers when a bucket is in another region


def endpoint(bucket: str, region: str) -> str:
    """The bucket's address. A name with a dot goes in the path, as no certificate covers it."""
    if "." in bucket:
        return f"https://s3.{region}.amazonaws.com/{bucket}"
    return f"https://{bucket}.s3.{region}.amazonaws.com"


def list_files(repository: Repository) -> Listing:
    """Every object under the prefix, once the listing is shown to be the pinned one.

    Raises:
        AccessRefused: the bucket does not let everyone list it.
        SourceError: it is in another region, or its listing differs from the pin.
    """
    listing = current(repository.name, repository.region, repository.prefix)
    if listing.revision != repository.revision:
        raise SourceError(
            f"s3://{repository.name}/{repository.prefix} changed since it was reviewed (its "
            f"listing now has sha256 {listing.revision}): review it, then pin that revision"
        )
    return listing


def current(bucket: str, region: str, prefix: str = "") -> Listing:
    """The bucket's listing as it is now. revision is its digest, which an entry pins."""
    address = endpoint(bucket, region)
    files: list[RemoteFile] = []
    token = ""
    while True:
        page = _page(address, bucket, region, prefix, token)
        files += _objects(page, bucket, address)
        if _text(page, "IsTruncated") != "true":
            break
        token = _text(page, "NextContinuationToken")
        if not token:
            raise SourceError(f"s3://{bucket}: the listing stops in the middle")
    return Listing(api=address, files=files, revision=digest(files))


def digest(files: list[RemoteFile]) -> str:
    """The sha256 of a listing: a line per object, sorted, with its key, size and ETag."""
    lines = sorted(f"{file.path}\t{file.bytes}\t{file.etag}\n" for file in files)
    return hashlib.sha256("".join(lines).encode()).hexdigest()


def _page(address: str, bucket: str, region: str, prefix: str, token: str) -> ET.Element:
    """One page of ListObjectsV2, parsed."""
    asked = {"list-type": "2", "prefix": prefix}
    if token:
        asked["continuation-token"] = token
    try:
        body = http.get_text(f"{address}/", asked)
    except AccessRefused as e:
        raise AccessRefused(
            f"s3://{bucket} in {region} does not let everyone list it (HTTP 403): it is not a "
            "public bucket, or no longer one. radget sends no AWS credentials"
        ) from e
    except SourceError as e:
        if e.code in MOVED:
            raise SourceError(
                f"s3://{bucket} is not in {region} (HTTP {e.code}): correct its region", e.code
            ) from e
        raise
    # A listing needs no document type, and entities in one could make a small answer huge.
    if "<!DOCTYPE" in body or "<!ENTITY" in body:
        raise SourceError(f"s3://{bucket}: the listing is not one S3 writes")
    try:
        page = ET.fromstring(body)
    except ET.ParseError as e:
        raise SourceError(f"s3://{bucket}: the listing is not XML ({e})") from e
    if page.tag != f"{NAMESPACE}ListBucketResult":
        raise SourceError(f"s3://{bucket}: the answer is not a listing")
    return page


def _text(element: ET.Element, name: str) -> str:
    return element.findtext(f"{NAMESPACE}{name}", default="")


def _objects(page: ET.Element, bucket: str, address: str) -> list[RemoteFile]:
    """The objects of a page. A key that ends in "/" with no bytes only marks a folder."""
    found = []
    for item in page.findall(f"{NAMESPACE}Contents"):
        key, size = _text(item, "Key"), _text(item, "Size")
        if key.endswith("/") and size == "0":
            continue
        if not size.isdecimal():
            raise SourceError(f"s3://{bucket} lists an object without its size")
        path = checked_path(key, f"s3://{bucket}")
        found.append(
            RemoteFile(
                path=path,
                bytes=int(size),
                url=f"{address}/{urllib.parse.quote(path)}",
                etag=_text(item, "ETag").strip('"'),
            )
        )
    return found
