"""radget catalog update and promote: the upstream file at a pinned commit, and reviewed rows, offline."""

import base64
import csv
import hashlib
import io
import json
import re
from pathlib import Path
from types import SimpleNamespace

import pytest

from radget import api, registry
from radget.api import lookup as lookup_api
from radget.curation import catalog_updates
from radget.discovery import catalog
from radget.errors import AccessRefused, RadgetError, SourceError
from tests.http_fakes import FakeHTTP

COMMIT = "0123456789abcdef0123456789abcdef01234567"
DATASETS = registry.load()
LIDC_NAME, LIDC_PMID = DATASETS["lidc_idri"].catalog[0]
ROWS = catalog.lock()["rows"]
# Upstream's LICENSE as NOTICE reproduces it (the text below its line of dashes).
LICENCE = re.split(
    r"^-{20,}$",
    (Path(__file__).resolve().parent.parent / "NOTICE").read_text(encoding="utf-8"),
    flags=re.M,
)[-1]


def rows_of(data: bytes):
    reader = csv.DictReader(io.StringIO(data.decode()))
    return reader.fieldnames, list(reader)


def csv_of(fields, rows) -> bytes:
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=fields, lineterminator="\n")
    w.writeheader()
    w.writerows(rows)
    return buf.getvalue().encode()


def edited(drop=(), add=(), change=None, without=None) -> bytes:
    """The bundled catalog with rows dropped (by name), rows added, cells changed or a column left out."""
    fields, rows = rows_of(catalog.CATALOG.read_bytes())
    rows = [r for r in rows if r["name"] not in drop]
    for r in rows:
        for (name, col), value in (change or {}).items():
            if r["name"] == name:
                r[col] = value
    rows += [{**rows[0], **extra} for extra in add]
    if without:
        fields = [f for f in fields if f != without]
        rows = [{k: v for k, v in r.items() if k != without} for r in rows]
    return csv_of(fields, rows)


def upstream(monkeypatch, data: bytes, licence="BSD-2-Clause", text=LICENCE, history="ahead"):
    """GitHub as a fake: one commit that changed the catalog file (on main's history: ahead), its licence, the file."""
    fake = FakeHTTP().install(monkeypatch)
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)
    monkeypatch.delenv("GH_TOKEN", raising=False)

    def get(url, params, headers):
        assert headers["Accept"] == "application/vnd.github+json"
        if url == f"{catalog_updates.GITHUB_API}/commits":
            assert params["path"] == "data/radiology_db.csv" and params["per_page"] == "1"
            if params.get("sha") == "nosuch":
                raise SourceError(f"{url}: HTTP 404 Not Found", 404)
            return [{"sha": COMMIT, "commit": {"committer": {"date": "2026-12-01T09:00:00Z"}}}]
        if url == catalog_updates.GITHUB_API:
            return {"default_branch": "main"}
        if url == f"{catalog_updates.GITHUB_API}/compare/{COMMIT}...main":
            return {"status": history}
        if url == f"{catalog_updates.GITHUB_API}/license":
            assert params == {"ref": COMMIT}
            content = base64.encodebytes(
                text.encode()
            ).decode()  # GitHub breaks its base64 into lines
            return {"license": {"spdx_id": licence}, "content": content, "encoding": "base64"}
        raise AssertionError(url)

    fake.get = get
    fake.files[f"{catalog_updates.RAW}/{COMMIT}/data/radiology_db.csv"] = data
    return fake


def test_the_diff_compares_cells_not_line_endings():
    """The upstream file ends its lines with CRLF; a copy written with LF holds the same rows."""
    c = catalog_updates.diff(catalog.CATALOG.read_bytes(), edited())
    assert (
        c["rows_before"] == c["rows_after"] == ROWS
        and c["added"] == c["removed"] == c["changed"] == []
    )
    assert b"\r\n" in catalog.CATALOG.read_bytes() and b"\r\n" not in edited()


