# Recorded PubMed and iCite answers

Answers of NCBI E-utilities and NIH iCite, recorded on 2026-11-17 for the offline tests of `radget catalog mine`
(`tests/test_pubmed.py`, `tests/test_mine.py`) and trimmed to the fields radget reads.

| File | Request | Trimmed |
|---|---|---|
| `esearch.json` | `esearch.fcgi?db=pubmed&retmode=json` for `(<the catalog's query>) AND (<five PubMed ids>[pmid] OR ...)` | `translationset` and `querytranslation` left out |
| `icite.json` | `icite.od.nih.gov/api/pubs?fl=pmid,year,citation_count` for the four ids not in the catalog | none (iCite does not know the two 2026 papers yet) |
| `efetch.xml` | `efetch.fcgi?db=pubmed&retmode=xml` for the three papers that pass the citation filter | each abstract cut to one sentence; affiliations, identifiers, grants, references, history and every element radget does not read left out |
| `efetch_catalog_rows.xml` | the same, for three rows of the bundled catalog (MIMIC-CXR, LoDoPaB-CT, a 250 µm T1-weighted brain MRI dataset) | abstracts whole; the same elements left out |

The five papers of the search: one the catalog already has (MIMIC-CXR), one with too few citations (CHIASM, 2021),
one with enough (a speech production real-time MRI dataset, 2021) and two from 2026 (an in vivo dynamic volumetric
MRI dataset; a field-free line magnetic particle imaging dataset, whose abstract names its GitHub repository).

Titles, author names, journals and MeSH terms are PubMed's bibliographic data. The abstracts are those of
*Scientific Data* papers (CC BY 4.0), except one sentence of the magnetic particle imaging paper (*Medical Physics*).
