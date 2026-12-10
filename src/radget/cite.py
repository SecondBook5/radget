"""Citations and licences of a dataset, its companions and the archives they come from, as text or BibTeX.

Every reference below was checked against PubMed (or, for papers PubMed does not index, against Crossref)
before it was written here; the registry cites papers by PubMed id, or by DOI for those.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from radget.errors import ConfigError
from radget.registry import Companion, Dataset

INITIALS = re.compile(r"^[A-Z](?:-?[A-Z])*$")  # PubMed's initials: AE, HJWL, N-C
SUFFIX = re.compile(r"^(?:Jr|Sr|\d+(?:st|nd|rd|th))$")  # Jr, 3rd
LATEX_SPECIAL = re.compile(r"([&%#$_])")  # characters LaTeX reads as commands ("Imaging & Visualization")
VERBATIM = ("doi", "url")  # fields bibliography styles print as given


def bibtex_entry(kind: str, key: str, fields: dict[str, str]) -> str:
    """One BibTeX entry, leaving out empty fields.

    The title is braced, so bibliography styles keep its capitals, and LaTeX's special characters are escaped
    in every field but doi and url.
    """
    lines = []
    for k, v in fields.items():
        if not v:
            continue
        if k not in VERBATIM:
            v = LATEX_SPECIAL.sub(r"\\\1", v)
        if k == "title":
            v = "{" + v + "}"
        lines.append(f"  {k} = {{{v}}}")
    return f"@{kind}{{{key},\n" + ",\n".join(lines) + "\n}"


def bibtex_name(name: str) -> str:
    """One author as cited, in BibTeX's "Last, Jr, First" form.

    Args:
        name: a surname and initials as PubMed gives them ("Kavur AE", "Armato SG 3rd", "Ristea N-C"),
            or a group ("National Lung Screening Trial Research Team").

    Returns:
        "Kavur, A. E.", "Armato, 3rd, S. G.", "Ristea, N.-C."; a group, which has no initials, braced as
        one name ("{National Lung Screening Trial Research Team}"), as BibTeX writes groups.
    """
    parts = name.split()
    suffix = parts.pop() if len(parts) > 2 and SUFFIX.match(parts[-1]) else ""
    if len(parts) < 2 or not INITIALS.match(parts[-1]):
        return "{" + name + "}"
    first = "-".join(" ".join(f"{c}." for c in part) for part in parts.pop().split("-"))
    return ", ".join(filter(None, [" ".join(parts), suffix, first]))


def bibtex_authors(authors: str) -> str:
    """Authors as cited ("Fedorov A, et al.", "Luebbert L, Pachter L.") as a BibTeX author field.

    Args:
        authors: the authors as Reference.authors holds them, comma-separated, ending in "." or "et al.".

    Returns:
        The names joined by " and ", with "et al." as BibTeX's "others".
    """
    names = [n.strip() for n in authors.rstrip(".").split(", ")]
    return " and ".join("others" if n == "et al" else bibtex_name(n) for n in names)


@dataclass(frozen=True)
class Reference:
    """One verified publication."""

    key: str
    authors: str  # "Fedorov A, et al." style, as cited
    title: str
    journal: str
    year: int
    volume: str
    pages: str
    doi: str
    pubmed: int | None = None
    issue: str = ""

    def text(self) -> str:
        """Vancouver-style citation."""
        issue = f"({self.issue})" if self.issue else ""
        pm = f" PMID: {self.pubmed}." if self.pubmed else ""
        where = f"{self.journal}. {self.year};{self.volume}{issue}:{self.pages}"
        return f"{self.authors} {self.title} {where}. doi:{self.doi}.{pm}"

    def bibtex(self) -> str:
        """A BibTeX @article entry."""
        fields = {
            "author": bibtex_authors(self.authors),
            "title": self.title.rstrip("."),
            "journal": self.journal,
            "year": str(self.year),
            "volume": self.volume,
            "number": self.issue,
            "pages": self.pages,
            "doi": self.doi,
            "pmid": str(self.pubmed or ""),
        }
        return bibtex_entry("article", self.key, fields)


# Checked in PubMed on 2026-11-16 and 2026-11-17 (Ristea et al. and Bouget et al. against Crossref).
REFERENCES: dict[str, Reference] = {
    "pubmed:36610989": Reference(
        "luebbert2023gget",
        "Luebbert L, Pachter L.",
        "Efficient querying of genomic reference databases with gget.",
        "Bioinformatics",
        2023,
        "39",
        "btac836",
        "10.1093/bioinformatics/btac836",
        pubmed=36610989,
        issue="1",
    ),
    "pubmed:37999984": Reference(
        "fedorov2023idc",
        "Fedorov A, et al.",
        "National Cancer Institute Imaging Data Commons: "
        "Toward Transparency, Reproducibility, and Scalability in Imaging Artificial Intelligence.",
        "Radiographics",
        2023,
        "43",
        "e230180",
        "10.1148/rg.230180",
        pubmed=37999984,
        issue="12",
    ),
    "pubmed:23884657": Reference(
        "clark2013tcia",
        "Clark K, et al.",
        "The Cancer Imaging Archive (TCIA): maintaining and operating a public information repository.",
        "J Digit Imaging",
        2013,
        "26",
        "1045-57",
        "10.1007/s10278-013-9622-7",
        pubmed=23884657,
        issue="6",
    ),
    "pubmed:21452728": Reference(
        "armato2011lidc",
        "Armato SG 3rd, et al.",
        "The Lung Image Database Consortium (LIDC) and "
        "Image Database Resource Initiative (IDRI): a completed reference database of lung nodules "
        "on CT scans.",
        "Med Phys",
        2011,
        "38",
        "915-31",
        "10.1118/1.3528204",
        pubmed=21452728,
        issue="2",
    ),
    "pubmed:27991677": Reference(
        "hugo2017fourdlung",
        "Hugo GD, et al.",
        "A longitudinal four-dimensional computed tomography "
        "and cone beam computed tomography dataset for image-guided radiation therapy research in "
        "lung cancer.",
        "Med Phys",
        2017,
        "44",
        "762-771",
        "10.1002/mp.12059",
        pubmed=27991677,
        issue="2",
    ),
    "pubmed:33399506": Reference(
        "tsai2021ricord",
        "Tsai EB, et al.",
        "The RSNA International COVID-19 Open Radiology Database (RICORD).",
        "Radiology",
        2021,
        "299",
        "E204-E213",
        "10.1148/radiol.2021203957",
        pubmed=33399506,
        issue="1",
    ),
    "pubmed:30325352": Reference(
        "bakr2018radiogenomic",
        "Bakr S, et al.",
        "A radiogenomic dataset of non-small cell lung cancer.",
        "Sci Data",
        2018,
        "5",
        "180202",
        "10.1038/sdata.2018.202",
        pubmed=30325352,
    ),
    "pubmed:24892406": Reference(
        "aerts2014radiomics",
        "Aerts HJWL, et al.",
        "Decoding tumour phenotype by noninvasive imaging using a quantitative radiomics approach.",
        "Nat Commun",
        2014,
        "5",
        "4006",
        "10.1038/ncomms5006",
        pubmed=24892406,
    ),
    "pubmed:36038778": Reference(
        "vanguri2022mind",
        "Vanguri RS, et al.",
        "Multimodal integration of radiology, pathology and "
        "genomics for prediction of response to PD-(L)1 blockade in patients with non-small cell "
        "lung cancer.",
        "Nat Cancer",
        2022,
        "3",
        "1151-1164",
        "10.1038/s43018-022-00416-8",
        pubmed=36038778,
        issue="10",
    ),
    "pubmed:32649874": Reference(
        "gillette2020luad",
        "Gillette MA, et al.",
        "Proteogenomic Characterization Reveals Therapeutic Vulnerabilities in Lung Adenocarcinoma.",
        "Cell",
        2020,
        "182",
        "200-225.e35",
        "10.1016/j.cell.2020.06.013",
        pubmed=32649874,
        issue="1",
    ),
    "pubmed:34358469": Reference(
        "satpathy2021lscc",
        "Satpathy S, et al.",
        "A proteogenomic portrait of lung squamous cell carcinoma.",
        "Cell",
        2021,
        "184",
        "4348-4371.e40",
        "10.1016/j.cell.2021.07.016",
        pubmed=34358469,
        issue="16",
    ),
    # The CPTAC cohorts' proteogenomic papers, as their PDC studies name them; checked in PubMed on 2026-12-01.
    "pubmed:42286338": Reference(
        "chu2026aml",
        "Chu SA, et al.",
        "Integrated proteogenomic and metabolomic profiling of acute myeloid leukemias to identify molecular subtypes "
        "and associated therapy targets.",
        "Nat Cancer",
        2026,
        "7",
        "993-1015",
        "10.1038/s43018-026-01175-6",
        pubmed=42286338,
        issue="6",
    ),
    "pubmed:33212010": Reference(
        "krug2020brca",
        "Krug K, et al.",
        "Proteogenomic Landscape of Breast Cancer Tumorigenesis and Targeted Therapy.",
        "Cell",
        2020,
        "183",
        "1436-1456.e31",
        "10.1016/j.cell.2020.10.036",
        pubmed=33212010,
        issue="5",
    ),
    "pubmed:31675502": Reference(
        "clark2019ccrcc",
        "Clark DJ, et al.",
        "Integrated Proteogenomic Characterization of Clear Cell Renal Cell Carcinoma.",
        "Cell",
        2019,
        "179",
        "964-983.e31",
        "10.1016/j.cell.2019.10.007",
        pubmed=31675502,
        issue="4",
    ),
    "pubmed:31031003": Reference(
        "vasaikar2019coad",
        "Vasaikar S, et al.",
        "Proteogenomic Analysis of Human Colon Cancer Reveals New Therapeutic Opportunities.",
        "Cell",
        2019,
        "177",
        "1035-1049.e19",
        "10.1016/j.cell.2019.03.030",
        pubmed=31031003,
        issue="4",
    ),
    "pubmed:33577785": Reference(
        "wang2021gbm",
        "Wang LB, et al.",
        "Proteogenomic and metabolomic characterization of human glioblastoma.",
        "Cancer Cell",
        2021,
        "39",
        "509-528.e20",
        "10.1016/j.ccell.2021.01.006",
        pubmed=33577785,
        issue="4",
    ),
    "pubmed:33417831": Reference(
        "huang2021hnscc",
        "Huang C, et al.",
        "Proteogenomic insights into the biology and treatment of HPV-negative head and neck squamous cell carcinoma.",
        "Cancer Cell",
        2021,
        "39",
        "361-379.e16",
        "10.1016/j.ccell.2020.12.007",
        pubmed=33417831,
        issue="3",
    ),
    "pubmed:32529193": Reference(
        "mcdermott2020ov",
        "McDermott JE, et al.",
        "Proteogenomic Characterization of Ovarian HGSC Implicates Mitotic Kinases, Replication Stress in Observed "
        "Chromosomal Instability.",
        "Cell Rep Med",
        2020,
        "1",
        "100004",  # PubMed gives no pages: the article number its DOI ends in
        "10.1016/j.xcrm.2020.100004",
        pubmed=32529193,
        issue="1",
    ),
    "pubmed:34534465": Reference(
        "cao2021pda",
        "Cao L, et al.",
        "Proteogenomic characterization of pancreatic ductal adenocarcinoma.",
        "Cell",
        2021,
        "184",
        "5031-5052.e26",
        "10.1016/j.cell.2021.08.023",
        pubmed=34534465,
        issue="19",
    ),
    "pubmed:42013851": Reference(
        "wang2026stad",
        "Wang Y, et al.",
        "A 15-layer multi-omics analysis of gastric cancer ecotypes provides therapeutic insights.",
        "Cell Rep Med",
        2026,
        "7",
        "102756",
        "10.1016/j.xcrm.2026.102756",
        pubmed=42013851,
        issue="5",
    ),
    "pubmed:32059776": Reference(
        "dou2020ucec",
        "Dou Y, et al.",
        "Proteogenomic Characterization of Endometrial Carcinoma.",
        "Cell",
        2020,
        "180",
        "729-748.e26",
        "10.1016/j.cell.2020.01.026",
        pubmed=32059776,
        issue="4",
    ),
    "pubmed:27653561": Reference(
        "grossman2016gdc",
        "Grossman RL, et al.",
        "Toward a Shared Vision for Cancer Genomic Data.",
        "N Engl J Med",
        2016,
        "375",
        "1109-12",
        "10.1056/NEJMp1607591",
        pubmed=27653561,
        issue="12",
    ),
    "pubmed:23193258": Reference(
        "barrett2013geo",
        "Barrett T, et al.",
        "NCBI GEO: archive for functional genomics data sets--update.",
        "Nucleic Acids Res",
        2013,
        "41",
        "D991-5",
        "10.1093/nar/gks1193",
        pubmed=23193258,
        issue="Database issue",
    ),
    "pubmed:33129142": Reference(
        "draelos2021radchestct",
        "Draelos RL, Dov D, Mazurowski MA, Lo JY, Henao R, Rubin GD, Carin L.",
        "Machine-learning-based multiple abnormality prediction with large-scale chest computed tomography volumes.",
        "Med Image Anal",
        2021,
        "67",
        "101857",
        "10.1016/j.media.2020.101857",
        pubmed=33129142,
    ),
    "pubmed:39964271": Reference(
        "akinci2025totalsegmentatormri",
        "Akinci D'Antonoli T, et al.",
        "TotalSegmentator MRI: Robust Sequence-independent Segmentation of Multiple Anatomic Structures in MRI.",
        "Radiology",
        2025,
        "314",
        "e241613",
        "10.1148/radiol.241613",
        pubmed=39964271,
        issue="2",
    ),
    "pubmed:40665582": Reference(
        "thummerer2025synthrad",
        "Thummerer A, et al.",
        "SynthRAD2025 Grand Challenge dataset: Generating synthetic CTs for radiotherapy from head to abdomen.",
        "Med Phys",
        2025,
        "52",
        "e17981",
        "10.1002/mp.17981",
        pubmed=40665582,
        issue="7",
    ),
    "pubmed:41559108": Reference(
        "rojaspizarro2026recist",
        "Rojas-Pizarro R, et al.",
        "A CT Dataset with RECIST Measurements and Comprehensive Segmentation Masks for Tumors and Lymph Nodes.",
        "Sci Data",
        2026,
        "13",
        "270",
        "10.1038/s41597-026-06597-6",
        pubmed=41559108,
        issue="1",
    ),
    "pubmed:39441110": Reference(  # checked in PubMed on 2026-12-01
        "bartnik2024wawtace",
        "Bartnik K, et al.",
        "WAW-TACE: A Hepatocellular Carcinoma Multiphase CT Dataset with Segmentations, Radiomics Features, and "
        "Clinical Data.",
        "Radiol Artif Intell",
        2024,
        "6",
        "e240296",
        "10.1148/ryai.240296",
        pubmed=39441110,
        issue="6",
    ),
    "pubmed:33421920": Reference(  # checked in PubMed on 2026-12-01
        "kavur2021chaos",
        "Kavur AE, et al.",
        "CHAOS Challenge - combined (CT-MR) healthy abdominal organ segmentation.",
        "Med Image Anal",
        2021,
        "69",
        "101950",
        "10.1016/j.media.2020.101950",
        pubmed=33421920,
    ),
    "pubmed:24043740": Reference(  # checked in PubMed on 2026-12-08
        "machtay2013acrin6668",
        "Machtay M, et al.",
        "Prediction of survival by [18F]fluorodeoxyglucose positron emission tomography in patients with locally "
        "advanced non-small-cell lung cancer undergoing definitive chemoradiation therapy: results of the ACRIN "
        "6668/RTOG 0235 trial.",
        "J Clin Oncol",
        2013,
        "31",
        "3823-30",
        "10.1200/JCO.2012.47.5947",
        pubmed=24043740,
        issue="30",
    ),
    "pubmed:38321027": Reference(  # checked in PubMed on 2026-12-08
        "simpson2024crlm",
        "Simpson AL, et al.",
        "Preoperative CT and survival data for patients undergoing resection of colorectal liver metastases.",
        "Sci Data",
        2024,
        "11",
        "172",
        "10.1038/s41597-024-02981-2",
        pubmed=38321027,
        issue="1",
    ),
    "pubmed:30033447": Reference(  # checked in PubMed on 2026-12-08
        "saha2018duke",
        "Saha A, et al.",
        "A machine learning approach to radiogenomics of breast cancer: a study of 922 subjects and 529 DCE-MRI "
        "features.",
        "Br J Cancer",
        2018,
        "119",
        "508-516",
        "10.1038/s41416-018-0185-8",
        pubmed=30033447,
        issue="4",
    ),
    "pubmed:31858078": Reference(  # checked in PubMed on 2026-12-08 (article number e180021, from TCIA's record)
        "morshid2019hcctace",
        "Morshid A, et al.",
        "A machine learning model to predict hepatocellular carcinoma response to transcatheter arterial "
        "chemoembolization.",
        "Radiol Artif Intell",
        2019,
        "1",
        "e180021",
        "10.1148/ryai.2019180021",
        pubmed=31858078,
        issue="5",
    ),
    "pubmed:24770913": Reference(  # checked in PubMed on 2026-12-08
        "litjens2014prostatex",
        "Litjens G, Debats O, Barentsz J, Karssemeijer N, Huisman H.",
        "Computer-aided detection of prostate cancer in MRI.",
        "IEEE Trans Med Imaging",
        2014,
        "33",
        "1083-92",
        "10.1109/TMI.2014.2303821",
        pubmed=24770913,
        issue="5",
    ),
    "pubmed:25360603": Reference(  # checked in PubMed on 2026-12-08
        "li2015qinbreast",
        "Li X, et al.",
        "Multiparametric magnetic resonance imaging for predicting pathological response after the first cycle of "
        "neoadjuvant chemotherapy in breast cancer.",
        "Invest Radiol",
        2015,
        "50",
        "195-204",
        "10.1097/RLI.0000000000000100",
        pubmed=25360603,
        issue="4",
    ),
    "pubmed:28018939": Reference(  # checked in PubMed on 2026-12-08
        "armato2016lungx",
        "Armato SG, et al.",
        "LUNGx Challenge for computerized lung nodule classification.",
        "J Med Imaging (Bellingham)",
        2016,
        "3",
        "044506",
        "10.1117/1.JMI.3.4.044506",
        pubmed=28018939,
        issue="4",
    ),
    "pubmed:35906241": Reference(  # checked in PubMed on 2026-12-08
        "bakas2022upenngbm",
        "Bakas S, et al.",
        "The University of Pennsylvania glioblastoma (UPenn-GBM) cohort: advanced MRI, clinical, genomics, & "
        "radiomics.",
        "Sci Data",
        2022,
        "9",
        "453",
        "10.1038/s41597-022-01560-7",
        pubmed=35906241,
        issue="1",
    ),
    "pubmed:28386717": Reference(  # checked in PubMed on 2026-12-09
        "rusu2017lungfused",
        "Rusu M, Rajiah P, Gilkeson R, Yang M, Donatelli C, Thawani R, Jacono FJ, Linden P, Madabhushi A.",
        "Co-registration of pre-operative CT with ex vivo surgically excised ground glass nodules to define spatial "
        "extent of invasive adenocarcinoma on in vivo imaging: a proof-of-concept study.",
        "Eur Radiol",
        2017,
        "27",
        "4209-4217",
        "10.1007/s00330-017-4813-0",
        pubmed=28386717,
        issue="10",
    ),
    "pubmed:41513658": Reference(  # checked in PubMed on 2026-12-09
        "chadha2026brainmets",
        "Chadha S, Sritharan DV, Dolezal D, Chande S, Hager T, Bousabarah K, Aboian MS, Chiang V, Lin M, Nguyen DX, "
        "Aneja S.",
        "Matched MRI, Segmentations, and Histopathologic Images of Brain Metastases from Primary Lung Cancer.",
        "Sci Data",
        2026,
        "13",
        "40",
        "10.1038/s41597-025-06353-2",
        pubmed=41513658,
        issue="1",
    ),
    "10.1080/21681163.2022.2043778": Reference(
        "bouget2023mediastinal",
        "Bouget D, Pedersen A, Vanel J, Leira HO, Langø T.",
        "Mediastinal lymph nodes segmentation using 3D convolutional neural network ensembles and anatomical "
        "priors guiding.",
        "Computer Methods in Biomechanics and Biomedical Engineering: Imaging & Visualization",
        2023,
        "11",
        "44-58",
        "10.1080/21681163.2022.2043778",
        issue="1",
    ),
    "10.1016/j.neucom.2023.03.072": Reference(
        "ristea2023cytran",
        "Ristea N-C, Miron A-I, Savencu O, Georgescu M-I, Verga N, Khan FS, Ionescu RT.",
        "CyTran: A cycle-consistent transformer with multi-level consistency for non-contrast to contrast CT "
        "translation.",
        "Neurocomputing",
        2023,
        "538",
        "126211",
        "10.1016/j.neucom.2023.03.072",
    ),
}
IDC = "pubmed:37999984"
GGET = "pubmed:36610989"
TCIA = "pubmed:23884657"
GEO = "pubmed:23193258"
GDC = "pubmed:27653561"
TCIA_DOI = "10.7937/"
# the archive a companion source cites
COMPANION_ARCHIVES = {"geo": GEO, "gdc": GDC, "tcia_files": TCIA, "tcia_aspera": TCIA}


def archives(ds: Dataset) -> list[Reference]:
    """The archives a dataset comes from, to be cited with it (IDC; TCIA for collections with TCIA DOIs)."""
    out = []
    if ds.source == "idc":
        out.append(REFERENCES[IDC])
    if ds.source in ("tcia", "tcia_aspera") or any(d.lower().startswith(TCIA_DOI) for d in ds.dois):
        out.append(REFERENCES[TCIA])
    return out


def key(ref: int | str) -> str:
    """The REFERENCES key of a PubMed id (int) or a DOI (str)."""
    return f"pubmed:{ref}" if isinstance(ref, int) else ref


def papers(refs: tuple[int | str, ...]) -> list[Reference]:
    """References for PubMed ids (or DOIs) that radget has verified records for."""
    return [REFERENCES[key(r)] for r in refs if key(r) in REFERENCES]


def companion_refs(c: Companion) -> list[Reference]:
    """A companion's papers (by PubMed id or DOI) plus its archive's reference (GEO, GDC, TCIA)."""
    refs = papers((*c.papers, *c.dois))
    archive = COMPANION_ARCHIVES.get(c.source)
    if archive and REFERENCES[archive] not in refs:
        refs.append(REFERENCES[archive])
    return refs


def text(ds: Dataset) -> str:
    """Plain-text citation block for one dataset."""
    refs = papers((*ds.papers, *ds.dois))
    lines = [f"{ds.title} ({ds.dataset_id})", f"  Licence: {ds.licence}", f"  Cite: {ds.citation}"]
    lines += [f"  DOI: https://doi.org/{d}" for d in ds.dois]
    lines += [f"  Paper: {r.text()}" for r in refs if r.text().split(" doi:")[0] not in ds.citation]
    lines += [f"  Archive: {r.text()}" for r in archives(ds)]
    for c in ds.companions:
        lines += [
            f"  Companion {c.source}:{c.accession} ({c.title})",
            *([f"    Origin: {c.origin}"] if c.origin else []),
            f"    Licence: {c.licence}",
            f"    Cite: {c.citation}",
        ]
        lines += [f"    DOI: https://doi.org/{d}" for d in c.dois]
        archive = REFERENCES.get(COMPANION_ARCHIVES.get(c.source, ""))
        lines += [f"    Archive: {r.text()}" for r in companion_refs(c) if r == archive]
    return "\n".join(lines)


def bibtex(ds: Dataset) -> list[str]:
    """BibTeX entries of one dataset: its DOIs as @misc, then every verified paper and archive."""
    entries = []
    for k, d in enumerate(d for d in ds.dois if d not in {r.doi for r in REFERENCES.values()}):
        key = ds.dataset_id + ("" if k == 0 else str(k + 1))
        entries.append(bibtex_entry("misc", key, {"title": ds.title, "doi": d, "note": f"Licence: {ds.licence}"}))
    refs = papers((*ds.papers, *ds.dois)) + archives(ds) + [r for c in ds.companions for r in companion_refs(c)]
    return entries + [r.bibtex() for r in refs]


def unique(entries: list[str]) -> list[str]:
    """BibTeX entries with one entry per key, which BibTeX insists on.

    An entry that several datasets share is kept once. One that differs from an earlier entry of the same
    key (a dataset's second DOI is keyed <id>2, which may be another dataset's id) gets a key of its own.
    """
    by_key: dict[str, str] = {}
    for entry in dict.fromkeys(entries):
        kind, rest = entry.split("{", 1)
        first, fields = rest.split(",", 1)
        key, n = first, 2
        while key in by_key:
            key, n = f"{first}_{n}", n + 1
        by_key[key] = f"{kind}{{{key},{fields}"
    return list(by_key.values())


# radget itself, as in CITATION.cff (a test checks that the two agree).
AUTHOR = ("Book", "Abraham J.", "Book AJ.")
TITLE = "radget: efficient retrieval of public medical imaging datasets"
AFFILIATION = "Memorial Sloan Kettering Cancer Center, Advanced Computing and Oncology Lab"
URL = "https://github.com/SecondBook5/radget"
YEAR = "2026"  # of the version's release


def software_text() -> str:
    """Radget's own citation, in the style of the others."""
    from radget import __version__

    return f"{AUTHOR[2]} {TITLE} (version {__version__}). {AFFILIATION}. {YEAR}. {URL}"


