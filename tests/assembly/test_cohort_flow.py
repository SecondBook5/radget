"""Cohorts from create to export over the made-up datasets of world.py, with no network."""

import dataclasses
import json
import os
import shutil
import stat
import sys
import zlib
from pathlib import Path

import pytest

from radget import api, cli, registry
from radget.assembly import (
    clinical_tables,
    harmonize,
    materialize,
    published,
    recipes,
    schema,
    store,
    vocabulary,
)
from radget.assembly import report as reporting
from radget.cohort import manifests
from radget.errors import LicenceNotAccepted, RadgetError
from radget.sources import idc
from tests import fake_index
from tests.assembly import world
from tests.http_fakes import FakeHTTP

pytestmark = pytest.mark.skipif(fake_index.duckdb is None, reason="needs duckdb")
ALL = "kidneys,kidtask,kidscans,owned"


@pytest.fixture
def web(monkeypatch):
    monkeypatch.setattr("time.sleep", lambda _: None)  # a retry waits for nothing here
    return FakeHTTP().install(monkeypatch)


@pytest.fixture
def config(tmp_path, monkeypatch, web):
    """The registry of the made-up datasets, with their rules and index in force."""
    world.Hosts(web)
    rules = tmp_path / "rules.toml"
    rules.write_text(world.RULES)
    loaded = vocabulary.load.__wrapped__(rules)
    monkeypatch.setattr(vocabulary, "load", lambda: loaded)
    shipped = tmp_path / "recipes"
    shipped.mkdir()
    (shipped / "kidney-ct.toml").write_text(world.RECIPE)
    monkeypatch.setattr(recipes, "FOLDER", shipped)
    with fake_index.installed(fake_index.FakeClient(world.index())):
        yield world.registry(tmp_path)


def create(config, name="mine", datasets=ALL, **more):
    options = {"accept_licence": True, "verbose": False, **more}
    return api.cohort_create(name, datasets=datasets, config=config, **options)


def query(config, sql, name="mine"):
    found = api.cohort_query(name, sql, ids=True, config=config, verbose=False)
    return [tuple(row) for row in found.itertuples(index=False)]


def downloads(web):
    return [call[1] for call in web.calls if call[0] == "DOWNLOAD"]


# ---- who is in it ----


def test_creating_fetches_tables_and_no_image(config, web, tmp_path):
    made = create(config)
    assert sorted(downloads(web)) == sorted([world.KIDNEYS_URL, world.TASK_URL, world.SCANS_URL])
    assert {d["dataset_id"]: d["status"] for d in made["datasets"]} == {
        "kidneys": "read",
        "kidtask": "read",
        "kidscans": "read",
        "owned": "not obtained",
    }
    assert made["incomplete"] == []


def test_a_person_of_two_datasets_counts_once_and_the_first_speaks(config):
    made = create(config)
    assert made["people"] == 6  # 4 cases, of whom 2 are in both datasets, and 2 people of kidscans
    rows = query(
        config,
        "SELECT dataset_id, speaks_for_person FROM patients WHERE person_id = 'kid:1' ORDER BY 1",
    )
    assert rows == [("kidneys", True), ("kidtask", False)]
    create(config, "other-way", "kidtask,kidneys")
    rows = query(
        config,
        "SELECT dataset_id, speaks_for_person FROM patients WHERE person_id = 'kid:1' ORDER BY 1",
        "other-way",
    )
    assert rows == [("kidneys", False), ("kidtask", True)]


def test_an_overlap_that_nothing_resolves_is_reported_and_nobody_is_merged(config):
    create(config)
    rows = query(config, "SELECT dataset_a, dataset_b, resolved FROM dataset_overlaps ORDER BY 1")
    assert rows == [("kidscans", "kidneys", False), ("kidtask", "kidneys", True)]
    people = api.cohort_report("mine", config=config, verbose=False)["people"]
    assert people["unique"] == 6 and people["records"] == 8 and people["in_several_datasets"] == 2
    assert [o["dataset_b"] for o in people["unresolved_overlaps"]] == ["kidneys"]


def test_everybody_considered_is_kept_with_what_they_lack(config):
    create(config, require_outcome="OS", exclude="malignant=no")
    rows = dict(query(config, "SELECT patient_id, unmet FROM cohort_memberships"))
    assert rows["case_1"] == "outcome OS"  # kidtask has no survival; asserted per dataset below
    rows = query(
        config, "SELECT dataset_id, patient_id, unmet FROM cohort_memberships ORDER BY 1, 2"
    )
    assert rows == [
        ("kidneys", "case_1", ""),
        ("kidneys", "case_2", ""),
        ("kidneys", "case_3", "outcome OS"),
        ("kidneys", "case_4", "excluded: malignant no"),
        ("kidscans", "FAKE-kidscans-001", ""),
        ("kidscans", "FAKE-kidscans-002", ""),
        ("kidscans", "FAKE-kidscans-003", "no radiology exam; outcome OS"),
        ("kidtask", "case_1", "outcome OS"),
        ("kidtask", "case_2", "outcome OS"),
    ]
    assert query(config, "SELECT count(*) FROM patients") == [(4,)]


@pytest.mark.parametrize(
    ("asked", "included"),
    [
        ({"min_timepoints": 2}, ["FAKE-kidscans-001"]),
        ({"min_phases": 2}, ["FAKE-kidscans-001"]),
        ({"pathology": True}, ["FAKE-kidscans-001"]),
        ({"segmentation": "expert"}, ["FAKE-kidscans-001", "case_1", "case_2", "case_4"]),
        ({"treatment": "surgery"}, ["case_1", "case_2", "case_3", "case_4"]),
        ({"where": "sex=female"}, ["FAKE-kidscans-002", "case_2", "case_3"]),
        ({"where": ["sex=female", "malignant=yes"]}, ["case_2", "case_3"]),
        ({"require_known": "tumor_grade"}, ["case_1"]),
        ({"require_known": "age_years"}, ["case_1"]),
        ({"modality": "MR"}, []),
    ],
)
def test_each_criterion_lets_in_who_shows_it(config, asked, included):
    create(config, **asked)
    rows = query(config, "SELECT DISTINCT patient_id FROM patients ORDER BY 1")
    assert [row[0] for row in rows] == included


