"""Tests for sources/: local folder, Google Takeout sidecars, and source selection."""
from __future__ import annotations

import json
import unicodedata
from datetime import datetime, timezone
from pathlib import Path

import pytest

from photos_toolkit_mcp_server.sources import get_source, looks_like_takeout
from photos_toolkit_mcp_server.sources.base import DiscoveryStats, SourceError
from photos_toolkit_mcp_server.sources.local_folder import LocalFolderSource
from photos_toolkit_mcp_server.sources.picker import PickerSource
from photos_toolkit_mcp_server.sources.takeout import TakeoutSource

UTC = timezone.utc
JAN_1_2021 = datetime(2021, 1, 1, tzinfo=UTC)
JAN_2_2021 = datetime(2021, 1, 2, tzinfo=UTC)


def touch(path: Path, data: bytes = b"x") -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)


def sidecar(path: Path, title: str, ts: int = 1609459200) -> None:
    body = {"title": title, "photoTakenTime": {"timestamp": str(ts), "formatted": "ignored"}}
    touch(path, json.dumps(body).encode("utf-8"))


def run(source, root: Path, recursive: bool = True):
    stats = DiscoveryStats()
    items = {item.path.name: item for item in source.iter_items(root, recursive, stats)}
    return items, stats


# ---------- local folder ----------

def test_local_folder_lists_images_and_counts_the_rest(tmp_path):
    for name in ("a.jpg", "b.PNG", "sub/c.heic", "clip.mov", "notes.txt", "photo.jpg.json",
                 ".DS_Store", "._a.jpg", "__MACOSX/x.jpg"):
        touch(tmp_path / name)
    items, stats = run(LocalFolderSource(), tmp_path)
    assert set(items) == {"a.jpg", "b.PNG", "c.heic"}
    assert stats.images_found == 3
    assert stats.videos_skipped == 1
    assert stats.other_skipped == 2  # notes.txt and the .json (a plain folder has no sidecars)
    assert all(item.sidecar_taken_at is None for item in items.values())
    assert items["a.jpg"].size == 1


def test_local_folder_not_recursive(tmp_path):
    touch(tmp_path / "a.jpg")
    touch(tmp_path / "sub" / "c.jpg")
    items, _ = run(LocalFolderSource(), tmp_path, recursive=False)
    assert set(items) == {"a.jpg"}


def test_missing_folder_and_file_give_clear_errors(tmp_path):
    with pytest.raises(SourceError, match="not found"):
        list(LocalFolderSource().iter_items(tmp_path / "nope", True, DiscoveryStats()))
    touch(tmp_path / "file.jpg")
    with pytest.raises(SourceError, match="not a folder"):
        list(LocalFolderSource().iter_items(tmp_path / "file.jpg", True, DiscoveryStats()))


