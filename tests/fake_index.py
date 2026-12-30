"""A small made-up IDC index for tests, shaped like idc-index's `index`, `seg_index`, `rtstruct_index` and
`contrast_index` tables.

Every identifier is invented: PatientIDs start with FAKE-, UIDs sit under 1.2.3.4, and folder
UUIDs are uuid5 of a counter. `installed()` puts a stand-in `idc_index` module in sys.modules so the
IDC source runs against this index instead of the real one.
"""

import contextlib
import sys
import types
import uuid

import pandas as pd
import pyarrow as pa

try:
    import duckdb  # an idc-index dependency, pinned in requirements.txt
except ImportError:  # the tests that need it are skipped
    duckdb = None

INDEX_URL = "https://example.invalid/idc-index-data/{}.parquet"
SEG_INDEX_URL = INDEX_URL.format("seg_index")
NO_SOURCE = object()  # a SEG whose seg_index row has no segmented series
_TEXT, _LIST = pa.string(), pa.list_(pa.string())
SCHEMAS = {  # the columns of IDC's tables that radget reads, typed as IDC's parquet files hold them
    "seg_index": pa.schema(
        [
            ("SeriesInstanceUID", _TEXT),
            ("SegmentationType", _TEXT),
            ("total_segments", pa.int64()),
            ("AlgorithmType", _TEXT),
            ("AlgorithmName", _TEXT),
            ("segmented_SeriesInstanceUID", _TEXT),
            ("SegmentedPropertyCategory_CodeMeanings", _LIST),
            ("SegmentedPropertyType_CodeMeanings", _LIST),
            ("AnatomicRegion_CodeMeanings", _LIST),
        ]
    ),
    "rtstruct_index": pa.schema(
        [
            ("SeriesInstanceUID", _TEXT),
            ("total_rois", pa.int64()),
            ("ROINames", _LIST),
            ("ROIGenerationAlgorithms", _LIST),
            ("RTROIInterpretedTypes", _LIST),
            ("referenced_SeriesInstanceUID", _TEXT),
        ]
    ),
    "contrast_index": pa.schema(
        [
            ("SeriesInstanceUID", _TEXT),
            ("ContrastBolusAgent", _LIST),
            ("ContrastBolusIngredient", _LIST),
            ("ContrastBolusRoute", _LIST),
        ]
    ),
}


