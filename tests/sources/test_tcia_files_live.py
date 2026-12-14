"""The registered tcia_files companions against TCIA's live site API (opt-in: RADGET_LIVE_TCIA=1).

The other tcia_files tests use recorded answers (tests/fixtures/tcia), and the registry pins each companion's
files as TCIA served them on 2026-12-01, so neither can notice a page that changed since. This one asks TCIA:
per cohort, the listing of each of its pages and one HEAD request per file, nothing downloaded. A file that is
new on a page, gone, or of another size makes it fail, as it would stop a manifest build. Run it before a
release and when a registered page is in doubt.
"""

import os
import shutil

import pytest

from radget import registry
from radget.cohort import manifests
from radget.sources import tcia_aspera, tcia_files
from tests.test_registry import TCIA_PAGES

live = pytest.mark.skipif(
    os.environ.get("RADGET_LIVE_TCIA") != "1",
    reason="set RADGET_LIVE_TCIA=1 to ask TCIA's live site API",
)


@live
@pytest.mark.parametrize("did", sorted(TCIA_PAGES))
def test_a_cohorts_tcia_pages_still_hold_exactly_their_pinned_files(did, tmp_path):
    ds = registry.get(did)
    comps = [c for c in ds.companions if c.source == "tcia_files"]
    summary = tcia_files.build_manifest(ds, comps, tmp_path, release=tcia_files.current_release())
    rows = {
        (r["accession"], r["file_name"]): (int(r["bytes"]), r["sha256"])
        for r in manifests.rows(tmp_path, summary)
    }
    assert rows == {(c.accession, f.name): (f.bytes, f.sha256) for c in comps for f in c.files}


@live
@pytest.mark.skipif(
    shutil.which("ascli") is None, reason="listing an IBM Aspera package needs IBM's ascli"
)
@pytest.mark.parametrize("did", ["brain_mets_lung_mri_path_segs", "lung_fused_ct_pathology"])
def test_a_datasets_tcia_page_still_holds_exactly_its_aspera_packages(did, tmp_path):
    ds = registry.get(did)
    release = tcia_aspera.current_release()
    if ds.source == "tcia_aspera":
        summary = tcia_aspera.build_images(
            ds, tmp_path, groups=ds.group_names, shards=1, release=release
        )
    else:
        comps = [c for c in ds.companions if c.source == "tcia_aspera"]
        summary = tcia_aspera.build_manifest(ds, comps, tmp_path, release=release)
    assert summary["objects"] == len(list(manifests.rows(tmp_path, summary)))


def test_every_registered_dataset_with_aspera_packages_is_covered():  # offline, as below
    assert {
        d.dataset_id
        for d in registry.load().values()
        if "tcia_aspera" in (d.source, *(c.source for c in d.companions))
    } == {"brain_mets_lung_mri_path_segs", "lung_fused_ct_pathology"}


def test_every_registered_tcia_files_companion_is_covered():  # offline: a new companion needs its line in TCIA_PAGES
    registered = {
        d.dataset_id: {c.accession for c in d.companions if c.source == "tcia_files"}
        for d in registry.load().values()
    }
    assert {did: pages for did, pages in registered.items() if pages} == TCIA_PAGES