def software(fmt: str = "text", acknowledge: bool = False) -> str:
    """The citation block of radget itself; with acknowledge, also the tool its design follows (gget)."""
    from radget import __version__

    gget = REFERENCES[GGET]
    if fmt == "bibtex":
        entry = bibtex_entry(
            "software",
            "radget",
            {
                "author": f"{AUTHOR[0]}, {AUTHOR[1]}",
                "title": TITLE,
                "year": YEAR,
                "version": __version__,
                "organization": AFFILIATION,
                "url": URL,
            },
        )
        return entry + (f"\n\n{gget.bibtex()}" if acknowledge else "")
    lines = ["radget (the software)", f"  Cite: {software_text()}"]
    if acknowledge:
        lines.append(f"  Acknowledgment: radget's design follows gget. {gget.text()}")
    return "\n".join(lines)


def cite(datasets: list[Dataset], fmt: str = "text") -> str:
    """Citations of several datasets, separated by blank lines, then radget's own.

    With no datasets: radget's citation and the acknowledgement of gget, whose design it follows.
    """
    if fmt not in ("text", "bibtex"):
        raise ConfigError("format must be text or bibtex")
    if fmt == "text":
        blocks = [text(ds) for ds in datasets]
    else:
        blocks = unique([entry for ds in datasets for entry in bibtex(ds)])
    return "\n\n".join([*blocks, software(fmt, acknowledge=not datasets)]) + "\n"
