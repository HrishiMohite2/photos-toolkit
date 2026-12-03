"""Tests for the library feature: scanning, caching, dates, status."""
from __future__ import annotations

import asyncio
import json
import logging
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest
from conftest import make_base_image
from PIL import Image

from photos_toolkit_mcp_server.core.config import get_settings
from photos_toolkit_mcp_server.core.context import AppContext
from photos_toolkit_mcp_server.core.db import Database
from photos_toolkit_mcp_server.core.imaging import parse_exif_datetime, read_exif_datetime
from photos_toolkit_mcp_server.core.logging import shutdown_logging
from photos_toolkit_mcp_server.features.library import scanner
from photos_toolkit_mcp_server.features.library.scanner import ScanBusyError, run_scan
from photos_toolkit_mcp_server.features.library.tools import get_status
from photos_toolkit_mcp_server.server import create_server
from photos_toolkit_mcp_server.sources.base import SourceError

UTC = timezone.utc


@pytest.fixture
def ctx():
    settings = get_settings()
    settings.ensure_dirs()
    db = Database(settings.db_path)
    db.initialize()
    return AppContext(settings=settings, db=db, logger=logging.getLogger("photos_toolkit.test"))


def photo(path: Path, seed: int = 1, **options) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    make_base_image(seed, (320, 240)).save(path, **options)
    return path


def sidecar(path: Path, title: str, ts: int = 1609459200) -> None:
    path.write_text(json.dumps({"title": title, "photoTakenTime": {"timestamp": str(ts)}}), encoding="utf-8")


def rows(ctx: AppContext) -> dict[str, dict]:
    with ctx.db.session() as conn:
        return {Path(r["path"]).name: dict(r) for r in conn.execute("SELECT * FROM photos")}


# ---------- caching and resuming ----------

def test_first_scan_reads_everything_second_scan_reads_nothing(ctx, tmp_path):
    folder = tmp_path / "photos"
    for n in range(3):
        photo(folder / f"p{n}.jpg", seed=n)
    first = run_scan(ctx, str(folder))
    assert (first.images_found, first.scanned, first.skipped_cached, first.failed) == (3, 3, 0, 0)
    assert first.source == "folder"
    second = run_scan(ctx, str(folder))
    assert (second.scanned, second.skipped_cached) == (0, 3)
    saved = rows(ctx)["p0.jpg"]
    assert len(saved["phash"]) == 16 and len(saved["sha256"]) == 64
    assert (saved["width"], saved["height"], saved["format"]) == (320, 240, "JPEG")


def test_changed_files_are_read_again(ctx, tmp_path):
    folder = tmp_path / "photos"
    changed = photo(folder / "a.jpg", seed=1)
    touched = photo(folder / "b.jpg", seed=2)
    photo(folder / "c.jpg", seed=3)
    run_scan(ctx, str(folder))
    old_sha = rows(ctx)["a.jpg"]["sha256"]

    photo(changed, seed=9)                       # different content
    stat = touched.stat()                         # same content, newer modified time
    os.utime(touched, ns=(stat.st_atime_ns, stat.st_mtime_ns + 5_000_000_000))
    result = run_scan(ctx, str(folder))
    assert (result.scanned, result.skipped_cached) == (2, 1)
    assert rows(ctx)["a.jpg"]["sha256"] != old_sha


def test_limit_stops_early_and_the_next_run_continues(ctx, tmp_path):
    folder = tmp_path / "photos"
    for n in range(5):
        photo(folder / f"p{n}.jpg", seed=n)
    first = run_scan(ctx, str(folder), limit=2)
    assert (first.scanned, first.hit_limit, first.remaining) == (2, True, 3)
    assert any("run the same scan again" in n for n in first.notes)
    second = run_scan(ctx, str(folder), limit=2)
    assert (second.scanned, second.skipped_cached, second.remaining) == (2, 2, 1)
    third = run_scan(ctx, str(folder))
    assert (third.scanned, third.skipped_cached, third.hit_limit) == (1, 4, False)
    assert len(rows(ctx)) == 5


