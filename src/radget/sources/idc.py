"""NCI Imaging Data Commons: versioned manifests from the index bundled with idc-index, and s5cmd transfers.

Manifest (<manifests>/idc/<release>/, or NLST's manifest/idc_v25/):
  shard_NNN.csv   one per Slurm array task; one row per DICOM series
  summary.json    IDC data release, package versions, repo commit, counts, sizes, licences, source DOIs,
                  the query, and the sha256 of every shard file

Versioning:
  * The IDC data release is pinned: the expected release (default: [releases] idc in the registry) must
    equal the release of the installed idc-index-data package, or nothing is written.
  * Folders are named by IDC's crdc_series_uuid, which is specific to one version of a series (IDC issues
    a new UUID when it revises a series). A folder never changes meaning; a later release's revisions
    land in new folders.
  * Every series of the collection must fall in one of the dataset's groups: a new analysis result or
    modality in a later release stops the build until someone decides where it belongs.

Layout: <group>/<uu>/<uuid>/ (original-collection groups such as ct, pathology) or
<group>/<analysis_result_id>/<uu>/<uuid>/ (expert, ai), uu = the first two hex characters. For SEG rows,
segmented_relpath gives the folder of the image series the mask was drawn on.

The shard format is exactly the one NLST was downloaded and verified with on IRIS; tests/golden pins it.
summary.json has since gained what each group selects and its exact bytes, and the download's, and gives size_TB in
TB of 10^12 bytes.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
from decimal import Decimal
from pathlib import Path
from typing import Any

from radget import http, provenance
from radget.errors import ConfigError, RadgetError, SourceError
from radget.hashing import folder_stats, sha256
from radget.manifests import already_built, write_summary
from radget.registry import Dataset
from radget.transfer import Placed, TransferFailed

UUID = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")
SAFE = re.compile(r"^[A-Za-z0-9._-]+$")
BUCKETS = ("idc-open-data", "idc-open-data-two", "idc-open-data-cr")  # IDC's public AWS buckets
TB = 10**12  # sizes are decimal, as IDC's are (series_size_MB counts 10^6 bytes)
COLUMNS = [
    "crdc_series_uuid",
    "series_aws_url",
    "relpath",
    "instanceCount",
    "series_size_MB",
    "group",
    "Modality",
    "analysis_result_id",
    "series_init_idc_version",
    "series_revised_idc_version",
    "source_DOI",
    "license_short_name",
    "PatientID",
    "StudyInstanceUID",
    "SeriesInstanceUID",
    "segmented_SeriesInstanceUID",
    "segmented_relpath",
]
PACKAGES = ("idc-index", "idc-index-data", "s5cmd")
PUBLIC_NAMES = False  # published file names: IDC's files have no published names
# IDC's tables about what annotates a series (segmentations, structure sets) and what is known of its contrast
ANNOTATION_TABLES = ("seg_index", "rtstruct_index", "contrast_index")
# a GitHub release asset, and where GitHub sends the download
GITHUB_ASSET_HOSTS = ("github.com", "release-assets.githubusercontent.com")


def client() -> Any:
    """The index of the pinned data release, as installed with idc-index (see BundledIndex).

    A process that has already imported idc_index (one working with idc-index itself, or the tests'
    stand-in) gets idc-index's own shared IDCClient instead.
    """
    loaded = sys.modules.get("idc_index")
    if loaded is not None:
        return loaded.IDCClient.client()
    return BundledIndex.client()


class BundledIndex:
    """The parts of idc-index's IDCClient that radget uses, read from the files idc-index-data installs.

    IDCClient loads the whole index (every series of the release) into pandas when it is built, and
    duckdb scans that DataFrame for every query. Here duckdb reads the parquet file itself, only the
    columns a query names. The `index` table is IDCClient's, crdc_series_uuid included (IDCClient
    takes it from series_aws_url: the fourth part split at "/"). sql_query knows that table and the
    ANNOTATION_TABLES fetched with fetch_index; any other attribute is IDCClient's, built on first use.
    """

    _shared: BundledIndex | None = None

    @classmethod
    def client(cls) -> BundledIndex:
        """One per process, as IDCClient.client() is."""
        if cls._shared is None:
            cls._shared = cls()
        return cls._shared

    def __init__(self) -> None:
        """Open a duckdb connection with the view `index`, and list the indices as idc-index does."""
        try:
            import duckdb
            import idc_index_data
            import platformdirs
        except ImportError as e:
            raise RadgetError("idc-index is not installed: run `radget setup idc`") from e
        from importlib.metadata import version

        self._version: str = idc_index_data.__version__
        self._idc: Any = None
        self._fetched: dict[str, str] = {}  # the annotation tables fetch_index made available, and their files
        parquet = str(idc_index_data.IDC_INDEX_PARQUET_FILEPATH).replace("'", "''")
        self._con = duckdb.connect()
        self._con.execute(
            "CREATE VIEW \"index\" AS SELECT * REPLACE (string_split(series_aws_url, '/')[4] AS crdc_series_uuid) "
            f"FROM read_parquet('{parquet}')"
        )
        # Where idc-index finds an index, and downloads one that is not bundled (IDCClient.indices_overview).
        self._data_dir: str = platformdirs.user_data_dir("idc_index_data", "IDC", version=version("idc-index-data"))
        assets = f"https://github.com/ImagingDataCommons/idc-index-data/releases/download/{self._version}"
        self.indices_overview: dict[str, dict[str, Any]] = {}
        for internal, meta in idc_index_data.INDEX_METADATA.items():
            name = {"idc_index": "index"}.get(internal, internal)
            bundled = meta.get("parquet_filepath")
            local = os.path.join(self._data_dir, f"{name}.parquet")
            here = bundled is not None or os.path.exists(local)
            self.indices_overview[name] = {
                "installed": here,
                "url": None if bundled is not None else f"{assets}/{name}.parquet",
                "file_path": str(bundled) if bundled is not None else (local if here else None),
            }

    def get_idc_version(self) -> str:
        """The IDC data release of the installed index, as IDCClient gives it: v<major of idc-index-data>."""
        from packaging.version import Version

        return f"v{Version(self._version).major}"

    def sql_query(self, query: str) -> Any:
        """The query's result as a pandas DataFrame, as IDCClient.sql_query returns it."""
        return self._con.query(query).to_df()

    def fetch_index(self, name: str) -> None:
        """Make an annotation table available to sql_query, downloading it first if this machine has none.

        The three ANNOTATION_TABLES are read from disk (or fetched from the pinned idc-index-data release on
        GitHub, into the folder idc-index keeps its indices in) without IDCClient; seg_index is also a pandas
        attribute, as in IDCClient, read on first use (radget find never uses it). Anything else is IDCClient's.

        Raises:
            RadgetError: the table is not on disk and could not be downloaded.
        """
        info = self.indices_overview.get(name, {})
        path = info.get("file_path")
        on_disk = bool(info.get("installed") and path and os.path.exists(path))
        if name not in ANNOTATION_TABLES or not (on_disk or info.get("url")):
            self._full().fetch_index(name)
            return
        if not on_disk:
            path = self._download(name, info["url"])
        quoted = str(path).replace("'", "''")
        self._con.execute(f"CREATE OR REPLACE VIEW {name} AS SELECT * FROM read_parquet('{quoted}')")
        self._fetched[name] = str(path)

    def _download(self, name: str, url: str) -> str:
        """Download an annotation table into the data folder, all or nothing; its path."""
        import duckdb

        path = os.path.join(self._data_dir, f"{name}.parquet")
        part = Path(path + ".part")
        try:
            os.makedirs(self._data_dir, exist_ok=True)
            http.download(url, part, hosts=GITHUB_ASSET_HOSTS)
            try:
                self._con.execute("SELECT count(*) FROM read_parquet(?)", [str(part)])
            except duckdb.Error as e:
                raise RadgetError("what arrived is not a parquet file") from e
            os.replace(part, path)
        except (RadgetError, OSError) as e:
            part.unlink(missing_ok=True)
            raise RadgetError(
                f"could not fetch IDC's {name} ({e}): run radget find once with network access; "
                "later runs use the cached copy"
            ) from e
        self.indices_overview[name].update(installed=True, file_path=path)
        return path

    def _full(self) -> Any:
        """idc-index's IDCClient (it loads the whole index into pandas), for what this class does not answer."""
        if self._idc is None:
            try:
                from idc_index import IDCClient  # type: ignore[attr-defined,unused-ignore]
            except ImportError as e:
                raise RadgetError("idc-index is not installed: run `radget setup idc`") from e
            self._idc = IDCClient.client()
        return self._idc

    def __getattr__(self, name: str) -> Any:
        """seg_index once fetched, as a DataFrame read on first use; anything else (index, ...) is IDCClient's."""
        if name.startswith("_"):
            raise AttributeError(name)
        if name == "seg_index" and name in self._fetched:
            import pandas as pd

            frame = pd.read_parquet(self._fetched[name])
            setattr(self, name, frame)  # read once
            return frame
        return getattr(self._full(), name)


