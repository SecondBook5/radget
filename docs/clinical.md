> Python arguments are equivalent to long-option arguments (`--arg`), unless otherwise specified. Flags are True/False arguments in Python. The manual for any radget module can be called from the command line with `-h` / `--help`. Options shared by every module (`-o`, `--csv`, `-q`, `--root`, `--config`, ...) are shown with examples in [Common options](options.md).

# radget clinical

Make a dataset's clinical folder: its clinical tables under the names their source gave them, archives extracted, in a folder of their own beside the downloads. A download keeps every file under an object id, archives still packed (`companions/tcia_files/<page>/clinical_data/7f/<object id>/<object id>.zip`): right for storage, wrong for opening. So `radget download <dataset> --companions` ends by making the folder, and `radget download nlst --extras` does the same for NLST's clinical package; this command makes it for a download from before that existed, makes it again, or checks it. A dataset that a source command downloaded (such as `radget tcia <page> --files --download` or `radget gdc <project> --download`) is not registered, and this command takes registered datasets only: its download makes the folder too, and running that download again makes the folder again once it is out of date, as its messages and `README.txt` say. The downloads stay exactly as they are (nothing in `images/`, `companions/` or `manifests/` is changed, moved or renamed): the folder holds copies, and it is rebuilt, never edited. A file goes into it only after its download matches its checksum, and the copy of a single file is checked against the checksum again (an archive's members, against their CRCs).

Which files count (below) and where the folder goes depend on the dataset and its layout. A dataset with no clinical file has no folder, and the command says so; if radget built one earlier, from files that the dataset no longer counts as clinical, it says that the folder is stale and leaves it as it is. One that has some gets `README.txt` for people, `CLINICAL.json` for programs (what each file is, where it came from and its checksum), and the files themselves. A second run finds the folder current and writes nothing; `--force` builds it again. A file that cannot be placed (not downloaded yet, damaged, an archive that is refused) is left out with the reason, and the others are placed. Inner names of archives can carry identifiers, so messages and `README.txt` never name one; the names go only to the private `CLINICAL.json` and to the `UNPACKED.json` of each extracted archive.\
Return format: JSON. Exit status 1 if a file was left out, 2 if radget refuses (below). The exit status of a download is never changed by this step.

**Positional argument**\
`dataset`\
A registered dataset id.

**Optional arguments**\
`--release`\
Accepted so that the options match those of the other modules, but refused: the folder is always built from the newest manifest of each companion source, so that it is never made from some sources' files only.

`--root`\
Cohort root. Default: `RADGET_ROOT`, else `[defaults] root` in the registry.

`--data-root`\
Images folder instead of the layout's: the folder the download used, when it used one (`IDC_DATA` of the Slurm wrappers). Only NLST's clinical package depends on it, which lies in `tcia/files/` beside the images folder.

`--manifest-root`\
Manifests folder instead of the layout's, where the companions' manifests are read (`IDC_MANIFEST_ROOT` of the Slurm wrappers).

`--config`\
Another registry file.

`-o` `--out`\
Path to a file the result is written to instead of standard out.\
Python: `out="path"`.

**Flags**\
`--force`\
Build the folder again even when it is current. A folder that radget did not make is still never removed (below).\
Python: `force=True`.

`-q` `--quiet`\
Command line only. No progress information on stderr.\
Python: use `verbose=False`.

### Examples

```bash
radget clinical acrin_nsclc_fdg_pet                  # make the folder, or say that it is current
radget clinical tcga_luad --force                    # make it again, even when it is current
radget clinical nlst                                 # NLST in its legacy layout, after radget download nlst --extras
radget clinical nsclc_radiomics --root ~/cohorts -o clinical.json
radget clinical tcga_luad --manifest-root /staging/tcga_luad/manifests   # the manifests folder the download used
```

On a cluster, run it as a short job with the folders the download used (`IDC_DATA`, `IDC_MANIFEST_ROOT` if you set them), from the checkout:

```bash
REPO="$PWD"; source config.sh      # RADGET runs this checkout's radget with the env's Python
srun -p cpushort --time=01:00:00 --mem=8G "${RADGET[@]}" clinical tcga_luad \
  ${IDC_DATA:+--data-root "$IDC_DATA"} ${IDC_MANIFEST_ROOT:+--manifest-root "$IDC_MANIFEST_ROOT"}
```
```python
# Python
import radget

radget.clinical("acrin_nsclc_fdg_pet")
radget.clinical("tcga_luad", force=True)
```
&rarr; Returns `dataset`, `folder` (its path), `state` (`built`, `current`, or `none` when the dataset has no clinical file), `placed` (how many files were placed), `left_out` (a list of `name`, `source` and `reason`, one for each file left out) and `passed` (false when any file was left out). The name of a file left out is its published name, never a member of an archive.\
&rarr; At the end of a download the same result is under `companions.clinical` (`--companions`) or `extras.clinical` (`--extras`), or `{"error": ...}` there when the step could not run; the download's own result and exit status are as they would be without it.

### Which files count

A downloaded file is a clinical file when:

- **A TCIA page's file** (`tcia_files`): TCIA types the download as Clinical Data (the group folder is `clinical_data`, `clinical_data_other`, and so on). TCIA's other types are not clinical: annotation files of the same page (LIDC's XML, AIM files, nodule counts) stay where they were downloaded.
- **A GDC clinical supplement**: a project's table, which is a `.txt` file (any case of the suffix) whose name holds no TCGA or TARGET case barcode. The per-patient files carry a barcode in their names and are never included; the tables hold the same data.
- **NLST's clinical package**: `package-nlst-780.2021-05-28.zip`, which `radget download nlst --extras` fetches (the registry's `[datasets.nlst.extras] clinical`). Only the legacy layout has it ([NLST](nlst.md)).
- **Any file the registry names**, and then only those. A companion's registry entry may say `clinical = ["<name or glob>", ...]`, or `clinical = []` for none. It replaces the rule of the source for that companion; names are case-sensitive and have no folder, and a glob is `*`, `?` or `[...]`. Where the companion pins its files (`files` of a `tcia_files` companion, `file_name` of a `manual` one), each entry must be one of the pinned names or match one, or radget refuses the registry file; a `tcia_aspera` companion pins no file name, so nothing is checked there. Put such an entry in a registry file of your own and give it with `--config`.

```toml
clinical = ["*.csv", "key.xlsx"]   # these files of the companion and only these
clinical = []                      # none of its files
```

The files of any other source (GEO, PDC, IBM Aspera packages, manual imports) are not clinical unless the registry names them. Whatever the rule, a source whose file names can carry identifiers (the GDC, the PDC, GEO and IBM Aspera packages) never gives a file whose name holds a case barcode, the registry's names included.

### Where the folder goes

The layout names it (the key `clinical` in `layout.toml`), so a site decides ([layout](layout.md)). `radget info <dataset>` shows it under `paths`.

| Layout | Folder |
|---|---|
| standard | `<root>/<dataset>/clinical/` |
| cohort store (`cohort_store`, `cohort_store_files`) | `<root>/<dataset>/clinical/`, in the cohort folder, beside `dicoms/` or `original_files/` |
| legacy NLST | `<root>/nlst/clinical/` |

### What the folder holds

```
clinical/
├── README.txt                  what this is, and one entry for each file placed or left out
├── CLINICAL.json               the same for programs (private: owner only, mode 400)
├── <published name>            a file, copied
└── <published name, no .zip>/  an archive, extracted (its UNPACKED.json inside)
```

- **Files** are copied, never linked (a link breaks when a folder is moved), under the name the source published. Everything radget writes there is read-only.
- **Archives** are extracted as [`radget unpack`](unpack.md) does it: every member is checked before anything is written, and an unsafe or damaged archive is refused whole. An archive named `X.zip` goes into the folder `X/`. A member that is itself a ZIP archive is extracted in turn, into a folder beside it named after it, and the archive stays; the top archive is level 1 and three levels are opened, so one that nests deeper is refused. A nested `<stem>.<ext>.zip` (`canc.csv.zip`) that holds a single file becomes that file, `<stem>.<ext>`, beside the zip. NLST's package is three levels deep: an archive that holds an archive whose tables are each zipped again.
- **Archivers' leftovers** are not data and are not written: any `__MACOSX/` folder, files named `.DS_Store`, `Thumbs.db` or `desktop.ini`, and AppleDouble files, whose names start with `._` (macOS adds one beside a file it writes to a disk that cannot keep the file's extra data).
- **Names** are the source's. Two names that macOS or Windows would take for one file (they differ only in case, or in how an accent is written) clash, and so do a file `X` and an archive `X.zip`: the second is left out and the reason says which name it clashes with. `README.txt` and `CLINICAL.json` take their names first.
- **`README.txt`** says what the folder is, the radget version and the UTC time, and for each file placed: its published name, where its download lies (a path under the dataset's folders, with an object id, never an identifier), its source, licence and checksum (sha256, or MD5 for the GDC); then each file left out with its reason. It lists no member of an archive.
- **`CLINICAL.json`** (schema `radget.clinical/1`; private, for its owner only: mode 600 while it is written and 400 once the folder is made read-only, as the `UNPACKED.json` of each extracted archive is too; on Windows see [layout](layout.md)) holds the dataset, the UTC time, the radget version and commit, `placed` (`name`, `kind` as `file` or `archive`, `source`, `accession`, `object_id`, `origin`, `licence`, `bytes`, `sha256`, `md5`), `left_out` (`name`, `source`, `reason`, `stage`, `object_id` and the checksums) and `files`: every file in the folder except `CLINICAL.json` itself, the members of archives included. `stage` says what stopped a file: `name` (it clashes, or cannot be used), `download` (not downloaded, or damaged), `content` (an archive that is refused) or `placing` (a failure of the system, such as a full disk or a file it could not read, or a copy that differs from its checksum, which the download matched a moment before).

The dataset card records the folder: `DATASET.json` has a `clinical` entry with its `path`, `files` (how many files `CLINICAL.json` lists) and `clinical_json_sha256`, and `null` where there is no folder or its `CLINICAL.json` cannot be read. The card is written again when a build writes the folder.

### Files left out, and the exit status

Each clinical file is placed or left out on its own. A file is left out when it is not downloaded or imported yet, does not match its checksum, has a name the system cannot store or that clashes, or is an archive that is refused (an unsafe member, encryption, nesting deeper than three levels, a name the system cannot store, a member whose name ends in `.zip` that is not a ZIP archive). Each is one line on stderr, one entry in `README.txt` and `CLINICAL.json`, and one in the result, and the reason says what to run: `radget download <dataset> --companions` for a file not downloaded, `radget verify <dataset> --deep`, then `radget download <dataset> --companions --refetch-mismatched`, for a damaged one, or `radget import` for a file you download yourself.

A file left out for its content (an archive that is refused) is not tried again until its download changes or you use `--force`. One left out because its download is missing or damaged is placed by the next run once you have fixed the download, and one left out by a failure of the system (a full disk, say) or a copy that differed is tried again by the next run. `radget clinical` exits 0 when it left nothing out, 1 when it left a file out (also when the folder is current and records one), and 2 when it refuses, as every command does for an error. A download ends with this step but never takes its exit status from it: if the step fails, the download says so in one line, returns the error under `clinical`, and exits as it would have.

### Making it again, and folders radget did not make

The folder is current when `CLINICAL.json` records the same files from the same downloads (object and checksum) as a build would make now, and everything it lists is there. Then nothing is written. Otherwise (a companion was downloaded again, a file was fixed, or `--force`) radget builds the new folder as `clinical.building/` beside it, makes it read-only, then swaps it in and removes the old one. If anything stops it, the old folder stays and the new one is removed.

radget removes a clinical folder only when its `CLINICAL.json` lists every file in it, so it never removes one it did not make: a folder with no `CLINICAL.json` of radget's, or with a file that `CLINICAL.json` does not list (your own notes, say). It refuses with exit status 2, `--force` or not, and a download reports the same refusal under `clinical` and exits as usual. To let radget take the place over, move the folder away, then run `radget clinical <dataset>`.

A folder `clinical.building/` or `clinical.replaced/` beside the clinical folder is the leftover of a build that was stopped (killed, or the machine went down), unless another radget is building it now, and `clinical.replaced/` holds the old folder (its only copy when `clinical/` is missing), so radget refuses to go on and says what to do: if no other radget is running on the dataset, remove `clinical.building/`, and move `clinical.replaced/` back to `clinical/` or remove it (their folders are read-only: `chmod -R u+w` one first), then run the command again.

[`radget unpack`](unpack.md) refuses a destination inside the clinical folder, which only this command writes.

# References

If you use `radget clinical` in a publication, please cite:

- Book AJ. radget: efficient retrieval of public medical imaging datasets (version 0.4.0). https://github.com/SecondBook5/radget

and the datasets you used (`radget cite <dataset>`).
