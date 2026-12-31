"""Describe a cohort in counts: people, exams, what is known, outcomes, annotations and size.

Everything is counted from the cohort's own tables, never from what a dataset is said to hold. A
person whom several datasets hold counts once. No row or id of a patient leaves this module.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from radget.assembly import store, survival, vocabulary
from radget.assembly.selection import AFTER, BEFORE
from radget.assembly.vocabulary import EVENTS, RADIOLOGY
from radget.cohort.dataset_manifests import resolve
from radget.discovery.facts_filter import facts_of
from radget.registry import Dataset

RADIOLOGY_SQL = ", ".join(f"'{modality}'" for modality in RADIOLOGY)


def report(
    cohort: Path, lock: dict[str, Any], registry: dict[str, Dataset], root: Path
) -> dict[str, Any]:
    """The report of one cohort.

    Args:
        cohort: its folder.
        lock: its lockfile.
        registry: the registered datasets, for their cautions.
        root: the cohort root, to see which objects are here.

    Returns:
        Counts only.
    """
    with store.connect(cohort) as db:
        people = _one(db, "SELECT count(DISTINCT person_id) FROM patients")
        found = {
            "cohort": lock["cohort"],
            "title": lock["recipe"]["title"],
            "recipe_version": lock["recipe"]["version"],
            "created_utc": lock["created_utc"],
            "people": _people(db, people),
            "datasets": _datasets(db, lock),
            "imaging": _imaging(db),
            "timing": _timing(db),
            "clinical": _clinical(db, people),
            "people_by_disease": _counts(
                db,
                "SELECT disease, count(DISTINCT person_id) FROM diseases GROUP BY 1",
            ),
            "outcomes": survival.outcomes(db),
            "treatments": _counts(
                db, "SELECT type, count(DISTINCT person_id) FROM treatments GROUP BY 1"
            ),
            "annotations": _rows(
                db,
                "SELECT kind, made, count(DISTINCT person_id) AS people, count(*) AS objects "
                "FROM annotations GROUP BY 1, 2 ORDER BY 1, 2",
            ),
            "pairing": _pairing(db, people),
            "download": _download(db, root, registry),
        }
    found["cautions"] = _cautions(found, lock, registry)
    return found


def _one(db: Any, sql: str) -> int:
    return int(db.execute(sql).fetchone()[0])


def _rows(db: Any, sql: str) -> list[dict[str, Any]]:
    cursor = db.execute(sql)
    names = [column[0] for column in cursor.description]
    return [dict(zip(names, row, strict=True)) for row in cursor.fetchall()]


def _counts(db: Any, sql: str) -> dict[str, int]:
    """{label: count}, the largest first."""
    pairs = [(str(label), int(count)) for label, count in db.execute(sql).fetchall()]
    return dict(sorted(pairs, key=lambda pair: (-pair[1], pair[0])))


def _percent(part: int, whole: int) -> float:
    return round(100 * part / whole, 1) if whole else 0.0


# ----------------------------------------------------------------------
# Sections
# ----------------------------------------------------------------------


def _people(db: Any, people: int) -> dict[str, Any]:
    several = _one(
        db,
        "SELECT count(*) FROM (SELECT person_id FROM patients GROUP BY 1 "
        "HAVING count(DISTINCT dataset_id) > 1)",
    )
    unresolved = _rows(
        db,
        "SELECT dataset_a, dataset_b, relation, status, note FROM dataset_overlaps "
        "WHERE NOT resolved ORDER BY 1, 2",
    )
    return {
        "unique": people,
        "records": _one(db, "SELECT count(*) FROM patients"),
        "in_several_datasets": several,
        "with_contradicting_records": _contradicting(db),
        "with_an_event_in_the_longer_follow_up_only": _followed_longer(db),
        "matched_by": _counts(db, "SELECT rule, count(*) FROM identity_mappings GROUP BY 1"),
        "unresolved_overlaps": unresolved,
    }


def _contradicting(db: Any) -> dict[str, int]:
    """For how many people two datasets cannot both be right on an event, or on their sex.

    An event before the time to which another dataset saw the person free of it is one. An event
    after that is only a longer follow-up.
    """
    found = _events_of_one(db, "<")
    sex = _one(
        db,
        "SELECT count(*) FROM (SELECT person_id FROM patients GROUP BY 1 "
        "HAVING count(DISTINCT sex) > 1)",
    )
    return found | ({"sex": sex} if sex else {})


def _followed_longer(db: Any) -> dict[str, int]:
    """For how many people one dataset has an event that another, seen for less time, has not."""
    return _events_of_one(db, ">=")


def _events_of_one(db: Any, when: str) -> dict[str, int]:
    """For how many people one dataset has an event, at a time < or >= another's without it."""
    return _counts(
        db,
        "SELECT a.endpoint || ' event', count(DISTINCT a.person_id) FROM outcomes a "
        "JOIN outcomes b USING (person_id, endpoint, time_origin) "
        f"WHERE a.event AND NOT b.event AND a.time_days {when} b.time_days GROUP BY 1",
    )


