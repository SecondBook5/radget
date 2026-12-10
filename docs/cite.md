> Python arguments are equivalent to long-option arguments (`--arg`), unless otherwise specified. Flags are True/False arguments in Python. The manual for any radget module can be called from the command line with `-h` / `--help`. Options shared by every module (`-o`, `--csv`, `-q`, `--root`, `--config`, ...) are shown with examples in [Common options](options.md).

# radget cite

Citations and licences of datasets, their companions and the archives they come from (IDC, TCIA, GEO, the GDC), followed by radget's own citation. With no dataset (or `radget`), radget's citation and the reference of gget, whose design radget follows. Every paper is cited from a record checked against PubMed (the Coltea paper, which PubMed does not index, against Crossref).\
Return format: text or BibTeX.

**Positional argument**\
`datasets`\
Registered dataset ids; none (or `radget`) for radget's own citation.

**Optional arguments**\
`-f` `--format`\
`text` (default) or `bibtex`.

`--config`\
Another registry file.

`-o` `--out`\
Path to a file the result is written to instead of standard out.\
Python: `out="path"`.

**Flags**\
`-q` `--quiet`\
Command line only. No progress information on stderr.\
Python: use `verbose=False`.

### Example

```bash
radget cite tcga_luad nsclc_radiogenomics --format bibtex -o refs.bib
radget cite                                   # radget itself (and gget, whose design it follows)
radget cite synthrad2025_train totalsegmentator_mri ct_lymph_nodes   # Zenodo datasets; the refined lymph node masks
```
```python
# Python
import radget

radget.cite(["tcga_luad", "nsclc_radiogenomics"], format="bibtex", out="refs.bib")
radget.cite()
```
&rarr; Returns for each dataset: its licence, citation, DOIs, papers, archives, and each companion's origin (manual companions), licence, citation and DOIs, then radget's citation (text); or BibTeX `@misc` entries for dataset DOIs, `@article` entries for papers and a `@software` entry for radget, each entry once however many of the datasets share it.

# References

If you use `radget cite` in a publication, please cite:

- Book AJ. radget: efficient retrieval of public medical imaging datasets (version 0.2.0). https://github.com/SecondBook5/radget

and the datasets you used (`radget cite <dataset>`).
