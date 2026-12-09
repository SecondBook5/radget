# A recorded excerpt of the NCI Thesaurus

`Thesaurus_excerpt.txt` holds 16 whole lines, unedited and in the file's order, of `Thesaurus.txt` from
`Thesaurus_26.11e.FLAT.zip`, the NCI Thesaurus release 26.11e (editing completed 2026-11-30), downloaded on
2026-12-08 from https://evs.nci.nih.gov/ftp1/NCI_Thesaurus/ (zip sha256
`46a815e9c219c359a9389f4e3fcd65b8feedd44cce1858a676fbcb3baf035502`, 17,226,208 bytes). It is the NCI Thesaurus
for the offline tests of `radget terms draft` (`tests/test_ncit.py`, `tests/test_termdraft.py`).

The lines: the concepts the tests name (Thymus Gland C12433, Liver C12392, Left Lobe of the Liver C32965,
Neoplasm C3262, Mass C34808 and C43246, Parotid Gland C12427), and distractors: the mouse thymus C22553 with the
concepts up to its root, Experimental Organism Anatomical Concept C22188 (C22551, C22164); Liver Flavor C73399; a
retired concept, Murine Liver C23327; Menogaril C1389, which has three semantic types; and two concepts with
short synonyms, Pathologic Stage 0 Gastric Cancer AJCC v8 C133654 ("0") and Left Thigh C105632 ("LT").

The fields are tab-separated (code, concept IRI, parents, synonyms, definition, display name, concept status,
semantic type, concept in subset), with several entries in one field separated by `|`; a line whose last fields
are empty ends in tabs.

The NCI Thesaurus is produced by the Enterprise Vocabulary Services of the National Cancer Institute and released
under the Creative Commons Attribution 4.0 International licence (CC BY 4.0;
https://evs.nci.nih.gov/ftp1/NCI_Thesaurus/ThesaurusTermsofUse.htm). NCI Thesaurus is a trademark of the NCI.
