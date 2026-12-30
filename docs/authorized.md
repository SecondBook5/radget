# Datasets that only their owner gives out

Some datasets need an application, a signed agreement or an account of your own. radget never downloads these, asks for your password or works around their access rules. It registers them so that you can find them, know how to apply, and file what you receive like every other dataset: with an inventory, checksums, a verification and a dataset card.

```bash
radget info lund_probe                                   # where to apply, the terms, what it holds
radget download lund_probe                               # refused: says how to get the files
radget import lund_probe ~/received/LUND-PROBE --accept-licence
radget verify lund_probe --deep
```

`radget import <dataset> <folder>`:

1. asks you to confirm the terms you agreed to with the owner, and records that on the card;
2. sorts every file into the dataset's groups by its path (what no group names goes to `other`, so nothing is left out). Links are not followed and system files such as `.DS_Store` are passed over; both are counted;
3. copies each file, never moves it, records its sha256 and checks the copy;
4. writes a manifest whose release is the version you received.

Your folder is not changed. Running it again places only what is new. The sha256 values are those of your own copy: they show that a file has not changed since you imported it, not that it is what the owner published, and the manifest says so.

| Dataset | How to get it |
|---|---|
| `ucsf_rmac` | through UCSF's dataset page. Its S3 bucket refused anonymous access when last checked, although it is listed in the Registry of Open Data on AWS |
| `ucsf_prostatemr` | through UCSF's dataset page, after a request |
| `lund_probe` | through AIDA Data Hub, after an application by a researcher with a PhD, signed for their institution |
| `nsclc_cetuximab` | through dbGaP (phs004191), under the NIH Controlled Data Access Policy. TCIA publishes the list of its 2,116 series, which radget reads, so [a cohort](cohort.md) can count its patients before you apply |

LUND-PROBE's CT is synthetic, computed from the MRI. It is in a group of its own (`synthetic_ct`), and the dataset does not count as a CT dataset in any search.
