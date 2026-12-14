"""Fixtures shared by the test modules."""

import itertools
import sys
import tempfile
from pathlib import Path

import pytest

from radget.discovery import catalog, vocabulary
from tests import site_helpers

TERM_FIXTURES = Path(__file__).resolve().parent / "fixtures" / "terms"


# A Windows path stops at 260 characters unless long paths are enabled, and radget's folders under
# pytest's long temporary names can be longer. So there each test gets a folder with a short path.
if sys.platform == "win32":
    NUMBERS = itertools.count()

    @pytest.fixture(scope="session")
    def short_temp():
        with tempfile.TemporaryDirectory(prefix="rg", ignore_cleanup_errors=True) as folder:
            yield Path(folder).resolve()

    @pytest.fixture
    def tmp_path(short_temp):
        folder = short_temp / str(next(NUMBERS))
        folder.mkdir()
        return folder


@pytest.fixture(autouse=True)
def no_site_from_the_environment(monkeypatch):
    """Tests see the bundled registry as a stranger does, whatever the developer's shell exports."""
    for name in ("RADGET_SITE", "RADGET_ROOT", "RADGET_CONFIG"):
        monkeypatch.delenv(name, raising=False)


@pytest.fixture
def site(tmp_path, monkeypatch):
    """A site file (tests/site_helpers.py) in force through RADGET_SITE; returns its path."""
    path = site_helpers.write(tmp_path / "site.toml")
    monkeypatch.setenv("RADGET_SITE", str(path))
    return path


@pytest.fixture
def bundle(tmp_path, monkeypatch):
    """Copies of the bundled catalog, its lock, its additions and its rejections, which a test may change."""
    for attr in ("CATALOG", "LOCK", "ADDITIONS", "REJECTED"):
        src = getattr(catalog, attr)
        dst = tmp_path / src.name
        dst.write_bytes(src.read_bytes())
        monkeypatch.setattr(catalog, attr, dst)
    catalog.load.cache_clear()
    yield tmp_path
    catalog.load.cache_clear()


@pytest.fixture
def idc_terms(monkeypatch):
    """The made-up term table, synonyms and lock of tests/fixtures/terms/ in force as radget.discovery.vocabulary reads them."""
    for attr, name in (
        ("TABLE", "idc_terms.tsv"),
        ("SYNONYMS", "idc_term_synonyms.tsv"),
        ("LOCK", "idc_terms.lock.json"),
    ):
        monkeypatch.setattr(vocabulary, attr, TERM_FIXTURES / name)
    for read in (vocabulary.table, vocabulary.synonyms, vocabulary.lock):
        read.cache_clear()
    yield TERM_FIXTURES
    for read in (vocabulary.table, vocabulary.synonyms, vocabulary.lock):
        read.cache_clear()