def table_files(c: Any, names: tuple[str, ...]) -> dict[str, Path | None]:
    """The parquet file behind each table of the client that fetch_index has loaded, None where it has none.

    BundledIndex and idc-index's IDCClient keep a file per index; the tests' stand-in does not.
    """
    files = {name: c.indices_overview.get(name, {}).get("file_path") for name in names}
    return {name: Path(f) if f else None for name, f in files.items()}


def relpath(group: str, analysis_result_id: Any, u: str, analysis_groups: set[str]) -> str:
    """The series folder relative to the images folder."""
    if group in analysis_groups:
        if not SAFE.match(analysis_result_id):
            raise ValueError(f"unsafe analysis_result_id {analysis_result_id!r}")
        return f"{group}/{analysis_result_id}/{u[:2]}/{u}"
    return f"{group}/{u[:2]}/{u}"


def series_query(ds: Dataset) -> str:
    """SQL over idc-index's `index` table: every series of the collection, with its group (NULL if none)."""
    case = " ".join(f"WHEN {g.condition()} THEN '{g.name}'" for g in ds.groups)
    return f"""
        SELECT crdc_series_uuid, series_aws_url, instanceCount, series_size_MB, Modality,
               analysis_result_id, series_init_idc_version, series_revised_idc_version,
               source_DOI, license_short_name, PatientID, StudyInstanceUID, SeriesInstanceUID,
               CASE {case} END AS "group"
        FROM index WHERE collection_id = '{ds.accession}'"""


