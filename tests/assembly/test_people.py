"""Who is the same person: by a shared key, by a published crosswalk, or not known."""

import dataclasses

from radget import registry
from radget.assembly import build, people, vocabulary
from radget.assembly.build import Gathered
from radget.assembly.harmonize import Found
from radget.assembly.recipes import Recipe
from radget.assembly.vocabulary import Crosswalk

WALK = Crosswalk("prostatex", "picai", "map.json", r"^(ProstateX-\d{4})_", r"^(\d+)_")
DATASETS = registry.load()


def test_an_id_and_a_path_give_the_same_key_and_the_same_person():
    kits, knight = DATASETS["kits23"], DATASETS["knight"]
    assert people.key(kits, "case_00012") == people.key(kits, "dataset/case_00012/imaging.nii.gz")
    assert people.person(kits, "00012") == people.person(knight, "00012")
    assert people.person(DATASETS["tcga_kirc"], "A") == "tcga_kirc:A"


def test_a_crosswalk_joins_who_it_names_and_not_who_it_is_unsure_of():
    content = {
        "ProstateX-0001_1": "10001_1000001",
        "ProstateX-0001_2": "10001_1000002",
        "ProstateX-0002_1": "10002_1000003",
        "ProstateX-0003_1": "10003_1000004",
        "ProstateX-0003_2": "10004_1000005",
        "Other-1": "10009_1",
    }
    sure, ambiguous = people.joined(WALK, content, DATASETS["picai"])
    one = people.person(DATASETS["picai"], people.key(DATASETS["picai"], "10001"))
    assert set(sure) == {"ProstateX-0001", "ProstateX-0002"} and sure["ProstateX-0001"] == one
    assert ambiguous == 1


def test_people_a_crosswalk_joins_count_once_and_the_overlap_is_resolved():
    def seen(name, *patients):
        return Gathered(DATASETS[name], found=[Found(patients=dict.fromkeys(patients))])

    picai = seen("picai", "10001", "10005")
    picai.crosswalks = {"map.json": {"ProstateX-0001_1": "10001_1000001"}}
    rules = dataclasses.replace(vocabulary.load(), crosswalks=(WALK,), exposures=())
    made = build.build(
        Recipe("r", "1", "R"), [picai, seen("prostatex", "ProstateX-0001", "ProstateX-0007")], rules
    )
    rows = made.tables["cohort_memberships"]
    assert len(rows) == 4 and len({row["person_id"] for row in rows}) == 3
    (overlap,) = made.tables["dataset_overlaps"]
    assert overlap["resolved"] and overlap["resolved_by"] == "crosswalk file"
    without = build.build(
        Recipe("r", "1", "R"), [seen("picai", "1"), seen("prostatex", "2")], rules
    )
    assert not without.tables["dataset_overlaps"][0]["resolved"]
