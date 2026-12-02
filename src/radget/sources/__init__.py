"""One module per data source.

Images: idc, tcia, synapse, direct, zenodo. Companions: geo, gdc, pdc, tcia_files, manual.

Every module has build_manifest and fetcher (and, except manual, listing). Each also declares what the
pipeline needs to know about it, so the pipeline never compares source names:

    image sources       pinned_release(ds): the release the registry pins (IDC's data release, an archive's
                        sha256, a Zenodo record version), or None when manifests are named by build date
    companion sources   FETCHED (False for manual: the owner imports the file, and imported(folder, accession)
                        lists a companion's manifests), current_release() when FETCHED, and LINKS (whether
                        its manifests carry cases.csv for the link tables)
"""
