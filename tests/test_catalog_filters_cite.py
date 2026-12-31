"""The bundled catalog and search, the series filters, and citations."""

import dataclasses
import re
from pathlib import Path

import pandas as pd
import pytest

from radget import api, hashing, registry
from radget.citations import REFERENCES, bibtex_authors, bibtex_entry, cite
from radget.curation import catalog_updates
from radget.discovery import catalog, series_kinds
from radget.errors import ConfigError, RadgetError

DATASETS = registry.load()
REPO = Path(__file__).resolve().parent.parent


def test_catalog_is_the_upstream_file_its_lock_names():
    lock = catalog.lock()
    assert (
        lock["sha256"] == hashing.sha256(catalog.CATALOG)
        and lock["bytes"] == catalog.CATALOG.stat().st_size
    )
    df = catalog.load()
    assert len(df[df["catalog"] == "radiology_dataset_db"]) == lock["rows"]
    assert set(df["verified"].dropna().unique()) == {0.0, 1.0}
    assert tuple(pd.read_csv(catalog.CATALOG).columns) == catalog.COLUMNS
    assert tuple(pd.read_csv(catalog.ADDITIONS).columns) == catalog.COLUMNS
    assert tuple(pd.read_csv(catalog.REJECTED).columns) == catalog.REJECTED_COLUMNS
    assert (
        catalog_updates.check(df) == []
    )  # the upstream rows and the promoted ones, together, meet update's rules


def test_the_files_that_name_the_bundled_commit_and_row_count_agree_with_the_lock():
    lock = catalog.lock()
    commit, date, rows = lock["commit"][:7], lock["committed"][:10], str(lock["rows"])
    notice = (REPO / "NOTICE").read_text(encoding="utf-8")
    csv_paragraph = (
        r"radiology_db\.csv is data/radiology_db\.csv of\s+\S+ \(commit (\w+), ([\d-]+)\)"
    )
    assert re.search(csv_paragraph, notice).groups() == (commit, date)
    data_readme = (catalog.DATA / "README.md").read_text(encoding="utf-8")
    row = r"\| `radiology_db\.csv` \| Catalog of (\d+) public radiology datasets, unchanged .*?, commit (\w+)\)"
    assert re.search(row, data_readme).groups() == (rows, commit)
    assert set(catalog_updates.NAMES_COMMIT) == {"NOTICE", "src/radget/data/README.md"}
    for path in catalog_updates.NAMES_ROWS:
        assert set(
            re.findall(
                r"(\d+) public radiology datasets", (REPO / path).read_text(encoding="utf-8")
            )
        ) == {rows}, path


def test_notice_and_pubmed_reproduce_upstreams_licence_alike():
    notice = catalog_updates.licence_texts((REPO / "NOTICE").read_text(encoding="utf-8"))
    ported = catalog_updates.licence_texts(
        (REPO / "src" / "radget" / "curation" / "pubmed.py").read_text(encoding="utf-8")
    )
    assert len(notice) == len(ported) == 1 and notice == ported
    assert "Copyright (c) 2026, Pachter Lab" in next(iter(notice))


def test_registry_rows_come_first_and_catalog_rows_are_mapped():
    rows = catalog.search(DATASETS, ["lidc"])
    assert rows[0]["origin"] == "registry" and rows[0]["radget_dataset"] == "lidc_idri"
    mapped = [r for r in rows if r["origin"] == "catalog" and r["radget_dataset"] == "lidc_idri"]
    assert mapped and mapped[0]["verified"] is True and mapped[0]["radget_source"] == "idc"


def test_rows_matching_more_keywords_come_first():
    """ "CHAOS abdominal segmentation" lists CHAOS first, not every dataset with "segmentation" in registry order."""
    rows = catalog.search(DATASETS, ["CHAOS", "abdominal", "segmentation"])
    assert rows[0]["radget_dataset"] == "chaos"
    assert [r["origin"] for r in rows] == sorted(
        (r["origin"] for r in rows), key=["registry", "catalog"].index
    )
    found = [
        r["name"]
        for r in catalog.search(DATASETS, ["segmentation", "LIDC"])
        if r["origin"] == "catalog"
    ]
    assert (
        found[0] == "LIDC/IDRI Database"
    )  # in catalog order, a TCIA row with "segmentation" only came first
    limited = catalog.search(DATASETS, ["CHAOS", "abdominal", "segmentation"], limit=1)
    assert [r["radget_dataset"] for r in limited] == ["chaos"]