def _datasets(db: Any, lock: dict[str, Any]) -> list[dict[str, Any]]:
    """Each dataset: how many patients were considered, taken and left out, and why."""
    reasons: dict[str, dict[str, int]] = {}
    for dataset, reason, count in db.execute(
        "SELECT dataset_id, reason, count(*) FROM (SELECT dataset_id, "
        "unnest(string_split(unmet, '; ')) AS reason FROM cohort_memberships WHERE NOT included) "
        "GROUP BY 1, 2 ORDER BY 3 DESC, 2"
    ).fetchall():
        reasons.setdefault(dataset, {})[reason] = int(count)
    return [
        {
            "dataset_id": entry["dataset_id"],
            "status": entry["status"],
            "release": entry["release"],
            "access": entry["access"],
            "licence": entry["licence"],
            "patients_considered": entry["patients_considered"],
            "patients_included": entry["patients_included"],
            "not_met": reasons.get(entry["dataset_id"], {}),
            "problems": entry["problems"],
            "tables_and_images": entry.get("tables_and_images", ""),
        }
        for entry in lock["datasets"]
    ]


def _imaging(db: Any) -> dict[str, Any]:
    serial = _one(
        db,
        "SELECT count(DISTINCT person_id) FROM (SELECT person_id FROM series JOIN studies "
        "USING (dataset_id, patient_id, person_id, study_id) "
        f"WHERE modality IN ({RADIOLOGY_SQL}) AND study_date <> '' "
        "GROUP BY person_id, dataset_id HAVING count(DISTINCT study_date) > 1)",
    )
    return {
        "exams": _one(db, "SELECT count(DISTINCT (dataset_id, study_id)) FROM studies"),
        "people_whose_exams_are_not_named": _one(
            db,
            "SELECT count(DISTINCT person_id) FROM patients "
            "WHERE person_id NOT IN (SELECT person_id FROM studies)",
        ),
        "series": _one(db, "SELECT count(*) FROM series"),
        "people_by_modality": _counts(
            db, "SELECT modality, count(DISTINCT person_id) FROM series GROUP BY 1"
        ),
        "people_by_contrast_phase": _counts(
            db,
            "SELECT contrast_phase, count(DISTINCT person_id) FROM series "
            "WHERE contrast_phase <> '' GROUP BY 1",
        ),
        "people_with_exams_on_several_days": serial,
        "people_by_manufacturer": _counts(
            db,
            "SELECT manufacturer, count(DISTINCT person_id) FROM series "
            "WHERE manufacturer <> '' GROUP BY 1",
        ),
    }


