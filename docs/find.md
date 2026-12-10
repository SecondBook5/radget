> Python arguments are equivalent to long-option arguments (`--arg`), unless otherwise specified. Flags are True/False arguments in Python. The manual for any radget module can be called from the command line with `-h` / `--help`. Options shared by every module (`-o`, `--csv`, `-q`, `--root`, `--config`, ...) are shown with examples in [Common options](options.md).

# radget find

Find which collections of the NCI Imaging Data Commons (IDC) hold annotations of a structure, with counts of patients and series, and the command that fetches them. [`radget search`](search.md) asks which datasets exist and only knows what each says about itself; `radget find` looks inside the annotations IDC publishes (about 160 collections, not only the datasets radget registers), so "pediatric CT with hand-drawn thymus contours" needs no collection name. It reads plain English, filters by how the annotation was made, the age and sex of the patients, contrast and the modality of the images, and prints only counts: no patient, study or series identifier.\
The first run downloads IDC's three annotation tables (about 8 MB, from the pinned idc-index-data release); later runs are offline. In a fresh process a search for a structure takes under a second and about 300 MB of memory; one with `--contrast`, or over every lesion or every annotation, up to about 1.5 s and 600 MB. [`radget setup idc --check`](setup.md) reports whether they are cached.\
Return format: JSON (command line) or data frame/CSV (Python).

