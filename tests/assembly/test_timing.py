"""When exams were made: what TCIA publishes, a trial's rounds, and what a source says of everyone."""

import hashlib
import stat
from pathlib import Path

import pytest

from radget import api, registry
from radget.assembly import timing, vocabulary
from radget.assembly.selection import Exam, Moment, Profile
from radget.assembly.vocabulary import ExamOrder, ExamRounds, Harmonization
from radget.errors import RadgetError
from radget.sources import tcia
from tests import fake_index
from tests.assembly import world
from tests.http_fakes import FakeHTTP

pytestmark = pytest.mark.skipif(fake_index.duckdb is None, reason="needs duckdb")
RULES = """
[[exam_days]]
event = "diagnosis"
published_as = "DIAGNOSIS"
source = "TCIA: days from the diagnosis"
collections = { kidscans = "KID-Scans" }

[[exam_order]]
datasets = ["kidneys"]
exams = "every"
at_most_days = 30
source = "the paper: CT within 30 days before surgery"
"""


def study(patient, number):
    return f"1.2.3.4.0.{patient}.{number}"  # as tests/fake_index.py names it


EXAMS = [  # patient 1 was seen before and after the diagnosis, patient 2 on the day itself
    (study(1, 1), "DIAGNOSIS", "-20.0"),
    (study(1, 2), "DIAGNOSIS", "131"),
    (study(2, 1), "DIAGNOSIS", "0"),
    (study(3, 1), "REGISTRATION", "-5"),
    ("1.2.3.4.0.9.9", None, None),
]


@pytest.fixture
def tcia_exams():
    """What TCIA answers. A test changes it."""
    return [
        {
            "StudyInstanceUID": uid,
            "PatientID": "FAKE-kidscans-001",
            "LongitudinalTemporalEventType": event,
            "LongitudinalTemporalOffsetFromEvent": days,
        }
        for uid, event, days in EXAMS
    ]


@pytest.fixture
def config(tmp_path, monkeypatch, tcia_exams):
    monkeypatch.setattr("time.sleep", lambda _: None)
    web = FakeHTTP().install(monkeypatch)
    hosts = world.Hosts(web)

    def get(url, params, headers):
        if url == f"{tcia.BASE}/getPatientStudy":
            assert params == {"Collection": "KID-Scans"}
            return tcia_exams
        return hosts.get(url, params, headers)

    web.get = get
    rules = tmp_path / "rules.toml"
    rules.write_text(world.RULES + RULES)
    loaded = vocabulary.load.__wrapped__(rules)
    monkeypatch.setattr(vocabulary, "load", lambda: loaded)
    with fake_index.installed(fake_index.FakeClient(world.index())):
        yield world.registry(tmp_path)


def create(config, **more):
    options = {"accept_licence": True, "verbose": False, "force": True, **more}
    return api.cohort_create("mine", config=config, **options)


def query(config, sql):
    found = api.cohort_query("mine", sql, ids=True, config=config, verbose=False)
    return [tuple(row) for row in found.itertuples(index=False)]


def test_a_cohort_takes_only_the_exams_in_time_and_what_was_made_from_them(config):
    made = create(config, datasets="kidscans", exam_before="diagnosis", within_days=20)
    assert made["people"] == 1 and made["incomplete"] == []
    exams = "SELECT study_id, days_from_diagnosis, side_of_diagnosis, timing_source FROM studies"
    assert query(config, exams) == [(study(1, 1), -20, "before", "TCIA: days from the diagnosis")]
    kinds = "SELECT kind, count(*) FROM files GROUP BY 1 ORDER BY 1"
    assert query(config, kinds) == [("image", 2), ("mask", 1)]  # the CT, its mask and the slide
    assert (
        create(config, datasets="kidscans", exam_before="diagnosis", within_days=19)["people"] == 0
    )


def test_before_and_after_asks_for_both_and_takes_both(config):
    asked = {"exam_before": "diagnosis", "exam_after": "diagnosis"}
    assert create(config, datasets="kidscans", **asked)["people"] == 1
    assert query(config, "SELECT days_from_diagnosis FROM studies ORDER BY 1") == [(-20,), (131,)]
    report = api.cohort_report("mine", config=config, verbose=False)
    (row,) = report["timing"]
    assert (row["before_diagnosis"], row["after_diagnosis"], row["before_treatment"]) == (1, 1, 0)
    page = api.cohort_report("mine", markdown=True, config=config, verbose=False)
    assert "| kidscans | 1 | 1 | 0 | 0 |" in page


def test_what_a_source_says_of_everyone_counts_as_far_as_it_goes(config):
    asked = {"datasets": "kidneys", "exam_before": "treatment"}
    everyone = create(config, datasets="kidneys")["people"]
    assert create(config, **asked)["people"] == create(config, **asked, within_days=30)["people"]
    assert create(config, **asked)["people"] == everyone > 0
    assert create(config, **asked, within_days=29)["people"] == 0
    create(config, **asked)
    placed = "SELECT DISTINCT days_from_treatment IS NULL, side_of_treatment FROM series"
    assert query(config, placed) == [(True, "before")]


