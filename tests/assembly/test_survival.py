"""Kaplan-Meier medians and the outcomes of a report.

The remission times are the leukemia trial that R ships as MASS::gehan, and the medians expected of
them are those of survfit in R's survival package.
"""

import duckdb
import pytest

from radget.assembly import survival

CONTROL = [1, 1, 2, 2, 3, 4, 4, 5, 5, 8, 8, 8, 8, 11, 11, 12, 12, 15, 17, 22, 23]
RELAPSED = [6, 6, 6, 7, 10, 13, 16, 22, 23]
IN_REMISSION = [6, 9, 10, 11, 17, 19, 20, 25, 32, 32, 34, 35]
TREATED = [*((days, True) for days in RELAPSED), *((days, False) for days in IN_REMISSION)]


def test_the_medians_are_those_of_r():
    assert survival.median_time([(days, True) for days in CONTROL]) == 8
    assert survival.median_time(TREATED) == 23
    assert survival.median_time([(days, not event) for days, event in TREATED]) == 25  # follow-up


def test_a_median_that_half_never_reached_is_not_made_up():
    seen = [(10.0, True)] * 5 + [(1000.0, False)] * 20
    found = survival.summary(seen)
    assert (found["median_days"], found["median_state"]) == (None, "not reached")
    assert (found["follow_up_days"], found["follow_up_state"]) == (1000, "estimated")


def test_exactly_one_half_is_a_median():
    # 1/3 lost at each step of three, then a quarter: products that a float writes as 0.5000...01
    seen = [(1, True), (2, True), (3, True), (4, False), (5, False), (6, False)]
    assert survival.median_time(seen) == 3


def test_a_time_of_few_people_is_never_shown():
    # The last of 30 dies when all others have left: the curve falls to 0 at that person's own time.
    found = survival.summary([(day, False) for day in range(29)] + [(99, True)])
    assert (found["median_days"], found["median_state"]) == (None, "too few")
    assert found["follow_up_days"] == 14
    assert survival.summary([(5, True)] * 6)["follow_up_state"] == "too few"
    assert survival.median_time([]) is None


@pytest.fixture
def db():
    made = duckdb.connect()
    made.execute(
        "CREATE TABLE datasets AS SELECT * FROM (VALUES ('a', 0), ('b', 1)) t(dataset_id, place)"
    )
    made.execute(
        "CREATE TABLE outcomes AS SELECT * FROM (VALUES "
        "('p1', 'OS', 'surgery', 'a', true, 100.0), ('p1', 'OS', 'surgery', 'b', false, 90.0), "
        "('p1', 'OS', 'diagnosis', 'b', true, 130.0), "  # the same person by another clock
        "('p2', 'OS', 'surgery', 'a', NULL, NULL), ('p2', 'OS', 'surgery', 'b', false, 70.0), "
        "('p3', 'OS', 'surgery', 'b', true, NULL)"
        ") t(person_id, endpoint, time_origin, dataset_id, event, time_days)"
    )
    made.execute("ALTER TABLE outcomes ADD COLUMN patient_id VARCHAR")
    made.execute("UPDATE outcomes SET patient_id = person_id")
    return made


def test_a_person_counts_once_for_each_clock_by_the_first_dataset_that_knows(db):
    surgery, diagnosis = survival.outcomes(db)
    assert (surgery["time_origin"], surgery["people"], surgery["events"]) == ("surgery", 2, 1)
    assert [(p["dataset_id"], p["people"], p["events"]) for p in surgery["by_dataset"]] == [
        ("a", 1, 1),
        ("b", 2, 0),  # all of its own patients, also the one that a holds too
    ]
    assert surgery["records_incomplete"] == 2
    assert not any("median" in key for key in surgery)  # none over two datasets together
    assert (diagnosis["time_origin"], diagnosis["people"]) == ("diagnosis", 1)
    assert "p1" not in str([surgery, diagnosis])
