"""radget.ncit: the NCI Thesaurus FLAT file, read from a recorded excerpt and fetched from a stand-in server."""

import hashlib
import io
import zipfile
from pathlib import Path

import pytest

from radget.curation import ncit
from radget.errors import HostNotAllowed, RadgetError
from tests.http_fakes import FakeHTTP

EXCERPT = Path(__file__).resolve().parent / "fixtures" / "ncit" / "Thesaurus_excerpt.txt"
README = b"26.11e\nEditing of NCI Thesaurus 26.11e was completed on Nov 30, 2026.  Version 26.11e\n"
PAGE = b"<!doctype html>\n<html lang='en'><title>EVS FTP Downloads</title></html>\n"  # what a missing path answers


def concepts():
    with open(EXCERPT, encoding="utf-8") as fh:
        return ncit.parse(fh)


def flat_zip(member="Thesaurus.txt"):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr(member, EXCERPT.read_bytes())
    return buf.getvalue()


def test_parse_reads_names_synonyms_parents_and_types():
    found = concepts()
    thymus = found["C12433"]
    assert thymus.code == "C12433"
    assert thymus.name == "Thymus Gland"  # the display name
    assert thymus.synonyms[0] == "Thymus Gland"  # the first listed: the preferred name
    assert {"Thymus", "THYMUS", "thymus organ"} <= set(thymus.synonyms)
    assert len(thymus.synonyms) == len(set(thymus.synonyms))  # the file repeats some
    assert thymus.parents == ("C13018",)
    assert thymus.semantic_types == ("Body Part, Organ, or Organ Component",)
    assert found["C12427"].name == "Parotid"
    assert found["C12427"].parents == ("C33539", "C12999")
    assert found["C1389"].semantic_types == (
        "Antibiotic",
        "Organic Chemical",
        "Pharmacologic Substance",
    )
    assert found["C32965"].name == "Left Lobe of the Liver"  # no display name: the preferred name
    assert found["C22188"].parents == ()  # a root
    assert "C23327" not in found  # retired
    assert len(found) == 15


def test_parse_refuses_a_line_without_the_files_nine_fields():
    good = "C1\t<iri>\t\tA name\t\t\t\tFinding\t\n"
    with pytest.raises(RadgetError, match="line 2: expected 9 tab-separated fields, found 2"):
        ncit.parse([good, "C2\tonly two\n"])


def test_descendants_follow_the_parents_down():
    assert ncit.descendants(concepts(), ("C22188",)) == {"C22188", "C22164", "C22551", "C22553"}


def test_read_takes_the_flat_file_out_of_its_zip(tmp_path):
    path = tmp_path / "Thesaurus_26.11e.FLAT.zip"
    path.write_bytes(flat_zip())
    assert ncit.read(path)["C12392"].name == "Liver"
    path.write_bytes(flat_zip("Other.txt"))
    with pytest.raises(RadgetError, match=r"holds no Thesaurus\.txt"):
        ncit.read(path)


def test_fetch_records_version_hash_and_size(monkeypatch, tmp_path):
    fake = FakeHTTP().install(monkeypatch)
    data = flat_zip()
    fake.files[f"{ncit.BASE}/ReadMe.txt"] = README
    fake.files[f"{ncit.BASE}/Thesaurus_26.11e.FLAT.zip"] = data

    got = ncit.fetch("latest", tmp_path / "now")

    assert got == {
        "version": "26.11e",
        "file": "Thesaurus_26.11e.FLAT.zip",
        "url": f"{ncit.BASE}/Thesaurus_26.11e.FLAT.zip",
        "sha256": hashlib.sha256(data).hexdigest(),
        "bytes": len(data),
    }
    assert sorted(p.name for p in (tmp_path / "now").iterdir()) == ["Thesaurus_26.11e.FLAT.zip"]

    # an earlier year's release: the folder answers with its downloads page, this year's archive with 404
    fake.files[f"{ncit.BASE}/Thesaurus_25.12e.FLAT.zip"] = PAGE
    fake.gone[f"{ncit.BASE}/archive/25.12e_Release/Thesaurus_25.12e.FLAT.zip"] = 404
    fake.files[f"{ncit.BASE}/archive/2025/25.12e_Release/Thesaurus_25.12e.FLAT.zip"] = data
    old = ncit.fetch("25.12e", tmp_path / "old")
    assert old["url"] == f"{ncit.BASE}/archive/2025/25.12e_Release/Thesaurus_25.12e.FLAT.zip"
    assert old["sha256"] == got["sha256"]


def test_fetch_refuses_what_is_not_a_release(monkeypatch, tmp_path):
    fake = FakeHTTP().install(monkeypatch)
    with pytest.raises(RadgetError, match="not an NCI Thesaurus version"):
        ncit.fetch("../26.11e", tmp_path)
    for url in ncit.urls("26.01a"):
        fake.files[url] = PAGE
    with pytest.raises(RadgetError, match=r"no NCI Thesaurus release 26\.01a"):
        ncit.fetch("26.01a", tmp_path / "missing")
    assert not (tmp_path / "missing" / "Thesaurus_26.01a.FLAT.zip").exists()
    fake.files[f"{ncit.BASE}/ReadMe.txt"] = b"<!doctype html>\n"
    with pytest.raises(RadgetError, match=r"ReadMe\.txt does not start with a version"):
        ncit.fetch("latest", tmp_path / "latest")


def test_fetch_asks_no_host_but_the_nci_s(monkeypatch, tmp_path):
    fake = FakeHTTP().install(monkeypatch)
    url = f"{ncit.BASE}/Thesaurus_26.11e.FLAT.zip"
    fake.files[url] = flat_zip()
    fake.off_host = {url}  # the file now redirects elsewhere
    with pytest.raises(HostNotAllowed):
        ncit.fetch("26.11e", tmp_path)
    fake.off_host = set()
    monkeypatch.setattr(ncit, "HOSTS", ("elsewhere.example",))
    with pytest.raises(HostNotAllowed):
        ncit.fetch("26.11e", tmp_path)