def test_a_cohort_of_nobody_says_what_was_missing(config, caplog):
    create(config, datasets="kidneys", modality="MR", verbose=True)
    text = caplog.text
    assert "nobody meets every criterion. Most often unmet: modality MR (4)" in text


# ---- what is known ----


def test_every_value_names_its_source_and_every_gap_its_reason(config):
    create(config)
    rows = query(
        config,
        "SELECT patient_id, value, original_value, missingness, source_column, "
        "harmonization_version FROM provenance WHERE concept = 'tumor_grade' ORDER BY 1",
    )
    assert [tuple(None if v is None or v != v else v for v in row) for row in rows] == [
        ("case_1", "G3", "3", "", "grade", "9.0.0"),
        ("case_2", None, "high", "unmapped", "grade", "9.0.0"),
        ("case_3", None, "NA", "missing", "grade", "9.0.0"),
        ("case_4", None, "", "missing", "grade", "9.0.0"),
    ]


def test_survival_from_two_starting_points_stays_two_outcomes(config):
    create(config)
    report = api.cohort_report("mine", config=config, verbose=False)
    found = {o["time_origin"]: (o["people"], o["events"]) for o in report["outcomes"]}
    assert found == {"surgery": (3, 1), "diagnosis": (2, 1)}
    assert any("2 different moments" in caution for caution in report["cautions"])
    times = dict(query(config, "SELECT patient_id, time_days FROM outcomes WHERE event"))
    assert times["FAKE-kidscans-001"] == 365.2 and times["case_1"] == 100.0


def test_reports_slides_and_masks_are_not_exams(config):
    create(config)
    imaging = api.cohort_report("mine", config=config, verbose=False)["imaging"]
    assert imaging["people_by_modality"] == {"CT": 6} and imaging["exams"] == 3
    kinds = dict(query(config, "SELECT kind, count(*) FROM annotations GROUP BY 1"))
    assert kinds == {"mask": 4, "report": 1}
    rows = query(
        config,
        "SELECT s.contrast_phase FROM annotations a JOIN series s "
        "ON a.annotates_series_id = s.series_id WHERE a.dataset_id = 'kidscans' AND kind = 'mask'",
    )
    assert rows == [("arterial",)]


# ---- privacy ----


def test_no_patient_is_named_outside_the_tables_and_manifests(config, caplog, capsys, tmp_path):
    create(config, "hosted", "kidneys,kidtask", verbose=True)
    api.cohort_download("hosted", groups="ct", accept_licence=True, config=config)
    checked = api.cohort_verify("hosted", config=config)
    create(config, verbose=True)
    report = api.cohort_report("mine", config=config, markdown=True)
    counts = api.cohort_report("mine", config=config)
    folder = tmp_path / "root" / "cohorts" / "mine"
    printed = capsys.readouterr()
    assert "kidneys" in caplog.text  # the log was read
    public = [
        report,
        world.text_of(counts),
        world.text_of(checked),
        (folder / "cohort.lock.json").read_text(),
        (folder / "cohort.toml").read_text(),
        printed.out,
        printed.err,
        caplog.text,
        *(str(path) for path in (tmp_path / "root").rglob("*")),
    ]
    for text in public:
        for name in world.ids():
            assert name not in text


def test_a_cohorts_folder_is_private(config, tmp_path):
    create(config)
    folder = tmp_path / "root" / "cohorts" / "mine"
    assert stat.S_IMODE(folder.stat().st_mode) == 0o700
    assert stat.S_IMODE((folder / "tables" / "patients.parquet").stat().st_mode) == 0o600


def test_a_query_cannot_reach_other_files(config, tmp_path):
    create(config)
    secret = tmp_path / "secret.csv"
    secret.write_text("a\n1\n")
    for sql in (f"SELECT * FROM read_csv('{secret}')", f"COPY patients TO '{tmp_path / 'x.csv'}'"):
        with pytest.raises(RadgetError, match="DuckDB"):
            query(config, sql)
    assert not (tmp_path / "x.csv").exists()


def test_rows_written_to_a_file_are_private_whatever_it_was(config, tmp_path):
    create(config)
    out = tmp_path / "rows.csv"
    asked = ["cohort", "query", "mine", "SELECT * FROM patients", "--csv", "-q", "--config"]
    assert cli.main([*asked, str(config), "-o", str(out)]) == 0
    assert stat.S_IMODE(out.stat().st_mode) == 0o600
    out.chmod(0o644)
    api.cohort_query("mine", "SELECT 1", config=config, out=out, verbose=False)
    assert stat.S_IMODE(out.stat().st_mode) == 0o600
    api.cohort_report("mine", config=config, out=tmp_path / "counts.json", verbose=False)
    assert stat.S_IMODE((tmp_path / "counts.json").stat().st_mode) != 0o600  # counts only


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT * FROM patients",
        "SELECT patient_id AS x FROM series",
        "SELECT person_id FROM outcomes",
        "SELECT string_agg(patient_id, ', ') AS x FROM patients",
        "SELECT list(patient_id) AS x FROM patients",
    ],
)
def test_rows_that_name_patients_are_shown_only_on_request(config, capsys, sql):
    create(config)
    asked = ["cohort", "query", "mine", sql, "-q", "--config", str(config)]
    capsys.readouterr()
    assert cli.main(asked) == 2
    shown = capsys.readouterr()
    assert shown.out == "" and "--ids" in shown.err and "case_" not in shown.err
    assert cli.main([*asked, "--ids"]) == 0
    assert len(json.loads(capsys.readouterr().out)) > 0


@pytest.mark.skipif(sys.platform == "win32", reason="Windows has no /dev/stdout")
@pytest.mark.parametrize("out", ["/dev/stdout", "/dev/fd/1", "a pipe"])
def test_a_stream_is_no_private_file(config, capsys, tmp_path, out):
    create(config)
    if out == "a pipe":
        out = tmp_path / "pipe"
        os.mkfifo(out)
    sql = "SELECT * FROM patients"
    capsys.readouterr()
    asked = ["cohort", "query", "mine", sql, "-q", "--config", str(config), "-o", str(out)]
    assert cli.main(asked) == 2
    said = capsys.readouterr()
    assert said.out == "" and "--ids" in said.err
    with pytest.raises(RadgetError, match="--ids"):
        api.cohort_query("mine", sql, config=config, out=out, verbose=False)


