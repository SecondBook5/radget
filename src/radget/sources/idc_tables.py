"""IDC's index tables, read with duckdb from the files idc-index-data installs."""

from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Any

from radget.errors import RadgetError
from radget.fetching import http

# IDC's tables of annotations (segmentations, structure sets) and of contrast agents
ANNOTATION_TABLES = ("seg_index", "rtstruct_index", "contrast_index")
# where a GitHub release asset is asked for, and where GitHub sends the download from
GITHUB_ASSET_HOSTS = ("github.com", "release-assets.githubusercontent.com")


def _sql_path(path: object) -> str:
    """A path as it is written inside a quoted SQL string."""
    return str(path).replace("'", "''")


def client() -> Any:
    """The index of the pinned data release, as installed with idc-index (see BundledIndex).

    A process that has already imported idc_index gets idc-index's own shared IDCClient
    instead. Such a process works with idc-index itself, or is a test with a stand-in.
    """
    loaded = sys.modules.get("idc_index")
    if loaded is not None:
        return loaded.IDCClient.client()
    return BundledIndex.client()


class BundledIndex:
    """The parts of idc-index's IDCClient that radget uses, read from idc-index-data's files.

    IDCClient loads the whole index into pandas when it is built. Here duckdb reads the parquet
    file itself, and only the columns a query names. The `index` table is IDCClient's, with
    crdc_series_uuid taken from series_aws_url (its fourth part, split at "/"). sql_query knows
    that table and the ANNOTATION_TABLES that fetch_index has loaded. Any other attribute is
    IDCClient's, which is built on first use.
    """

    _shared: BundledIndex | None = None

    @classmethod
    def client(cls) -> BundledIndex:
        """The one BundledIndex of this process, as with IDCClient.client()."""
        if cls._shared is None:
            cls._shared = cls()
        return cls._shared

    def __init__(self) -> None:
        """Open duckdb with the view `index`, and list the indices as idc-index does."""
        try:
            import duckdb
            import idc_index_data
            import platformdirs
        except ImportError as e:
            raise RadgetError("idc-index is not installed: run `radget setup idc`") from e
        from importlib.metadata import version

        self._version: str = idc_index_data.__version__
        self._idc_client: Any = None
        # The annotation tables fetch_index has made available, and their files.
        self._fetched: dict[str, str] = {}
        parquet = _sql_path(idc_index_data.IDC_INDEX_PARQUET_FILEPATH)
        self._connection = duckdb.connect()
        self._connection.execute(
            'CREATE VIEW "index" AS SELECT * '
            "REPLACE (string_split(series_aws_url, '/')[4] AS crdc_series_uuid) "
            f"FROM read_parquet('{parquet}')"
        )
        # Where idc-index keeps an index it downloaded (see IDCClient.indices_overview).
        self._data_dir: str = platformdirs.user_data_dir(
            "idc_index_data", "IDC", version=version("idc-index-data")
        )
        assets = (
            "https://github.com/ImagingDataCommons/idc-index-data/releases/download/"
            f"{self._version}"
        )
        self.indices_overview: dict[str, dict[str, Any]] = {}
        for internal_name, metadata in idc_index_data.INDEX_METADATA.items():
            name = "index" if internal_name == "idc_index" else internal_name
            bundled = metadata.get("parquet_filepath")
            self.indices_overview[name] = self._overview(name, bundled, assets)

    def _overview(self, name: str, bundled: object, assets: str) -> dict[str, Any]:
        """What indices_overview says of one index: whether it is installed, its url and its file.

        bundled is the file that idc-index-data installs for it, or None.
        """
        if bundled is not None:
            return {"installed": True, "url": None, "file_path": str(bundled)}
        local = os.path.join(self._data_dir, f"{name}.parquet")
        installed = os.path.exists(local)
        return {
            "installed": installed,
            "url": f"{assets}/{name}.parquet",
            "file_path": local if installed else None,
        }

    def get_idc_version(self) -> str:
        """The data release as IDCClient names it, such as v25."""
        from packaging.version import Version

        return f"v{Version(self._version).major}"

    def sql_query(self, query: str) -> Any:
        """The result of a query as a pandas DataFrame, as IDCClient gives it."""
        return self._connection.query(query).to_df()

    def fetch_index(self, name: str) -> None:
        """Make an annotation table available to sql_query, downloading it first if needed.

        The ANNOTATION_TABLES are read from disk. A missing one is downloaded from the pinned
        idc-index-data release on GitHub into idc-index's own data folder. seg_index also becomes
        a pandas attribute, as in IDCClient, read on first use. Any other table is left to
        IDCClient.

        Args:
            name: the table's name, such as seg_index.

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
        self._connection.execute(
            f"CREATE OR REPLACE VIEW {name} AS SELECT * FROM read_parquet('{_sql_path(path)}')"
        )
        self._fetched[name] = str(path)

    def _download(self, name: str, url: str) -> str:
        """Download a table into the data folder, all or nothing, and give its path."""
        import duckdb

        path = os.path.join(self._data_dir, f"{name}.parquet")
        part = Path(path + ".part")
        try:
            os.makedirs(self._data_dir, exist_ok=True)
            http.download(url, part, hosts=GITHUB_ASSET_HOSTS)
            try:
                self._connection.execute("SELECT count(*) FROM read_parquet(?)", [str(part)])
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
        """idc-index's IDCClient, for what this class does not answer. It loads the whole index."""
        if self._idc_client is None:
            try:
                from idc_index import IDCClient  # type: ignore[attr-defined,unused-ignore]
            except ImportError as e:
                raise RadgetError("idc-index is not installed: run `radget setup idc`") from e
            self._idc_client = IDCClient.client()
        return self._idc_client

    def __getattr__(self, name: str) -> Any:
        """seg_index once it is fetched, and otherwise IDCClient's attribute of that name.

        seg_index is read on first use.
        """
        if name.startswith("_"):
            raise AttributeError(name)
        if name == "seg_index" and name in self._fetched:
            import pandas as pd

            frame = pd.read_parquet(self._fetched[name])
            setattr(self, name, frame)  # read once
            return frame
        return getattr(self._full(), name)


def table_files(c: Any, names: tuple[str, ...]) -> dict[str, Path | None]:
    """The parquet file behind each table that fetch_index has loaded, None where there is none.

    BundledIndex and IDCClient keep a file for each index. The tests' stand-in does not.
    """
    paths = {name: c.indices_overview.get(name, {}).get("file_path") for name in names}
    return {name: Path(path) if path else None for name, path in paths.items()}
