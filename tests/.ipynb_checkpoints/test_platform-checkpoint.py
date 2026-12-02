"""Tests for core/platform.py."""
from __future__ import annotations

import unicodedata

import pytest

from photos_toolkit_mcp_server.core import platform as plat


def test_resolve_user_path_strips_quotes(tmp_path):
    folder = tmp_path / "My Photos"
    folder.mkdir()
    assert plat.resolve_user_path(f'"{folder}"') == folder.resolve()
    assert plat.resolve_user_path(f"'{folder}'") == folder.resolve()


@pytest.mark.skipif(plat.IS_WINDOWS, reason="backslash is the path separator on Windows")
def test_resolve_user_path_unescapes_spaces(tmp_path):
    folder = tmp_path / "My Photos"
    folder.mkdir()
    escaped = str(folder).replace(" ", "\\ ")
    assert plat.resolve_user_path(escaped) == folder.resolve()


def test_resolve_user_path_expands_home(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    assert plat.resolve_user_path("~") == tmp_path.resolve()


def test_normalize_path_text_joins_decomposed_characters():
    decomposed = unicodedata.normalize("NFD", "café.jpg")
    assert decomposed != "café.jpg" or len(decomposed) != len("café.jpg")
    assert plat.normalize_path_text(decomposed) == unicodedata.normalize("NFC", "café.jpg")


def test_windows_long_path_text():
    long_drive = "C:\\" + "a" * 300
    assert plat.windows_long_path_text(long_drive).startswith("\\\\?\\C:\\")
    long_unc = "\\\\server\\share\\x" + "a" * 300
    assert plat.windows_long_path_text(long_unc).startswith("\\\\?\\UNC\\server\\share")
    assert plat.windows_long_path_text("C:\\short") == "C:\\short"
    already = "\\\\?\\C:\\" + "a" * 300
    assert plat.windows_long_path_text(already) == already


def test_to_long_path_is_noop_when_not_windows(tmp_path):
    if not plat.IS_WINDOWS:
        assert plat.to_long_path(tmp_path) == tmp_path


def test_safe_filename():
    assert plat.safe_filename('a<b>c:d"e/f\\g|h?i*j') == "a_b_c_d_e_f_g_h_i_j"
    assert plat.safe_filename("CON") == "_CON"
    assert plat.safe_filename("con.txt") == "_con.txt"
    assert plat.safe_filename("Holiday...") == "Holiday"
    assert plat.safe_filename("...") == "untitled"
    assert plat.safe_filename("") == "untitled"
    long_name = plat.safe_filename("a" * 200 + ".jpg", max_length=50)
    assert len(long_name) == 50
    assert long_name.endswith(".jpg")


def test_format_bytes():
    assert plat.format_bytes(0) == "0 B"
    assert plat.format_bytes(1023) == "1023 B"
    assert plat.format_bytes(1536) == "1.5 KB"
    assert plat.format_bytes(5 * 1024**3) == "5.0 GB"


def test_should_skip_name():
    for junk in (".DS_Store", "._IMG_1.jpg", "__MACOSX", "Thumbs.db"):
        assert plat.should_skip_name(junk)
    assert not plat.should_skip_name("IMG_1.jpg")


def test_is_case_insensitive_fs(tmp_path):
    assert plat.is_case_insensitive_fs(tmp_path) is None  # empty folder: cannot tell
    (tmp_path / "Photo.jpg").write_bytes(b"x")
    assert plat.is_case_insensitive_fs(tmp_path) in (True, False)


def test_free_disk_bytes_works_for_missing_folder(tmp_path):
    assert plat.free_disk_bytes(tmp_path / "does" / "not" / "exist") > 0