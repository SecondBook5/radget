"""radget find's search (radget.find) over the made-up IDC tables of tests/fake_index.py and its term fixtures."""

import pytest

from radget import registry
from radget.discovery import words
from radget.discovery.annotation_search import (
    CONTRAST_NOTE,
    METHOD_NOTE,
    PAIRS_NOTE,
    RTSTRUCT_NOTE,
    collections,
    notes,
    search,
)
from radget.discovery.words import Clause, Query
from radget.errors import RadgetError
from tests import fake_index, registry_helpers
from tests.fake_index import NO_SOURCE, FakeClient, FakeIndex, contoured

pytestmark = [
    pytest.mark.skipif(
        fake_index.duckdb is None, reason="duckdb (an idc-index dependency) is missing"
    ),
    pytest.mark.usefixtures("idc_terms"),
]

THYMUS = Clause(frozenset({("rtstruct", "Thymus")}), None, "structure thymus")
HEART = Clause(frozenset({("rtstruct", "Heart")}), None, "structure heart")
LIVER = Clause(frozenset({("seg_type", "Liver")}), None, "structure liver")
LIVER_LESION = Clause(
    frozenset({("rtstruct", "1 - LIVER - 1")}),
    (frozenset({"Neoplasm", "Mass"}), frozenset({"Liver"})),
    "structure lesion in liver",
)
KEYS = [
    "collection_id",
    "analysis_result_id",
    "annotation",
    "method",
    "image_modality",
    "matched_terms",
    "patients",
    "annotation_series",
    "image_series",
    "gb",
    "licence",
    "radget_dataset",
    "radget_groups",
    "fetch",
]


@pytest.fixture
def datasets(tmp_path):
    """A registry that registers pedfake alone."""
    return registry.load(
        registry_helpers.write(tmp_path / "d.toml", tmp_path / "cohorts", registry_helpers.PEDFAKE)
    )


def found(fx, query, datasets, client=None, **kwargs):
    """search() over the fake index fx (or the client given): a Found."""
    with fake_index.installed(client or FakeClient(fx)):
        return search(datasets, query, **kwargs)


def run(fx, query, datasets, client=None, **kwargs):
    """The rows search() finds over the fake index fx (or the client given)."""
    return found(fx, query, datasets, client, **kwargs).rows


def test_a_structure_finds_its_collections_with_counts(datasets):
    fx = FakeIndex()
    for p in (1, 2):
        ct = fx.add("pedfake", "CT", patient=p, size_mb=500.0)
        fx.add(
            "pedfake",
            "RTSTRUCT",
            patient=p,
            referenced=ct,
            roi_names=["Thymus", "Heart"],
            size_mb=10.0,
        )
    fx.add(
        "pedfake", "RTSTRUCT", patient=2, referenced=ct, roi_names=["Thymus"], size_mb=10.0
    )  # the same CT again
    contoured(fx, patient=3, roi_names=["Heart"])  # names no thymus

    rows = run(fx, words.read(["thymus"]), datasets)

    assert len(rows) == 1
    row = rows[0]
    assert list(row) == KEYS
    assert row["collection_id"] == "pedfake"
    assert row["analysis_result_id"] is None
    assert row["annotation"] == "RTSTRUCT"
    assert row["image_modality"] == "CT"
    assert row["matched_terms"] == ["Thymus"]
    assert row["method"] == "unknown"
    assert (row["patients"], row["annotation_series"], row["image_series"]) == (2, 3, 2)
    assert (
        row["gb"] == 1.03
    )  # three structure sets of 10 MB and two CTs of 500 MB, each counted once
    assert row["licence"] == "CC BY 4.0"


def test_a_term_nobody_mapped_is_found_with_exact(datasets):
    fx = FakeIndex()
    contoured(fx, collection="phantomfake", roi_names=["cork_03", "rubber_05"])
    contoured(fx, patient=2, roi_names=["Thymus"])

    rows = run(fx, words.read(["cork"], exact=True), datasets)

    assert [(r["collection_id"], r["matched_terms"], r["patients"]) for r in rows] == [
        ("phantomfake", ["cork_03"], 1)
    ]