def test_filters_combine():
    chest_ct = catalog.search(DATASETS, modality="CT", region="chest")
    assert chest_ct and all("CT" in r["modalities"] for r in chest_ct)
    mri = catalog.search(DATASETS, modality="MR", region="brain", verified=True)
    assert mri and all(
        r["verified"] is True and "MRI" in r["modalities"] for r in mri if r["origin"] == "catalog"
    )
    assert len(catalog.search(DATASETS, ["lung"], limit=3)) == 3
    both = catalog.search(DATASETS, ["lung", "nodule"], andor="and")
    either = catalog.search(DATASETS, ["lung", "nodule"])
    assert 0 < len(both) < len(either)
    gdc = catalog.search(DATASETS, source="gdc")
    assert {r["radget_dataset"] for r in gdc} >= {"tcga_luad", "cptac_luad"}


def test_source_rules():
    assert catalog.source_of("https://doi.org/10.7937/9npb-2637") == "tcia"
    assert catalog.source_of("https://www.synapse.org/#!Synapse:syn1") == "synapse"
    assert catalog.source_of("https://doi.org/10.5281/zenodo.7153326") == "zenodo"
    assert catalog.source_of("http://example.com/dataset-link") is None
    assert catalog.source_of(None) is None


@pytest.mark.parametrize(
    ("description", "body", "region"),
    [
        ("CHEST W/O CONTRAST", None, "chest"),
        ("CT C/A/P", None, "chest_abdomen_pelvis"),
        ("ABD PELVIS 5mm", None, "abdomen_pelvis"),
        ("PET CT whole body", None, "whole_body"),
        ("axial 5mm", "CHEST", "chest"),
        ("axial 5mm", None, "other"),
        (None, None, "unknown"),
    ],
)
def test_region(description, body, region):
    assert series_kinds.region(description, body) == region


@pytest.mark.parametrize(
    ("description", "project", "want"),
    [
        ("MAMMO BILATERAL", "BRCA", "chest_breast"),
        ("MAMMO BILATERAL", None, "chest"),
        ("CT STONE PROTOCOL", "KIRC", "renal"),
        ("CT STONE PROTOCOL", None, "other"),
        ("TRIPHASIC", "BLCA", "renal"),
        ("TRIPHASIC", None, "other"),
        ("ABD TRIPHASIC", "BLCA", "abdomen_pelvis_renal"),
        ("CARDIAC", "OV", "other"),
        ("CHEST", "LUAD", "chest"),
    ],
)
def test_region_applies_a_tcga_projects_rules(description, project, want):
    assert series_kinds.region(description, None, project) == want


def test_project_of_names_only_the_tcga_cohorts_that_have_rules():
    assert [
        series_kinds.project_of(c) for c in ("tcga_brca", "tcga_kirc", "tcga_ov", "tcga_blca")
    ] == [
        "BRCA",
        "KIRC",
        "OV",
        "BLCA",
    ]
    assert (
        series_kinds.project_of("tcga_luad") is None
        and series_kinds.project_of("cptac_brca") is None
    )


