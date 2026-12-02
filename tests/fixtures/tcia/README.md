# Recorded answers of TCIA's site API

Answers of The Cancer Imaging Archive's site API (`https://www.cancerimagingarchive.net/api/v1`), recorded on
2026-12-01 for the offline tests of the `tcia_files` source (`tests/sources/test_tcia_files.py`) and trimmed to
the fields radget reads.

| File | Request | Trimmed |
|---|---|---|
| `collections.json` | `collections?slug=<slug>&_fields=id,slug,collection_short_title,collection_doi,collection_downloads,subjects,date_updated,version_number` for `cptac-aml`, `cptac-gbm`, `tcga-kirc` | none; the three answers joined into one list |
| `analysis_results.json` | `analysis-results?slug=<slug>&_fields=id,slug,result_short_title,result_doi,result_downloads,subjects,date_updated,version_number` for `cptac-ccrcc-tumor-annotations`, `tcga-kirc-radiogenomics` | none; the two answers joined into one list |
| `downloads.json` | `downloads?include=<the nine download ids of those pages>&per_page=100&_fields=id,slug,download_title,download_type,download_access,data_license,download_file,download_url,download_size,download_size_unit,download_requirements,date_updated` | `download_file` cut down to `ID` and `guid`; the query of each Aspera `download_url` (the package token) left out |
| `media.json` | `https://www.cancerimagingarchive.net/api/wp/v2/media/<ID>?_fields=id,source_url` for each of the seven attachments | kept as `{"<ID>": "<source_url>"}` |

Together the five pages hold every kind of download the source tells apart: public files on TCIA's uploads
folder (a spreadsheet of CPTAC-AML, the annotation metadata of CPTAC-CCRCC-Tumor-Annotations, the table of
TCGA-KIRC-Radiogenomics), DICOM series lists (`.tcia`), IBM Aspera packages, and one Limited download
(CPTAC-GBM's radiology). Two records carry a list as `download_type`. The tests change copies of these
records to make the cases the live pages did not show that day: an attachment on another host, a file without
a size, a redirect to another host, a licence that needs a confirmation, a page that gained or lost a file.

The file contents the tests serve are made up; no file of TCIA is stored here.