@pytest.mark.parametrize(
    "first",
    [
        "; ".join(f"DELETE FROM {table}" for table in schema.tables()),
        "ALTER TABLE patients RENAME TO p",
        "DROP TABLE series",
    ],
)
def test_a_query_that_changes_the_tables_hides_no_id(config, first):
    create(config)
    sql = f"CREATE TABLE t AS SELECT patient_id AS x FROM patients; {first}; SELECT * FROM t"
    with pytest.raises(RadgetError, match="the rows name patients"):
        api.cohort_query("mine", sql, config=config, verbose=False)
    api.cohort_query("mine", first, config=config, verbose=False)  # changes nothing on disk
    assert query(config, "SELECT count(patient_id) FROM patients")[0][0] > 0


def test_counts_need_no_request(config, capsys):
    create(config)
    sql = "SELECT dataset_id, count(DISTINCT patient_id) AS people FROM patients GROUP BY 1"
    assert cli.main(["cohort", "query", "mine", sql, "-q", "--config", str(config)]) == 0


def test_the_message_of_a_failed_query_repeats_no_value(config):
    create(config)
    with pytest.raises(RadgetError, match="ConversionException") as failed:
        query(config, "SELECT patient_id::INT FROM patients")
    assert "case_" not in str(failed.value)
    with pytest.raises(RadgetError, match="no_such_column"):
        query(config, "SELECT no_such_column FROM patients")


def test_the_lockfile_names_the_versions_that_made_it(config):
    made = create(config)
    lock = json.loads((Path(made["folder"]) / "cohort.lock.json").read_text())
    assert set(lock["radget"]["packages"]) == {"duckdb", "pandas", "idc-index-data"}


# ---- terms ----


def test_terms_are_asked_before_anything_is_fetched(config, web):
    with pytest.raises(LicenceNotAccepted, match="non-commercial use only"):
        create(config, accept_licence=False)
    assert downloads(web) == []
    create(config, datasets="kidtask,kidscans", accept_licence=False)  # nothing to confirm


def test_a_download_asks_for_the_terms_of_what_it_fetches(config, web):
    create(config)
    before = len(downloads(web))
    with pytest.raises(LicenceNotAccepted, match="kidneys"):
        api.cohort_download("mine", groups="ct", config=config, verbose=False)
    assert len(downloads(web)) == before


# ---- images ----


def test_a_download_fetches_the_cohorts_images_once_and_verifies(config, web, tmp_path):
    create(config, datasets="kidneys,kidtask", exclude="malignant=no")
    got = api.cohort_download(
        "mine", groups="ct", accept_licence=True, config=config, verbose=False
    )
    images = [url for url in downloads(web) if url.endswith(".nii.gz")]
    assert len(images) == 3  # not case 4, who is benign, and no file twice for kidtask
    assert set(got["cohort_objects"]) == {"kidneys", "kidtask"}
    checked = api.cohort_verify("mine", deep=True, config=config, verbose=False)
    assert checked["passed"] and checked["tables_changed"] == []
    assert "kidneys seg" in checked["not_downloaded"]
    download = api.cohort_report("mine", config=config, verbose=False)["download"]
    here = {(g["dataset_id"], g["group"]): (g["here"], g["objects"]) for g in download["groups"]}
    assert here["kidneys", "ct"] == (3, 3) and here["kidtask", "ct"] == (2, 2)
    assert here["kidneys", "seg"] == (0, 2)


def test_two_cohorts_share_their_images(config, web):
    create(config, "one", "kidneys")
    create(config, "two", "kidneys", where="sex=male")
    for name in ("one", "two"):
        api.cohort_download(name, groups="ct", accept_licence=True, config=config, verbose=False)
    assert sum(url.endswith(".nii.gz") for url in downloads(web)) == 4
    assert api.cohort_verify("two", groups="ct", deep=True, config=config, verbose=False)["passed"]


def test_the_groups_to_download_must_be_named_and_exist(config):
    create(config)
    with pytest.raises(RadgetError, match="--groups: ct, pathology, seg, sr, tables"):
        api.cohort_download("mine", config=config, verbose=False)
    with pytest.raises(RadgetError, match="no dataset of the cohort has petct"):
        api.cohort_download("mine", groups="petct", config=config, verbose=False)


def test_a_changed_table_and_a_missing_image_fail_the_verification(config, tmp_path):
    create(config, datasets="kidneys")
    api.cohort_download("mine", groups="ct", limit=1, accept_licence=True, config=config)
    checked = api.cohort_verify("mine", config=config, verbose=False)
    assert not checked["passed"] and checked["tables_changed"] == []
    tables = tmp_path / "root" / "cohorts" / "mine" / "tables"
    (tables / "diagnoses.parquet").write_bytes((tables / "patients.parquet").read_bytes())
    checked = api.cohort_verify("mine", config=config, verbose=False)
    assert checked["tables_changed"] == ["diagnoses"]
    (tables / "patients.parquet").write_bytes(b"cut off")
    with pytest.raises(RadgetError, match=r"patients\.parquet cannot be read"):
        api.cohort_verify("mine", config=config, verbose=False)


def test_a_cohort_that_was_only_created_passes_and_names_what_is_not_there(config):
    create(config, datasets="kidneys")
    checked = api.cohort_verify("mine", config=config, verbose=False)
    assert checked["passed"] and checked["objects"] == []
    assert checked["not_downloaded"] == ["kidneys ct", "kidneys seg", "kidneys tables"]


def test_images_that_another_download_placed_are_verified(config, tmp_path):
    """radget download and another cohort put IDC's series in the same folders."""
    create(config, datasets="kidneys,kidscans")
    root = tmp_path / "root"
    folder = dict(materialize.groups_of(root / "cohorts" / "mine")["ct"])["kidscans"]
    row = next(iter(manifests.rows(folder, manifests.read_summary(folder))))
    series = root / "kidscans" / "images" / row["relpath"]
    series.mkdir(parents=True)
    (series / "1.dcm").write_bytes(b"made up")
    checked = api.cohort_verify("mine", config=config, verbose=False)
    assert [report["dataset"] for report in checked["objects"]] == ["kidscans"]
    assert checked["objects"][0]["complete"] == 1
    assert checked["not_downloaded"][:3] == ["kidneys ct", "kidneys seg", "kidneys tables"]


