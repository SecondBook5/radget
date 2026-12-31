"""Write the pages that list what radget's data files hold: datasets.md, coverage.md, harmonization.md.

    python docs/tables.py

They are computed from datasets.toml, harmonization.toml and the recipes in src/radget/data/, so
an entry is described once. tests/test_docs.py checks that the pages are what this script writes.
"""

from collections.abc import Iterable
from pathlib import Path

from radget import registry
from radget.assembly import recipes, schema, vocabulary
from radget.discovery import capabilities, diseases, facts_filter
from radget.registry import Dataset

DOCS = Path(__file__).resolve().parent
SOURCE = "<!-- Written by docs/tables.py from the registry. Change the registry, not this page. -->"


def _table(header: tuple[str, ...], rows: Iterable[tuple[object, ...]]) -> str:
    lines = [header, tuple("---" for _ in header), *rows]
    return "\n".join("| " + " | ".join(str(cell) for cell in line) + " |" for line in lines)


def _joined(values: Iterable[object]) -> str:
    return ", ".join(str(value) for value in dict.fromkeys(values)) or "none"


def _asks(ds: Dataset) -> str:
    """Which terms of a dataset ask for a confirmation."""
    companions = [f"its {c.source} companion" for c in ds.companions if c.confirm]
    return ", and ".join((["yes"] if ds.confirm else []) + companions) or "no"


def datasets_page(datasets: list[Dataset]) -> str:
    """docs/datasets.md: every id with its source and licence."""
    rows = [
        (
            f"`{ds.dataset_id}`",
            ds.title,
            ds.source if ds.accession == ds.dataset_id else f"{ds.source} {ds.accession}",
            ds.licence,
            _asks(ds),
        )
        for ds in datasets
    ]
    asked = _joined(f"`{ds.dataset_id}`" for ds in datasets if ds.access == "request")
    return f"""# Registered datasets

{SOURCE}

The {len(datasets)} datasets that `radget manifest`, `download`, `verify` and `cite` take by id, from the registry (`src/radget/data/datasets.toml`), in its order. A dataset under non-commercial or unstated terms asks for a confirmation before it is downloaded (`--accept-licence`). `radget info <id>` shows a dataset's groups, companions and citation, the [coverage page](coverage.md) what each is documented to hold, and the [TCGA and CPTAC guide](tcga_cptac.md) what those 46 cohorts hold.

radget does not download {asked}: their owners give the files out on request, and [`radget import`](import.md) files, checks and records them ([how](authorized.md)).

{_table(("Id", "Title", "Source", "Licence", "Asks for a confirmation"), rows)}
"""


def _size(ds: Dataset) -> str:
    """The patients, or else the first count that is documented."""
    counts = dict(facts_filter.facts_of(ds).counts)
    if "patients" in counts:
        return f"{counts['patients']:,}"
    unit, count = next(iter(counts.items()), ("", None))
    return "not stated" if count is None else f"{count:,} {unit.replace('_', ' ')}"


def _diseases(ds: Dataset) -> str:
    """What the dataset is about, with a star when its source does not say that everyone has it."""
    facts = facts_filter.facts_of(ds)
    named = _joined(diseases.names(facts.diseases))
    everyone = set(facts.everyone_has) >= set(facts.diseases)
    return named if everyone or not facts.diseases else f"{named} \\*"