def urls_match_uuids(df: Any) -> bool:
    """True if every series_aws_url is s3://<one of BUCKETS>/<crdc_series_uuid>/*."""
    bucket = df["series_aws_url"].str.extract(r"^s3://([^/]+)/", expand=False)
    return bool(
        (bucket.isin(BUCKETS) & (df["series_aws_url"] == "s3://" + bucket + "/" + df["crdc_series_uuid"] + "/*")).all()
    )


def check_release(c: Any, expect: str) -> str:
    """The installed index's release, after checking it is the expected one."""
    got = str(c.get_idc_version())
    if got != expect:
        raise RadgetError(
            f"installed index is IDC {got}, expected {expect}. Install the pinned requirements, "
            "or change [releases] idc in the registry on purpose."
        )
    return got


def pinned_release(ds: Dataset) -> str | None:
    """The IDC data release the registry pins ([releases] idc): manifests are built and found by it."""
    return ds.release


def build_manifest(
    ds: Dataset, out: Path, *, groups: list[str], shards: int, release: str, force: bool = False
) -> dict[str, Any]:
    """Build the IDC manifest of a dataset into out (…/idc_<release>/ or …/idc/<release>/).

    Raises:
        RadgetError: the release differs, a series fits no group, the collection is empty, or the
            manifest exists and force is not set.
    """
    if shards < 1:
        raise RadgetError("--shards must be at least 1")
    c = client()
    idc_version = check_release(c, release)
    if (out / "summary.json").exists() and not force:
        raise already_built(out, ds.dataset_id)
    query = series_query(ds)
    df = c.sql_query(query)
    if not len(df):
        raise RadgetError(f"IDC {idc_version} has no series with collection_id {ds.accession!r}")

    # Every series must fall in a group, so nothing is silently left out or misfiled.
    ungrouped = df[df["group"].isna()]
    if len(ungrouped):
        new_ar = sorted(ungrouped["analysis_result_id"].dropna().unique())
        raise RadgetError(
            f"{len(ungrouped)} series fit no group (new analysis results: {new_ar or 'none'}; "
            f"modalities: {sorted(ungrouped['Modality'].unique())}). Read what they are, then add them to a "
            f"group of [datasets.{ds.dataset_id}] in the registry (analysis results under expert or ai)."
        )
    if not df["crdc_series_uuid"].map(lambda u: bool(UUID.match(str(u)))).all():
        raise SourceError("unexpected crdc_series_uuid format")
    if not urls_match_uuids(df):
        raise SourceError(
            f"series_aws_url does not match s3://<bucket>/<crdc_series_uuid>/* with bucket in {BUCKETS} "
            "for every series"
        )
    if df["crdc_series_uuid"].duplicated().any() or df["SeriesInstanceUID"].duplicated().any():
        raise SourceError("duplicate series in the collection")
    df["relpath"] = [
        relpath(g, ar, u, ds.analysis_groups)
        for g, ar, u in zip(df["group"], df["analysis_result_id"], df["crdc_series_uuid"], strict=True)
    ]

    # For masks, record which image series they were drawn on and that series' folder in this layout
    # (looked up across the whole collection, even if its group isn't being downloaded).
    selected = df["group"].isin(groups)
    if not selected.any():
        raise RadgetError(f"groups {groups} hold no series in {ds.accession}")
    if selected.sum() < shards:
        raise RadgetError(
            f"{int(selected.sum())} series selected but {shards} shards asked for; use at most {int(selected.sum())}"
        )
    df["segmented_SeriesInstanceUID"] = None
    df["segmented_relpath"] = None
    seg_source = None
    if (df.loc[selected, "Modality"] == "SEG").any():
        c.fetch_index("seg_index")  # pinned: same idc-index-data release as the main index
        seg_source = c.indices_overview["seg_index"].get("url")
        seg = c.seg_index[["SeriesInstanceUID", "segmented_SeriesInstanceUID"]]
        if seg["SeriesInstanceUID"].duplicated().any():
            raise SourceError("seg_index has more than one row for a SEG series")
        ref = dict(zip(seg["SeriesInstanceUID"], seg["segmented_SeriesInstanceUID"], strict=True))
        where = dict(zip(df["SeriesInstanceUID"], df["relpath"], strict=True))
        is_seg = df["Modality"] == "SEG"
        df.loc[is_seg, "segmented_SeriesInstanceUID"] = df.loc[is_seg, "SeriesInstanceUID"].map(ref)
        df.loc[is_seg, "segmented_relpath"] = df.loc[is_seg, "segmented_SeriesInstanceUID"].map(where)
    df = df[selected].copy()

    for col in ("instanceCount", "series_init_idc_version", "series_revised_idc_version"):
        df[col] = df[col].astype(int)
    df = df.sort_values("crdc_series_uuid").reset_index(drop=True)
    df["shard"] = df.index % shards

    out.mkdir(parents=True, exist_ok=True)
    for old in out.glob("shard_*.csv"):
        old.unlink()
    shard_hashes = {}
    for k, part in df.groupby("shard"):
        path = out / f"shard_{k:03d}.csv"
        provenance.write_text(path, part[COLUMNS].to_csv(index=False), private=True)
        shard_hashes[path.name] = sha256(path)

    df["bytes"] = df["series_size_MB"].map(mb_bytes)
    total = int(df["bytes"].sum())
    by_group = df.groupby("group").agg(
        series=("crdc_series_uuid", "size"), files=("instanceCount", "sum"), bytes=("bytes", "sum")
    )
    by_group["size_TB"] = [round(int(b) / TB, 3) for b in by_group["bytes"]]
    segs = df[df["Modality"] == "SEG"]
    selected_paths = set(df["relpath"])
    summary = {
        "collection": ds.accession,
        "idc_data_version": idc_version,
        "packages": provenance.package_versions(PACKAGES),
        "repo_commit": provenance.repo_commit(),
        "created_utc": provenance.utc_now(),
        "groups": groups,
        "selection": ds.selection(groups),
        "shards": shards,
        "series": len(df),
        "files": int(df["instanceCount"].sum()),
        "bytes": total,
        "size_TB": round(total / TB, 3),
        "max_series_per_folder": int(df["relpath"].str.rsplit("/", n=1).str[0].value_counts().max()),
        "by_group": {
            g: {k: (float(v) if k == "size_TB" else int(v)) for k, v in r.items()}
            for g, r in by_group.to_dict("index").items()
        },
        "analysis_results": {
            ar: {"series": int(n), "source_DOI": doi}
            for (ar, doi), n in df.dropna(subset=["analysis_result_id"])
            .groupby(["analysis_result_id", "source_DOI"])
            .size()
            .items()
        },
        "seg_masks": {
            "series": len(segs),
            "with_known_source_series": int(segs["segmented_SeriesInstanceUID"].notna().sum()),
            "source_series_in_this_download": int(segs["segmented_relpath"].isin(selected_paths).sum()),
            "seg_index_url": seg_source,
        },
        "source_DOIs": sorted(df["source_DOI"].dropna().unique().tolist()),
        "licenses": sorted(df["license_short_name"].dropna().unique().tolist()),
        "series_revised_idc_version_range": [
            int(df["series_revised_idc_version"].min()),
            int(df["series_revised_idc_version"].max()),
        ],
        "query": " ".join(query.split()),
        "shard_sha256": shard_hashes,
    }
    write_summary(out, summary)
    return summary