def test_images_that_are_gone_after_a_download_fail_the_verification(config, tmp_path):
    create(config, datasets="kidneys")
    api.cohort_download("mine", groups="ct", accept_licence=True, config=config, verbose=False)
    images = tmp_path / "root" / "kidneys" / "images" / "ct"
    images.rename(tmp_path / "purged")
    checked = api.cohort_verify("mine", config=config, verbose=False)
    assert not checked["passed"] and checked["not_downloaded"] == ["kidneys seg", "kidneys tables"]


@pytest.mark.parametrize("damage", ["changed", "gone"])
def test_a_clinical_table_that_is_not_the_cohorts_fails_the_verification(config, tmp_path, damage):
    create(config, datasets="kidneys,kidtask")
    table = next((tmp_path / "root" / "kidneys" / "images" / "tables").rglob("*.csv"))
    table.parent.chmod(0o755)
    table.chmod(0o644)
    if damage == "gone":
        table.unlink()
    else:
        table.write_bytes(table.read_bytes().replace(b"100", b"999"))
    checked = api.cohort_verify("mine", config=config, verbose=False)
    assert not checked["passed"]
    assert checked["clinical_tables_changed"] == ["kidneys kidneys.csv"]


def test_a_refetch_with_nothing_listed_says_so_and_a_pilot_removes_only_its_own(
    config, tmp_path, caplog
):
    create(config, datasets="kidneys")
    ask = {"groups": "ct", "accept_licence": True, "config": config}
    api.cohort_download("mine", **ask)
    images = [p for p in (tmp_path / "root").rglob("*.nii.gz") if p.is_file()]
    for image in images:
        image.chmod(0o644)
        image.write_bytes(b"IMAGE" + image.read_bytes()[5:])  # the same size
    api.cohort_verify("mine", config=config)  # sees sizes only
    api.cohort_download("mine", refetch_mismatched=True, **ask)
    assert "lists no damaged object, so none is fetched again" in caplog.text
    api.cohort_verify("mine", deep=True, config=config)
    api.cohort_download("mine", refetch_mismatched=True, limit=1, **ask)
    checked = api.cohort_verify("mine", deep=True, config=config)
    assert checked["objects"][0]["complete"] == 1 and all(image.exists() for image in images)


def test_a_damaged_image_is_downloaded_again_when_asked(config, tmp_path):
    create(config, datasets="kidneys")
    ask = {"groups": "ct", "accept_licence": True, "config": config, "verbose": False}
    api.cohort_download("mine", **ask)
    image = next(path for path in (tmp_path / "root").rglob("*.nii.gz") if path.is_file())
    image.chmod(0o644)
    image.write_bytes(b"damaged")
    assert not api.cohort_verify("mine", deep=True, config=config, verbose=False)["passed"]
    api.cohort_download("mine", refetch_mismatched=True, **ask)
    assert api.cohort_verify("mine", deep=True, config=config, verbose=False)["passed"]


# ---- again, elsewhere, and broken ----


def test_files_of_the_users_own_are_never_removed_with_a_cohort(config, tmp_path):
    create(config, datasets="kidneys")
    folder = tmp_path / "root" / "cohorts" / "mine"
    for place in ("tables/mine.csv", "manifests/kidneys/ct/list.txt", "manifests/x.csv", "a/b"):
        own = folder / place
        own.parent.mkdir(exist_ok=True)
        own.write_text("mine")
        with pytest.raises(RadgetError, match=f"also holds {place}"):
            create(config, datasets="kidneys", force=True, offline=True)
        assert own.read_text() == "mine"
        own.unlink()
    (folder / "a").rmdir()
    (folder / "tables" / "patients.parquet").rename(folder / "tables" / "people.parquet")
    lock = folder / "cohort.lock.json"
    lock.write_text(lock.read_text().replace('"patients": {', '"people": {'))
    assert create(config, datasets="kidneys", force=True, offline=True)["people"] == 4


@pytest.mark.parametrize("kind", ["link", "broken link", "file"])
def test_a_link_or_a_file_in_a_cohorts_place_is_left_alone(config, tmp_path, kind):
    create(config, datasets="kidneys")
    folder = tmp_path / "root" / "cohorts" / "mine"
    elsewhere = tmp_path / "bigger disk"
    folder.rename(elsewhere)
    if kind == "file":
        folder.write_text("mine")
    else:
        folder.symlink_to(elsewhere if kind == "link" else tmp_path / "nothing")
    with pytest.raises(RadgetError, match="is a link or a file"):
        create(config, datasets="kidneys", force=True, offline=True)
    assert folder.is_symlink() or folder.read_text() == "mine"
    assert (elsewhere / "cohort.lock.json").is_file()
    assert [path.name for path in folder.parent.iterdir()] == ["mine"]


def test_only_what_radget_writes_counts_as_its_own(config, tmp_path):
    create(config, datasets="kidneys")
    api.cohort_download("mine", groups="ct", accept_licence=True, config=config, verbose=False)
    api.cohort_verify("mine", deep=True, config=config, verbose=False)
    folder = tmp_path / "root" / "cohorts" / "mine"
    group = folder / "manifests" / "kidneys" / "ct"
    for own in (group / "ledger" / "notes.txt", group / "verification_my-notes.json"):
        own.write_text("mine")
        with pytest.raises(RadgetError, match=own.name):
            create(config, datasets="kidneys", force=True, offline=True)
        own.unlink()
    (folder / "tables" / "link").symlink_to(tmp_path)
    with pytest.raises(RadgetError, match="tables/link"):
        create(config, datasets="kidneys", force=True, offline=True)
    (folder / "tables" / "link").unlink()
    (group / "summary.json.0123456789abcdef.tmp").write_text("{")  # a killed run left it
    assert create(config, datasets="kidneys", force=True, offline=True)["people"] == 4