def coverage_page(datasets: list[Dataset]) -> str:
    """docs/coverage.md: what each dataset is documented to hold, and how its people overlap."""
    facts = {ds.dataset_id: facts_filter.facts_of(ds) for ds in datasets}
    rows = []
    for ds in datasets:
        row = capabilities.of(ds)
        extra = [word for word in ("molecular", "pathology") if row[word]]
        rows.append(
            (
                f"`{ds.dataset_id}`",
                _diseases(ds),
                _size(ds),
                _joined(ds.modalities),
                _joined(facts_filter.annotation_kinds(ds)),
                "yes" if row["clinical_files"] else "no",
                _joined(row["endpoints"]),
                _joined(extra),
                row["checked"] or "",
            )
        )
    overlaps = [
        (f"`{name}`", f"`{r.dataset}`", r.kind, r.status, r.note)
        for name, held in facts.items()
        for r in held.related
    ]
    cautions = [
        f"- `{name}`: {' '.join(held.cautions)}" for name, held in facts.items() if held.cautions
    ]
    header = (
        "Id",
        "Diseases",
        "Patients",
        "Modalities",
        "Annotations",
        "Clinical tables",
        "Outcomes",
        "Also",
        "Tried",
    )
    return f"""# What each dataset holds

{SOURCE}

What the publisher of each registered dataset documents: this is what [`radget search`](search.md) filters by, and [`radget capabilities`](capabilities.md) gives it in full, as a table for programs. A dataset that documents exams and not patients shows the exams. "Tried" is the day a maintainer last built the manifest from the live service and downloaded the smallest file of its groups ([`radget check`](check.md)); an empty cell means nobody has recorded one, not that it fails.

A star (\\*) marks a dataset whose source does not say that every patient has the disease: it holds healthy controls, benign tumours, screening participants or people examined on suspicion, or it does not say. `radget cohort --disease` then asks each patient's own record.

An outcome names the moment its time is counted from. Two outcomes counted from different moments are different variables, even when both are called OS.

{_table(header, rows)}

## Datasets that share people

Never train on one and validate on the other. "Verified" means that radget's maintainers compared the ids or the values, "documented" that a source says so, and "suspected" that it is likely with nothing to show it.

{_table(("Dataset", "Shares with", "What", "How it is known", "Note"), overlaps)}

## Before you analyse them

{chr(10).join(cautions)}
"""


MEANS = {
    "datasets": "Each dataset of the recipe: whether it could be read, its release, access and licence",
    "patients": "The included patients, with a column for each patient variable",
    "cohort_memberships": "Every patient that was considered, and what each one lacked",
    "studies": "Radiology exams",
    "series": "Series, or image files for a dataset without DICOM",
    "files": "Objects to download: a series of an exam, a mask, a slide or a table",
    "diagnoses": "A column for each variable of the disease. Several diseases are separated by ;",
    "diseases": "Each disease of a patient, and whether their own record or the source of the dataset says so",
    "treatments": "Treatments, with their start when the source gives it",
    "outcomes": "Endpoints with their event, time in days, and the moment that time starts at",
    "annotations": "Masks and contours, how they were made, and the series they were drawn on",
    "biospecimens": "Samples of the molecular data",
    "molecular_profiles": "Which molecular repositories have the patient",
    "pathology": "Whole-slide images",
    "provenance": "Where each harmonized value comes from, or why it is missing",
    "identity_mappings": "How a person was matched between datasets",
    "dataset_overlaps": "Documented overlaps between the datasets, resolved or not",
}


def _chosen(recipe: recipes.Recipe) -> str:
    """The datasets of a recipe, or how it finds them."""
    if recipe.datasets:
        return _joined(f"`{name}`" for name in recipe.datasets)
    return "every registered dataset with " + _joined(
        f"{key} {value}" if not isinstance(value, bool) else key for key, value in recipe.select
    )


def _wanted(recipe: recipes.Recipe) -> str:
    """What a recipe asks of each patient."""
    found = recipe.as_dict()
    parts = []
    for part, word in (("include", ""), ("exclude", "not ")):
        for key, value in (found.get(part) or {}).items():
            label = key.replace("_", " ")
            if isinstance(value, dict):
                parts += [f"{word}{name} = {' or '.join(of)}" for name, of in value.items()]
            elif isinstance(value, list | tuple):
                parts.append(f"{word}{label}: {' or '.join(value)}")
            else:
                parts.append(f"{word}{label}" + ("" if value is True else f": {value}"))
    return "; ".join(parts) or "nothing"