def test_method_is_per_series_and_unknown_is_never_manual(datasets):
    fx = FakeIndex()
    contoured(fx, patient=1, roi_algorithms=["AUTOMATIC", "MANUAL"])
    contoured(fx, patient=2)  # the structure set does not say
    contoured(fx, patient=3, roi_algorithms=[])
    ct = fx.add("pedfake", "CT", patient=4)
    fx.add(
        "pedfake", "SEG", patient=4, segmented=ct, seg_types=["Liver"], algorithm="SEMIAUTOMATED"
    )
    ct = fx.add("pedfake", "CT", patient=5)
    fx.add(
        "pedfake", "SEG", patient=5, segmented=ct, seg_types=["Liver"], algorithm="MANUAL,AUTOMATIC"
    )

    every = run(fx, Query(clauses=(THYMUS, LIVER)), datasets)
    manual = run(fx, Query(clauses=(THYMUS, LIVER), method="manual"), datasets)
    semi = run(fx, Query(clauses=(LIVER,), method="semiautomatic"), datasets)

    by_method = {(r["annotation"], r["method"]): r["patients"] for r in every}
    assert by_method == {
        ("RTSTRUCT", "automatic, manual"): 1,
        ("RTSTRUCT", "unknown"): 2,
        ("SEG", "semiautomatic"): 1,
        ("SEG", "automatic, manual"): 1,
    }
    assert sorted((r["annotation"], r["method"], r["patients"]) for r in manual) == [
        ("RTSTRUCT", "automatic, manual", 1),
        ("SEG", "automatic, manual", 1),
    ]
    assert [(r["method"], r["patients"]) for r in semi] == [("semiautomatic", 1)]


def test_ages_in_days_weeks_months_and_missing(datasets):
    fx = FakeIndex()
    for p, age in enumerate(["010D", "003W", "005M", "016Y", "045Y", "", None, "000Y"], start=1):
        contoured(fx, patient=p, age=age)

    children = run(fx, Query(clauses=(THYMUS,), age_max=17), datasets)
    infants = run(
        fx, Query(clauses=(THYMUS,), age_min=0.05, age_max=0.5), datasets
    )  # 3 weeks, 5 months
    adults = run(fx, Query(clauses=(THYMUS,), age_min=18), datasets)
    unfiltered = run(fx, Query(clauses=(THYMUS,)), datasets)

    assert [
        (r["patients"], r["annotation_series"], r["image_series"], r["age_unknown"])
        for r in children
    ] == [
        (4, 4, 4, 3)  # "000Y" is unknown, as "" and None are
    ]
    assert list(children[0]) == [*KEYS[:10], "age_unknown", *KEYS[10:]]
    assert [(r["patients"], r["age_unknown"]) for r in infants] == [(2, 3)]
    assert [(r["patients"], r["age_unknown"]) for r in adults] == [(1, 3)]
    assert [r["patients"] for r in unfiltered] == [8]
    assert "age_unknown" not in unfiltered[0]


def test_a_zero_age_is_unknown_not_a_newborn(datasets):
    fx = FakeIndex()  # IDC's adult trials and phantoms carry "000Y" where the age was removed
    for p, age in enumerate(["000Y", "000M", "000W", "000D", "007Y"], start=1):
        contoured(fx, patient=p, age=age)
    zero = FakeIndex()
    contoured(zero, age="000Y")

    children = run(fx, Query(clauses=(THYMUS,), age_max=17), datasets)

    assert [(r["patients"], r["age_unknown"]) for r in children] == [(1, 4)]
    assert run(zero, Query(clauses=(THYMUS,), age_max=17), datasets) == []
    assert [r["patients"] for r in run(zero, Query(clauses=(THYMUS,)), datasets)] == [1]