def test_one_damaged_cohort_does_not_hide_the_others(config, tmp_path, caplog):
    create(config, datasets="kidneys")
    create(config, "other", datasets="kidtask")
    lock = tmp_path / "root" / "cohorts" / "mine" / "cohort.lock.json"
    lock.write_text(json.dumps({**json.loads(lock.read_text()), "people": {}}))
    listed = api.cohort_list(config=config, json=True)
    assert [row["cohort"] for row in listed if row["created"]] == ["other"]
    assert "mine is left out" in caplog.text


def test_a_cohort_made_meanwhile_is_not_replaced_without_force(config, monkeypatch):
    real = store.staging

    def slow(target):
        monkeypatch.setattr(store, "staging", real)
        create(config, datasets="kidtask")
        return real(target)

    monkeypatch.setattr(store, "staging", slow)
    with pytest.raises(RadgetError, match="another run created"):
        create(config, datasets="kidneys")
    assert query(config, "SELECT dataset_id FROM datasets") == [("kidtask",)]


def test_a_folder_left_by_a_killed_run_is_no_cohort(config, tmp_path):
    create(config, datasets="kidneys")
    folder = tmp_path / "root" / "cohorts"
    shutil.copytree(folder / "mine", folder / ".mine.partial-999")
    listed = api.cohort_list(config=config, json=True, verbose=False)
    assert [row["cohort"] for row in listed if row["created"]] == ["mine"]


@pytest.mark.parametrize(
    "change",
    [
        {"recipe": None},
        {"recipe": {"schema": 1, "name": "x", "version": "1", "title": "X", "include": []}},
        {"datasets": None},
        {"datasets": [{"dataset_id": "kidneys"}]},
        {"tables": 3},
        {"tables": {"patients": 3}},
        {"people": {}},
    ],
)
def test_a_damaged_lockfile_is_refused_before_anything_is_written(config, tmp_path, change):
    create(config, datasets="kidneys")
    lock = tmp_path / "root" / "cohorts" / "mine" / "cohort.lock.json"
    shared = tmp_path / "shared.json"
    shared.write_text(json.dumps({**json.loads(lock.read_text()), **change}))
    with pytest.raises(RadgetError):
        create(config, "theirs", datasets=None, lock=shared)
    assert not (tmp_path / "root" / "cohorts" / "theirs").exists()


def test_a_lockfile_brings_its_own_datasets_whatever_fits_today(config, tmp_path, monkeypatch):
    create(config, datasets=None, disease="kidney cancer")
    shared = tmp_path / "root" / "cohorts" / "mine" / "cohort.lock.json"
    monkeypatch.setattr(recipes, "datasets_of", lambda *_: pytest.fail("chosen again"))
    made = create(config, "theirs", datasets=None, lock=shared, offline=True)
    assert len(made["datasets"]) == 4 and made["people"] == 5


@pytest.mark.parametrize("content", [b"\xff\x00" * 99, b'id,sex\n"' + b"x" * 200_000])
def test_a_table_that_cannot_be_read_is_a_problem_of_its_dataset_alone(
    config, monkeypatch, content, tmp_path
):
    real = published.rows

    def damaged(path, **how):
        if path.read_bytes() != world.TASK_CSV:
            return real(path, **how)
        (tmp_path / "bad.csv").write_bytes(content)
        if content.startswith(b"\xff"):
            raise zlib.error("quotes a cell: case_1")
        return real(tmp_path / "bad.csv", **how)

    monkeypatch.setattr(clinical_tables.published, "rows", damaged)
    made = create(config, datasets="kidneys,kidtask")
    assert made["incomplete"] == ["kidtask"]
    said = " ".join(next(d for d in made["datasets"] if d["dataset_id"] == "kidtask")["problems"])
    assert "it is damaged (" in said and "case_1" not in said


def sexes(values, of_headers):
    """What the headers or a table say of patients 0, 1, 2 ..."""
    source = harmonize.HEADERS if of_headers else "t.csv"
    row = {"concept": "sex", "source_file": source}
    return harmonize.Found(
        values=[{**row, "patient_id": str(n), "value": s} for n, s in enumerate(values)],
        of_headers=of_headers,
    )


MIXED = ["male", "female", "female"] * 10


@pytest.mark.parametrize(
    ("headers", "table", "said", "other"),
    [
        (MIXED, MIXED, "for 30 of 30 patients", False),
        (MIXED, MIXED[1:] + MIXED[:1], "for 10 of 30 patients", True),
        (MIXED[:9], MIXED[1:10], "not compared: 9 patients have a sex in both", False),
        (["female"] * 30, ["female"] * 30, "not compared: nearly all patients have one sex", False),
        (["male"] * 30, MIXED, "not compared: nearly all patients have one sex", False),
        (["female"] * 29 + ["male"], ["male"] + ["female"] * 29, "not compared: nearly", False),
    ],
)
def test_ids_that_were_shuffled_are_seen_where_the_sexes_can_show_it(
    config, headers, table, said, other
):
    ds = registry.load(config)["kidscans"]
    found = clinical_tables.compared(ds, [sexes(table, False), sexes(headers, True)])
    assert said in found.said and found.of_other_people is other
    assert clinical_tables.compared(ds, [sexes(headers, True)]).said == ""  # no table, no question


def test_a_table_of_other_people_than_the_images_is_not_used(config, monkeypatch):
    create(config, "before", datasets="kidscans")
    (row,) = api.cohort_report("before", config=config, verbose=False)["datasets"]
    assert row["tables_and_images"].startswith("not compared: ")
    assert "Do clinical tables and images" in api.cohort_report(
        "before", markdown=True, config=config, verbose=False
    )
    of_others = clinical_tables.Compared("the sex agrees for few", of_other_people=True)
    monkeypatch.setattr(clinical_tables, "compared", lambda *_: of_others)
    monkeypatch.setattr(clinical_tables, "cases", lambda *_: [{"patient_id": "FAKE-kidscans-001"}])
    made = create(config, datasets="kidscans")
    assert made["incomplete"] == ["kidscans"] and made["people"] == 2
    assert "they do not name the same people" in made["datasets"][0]["problems"][0]
    assert query(config, "SELECT count(*) FROM outcomes") == [(0,)]
    assert query(config, "SELECT count(*) FROM molecular_profiles") == [(0,)]