def mb_bytes(mb: object) -> int:
    """Exact bytes from an IDC series_size_MB, which IDC stores to the byte (MB = 10^6 bytes)."""
    return int((Decimal(str(mb)) * 1_000_000).to_integral_value())


def expected_bytes(row: dict[str, str]) -> int:
    """Exact bytes of a series, from its manifest row."""
    return mb_bytes(row["series_size_MB"])


def find_s5cmd() -> str:
    """s5cmd on PATH or next to this Python (idc-index installs it)."""
    for cand in (shutil.which("s5cmd"), Path(sys.executable).parent / "s5cmd"):
        if cand and os.access(cand, os.X_OK):
            return str(cand)
    raise RadgetError("s5cmd not found next to this python; run `radget setup idc`")


class Fetcher:
    """Copies one IDC series from the public bucket with s5cmd; checks file count and exact bytes."""

    ledger_header = ("crdc_series_uuid", "idc_data_version", "files", "bytes", "completed_utc", "slurm_job")
    failed_header = ("crdc_series_uuid", "series_aws_url", "error")

    def __init__(self, release: str, s5_workers: int = 32, timeout: int = 600) -> None:
        """Set up for one release; timeout is seconds per attempt before a hung transfer is killed."""
        self.release = release
        self.s5cmd = find_s5cmd()
        self.s5_workers = s5_workers
        self.timeout = timeout

    def fetch(self, row: dict[str, str], part: Path) -> Placed:
        """Copy the series into part and check it."""
        want_n, want_b = int(row["instanceCount"]), expected_bytes(row)
        cmd = [
            self.s5cmd,
            "--no-sign-request",
            "--numworkers",
            str(self.s5_workers),
            "cp",
            row["series_aws_url"],
            f"{part}/",
        ]
        try:
            r = subprocess.run(cmd, capture_output=True, text=True, timeout=self.timeout)
        except subprocess.TimeoutExpired as e:
            raise TransferFailed(f"timeout after {self.timeout}s") from e
        n, size = folder_stats(part)
        if r.returncode == 0 and n == want_n and size == want_b:
            return Placed(n, size)
        tail = (r.stderr.strip().splitlines() or [""])[-1][:300]
        raise TransferFailed(f"exit={r.returncode} files={n}/{want_n} bytes={size}/{want_b} {tail}")

    def ledger_row(self, row: dict[str, str], placed: Placed, now: str, job: str) -> tuple[str, ...]:
        """crdc_series_uuid, release, files, bytes, time, job (the ledger NLST was downloaded with)."""
        return (row["crdc_series_uuid"], self.release, str(placed.files), str(placed.bytes), now, job)

    def failed_row(self, row: dict[str, str], error: str) -> tuple[str, ...]:
        """crdc_series_uuid, series_aws_url, error."""
        return (row["crdc_series_uuid"], row["series_aws_url"], error)


