> Python arguments are equivalent to long-option arguments (`--arg`), unless otherwise specified. Flags are True/False arguments in Python. The manual for any radget module can be called from the command line with `-h` / `--help`. Options shared by every module (`-o`, `--csv`, `-q`, `--root`, `--config`, ...) are shown with examples in [Common options](options.md).

# radget geo

A GEO series: title, type, platforms, sample count, and its series matrix and supplementary files with sizes, from GEO's accession display (text form) and its HTTPS download site. With `--download`, the files are fetched into `companions/geo/<GSE>/` from NCBI's download host only, redirects included, and their sha256 recorded (GEO publishes no checksums). Each sample's imaging PatientID is read from a sample field (`--link-field`, optionally through `--link-pattern`) into `cases.csv` for the link table. Registered companions (GSE103584, GSE58661) carry these settings in the registry.\
Return format: JSON (command line) or data frame/CSV (Python).

**Positional argument**\
`accession`\
A GEO series accession, e.g. `GSE103584`: `GSE` followed by digits. Any series works, registered in radget or not. A sample (`GSM`), dataset (`GDS`) or platform (`GPL`) accession is refused: name the series it belongs to.

**Optional arguments**\
`--link-field`\
Sample field holding the imaging PatientID (default `title`); `supplementary_file` matches every supplementary file field.

`--link-pattern`\
A regex with one group that extracts the PatientID from that field, e.g. `_([A-Za-z0-9-]+)\.CEL\.gz$`.

`--dataset-id`\
Folder name under the root for `--download` (lower-case letters, digits and `_`). The id of a registered dataset is refused (use [`radget download`](download.md)), and so is a folder that already holds another series.

`--root`\
Cohort root (default: `RADGET_ROOT`, else the registry's).

`-o` `--out`\
Path to a file the result is written to instead of standard out.\
Python: `out="path"`.

**Flags**\
`-d` `--download`\
Fetch into the standard layout instead of only listing: builds a manifest (or reuses the existing one, unless it was built for another selection: it is then rebuilt, and what is already downloaded stays), downloads, and verifies. The dataset folder is `<root>/<source>_<accession>/` unless `--dataset-id` names another.

`-csv` `--csv`\
Command line only. Returns results in CSV format.\
Python: use `json=True` to return a list of dicts instead of a DataFrame.

`-q` `--quiet`\
Command line only. No progress information on stderr.\
Python: use `verbose=False`.

### Examples

```bash
radget geo GSE58661
radget download nsclc_radiomics_genomics --companions --no-images
radget geo GSE58661 --download --link-field supplementary_file --link-pattern '_([A-Za-z0-9-]+)\.CEL\.gz$' --dataset-id lung3_geo
```
```python
# Python
import radget

radget.geo("GSE58661")
radget.download("nsclc_radiomics_genomics", companions=True, images=False)
radget.geo(
    "GSE58661",
    download=True,
    link_field="supplementary_file",
    link_pattern=r"_([A-Za-z0-9-]+)\.CEL\.gz$",
    dataset_id="lung3_geo",
)
```
&rarr; Returns one row per file: `accession`, `title`, `type`, `platforms`, `samples`, `pubmed`, `folder`, `file`, `bytes`.

# References

If you use `radget geo` in a publication, please cite:

- Book AJ. radget: efficient retrieval of public medical imaging datasets (version 0.2.0). https://github.com/SecondBook5/radget
- Barrett T, et al. NCBI GEO: archive for functional genomics data sets--update. Nucleic Acids Res. 2013;41(Database issue):D991-5. doi:10.1093/nar/gks1193. PMID: 23193258.

and the datasets you used (`radget cite <dataset>`).