def test_a_value_that_nobody_has_is_pointed_out(config, caplog):
    create(config, where=["tumor_grade=G3", "tumor_grade=G4"], exclude="sex=female", verbose=True)
    text = caplog.text
    assert "no patient has tumor_grade=G4: is it written" in text and "sex=female" not in text


def test_a_manifest_of_some_groups_only_is_named_as_the_reason_for_what_is_missing(config):
    api.manifest("kidneys", groups="ct", config=config, verbose=False)
    made = create(config, datasets="kidneys")
    (row,) = made["datasets"]
    assert made["incomplete"] == ["kidneys"]
    assert "lists only ct" in row["problems"][0]
    assert "radget manifest kidneys --force --groups ct,seg,tables" in row["problems"][0]


def test_a_failed_list_of_cases_leaves_the_clinical_tables_in_the_lockfile(config, monkeypatch):
    def broken(*_):
        raise RadgetError("the manifest has no cases.csv")

    monkeypatch.setattr(clinical_tables, "cases", broken)
    made = create(config, datasets="kidneys")
    (row,) = made["datasets"]
    assert row["status"] == "partly read" and row["problems"] == ["the manifest has no cases.csv"]
    assert made["people"] == 4
    lock = json.loads((config.parent / "root/cohorts/mine/cohort.lock.json").read_text())
    assert [table["name"] for table in lock["datasets"][0]["clinical_tables"]] == ["kidneys.csv"]


def test_a_dataset_that_failed_gives_no_patient(config, monkeypatch):
    compared = clinical_tables.compared

    def broken(ds, found):
        if ds.dataset_id == "kidneys":
            raise RadgetError("no comparison")
        return compared(ds, found)

    monkeypatch.setattr(clinical_tables, "compared", broken)
    made = create(config, datasets="kidneys,kidscans")
    failed, read = made["datasets"]
    assert failed["status"] == "failed" and failed["problems"] == ["no comparison"]
    assert read["status"] == "read" and made["people"] == 2


def test_a_query_with_two_columns_of_one_name_is_refused(config):
    create(config, datasets="kidneys")
    with pytest.raises(RadgetError, match="two columns are named patient_id"):
        query(config, "SELECT a.patient_id, b.patient_id FROM patients a JOIN patients b ON true")
    assert query(config, "SELECT 1 AS a, 2 AS b") == [(1, 2)]


def test_files_that_another_dataset_holds_need_no_room(config, monkeypatch):
    api.download("kidneys", config=config, accept_licence=True, verbose=False)
    create(config, datasets="kidtask")
    monkeypatch.setattr(shutil, "disk_usage", lambda _: shutil._ntuple_diskusage(9, 9, 0))
    got = api.cohort_download("mine", groups="ct", accept_licence=True, config=config)
    assert got["cohort_objects"]["kidtask"]["ct"][0]["ok"] == 2


def test_only_what_cannot_both_be_true_is_a_contradiction():
    import duckdb

    db = duckdb.connect()
    db.execute(
        "CREATE TABLE outcomes AS SELECT * FROM (VALUES "
        "('a', 'OS', 'surgery', true, 100, 1), ('a', 'OS', 'surgery', false, 300, 2), "  # dead, then alive
        "('b', 'OS', 'surgery', true, 900, 1), ('b', 'OS', 'surgery', false, 300, 2), "  # followed longer
        "('c', 'OS', 'surgery', true, 100, 1), ('c', 'OS', 'diagnosis', false, 300, 2), "  # another clock
        "('d', 'OS', 'surgery', true, 100, 1), ('d', 'OS', 'surgery', true, 101, 2)"
        ") AS t(person_id, endpoint, time_origin, event, time_days, dataset_id)"
    )
    db.execute(
        "CREATE TABLE patients AS SELECT * FROM (VALUES ('a', 'male'), ('a', 'female'), "
        "('b', 'male'), ('b', 'male'), ('c', 'male'), ('c', NULL)) AS t(person_id, sex)"
    )
    assert reporting._contradicting(db) == {"OS event": 1, "sex": 1}
    assert reporting._followed_longer(db) == {"OS event": 1}


def test_the_report_shows_contradictions_and_hides_the_times_of_few_people(config, monkeypatch):
    create(config, datasets="kidneys,kidtask")
    report = api.cohort_report("mine", config=config, verbose=False)
    assert report["people"]["with_contradicting_records"] == {}
    assert not any("longest" in key for outcome in report["outcomes"] for key in outcome)
    monkeypatch.setattr(reporting, "_contradicting", lambda _: {"OS event": 2, "sex": 1})
    page = api.cohort_report("mine", markdown=True, config=config, verbose=False)
    assert "contradict each other on the OS event of 2, sex of 1" in page
    assert "too few" in page  # no median of two people: it would be one person's own time


def test_a_lockfile_rebuilds_the_same_cohort_elsewhere(config, tmp_path):
    create(config, exclude="malignant=no")
    shared = tmp_path / "root" / "cohorts" / "mine" / "cohort.lock.json"
    elsewhere = tmp_path / "elsewhere"
    made = api.cohort_create(
        "theirs", lock=shared, root=elsewhere, config=config, accept_licence=True, verbose=False
    )
    assert made["people"] == 5 and made["differs"] == []
    lock = json.loads(shared.read_text())
    lock["datasets"][0]["patients_included"] = 99
    shared.write_text(json.dumps(lock))
    made = create(config, "again", datasets=None, lock=shared)
    assert made["differs"] == ["kidneys: patients included differ"]
    with pytest.raises(RadgetError, match="not both"):
        create(config, "again", datasets=None, lock=shared, recipe="kidney-ct")
    with pytest.raises(RadgetError, match="not a cohort lockfile"):
        create(config, "again", datasets=None, lock=config)


