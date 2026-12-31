"""Choose datasets by what their publishers document: disease, endpoint, annotation, size, access.

These filters read the facts of the registry entries. They say what a dataset is documented to
hold, not what each patient has: `radget cohort report` counts that from the files.
"""

from __future__ import annotations

import functools
import re
import tomllib
from collections.abc import Iterable
from dataclasses import asdict, dataclass
from importlib import resources
from typing import Any

from radget.discovery import diseases
from radget.errors import ConfigError, RadgetError
from radget.registry import ANNOTATION_KINDS, Dataset, Facts

ACCESS = ("open", "terms", "request")
# Other names of the endpoints that entries use
ENDPOINT_NAMES = {
    "OS": ("overall survival", "survival", "death"),
    "DFS": ("disease-free survival", "disease free survival", "recurrence"),
    "TTP": ("time to progression", "progression"),
}
MOLECULAR = ("geo", "gdc", "pdc")
# Files on a TCIA page beside its clinical tables: archives of annotations, reports about them, keys
NO_TABLE = re.compile(r"\.(zip|pdf)$|^metadata_report|readme", re.IGNORECASE)
# Other names of a published phase. The kidney's corticomedullary phase is its arterial one, and the
# venous phase of an abdominal CT is the portal venous one
SAME_PHASE = {
    "corticomedullary": ("arterial",),
    "nephrogenic": ("nephrographic",),
    "noncontrast": ("precontrast", "unenhanced"),
    "precontrast": ("noncontrast", "unenhanced"),
    "venous": ("portal venous",),
}
# Annotations by the DICOM modality of a group, for entries that do not describe them further
KIND_OF_MODALITY = {"SEG": "mask", "RTSTRUCT": "contour", "RTDOSE": "dose"}
NO_FACTS = Facts(checked="")


@dataclass(frozen=True)
class Needs:
    """What a dataset must have. A filter that is None or False passes every dataset."""

    disease: str | None = None
    endpoint: str | None = None
    annotation: str | None = None  # a kind (mask, box ...) or a word of the structure
    phase: str | None = None
    min_patients: int | None = None
    access: str | None = None
    clinical: bool = False
    molecular: bool = False
    pathology: bool = False
    longitudinal: bool = False

    def __bool__(self) -> bool:
        return self != Needs()


def facts_of(ds: Dataset) -> Facts:
    """The facts of a dataset, empty for one that has none."""
    return ds.facts or NO_FACTS


def patients(ds: Dataset) -> int | None:
    """How many patients the dataset has, or None when only exams are documented."""
    return facts_of(ds).count("patients")


def endpoint_matches(name: str, wanted: str) -> bool:
    """Whether an endpoint of an entry is the one a user named."""
    plain = wanted.strip().lower()
    return plain == name.lower() or plain in ENDPOINT_NAMES.get(name, ()) or plain in name.lower()


@functools.cache
def kinds_of_result() -> dict[str, tuple[str, ...]]:
    """The kinds of annotation in each analysis result (data/analysis_results.toml).

    Raises:
        ConfigError: the file names a kind that radget does not have.
    """
    text = resources.files("radget.data").joinpath("analysis_results.toml").read_text("utf-8")
    found = {result: tuple(kinds) for result, kinds in tomllib.loads(text).items()}
    unknown = {kind for kinds in found.values() for kind in kinds} - set(ANNOTATION_KINDS)
    if unknown:
        raise ConfigError(f"analysis_results.toml: unknown kinds {sorted(unknown)}")
    return found


def documented(ds: Dataset) -> dict[str, Any] | None:
    """What the publisher documents of a dataset, for its card. None for an entry without facts."""
    facts = ds.facts
    if facts is None:
        return None
    outcomes = [asdict(endpoint) for endpoint in facts.endpoints]
    return {
        "checked": facts.checked,
        "diseases": diseases.names(facts.diseases),
        "every_patient_has": diseases.names(facts.everyone_has),
        "counts": dict(facts.counts),
        "phases": list(facts.phases),
        "annotations": [{**asdict(one), "of": list(one.of)} for one in facts.annotations],
        "clinical_columns": {category: list(names) for category, names in facts.variables},
        "outcomes": [{"endpoint": one.pop("name"), **one} for one in outcomes],
        "overlaps": [asdict(relation) for relation in facts.related],
        "cautions": list(facts.cautions),
    }


def annotation_kinds(ds: Dataset) -> list[str]:
    """The kinds of annotation: those described, and those its DICOM objects show."""
    found = {annotation.kind for annotation in facts_of(ds).annotations}
    modalities = {*ds.modalities, *(m for group in ds.groups for m in group.modalities)}
    found |= {KIND_OF_MODALITY[m] for m in modalities if m in KIND_OF_MODALITY}
    results = (result for group in ds.groups for result in group.analysis_results)
    found |= {kind for result in results for kind in kinds_of_result().get(result, ())}
    return [kind for kind in ANNOTATION_KINDS if kind in found]


