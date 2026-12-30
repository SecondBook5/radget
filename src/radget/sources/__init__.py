"""One module per data source, all with the same interface.

The pipeline calls them without knowing which source it has:

- build_manifest(ds, out, groups=, shards=, release=, force=) writes the manifest of a dataset's
  images. It is called build_images in tcia_aspera, hosted and authorized. Image sources are idc,
  tcia, synapse, direct, zenodo, midrc, tcia_aspera, hosted and authorized. Each has
  pinned_release(ds): the release the registry pins, or None when the build date names a
  manifest.
- build_manifest(ds, comps, out, release=, force=) writes the manifest of companions. Companion
  sources are geo, gdc, pdc, tcia_files, tcia_aspera, hosted and manual. Each has FETCHED, and
  LINKS, which says whether manifests carry cases.csv. Fetched ones have current_release().
  manual, whose files the owner imports, has imported(folder, accession) instead.
- ds is the Dataset, comps its companions of this source and out the manifest folder. release
  names the manifest, and force replaces one that exists. The result is summary.json as written.
- fetcher(release, opts) gives the object that downloads a manifest's files. listing(...) shows
  what a source holds and writes nothing. manual has no listing.
- hosted reads any host in radget.sources.hosts, so a dataset on Hugging Face, GitHub, an open S3
  bucket or plain https needs a registry entry and no code. authorized has no downloads: its
  owner gives the files out, and they come in through `radget import`.
- PUBLIC_NAMES says whether published file names may be shown. Where names can carry identifiers,
  output gives an object's id instead (dataset_manifests.identity), and the names stay in private
  files (shards, UNPACKED.json).
"""