def test_a_cohort_is_replaced_only_when_asked_and_keeps_its_checksums(config, tmp_path):
    create(config, datasets="kidneys")
    api.cohort_download("mine", groups="ct", accept_licence=True, config=config, verbose=False)
    with pytest.raises(RadgetError, match="--force"):
        create(config, datasets="kidneys")
    create(config, datasets="kidneys", force=True, offline=True)
    folder = tmp_path / "root" / "cohorts" / "mine"
    assert (folder / "manifests" / "kidneys" / "ct" / "ledger").is_dir()
    assert api.cohort_verify("mine", deep=True, config=config, verbose=False)["passed"]
    (folder / "my_notes.txt").write_text("mine")
    with pytest.raises(RadgetError, match=r"my_notes\.txt"):
        create(config, datasets="kidneys", force=True, offline=True)
    assert (folder / "my_notes.txt").read_text() == "mine"
    assert [path.name for path in folder.parent.iterdir()] == ["mine"]  # nothing left half made


def test_a_table_that_does_not_arrive_leaves_the_rest_and_says_so(config, web):
    web.files.pop(world.TASK_URL)
    made = create(config, datasets="kidneys,kidtask")
    assert made["incomplete"] == ["kidtask"]
    (kidtask,) = [d for d in made["datasets"] if d["dataset_id"] == "kidtask"]
    assert kidtask["status"] == "partly read" and "task.csv" in kidtask["problems"][0]
    assert cli.main(["cohort", "create", "again", "--datasets", "kidtask", "--config", str(config)])


def test_a_dataset_that_fails_does_not_take_the_others_along(config, web):
    get = web.get
    web.get = lambda url, params, headers: (_ for _ in ()).throw(RadgetError("the host is down"))
    made = create(config, datasets="kidneys,kidscans")
    assert made["incomplete"] == ["kidneys"] and made["people"] == 2
    with pytest.raises(RadgetError, match="none of the cohort's datasets could be read"):
        create(config, "alone", datasets="kidneys")
    web.get = get


def test_an_index_that_cannot_be_read_fails_the_datasets_of_idc_alone(config, monkeypatch):
    def broken():
        raise RadgetError("idc-index is not installed")

    monkeypatch.setattr(idc, "client", broken)
    made = create(config, datasets="kidneys,kidscans")
    assert made["incomplete"] == ["kidscans"] and made["people"] > 0
    (kidscans,) = [d for d in made["datasets"] if d["dataset_id"] == "kidscans"]
    assert kidscans["status"] == "failed" and "not installed" in kidscans["problems"][0]


def test_what_its_owner_gave_out_counts_once_it_is_imported(config, tmp_path):
    given = tmp_path / "given"
    for patient in ("P1", "P2"):
        (given / patient).mkdir(parents=True)
        (given / patient / "ct.nii.gz").write_bytes(patient.encode())
    api.import_("owned", given, config=config, accept_licence=True, verbose=False)
    made = create(config, datasets="kidtask,owned")
    assert made["people"] == 4
    assert {d["dataset_id"]: d["status"] for d in made["datasets"]}["owned"] == "read"
    got = api.cohort_download("mine", groups="ct", config=config, verbose=False)
    assert set(got["cohort_objects"]) == {"kidtask"}  # nothing is fetched from an owner


def test_images_of_no_known_modality_are_said_to_be_so(config, monkeypatch):
    rules = dataclasses.replace(vocabulary.load(), groups=())
    monkeypatch.setattr(vocabulary, "load", lambda: rules)
    made = create(config, datasets="kidneys")
    assert made["people"] == 0 and made["incomplete"] == ["kidneys"]
    assert "no rule says which modality" in made["datasets"][0]["problems"][0]


def test_a_table_that_another_run_listed_meanwhile_is_no_problem(config, monkeypatch):
    real = clinical_tables.pipeline.build_companions

    def beaten(*args, **more):
        real(*args, **more)
        raise RadgetError("the manifest exists")

    monkeypatch.setattr(clinical_tables.pipeline, "build_companions", beaten)
    made = create(config, datasets="kidscans")
    assert made["incomplete"] == [] and made["people"] == 2


def test_offline_uses_what_is_here(config, web):
    create(config)
    before = len(web.calls)
    made = create(config, "again", offline=True)
    assert len(web.calls) == before and made["people"] == 6


@pytest.mark.parametrize("name", ["../evil", "Upper", "a b", "", "-x"])
def test_a_name_that_is_no_folder_name_is_refused(config, name):
    with pytest.raises(RadgetError, match="name"):
        create(config, name)


@pytest.mark.parametrize(
    ("more", "why"),
    [
        ({"datasets": "kidneys", "disease": "kidney cancre"}, "did you mean kidney-cancer"),
        ({"datasets": None}, r"not one of radget's recipes \(kidney-ct\): .* --datasets"),
        ({"where": "sex"}, "variable=value"),
        ({"min_phases": 0}, "min_phases"),
    ],
)
def test_options_that_make_no_sense_are_refused(config, more, why):
    with pytest.raises(RadgetError, match=why):
        create(config, **more)


def test_datasets_can_be_chosen_by_disease(config):
    made = create(config, datasets=None, disease="kidney cancer")
    assert [d["dataset_id"] for d in made["datasets"]] == [
        "kidneys",
        "kidtask",
        "kidscans",
        "owned",
    ]


def unmet(config, dataset):
    rows = query(
        config,
        "SELECT patient_id, unmet FROM cohort_memberships "
        f"WHERE dataset_id = '{dataset}' ORDER BY 1",
    )
    return dict(rows)


def test_a_disease_is_asked_of_each_patient_and_not_only_of_the_dataset(config):
    create(config, datasets=None, disease="renal cancer")
    of_cases = {"case_1": "", "case_2": "", "case_3": "", "case_4": "disease renal cancer"}
    assert unmet(config, "kidneys") == of_cases  # case 4 is benign by its own record
    assert unmet(config, "kidtask") == dict.fromkeys(("case_1", "case_2"), "disease renal cancer")
    assert unmet(config, "kidscans")["FAKE-kidscans-001"] == ""  # everyone in it has the disease
    report = api.cohort_report("mine", config=config, verbose=False)
    assert report["people_by_disease"] == {"kidney-cancer": 5}
    (said,) = [c for c in report["cautions"] if "which of its patients have" in c]
    assert said.startswith("kidtask: ") and "disease renal cancer" in said