def test_update_shows_what_changes_and_writes_nothing(bundle, monkeypatch):
    first = rows_of(catalog.CATALOG.read_bytes())[1][0]["name"]
    new = edited(
        drop=["Merlin"],
        add=[{"name": "Made-up CT set", "pmid": "1234567"}],
        change={(first, "num_images"): "1"},
    )
    before = (catalog.CATALOG.read_bytes(), catalog.LOCK.read_bytes())
    fake = upstream(monkeypatch, new)
    r = catalog_updates.update(DATASETS, "main")
    assert fake.calls[0][2]["sha"] == "main"
    assert r["commit"] == COMMIT and r["licence"] == "BSD-2-Clause" and r["applied"] is False
    assert r["sha256"] == hashlib.sha256(new).hexdigest() and r["rows"] == ROWS
    assert r["problems"] == [] and r["registry_links_lost"] == [] and r["unchanged"] is False
    c = r["changes"]
    assert c["added"] == ["Made-up CT set"] and c["removed"] == ["Merlin"]
    assert c["changed"] == [{"name": first, "columns": ["num_images"]}] and c[
        "changed_columns"
    ] == {"num_images": 1}
    assert (catalog.CATALOG.read_bytes(), catalog.LOCK.read_bytes()) == before


def test_update_applies_the_file_and_its_lock_on_request(bundle, monkeypatch):
    new = edited(add=[{"name": "Made-up CT set", "pmid": "1234567"}])
    upstream(monkeypatch, new)
    r = api.catalog_update("latest", execute=True, verbose=False)
    assert r["applied"] is True and "865cb16" not in r["next"]
    assert (
        f"name commit {COMMIT[:7]} (2026-12-01) in NOTICE and src/radget/data/README.md"
        in r["next"]
    )
    assert (
        f"give the row count {ROWS + 1} in README.md, docs/search.md, src/radget/data/README.md"
        in r["next"]
    )
    assert catalog.CATALOG.read_bytes() == new
    lock = json.loads(catalog.LOCK.read_text(encoding="utf-8"))
    assert (
        lock["commit"] == COMMIT
        and lock["committed"] == "2026-12-01T09:00:00Z"
        and lock["rows"] == ROWS + 1
    )
    assert lock["sha256"] == hashlib.sha256(new).hexdigest() and lock["bytes"] == len(new)
    assert lock["licence"] == "BSD-2-Clause"
    assert "Made-up CT set" in set(catalog.load()["name"])


def test_the_same_file_at_the_same_commit_is_left_alone(bundle, monkeypatch):
    upstream(monkeypatch, catalog.CATALOG.read_bytes())
    lock = json.loads(catalog.LOCK.read_text(encoding="utf-8"))
    lock["commit"] = COMMIT
    catalog.LOCK.write_text(json.dumps(lock))
    r = catalog_updates.update(DATASETS, execute=True)
    assert r["unchanged"] is True and r["applied"] is False and r["changes"]["changed"] == []
    assert json.loads(catalog.LOCK.read_text(encoding="utf-8")) == lock


@pytest.mark.parametrize(
    ("data", "licence", "problem"),
    [
        (edited(without="pmid"), "BSD-2-Clause", "missing columns: pmid"),
        (
            edited(change={(LIDC_NAME, "pmid"): "not a number"}),
            "BSD-2-Clause",
            "pmid: 1 rows are not whole numbers",
        ),
        (
            edited(change={(LIDC_NAME, "verified"): "2"}),
            "BSD-2-Clause",
            "verified: 1 rows are neither 1, 0 nor empty",
        ),
        (
            edited(change={(LIDC_NAME, "name"): "Merlin"}),
            "BSD-2-Clause",
            "name: 1 rows repeat the name of another row",
        ),
        (edited(), "MIT", "licence at 0123456 is MIT, not BSD-2-Clause"),
    ],
)
def test_a_file_search_cannot_read_or_under_other_terms_is_refused(
    bundle, monkeypatch, data, licence, problem
):
    upstream(monkeypatch, data, licence)
    before = catalog.CATALOG.read_bytes()
    r = catalog_updates.update(DATASETS)
    assert any(problem in p for p in r["problems"]) and r["changes"] is None
    with pytest.raises(RadgetError, match="was not written"):
        catalog_updates.update(DATASETS, execute=True)
    assert catalog.CATALOG.read_bytes() == before


