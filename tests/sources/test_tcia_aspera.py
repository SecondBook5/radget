"""TCIA's IBM Aspera packages (sources/tcia_aspera.py): TCIA's recorded answers, and a stand-in for ascli."""

import json
import os
import threading

import pytest

from radget import api, registry
from radget.api import sources as source_api
from radget.errors import ConfigError, LicenceNotAccepted, RadgetError, Stopped
from radget.sources import tcia_aspera as ta
from radget.sources import tcia_site
from tests import fake_index, registry_helpers
from tests.fake_ascli import FakeAscli, link
from tests.http_fakes import FakeHTTP
from tests.sources.test_tcia_files import AML, RADIOGENOMICS, Site, companion, config_with

DATASET = "tcia_files_cptac_aml"


@pytest.fixture
def site(monkeypatch):
    s = Site(FakeHTTP().install(monkeypatch))
    s.download_of(AML, 1)["download_url"] = (
        link()
    )  # CPTAC-AML: a series list, an Aspera package, a spreadsheet
    return s


@pytest.fixture
def ascli(tmp_path, monkeypatch):
    return FakeAscli(tmp_path, monkeypatch).install()


def rows(files="*", **kw):
    return source_api.tcia("CPTAC-AML", files=files, json=True, verbose=False, **kw)


def fetch(root, files="*", name="CPTAC-AML", **kw):
    with fake_index.fixed_provenance():
        return source_api.tcia(name, download=True, files=files, root=root, verbose=False, **kw)


def stored(root, source="tcia_aspera"):
    return sorted(p for p in (root / DATASET / "companions" / source).rglob("*") if p.is_file())


def test_packages_are_left_out_unless_asked_for(tmp_path, site, ascli):
    assert [r["status"] for r in rows()] == ["not fetched", "not fetched", "fetched"]
    assert rows()[1]["reason"] == tcia_site.ASPERA and "--aspera" in tcia_site.ASPERA
    fetch(tmp_path / "root")
    assert (
        not ascli.calls("browse") and not ascli.calls("receive") and not stored(tmp_path / "root")
    )


def test_with_aspera_a_package_is_listed_by_counts_only(site, ascli):
    listed = rows(aspera=True)
    assert [r["status"] for r in listed] == ["not fetched", "fetched", "fetched"]
    package = listed[1]
    assert (package["bytes"], package["file"]) == (27, None)
    assert "2 file(s)" in package["reason"] and ".svs" not in json.dumps(listed)
    assert (
        rows("two*", aspera=True)[1]["bytes"] == 16
    )  # narrowed by name, like the page's plain files
    assert len(rows("*.nomatch", aspera=True)) == 1  # the series list, which is never fetched


def test_a_package_is_downloaded_verified_and_stored_by_object_id(tmp_path, site, ascli):
    root = tmp_path / "root"
    got = fetch(root, aspera=True)
    assert got["dataset"] == DATASET and got["verify"]["passed"]
    assert [r["source"] for r in got["verify"]["reports"]] == ["tcia_files", "tcia_aspera"]
    files = stored(root)
    assert sorted(f.read_text() for f in files) == ["first slide", "the second slide"]
    assert all(f.suffix == ".svs" and f.stem == f.parent.name for f in files)
    assert all(f.parts[-4:-2] == ("pathology_images", f.stem[:2]) for f in files)
    assert len(stored(root, "tcia_files")) == 1  # the page's spreadsheet came too
    (summary,) = (root / DATASET / "manifests").glob("tcia_aspera/*/summary.json")
    assert (
        "made-up one" not in json.dumps(got) + summary.read_text()
    )  # a file's name may carry an identifier
    assert not (root / DATASET / "companions" / "tcia_aspera" / ta.STAGING).exists()
    fetch(root, aspera=True)
    assert len(ascli.calls("receive")) == 1  # one run for both files, and none when they are there


def test_files_of_the_same_name_come_in_separate_runs(tmp_path, site, ascli):
    ascli.files = {
        "/a/image.svs": "first",
        "/b/Image.svs": "second",
    }  # the same on a disk that ignores case
    ascli.install()
    assert fetch(tmp_path / "root", aspera=True)["verify"]["passed"]
    assert sorted(f.read_text() for f in stored(tmp_path / "root")) == ["first", "second"]
    assert len(ascli.calls("receive")) == 2


