"""Shared test setup."""
from __future__ import annotations

import pytest

from photos_toolkit_mcp_server.core.config import get_settings


@pytest.fixture(autouse=True)
def isolated_data_dir(tmp_path, monkeypatch):
    """Every test gets its own empty app-data folder, never the real one."""
    monkeypatch.setenv("PHOTOS_TOOLKIT_DATA_DIR", str(tmp_path / "app-data"))
    for name in ("CACHE_DIR", "LOG_DIR", "REPORTS_DIR", "ALBUMS_DIR"):
        monkeypatch.delenv(f"PHOTOS_TOOLKIT_{name}", raising=False)
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()