def test_filters_alone_search_every_annotation(datasets):
    fx = FakeIndex()
    child = fx.add("pedfake", "CT", patient=1, age="008Y")
    fx.add("pedfake", "RTSTRUCT", patient=1, referenced=child, roi_names=["Thymus"])
    fx.add("pedfake", "SEG", patient=1, segmented=child, seg_types=["Liver"])
    adult = fx.add("pedfake", "CT", patient=2, age="050Y")
    fx.add("pedfake", "SEG", patient=2, segmented=adult, seg_types=["Liver"])
    mr = fx.add("pedfake", "MR", patient=3, age="009Y")
    fx.add("pedfake", "SEG", patient=3, segmented=mr, seg_types=["Liver"])
    elsewhere = fx.add("otherfake", "CT", patient=1, age="011Y")
    fx.add("otherfake", "SEG", patient=1, segmented=elsewhere, seg_types=["Kidney"])

    rows = run(fx, Query(modality="CT", age_max=17), datasets)
    mri = run(fx, Query(modality="MRI"), datasets)  # an alias, as catalog search reads it
    one = run(fx, Query(modality="CT", age_max=17, collections=("otherfake",)), datasets)

    assert sorted(
        (r["collection_id"], r["annotation"], r["patients"], r["matched_terms"]) for r in rows
    ) == [
        ("otherfake", "SEG", 1, []),
        ("pedfake", "RTSTRUCT", 1, []),
        ("pedfake", "SEG", 1, []),
    ]
    assert [(r["collection_id"], r["image_modality"], r["patients"]) for r in mri] == [
        ("pedfake", "MR", 1)
    ]
    assert [r["collection_id"] for r in one] == ["otherfake"]


def test_collections_are_read_as_idc_names_them():
    fx = FakeIndex()
    contoured(fx, collection="ped_ct_fake")
    contoured(fx, collection="otherfake")

    with fake_index.installed(FakeClient(fx)):
        assert collections(["Ped-CT-Fake", "ped ct fake", "OTHERFAKE"]) == (
            "ped_ct_fake",
            "otherfake",
        )
        assert collections([]) == ()
        with pytest.raises(
            RadgetError, match=r"^IDC has no collection 'ped_ct_fak' \(closest: ped_ct_fake\)$"
        ):
            collections(["otherfake", "ped_ct_fak"])
        with pytest.raises(
            RadgetError
        ) as err:  # what `--collection ped_ct_fake thymus` gives: the word is swallowed
            collections(["ped_ct_fake", "thymus"])

    assert str(err.value) == (
        "IDC has no collection 'thymus'; 'thymus' is a word radget find reads: give the words before --collection, "
        "which takes every value after it"
    )


def test_annotations_without_their_image_in_idc(datasets):
    fx = FakeIndex()
    fx.add("pedfake", "SEG", patient=1, segmented=NO_SOURCE, seg_types=["Liver"], size_mb=20.0)
    fx.add(
        "pedfake", "SEG", patient=2, segmented="1.2.3.4.999999", seg_types=["Liver"], size_mb=20.0
    )

    rows = run(fx, Query(clauses=(LIVER,)), datasets)
    on_ct = run(fx, Query(clauses=(LIVER,), modality="CT"), datasets)

    assert [
        (r["image_modality"], r["patients"], r["annotation_series"], r["image_series"])
        for r in rows
    ] == [(None, 2, 2, 0)]
    assert rows[0]["gb"] == 0.04
    assert rows[0]["fetch"] == "radget manifest pedfake -g seg && radget download pedfake"
    assert on_ct == []


def test_and_needs_every_clause_in_one_series(datasets):
    fx = FakeIndex()
    contoured(fx, patient=1, roi_names=["Thymus", "Heart"])
    contoured(fx, patient=2, roi_names=["Thymus"])
    contoured(fx, patient=3, roi_names=["Heart"])

    both = run(fx, Query(clauses=(THYMUS, HEART), andor="and"), datasets)
    either = run(fx, Query(clauses=(THYMUS, HEART), andor="or"), datasets)

    assert [(r["patients"], r["matched_terms"]) for r in both] == [(1, ["Heart", "Thymus"])]
    assert [(r["patients"], r["matched_terms"]) for r in either] == [(3, ["Heart", "Thymus"])]


