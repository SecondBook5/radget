"""The MIDRC source against the live commons (opt-in: RADGET_LIVE_MIDRC=1, and MIDRC_CREDENTIALS set).

The other MIDRC tests use a stand-in shaped like the answers data.midrc.org gave on 2026-12-07. This one asks
the commons: a token, the index record of one open CT object, a signed URL, and the first bytes of the file
through a ranged GET. Nothing else is downloaded. Run it before a release and when the commons is in doubt.
"""

import os
import urllib.parse
import urllib.request

import pytest

from radget.errors import RadgetError
from radget.sources import midrc

live = pytest.mark.skipif(
    os.environ.get("RADGET_LIVE_MIDRC") != "1" or not os.environ.get(midrc.CREDENTIALS_VAR),
    reason="set RADGET_LIVE_MIDRC=1 and MIDRC_CREDENTIALS to ask the live MIDRC commons",
)
# An open CT series zip of the Open-R1 project (526,804 bytes), listed by the index on 2026-12-07.
KNOWN = "dg.MD1R/6857dd33-c9e0-46da-8184-1dde4000c04f"


@live
def test_one_known_object_is_listed_signed_and_served_in_ranges():
    tok = midrc.access_token()
    (rec,) = midrc.records([KNOWN], tok)
    assert (rec["modality"], rec["project_id"], rec["file_size"]) == ("CT", "Open-R1", 526804)
    assert midrc.MD5.match(rec["md5sum"]) and midrc.is_open(rec)
    url = midrc.Signer()({"object_id": midrc.uuid_of(KNOWN), "midrc_object_id": KNOWN})
    assert urllib.parse.urlsplit(url).hostname in midrc.STORAGE_HOSTS
    with urllib.request.urlopen(
        urllib.request.Request(url, headers={"Range": "bytes=0-3"}), timeout=60
    ) as r:
        assert r.status == 206 and r.headers["Content-Range"] == "bytes 0-3/526804"
        assert r.read() == b"PK\x03\x04"  # a ZIP archive, kept packed


@live
def test_an_unknown_object_is_refused_by_id():
    unknown = "dg.MD1R/fa4ef00d-aaaa-4bbb-8ccc-fa4ef00dffff"
    with pytest.raises(RadgetError, match=unknown):
        midrc.records([unknown])