@pytest.mark.parametrize(
    ("description", "phase"),
    [
        ("Topogram 0.6", "scout"),
        ("non-contrast chest", "non_contrast"),
        ("ARTERIAL 1.0", "arterial"),
        ("P.Venous 3.0 B40f", "venous"),
        ("Venous_Phase 5.0", "venous"),
        ("Cor Portal 3.0", "venous"),
        ("TOF PORTAL VEIN", "other"),
        ("MR VENOGRAPHY", "other"),
        ("intravenous", "other"),
        ("3 min delayed", "delayed"),
        ("CHEST WITH CONTRAST", "post_contrast"),
        ("lung 1.25", "other"),
        ("", "unknown"),
        ("SmartPrep Series", "scout"),
        ("Bolus Tracking", "scout"),
        ("PRE-CONTRAST ABD", "non_contrast"),
        ("ABD WO CONTRAST", "non_contrast"),
        ("without IV contrast", "non_contrast"),
        ("PRE/POST CONTRAST", "post_contrast"),
        ("ABD W/WO CONTRAST", "post_contrast"),
        ("70 sec portal venous", "venous"),
        ("SAG_ART", "arterial"),
        ("PARTIAL VOLUME", "other"),
        ("CORONARY SINUS VENOUS", "other"),
        ("Apparent Diffusion Coefficient (mm2/s)", "other"),
        ("Exponential_Apparent_Diffusion_Coefficient", "other"),
        ("multiPhase384/256_80-100sec._Dyn.", "other"),
        ("POST NEPHRECTOMY", "post_contrast"),
        ("AXIAL 5.0 70 SEC", "arterial"),
        ("ABD 2.5 100 sec", "nephrographic"),
        ("80 - 100 sec Dyn", "other"),
        ("ISPY2: 100sec_Dyn.3Dfgre", "other"),  # the length of a frame
        ("ISPY2: Post100sec._BilatDyn.3Dfgre", "post_contrast"),
        ("*AX DYN 70 SEC POST", "arterial"),  # the delay of a series
        ("100-180sec Dyn", "other"),
        ("DELAY 3-5 MIN", "delayed"),
        ("NEPHRO 4.0 B40f", "nephrographic"),
        ("PARENCHYMAL PHASE", "nephrographic"),
        ("Cor 90 Sec 3.0", "nephrographic"),
    ],
)
def test_phase(description, phase):
    assert series_kinds.phase(description) == phase


def test_a_description_with_two_excluding_words_names_the_longer_one_every_run():
    pairs = {
        "MIPSERIES": "mipseries",
        "scout topogram": "topogram",
        "survey localizer": "localizer",
        "asset cal": "asset",
        "mip summary series": "summary series",
        "pjn smart prep": "smart prep",
    }
    named = {text: series_kinds.viable(text, 120).reason for text in pairs}
    assert named == {text: f"description says {word}" for text, word in pairs.items()}


def test_viable():
    assert series_kinds.viable("CHEST 1.25", 120) == (True, "series appears viable")
    assert series_kinds.viable("LOCALIZER", 120)[0] is False
    assert series_kinds.viable("CHEST", 3)[0] is False
    assert series_kinds.viable("CHEST", 120, slice_thickness_mm=12.0)[0] is False


def test_cite_text_has_licence_dois_papers_and_archives():
    text = cite([DATASETS["nsclc_radiogenomics"]])
    assert "Licence: CC BY 3.0" in text
    assert "https://doi.org/10.7937/k9/tcia.2017.7hs46erv" in text
    assert "Sci Data. 2018;5:180202" in text and "PMID: 30325352" in text
    assert "Radiographics" in text and "J Digit Imaging" in text  # IDC and TCIA
    assert "Companion geo:GSE103584" in text and "Nucleic Acids Res" in text  # GEO


def test_cite_bibtex():
    bib = cite([DATASETS["tcga_luad"], DATASETS["coltea"]], "bibtex")
    assert (
        "@misc{tcga_luad," in bib
        and "@article{fedorov2023idc," in bib
        and "@article{grossman2016gdc," in bib
    )
    assert "@article{ristea2023cytran," in bib and "doi = {10.1016/j.neucom.2023.03.072}" in bib
    with pytest.raises(ConfigError):
        cite([DATASETS["tcga_luad"]], "ris")


def test_the_bibtex_of_several_datasets_has_each_entry_once():
    """BibTeX stops at a repeated key, as two cohorts of one archive and the papers they share would make."""
    every = [*DATASETS.values(), DATASETS["tcga_luad"]]
    bib = cite(every, "bibtex")
    keys = re.findall(r"^@\w+\{(.+),$", bib, re.M)
    assert sorted(keys) == sorted(set(keys)) and "fedorov2023idc" in keys
    for (
        ds
    ) in DATASETS.values():  # nothing is lost: each entry of each dataset alone, as it is there
        alone = re.split(r"\n\n(?=@)", cite([ds], "bibtex").strip())
        assert all(entry in bib for entry in alone)
    assert "\n\n\n" not in bib
    two = cite([DATASETS["tcga_luad"], DATASETS["nsclc_radiogenomics"]], "bibtex")
    assert two.count("@article{fedorov2023idc,") == two.count("@article{clark2013tcia,") == 1


