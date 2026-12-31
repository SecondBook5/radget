"""Four made-up datasets for the cohort tests, and the rules that map their tables.

kidneys   hosted: images and masks of cases 1 to 4, and a table with survival from surgery
kidtask   hosted: the images of cases 1 and 2 again, with a table of its own
kidscans  IDC: exams, masks, a report and a slide, and a companion table with survival from diagnosis
owned     given out by its owner only

Every person, value and checksum is invented.
"""

import hashlib
import json

from tests import registry_helpers
from tests.fake_index import FakeIndex

HUB, TASK = "a" * 40, "c" * 40


def git_id(data):
    return hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()


# Case 4 is benign. Case 3 died, and no table says when. Case 2's grade is a word no rule covers.
KIDNEYS_CSV = b"""case_id,gender,malignant,grade,vital,days
case_1,male,true,3,dead,100
case_2,female,true,high,censored,2000
case_3,F,true,NA,dead,
case_4,male,false,,censored,30
"""
TASK_CSV = b"case_id,age\ncase_1,61\ncase_2,\n"
# Months from diagnosis. Patient 3 has a time before the diagnosis.
SCANS_CSV = b"""id,sex,status,months
FAKE-kidscans-001,M,Dead,12
FAKE-kidscans-002,F,Alive,24
FAKE-kidscans-003,F,Alive,-1
"""


def _pinned(name, url, data):
    digest = hashlib.sha256(data).hexdigest()
    return f'{{ name = "{name}", url = "{url}", bytes = {len(data)}, sha256 = "{digest}" }}'


KIDNEYS_URL = "https://x.example/kidneys.csv"
TASK_URL = "https://x.example/task.csv"
SCANS_URL = "https://x.example/scans.csv"

REGISTRY = f"""
[datasets.kidneys]
title = "Kidneys"
summary = "Made-up CT volumes with masks."
source = "hosted"
accession = "kidneys"
modalities = ["CT"]
body_regions = ["abdomen"]
licence = "CC BY-NC 4.0"
confirm = "non-commercial use only"
citation = "Made up."
download = ["ct", "seg", "tables"]
clinical = ["kidneys.csv"]
facts = {{ checked = 2026-01-01, diseases = ["kidney-cancer"], annotations = [{{ of = ["kidney-cancer"], kind = "mask", group = "seg", made = "manual" }}], endpoints = [{{ name = "OS", event = "vital", time = "days", unit = "days", origin = "surgery", file = "kidneys.csv" }}], cautions = ["Case 4 is benign."] }}
[datasets.kidneys.repositories]
imaging = {{ host = "huggingface", name = "lab/scans", revision = "{HUB}" }}
web = {{ host = "https", files = [{_pinned("kidneys.csv", KIDNEYS_URL, KIDNEYS_CSV)}] }}
[datasets.kidneys.groups]
ct = {{ from = "imaging", files = ["images/*.nii.gz"] }}
seg = {{ from = "imaging", files = ["masks/*.nii.gz"] }}
tables = {{ from = "web", files = ["*.csv"] }}
[datasets.kidneys.subjects]
patient = 'case_(\\d+)'
person = "kid:{{}}"

[datasets.kidtask]
title = "Kidney task"
summary = "Two of the same volumes for another task."
source = "hosted"
accession = "kidtask"
modalities = ["CT"]
body_regions = ["abdomen"]
licence = "CC BY 4.0"
citation = "Made up."
download = ["ct", "tables"]
clinical = ["task.csv"]
facts = {{ checked = 2026-01-01, diseases = ["kidney-cancer"], related = [{{ dataset = "kidneys", kind = "same people", status = "verified", note = "The same cases." }}] }}
[datasets.kidtask.repositories]
scans = {{ host = "huggingface", name = "lab/scans", revision = "{HUB}" }}
web = {{ host = "https", files = [{_pinned("task.csv", TASK_URL, TASK_CSV)}] }}
[datasets.kidtask.groups]
ct = {{ from = "scans", files = ["images/case_1.nii.gz", "images/case_2.nii.gz"] }}
tables = {{ from = "web", files = ["*.csv"] }}
[datasets.kidtask.subjects]
patient = 'case_(\\d+)'
person = "kid:{{}}"

[datasets.kidscans]
title = "Kidney scans"
summary = "A made-up IDC collection."
source = "idc"
accession = "kidscans"
modalities = ["CT", "SEG", "SM"]
body_regions = ["abdomen"]
licence = "CC BY 4.0"
citation = "Made up."
download = ["ct"]
facts = {{ checked = 2026-01-01, diseases = ["kidney-cancer"], everyone_has = ["kidney-cancer"], annotations = [{{ of = ["kidney-cancer"], kind = "mask", group = "seg", made = "manual" }}], related = [{{ dataset = "kidneys", kind = "same centre", status = "suspected", note = "Nothing published says who is in both." }}] }}
[datasets.kidscans.groups]
ct = {{ modalities = ["CT"] }}
seg = {{ modalities = ["SEG"] }}
sr = {{ modalities = ["SR"] }}
pathology = {{ modalities = ["SM"] }}
[[datasets.kidscans.companions]]
source = "hosted"
accession = "kidscans-clinical"
title = "Clinical table"
licence = "CC BY 4.0"
citation = "Made up."
clinical = ["scans.csv"]
downloads = [{_pinned("scans.csv", SCANS_URL, SCANS_CSV)}]

[datasets.owned]
title = "Owned"
summary = "Made-up CT that its owner gives out."
source = "authorized"
accession = "owned"
modalities = ["CT"]
body_regions = ["abdomen"]
licence = "Its owner's own terms"
confirm = "your approved use only"
citation = "Made up."
download = ["ct"]
obtain = {{ url = "https://owner.example/ask", how = "Its owner approves each user.", version = "1.0.0" }}
facts = {{ checked = 2026-01-01, diseases = ["kidney-cancer"] }}
[datasets.owned.groups]
ct = {{ files = ["**/*.nii.gz"] }}
[datasets.owned.subjects]
patient = '(?:^|/)(P\\d+)/'
person = "owned:{{}}"
"""