def test_seg_pairs_match_lesion_with_its_region(datasets):
    fx = FakeIndex()
    ct = fx.add("pedfake", "CT", patient=1)
    fx.add(
        "pedfake",
        "SEG",
        patient=1,
        segmented=ct,
        seg_types=["Background", "Neoplasm"],
        seg_regions=["Liver"],
    )
    fx.add("pedfake", "SEG", patient=2, segmented=ct, seg_types=["Liver"])  # the organ, no lesion
    fx.add(
        "pedfake", "SEG", patient=3, segmented=ct, seg_types=["Neoplasm"], seg_regions=["Kidney"]
    )
    fx.add("pedfake", "SEG", patient=4, segmented=ct, seg_types=["Kidney"], seg_regions=["Liver"])
    contoured(fx, patient=5, roi_names=["1 - LIVER - 1", "Heart"])

    rows = run(fx, Query(clauses=(LIVER_LESION,)), datasets)

    assert sorted((r["annotation"], r["patients"], r["matched_terms"]) for r in rows) == [
        ("RTSTRUCT", 1, ["1 - LIVER - 1"]),
        ("SEG", 1, ["Liver", "Neoplasm"]),
    ]


def test_contrast_and_sex_filter_images(datasets):
    fx = FakeIndex()
    contoured(fx, patient=1, sex="F", contrast=["Iohexol"])
    contoured(fx, patient=2, sex="M")
    contoured(fx, patient=3, sex="F")

    enhanced = run(fx, Query(clauses=(THYMUS,), contrast=True), datasets)
    women = run(fx, Query(clauses=(THYMUS,), sex="F"), datasets)
    neither = run(fx, Query(clauses=(THYMUS,), sex="M", contrast=True), datasets)

    assert [r["patients"] for r in enhanced] == [1]
    assert [r["patients"] for r in women] == [2]
    assert neither == []


def test_contrast_that_records_only_none_is_not_contrast(datasets):
    fx = FakeIndex()
    contoured(fx, patient=1, contrast=["Iohexol"])
    contoured(fx, patient=2, contrast=["None"])
    contoured(
        fx, patient=3, contrast=["NONE", " w/o iv  contrast "]
    )  # case and spaces aside, IDC v25's values
    contoured(fx, patient=4, contrast=["C-", ""])
    contoured(
        fx, patient=5, contrast=["No"], contrast_route=["IV"]
    )  # the route records contrast: v25's DCE series
    contoured(fx, patient=6, contrast_route=["Oral & IV"])

    rows = run(fx, Query(clauses=(THYMUS,), contrast=True), datasets)

    assert [r["patients"] for r in rows] == [3]  # patients 1, 5 and 6


def test_registered_rows_name_their_groups_and_fetch_command(datasets):
    fx = FakeIndex()
    for p in (1, 2, 3):
        contoured(fx, patient=p, license="CC BY 4.0")
    nc = fx.add("otherfake", "CT", patient=1, license="CC BY-NC 4.0")
    fx.add(
        "otherfake", "RTSTRUCT", patient=1, referenced=nc, roi_names=["Thymus"], license="CC BY 4.0"
    )
    ct = fx.add("pedfake", "CT", patient=4)
    fx.add(
        "pedfake", "RTSTRUCT", ar="ped_expert_masks", patient=4, referenced=ct, roi_names=["Thymus"]
    )
    fx.add(
        "pedfake",
        "RTSTRUCT",
        ar="someone_elses_masks",
        patient=4,
        referenced=ct,
        roi_names=["Thymus"],
    )

    rows = run(fx, Query(clauses=(THYMUS,)), datasets)
    registered = run(fx, Query(clauses=(THYMUS,), registered=True), datasets)
    first = run(fx, Query(clauses=(THYMUS,)), datasets, limit=1)

    by_key = {(r["collection_id"], r["analysis_result_id"]): r for r in rows}
    own = by_key["pedfake", None]
    assert rows[0] is own  # most patients first
    assert (own["radget_dataset"], own["radget_groups"]) == ("pedfake", ["rtstruct", "ct"])
    assert own["fetch"] == "radget manifest pedfake -g rtstruct,ct && radget download pedfake"
    expert = by_key["pedfake", "ped_expert_masks"]
    assert (expert["radget_dataset"], expert["radget_groups"]) == ("pedfake", ["expert", "ct"])
    assert expert["fetch"] == "radget manifest pedfake -g expert,ct && radget download pedfake"
    other = by_key["otherfake", None]
    assert (other["radget_dataset"], other["radget_groups"]) == (None, [])
    assert other["fetch"] == "radget idc otherfake --download -g rtstruct,ct"
    assert other["licence"] == "CC BY 4.0; CC BY-NC 4.0"
    theirs = by_key["pedfake", "someone_elses_masks"]
    assert (theirs["radget_dataset"], theirs["radget_groups"]) == (None, [])
    assert theirs["fetch"] == (
        "register it in datasets.toml first: radget fetches IDC analysis results only for registered datasets"
    )
    assert sorted((r["collection_id"], r["analysis_result_id"] or "") for r in registered) == [
        ("pedfake", ""),
        ("pedfake", "ped_expert_masks"),
    ]
    assert first == [own]