class FakeIndex:
    def __init__(self):
        self.rows = []
        self.seg = []
        self.rtstruct = []
        self.contrast = []

    def add(
        self,
        collection,
        modality,
        ar=None,
        patient=1,
        study=1,
        files=1,
        size_mb=0.1,
        license="CC BY 4.0",
        doi="10.0000/fake.images",
        bucket="idc-open-data",
        init=4,
        revised=4,
        segmented=None,
        age=None,
        sex=None,
        contrast=None,
        contrast_route=None,
        seg_types=None,
        seg_regions=None,
        algorithm=None,
        roi_names=None,
        roi_algorithms=None,
        referenced=None,
        date=None,
        description=None,
        manufacturer=None,
    ):
        """Add one series; the arguments from segmented on describe what IDC's other tables say about it.

        age and sex are the PatientAge ("012Y") and PatientSex ("F") of the index; contrast and contrast_route
        list the contrast agents and routes of an image series; for a SEG: segmented (its image series),
        seg_types, seg_regions and algorithm ("MANUAL", "AUTOMATIC,MANUAL"); for an RTSTRUCT: referenced (its
        image series), roi_names and roi_algorithms. A series with none of the arguments that belong to a table
        has no row in it. date ("2001-02-03"), description and manufacturer are columns of the index.
        """
        n = len(self.rows) + 1
        u = str(uuid.uuid5(uuid.NAMESPACE_URL, f"fake-series-{n}"))
        uid = f"1.2.3.4.{n}"
        self.rows.append(
            {
                "collection_id": collection,
                "analysis_result_id": ar,
                "PatientID": f"FAKE-{collection}-{patient:03d}",
                "StudyInstanceUID": f"1.2.3.4.0.{patient}.{study}",
                "SeriesInstanceUID": uid,
                "Modality": modality,
                "instanceCount": files,
                "series_size_MB": size_mb,
                "crdc_series_uuid": u,
                "series_aws_url": f"s3://{bucket}/{u}/*",
                "aws_bucket": bucket,
                "license_short_name": license,
                "source_DOI": doi,
                "series_init_idc_version": init,
                "series_revised_idc_version": revised,
                "PatientAge": age,
                "PatientSex": sex,
                "StudyDate": date,
                "SeriesDescription": description,
                "Manufacturer": manufacturer,
                "ManufacturerModelName": None,
            }
        )
        if any(v is not None for v in (segmented, seg_types, seg_regions, algorithm)):
            self.seg.append(
                {
                    "SeriesInstanceUID": uid,
                    "total_segments": None if seg_types is None else len(seg_types),
                    "AlgorithmType": algorithm,
                    "segmented_SeriesInstanceUID": None if segmented is NO_SOURCE else segmented,
                    "SegmentedPropertyType_CodeMeanings": seg_types,
                    "AnatomicRegion_CodeMeanings": seg_regions,
                }
            )
        if any(v is not None for v in (roi_names, roi_algorithms, referenced)):
            self.rtstruct.append(
                {
                    "SeriesInstanceUID": uid,
                    "total_rois": None if roi_names is None else len(roi_names),
                    "ROINames": roi_names,
                    "ROIGenerationAlgorithms": roi_algorithms,
                    "referenced_SeriesInstanceUID": referenced,
                }
            )
        if contrast is not None or contrast_route is not None:
            self.contrast.append(
                {
                    "SeriesInstanceUID": uid,
                    "ContrastBolusAgent": contrast,
                    "ContrastBolusRoute": contrast_route,
                }
            )
        return uid

    def index(self):
        df = pd.DataFrame(self.rows)
        for col in ("instanceCount", "series_init_idc_version", "series_revised_idc_version"):
            df[col] = df[col].astype("Int64")
        df["series_size_MB"] = df["series_size_MB"].astype("float64")
        texts = ("PatientAge", "PatientSex", "StudyDate", "SeriesDescription", "Manufacturer")
        for col in (*texts, "ManufacturerModelName"):  # text for duckdb, even when no row has one
            df[col] = df[col].astype("string")
        return df

    def table(self, name):
        """seg_index, rtstruct_index or contrast_index as IDC's parquet file holds it (list columns typed).

        A pandas frame loses the type of a list column that is empty or all NULL, and duckdb then cannot
        apply list functions to it; an Arrow table keeps it.
        """
        rows = {
            "seg_index": self.seg,
            "rtstruct_index": self.rtstruct,
            "contrast_index": self.contrast,
        }[name]
        return pa.Table.from_pylist(rows, schema=SCHEMAS[name])

    def _frame(self, name):
        df = self.table(name).to_pandas()
        for col in ("total_segments", "total_rois"):
            if col in df:
                df[col] = df[col].astype("Int64")
        return df

    def seg_index(self):
        return self._frame("seg_index")


def contoured(
    fx, collection="pedfake", patient=1, roi_names=("Thymus",), roi_algorithms=None, **image
):
    """A CT of the patient (image: its age, sex, contrast, size...) with an RTSTRUCT on it; the CT's UID."""
    ct = fx.add(collection, "CT", patient=patient, **image)
    algorithms = None if roi_algorithms is None else list(roi_algorithms)
    fx.add(
        collection,
        "RTSTRUCT",
        patient=patient,
        referenced=ct,
        roi_names=list(roi_names),
        roi_algorithms=algorithms,
    )
    return ct