@pytest.mark.parametrize(("limit", "value"), [("BATCH_FILES", 1), ("BATCH_BYTES", 20)])
def test_a_run_fetches_only_so_much(tmp_path, site, ascli, monkeypatch, limit, value):
    monkeypatch.setattr(ta, limit, value)
    assert fetch(tmp_path / "root", aspera=True)["verify"]["passed"]
    assert len(ascli.calls("receive")) == 2


@pytest.mark.parametrize("workers", [1, 8])
def test_a_run_that_fails_is_made_again_and_not_once_per_file(
    tmp_path, site, ascli, monkeypatch, workers
):
    monkeypatch.setattr("time.sleep", lambda _: None)
    ascli.files = {f"/{k}.svs": f"slide {k}" for k in range(20)}
    ascli.error, ascli.fails, ascli.times = "Unable to connect", ["receive"], 1
    ascli.install()
    assert fetch(tmp_path / "root", aspera=True, workers=workers)["verify"]["passed"]
    assert len(ascli.calls("receive")) == 2 and len(stored(tmp_path / "root")) == 20


def test_a_server_that_never_answers_is_asked_three_times(tmp_path, site, ascli, monkeypatch):
    monkeypatch.setattr("time.sleep", lambda _: None)
    ascli.error, ascli.fails = "Unable to connect", ["receive"]
    ascli.install()
    got = fetch(tmp_path / "root", aspera=True)
    assert (
        not got["verify"]["passed"]
        and len(ascli.calls("receive")) == 3
        and not stored(tmp_path / "root")
    )


def test_a_file_its_run_did_not_place_is_asked_for_alone(tmp_path, site, ascli, monkeypatch):
    monkeypatch.setattr("time.sleep", lambda _: None)
    ascli.lost = ["/slides/two.svs"]
    ascli.install()
    assert not fetch(tmp_path / "root", aspera=True)["verify"]["passed"]
    assert [f.read_text() for f in stored(tmp_path / "root")] == ["first slide"]
    assert [len(a) for a in ascli.asked()] == [2, 1, 1, 1] and ascli.asked()[1] == [
        "/slides/two.svs"
    ]


def test_a_file_the_server_cannot_send_takes_no_other_with_it(tmp_path, site, ascli, monkeypatch):
    """ascli fails when one file of a run does, though it placed the others: each is then asked for alone."""
    monkeypatch.setattr("time.sleep", lambda _: None)
    ascli.files = {f"/{k}.svs": f"slide {k}" for k in range(5)}
    ascli.broken = ["/2.svs"]
    ascli.install()
    assert not fetch(tmp_path / "root", aspera=True)["verify"]["passed"]
    assert sorted(f.read_text() for f in stored(tmp_path / "root")) == [
        "slide 0",
        "slide 1",
        "slide 3",
        "slide 4",
    ]
    assert [len(a) for a in ascli.asked()] == [5] + [
        1
    ] * 7  # the others once, the broken one three times
    ascli.broken = []
    ascli.install()
    assert fetch(tmp_path / "root", aspera=True)["verify"]["passed"]  # a rerun finishes


def some_rows():
    """Manifest rows of the made-up package's two files."""
    named = {"/slides/made-up one.svs": 11, "/slides/two.svs": 16}
    return [
        {
            "object_id": f"id{n}",
            "stored_name": f"id{n}.svs",
            "relpath": f"x/id{n}",
            "file_name": name,
        }
        | {"url": link(), "bytes": str(size)}
        for n, (name, size) in enumerate(named.items())
    ]


def test_two_runs_at_once_keep_their_files_apart(tmp_path, ascli, monkeypatch):
    """A run must never take up, or throw away, a file that another is still writing."""
    one, two = ta.fetcher("r", None), ta.fetcher("r", None)
    one.plan(some_rows(), tmp_path, threading.Event())
    half = one.staging / "0" / "half-written.svs"
    half.parent.mkdir(parents=True)
    half.write_text("half")
    two.plan(some_rows(), tmp_path, threading.Event())
    two.staging.mkdir(parents=True)
    two.finish()
    assert half.exists() and one.staging != two.staging
    monkeypatch.setattr(ta, "ABANDONED", -1)  # no longer being written: its run was killed
    two.plan(some_rows(), tmp_path, threading.Event())
    assert not half.exists()


def test_a_run_that_ended_before_it_was_planned_removes_nothing(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "kept").write_text("x")
    ta.fetcher("r", None).finish()
    assert (tmp_path / "kept").exists()