def _timing(db: Any) -> list[dict[str, Any]]:
    """For how many patients of each dataset an exam is known to be before or after an event."""
    counts = ", ".join(
        f"count(DISTINCT patient_id) FILTER (side_of_{event} = '{side}') AS {side}_{event}"
        for event in EVENTS
        for side in (BEFORE, AFTER)
    )
    rows = _rows(
        db,
        f"SELECT dataset_id, {counts} FROM series JOIN datasets USING (dataset_id) "
        f"WHERE modality IN ({RADIOLOGY_SQL}) AND timing_source <> '' "
        "GROUP BY dataset_id, place ORDER BY place",
    )
    return [row for row in rows if any(isinstance(value, int) and value for value in row.values())]


def _clinical(db: Any, people: int) -> dict[str, dict[str, Any]]:
    """For each concept: for how many people any of their records has a value."""
    found = {}
    for concept in vocabulary.load().concepts.values():
        by_dataset = _counts(
            db,
            f'SELECT dataset_id, count(*) FROM "{concept.table}" '
            f'WHERE "{concept.name}" IS NOT NULL GROUP BY 1',
        )
        if by_dataset:
            known = _one(
                db,
                f'SELECT count(DISTINCT person_id) FROM "{concept.table}" '
                f'WHERE "{concept.name}" IS NOT NULL',
            )
            found[concept.name] = {
                "people": known,
                "percent": _percent(known, people),
                "records_by_dataset": by_dataset,
            }
    return found


def _pairing(db: Any, people: int) -> dict[str, Any]:
    molecular = "SELECT person_id FROM molecular_profiles"
    pathology = "SELECT person_id FROM pathology"
    counts = {
        "molecular": _one(db, f"SELECT count(DISTINCT person_id) FROM ({molecular})"),
        "pathology": _one(db, f"SELECT count(DISTINCT person_id) FROM ({pathology})"),
        "molecular_and_pathology": _one(
            db, f"SELECT count(*) FROM ({molecular} INTERSECT {pathology})"
        ),
    }
    return {
        name: {"people": count, "percent": _percent(count, people)}
        for name, count in counts.items()
    }


def _download(db: Any, root: Path, registry: dict[str, Dataset]) -> dict[str, Any]:
    """What each group weighs and how much of it is here. A shared object weighs once."""
    here = _here(db, root, registry)
    groups: dict[tuple[str, str], dict[str, Any]] = {}
    seen: set[str] = set()
    total = missing = 0
    for dataset, group, object_id, size in db.execute(
        "SELECT dataset_id, group_name, object_id, bytes FROM files JOIN datasets "
        "USING (dataset_id) ORDER BY place, group_name, object_id"
    ).fetchall():
        entry = groups.setdefault(
            (dataset, group),
            {"dataset_id": dataset, "group": group, "objects": 0, "GB": 0.0, "here": 0},
        )
        entry["objects"] += 1
        entry["GB"] += size / 1e9
        entry["here"] += (dataset, object_id) in here
        if object_id not in seen:
            total += size
            missing += 0 if (dataset, object_id) in here else size
            seen.add(object_id)
    return {
        "total_GB": round(total / 1e9, 2),
        "not_here_GB": round(missing / 1e9, 2),
        "groups": [{**entry, "GB": round(entry["GB"], 3)} for entry in groups.values()],
    }


def _here(db: Any, root: Path, registry: dict[str, Dataset]) -> set[tuple[str, str]]:
    """The objects whose folder is in place."""
    images = {
        dataset: resolve(registry[dataset], root=root)[1].images
        for (dataset,) in db.execute("SELECT dataset_id FROM datasets").fetchall()
        if dataset in registry
    }
    return {
        (dataset, object_id)
        for dataset, object_id, relpath in db.execute(
            "SELECT dataset_id, object_id, relpath FROM files"
        ).fetchall()
        if dataset in images and (images[dataset] / relpath).is_dir()
    }


# ----------------------------------------------------------------------
# What to know before using it
# ----------------------------------------------------------------------