def test_a_file_that_drops_a_row_the_registry_links_to_is_not_written(bundle, monkeypatch):
    upstream(monkeypatch, edited(drop=[LIDC_NAME]))
    r = catalog_updates.update(DATASETS)
    assert r["registry_links_lost"] == [f"lidc_idri: {LIDC_NAME} (PubMed {LIDC_PMID})"]
    with pytest.raises(RadgetError, match="registry entries lose their rows"):
        catalog_updates.update(DATASETS, execute=True)


def test_a_licence_text_other_than_the_one_notice_reproduces_is_refused(bundle, monkeypatch):
    changed = LICENCE.replace(
        "Copyright (c) 2026, Pachter Lab", "Copyright (c) 2026-2027, Pachter Lab"
    )
    upstream(monkeypatch, edited(), text=changed)
    r = catalog_updates.update(DATASETS)
    assert (
        len(r["problems"]) == 1
        and "copyright line: 'Copyright (c) 2026-2027, Pachter Lab'" in r["problems"][0]
    )
    with pytest.raises(
        RadgetError, match=r"reproduce it in NOTICE and src/radget/curation/pubmed\.py"
    ):
        catalog_updates.update(DATASETS, execute=True)
    upstream(monkeypatch, edited(), text="")
    assert "copyright line: 'none'" in catalog_updates.update(DATASETS)["problems"][0]
    monkeypatch.setattr(
        catalog, "DATA", bundle / "site-packages" / "radget" / "data"
    )  # an installed copy
    upstream(monkeypatch, edited(), text=changed)
    assert catalog_updates.update(DATASETS)["problems"] == []  # no NOTICE to compare with


def test_a_ref_off_upstreams_default_branch_is_refused(bundle, monkeypatch):
    for history in ("behind", "diverged"):
        upstream(monkeypatch, edited(), history=history)
        with pytest.raises(
            RadgetError,
            match="is not on the history of pachterlab/radiology_dataset_db's main branch",
        ):
            catalog_updates.update(DATASETS, COMMIT)
    fake = upstream(monkeypatch, edited(), history="identical")
    assert catalog_updates.update(DATASETS, COMMIT)["commit"] == COMMIT
    fake = upstream(monkeypatch, edited(), history="diverged")
    assert (
        catalog_updates.update(DATASETS)["commit"] == COMMIT
    )  # latest: the default branch itself, no comparison
    assert not [c for c in fake.calls if "/compare/" in c[1]]


def test_a_github_token_goes_to_the_api_only_and_is_never_recorded(bundle, monkeypatch):
    fake = upstream(monkeypatch, edited())
    monkeypatch.setenv("GH_TOKEN", "made-up-token")
    r = catalog_updates.update(DATASETS, "main")
    api_calls = [c for c in fake.calls if c[0] == "GET"]
    assert len(api_calls) == 4 and all(
        c[3]["Authorization"] == "Bearer made-up-token" for c in api_calls
    )
    assert [c[3] for c in fake.calls if c[0] == "DOWNLOAD"] == [None]
    assert "made-up-token" not in json.dumps(r)

    def refuse(url, params, headers):
        raise AccessRefused(f"{url}: HTTP 403")

    fake.get = refuse
    with pytest.raises(RadgetError, match="is the token in GITHUB_TOKEN or GH_TOKEN valid"):
        catalog_updates.update(DATASETS)
    monkeypatch.delenv("GH_TOKEN")
    with pytest.raises(RadgetError, match="without a token: set GITHUB_TOKEN"):
        catalog_updates.update(DATASETS)