def clinical_files(ds: Dataset) -> list[str]:
    """The names or patterns of the clinical tables, and the sources that choose their own.

    It follows the rule of a download (cohort/clinical.py): the names an entry gives, else TCGA's
    clinical supplement and the clinical files of a TCIA page. The registry does not hold how TCIA
    labels a file, so archives and annotation reports beside a table are left out by their names.
    """
    found = list(ds.clinical or ())
    if ds.extras and "clinical" in ds.extras:
        found.append(ds.extras["clinical"])
    for companion in ds.companions:
        if companion.clinical is not None:
            found += companion.clinical
        elif companion.source == "tcia_files":
            names = [file.name for file in companion.files]
            tables = [name for name in names if not NO_TABLE.search(name)]
            found += tables or [n for n in names if n.endswith(".zip")]
        elif companion.source == "gdc" and "Clinical Supplement" in companion.data_types:
            found.append("gdc: clinical supplement")
    return found


def has_molecular(ds: Dataset) -> bool:
    """Whether a companion of the dataset holds molecular data."""
    return any(companion.source in MOLECULAR for companion in ds.companions)


def has_pathology(ds: Dataset) -> bool:
    """Whether the dataset has slides."""
    return "SM" in ds.modalities


def is_longitudinal(ds: Dataset) -> bool:
    """Whether its publisher documents repeated imaging or follow-up of the same patients."""
    return "longitudinal" in dict(facts_of(ds).variables)


def _has_annotation(ds: Dataset, wanted: str) -> bool:
    plain = wanted.strip().lower().replace("tumour", "tumor")
    structures = " ".join(
        structure for annotation in facts_of(ds).annotations for structure in annotation.of
    )
    return plain in annotation_kinds(ds) or plain in structures.lower().replace("tumour", "tumor")


def _is_phase(published: str, wanted: str) -> bool:
    """Whether a published phase has the word asked for, or is another name of that phase."""
    said, asked = _phase_name(published), _phase_name(wanted)
    names = (said, *SAME_PHASE.get(said, ()))
    return any(re.search(rf"\b{re.escape(asked)}", name) for name in names)


def _phase_name(text: str) -> str:
    """A phase as the registry writes it: non-contrast and non_contrast are noncontrast."""
    plain = re.sub(r"[\s_-]+", " ", text.strip().lower())
    return re.sub(r"\b(non|pre|post) contrast", r"\1contrast", plain)


def check(needs: Needs) -> None:
    """Refuse a filter no dataset could be judged by.

    Raises:
        RadgetError: the access is none of ACCESS, or the disease is not in the vocabulary.
    """
    if needs.access is not None and needs.access not in ACCESS:
        raise RadgetError(f"access must be one of {ACCESS}, not {needs.access!r}")
    if needs.disease is not None:
        diseases.resolve(needs.disease)


def undocumented(needs: Needs, datasets: Iterable[Dataset]) -> list[str]:
    """What the filters name and no dataset documents, each with the names that are documented."""
    facts = [facts_of(ds) for ds in datasets]
    endpoints = {endpoint.name for one in facts for endpoint in one.endpoints}
    phases = {phase for one in facts for phase in one.phases}
    said = []
    if needs.endpoint and not any(endpoint_matches(name, needs.endpoint) for name in endpoints):
        said.append(f"the endpoint {needs.endpoint!r}: it is one of {', '.join(sorted(endpoints))}")
    if needs.phase and not any(_is_phase(phase, needs.phase) for phase in phases):
        said.append(f"the phase {needs.phase!r}: it is one of {', '.join(sorted(phases))}")
    return said


def matches(ds: Dataset, needs: Needs) -> bool:
    """Whether a dataset is documented to have everything asked for."""
    facts = facts_of(ds)
    size = patients(ds) or 0
    tests = (
        needs.disease is None or not diseases.meant(needs.disease).isdisjoint(facts.diseases),
        needs.endpoint is None
        or any(endpoint_matches(e.name, needs.endpoint) for e in facts.endpoints),
        needs.annotation is None or _has_annotation(ds, needs.annotation),
        needs.phase is None or any(_is_phase(phase, needs.phase) for phase in facts.phases),
        needs.min_patients is None or size >= needs.min_patients,
        needs.access is None or ds.access == needs.access,
        not needs.clinical or bool(clinical_files(ds)),
        not needs.molecular or has_molecular(ds),
        not needs.pathology or has_pathology(ds),
        not needs.longitudinal or is_longitudinal(ds),
    )
    return all(tests)


def described(ds: Dataset) -> dict[str, object]:
    """The columns a search by facts adds to a row."""
    facts = facts_of(ds)
    return {
        "diseases": diseases.names(facts.diseases),
        "patients": patients(ds),
        "counts": dict(facts.counts),
        "endpoints": [endpoint.name for endpoint in facts.endpoints],
        "annotations": annotation_kinds(ds),
        "access": ds.access,
    }