@pytest.mark.parametrize(
    ("asked", "included"),
    [
        ({"disease": "kidney cancer"}, ["case_1", "case_2", "case_3"]),
        ({"disease": "benign kidney tumor"}, ["case_4"]),
        ({"disease": "kidney tumor"}, ["case_1", "case_2", "case_3", "case_4"]),  # the wider term
        ({"disease": "lung cancer"}, []),
        ({"where": "disease=benign-kidney-tumor"}, ["case_4"]),
    ],
)
def test_a_disease_with_datasets_chooses_among_their_patients(config, asked, included):
    made = create(config, datasets="kidneys", **asked)
    assert [d["dataset_id"] for d in made["datasets"]] == ["kidneys"]
    rows = query(config, "SELECT patient_id FROM patients ORDER BY 1")
    assert [row[0] for row in rows] == included


def test_the_disease_of_a_patient_says_where_it_comes_from(config):
    create(config, datasets="kidneys,kidscans")
    rows = query(
        config,
        "SELECT patient_id, value, original_value, source_column FROM provenance "
        "WHERE concept = 'disease' AND patient_id IN ('case_4', 'FAKE-kidscans-001') ORDER BY 1",
    )
    assert rows == [
        ("FAKE-kidscans-001", "kidney-cancer", "", "facts.everyone_has"),
        ("case_4", "benign-kidney-tumor", "false", "malignant"),
    ]


def test_a_recipe_file_that_selects_by_disease_asks_it_of_each_patient(config, tmp_path):
    own = tmp_path / "own.toml"
    text = 'schema = 1\nname = "own"\nversion = "1"\ntitle = "Own"\n'
    own.write_text(text + '[select]\ndisease = "RCC"\n')
    create(config, datasets=None, recipe=own)
    assert unmet(config, "kidneys")["case_4"] == "disease RCC"
    own.write_text(text + 'datasets = ["kidneys"]\n[exclude]\ndiseases = ["RCC"]\n')
    create(config, datasets=None, recipe=own, force=True)
    assert [who for who, why in unmet(config, "kidneys").items() if not why] == ["case_4"]


def test_a_disease_narrows_what_a_recipe_selects_its_datasets_by(config, tmp_path):
    own = tmp_path / "own.toml"
    own.write_text(
        'schema = 1\nname = "own"\nversion = "1"\ntitle = "Own"\n[select]\nendpoint = "OS"\n'
    )
    made = create(config, datasets=None, recipe=own, disease="kidney cancer")
    assert [d["dataset_id"] for d in made["datasets"]] == ["kidneys"]  # the one that documents OS
    assert unmet(config, "kidneys")["case_4"] == "disease kidney cancer"


def test_a_disease_that_is_asked_for_replaces_the_recipes_own(config, tmp_path):
    own = tmp_path / "own.toml"
    own.write_text(
        'schema = 1\nname = "own"\nversion = "1"\ntitle = "Own"\ndatasets = ["kidneys"]\n'
        '[include]\ndiseases = ["RCC"]\n'
    )
    create(config, datasets=None, recipe=own, disease="benign kidney tumor")
    assert [who for who, why in unmet(config, "kidneys").items() if not why] == ["case_4"]


def test_a_shipped_recipe_is_used_by_its_name_or_changed(config, tmp_path):
    made = create(config, "kidney-ct", datasets=None)
    assert made["people"] == 3  # its recipe leaves out the benign case
    assert 'version = "3"' in api.cohort_show("kidney-ct", config=config, verbose=False)
    made = create(config, "men", datasets=None, recipe="kidney-ct", where="sex=male")
    assert made["people"] == 1
    text = api.cohort_show("men", config=config, verbose=False)
    assert 'version = "3+changed"' in text and 'name = "men"' in text
    own = tmp_path / "own.toml"
    own.write_text(text.replace('"male"', '"female"'))
    assert create(config, "women", datasets=None, recipe=own)["people"] == 2


# ---- export ----


@pytest.mark.parametrize("form", ["parquet", "csv", "duckdb"])
def test_an_export_has_every_table_and_the_lockfile(config, tmp_path, form):
    create(config)
    to = tmp_path / "out"
    api.cohort_export("mine", to=to, format=form, config=config, verbose=False)
    names = {path.name for path in to.iterdir()}
    assert {"cohort.toml", "cohort.lock.json"} < names
    assert len(names) == (3 if form == "duckdb" else 18)
    assert stat.S_IMODE(to.stat().st_mode) == 0o700
    if form == "duckdb":
        with fake_index.duckdb.connect(str(to / "mine.duckdb")) as db:
            assert db.sql("SELECT count(*) FROM patients").fetchall() == [(8,)]
    with pytest.raises(RadgetError, match="exists"):
        api.cohort_export("mine", to=to, format=form, config=config, verbose=False)


# ---- the command line ----


def test_the_commands_from_create_to_verify(config, capsys, tmp_path):
    def run(*args):
        status = cli.main(["cohort", *args, "--config", str(config), "-q"])
        printed = capsys.readouterr()
        return status, printed.out + printed.err

    status, out = run("create", "mine", "--datasets", "kidneys", "--modality", "CT")
    assert status == 2 and "non-commercial use only" in out
    status, out = run("create", "mine", "--datasets", "kidneys", "--accept-licence")
    assert status == 0 and json.loads(out)["people"] == 4
    status, out = run("list")
    assert status == 0 and {r["cohort"]: r["people"] for r in json.loads(out)} == {
        "kidney-ct": None,
        "mine": 4,
    }
    status, out = run("show", "mine")
    assert status == 0 and 'datasets = ["kidneys"]' in out
    status, out = run("report", "mine", "--markdown")
    assert status == 0 and out.startswith("# ")
    status, _ = run("download", "mine", "--groups", "ct", "--limit", "1", "--accept-licence")
    assert status == 0
    status, _ = run("verify", "mine")
    assert status == 1  # a pilot is not the whole
    status, _ = run("download", "mine", "--groups", "ct,seg", "--accept-licence")
    assert status == 0
    status, _ = run("verify", "mine", "--deep")
    assert status == 0
    status, out = run("query", "mine", "SELECT count(*) AS n FROM patients", "--csv")
    assert status == 0 and out.split() == ["n", "4"]