def test_batches_are_committed_as_the_scan_goes(ctx, tmp_path, monkeypatch):
    """If a scan dies half way, finished batches are kept and the next run continues."""
    monkeypatch.setenv("PHOTOS_TOOLKIT_BATCH_SIZE", "2")
    get_settings.cache_clear()
    batch_ctx = AppContext(get_settings(), ctx.db, ctx.logger)
    folder = tmp_path / "photos"
    for n in range(5):
        photo(folder / f"p{n}.jpg", seed=n)
    real_read = scanner.read_photo
    calls = {"n": 0}

    def dies_on_fourth_photo(item):
        calls["n"] += 1
        if calls["n"] == 4:
            raise KeyboardInterrupt  # not an Exception: read_photo's safety net does not catch it
        return real_read(item)

    monkeypatch.setattr(scanner, "read_photo", dies_on_fourth_photo)
    with pytest.raises(KeyboardInterrupt):
        run_scan(batch_ctx, str(folder))
    assert len(rows(ctx)) == 2                   # the first batch of 2 survived
    monkeypatch.setattr(scanner, "read_photo", real_read)
    resumed = run_scan(batch_ctx, str(folder))
    assert (resumed.scanned, resumed.skipped_cached) == (3, 2)
    assert not scanner.SCAN_LOCK.locked()         # the lock is released even after a crash


def test_progress_is_reported_per_batch(ctx, tmp_path, monkeypatch):
    monkeypatch.setenv("PHOTOS_TOOLKIT_BATCH_SIZE", "2")
    get_settings.cache_clear()
    batch_ctx = AppContext(get_settings(), ctx.db, ctx.logger)
    folder = tmp_path / "photos"
    for n in range(5):
        photo(folder / f"p{n}.jpg", seed=n)
    seen: list[tuple[int, int]] = []
    run_scan(batch_ctx, str(folder), progress=lambda done, total, msg: seen.append((done, total)))
    assert seen == [(0, 5), (2, 5), (4, 5), (5, 5)]


# ---------- dates ----------

def test_date_comes_from_sidecar_then_exif_then_file_time(ctx, tmp_path):
    folder = tmp_path / "takeout"
    photo(folder / "with_sidecar.jpg", seed=1)
    sidecar(folder / "with_sidecar.jpg.json", "with_sidecar.jpg", ts=1609459200)

    exif = Image.Exif()
    exif.get_ifd(0x8769)[0x9003] = "2019:07:04 10:30:00"
    photo(folder / "with_exif.jpg", seed=2, exif=exif)
    photo(folder / "plain.jpg", seed=3)

    result = run_scan(ctx, str(folder))
    assert result.source == "takeout"
    assert (result.sidecars_used, result.images_without_sidecar) == (1, 2)
    saved = rows(ctx)
    assert (saved["with_sidecar.jpg"]["taken_at_source"], saved["with_sidecar.jpg"]["taken_at"]) == (
        "sidecar", "2021-01-01T00:00:00+00:00")
    assert saved["with_sidecar.jpg"]["original_name"] == "with_sidecar.jpg"
    assert (saved["with_exif.jpg"]["taken_at_source"], saved["with_exif.jpg"]["taken_at"]) == (
        "exif", "2019-07-04T10:30:00+00:00")
    assert saved["plain.jpg"]["taken_at_source"] == "file"
    assert saved["plain.jpg"]["taken_at"] is not None
    assert any("no .json sidecar" in n for n in result.notes)