def _with_outcome(table: vocabulary.TableMap, outcome: vocabulary.Outcome) -> str:
    """The datasets of a mapped table that are documented to hold this outcome."""
    return _joined(
        f"`{ds.dataset_id}`"
        for ds in registry.load().values()
        if table.covers(ds.dataset_id)
        and any(
            (known.name, known.origin) == (outcome.endpoint, outcome.origin)
            for known in facts_filter.facts_of(ds).endpoints
        )
    )


def _exam_times(rules: vocabulary.Harmonization) -> list[tuple[str, str, str, str]]:
    """Where it is known when exams were made: the datasets, the event, what is known, who says so."""
    rows = [
        (_joined(f"`{name}`" for name, _ in rule.collections), rule.event, "days", rule.source)
        for rule in rules.exam_days
    ]
    rows += [(f"`{rule.dataset}`", rule.event, "days", rule.source) for rule in rules.exam_rounds]
    for rule in rules.exam_order:
        known = "all before" if rule.exams == "every" else "the first before, the last after"
        near = f", at most {rule.at_most_days} days" if rule.at_most_days else ""
        kept_out = f"; not {len(rule.except_sha256)} patient" if rule.except_sha256 else ""
        names = _joined(f"`{name}`" for name in rule.datasets)
        rows.append((names, rule.event, f"{known}{near}{kept_out}", rule.source))
    return rows


def harmonization_page() -> str:
    """docs/harmonization.md: the recipes, variables and tables of a cohort."""
    rules = vocabulary.load()
    recipe_rows = [
        (f"`{r.name}`", r.version, r.description, _chosen(r), _wanted(r)) for r in recipes.bundled()
    ]
    variables = [
        (
            f"`{c.name}`",
            c.table,
            ", ".join(c.values) if c.values else (c.unit or "text"),
            c.definition,
        )
        for c in rules.concepts.values()
    ]
    endpoints = [
        (o.endpoint, o.origin, _with_outcome(table, o), o.definition)
        for table in rules.maps
        for o in table.outcomes
    ]
    columns = [
        (f"`{name}`", MEANS[name], ", ".join(f"`{column}`" for column in held))
        for name, held in schema.tables().items()
    ]
    return f"""# Recipes, variables and tables of a cohort

<!-- Written by docs/tables.py from harmonization.toml and the recipes. Change those, not this page. -->

What [`radget cohort`](cohort.md) works with. Harmonization version {rules.version}: every cohort records the version it was made with.

## Recipes

{_table(("Recipe", "Version", "What it is", "Datasets, in order", "What each patient must have"), recipe_rows)}

`radget cohort show <recipe>` prints one with its notes. Your own recipe is the same file with other datasets or criteria.

## Variables

A variable has one meaning in every dataset. When a source defines it differently, the definition in the `provenance` table says how.

{_table(("Variable", "Table", "Values or unit", "Meaning"), variables)}

## Outcomes

Times are in days. An outcome that starts at another moment is another outcome.

{_table(("Endpoint", "Time starts at", "Datasets", "Definition"), endpoints)}

## When exams were made

For `--exam-before` and `--exam-after`. Treatment is the one that the dataset is about. A dataset that is not here publishes nothing that places its exams, or nothing that is clear: `hcc_tace_seg` is not counted from the diagnosis, as its workbook and TCIA give the same days with opposite meanings.

{_table(("Datasets", "Event", "What is known", "Who says so"), _exam_times(rules))}

## Tables

`dataset_id` and `patient_id` name a record as its dataset does, and `person_id` is the same for every record of one person.

{_table(("Table", "What a row is", "Columns"), columns)}
"""


def pages() -> dict[str, str]:
    """The text of each page this script writes, by file name."""
    datasets = list(registry.load().values())
    return {
        "datasets.md": datasets_page(datasets),
        "coverage.md": coverage_page(datasets),
        "harmonization.md": harmonization_page(),
    }


if __name__ == "__main__":
    for name, text in pages().items():
        (DOCS / name).write_text(text, encoding="utf-8")
        print(f"wrote docs/{name}")
