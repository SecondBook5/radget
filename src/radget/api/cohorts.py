"""The Python API for making cohorts: patients of some datasets, chosen by their own records.

Each function is radget cohort <action>. A cohort is a folder under <root>/cohorts/ with tables of
its patients and manifests of their images. Creating one downloads clinical tables, never images.
What is done with a cohort that is made (report, download and so on) is in api.cohort_contents.
"""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from typing import Any

from radget import registry
from radget.api.adhoc import split_items
from radget.assembly import create, recipes, store
from radget.assembly.recipes import Recipe
from radget.cohort import pipeline
from radget.errors import RadgetError
from radget.output import PathLike, configure, emit, log, save_result, table

__all__ = ["cohort_create", "cohort_list", "cohort_show"]

Words = str | list[str] | None  # comma-separated, or a list


def words(given: Words) -> tuple[str, ...]:
    """The parts of a list, or of a text with commas, each once."""
    return tuple(dict.fromkeys(split_items(given)))


def cohorts_root(root: PathLike, config: PathLike) -> Path:
    """The root asked for, else the registry's."""
    return Path(root).expanduser() if root else registry.settings(config)[0]


# ----------------------------------------------------------------------
# Recipes and cohorts
# ----------------------------------------------------------------------


def cohort_list(
    root: PathLike = None,
    config: PathLike = None,
    json: bool = False,
    out: PathLike = None,
    verbose: bool = True,
) -> Any:
    """List the recipes radget ships and the cohorts created under the root.

    root, config, json, out and verbose are described in radget.api.

    Returns:
        A table: name, title, recipe version, whether it was created here, and its people.
    """
    configure(verbose)
    where = cohorts_root(root, config)
    rows = {
        recipe.name: _listed(recipe.name, recipe.title, recipe.version)
        for recipe in recipes.bundled()
    }
    for name in store.names(where):
        try:
            lock = store.read_lock(store.existing(where, name) / store.LOCK)
        except RadgetError as e:
            log(f"{name} is left out: {e}")
            continue
        row = _listed(name, lock["recipe"]["title"], lock["recipe"]["version"])
        rows[name] = {**row, "created": True, "people": lock["people"]["unique"]}
    return table([rows[name] for name in sorted(rows)], json, out)


def _listed(name: str, title: str, version: str) -> dict[str, Any]:
    return {
        "cohort": name,
        "title": title,
        "recipe_version": version,
        "created": False,
        "people": None,
    }


def cohort_show(
    name: str,
    root: PathLike = None,
    config: PathLike = None,
    out: PathLike = None,
    verbose: bool = True,
) -> str:
    """Show the recipe of a cohort created here, or of one radget ships, as a TOML file.

    Save it, change it, and give it to cohort_create as recipe. root, config, out and verbose are
    described in radget.api.

    Args:
        name: the cohort or recipe, or the path of a recipe file.

    Returns:
        The recipe as TOML.

    Raises:
        RadgetError: there is no such cohort or recipe.
    """
    configure(verbose)
    where = cohorts_root(root, config)
    if name in store.names(where):
        text = (store.existing(where, name) / store.RECIPE).read_text(encoding="utf-8")
    else:
        text = recipes.to_toml(_found(name))
    if out:
        emit(text, out)
    return text


def _found(name: str | Path) -> Recipe:
    """The recipe of this name or file.

    Raises:
        RadgetError: there is none.
    """
    recipe = recipes.find(name)
    if recipe is None:
        shipped = ", ".join(recipe.name for recipe in recipes.bundled())
        raise RadgetError(f"no cohort or recipe {name}; radget ships {shipped}")
    return recipe


# ----------------------------------------------------------------------
# Create
# ----------------------------------------------------------------------


