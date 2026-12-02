"""Tests for core/config.py, core/db.py, core/logging.py and core/models.py."""
from __future__ import annotations

import pytest

from photos_toolkit_mcp_server.core.config import get_settings
from photos_toolkit_mcp_server.core.db import MIGRATIONS, Database
from photos_toolkit_mcp_server.core.logging import (
    get_logger,
    safe_text,
    setup_logging,
    shutdown_logging,
)
from photos_toolkit_mcp_server.core.models import PhotoRecord


def test_settings_follow_data_dir_override(tmp_path):
    settings = get_settings()
    base = (tmp_path / "app-data").resolve()
    assert settings.data_dir == base
    assert settings.cache_dir == base / "cache"
    assert settings.log_dir == base / "logs"
    assert settings.db_path == base / "library.sqlite3"
    assert settings.thumbs_dir == base / "cache" / "thumbnails"


def test_settings_individual_override(tmp_path, monkeypatch):
    monkeypatch.setenv("PHOTOS_TOOLKIT_CACHE_DIR", str(tmp_path / "my-cache"))
    get_settings.cache_clear()
    assert get_settings().cache_dir == (tmp_path / "my-cache").resolve()


def test_settings_bad_number_gives_clear_error(monkeypatch):
    monkeypatch.setenv("PHOTOS_TOOLKIT_THUMB_SIZE", "abc")
    get_settings.cache_clear()
    with pytest.raises(ValueError, match="PHOTOS_TOOLKIT_THUMB_SIZE"):
        get_settings()


def test_ensure_dirs_creates_folders():
    settings = get_settings()
    settings.ensure_dirs()
    for folder in (settings.data_dir, settings.cache_dir, settings.log_dir,
                   settings.reports_dir, settings.thumbs_dir, settings.models_dir):
        assert folder.is_dir()
    assert not settings.albums_dir.exists()  # only created when albums are really written


def test_database_initialize_is_idempotent(tmp_path):
    db = Database(tmp_path / "t.sqlite3")
    assert db.initialize() == len(MIGRATIONS)
    assert db.initialize() == len(MIGRATIONS)
    with db.session() as conn:
        tables = {r["name"] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert {"photos", "scans"} <= tables
    assert db.schema_version() == len(MIGRATIONS)


def test_session_rolls_back_on_error(tmp_path):
    db = Database(tmp_path / "t.sqlite3")
    db.initialize()
    with pytest.raises(RuntimeError):
        with db.session() as conn:
            conn.execute("INSERT INTO scans (folder, started_at) VALUES ('x', 'now')")
            raise RuntimeError("boom")
    with db.session() as conn:
        assert conn.execute("SELECT COUNT(*) FROM scans").fetchone()[0] == 0


def test_safe_text_removes_control_characters_and_limits_length():
    assert safe_text("evil\nINFO fake line") == "evil?INFO fake line"
    assert len(safe_text("x" * 500, max_len=50)) == 50


def test_logging_goes_to_stderr_not_stdout(tmp_path, capsys):
    try:
        setup_logging(tmp_path / "logs", "INFO", force=True)
        get_logger("test").warning("hello from the test")
        out, err = capsys.readouterr()
        assert out == ""
        assert "hello from the test" in err
        assert (tmp_path / "logs" / "photos-toolkit.log").exists()
    finally:
        shutdown_logging()  # releases the log file (important on Windows)


def test_photo_record_pixels():
    record = PhotoRecord(
        path="a.jpg", size=1, mtime_ns=1, sha256="s", phash="0" * 16,
        dhash="0" * 16, width=4000, height=3000, format="JPEG",
    )
    assert record.pixels == 12_000_000