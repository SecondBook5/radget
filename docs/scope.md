# Scope and limits

radget finds, downloads, verifies and cites. This page says what it leaves to you or to other tools.

- **Controlled-access data:** it is counted and refused, never fetched; so are restricted Zenodo records and TCIA's limited-access collections (the radiology of TCGA-GBM, for example), which a cohort's entry names under `not_fetched`.
- **Installing IBM Aspera:** TCIA serves some downloads only through IBM's transfer software. radget fetches them with IBM's `ascli`, which you [install yourself](tcia.md#ibm-aspera-packages): for `brain_mets_lung_mri_path_segs`, for the slides of `lung_fused_ct_pathology` (`--companions`), and for any TCIA page with `radget tcia <name> --files --aspera`.
- **Conversion or processing:** radget ends at a verified copy, as the provider delivers it (no DICOM-to-NIfTI conversion, segmentation or de-identification). Archives stay packed; `radget unpack` extracts one into a separate folder, only on request (the one exception is a dataset's clinical folder, a copy that `radget download --companions` and `radget clinical` make of its clinical tables, with their archives extracted).
- **Fetching from unvetted shares:** a file published only on a personal share is downloaded by you and copied in with `radget import`, which pins and verifies it.
- **Using data under terms you have not accepted:** a dataset with a non-commercial or unstated licence is downloaded only after an explicit confirmation (`--accept-licence`), which its card records.
- **Deleting or overwriting:** finished objects are read-only, and moving a dataset (`radget migrate --execute`) happens only on request, by renaming, with verification before and after.
- **Hosting data:** every object comes from its provider, under the provider's licence.