def cohort_create(
    name: str,
    recipe: PathLike = None,
    datasets: Words = None,
    disease: str | None = None,
    modality: Words = None,
    require_outcome: Words = None,
    require_known: Words = None,
    where: Words = None,
    exclude: Words = None,
    treatment: Words = None,
    segmentation: str | None = None,
    molecular: bool = False,
    pathology: bool = False,
    min_timepoints: int | None = None,
    min_phases: int | None = None,
    exam_before: str | None = None,
    exam_after: str | None = None,
    within_days: int | None = None,
    lock: PathLike = None,
    accept_licence: bool = False,
    offline: bool = False,
    force: bool = False,
    root: PathLike = None,
    config: PathLike = None,
    out: PathLike = None,
    verbose: bool = True,
) -> dict[str, Any]:
    """Create a cohort: choose patients by their own records, and write their tables.

    The recipe is the one given, else the one radget ships under the cohort's name, else a new one
    from datasets or disease. The other arguments replace its criteria. Clinical tables are
    downloaded if they are not here yet. Images are not.

    root, config, out and verbose are described in radget.api.

    Args:
        name: the cohort: a-z, 0-9 and -.
        recipe: the name of a recipe that radget ships, or the path of a recipe file (.toml).
        datasets: registered dataset ids. The first that has a person speaks for them.
        disease: patients whose own record shows this disease or a narrower one. When neither
            datasets nor the recipe names any, of every registered dataset documented to hold it.
        modality: patients with an exam of at least one of these, such as CT,MR.
        require_outcome: patients with a known event and time for each of these, such as OS.
        require_known: patients with a value for each of these variables.
        where: patients whose variable has one of some values: "sex=female" or
            "tumor_grade=G3|G4". A list can hold several.
        exclude: leave out patients whose variable has one of some values.
        treatment: patients with at least one of these treatment types.
        segmentation: patients with a segmentation: any, or expert (not by software alone).
        molecular: patients with open molecular data.
        pathology: patients with a slide.
        min_timepoints: patients with exams on at least this many days.
        min_phases: patients with at least this many named contrast phases.
        exam_before: patients with an exam before their diagnosis or treatment, as a source
            published it. The cohort then takes only such exams. An exam of the same day counts as
            neither before nor after.
        exam_after: the same, after it. With exam_before too, a patient needs both, and the cohort
            takes both.
        within_days: how many days from the event such an exam is at most.
        lock: rebuild the cohort of this lockfile, and say what differs from it.
        accept_licence: confirm the terms of the clinical tables to download.
        offline: use only what is here already.
        force: replace a cohort of this name. Downloaded images stay.

    Returns:
        The folder, the number of people, and for each dataset how many patients were considered
        and included, and what went wrong. incomplete names the datasets that could not be read
        whole. With lock, differs says what is not as in the lockfile.

    Raises:
        RadgetError: the recipe is not valid, the cohort exists, or no dataset could be read.
    """
    configure(verbose)
    pipeline.at_least(
        1, min_timepoints=min_timepoints, min_phases=min_phases, within_days=within_days
    )
    shared = store.read_lock(Path(lock).expanduser()) if lock else None
    if shared and recipe:
        raise RadgetError("give a lockfile or a recipe, not both: a lockfile holds its recipe")
    chosen = words(datasets)
    if shared:
        base = recipes.parse(shared["recipe"], str(lock))
    else:
        base = _base(name, recipe, new=bool(chosen or disease))
    made = recipes.changed(
        replace(base, name=name),
        include={
            "diseases": (disease,) if disease else (),
            "modalities": words(modality),
            "outcomes": words(require_outcome),
            "known": words(require_known),
            "values": _values(where),
            "treatments": words(treatment),
            "segmentation": segmentation,
            "molecular": molecular,
            "pathology": pathology,
            "min_timepoints": min_timepoints,
            "min_phases": min_phases,
            "exam_before": exam_before,
            "exam_after": exam_after,
            "within_days": within_days,
        },
        exclude=_values(exclude),
        datasets=chosen,
        select={**dict(base.select), "disease": disease} if disease and not base.datasets else None,
    )
    recipes.check(made, name)
    registered = registry.load(config)
    if shared and not chosen and not disease:  # its datasets, not those that fit [select] today
        used = recipes.listed((entry["dataset_id"] for entry in shared["datasets"]), registered)
    else:
        used = recipes.datasets_of(made, registered)
    folder, written = create.create(
        made,
        used,
        cohorts_root(root, config),
        accept_licence=accept_licence,
        offline=offline,
        force=force,
        log=log,
    )
    result = {
        "cohort": name,
        "folder": str(folder),
        "people": written["people"]["unique"],
        "datasets": [
            {
                key: entry[key]
                for key in (
                    "dataset_id",
                    "status",
                    "patients_considered",
                    "patients_included",
                    "problems",
                )
            }
            for entry in written["datasets"]
        ],
        "incomplete": [
            entry["dataset_id"]
            for entry in written["datasets"]
            if entry["status"] in ("failed", "partly read")
        ],
    }
    if shared:
        result["differs"] = create.differences(shared, written)
    return save_result(result, out)


def _base(name: str, recipe: PathLike, new: bool) -> Recipe:
    """The recipe to start from: the one asked for, the shipped one of the name, or a new one.

    Args:
        name: the cohort's name.
        recipe: the recipe asked for, if any.
        new: a name that is no recipe's starts a new one, as its datasets are given.

    Raises:
        RadgetError: there is no such recipe, and nothing says which datasets to use.
    """
    if recipe:
        return _found(recipe)
    shipped = recipes.find(name)
    if shipped is None and not new:
        known = ", ".join(found.name for found in recipes.bundled())
        raise RadgetError(
            f"{name} is not one of radget's recipes ({known}): say where its patients come from "
            "with --datasets, --disease, --recipe or --lock"
        )
    return shipped or Recipe(name=name, version="1", title=name)


def _values(given: Words) -> tuple[tuple[str, tuple[str, ...]], ...]:
    """Conditions such as "tumor_grade=G3|G4", as a recipe holds them.

    Two conditions on one variable are taken together: either value will do.

    Raises:
        RadgetError: one has no = or no value.
    """
    conditions = [given] if isinstance(given, str) else given or []
    found: dict[str, tuple[str, ...]] = {}
    for condition in conditions:
        concept, _, values = condition.partition("=")
        allowed = tuple(value.strip() for value in values.split("|") if value.strip())
        if not allowed:
            raise RadgetError(f"write a condition as variable=value or variable=a|b: {condition!r}")
        before = found.get(concept.strip(), ())
        found[concept.strip()] = tuple(dict.fromkeys((*before, *allowed)))
    return tuple(found.items())