@pytest.mark.parametrize("alone", [False, True])
def test_a_run_told_to_stop_starts_no_other_transfer(tmp_path, ascli, alone):
    """The batches still to come would outlast the grace a cluster gives a job at its time limit."""
    stop = threading.Event()
    fetcher = ta.fetcher("r", None)
    fetcher.plan(some_rows(), tmp_path, stop)
    if alone:
        fetcher.batches = {}
    stop.set()
    with pytest.raises(Stopped):
        fetcher.fetch(some_rows()[0], tmp_path)
    assert not ascli.calls("receive")


def test_an_error_of_the_file_system_does_not_show_a_files_name(
    tmp_path, site, ascli, monkeypatch, capsys
):
    replace = os.replace

    def stale(src, dst, **kw):
        if ta.STAGING in str(src):
            raise OSError(116, "Stale file handle", str(src), None, str(dst))
        return replace(src, dst, **kw)

    monkeypatch.setattr("time.sleep", lambda _: None)
    monkeypatch.setattr(os, "replace", stale)
    with fake_index.fixed_provenance():
        got = source_api.tcia(
            "CPTAC-AML", download=True, files="*", aspera=True, root=tmp_path / "root"
        )
    (failed,) = (tmp_path / "root" / DATASET / "manifests").glob(
        "tcia_aspera/*/ledger/*.failed.tsv"
    )
    said = failed.read_text() + json.dumps(got) + "".join(capsys.readouterr())
    assert "Stale file handle" in said and "two.svs" not in said and "made-up one" not in said


def test_names_narrow_what_is_downloaded(tmp_path, site, ascli):
    fetch(tmp_path / "one", "two.svs", aspera=True)
    assert [f.read_text() for f in stored(tmp_path / "one")] == ["the second slide"]
    assert not stored(tmp_path / "one", "tcia_files")
    with pytest.raises(RadgetError, match=r"no file of .*cptac-aml.* matches \*\.nomatch"):
        fetch(tmp_path / "none", "*.nomatch", aspera=True)


def test_packages_asked_for_after_the_plain_files_are_fetched_too(tmp_path, site, ascli):
    fetch(tmp_path / "root")
    got = fetch(tmp_path / "root", aspera=True)
    assert got["verify"]["passed"] and len(stored(tmp_path / "root")) == 2


def test_an_objects_id_outlives_its_links_passcode(tmp_path, site, ascli):
    fetch(tmp_path / "a", aspera=True)
    site.download_of(AML, 1)["download_url"] = link(passcode="another")
    fetch(tmp_path / "b", aspera=True)
    assert [f.name for f in stored(tmp_path / "a")] == [f.name for f in stored(tmp_path / "b")]


def test_a_file_of_another_size_than_listed_is_not_kept(tmp_path, site, ascli, monkeypatch):
    monkeypatch.setattr("time.sleep", lambda _: None)
    ascli.sizes = {"/slides/two.svs": 999}
    ascli.install()
    got = fetch(tmp_path / "root", aspera=True)
    assert not got["verify"]["passed"]
    assert [f.read_text() for f in stored(tmp_path / "root")] == ["first slide"]


def test_without_ascli_nothing_is_written(tmp_path, site, monkeypatch):
    monkeypatch.setenv("PATH", str(tmp_path))
    with pytest.raises(ConfigError, match="ascli"):
        fetch(tmp_path / "root", aspera=True)
    assert not (tmp_path / "root").exists()


def test_ascli_without_ascp_stops_at_the_first_file(tmp_path, site, ascli, monkeypatch):
    def sleep(seconds):  # subprocess itself sleeps for up to 0.05 s until a program has ended
        if seconds > 0.1:
            pytest.fail("no other attempt could work")

    monkeypatch.setattr("time.sleep", sleep)
    ascli.error, ascli.fails = "No Aspera transfer module or SDK found.", ["receive"]
    ascli.install()
    got = fetch(tmp_path / "root", aspera=True, workers=1)
    assert not got["verify"]["passed"] and len(ascli.calls("receive")) == 1


def test_a_packages_terms_must_be_confirmed(tmp_path, site, ascli):
    site.download_of(AML, 1)["data_license"] = "CC BY-NC 4.0"
    with pytest.raises(LicenceNotAccepted, match=r"CC BY-NC 4\.0"):
        fetch(tmp_path / "root", aspera=True)
    assert not (tmp_path / "root").exists()
    assert fetch(tmp_path / "root", aspera=True, accept_licence=True)["verify"]["passed"]