def test_no_identifiers_in_rows(datasets):
    fx = FakeIndex()
    for p in (1, 2):
        contoured(fx, patient=p, age="007Y", sex="F", contrast=["Iohexol"])
    ct = fx.add("otherfake", "CT", patient=1)
    fx.add(
        "otherfake",
        "SEG",
        ar="ped_expert_masks",
        patient=1,
        segmented=ct,
        seg_types=["Neoplasm"],
        seg_regions=["Liver"],
    )

    contoured(fx, collection="agelessfake", sex="F")  # no age: counted in the note
    query = Query(clauses=(THYMUS, LIVER_LESION), age_max=17, sex="F")
    aged = found(fx, query, datasets)
    rows = aged.rows + run(fx, Query(clauses=(THYMUS, LIVER_LESION)), datasets)

    assert rows
    texts = [str(v) for r in rows for v in r.values()] + notes(aged, query)
    assert not [t for t in texts if "FAKE-" in t or "1.2.3.4" in t]


def test_tables_that_differ_from_the_lock_stop_the_search(datasets, tmp_path):
    fx = FakeIndex()
    contoured(fx)
    c = FakeClient(fx)
    other = tmp_path / "seg_index.parquet"
    other.write_bytes(b"another release of the table")
    c.indices_overview["seg_index"]["file_path"] = str(other)

    with pytest.raises(
        RadgetError, match="IDC's seg_index differs from the one radget's term table was built from"
    ):
        run(fx, Query(clauses=(THYMUS,)), datasets, client=c)


def test_a_table_that_did_not_arrive_stops_the_search(datasets):
    class SilentClient(FakeClient):
        def fetch_index(self, name):
            """As idc-index's IDCClient when the download fails: it logs and returns."""

    fx = FakeIndex()
    contoured(fx)

    with pytest.raises(
        RadgetError,
        match=r"could not fetch IDC's seg_index \(.*\): run radget find once with network access",
    ):
        run(fx, Query(clauses=(THYMUS,)), datasets, client=SilentClient(fx))


def test_quotes_in_what_the_user_gives_are_text(datasets):
    fx = FakeIndex()
    contoured(fx, patient=1, roi_names=["Surgeon's mark"])
    contoured(fx, patient=2, roi_names=["Thymus"])
    quoted = Clause(frozenset({("rtstruct", "Surgeon's mark")}), None, 'text "Surgeon\'s"')
    injected = Clause(
        frozenset({("rtstruct", "x') OR TRUE OR list_contains(rtstruct, '")}), None, "text"
    )

    found = run(fx, Query(clauses=(quoted,)), datasets)
    nothing = run(fx, Query(clauses=(injected,)), datasets)
    no_collection = run(
        fx, Query(clauses=(THYMUS,), collections=("o'pedfake",), modality="C'T"), datasets
    )

    assert [(r["patients"], r["matched_terms"]) for r in found] == [(1, ["Surgeon's mark"])]
    assert nothing == []
    assert no_collection == []
    with pytest.raises(RadgetError, match=r"andor \(-ao\) must be"):
        run(fx, Query(clauses=(THYMUS, quoted), andor="or TRUE or"), datasets)