def _cautions(
    found: dict[str, Any], lock: dict[str, Any], registry: dict[str, Dataset]
) -> list[str]:
    cautions = list(lock["recipe"].get("notes", []))
    origins: dict[str, list[str]] = {}
    for row in found["outcomes"]:
        origins.setdefault(row["endpoint"], []).append(row["time_origin"])
    cautions += [
        f"{endpoint} is counted from {len(starts)} different moments ({'; '.join(starts)}): "
        "they are different endpoints."
        for endpoint, starts in origins.items()
        if len(starts) > 1
    ]
    cautions += [
        f"{row['dataset_a']} and {row['dataset_b']} may hold the same people ({row['status']}), "
        "and nothing published matches them: the number of people is an upper bound."
        for row in found["people"]["unresolved_overlaps"]
    ]
    for entry in lock["datasets"]:
        if entry["status"] != "read":
            cautions.append(
                f"{entry['dataset_id']}: {entry['status']}: {'; '.join(entry['problems'])}"
            )
        if (unshown := _disease_unshown(entry, found)) is not None:
            cautions.append(
                f"{entry['dataset_id']}: nothing that radget reads says which of its patients have "
                f"the disease ({unshown}), so none is taken. To take them all, name the dataset "
                "with --datasets, without --disease."
            )
        if entry["patients_included"] and entry["dataset_id"] in registry:
            facts = facts_of(registry[entry["dataset_id"]])
            cautions += [f"{entry['dataset_id']}: {caution}" for caution in facts.cautions]
    return cautions


def _disease_unshown(entry: dict[str, Any], found: dict[str, Any]) -> str | None:
    """The criterion on the disease when no patient of a dataset meets it, or None."""
    considered = entry["patients_considered"]
    if not considered or entry["patients_included"]:
        return None
    unmet = next(d for d in found["datasets"] if d["dataset_id"] == entry["dataset_id"])["not_met"]
    return next(
        (why for why, n in unmet.items() if why.startswith("disease ") and n == considered), None
    )


# ----------------------------------------------------------------------
# As Markdown
# ----------------------------------------------------------------------


def markdown(found: dict[str, Any]) -> str:
    """The report as a page to read or to put beside a manuscript."""
    people = found["people"]
    lines = [
        f"# {found['title']} ({found['cohort']}, recipe {found['recipe_version']})",
        "",
        f"{people['unique']} people in {people['records']} records of "
        f"{sum(d['patients_included'] > 0 for d in found['datasets'])} datasets. "
        f"{people['in_several_datasets']} are in more than one dataset and count once.",
        *_md_contradicting(people["with_contradicting_records"]),
        "",
        "## Datasets",
        "",
        *_md_table(
            ["Dataset", "Status", "Access", "Considered", "Included", "Not met"],
            [
                [
                    d["dataset_id"],
                    d["status"],
                    d["access"],
                    d["patients_considered"],
                    d["patients_included"],
                    "; ".join(f"{reason} ({count})" for reason, count in d["not_met"].items()),
                ]
                for d in found["datasets"]
            ],
        ),
        "",
        *_md_compared(found["datasets"]),
        "## Imaging",
        "",
        f"- Exams, as each dataset counts its own: {found['imaging']['exams']}, and "
        f"{found['imaging']['people_whose_exams_are_not_named']} people whose dataset names none",
        *_md_counts("People by modality", found["imaging"]["people_by_modality"]),
        *_md_counts("People by contrast phase", found["imaging"]["people_by_contrast_phase"]),
        f"- Exams on several days: {found['imaging']['people_with_exams_on_several_days']} people",
        "",
        *_md_timing(found["timing"]),
        *_md_counts("People by disease", found["people_by_disease"]),
        "",
        "## Known for how many people",
        "",
        *_md_table(
            ["Variable", "People", "%"],
            [[name, c["people"], c["percent"]] for name, c in found["clinical"].items()],
        ),
        "",
        "## Outcomes",
        "",
        *_md_outcomes(found["outcomes"]),
        "",
        "## Annotations and pairing",
        "",
        *[
            f"- {a['kind']}, {a['made']}: {a['people']} people, {a['objects']} objects"
            for a in found["annotations"]
        ],
        *[
            f"- {name.replace('_', ' ')}: {c['people']} people ({c['percent']}%)"
            for name, c in found["pairing"].items()
        ],
        "",
        f"## Download: {found['download']['total_GB']} GB, "
        f"{found['download']['not_here_GB']} GB of it not here",
        "",
        *_md_table(
            ["Dataset", "Group", "Objects", "GB", "Here"],
            [
                [g["dataset_id"], g["group"], g["objects"], g["GB"], g["here"]]
                for g in found["download"]["groups"]
            ],
        ),
        "",
        "## Cautions",
        "",
        *[f"- {caution}" for caution in found["cautions"]],
    ]
    return "\n".join(lines) + "\n"


