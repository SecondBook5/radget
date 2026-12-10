"""One module per data source.

Images: idc, tcia, synapse, direct, zenodo, tcia_aspera. Companions: geo, gdc, pdc, tcia_files,
tcia_aspera, manual.

Every module has build_manifest and fetcher (and, except manual, listing); one that is both an image and a companion
source (tcia_aspera) builds its images manifest with build_images. Each also declares what the pipeline needs to
know about it, so the pipeline never compares source names:

    image sources       pinned_release(ds): the release the registry pins (IDC's data release, an archive's
                        sha256, a Zenodo record version), or None when manifests are named by build date
    companion sources   FETCHED (False for manual: the owner imports the file, and imported(folder, accession)
                        lists a companion's manifests), current_release() when FETCHED, and LINKS (whether
                        its manifests carry cases.csv for the link tables)
    every source        PUBLIC_NAMES: whether the names its files are published under may be shown. Where they
                        can carry identifiers, messages, logs and results give an object's id instead (see
                        pipeline.identity), and the names stay in the private files (shards, UNPACKED.json)
"""