def test_an_unknown_or_malformed_ref_is_an_error(bundle, monkeypatch):
    fake = upstream(monkeypatch, edited())
    with pytest.raises(RadgetError, match="no commit, tag or branch 'nosuch'"):
        catalog_updates.update(DATASETS, "nosuch")
    with pytest.raises(RadgetError, match="not a commit, tag or branch name"):
        catalog_updates.update(DATASETS, "main; rm")
    fake.get = lambda url, params, headers: [
        {"sha": "../../elsewhere", "commit": {"committer": {"date": "x"}}}
    ]
    with pytest.raises(SourceError, match="as the commit id"):
        catalog_updates.update(DATASETS)


# ----------------------------------------------------------------------------- promote

REVIEW_ROW = {
    "verified": "1",
    "name": "Made-up MR set",
    "num_images": "",
    "num_patients": "40",
    "modalities": "MRI",
    "body_regions": "brain",
    "additional_data": "segmentation",
    "dataset_link": "https://zenodo.org/records/1",
    "link_works": "TRUE",
    "paper_title": "A made-up MRI dataset.",
    "paper_link": "https://doi.org/10.0000/made-up",
    "paper_year": "2026",
    "paper_authors": "Doe J",
    "paper_journal": "Journal of made-up data",
    "pmid": "1234567",
    "paper_citation_count": "",
    "mesh_terms": "Humans,Magnetic Resonance Imaging",
    "pubmed_matches": "[['dataset[ti]'], ['MRI[tiab]']]",
    "dataset_is_available": "TRUE",
    "mesh_terms_in_pubmed_matches": "",
    "date_added": "2026-11-17T12:00:00Z",
    "Comments": "",
}


def review_file(path, rows):
    fields = [*catalog.COLUMNS, "radget_source", "candidate_links", "abstract"]
    path.write_bytes(csv_of(fields, [{**dict.fromkeys(fields, ""), **r} for r in rows]))
    return path


def test_promote_adds_reviewed_rows_on_request_and_search_finds_them(bundle):
    review = review_file(
        bundle / "review.csv",
        [
            REVIEW_ROW,
            {**REVIEW_ROW, "verified": "", "name": "", "pmid": "7654321"},
            {**REVIEW_ROW, "name": LIDC_NAME, "pmid": str(LIDC_PMID)},
        ],
    )
    before = catalog.ADDITIONS.read_bytes()
    r = catalog_updates.promote(review)
    assert r["to_add"] == [{"name": "Made-up MR set", "pmid": 1234567}] and r["to_reject"] == []
    assert r["pending"] == 1 and r["already_in_catalog"] == [f"{LIDC_NAME} (PubMed {LIDC_PMID})"]
    assert (
        r["problems"] == [] and r["applied"] is False and catalog.ADDITIONS.read_bytes() == before
    )

    r = api.catalog_promote(review, execute=True, verbose=False)
    assert r["applied"] is True
    fields, rows = rows_of(catalog.ADDITIONS.read_bytes())
    assert tuple(fields) == catalog.COLUMNS and rows == [REVIEW_ROW]
    hits = catalog.search(DATASETS, ["made-up"], modality="MR", region="brain", verified=True)
    assert [(h["name"], h["catalog"], h["verified"], h["radget_source"]) for h in hits] == [
        ("Made-up MR set", "radget", True, "zenodo")
    ]
    lidc = [h for h in catalog.search(DATASETS, ["lidc"]) if h["origin"] == "catalog"]
    assert lidc[0]["catalog"] == "radiology_dataset_db"

    again = catalog_updates.promote(review, execute=True)
    assert again["to_add"] == [] and again["applied"] is False
    assert "Made-up MR set (PubMed 1234567)" in again["already_in_catalog"]


