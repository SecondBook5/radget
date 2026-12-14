"""Terms that the user must confirm before data under them is fetched or imported."""

from __future__ import annotations

from radget import provenance
from radget.cohort.dataset_manifests import source_module
from radget.errors import LicenceNotAccepted
from radget.registry import Dataset


def confirm(subject: str, terms: str, accepted: bool) -> tuple[str, dict[str, str]] | None:
    """The user's confirmation of some terms: (subject, record), or None when there are no terms.

    subject says what the terms cover.

    Raises:
        LicenceNotAccepted: there are terms, and they were not accepted.
    """
    if not terms:
        return None
    if not accepted:
        raise LicenceNotAccepted(subject, terms)
    return subject, _record(terms, provenance.utc_now())


def confirm_all(
    dataset_id: str, pending: list[tuple[str, str]], accepted: bool
) -> list[tuple[str, dict[str, str]]]:
    """Like confirm, for several sets of terms at once. Empty terms are left out.

    Args:
        dataset_id: the dataset the terms belong to.
        pending: (subject, terms) pairs.
        accepted: whether the user accepts them.

    Returns:
        A (subject, record) pair for each set of terms.

    Raises:
        LicenceNotAccepted: the terms are not accepted. The error names every subject with its
            terms, so that one confirmation never covers terms the user was not shown.
    """
    asked = [(subject, terms) for subject, terms in pending if terms]
    if asked and not accepted:
        if len(asked) == 1:
            subject, terms = asked[0]
            raise LicenceNotAccepted(subject, terms)
        every = "; ".join(f"{subject}: {terms}" for subject, terms in asked)
        raise LicenceNotAccepted(f"{dataset_id} ({len(asked)} of its parts)", every)
    now = provenance.utc_now()
    return [(subject, _record(terms, now)) for subject, terms in asked]


def _record(terms: str, confirmed_utc: str) -> dict[str, str]:
    return {"terms": terms, "confirmed_utc": confirmed_utc}


def companion_terms(ds: Dataset, sources: set[str] | None = None) -> list[tuple[str, str]]:
    """(subject, terms) of each fetched companion, or of those of the given sources."""
    return [
        (f"{ds.dataset_id} {companion.source}:{companion.accession}", companion.confirm)
        for companion in ds.companions
        if source_module(companion.source).FETCHED
        and (sources is None or companion.source in sources)
    ]