**Positional argument**\
`words`\
Structure names or plain English, e.g. `thymus` or `"pediatric CT with hand-drawn thymus contours"`. Optional: a filter alone (`-m CT --age-max 17`) searches every annotation. Words are read as described in [How words are read](#how-words-are-read); a word radget does not understand stops the search and is named, never dropped. With `--exact` each argument is one phrase, so a phrase of several words must be quoted: `--exact "lower lobe"`.

**Optional arguments**\
`-m` `--modality`\
The modality of the annotated images (not of the annotation): CT, MR (or MRI), PT (or PET), X-ray (XRAY, X-RAY, CR, DX), US, NM, SM, in any case. Any other value, SEG and RTSTRUCT included, stops the search and names these.

`--method`\
How the annotation was made: `manual`, `semiautomatic` or `automatic`. IDC records the method for the annotation series, not for each structure (see [What the counts mean](#what-the-counts-mean)).

`--age-min`\
Patients at least this many years old (inclusive; may be fractional). Patients with no usable age are left out and counted.

`--age-max`\
Patients at most this many years old (inclusive).

`--sex`\
`F` or `M`.

`--collection`\
Only these IDC collections, e.g. `pediatric_ct_seg`, matched ignoring case and reading dashes and spaces as underscores (`Pediatric-CT-SEG`, as TCIA spells it, is `pediatric_ct_seg`). A value that names no IDC collection stops the search and names the closest ids. It takes several values, so give the words before it: a word after it would be taken as a collection, and the error says so.\
Python: `collection="pediatric_ct_seg"` or a list.

`-ao` `--andor`\
`or` (default): any of the words matches. `and`: every word matches within the same annotation series. A structure word with a lesion word ("liver tumour") always means the lesions in that structure.

`-l` `--limit`\
At most this many rows (those with the most patients).

`--config`\
Another registry file, which decides which collections count as registered.

`-o` `--out`\
Path to a file the result is written to instead of standard out.\
Python: `out="path"`.

**Flags**\
`--contrast`\
Only images whose series records a contrast agent or route in IDC. A series whose record says only none (`NONE`, `No`, `W/O IV CONTRAST`, `C-`, as IDC v25 writes it) does not count, nor does an image with no record; either may still have been taken with contrast.\
Python: `contrast=True`.

`--registered`\
Only collections radget registers, so that every row can be fetched with `radget download`.\
Python: `registered=True`.

`--exact`\
Match the words as text inside IDC's own terms, case-insensitive and verbatim, with no synonyms, no near misses and no reading of organ or kind, over every term, reviewed or not. `--exact LIVER` finds `Liver`, `1 - LIVER - 1` and `1 - LIVER - 1 - SEED POINT`, each shown as IDC spells it. It is how a term no one has reviewed is reached.\
Python: `exact=True`.

`-csv` `--csv`\
Command line only. Returns results in CSV format (the matched terms joined with `;`).\
Python: use `json=True` to return a list of dicts instead of a DataFrame.

`-q` `--quiet`\
Command line only. No progress information on stderr (the count of matches). How the words were read (`understood:`) and the caveats (`note:`) qualify the counts, so they always print on stderr, with or without `-q`; stdout carries only the rows.\
Python: use `verbose=False` (those lines still print).

### Examples

```bash
radget find "pediatric CT with hand-drawn thymus contours"        # plain English; IDC v25: two rows, below
radget find liver tumour -m CT --method manual -ao and            # manual lesions in the liver, on CT
radget find kidney --age-min 18 --sex F --contrast -l 10          # adult women, images with contrast agent
radget find thymus --age-max 17 --registered                      # only what radget download can fetch
radget find nodule --collection lidc_idri pediatric_ct_seg        # only these collections
radget find --exact "lower lobe" --csv -o lobes.csv               # IDC's own terms, one quoted phrase
```
```python
# Python
import radget

radget.find("pediatric CT with hand-drawn thymus contours")
radget.find(["liver", "tumour"], modality="CT", method="manual", andor="and")
radget.find("kidney", age_min=18, sex="F", contrast=True, limit=10)
radget.find("thymus", age_max=17, registered=True)
radget.find("nodule", collection=["lidc_idri", "pediatric_ct_seg"])
radget.find("lower lobe", exact=True, out="lobes.csv")
```
&rarr; Returns one row per collection, analysis result, annotation kind, method and image modality, the one with the most patients first:

| Column | Meaning |
|---|---|
| `collection_id` | The IDC collection. |
| `analysis_result_id` | The IDC analysis result the annotations belong to; empty for the collection's own. |
| `annotation` | `SEG` or `RTSTRUCT`. |
| `method` | `manual`, `semiautomatic`, `automatic`, a combination such as `automatic, manual`, or `unknown`. |
| `image_modality` | The modality of the annotated images. |
| `matched_terms` | The IDC terms that matched, as IDC spells them. |
| `patients`, `annotation_series`, `image_series` | Counts of the patients, annotation series and annotated image series that passed every filter. |
| `gb` | The size in GB of those annotations plus the images they annotate, each counted once. |
| `age_unknown` | With an age filter only: the row's patients with no usable age on any series that passed the other filters, who are not in `patients`. |
| `licence` | The licence of the annotations and of the images. |
| `radget_dataset`, `radget_groups` | The registered dataset and the groups that fetch these series, annotations first; empty when radget does not register the collection (or has no group for the series). |
| `fetch` | The commands that fetch them: `radget manifest <dataset> -g <groups> && radget download <dataset>` for a registered dataset (if it has a manifest already, the first command stops there: `radget download <dataset>` fetches what that manifest lists, and `--force` would replace it with one of these groups only), otherwise `radget idc <collection> --download -g <groups>` (which asks for `--accept-licence` when a licence is not CC BY); for an analysis result of an unregistered collection it says to register the collection first. |

Stderr says how the words were read, then the caveats that apply, then the count; stdout carries only the rows. The first two always print, whatever `-q` says, because they are part of the answer. The first example, on IDC v25, prints on stderr:

```
understood: age <= 17 · image modality CT · method manual · structure thymus gland
note: RTSTRUCT counts are structure sets that name the structure; some may hold no contour for it.
note: the method is recorded for the annotation series (the SEG or the structure set), not for each structure; series that do not say are unknown, never counted as manual.
note: age filter: 2 patients in 1 collection have no usable age (missing, or recorded as zero) and were left out
2 matches
```

and returns these rows, among the columns above:

| `collection_id` | `annotation` | `method` | `image_modality` | `matched_terms` | `patients` | `radget_dataset` | `fetch` |
|---|---|---|---|---|---|---|---|
| `pediatric_ct_seg` | RTSTRUCT | manual | CT | `["Thymus"]` | 315 | `pediatric_ct_seg` | `radget manifest pediatric_ct_seg -g rtstruct,ct && radget download pediatric_ct_seg` |
| `pediatric_ct_seg` | RTSTRUCT | automatic, manual | CT | `["Thymus"]` | 41 | `pediatric_ct_seg` | the same |

Without the age word, 358 patients of Pediatric-CT-SEG have a structure set that names Thymus (317 in sets marked manual, 41 in sets marked automatic and manual). The 2 left out above have the age `000Y`, which IDC records where the age was removed and radget reads as unknown, not as a newborn.

# What the counts mean

- **A name is not a contour.** An RTSTRUCT count is the structure sets that name the structure; some may hold no contour for it. In Pediatric-CT-SEG, 358 structure sets name Thymus, while the collection's description says thymus is contoured in 169.
- **The method belongs to the series.** IDC records how an annotation was made for the SEG or the structure set, not for each structure. A series that lists both manual and automatic matches `--method manual` and is shown as `automatic, manual`. A series that does not say is `unknown` and is never counted as manual; most structure sets do not say.
- **A lesion and its site are paired in the series.** IDC lists a SEG's segment types and anatomic regions as two separate lists, so "liver tumour" finds SEG series that hold a lesion segment and the liver as a region, which is not proof that they are the same segment.
- **Contrast is what the series records, and the record can be wrong.** `--contrast` keeps images whose series records a contrast agent or route in IDC, leaving out those with no record and those whose record says only none. Neither is proof of no contrast: in IDC v25, 692 series record only none (`NONE`, `W/O IV CONTRAST`, `C-`), among them the arterial-phase CTs of 22 patients of `c4kc_kits`, so `radget find kidney --contrast` counts 166 of its 210 patients with arterial-phase kidney masks: of the other 44, 22 record none and 22 have no record. A series that records `No` with the route `IV` counts: in v25 most of those are dynamic contrast-enhanced breast MR series and their maps.
- **An age filter leaves out patients with no usable age** (missing, or recorded as zero, as IDC does for adult trials and phantoms). Each row's `age_unknown` and the last note say how many; the note counts every collection, rows that vanished included.
- **Counts only.** Results are counts per collection; to get the data, run the `fetch` command, which fetches the collection's groups, not only the matched series.

# How words are read

A small reader with no language model reads the words; its word lists and its table of IDC's terms are reviewed by a person and shipped with radget, so the same words give the same answer every run. The first line on stderr (`understood:`) says what each word became.

- **Filters.** Age words (`pediatric`, `child`, `children`: 17 years or younger; `infant`: 2 or younger; `adult`: 18 or older), method words (`manual`, `hand-drawn`, `expert`; `semi-automatic`; `automatic`, `AI`, `model`), sex words (`women`, `female`; `men`, `male`; `girls` and `boys` also mean 17 or younger), `contrast`, and modalities (`CT`, `CTs`, `MRI`, `PET`, `pet scan`, `ultrasound`, `x-ray`, ...) set the same filters as the options. These words are read only as listed, plurals included (`adults`, `tumours`): "ais" is not read as "AI", "pets" is not read as PET, and the everyday word "us" is not read as a modality (say `ultrasound`, or give `-m US`). An option you give explicitly wins over a word that says otherwise, and a note says so; a word and `-m` that name the same modality (`mri` and `-m MR`) are one. Words that name two different modalities, methods, sexes or age bounds stop the search, as do an empty age range and a search with neither a structure nor a filter.
- **Filler.** `contour`, `mask`, `segmentation`, `annotation`, `with`, `of`, `scans`, `images` and the like filter nothing; the `annotation` column shows whether the series is a SEG or an RTSTRUCT.
- **Structures.** Every other word or phrase (the longest first, so `lower lobe of lung` stays one structure) is looked up among the synonyms of the reviewed terms, with British and American spellings and plurals. IDC's terms name structures on two axes, and radget's table records both: the **organ** a term belongs to or lies in, and its **kind** (organ or part of one; lesion; target volume; point or marker; phantom or other).
  - An organ word (`liver`, `kidney`, `lung`) matches terms of kind organ-or-part whose organ it is: `Liver`, `Kidney Left`, `Lung-Left`, `Upper lobe of lung`. It does not match lesions in that organ, points or target volumes named after it.
  - A lesion word (`tumour`, `lesion`, `cancer`, `neoplasm`, `metastasis`) matches terms of kind lesion: `Neoplasm`, `Mass`, `Lesion`, `Nodule`, `GTV_Mass`, `1 - LIVER - 1`. A specific lesion word (`nodule`, `mass`) matches only its own structure.
  - A histology word (`carcinoma`, `adenocarcinoma`, `sarcoma`, `lymphoma`) is read as a lesion word, with a note, because IDC's annotation tables do not record what kind of tumour a lesion is: `lung carcinoma` finds every lesion in the lung. Alone it would list every lesion, so it stops the search and asks where (`lung tumour`).
  - Together (`liver tumour`) they match lesions whose organ is the liver: `1 - LIVER - 1`, `LIVER - 2`, and SEG series whose segment type is a lesion and whose anatomic region is the liver. A SEG's anatomic region counts only as the site of a lesion, never as an organ match, so `kidney` does not return tumour-only masks located in the kidney. A structure that IDC names only as such a region (`neck`, `groin`) stops the search when used alone, and asks for a lesion word (`neck tumour`).
  - Several words that name different things match any of them (`-ao or`) or all of them in the same annotation series (`-ao and`).
- **Words with several meanings.** A word that names more than one thing (`cervical`: the cervix, the neck, the cervical spine or the cervical lymph nodes) stops the search (as does a near miss of it, such as `cervicle`) with an error that lists its meanings, each with the words that search for it (`cervix`, `neck tumour`, ...), or says that radget's reviewed table has no structure for it. A phrase that IDC records under another name says where (`renal vein`: IDC records it under the veins, so try `vein tumour`).
- **Near misses.** If nothing matches exactly, the closest synonym or lesion word is used and reported as such (`thymous → Thymus Gland (near miss)`, `tumoru → tumor (near miss)`). A word that matches nothing stops the search with an error that names it and the closest terms.
- **What plain words never reach.** Plain words reach only reviewed terms of kind organ or lesion. Points and markers (`... - SEED POINT`), target volumes other than gross tumour volumes, phantoms, names that are not anatomy, and terms nobody has reviewed (`Lt Parotid`) are never reached by plain words, nor offered as suggestions; use `--exact` to find them by their own text (`--exact parotid`). Gross tumour volumes are lesions in radget's reviewed table, so `tumour` and `gtv` reach them (`GTV_Mass`).

# References

If you use `radget find` in a publication, please cite:

- Book AJ. radget: efficient retrieval of public medical imaging datasets (version 0.2.0). https://github.com/SecondBook5/radget
- The NCI Imaging Data Commons, whose annotation tables (IDC v25, idc-index-data 25.0.5) `radget find` searches: Fedorov A, et al. National Cancer Institute Imaging Data Commons: Toward Transparency, Reproducibility, and Scalability in Imaging Artificial Intelligence. *Radiographics*. 2023;43(12):e230180. doi:10.1148/rg.230180. PMID: 37999984.
- The NCI Thesaurus, release 26.11e, from which radget's term table is derived: Sioutos N, de Coronado S, Haber MW, Hartel FW, Shaiu WL, Wright LW. NCI Thesaurus: a semantic model integrating cancer-related clinical and molecular information. *J Biomed Inform*. 2007;40(1):30-43. doi:10.1016/j.jbi.2006.02.013. PMID: 16697710. The NCI Thesaurus is produced by the Enterprise Vocabulary Services group of the Center for Biomedical Informatics and Information Technology, National Cancer Institute, and released under the Creative Commons Attribution 4.0 International licence (CC BY 4.0; [terms of use](https://evs.nci.nih.gov/ftp1/NCI_Thesaurus/ThesaurusTermsofUse.htm)). radget's term table is derived from it; the table is not the NCI Thesaurus, and the National Cancer Institute does not endorse it (see `NOTICE`).

and the datasets you used (`radget cite <dataset>`).