def test_aspera_needs_files_and_a_page_with_a_package(tmp_path, site, ascli):
    with pytest.raises(RadgetError, match="--files"):
        source_api.tcia("CPTAC-AML", aspera=True, json=True, verbose=False)
    with pytest.raises(RadgetError, match="no IBM Aspera package"):
        fetch(tmp_path / "root", name=RADIOGENOMICS, aspera=True)


# A registered dataset's packages: pinned by title, number of files and bytes.

PACKAGE = '{ title = "Tissue Slide Images", files = 2, bytes = 27 }'


def packaged(pins=PACKAGE, licence="CC BY 4.0", extra="", slug=AML):
    """A registered companion: the packages of CPTAC-AML's page."""
    entry = companion("", slug=slug, licence=licence, extra=extra).replace(
        '"tcia_files"', '"tcia_aspera"'
    )
    return entry.replace("files = []", f"packages = [{pins}]")


def dataset(groups=f"pathology = {{ packages = [{PACKAGE}] }}"):
    """A registered dataset whose images are a page's packages."""
    return (
        f'\n[datasets.aml]\ntitle = "Made up"\nsummary = "Made up."\nsource = "tcia_aspera"\naccession = "{AML}"\n'
        'modalities = ["SM"]\nbody_regions = []\nlicence = "CC BY 4.0"\ncitation = "Made up."\n'
        f'download = ["pathology"]\n\n[datasets.aml.groups]\n{groups}\n'
    )


def registered(tmp_path, *tables):
    return registry_helpers.write(
        tmp_path / "d.toml", tmp_path / "cohorts", registry_helpers.LUNGFAKE, *tables
    )


def run(action, did, config, **kw):
    with fake_index.fixed_provenance():
        return getattr(api, action)(did, config=config, verbose=False, **kw)


def test_a_registered_companion_brings_its_pages_packages(tmp_path, site, ascli):
    config = config_with(tmp_path, packaged())
    built = run("manifest", "lungfake", config, companions=True, images=False)["companions"]
    assert [(b["source"], b["objects"], b["bytes"]) for b in built] == [("tcia_aspera", 2, 27)]
    run("download", "lungfake", config, companions=True, images=False)
    assert run("verify", "lungfake", config, deep=True)["passed"]
    area = (
        tmp_path / "cohorts" / "lungfake" / "companions" / "tcia_aspera" / AML / "pathology_images"
    )
    assert sorted(f.read_text() for f in area.rglob("*.svs")) == ["first slide", "the second slide"]


@pytest.mark.parametrize(
    ("entry", "fragment"),
    [
        (
            packaged(PACKAGE.replace("files = 2", "files = 3")),
            r"holds 2 file\(s\), 27 bytes, not 3 file\(s\), 27 bytes",
        ),
        (packaged(PACKAGE.replace("bytes = 27", "bytes = 28")), r"not 2 file\(s\), 28 bytes"),
        (packaged(PACKAGE.replace("Tissue", "Other")), "'Tissue Slide Images' is new on the page"),
        (
            packaged(PACKAGE + ", " + PACKAGE.replace("Tissue", "Other")),
            "'Other Slide Images' is gone",
        ),
        (packaged(licence="CC BY 3.0"), r"states licence CC BY 4\.0"),
    ],
)
def test_a_package_that_changed_stops_the_build(tmp_path, site, ascli, entry, fragment):
    with pytest.raises(RadgetError, match=fragment):
        run("manifest", "lungfake", config_with(tmp_path, entry), companions=True, images=False)
    assert not list((tmp_path / "cohorts").rglob("summary.json"))


def test_a_registered_packages_terms_must_be_confirmed(tmp_path, site, ascli):
    site.download_of(AML, 1)["data_license"] = "CC BY-NC 4.0"
    terms = 'confirm = "CC BY-NC 4.0: non-commercial use only"'
    with pytest.raises(ConfigError, match="has no confirm"):
        run(
            "manifest",
            "lungfake",
            config_with(tmp_path, packaged(licence="CC BY-NC 4.0")),
            companions=True,
            images=False,
        )
    config = config_with(tmp_path, packaged(licence="CC BY-NC 4.0", extra=terms))
    run("manifest", "lungfake", config, companions=True, images=False)
    with pytest.raises(LicenceNotAccepted):
        run("download", "lungfake", config, companions=True, images=False)