def test_sidecar_added_later_improves_the_date_without_rereading(ctx, tmp_path):
    folder = tmp_path / "photos"
    photo(folder / "a.jpg", seed=1)
    run_scan(ctx, str(folder), source="folder")
    assert rows(ctx)["a.jpg"]["taken_at_source"] == "file"

    sidecar(folder / "a.jpg.json", "a.jpg", ts=1609459200)
    result = run_scan(ctx, str(folder))   # auto now detects Takeout
    assert (result.scanned, result.skipped_cached, result.metadata_updated) == (0, 1, 1)
    assert rows(ctx)["a.jpg"]["taken_at_source"] == "sidecar"
    assert rows(ctx)["a.jpg"]["taken_at"] == "2021-01-01T00:00:00+00:00"


def test_edited_copy_is_flagged(ctx, tmp_path):
    folder = tmp_path / "takeout"
    photo(folder / "IMG_1.jpg", seed=1)
    photo(folder / "IMG_1-edited.jpg", seed=2)
    sidecar(folder / "IMG_1.jpg.json", "IMG_1.jpg")
    run_scan(ctx, str(folder))
    saved = rows(ctx)
    assert (saved["IMG_1-edited.jpg"]["is_edited"], saved["IMG_1.jpg"]["is_edited"]) == (1, 0)
    assert get_status(ctx).edited_copies == 1


@pytest.mark.parametrize("raw, expected", [
    ("2021:01:31 14:05:09", datetime(2021, 1, 31, 14, 5, 9, tzinfo=UTC)),
    (b"2021:01:31 14:05:09\x00", datetime(2021, 1, 31, 14, 5, 9, tzinfo=UTC)),
    ("0000:00:00 00:00:00", None), ("garbage", None), ("", None), (None, None), (12345, None),
    ("1900:01:01 00:00:00", None),
])
def test_parse_exif_datetime(raw, expected):
    assert parse_exif_datetime(raw) == expected


def test_read_exif_datetime_on_files(tmp_path):
    assert read_exif_datetime(photo(tmp_path / "none.jpg")) is None
    assert read_exif_datetime(tmp_path / "missing.jpg") is None
    (tmp_path / "bad.jpg").write_bytes(b"not an image")
    assert read_exif_datetime(tmp_path / "bad.jpg") is None


# ---------- bad input and odd files ----------