RULES = """
schema = 1
version = "9.0.0"

[concepts.sex]
table = "patients"
kind = "category"
values = ["female", "male"]
definition = "Sex."
[concepts.age_years]
table = "patients"
kind = "number"
unit = "years"
definition = "Age."
[concepts.disease]
table = "diagnoses"
kind = "text"
definition = "Disease."
[concepts.malignant]
table = "diagnoses"
kind = "category"
values = ["yes", "no"]
definition = "Malignant on pathology."
[concepts.tumor_grade]
table = "diagnoses"
kind = "category"
values = ["G1", "G2", "G3", "G4"]
definition = "Grade."

[[maps]]
datasets = ["kidneys"]
files = ["kidneys.csv"]
patient = "case_id"
[maps.columns]
sex = { from = ["gender"], values = { male = "male", female = "female", F = "female" } }
malignant = { from = ["malignant"], values = { true = "yes", false = "no" } }
disease = { from = ["malignant"], values = { true = "kidney-cancer", false = "benign-kidney-tumor" }, only_values = true }
tumor_grade = { from = ["grade"], prefix = "G" }
[[maps.outcomes]]
endpoint = "OS"
event = "vital"
events = { dead = true, censored = false }
time = "days"
unit = "days"
origin = "surgery"
definition = "Days from surgery."

[[maps]]
datasets = ["kidtask"]
files = ["task.csv"]
patient = "case_id"
[maps.columns]
age_years = { from = ["age"] }

[[maps]]
datasets = ["kidscans"]
files = ["scans.csv"]
patient = "id"
[maps.columns]
sex = { from = ["sex"], values = { M = "male", F = "female" } }
[[maps.outcomes]]
endpoint = "OS"
event = "status"
events = { Dead = true, Alive = false }
time = "months"
unit = "months"
origin = "diagnosis"
definition = "Months from diagnosis."

[[exposures]]
dataset = "kidneys"
type = "surgery"
agent = ""
source = "the dataset's paper"

[[groups]]
datasets = ["kidneys", "kidtask", "owned"]
group = "ct"
modality = "CT"
"""


RECIPE = """
schema = 1
name = "kidney-ct"
version = "3"
title = "Kidney cancer with CT"
datasets = ["kidneys", "kidtask"]
notes = ["Made up."]
[include]
modalities = ["CT"]
[exclude]
values = { malignant = ["no"] }
"""


class Hosts:
    """One Hugging Face repository and three tables, in memory."""

    def __init__(self, web):
        self.web = web
        self.files = {f"images/case_{n}.nii.gz": b"image %d" % n for n in (1, 2, 3, 4)}
        self.files |= {f"masks/case_{n}.nii.gz": b"mask %d" % n for n in (1, 2, 4)}
        web.get = self.get
        web.files = {KIDNEYS_URL: KIDNEYS_CSV, TASK_URL: TASK_CSV, SCANS_URL: SCANS_CSV}
        for path, data in self.files.items():
            web.files[f"https://huggingface.co/datasets/lab/scans/resolve/{HUB}/{path}"] = data

    def get(self, url, params, headers):
        if "/revision/" in url:
            return {"sha": HUB, "gated": False}
        return [
            {
                "type": "file",
                "path": path,
                "size": len(data),
                "oid": git_id(data),
                "lfs": {"oid": hashlib.sha256(data).hexdigest()},
            }
            for path, data in self.files.items()
        ]


def index():
    """Patient 1: two CT exams in two phases, a mask and a slide. 2: one CT and a report. 3: a slide."""
    fx = FakeIndex()
    ct = fx.add(
        "kidscans", "CT", patient=1, study=1, date="2001-01-01", description="arterial phase"
    )
    fx.add("kidscans", "CT", patient=1, study=2, date="2001-06-01", description="venous phase")
    fx.add("kidscans", "SEG", patient=1, study=1, segmented=ct, algorithm="MANUAL")
    fx.add("kidscans", "SM", patient=1, study=3, date="2001-07-01")
    fx.add("kidscans", "CT", patient=2, study=1, date="2002-01-01")
    fx.add("kidscans", "SR", patient=2, study=1, date="2002-01-01")
    fx.add("kidscans", "SM", patient=3, study=1, date="2003-01-01")
    return fx


def registry(tmp_path):
    return registry_helpers.write(tmp_path / "datasets.toml", tmp_path / "root", REGISTRY)


def ids():
    """Every way a patient of this world is written, to look for where none may be."""
    named = [f"case_{n}" for n in (1, 2, 3, 4)]
    return [*named, *(f"FAKE-kidscans-{n:03d}" for n in (1, 2, 3)), *(f"kid:{n}" for n in range(9))]


def text_of(thing):
    return json.dumps(thing, default=str)