def test_two_bibtex_entries_that_differ_never_share_a_key():
    """A dataset's second DOI is keyed <id>2, which may be another dataset's id."""
    one = dataclasses.replace(
        DATASETS["coltea"], dataset_id="toy", dois=("10.1/a", "10.1/b"), papers=()
    )
    other = dataclasses.replace(one, dataset_id="toy2", dois=("10.1/c",))
    bib = cite([one, other], "bibtex")
    assert re.findall(r"@misc\{(.+),", bib) == ["toy", "toy2", "toy2_2"]
    assert all(f"doi = {{10.1/{d}}}" in bib for d in "abc")


@pytest.mark.parametrize(
    ("authors", "bib"),
    [
        ("Luebbert L, Pachter L.", "Luebbert, L. and Pachter, L."),
        ("Kavur AE, et al.", "Kavur, A. E. and others"),
        ("Aerts HJWL, et al.", "Aerts, H. J. W. L. and others"),
        ("Armato SG 3rd, et al.", "Armato, 3rd, S. G. and others"),
        ("Ristea N-C, Miron A-I, Savencu O.", "Ristea, N.-C. and Miron, A.-I. and Savencu, O."),
        ("Akinci D'Antonoli T, et al.", "Akinci D'Antonoli, T. and others"),
        (
            "National Lung Screening Trial Research Team.",
            "{National Lung Screening Trial Research Team}",
        ),
    ],
)
def test_bibtex_names_are_last_comma_first(authors, bib):
    """BibTeX reads "Kavur AE" as first name Kavur, last name AE; "Kavur, A. E." is the surname Kavur."""
    assert bibtex_authors(authors) == bib


def test_bibtex_escapes_what_latex_reads_as_commands():
    entry = bibtex_entry(
        "misc", "k", {"title": "A & B 100%", "doi": "10.1/x_y", "note": "", "journal": "C_D"}
    )
    assert (
        entry
        == "@misc{k,\n  title = {{A \\& B 100\\%}},\n  doi = {10.1/x_y},\n  journal = {C\\_D}\n}"
    )
    bib = "\n".join(r.bibtex() for r in REFERENCES.values())
    assert "Imaging \\& Visualization" in bib and " & " not in bib


def test_bibtex_keeps_the_capitals_of_titles():
    """Styles lower-case a title outside braces ("(LIDC)" became "(lidc)"); a braced title keeps its case."""
    bib = cite([DATASETS["chaos"], DATASETS["lidc_idri"]], "bibtex")
    assert (
        "  title = {{CHAOS - Combined (CT-MR) Healthy Abdominal Organ Segmentation Challenge Data}},"
        in bib
    )
    assert (
        "  title = {{The Lung Image Database Consortium (LIDC) and Image Database Resource Initiative"
        in bib
    )


def test_every_reference_has_bibtex_names():
    for ref in REFERENCES.values():
        names = bibtex_authors(ref.authors).split(" and ")
        assert all(n == "others" or ", " in n or n.startswith("{") for n in names), ref.key
        assert f"  author = {{{bibtex_authors(ref.authors)}}}," in ref.bibtex()


def test_a_tcia_files_companion_cites_tcia():
    page = registry.Companion("tcia_files", "x-page", "t", "CC BY 3.0", "c")
    ds = registry.Dataset(**{**DATASETS["coltea"].__dict__, "companions": (page,)})
    lines = cite([ds]).splitlines()
    block = lines[lines.index("  Companion tcia_files:x-page (t)") :]
    assert any(
        line.startswith("    Archive:") and "The Cancer Imaging Archive (TCIA)" in line
        for line in block
    )
    assert "The Cancer Imaging Archive (TCIA)" not in cite([DATASETS["coltea"]])
    assert "@article{clark2013tcia," in cite([ds], "bibtex")