def test_the_days_are_kept_for_the_owner_only_pinned_and_not_asked_again(config, tcia_exams):
    create(config, datasets="kidscans")
    root = Path(registry.settings(config)[0])
    file = root / "kidscans" / "links" / "tcia_KID-Scans.csv"
    assert stat.S_IMODE(file.stat().st_mode) == 0o600
    assert "FAKE-kidscans" not in file.read_text()
    lock = (root / "cohorts" / "mine" / "cohort.lock.json").read_text()
    assert '"tcia_KID-Scans.csv"' in lock and study(1, 1) not in lock
    tcia_exams.clear()
    again = create(config, datasets="kidscans", exam_before="diagnosis", offline=True)
    assert again["people"] == 1 and again["incomplete"] == []


@pytest.mark.parametrize("answer", ["nothing", "an error page"])
def test_without_the_days_the_dataset_is_read_and_nobody_is_in_time(config, tcia_exams, answer):
    tcia_exams[:] = [] if answer == "nothing" else [{"StudyInstanceUID": "1.2"}]
    made = create(config, datasets="kidscans")
    assert made["people"] == 2 and made["incomplete"] == ["kidscans"]
    assert "days of its exams" in "; ".join(made["datasets"][0]["problems"])
    assert create(config, datasets="kidscans", exam_before="diagnosis")["people"] == 0


# ---- the rules on their own ----


def placed(rule, *dates, name="p"):
    """The sides on which a rule puts the exams of one patient, by their dates."""
    exams = {str(n): Exam({"CT"}, date=date) for n, date in enumerate(dates)}
    rules = Harmonization("1", "", {}, (), exam_order=(rule,))
    timing.place(
        registry.get("nlst"), {"p": name}, {"p": Profile(exams=exams)}, timing.Moments(), rules
    )
    return [exam.when["treatment"].side if exam.when else "" for exam in exams.values()]


def test_the_first_day_is_before_the_last_after_and_between_them_nothing_is_said():
    rule = ExamOrder(("nlst",), "first and last", "a page")
    assert placed(rule, "2001-05-01", "2001-01-01", "2001-01-01") == ["after", "before", "before"]
    assert placed(rule, "2001-01-01", "2001-03-01", "2001-05-01") == ["before", "", "after"]
    assert placed(rule, "2001-01-01") == ["before"]
    assert placed(rule, "2001-01-01", "") == ["", ""]  # the day without a date may be the first


def test_a_patient_that_a_statement_is_not_true_of_is_left_out_by_the_hash_of_their_id():
    not_true = (hashlib.sha256(b"FAKE-7").hexdigest(),)
    rule = ExamOrder(("nlst",), "every", "a page", except_sha256=not_true)
    assert placed(rule, "2001-01-01", name="FAKE-7") == [""]
    assert placed(rule, "2001-01-01", name="FAKE-8") == ["before"]


def test_a_screening_round_is_placed_by_its_own_day_and_the_day_of_the_diagnosis(tmp_path):
    table = tmp_path / "rounds.csv"
    table.write_text("id,found,first,second\nA,400,2,370\nB,,3,380\nC,370,,370\n")
    years = (("1999", "first"), ("2000", "second"))
    rule = ExamRounds("nlst", "rounds.csv", "id", "diagnosis", "found", years, "the table")
    rules = Harmonization("1", "", {}, (), exam_rounds=(rule,))
    ds = registry.get("nlst")
    found = timing.here(ds, api_paths(ds, tmp_path), rules, [("rounds.csv", table)]).by_year
    assert {who: when["diagnosis"].days for who, when in found.items()} == {
        ("A", "1999"): -398,
        ("A", "2000"): -30,
        ("C", "2000"): 0,
    }
    assert found["C", "2000"]["diagnosis"] == Moment("same day", 0, source="the table")


def api_paths(ds, root):
    from radget.cohort.dataset_manifests import resolve

    return resolve(ds, root=root)[1]


def test_the_shipped_rules_name_registered_datasets_and_say_who_says_so():
    rules = vocabulary.load()
    known = registry.load()
    for rule in rules.exam_days:
        assert rule.source and {name for name, _ in rule.collections} <= set(known)
    for rule in rules.exam_order:
        assert rule.source and set(rule.datasets) <= set(known)
        assert all(len(digest) == 64 for digest in rule.except_sha256)
    assert {rule.dataset for rule in rules.exam_rounds} <= set(known)
    # The workbook and TCIA disagree on the sign, so its days from the diagnosis are not used
    assert "hcc_tace_seg" not in {name for rule in rules.exam_days for name, _ in rule.collections}


def test_a_rule_with_an_unknown_event_is_refused(tmp_path):
    rules = tmp_path / "rules.toml"
    rules.write_text(world.RULES + RULES.replace('event = "diagnosis"', 'event = "birth"'))
    with pytest.raises(RadgetError, match="the event of an exam 'birth' is none of diagnosis"):
        vocabulary.load.__wrapped__(rules)
