# Datasets on Hugging Face, GitHub, S3 and the web

Many datasets are not in an imaging archive: the images are on Hugging Face, the labels in a GitHub repository, the tables on a journal's data site. The `hosted` source takes a dataset's files from any of these, several at once, and treats them like any other download: a pinned manifest, a check of every file, resumable shards, a dataset card. A new dataset on one of these hosts needs an entry in the registry and no code.

| Host | Pinned by | A file is checked against |
|---|---|---|
| `huggingface` | a full commit | the Hub's sha256 (large files) or git blob id |
| `github` | a full commit | its git blob id |
| `zenodo` | the record id of one version | Zenodo's MD5 |
| `s3` (open buckets, no account) | the digest of the listing | its size and ETag, asked for with each download; its sha256 is recorded at download |
| `https` | each file's address, size and checksum in the registry | that checksum |

An S3 ETag is not an MD5 in general, so radget never uses it as one. A file whose publisher gives no checksum has `checked_against` = `size only` in the manifest, and its sha256 is computed at download, so a later change is seen; that is weaker than a published checksum, and the manifest says which it is.

## Adding a dataset

Put the entry in a file of your own, such as `my_datasets.toml`, and give it with `--config my_datasets.toml` (or `RADGET_CONFIG`); radget then reads that file instead of its own. To have it in radget for everyone, add it to `src/radget/data/datasets.toml` ([how to contribute](https://github.com/SecondBook5/radget/blob/main/CONTRIBUTING.md)).

```toml
[datasets.my_dataset]
title = "..."
source = "hosted"
accession = "my_dataset"
# licence, citation, dois, modalities, body_regions, summary, facts: as for every dataset

[datasets.my_dataset.repositories]
imaging = { host = "huggingface", name = "owner/name", revision = "<40 hex digits>" }
labels = { host = "github", name = "owner/name", revision = "<40 hex digits>" }

[datasets.my_dataset.groups]
ct = { from = "imaging", files = ["images/*.nii.gz"] }
seg = { from = "labels", files = ["dataset/*/segmentation.nii.gz"] }
```

- `radget manifest my_dataset` then lists the repositories at those commits, page by page, and stops if a group finds no file.
- A pattern matches a whole path, and `**` crosses folders. A file goes to the first group that takes it. Files of no group are counted in the manifest's summary, never silently dropped.
- `radget check my_dataset` downloads the smallest file of each group.
- With a `subjects` table, the manifest's summary says how many patients each group has and how many of them lack a file of another group, such as a mask; none is dropped.

radget sends no account and no token to these hosts. A gated or private repository, or a bucket that is not open, stops the run with a message that says where to ask for access; files you obtain that way belong to a dataset of the [`authorized`](authorized.md) source. Files are kept as published: nothing is converted or unpacked.

## Datasets that share files

`knight` uses the images of `kits23`. When a file of the same checksum is already under the same root, `radget download` checks it and shares it with a hard link (or a copy, across file systems) instead of downloading it again, and reports how many it shared.

The registered datasets of this source are `kits23`, `knight`, `plc_cect` and `picai`; what each holds is on the [coverage page](coverage.md).