def test_symlinked_folders_are_not_followed(tmp_path):
    real = tmp_path / "real"
    touch(real / "a.jpg")
    root = tmp_path / "root"
    root.mkdir()
    try:
        (root / "link").symlink_to(real, target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("this system does not allow creating symbolic links")
    items, _ = run(LocalFolderSource(), root)
    assert items == {}


# ---------- Takeout sidecars ----------

def test_classic_sidecar(tmp_path):
    touch(tmp_path / "IMG_1.jpg")
    sidecar(tmp_path / "IMG_1.jpg.json", "IMG_1.jpg")
    items, stats = run(TakeoutSource(), tmp_path)
    item = items["IMG_1.jpg"]
    assert item.sidecar_taken_at == JAN_1_2021
    assert item.original_name == "IMG_1.jpg"
    assert item.is_edited is False
    assert stats.sidecars_used == 1 and stats.images_without_sidecar == 0


def test_edited_copy_uses_the_originals_sidecar(tmp_path):
    touch(tmp_path / "IMG_2.jpg")
    touch(tmp_path / "IMG_2-edited.jpg")
    sidecar(tmp_path / "IMG_2.jpg.json", "IMG_2.jpg")
    items, stats = run(TakeoutSource(), tmp_path)
    assert items["IMG_2-edited.jpg"].is_edited is True
    assert items["IMG_2-edited.jpg"].sidecar_taken_at == JAN_1_2021
    assert items["IMG_2-edited.jpg"].original_name == "IMG_2.jpg"
    assert items["IMG_2.jpg"].is_edited is False
    assert stats.sidecars_used == 2


def test_localized_edited_suffix(tmp_path):
    touch(tmp_path / "IMG_7-bearbeitet.jpg")
    sidecar(tmp_path / "IMG_7.jpg.json", "IMG_7.jpg")
    items, _ = run(TakeoutSource(), tmp_path)
    assert items["IMG_7-bearbeitet.jpg"].is_edited is True
    assert items["IMG_7-bearbeitet.jpg"].sidecar_taken_at == JAN_1_2021


def test_numbered_duplicates_use_their_own_sidecar(tmp_path):
    touch(tmp_path / "IMG_3.jpg")
    touch(tmp_path / "IMG_3(1).jpg")
    sidecar(tmp_path / "IMG_3.jpg.json", "IMG_3.jpg", ts=1609459200)
    sidecar(tmp_path / "IMG_3.jpg(1).json", "IMG_3.jpg", ts=1609545600)
    items, _ = run(TakeoutSource(), tmp_path)
    assert items["IMG_3.jpg"].sidecar_taken_at == JAN_1_2021
    assert items["IMG_3(1).jpg"].sidecar_taken_at == JAN_2_2021


def test_newer_supplemental_metadata_names(tmp_path):
    touch(tmp_path / "IMG_4.jpg")
    sidecar(tmp_path / "IMG_4.jpg.supplemental-metadata.json", "IMG_4.jpg")
    touch(tmp_path / "IMG_5.jpg")
    sidecar(tmp_path / "IMG_5.jpg.supplemental-meta.json", "IMG_5.jpg")  # cut short
    touch(tmp_path / "IMG_6(1).jpg")
    sidecar(tmp_path / "IMG_6.jpg.supplemental-metadata(1).json", "IMG_6.jpg")
    items, stats = run(TakeoutSource(), tmp_path)
    for name in ("IMG_4.jpg", "IMG_5.jpg", "IMG_6(1).jpg"):
        assert items[name].sidecar_taken_at == JAN_1_2021, name
    assert stats.images_without_sidecar == 0


def test_long_name_with_cut_short_sidecar(tmp_path):
    long_name = "holiday_trip_with_the_whole_family_to_the_beach_2020.jpg"
    assert len(long_name) > 46
    touch(tmp_path / long_name)
    sidecar(tmp_path / (long_name[:46] + ".json"), long_name)
    items, _ = run(TakeoutSource(), tmp_path)
    assert items[long_name].sidecar_taken_at == JAN_1_2021
    assert items[long_name].original_name == long_name


def test_accented_names_match_across_unicode_forms(tmp_path):
    photo = unicodedata.normalize("NFD", "café_1.jpg")   # e + separate accent
    json_name = unicodedata.normalize("NFC", "café_1.jpg.json")  # single é
    touch(tmp_path / photo)
    sidecar(tmp_path / json_name, unicodedata.normalize("NFC", "café_1.jpg"))
    items, _ = run(TakeoutSource(), tmp_path)
    (item,) = items.values()
    assert item.sidecar_taken_at == JAN_1_2021
    assert item.original_name == unicodedata.normalize("NFC", "café_1.jpg")


def test_photo_without_sidecar(tmp_path):
    touch(tmp_path / "lonely.jpg")
    items, stats = run(TakeoutSource(), tmp_path)
    assert items["lonely.jpg"].sidecar_taken_at is None
    assert stats.images_without_sidecar == 1 and stats.sidecars_used == 0


def test_unrelated_sidecar_is_not_used(tmp_path):
    touch(tmp_path / "IMG_10.jpg")
    sidecar(tmp_path / "IMG_1.jpg.json", "IMG_1.jpg")
    touch(tmp_path / "metadata.jpg")
    sidecar(tmp_path / "metadata.json", "album")
    items, _ = run(TakeoutSource(), tmp_path)
    assert items["IMG_10.jpg"].sidecar_taken_at is None
    assert items["metadata.jpg"].sidecar_taken_at is None


def test_broken_sidecars_become_warnings_not_crashes(tmp_path):
    touch(tmp_path / "A.jpg")
    touch(tmp_path / "A.jpg.json", b"{this is not json")
    touch(tmp_path / "B.jpg")
    touch(tmp_path / "B.jpg.json", b"[" * 100_000)         # absurdly nested
    touch(tmp_path / "C.jpg")
    touch(tmp_path / "C.jpg.json", b" " * 1_000_001)       # oversized
    touch(tmp_path / "D.jpg")
    touch(tmp_path / "D.jpg.json", b'["a list, not an object"]')
    items, stats = run(TakeoutSource(), tmp_path)
    assert set(items) == {"A.jpg", "B.jpg", "C.jpg", "D.jpg"}
    assert all(item.sidecar_taken_at is None for item in items.values())
    assert len(stats.warnings) == 4
    assert any("A.jpg.json" in w for w in stats.warnings)
    assert stats.images_without_sidecar == 4


@pytest.mark.parametrize("value", ["0", "abc", "", "99999999999999", "-5"])
def test_implausible_timestamps_are_ignored(tmp_path, value):
    touch(tmp_path / "IMG.jpg")
    body = {"title": "IMG.jpg", "photoTakenTime": {"timestamp": value}}
    touch(tmp_path / "IMG.jpg.json", json.dumps(body).encode())
    items, _ = run(TakeoutSource(), tmp_path)
    assert items["IMG.jpg"].sidecar_taken_at is None
    assert items["IMG.jpg"].original_name == "IMG.jpg"


def test_takeout_counts_videos_but_not_json_files_as_other(tmp_path):
    touch(tmp_path / "movie.mp4")
    sidecar(tmp_path / "movie.mp4.json", "movie.mp4")
    touch(tmp_path / "IMG.jpg")
    items, stats = run(TakeoutSource(), tmp_path)
    assert set(items) == {"IMG.jpg"}
    assert stats.videos_skipped == 1 and stats.other_skipped == 0


def test_takeout_year_and_album_folders_are_both_listed(tmp_path):
    touch(tmp_path / "Photos from 2021" / "IMG_1.jpg")
    touch(tmp_path / "Beach trip" / "IMG_1.jpg")
    stats = DiscoveryStats()
    paths = [i.path for i in TakeoutSource().iter_items(tmp_path, True, stats)]
    assert len(paths) == 2


# ---------- choosing a source ----------

def test_get_source_auto_detects_takeout(tmp_path):
    takeout = tmp_path / "takeout"
    touch(takeout / "IMG_1.jpg")
    sidecar(takeout / "IMG_1.jpg.supplemental-metadata.json", "IMG_1.jpg")
    plain = tmp_path / "plain"
    touch(plain / "IMG_1.jpg")
    assert looks_like_takeout(takeout) is True
    assert looks_like_takeout(plain) is False
    assert isinstance(get_source("auto", takeout), TakeoutSource)
    assert isinstance(get_source("auto", plain), LocalFolderSource)
    assert isinstance(get_source("TAKEOUT", plain), TakeoutSource)
    assert isinstance(get_source("folder", takeout), LocalFolderSource)


def test_get_source_rejects_unknown_kind(tmp_path):
    with pytest.raises(ValueError, match="Unknown source"):
        get_source("dropbox", tmp_path)


def test_picker_is_a_placeholder(tmp_path):
    with pytest.raises(NotImplementedError):
        PickerSource().iter_items(tmp_path, True, DiscoveryStats())