def test_unreadable_photos_are_counted_not_fatal_and_not_indexed(ctx, tmp_path):
    folder = tmp_path / "photos"
    photo(folder / "good.jpg", seed=1)
    (folder / "broken.jpg").write_bytes(b"this is not an image")
    data = (folder / "good.jpg").read_bytes()
    (folder / "cut.jpg").write_bytes(data[: len(data) // 2])
    result = run_scan(ctx, str(folder))
    assert (result.scanned, result.failed) == (1, 2)
    assert set(rows(ctx)) == {"good.jpg"}
    assert any("broken.jpg" in w for w in result.warnings)


def test_a_photo_that_becomes_unreadable_leaves_the_index(ctx, tmp_path):
    folder = tmp_path / "photos"
    target = photo(folder / "a.jpg", seed=1)
    run_scan(ctx, str(folder))
    assert "a.jpg" in rows(ctx)
    target.write_bytes(b"corrupted later")
    result = run_scan(ctx, str(folder))
    assert result.failed == 1
    assert rows(ctx) == {}


def test_videos_and_other_files_are_counted(ctx, tmp_path):
    folder = tmp_path / "photos"
    photo(folder / "a.jpg")
    (folder / "clip.mov").write_bytes(b"x")
    (folder / "notes.txt").write_bytes(b"x")
    result = run_scan(ctx, str(folder))
    assert (result.skipped_videos, result.skipped_unsupported, result.scanned) == (1, 1, 1)
    assert any("video" in n for n in result.notes)


def test_exact_copies_are_two_rows_with_the_same_sha(ctx, tmp_path):
    folder = tmp_path / "photos"
    original = photo(folder / "a.jpg", seed=1)
    (folder / "b.jpg").write_bytes(original.read_bytes())
    run_scan(ctx, str(folder))
    saved = rows(ctx)
    assert saved["a.jpg"]["sha256"] == saved["b.jpg"]["sha256"]
    assert len(saved) == 2


def test_unicode_and_spaces_in_names(ctx, tmp_path):
    folder = tmp_path / "Mes photos été"
    photo(folder / "fête 🎉.jpg", seed=1)
    result = run_scan(ctx, str(folder))
    assert result.scanned == 1 and result.failed == 0


def test_original_files_are_never_modified(ctx, tmp_path):
    folder = tmp_path / "photos"
    paths = [photo(folder / f"p{n}.jpg", seed=n) for n in range(3)]
    before = {p: (p.read_bytes(), p.stat().st_mtime_ns) for p in paths}
    run_scan(ctx, str(folder))
    run_scan(ctx, str(folder))
    assert {p: (p.read_bytes(), p.stat().st_mtime_ns) for p in paths} == before
    assert sorted(x.name for x in folder.iterdir()) == ["p0.jpg", "p1.jpg", "p2.jpg"]


def test_bad_arguments_give_clear_errors(ctx, tmp_path):
    with pytest.raises(SourceError, match="not found"):
        run_scan(ctx, str(tmp_path / "nope"))
    with pytest.raises(ValueError, match="limit"):
        run_scan(ctx, str(tmp_path), limit=0)
    with pytest.raises(ValueError, match="Unknown source"):
        run_scan(ctx, str(tmp_path), source="dropbox")


def test_a_second_scan_at_the_same_time_is_refused(ctx, tmp_path):
    assert scanner.SCAN_LOCK.acquire(blocking=False)
    try:
        with pytest.raises(ScanBusyError):
            run_scan(ctx, str(tmp_path))
    finally:
        scanner.SCAN_LOCK.release()


# ---------- forgetting files that are gone ----------

def test_deleted_files_leave_the_index_after_a_complete_scan(ctx, tmp_path):
    folder = tmp_path / "photos"
    gone = photo(folder / "gone.jpg", seed=1)
    photo(folder / "stays.jpg", seed=2)
    run_scan(ctx, str(folder))
    gone.unlink()
    result = run_scan(ctx, str(folder))
    assert result.removed_from_index == 1
    assert set(rows(ctx)) == {"stays.jpg"}


def test_nothing_is_forgotten_when_the_scan_was_cut_short(ctx, tmp_path):
    folder = tmp_path / "photos"
    gone = photo(folder / "gone.jpg", seed=1)
    for n in range(3):
        photo(folder / f"p{n}.jpg", seed=10 + n)
    run_scan(ctx, str(folder))
    gone.unlink()
    photo(folder / "new1.jpg", seed=20)
    photo(folder / "new2.jpg", seed=21)
    result = run_scan(ctx, str(folder), limit=1)
    assert result.hit_limit and result.removed_from_index == 0
    assert "gone.jpg" in rows(ctx)
    assert any("not found in the folder" in n for n in result.notes)


def test_a_non_recursive_scan_does_not_forget_subfolders(ctx, tmp_path):
    folder = tmp_path / "photos"
    photo(folder / "top.jpg", seed=1)
    photo(folder / "sub" / "deep.jpg", seed=2)
    run_scan(ctx, str(folder))
    result = run_scan(ctx, str(folder), recursive=False)
    assert (result.images_found, result.removed_from_index) == (1, 0)
    assert set(rows(ctx)) == {"top.jpg", "deep.jpg"}


def test_a_sibling_folder_with_a_similar_name_is_left_alone(ctx, tmp_path):
    photo(tmp_path / "photos" / "a.jpg", seed=1)
    photo(tmp_path / "photos2" / "b.jpg", seed=2)
    run_scan(ctx, str(tmp_path / "photos"))
    run_scan(ctx, str(tmp_path / "photos2"))
    (tmp_path / "photos" / "a.jpg").unlink()
    result = run_scan(ctx, str(tmp_path / "photos"))
    assert result.removed_from_index == 1
    assert set(rows(ctx)) == {"b.jpg"}


# ---------- status ----------

def test_status_of_an_empty_and_a_filled_library(ctx, tmp_path):
    empty = get_status(ctx)
    assert empty.total_photos == 0 and any("empty" in n for n in empty.notes)

    folder = tmp_path / "takeout"
    photo(folder / "a.jpg", seed=1)
    photo(folder / "b.png", seed=2)
    sidecar(folder / "a.jpg.json", "a.jpg", ts=1609459200)
    sidecar(folder / "b.png.json", "b.png", ts=1612137600)
    run_scan(ctx, str(folder))
    status = get_status(ctx)
    assert status.total_photos == 2
    assert status.formats == {"JPEG": 1, "PNG": 1} or status.formats == {"PNG": 1, "JPEG": 1}
    assert status.taken_at_sources == {"sidecar": 2}
    assert status.earliest_taken_at == datetime(2021, 1, 1, tzinfo=UTC)
    assert status.latest_taken_at == datetime(2021, 2, 1, tzinfo=UTC)
    assert status.total_size_bytes > 0
    assert status.last_scan_at is not None and status.last_scan_folder == str(folder.resolve())
    assert status.database_path == str(get_settings().db_path)


# ---------- through the MCP server ----------

@pytest.fixture
def server():
    mcp = create_server()
    yield mcp
    shutdown_logging()


def test_tools_and_resource_are_registered(server):
    names = {t.name for t in asyncio.run(server.list_tools())}
    assert {"library_scan_folder", "library_get_status"} <= names
    uris = {str(r.uri) for r in asyncio.run(server.list_resources())}
    assert "photo://library/stats" in uris


def test_scan_tool_end_to_end_and_resource(server, tmp_path):
    folder = tmp_path / "photos"
    photo(folder / "a.jpg", seed=1)
    out = asyncio.run(server.call_tool("library_scan_folder", {"path": str(folder)})).structured_content
    assert (out["scanned"], out["failed"], out["source"]) == (1, 0, "folder")
    status = asyncio.run(server.call_tool("library_get_status", {})).structured_content
    assert status["total_photos"] == 1
    stats = json.loads(asyncio.run(server.read_resource("photo://library/stats"))[0].content)
    assert stats["total_photos"] == 1


def test_scan_tool_error_message_reaches_the_caller(server, tmp_path):
    with pytest.raises(Exception) as caught:
        asyncio.run(server.call_tool("library_scan_folder", {"path": str(tmp_path / "nope")}))
    assert "Folder not found" in str(caught.value)


def test_over_stdio_with_progress_and_clean_error(tmp_path):
    """The real thing: a client starts the server as a subprocess, like the web app will."""
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    folder = tmp_path / "photos"
    for n in range(5):
        photo(folder / f"p{n}.jpg", seed=n)

    async def go():
        params = StdioServerParameters(
            command=sys.executable, args=["-m", "photos_toolkit_mcp_server"],
            env={**os.environ, "PHOTOS_TOOLKIT_BATCH_SIZE": "2"},
        )
        progress: list[tuple[float, float | None, str | None]] = []

        async def on_progress(done, total, message):
            progress.append((done, total, message))

        async with stdio_client(params) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()
                scan = await session.call_tool(
                    "library_scan_folder", {"path": str(folder)}, progress_callback=on_progress)
                bad = await session.call_tool("library_scan_folder", {"path": str(tmp_path / "nope")})
                status = await session.call_tool("library_get_status", {})
        return scan, progress, bad, status

    scan, progress, bad, status = asyncio.run(go())
    assert scan.structured_content["scanned"] == 5
    assert [p[0] for p in progress] == [0, 2, 4, 5] and all(p[1] == 5 for p in progress)
    assert "Read 4 of 5" in progress[2][2]
    assert bad.is_error and "Folder not found" in bad.content[0].text
    assert status.structured_content["total_photos"] == 5