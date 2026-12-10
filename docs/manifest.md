> Python arguments are equivalent to long-option arguments (`--arg`), unless otherwise specified. Flags are True/False arguments in Python. The manual for any radget module can be called from the command line with `-h` / `--help`. Options shared by every module (`-o`, `--csv`, `-q`, `--root`, `--config`, ...) are shown with examples in [Common options](options.md).

# radget manifest

Build the versioned manifest of a dataset: shard CSVs (one per Slurm array task) and `summary.json` with the sha256 of every shard, in `manifests/<source>/<release>/`. Every object of the source must fit one of the dataset's groups; a new modality or analysis result stops the build and is named. With `--companions`, also one manifest per companion source (GEO, GDC, PDC, and the files and IBM Aspera packages of TCIA pages), those of GEO, the GDC and the PDC with `cases.csv` for the link tables; a manual companion gets its manifest from [`radget import`](import.md) instead. Shards and `cases.csv` hold identifiers and are written mode 600. A manifest of IBM Aspera packages needs IBM's `ascli`, which lists them ([how to install it](tcia.md#ibm-aspera-packages)), and has one shard.\
Return format: JSON (the summaries, without shard hashes).

**Positional argument**\
`dataset`\
A registered dataset id.

**Optional arguments**\
`-g` `--groups`\
Comma-separated groups, or `all`. Default: the registry's `download`. Example: `ct,pathology`.

`--shards`\
Number of shards (default: the registry's).

`--root`\
Cohort root of the standard layout. Default: `RADGET_ROOT`, else `[defaults] root` in the registry.

`--data-root`\
Images folder for this run instead of the layout's (NLST's `NLST_DATA` / `IDC_DATA` overrides use it).

`--manifest-root`\
Manifests folder for this run instead of the layout's.

`--config`\
Another registry file. Default: `RADGET_CONFIG`, else the bundled `datasets.toml`.

`--release`\
Manifest release to use. Default: the registry's release (IDC), else the most recently built manifest.

`-o` `--out`\
Path to a file the result is written to instead of standard out.\
Python: `out="path"`.

**Flags**\
`--companions`\
Also build the companions' manifests.\
Python: `companions=True`.

`--no-images`\
Skip the images manifest (with `--companions`).\
Python: `images=False`.

`--force`\
Replace an existing manifest of the same release, with one of only the groups now asked for. Downloaded objects are kept either way. Without it, a manifest that exists is refused: `radget download <dataset>` fetches what it lists.\
Python: `force=True`.

`-q` `--quiet`\
Command line only. No progress information on stderr.\
Python: use `verbose=False`.

### Examples

```bash
radget manifest cptac_luad --groups ct,pt,pathology
radget manifest cptac_luad --companions --no-images
radget manifest rider_lung_ct --shards 2 --force   # rebuild in 2 shards; downloaded series are kept
```
```python
# Python
import radget

radget.manifest("cptac_luad", groups="ct,pt,pathology")
radget.manifest("cptac_luad", companions=True, images=False)
radget.manifest("rider_lung_ct", shards=2, force=True)
```
&rarr; Returns `{"dataset": ..., "images": {"manifest_dir", "series"/"objects", "files", "by_group", "licenses", ...}, "companions": [...]}`

# References

If you use `radget manifest` in a publication, please cite:

- Book AJ. radget: efficient retrieval of public medical imaging datasets (version 0.2.0). https://github.com/SecondBook5/radget

and the datasets you used (`radget cite <dataset>`).
