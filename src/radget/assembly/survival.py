"""Outcomes of a cohort in counts, with Kaplan-Meier medians.

The plain median of everybody's times is no median survival: it takes the last contact of the living
for a death. Kaplan-Meier uses such a time only for as long as the person was seen.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Sequence
from typing import Any

FEWEST = 5  # people behind a median: with fewer it could be one person's own time
ESTIMATED, NOT_REACHED, TOO_FEW = "estimated", "not reached", "too few"
ROUNDING = 1e-9  # what a product of fractions may be off by


def outcomes(db: Any) -> list[dict[str, Any]]:
    """Each endpoint by the moment its time starts at. Two moments are never added up.

    A dataset's numbers are of all its patients in the cohort, also those whom another dataset holds
    too, so they can be held against what the dataset publishes. In the people and events of the
    whole row each person counts once, by the first dataset that knows both the event and the time.
    Medians are given by dataset only: one over several would describe no population. No person's id
    or time leaves this function.
    """
    groups: dict[tuple[str, str], dict[str, list[tuple[float, bool]]]] = defaultdict(dict)
    once: dict[tuple[str, str], list[bool]] = defaultdict(list)  # each person's event
    for endpoint, origin, dataset, event, days, of_dataset, of_all in db.execute(
        "SELECT endpoint, time_origin, dataset_id, event, time_days, "
        "row_number() OVER (PARTITION BY person_id, endpoint, time_origin, dataset_id "
        "ORDER BY patient_id), "
        "row_number() OVER (PARTITION BY person_id, endpoint, time_origin "
        "ORDER BY place, patient_id) "
        "FROM outcomes JOIN datasets USING (dataset_id) "
        "WHERE event IS NOT NULL AND time_days IS NOT NULL ORDER BY place"
    ).fetchall():
        if of_dataset == 1:
            groups[endpoint, origin].setdefault(dataset, []).append((days, event))
        if of_all == 1:
            once[endpoint, origin].append(event)
    missing = {
        (endpoint, origin): int(count)
        for endpoint, origin, count in db.execute(
            "SELECT endpoint, time_origin, count(*) FROM outcomes "
            "WHERE event IS NULL OR time_days IS NULL GROUP BY 1, 2"
        ).fetchall()
    }
    found = [
        {
            "endpoint": key[0],
            "time_origin": key[1],
            "people": len(once[key]),
            "events": sum(once[key]),
            "records_incomplete": missing.get(key, 0),
            "by_dataset": [{"dataset_id": name, **summary(part)} for name, part in parts.items()],
        }
        for key, parts in groups.items()
    ]
    return sorted(found, key=lambda row: (row["endpoint"], -row["people"], row["time_origin"]))


def summary(seen: Sequence[tuple[float, bool]]) -> dict[str, Any]:
    """People, events, the median time to the event and the median follow-up of one group.

    The follow-up is the reverse Kaplan-Meier estimate: being censored is its event, so an early
    death does not count as a short follow-up.

    Args:
        seen: for each person the days to the event, or to the end of being seen, and whether the
            event happened.

    Returns:
        Each median in whole days with its state: estimated, not reached, or too few when fewer than
        FEWEST people had what it is the median of. In the last two there are no days.
    """
    events = sum(event for _, event in seen)
    found: dict[str, Any] = {"people": len(seen), "events": events}
    censoring = [(days, not event) for days, event in seen]
    for name, group, happened in (
        ("median", seen, events),
        ("follow_up", censoring, len(seen) - events),
    ):
        median = median_time(group) if happened >= FEWEST else None
        state = TOO_FEW if happened < FEWEST else NOT_REACHED if median is None else ESTIMATED
        found[f"{name}_days"] = None if median is None else round(median)
        found[f"{name}_state"] = state
    return found


def median_time(seen: Sequence[tuple[float, bool]]) -> float | None:
    """The first time by which half are estimated to have had the event. None if that is never.

    Args:
        seen: as in summary. Someone censored on the day of another's event was still at risk.
    """
    happened = Counter(days for days, event in seen if event)
    ended = Counter(days for days, _ in seen)
    at_risk, free = len(seen), 1.0
    for days in sorted(ended):
        free *= 1 - happened[days] / at_risk
        if free <= 0.5 + ROUNDING:
            return days
        at_risk -= ended[days]
    return None