def fetcher(release: str, opts: Any) -> Fetcher:
    """The fetcher for a manifest of this release (opts: pipeline.Options)."""
    return Fetcher(release, s5_workers=opts.s5_workers, timeout=opts.timeout)


def describe(collection_id: str) -> list[dict[str, Any]]:
    """Original-collection series counted by modality, body region, contrast phase and usability.

    Read from series descriptions with radget.filters (with the cohort's own region rules where it has
    them: tcga_brca, tcga_kirc, tcga_ov, tcga_blca); counts only, no identifiers.
    """
    from radget import filters

    if not SAFE.match(collection_id):
        raise ConfigError(f"malformed IDC collection_id {collection_id!r}")
    c = client()
    df = c.sql_query(f"""
        SELECT Modality, SeriesDescription, BodyPartExamined, instanceCount, series_size_MB
        FROM index WHERE collection_id = '{collection_id}' AND analysis_result_id IS NULL""")
    project = filters.project_of(collection_id)
    counts: dict[tuple[str, str, str, bool], dict[str, Any]] = {}
    for r in df.itertuples():
        desc = r.SeriesDescription if isinstance(r.SeriesDescription, str) else None
        body = r.BodyPartExamined if isinstance(r.BodyPartExamined, str) else None
        key = (
            str(r.Modality),
            filters.region(desc, body, project),
            filters.phase(desc),
            filters.viable(desc, int(r.instanceCount))[0],
        )
        e = counts.setdefault(key, {"series": 0, "files": 0, "bytes": 0})
        e["series"] += 1
        e["files"] += int(r.instanceCount)
        e["bytes"] += mb_bytes(r.series_size_MB)
    return [
        {"collection_id": collection_id, "modality": m, "region": reg, "phase": ph, "viable": v, **e}
        for (m, reg, ph, v), e in sorted(counts.items())
    ]


def listing(collection_id: str) -> list[dict[str, Any]]:
    """What IDC holds for one collection, by modality and analysis result (counts only, no identifiers)."""
    if not SAFE.match(collection_id):
        raise ConfigError(f"malformed IDC collection_id {collection_id!r}")
    c = client()
    df = c.sql_query(f"""
        SELECT Modality, analysis_result_id, license_short_name, source_DOI, count(*) AS series,
               sum(instanceCount) AS files, sum(series_size_MB) AS mb
        FROM index WHERE collection_id = '{collection_id}' GROUP BY ALL ORDER BY analysis_result_id NULLS FIRST,
        Modality""")
    if not len(df):
        raise RadgetError(f"IDC {c.get_idc_version()} has no collection {collection_id!r}")
    return [
        {
            "collection_id": collection_id,
            "idc_release": str(c.get_idc_version()),
            "modality": r.Modality,
            "analysis_result_id": r.analysis_result_id if isinstance(r.analysis_result_id, str) else None,
            "series": int(r.series),
            "files": int(r.files),
            "bytes": mb_bytes(r.mb),
            "licence": r.license_short_name if isinstance(r.license_short_name, str) else None,
            "doi": r.source_DOI,
        }
        for r in df.itertuples()
    ]