def _md_compared(datasets: list[dict[str, Any]]) -> list[str]:
    """Whether tables and images name the same people, for each dataset that was compared."""
    seen = [d for d in datasets if d["tables_and_images"]]
    if not seen:
        return []
    lines = [f"- {d['dataset_id']}: {d['tables_and_images']}" for d in seen]
    return ["Do clinical tables and images name the same people?", "", *lines, ""]


def _md_contradicting(counts: dict[str, int]) -> list[str]:
    if not counts:
        return []
    said = ", ".join(f"{what} of {count}" for what, count in counts.items())
    return ["", f"Their datasets contradict each other on the {said}: the first dataset speaks."]


def _md_timing(timing: list[dict[str, Any]]) -> list[str]:
    """Patients with an exam before and after each event, by dataset."""
    if not timing:
        return []
    sides = [(side, event) for event in EVENTS for side in (BEFORE, AFTER)]
    head = ["Dataset", *(f"{side.capitalize()} {event}" for side, event in sides)]
    rows = [
        [row["dataset_id"], *(row[f"{side}_{event}"] for side, event in sides)] for row in timing
    ]
    said = "Patients with an exam that is known to be before or after:"
    return [said, "", *_md_table(head, rows), ""]


def _md_outcomes(outcomes: list[dict[str, Any]]) -> list[str]:
    """Each endpoint and starting point by dataset, and the people of all when it has several."""

    def days(group: dict[str, Any], name: str) -> str:
        median = group[f"{name}_days"]
        return str(group[f"{name}_state"] if median is None else median)

    rows: list[list[Any]] = []
    for row in outcomes:
        what, parts = [row["endpoint"], row["time_origin"]], row["by_dataset"]
        medians = [[days(part, "median"), days(part, "follow_up")] for part in parts]
        rows += [
            [*what, part["dataset_id"], part["people"], part["events"], *median, ""]
            for part, median in zip(parts, medians, strict=True)
        ]
        if len(parts) > 1:
            whole = f"all {len(parts)}, each person once"
            rows.append([*what, whole, row["people"], row["events"], "", "", ""])
        rows[-1][-1] = row["records_incomplete"]
    head = ["Endpoint", "Time starts at", "Dataset", "People", "Events", "Median days to the event"]
    table = _md_table([*head, "Median days followed", "Records without event or time"], rows)
    return [*table, "", "Medians are Kaplan-Meier estimates."] if rows else table


def _md_table(head: list[str], rows: list[list[Any]]) -> list[str]:
    if not rows:
        return ["None."]
    lines = [head, ["---"] * len(head), *rows]
    return [
        "| " + " | ".join(str(cell).replace("|", "/") for cell in line) + " |" for line in lines
    ]


def _md_counts(title: str, counts: dict[str, int]) -> list[str]:
    said = ", ".join(f"{label} {count}" for label, count in counts.items())
    return [f"- {title}: {said or 'none named'}"]