def test_a_datasets_images_can_be_packages(tmp_path, site, ascli):
    config = registered(tmp_path, dataset())
    built = run("manifest", "aml", config)["images"]
    assert (built["source"], built["by_group"]) == (
        "tcia_aspera",
        {"pathology": {"objects": 2, "files": 2, "bytes": 27}},
    )
    got = run("download", "aml", config)
    result = run("verify", "aml", config, deep=True)
    assert result["passed"] and "svs" not in json.dumps([built, got, result])
    root = tmp_path / "cohorts" / "aml"
    files = sorted((root / "images" / "pathology").rglob("*.svs"))
    assert sorted(f.read_text() for f in files) == ["first slide", "the second slide"]
    assert all(f.stem == f.parent.name and f.parent.parent.name == f.stem[:2] for f in files)
    card = json.loads((root / "DATASET.json").read_text(encoding="utf-8"))
    assert (
        card["groups"] == {"pathology": {"objects": 2, "files": 2, "bytes": 27}}
        and card["retrieved_utc"]
    )
    run("download", "aml", config)
    assert len(ascli.calls("receive")) == 1  # a rerun fetches nothing again


def test_only_the_packages_of_the_groups_asked_for_are_opened(tmp_path, site, ascli):
    site.download_of(AML, 0).update(
        download_file=False, download_url=link("8")
    )  # its series list, as a package
    mri = PACKAGE.replace("Tissue Slide Images", "Images")
    two = f"mri = {{ packages = [{mri}] }}\npathology = {{ packages = [{PACKAGE}] }}"
    config = registered(tmp_path, dataset(two))
    assert run("manifest", "aml", config, groups="mri")["images"]["by_group"] == {
        "mri": {"objects": 2, "files": 2, "bytes": 27}
    }
    assert len(ascli.calls("browse")) == 1
    both = run("manifest", "aml", config, groups="all", force=True)["images"]
    assert both["objects"] == 4 and both["selection"] == {
        "mri": ["Images"],
        "pathology": ["Tissue Slide Images"],
    }


def test_a_package_in_no_group_stops_the_build(tmp_path, site, ascli):
    site.download_of(AML, 0).update(download_file=False, download_url=link("8"))
    with pytest.raises(RadgetError, match="'Images' is new on the page"):
        run("manifest", "aml", registered(tmp_path, dataset()))


def test_packages_are_one_shard(tmp_path, site, ascli):
    """Each shard is a process of its own, and TCIA's server turns connections away."""
    with pytest.raises(RadgetError, match="one shard"):
        run("manifest", "aml", registered(tmp_path, dataset()), shards=2)


@pytest.mark.parametrize(
    ("tables", "fragment"),
    [
        (packaged(""), "lists packages"),
        (packaged('{ title = "x", files = 0, bytes = 1 }'), "packages"),
        (packaged('{ title = " ", files = 1, bytes = 1 }'), "packages"),
        (packaged('{ title = "x", files = 1 }'), "packages"),
        (packaged(PACKAGE + ", " + PACKAGE), "twice"),
        (packaged(slug="CPTAC-AML"), "slug"),
        (packaged().replace('"tcia_aspera"', '"tcia_files"'), "packages only goes with"),
        (dataset("pathology = {}"), "packages"),
        (
            dataset(
                f"pathology = {{ packages = [{PACKAGE}] }}\nother = {{ packages = [{PACKAGE}] }}"
            ),
            "in both pathology and other",
        ),
        (dataset().replace(f'"{AML}"', '"CPTAC-AML"'), "slug"),
        (dataset() + packaged().replace("lungfake", "aml"), "images"),
    ],
)
def test_malformed_package_entries_are_refused(tmp_path, tables, fragment):
    config = config_with(tmp_path, tables) if "lungfake" in tables else registered(tmp_path, tables)
    with pytest.raises(ConfigError, match=fragment):
        registry.load(config)


def test_building_a_packages_images_again_says_what_force_replaces(tmp_path, site, ascli):
    config = registered(tmp_path, dataset())
    run("manifest", "aml", config)
    with pytest.raises(RadgetError, match="exists") as e:
        run("manifest", "aml", config)
    assert "--companions" not in str(e.value) and "only the groups now asked for" in str(e.value)