def test_references_are_complete():
    for key, ref in REFERENCES.items():
        assert ref.doi.startswith("10.") and ref.year >= 2008 and ref.title.endswith((".", "?"))
        if key.startswith("pubmed:"):
            assert ref.pubmed == int(key.split(":")[1])
    gget = REFERENCES["pubmed:36610989"]
    assert (gget.authors, gget.journal, gget.year, gget.volume, gget.doi) == (
        "Luebbert L, Pachter L.",
        "Bioinformatics",
        2023,
        "39",
        "10.1093/bioinformatics/btac836",
    )


def test_cite_shows_zenodo_datasets_and_the_manual_companion():
    text = cite([DATASETS["synthrad2025_train"], DATASETS["ct_lymph_nodes"]])
    assert "Licence: CC BY-NC 4.0" in text and "https://doi.org/10.5281/zenodo.15373853" in text
    assert "Companion manual:CT_NIH_Annotations" in text and "Origin: Google Drive file" in text
    assert (
        "https://doi.org/10.1080/21681163.2022.2043778" in text and "unverified - see notes" in text
    )
    bib = cite([DATASETS["ct_lymph_nodes"], DATASETS["totalsegmentator_mri"]], "bibtex")
    assert (
        "@article{bouget2023mediastinal," in bib
        and "@article{akinci2025totalsegmentatormri," in bib
    )
    assert "@misc{totalsegmentator_mri," in bib and "doi = {10.5281/zenodo.22688334}" in bib


def test_bamf_aimi_cites_its_record_and_both_papers_and_a_collection_its_own():
    ds = DATASETS["bamf_aimi"]
    assert (
        ds.papers == ()
    )  # the papers' titles read as AI labels to the commit guards, so they are cited by DOI
    text = cite([ds])
    for doi in (
        "10.5281/zenodo.13244892",
        "10.1038/s41597-024-03977-8",
        "10.1038/s41597-025-05666-6",
    ):
        assert f"DOI: https://doi.org/{doi}" in text
    upenn = cite([DATASETS["upenn_gbm"]])
    assert "https://doi.org/10.7937/TCIA.709X-DN49" in upenn and "PMID: 35906241" in upenn


def test_chaos_cites_its_record_and_the_challenge_paper():
    ds = DATASETS["chaos"]
    assert ds.papers == (33421920,) and "10.1016/j.media.2020.101950" in ds.dois
    text = cite([ds])
    assert "Kavur AE, et al." in text and "Med Image Anal. 2021;69:101950" in text
    assert "PMID: 33421920" in text and "https://doi.org/10.5281/zenodo.3431873" in text
    assert "@article{kavur2021chaos," in cite([ds], "bibtex")


def test_waw_tace_cites_its_record_and_its_paper():
    ds = DATASETS["waw_tace"]
    assert ds.papers == (39441110,) and "10.1148/ryai.240296" in ds.dois
    text = cite([ds])
    assert "Bartnik K, et al." in text and "Radiol Artif Intell. 2024;6(6):e240296" in text
    assert "PMID: 39441110" in text and "https://doi.org/10.5281/zenodo.12741586" in text
    assert "@article{bartnik2024wawtace," in cite([ds], "bibtex")


@pytest.mark.parametrize(
    ("did", "pmid", "journal"),
    [
        ("synthrad2025_train", 40665582, "Med Phys. 2025;52(7):e17981"),
        ("recist_ct", 41559108, "Sci Data. 2026;13(1):270"),
    ],
)
def test_zenodo_datasets_cite_their_papers_and_link_their_catalog_rows(did, pmid, journal):
    ds = DATASETS[did]
    assert pmid in ds.papers and any(p == pmid for _, p in ds.catalog)
    text = cite([ds])
    assert "Paper: " in text and journal in text and f"PMID: {pmid}" in text
    rows = catalog.search(DATASETS, [ds.title.split(":")[0]])
    linked = [r for r in rows if r["origin"] == "catalog" and r["pubmed"] == [pmid]]
    assert linked and all(r["radget_dataset"] == did for r in linked)


@pytest.mark.parametrize("andor", ["AND", "both", ""])
def test_search_refuses_an_andor_it_does_not_know(andor):
    """Anything but "and" used to mean "or", so a typo widened the search without a word."""
    with pytest.raises(RadgetError, match=r"andor \(-ao\) must be 'or' or 'and'"):
        api.search(["lung", "pediatric"], andor=andor, verbose=False)