def test_notes_carry_the_caveats(datasets):
    fx = FakeIndex()
    contoured(fx, patient=1, roi_algorithms=["MANUAL"])
    ct = fx.add("pedfake", "CT", patient=2, contrast=["Iohexol"])
    fx.add(
        "pedfake",
        "SEG",
        patient=2,
        segmented=ct,
        seg_types=["Neoplasm"],
        seg_regions=["Liver"],
        algorithm="MANUAL",
    )
    ct = fx.add("pedfake", "CT", patient=3)
    fx.add("pedfake", "SEG", patient=3, segmented=ct, seg_types=["Liver"])

    contours = Query(clauses=(THYMUS,), method="manual")
    contour_notes = notes(found(fx, contours, datasets), contours)
    masks = Query(clauses=(LIVER,))
    lesions = Query(clauses=(LIVER_LESION,), contrast=True)
    lesion_found = found(fx, lesions, datasets)
    lesion_rows = lesion_found.rows
    every = Query(modality="CT")  # no structure named: the structure sets' rows are not about one
    every_found = found(fx, every, datasets)
    every_rows = every_found.rows

    assert contour_notes == [RTSTRUCT_NOTE, METHOD_NOTE]
    assert "name the structure" in RTSTRUCT_NOTE
    assert "not for each structure" in METHOD_NOTE
    assert notes(found(fx, masks, datasets), masks) == []
    assert [r["annotation"] for r in lesion_rows] == ["SEG"]
    assert notes(lesion_found, lesions) == [PAIRS_NOTE, CONTRAST_NOTE]
    assert "RTSTRUCT" in [r["annotation"] for r in every_rows]
    assert notes(every_found, every) == []


def test_patients_without_a_usable_age_are_counted_where_their_rows_vanish(datasets):
    fx = FakeIndex()
    contoured(fx, patient=1, age="007Y")
    contoured(fx, patient=2)  # no age, beside a child in the same row
    contoured(fx, patient=3, age="045Y")
    contoured(fx, patient=3)  # an adult whose other CT has no age: the age is known
    for p, age in ((1, None), (2, ""), (3, "000Y")):
        contoured(
            fx, collection="agelessfake", patient=p, age=age
        )  # no patient with a usable age: no row
    contoured(fx, collection="otherfake", patient=1, age="050Y")

    children = Query(clauses=(THYMUS,), age_max=17)
    every = found(fx, children, datasets)
    registered = found(fx, Query(clauses=(THYMUS,), age_max=17, registered=True), datasets)
    ageless = found(
        fx, Query(clauses=(THYMUS,), age_max=17, collections=("agelessfake",)), datasets
    )
    unfiltered = found(fx, Query(clauses=(THYMUS,)), datasets)
    first = found(fx, children, datasets, limit=0)

    assert [(r["collection_id"], r["patients"], r["age_unknown"]) for r in every.rows] == [
        ("pedfake", 1, 1)
    ]
    assert (every.age_unknown, every.age_unknown_collections) == (4, 2)
    assert notes(every, children)[-1] == (
        "age filter: 4 patients in 2 collections have no usable age (missing, or recorded as zero) and were left out"
    )
    assert (registered.age_unknown, registered.age_unknown_collections) == (1, 1)
    assert notes(registered, children)[-1] == (
        "age filter: 1 patient in 1 collection has no usable age (missing, or recorded as zero) and was left out"
    )
    assert (ageless.rows, ageless.age_unknown, ageless.age_unknown_collections) == ([], 3, 1)
    assert (unfiltered.age_unknown, unfiltered.age_unknown_collections) == (0, 0)
    assert not [
        n for n in notes(unfiltered, Query(clauses=(THYMUS,))) if n.startswith("age filter")
    ]
    assert (first.rows, first.age_unknown) == ([], 4)  # limit cuts rows, not the totals
