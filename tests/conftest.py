"""Fixtures shared by the test modules."""

import pytest

from radget import catalog
from tests import site_helpers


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