def test_promote_is_all_or_nothing(bundle):
    review = review_file(
        bundle / "review.csv",
        [
            REVIEW_ROW,
            {
                **REVIEW_ROW,
                "pmid": "7654321",
                "name": "Other set",
                "verified": "yes",
                "modalities": "MR",
            },
            {**REVIEW_ROW, "pmid": "7654322", "name": "Merlin", "num_patients": "about 40"},
        ],
    )
    before = catalog.ADDITIONS.read_bytes()
    r = catalog_updates.promote(review)
    assert [p.split(": ", 1)[1] for p in r["problems"]] == [
        "verified must be 1 (a public dataset, fields checked) or 0 (rejected)",
        "modalities has MR; use CT, MRI, PET, US, X-ray",
        "num_patients must be a whole number or empty",
        "the catalog or another reviewed row already has a dataset named 'Merlin'",
    ]
    assert r["problems"][0].startswith("line 3 (PubMed 7654321)")
    with pytest.raises(RadgetError, match="nothing was added"):
        catalog_updates.promote(review, execute=True)
    assert catalog.ADDITIONS.read_bytes() == before


def test_promote_needs_the_catalog_columns(bundle):
    other = bundle / "other.csv"
    other.write_text("name,pmid\nX,1\n")
    with pytest.raises(RadgetError, match="lacks catalog columns"):
        catalog_updates.promote(other)
    with pytest.raises(RadgetError, match="no such review file"):
        catalog_updates.promote(bundle / "missing.csv")


def test_a_rejected_paper_needs_no_name_and_never_reaches_search(bundle):
    rejected = {
        **dict.fromkeys(REVIEW_ROW, ""),
        "verified": "0",
        "pmid": "7654321",
        "paper_title": "A made-up survey of imaging archives.",
        "Comments": "a survey, not a dataset",
    }
    review = review_file(
        bundle / "review.csv", [rejected, {**rejected, "pmid": "", "paper_title": ""}]
    )
    r = catalog_updates.promote(review)
    assert [p.split(": ", 1)[1] for p in r["problems"]] == [
        "pmid is not a PubMed id",
        "paper_title is empty",
    ]
    review = review_file(bundle / "review.csv", [rejected])
    additions = catalog.ADDITIONS.read_bytes()
    r = catalog_updates.promote(review, execute=True)
    assert r["to_reject"] == [
        {"pmid": 7654321, "paper_title": "A made-up survey of imaging archives."}
    ]
    assert (
        r["to_add"] == [] and r["applied"] is True and catalog.ADDITIONS.read_bytes() == additions
    )
    fields, rows = rows_of(catalog.REJECTED.read_bytes())
    assert tuple(fields) == catalog.REJECTED_COLUMNS and len(rows) == 1
    assert (
        rows[0]["pmid"] == "7654321"
        and rows[0]["reason"] == "a survey, not a dataset"
        and rows[0]["date_rejected"]
    )
    assert catalog.rejected() == {7654321} and 7654321 not in set(catalog.load()["pmid"])
    assert not catalog.search(DATASETS, ["survey of imaging archives"])
    again = catalog_updates.promote(review, execute=True)
    assert again["already_rejected"] == ["PubMed 7654321"] and again["applied"] is False
    assert len(rows_of(catalog.REJECTED.read_bytes())[1]) == 1


def promoted(bundle):
    """The catalog with REVIEW_ROW promoted."""
    catalog_updates.promote(review_file(bundle / "review.csv", [REVIEW_ROW]), execute=True)
    assert "Made-up MR set" in set(catalog.load()["name"])