def nlst(fx):
    """NLST-like rows: CT, pathology, the three expert sets and the three AI sets."""
    ct = []
    for p in range(1, 5):
        for s in range(1, 3):
            for _ in range(2 if p % 2 else 1):
                ct.append(
                    fx.add(
                        "nlst",
                        "CT",
                        patient=p,
                        study=s,
                        files=60 + 37 * len(ct) % 250,
                        size_mb=round(31.457281 + 7.340033 * len(ct), 6),
                        init=4,
                        revised=4,
                        doi="10.0000/fake.nlst",
                    )
                )
    for p in (1, 3):
        fx.add(
            "nlst",
            "SM",
            patient=p,
            study=9,
            files=6,
            size_mb=612.731904 + p,
            license="CC BY 3.0",
            doi="10.0000/fake.nlst-pathology",
            init=18,
            revised=19,
        )
    corrected = fx.add(
        "nlst",
        "CT",
        ar="lidc_annot_nlst501",
        patient=2,
        study=1,
        files=88,
        size_mb=46.137344,
        doi="10.0000/fake.lidc-annot",
        init=23,
        revised=23,
    )
    fx.add(
        "nlst",
        "SEG",
        ar="lidc_annot_nlst501",
        patient=1,
        files=1,
        size_mb=5.242881,
        segmented=ct[0],
        doi="10.0000/fake.lidc-annot",
        init=23,
        revised=23,
    )
    fx.add(
        "nlst",
        "SEG",
        ar="lidc_annot_nlst501",
        patient=1,
        files=1,
        size_mb=5.242882,
        segmented=ct[0],
        doi="10.0000/fake.lidc-annot",
        init=23,
        revised=23,
    )
    fx.add(
        "nlst",
        "SEG",
        ar="lidc_annot_nlst501",
        patient=2,
        files=1,
        size_mb=4.194305,
        segmented=corrected,
        doi="10.0000/fake.lidc-annot",
        init=23,
        revised=23,
    )
    fx.add(
        "nlst",
        "SEG",
        ar="nlstseg",
        patient=3,
        files=1,
        size_mb=0.398711,
        segmented=ct[5],
        doi="10.0000/fake.nlstseg",
        init=22,
        revised=22,
    )
    fx.add(
        "nlst",
        "SEG",
        ar="nlstseg",
        patient=4,
        files=1,
        size_mb=0.401002,
        segmented=NO_SOURCE,
        doi="10.0000/fake.nlstseg",
        init=22,
        revised=22,
    )
    fx.add(
        "nlst",
        "SR",
        ar="nlstseg",
        patient=3,
        files=1,
        size_mb=0.112337,
        doi="10.0000/fake.nlstseg",
        init=22,
        revised=22,
    )
    fx.add(
        "nlst",
        "SR",
        ar="nlstseg",
        patient=4,
        files=1,
        size_mb=0.112338,
        doi="10.0000/fake.nlstseg",
        init=22,
        revised=22,
    )
    fx.add(
        "nlst",
        "SR",
        ar="nlst_sybil",
        patient=1,
        files=1,
        size_mb=0.020481,
        doi="10.0000/fake.sybil",
        init=21,
        revised=21,
    )
    fx.add(
        "nlst",
        "SR",
        ar="nlst_sybil",
        patient=4,
        files=2,
        size_mb=0.040962,
        doi="10.0000/fake.sybil",
        init=21,
        revised=21,
    )
    fx.add(
        "nlst",
        "SEG",
        ar="totalsegmentator_ct_segmentations",
        patient=1,
        files=1,
        size_mb=104.857601,
        segmented=ct[1],
        doi="10.0000/fake.totalseg",
        init=17,
        revised=17,
    )
    fx.add(
        "nlst",
        "SR",
        ar="totalsegmentator_ct_segmentations",
        patient=1,
        files=1,
        size_mb=0.524289,
        doi="10.0000/fake.totalseg",
        init=17,
        revised=17,
    )
    fx.add(
        "nlst",
        "SEG",
        ar="totalsegmentator_ct_segmentations",
        patient=2,
        files=1,
        size_mb=104.857602,
        segmented="1.2.3.4.999999",
        doi="10.0000/fake.totalseg",
        init=17,
        revised=17,
    )  # source not in IDC
    fx.add(
        "nlst",
        "SEG",
        ar="nnu_net_bpr_annotations",
        patient=3,
        files=1,
        size_mb=9.437185,
        segmented=ct[4],
        doi="10.0000/fake.bpr",
        init=14,
        revised=14,
    )
    fx.add(
        "nlst",
        "SR",
        ar="nnu_net_bpr_annotations",
        patient=3,
        files=1,
        size_mb=0.104858,
        doi="10.0000/fake.bpr",
        init=14,
        revised=14,
    )
    fx.add(
        "nlst",
        "SEG",
        ar="bamf_aimi_annotations",
        patient=4,
        files=1,
        size_mb=6.815745,
        segmented=ct[8],
        doi="10.0000/fake.bamf",
        init=16,
        revised=16,
    )
    return fx