def test_an_update_that_adds_a_promoted_paper_supersedes_its_promoted_row(bundle, monkeypatch):
    promoted(bundle)
    new = edited(add=[{"name": "Made-up MR set", "pmid": REVIEW_ROW["pmid"]}])
    upstream(monkeypatch, new)
    r = catalog_updates.update(DATASETS)
    assert r["problems"] == [] and r["superseded_additions"] == [1234567]
    assert len(rows_of(catalog.ADDITIONS.read_bytes())[1]) == 1  # nothing written yet
    r = catalog_updates.update(DATASETS, execute=True)
    assert r["applied"] is True and rows_of(catalog.ADDITIONS.read_bytes())[1] == []
    df = catalog.load()
    assert list(df[df["pmid"] == 1234567]["catalog"]) == ["radiology_dataset_db"]
    assert catalog_updates.check(df) == []


def test_an_update_whose_row_takes_a_promoted_rows_name_is_refused(bundle, monkeypatch):
    promoted(bundle)
    upstream(monkeypatch, edited(add=[{"name": "made-up MR set", "pmid": "7654321"}]))
    r = catalog_updates.update(DATASETS)
    assert r["problems"] == [
        "radiology_db_additions.csv: 'Made-up MR set' (PubMed 1234567) is also the name of a row of the new file"
    ]
    with pytest.raises(RadgetError, match="was not written"):
        catalog_updates.update(DATASETS, execute=True)


def test_registry_links_to_promoted_rows_count_as_kept(bundle, monkeypatch):
    promoted(bundle)
    upstream(monkeypatch, edited())
    linked = {
        **DATASETS,
        "made_up": SimpleNamespace(dataset_id="made_up", catalog=[("Made-up MR set", 1234567)]),
    }
    r = catalog_updates.update(linked)
    assert r["registry_links_lost"] == [] and r["superseded_additions"] == []


def test_a_review_file_saved_in_another_encoding_stops_with_a_message(bundle):
    review = bundle / "cp1252.csv"
    fields = [*catalog.COLUMNS, "radget_source", "candidate_links", "abstract"]
    row = {
        **dict.fromkeys(fields, ""),
        **REVIEW_ROW,
        "paper_title": "A made-up Sjögren's syndrome MRI dataset.",
    }
    review.write_bytes(csv_of(fields, [row]).decode().encode("cp1252"))
    with pytest.raises(
        RadgetError, match=r"is not UTF-8 text .* save it from the spreadsheet as CSV UTF-8"
    ):
        catalog_updates.promote(review)


def test_an_installed_copy_refuses_to_write_the_catalog(bundle, monkeypatch):
    fake = upstream(monkeypatch, edited())
    monkeypatch.setattr(catalog, "DATA", bundle / "site-packages" / "radget" / "data")
    review = review_file(bundle / "review.csv", [REVIEW_ROW])
    before = {p: p.read_bytes() for p in bundle.iterdir() if p.is_file() and p != review}
    for run in (
        lambda: catalog_updates.update(DATASETS, execute=True),
        lambda: catalog_updates.promote(review, execute=True),
    ):
        with pytest.raises(
            RadgetError, match="this copy of radget is installed, not run from a clone"
        ):
            run()
    assert fake.calls == [] and {p: p.read_bytes() for p in before} == before
    assert (
        catalog_updates.promote(review)["to_add"]
        and catalog_updates.update(DATASETS)["problems"] == []
    )  # previews still work


def test_the_search_summary_credits_each_row_to_its_catalog(bundle, monkeypatch):
    promoted(bundle)
    lines = []
    monkeypatch.setattr(lookup_api, "log", lines.append)
    api.search(["lidc", "made-up"], json=True)
    upstream_rows = sum(
        h.get("catalog") == "radiology_dataset_db"
        for h in catalog.search(DATASETS, ["lidc", "made-up"])
    )
    assert lines[-1].endswith(
        f"matches: 1 registered; {upstream_rows} from radiology_dataset_db (Pachter Lab, BSD 2-Clause); "
        "1 reviewed for radget (radget catalog promote)"
    )
    api.search(["no-such-word-anywhere"], json=True)
    assert lines[-1] == "0 matches"