def lung(fx):
    """Rows for two non-NLST collections, to check filtering by collection and modality groups."""
    a = []
    for p in range(1, 4):
        a.append(
            fx.add(
                "lungfake",
                "CT",
                patient=p,
                files=120 + p,
                size_mb=63.123457 + p,
                doi="10.0000/fake.lungfake",
                license="CC BY 3.0",
            )
        )
        a.append(
            fx.add(
                "lungfake",
                "CT",
                patient=p,
                files=240 + p,
                size_mb=126.246913 + p,
                doi="10.0000/fake.lungfake",
                license="CC BY 3.0",
            )
        )
    fx.add(
        "lungfake",
        "PT",
        patient=1,
        files=300,
        size_mb=40.000001,
        doi="10.0000/fake.lungfake",
        license="CC BY 3.0",
        bucket="idc-open-data-two",
    )
    fx.add(
        "lungfake",
        "RTSTRUCT",
        patient=1,
        files=1,
        size_mb=0.250001,
        doi="10.0000/fake.lungfake",
        license="CC BY 3.0",
    )
    fx.add(
        "lungfake",
        "SEG",
        patient=2,
        files=1,
        size_mb=1.500001,
        segmented=a[2],
        doi="10.0000/fake.lungfake",
        license="CC BY 3.0",
    )
    fx.add(
        "lungfake",
        "MR",
        patient=3,
        files=30,
        size_mb=12.000001,
        doi="10.0000/fake.lungfake",
        license="CC BY 3.0",
    )
    fx.add(
        "lungfake",
        "SM",
        patient=1,
        files=8,
        size_mb=900.000001,
        doi="10.0000/fake.lungfake-slides",
        license="CC BY 4.0",
    )
    fx.add(
        "lungfake",
        "SM",
        patient=2,
        files=8,
        size_mb=800.000001,
        doi="10.0000/fake.lungfake-slides",
        license="CC BY 4.0",
    )
    fx.add(
        "lungfake",
        "SEG",
        ar="dicom_fake_nodules",
        patient=1,
        files=1,
        size_mb=0.200001,
        segmented=a[0],
        doi="10.0000/fake.nodules",
        license="CC BY 3.0",
    )
    fx.add(
        "lungfake",
        "SR",
        ar="dicom_fake_nodules",
        patient=1,
        files=1,
        size_mb=0.010001,
        doi="10.0000/fake.nodules",
        license="CC BY 3.0",
    )
    fx.add(
        "lungfake",
        "SEG",
        ar="bamf_aimi_annotations",
        patient=2,
        files=1,
        size_mb=3.000001,
        segmented=a[3],
        doi="10.0000/fake.bamf",
    )
    fx.add(
        "noncommercial",
        "CT",
        patient=1,
        files=100,
        size_mb=50.000001,
        doi="10.0000/fake.nc",
        license="CC BY-NC 3.0",
        bucket="idc-open-data-cr",
    )
    fx.add(
        "noncommercial",
        "RTSTRUCT",
        patient=1,
        files=1,
        size_mb=0.300001,
        doi="10.0000/fake.nc",
        license="CC BY-NC 3.0",
        bucket="idc-open-data-cr",
    )
    return fx


def standard():
    return lung(nlst(FakeIndex()))


class FakeClient:
    """The parts of idc_index.IDCClient that the IDC source uses."""

    def __init__(self, fx, idc_version="v25"):
        self.index = fx.index()
        self._fx = fx
        self._idc_version = idc_version
        self.indices_overview = {
            "index": {"url": None},
            **{name: {"url": INDEX_URL.format(name)} for name in SCHEMAS},
        }
        self.fetched = []

    def get_idc_version(self):
        return self._idc_version

    def sql_query(self, query):
        """As IDCClient.sql_query: `index` and every table fetched so far can be named."""
        con = duckdb.connect()
        con.register("index", self.index)
        for name in self.fetched:
            con.register(name, self._fx.table(name))
        return con.query(query).to_df()

    def fetch_index(self, name):
        """As BundledIndex.fetch_index: sql_query can name the table; seg_index alone also becomes an attribute."""
        if name not in SCHEMAS:
            raise KeyError(name)
        self.fetched.append(name)
        if name == "seg_index":
            self.seg_index = self._fx.seg_index()


PACKAGES = {"idc-index": "0.0.0+test", "idc-index-data": "0.0.0+test", "s5cmd": "0.0.0+test"}
COMMIT = "0000000000000000000000000000000000000000"
CREATED = "2026-01-02T03:04:05Z"


@contextlib.contextmanager
def installed(client):
    """Put a stand-in idc_index module (whose IDCClient.client() returns client) in sys.modules."""
    module = types.ModuleType("idc_index")

    class IDCClient:
        @classmethod
        def client(cls):
            return client

    module.IDCClient = IDCClient
    saved = sys.modules.get("idc_index")
    sys.modules["idc_index"] = module
    try:
        yield client
    finally:
        if saved is None:
            sys.modules.pop("idc_index", None)
        else:
            sys.modules["idc_index"] = saved


@contextlib.contextmanager
def fixed_provenance():
    """Fixed build time, package versions and repo commit, as in the golden files."""
    from unittest import mock

    from radget import provenance

    versions = lambda names: {n: PACKAGES.get(n, "0.0.0+test") for n in names}  # noqa: E731
    with (
        mock.patch.object(provenance, "utc_now", lambda: CREATED),
        mock.patch.object(provenance, "repo_commit", lambda: COMMIT),
        mock.patch.object(provenance, "package_versions", versions),
        mock.patch.object(provenance, "radget_version", lambda: "0.0.0+test"),
    ):
        yield


def build(dataset, client, **kwargs):
    """radget.manifest(dataset, ...) on a fake IDC client with fixed provenance; returns its result."""
    from radget import api

    with installed(client), fixed_provenance():
        return api.manifest(dataset, verbose=False, **kwargs)
