"""Tests for albums_suggest / albums_create_local and the output-folder rules."""
from __future__ import annotations

import asyncio
import os
import shutil
from pathlib import Path

import pytest

from photos_toolkit_mcp_server.core.logging import shutdown_logging
from photos_toolkit_mcp_server.core.outputs import OutputDirError, resolve_output_dir
from photos_toolkit_mcp_server.features.albums import linking, service
from photos_toolkit_mcp_server.features.albums.service import AlbumError
from photos_toolkit_mcp_server.features.library.scanner import run_scan
from photos_toolkit_mcp_server.features.match import service as match
from photos_toolkit_mcp_server.server import create_server


@pytest.fixture
def groups(ctx, make_library):
    folder = make_library(["original", "resized", "recompressed", "unrelated"])
    run_scan(ctx, str(folder))
    match.find_groups(ctx, mode="similar")
    return folder


def snapshot(folder: Path) -> dict:
    return {p.name: (p.read_bytes(), p.stat().st_mtime_ns) for p in folder.iterdir()}


# ---------- choosing the output folder ----------

def test_output_dir_priority_and_validation(tmp_path):
    default = tmp_path / "default"
    assert resolve_output_dir(None, default) == (default, False)
    assert resolve_output_dir("  ", default) == (default, False)
    chosen = tmp_path / "mine"
    assert resolve_output_dir(f'"{chosen}"', default) == (chosen.resolve(), True)
    with pytest.raises(OutputDirError, match="full path"):
        resolve_output_dir("relative/albums", default)
    (tmp_path / "afile").write_text("x")
    with pytest.raises(OutputDirError, match="is a file"):
        resolve_output_dir(str(tmp_path / "afile"), default)
    with pytest.raises(OutputDirError, match="top of a drive"):
        resolve_output_dir(os.path.abspath(os.sep), default)


def test_environment_variable_sets_the_default(tmp_path, monkeypatch):
    from photos_toolkit_mcp_server.core.config import Settings
    monkeypatch.setenv("PHOTOS_TOOLKIT_ALBUMS_DIR", str(tmp_path / "from-env"))
    assert Settings.from_env().albums_dir == (tmp_path / "from-env").resolve()


def test_output_inside_a_scanned_folder_is_refused(ctx, groups):
    with pytest.raises(AlbumError, match="inside a photo folder"):
        service.suggest(ctx, str(groups / "albums"))
    with pytest.raises(AlbumError, match="inside a photo folder"):
        service.create_local(ctx, str(groups), dry_run=True)


# ---------- suggest ----------

def test_suggest_plans_albums_and_creates_nothing(ctx, groups, tmp_path):
    out = tmp_path / "out"
    result = service.suggest(ctx, str(out))
    assert result.output_dir_chosen_by_caller and result.albums_total == 1
    (album,) = result.albums
    assert album.album_name.startswith("Similar 0") and album.album_name.endswith("original")
    assert Path(album.folder).parent == out.resolve()
    assert album.photo_count == 3 and sum(m.is_keeper for m in album.members) == 1
    assert not out.exists()


def test_suggest_without_results_is_a_clear_error(ctx):
    with pytest.raises(AlbumError, match="match_find_groups"):
        service.suggest(ctx)


def test_default_folder_is_used_when_none_is_given(ctx, groups):
    result = service.suggest(ctx)
    assert not result.output_dir_chosen_by_caller
    assert result.output_dir == str(ctx.settings.albums_dir)


# ---------- create: safety ----------

def test_dry_run_is_the_default_and_creates_nothing(ctx, groups, tmp_path):
    out = tmp_path / "out"
    result = service.create_local(ctx, str(out))
    assert result.dry_run and result.files_created == 0 and result.albums_planned == 1
    assert not out.exists()
    assert any("Nothing was created" in n for n in result.notes)


def test_real_run_needs_confirm(ctx, groups, tmp_path):
    with pytest.raises(AlbumError, match="dry_run=false AND confirm=true"):
        service.create_local(ctx, str(tmp_path / "out"), dry_run=False)
    assert not (tmp_path / "out").exists()


def test_originals_are_never_changed(ctx, groups, tmp_path):
    before = snapshot(groups)
    service.create_local(ctx, str(tmp_path / "out"), dry_run=False, confirm=True, link_mode="copy")
    service.create_local(ctx, str(tmp_path / "out"), dry_run=False, confirm=True, link_mode="symlink")
    assert snapshot(groups) == before


# ---------- create: results ----------

def symlinks_allowed(tmp_path: Path) -> bool:
    try:
        (tmp_path / "probe-link").symlink_to(tmp_path)
    except (OSError, NotImplementedError):
        return False
    return True


def test_creates_links_with_the_chosen_mode(ctx, groups, tmp_path):
    if not symlinks_allowed(tmp_path):
        pytest.skip("this system does not allow creating symbolic links")
    out = tmp_path / "deep" / "out"
    # ... the rest of the test stays the same
    result = service.create_local(ctx, str(out), dry_run=False, confirm=True, link_mode="symlink")
    assert result.files_created == 3 and result.created_by_method == {"symlink": 3}
    (album,) = result.albums
    files = sorted(Path(album.folder).iterdir())
    assert [f.name for f in files] == ["original.jpg", "recompressed.jpg", "resized.jpg"]
    assert all(f.is_symlink() for f in files)
    assert (Path(album.folder) / "original.jpg").read_bytes() == (groups / "original.jpg").read_bytes()
    assert any("link breaks" in n for n in result.notes)


def test_copy_and_hardlink_modes(ctx, groups, tmp_path):
    copied = service.create_local(ctx, str(tmp_path / "c"), dry_run=False, confirm=True, link_mode="copy")
    assert copied.created_by_method == {"copy": 3}
    f = Path(copied.albums[0].folder) / "original.jpg"
    assert not f.is_symlink() and not os.path.samefile(f, groups / "original.jpg")
    linked = service.create_local(ctx, str(tmp_path / "h"), dry_run=False, confirm=True, link_mode="hardlink")
    assert linked.created_by_method == {"hardlink": 3}
    assert os.path.samefile(Path(linked.albums[0].folder) / "original.jpg", groups / "original.jpg")


def test_auto_mode_falls_back_when_symlinks_fail(ctx, groups, tmp_path, monkeypatch):
    def no_symlink(*a, **k):
        raise OSError("symlinks not allowed")
    monkeypatch.setattr(os, "symlink", no_symlink)
    hard = service.create_local(ctx, str(tmp_path / "a"), dry_run=False, confirm=True)
    assert hard.created_by_method == {"hardlink": 3}
    monkeypatch.setattr(os, "link", no_symlink)
    copied = service.create_local(ctx, str(tmp_path / "b"), dry_run=False, confirm=True)
    assert copied.created_by_method == {"copy": 3} and any("copied" in n for n in copied.notes)


def test_running_twice_is_safe(ctx, groups, tmp_path):
    out = str(tmp_path / "out")
    first = service.create_local(ctx, out, dry_run=False, confirm=True)
    second = service.create_local(ctx, out, dry_run=False, confirm=True)
    assert first.files_created == 3
    assert second.files_created == 0 and second.files_already_there == 3 and second.albums_created == 0


def test_an_existing_different_file_is_never_overwritten(ctx, groups, tmp_path):
    out = tmp_path / "out"
    plan = service.suggest(ctx, str(out)).albums[0]
    album = Path(plan.folder)
    album.mkdir(parents=True)
    (album / "original.jpg").write_bytes(b"my own file")
    result = service.create_local(ctx, str(out), dry_run=False, confirm=True, link_mode="copy")
    assert (album / "original.jpg").read_bytes() == b"my own file"
    assert (album / "original (2).jpg").exists() and result.files_created == 3


def test_same_file_name_from_two_folders_gets_a_suffix(ctx, make_library, sample_images, tmp_path):
    folder = make_library(["original"])
    (folder / "sub").mkdir()
    shutil.copyfile(sample_images["resized"], folder / "sub" / "original.jpg")  # same name, similar look
    run_scan(ctx, str(folder))
    match.find_groups(ctx, mode="similar")
    result = service.create_local(ctx, str(tmp_path / "out"), dry_run=False, confirm=True, link_mode="copy")
    names = sorted(p.name for p in Path(result.albums[0].folder).iterdir())
    assert names == ["original (2).jpg", "original.jpg"]


def test_missing_originals_are_skipped_and_reported(ctx, groups, tmp_path):
    (groups / "resized.jpg").unlink()
    result = service.create_local(ctx, str(tmp_path / "out"), dry_run=False, confirm=True, link_mode="copy")
    assert result.files_created == 2 and result.files_missing == 1 and result.files_failed == 0


def test_group_ids_and_filters(ctx, groups, tmp_path):
    gid = service.suggest(ctx).albums[0].group_id
    assert service.create_local(ctx, str(tmp_path / "o"), group_ids=[gid]).albums_planned == 1
    with pytest.raises(AlbumError, match="not found"):
        service.create_local(ctx, str(tmp_path / "o"), group_ids=[gid, 9999])
    assert service.create_local(ctx, str(tmp_path / "o"), match_type="exact").albums_planned == 0


def test_album_copy_groups_are_not_turned_into_albums(ctx, tmp_path, sample_images):
    root = tmp_path / "takeout"
    for f in ("Photos from 2021", "Trip"):
        (root / f).mkdir(parents=True)
        shutil.copyfile(sample_images["original"], root / f / "IMG_1.jpg")
    run_scan(ctx, str(root))
    match.find_groups(ctx, mode="exact", include_album_copies=True)
    assert service.suggest(ctx, str(tmp_path / "o")).albums_total == 0


def test_explicit_copy_mode_checks_free_space(ctx, groups, tmp_path, monkeypatch):
    monkeypatch.setattr(service, "free_disk_bytes", lambda p: 10)
    with pytest.raises(AlbumError, match="Not enough free disk space"):
        service.create_local(ctx, str(tmp_path / "o"), dry_run=False, confirm=True, link_mode="copy")


def test_place_file_never_overwrites(tmp_path):
    a, b = tmp_path / "a.txt", tmp_path / "b.txt"
    a.write_text("a"); b.write_text("b")
    with pytest.raises(FileExistsError):
        linking.place_file(a, b)
    assert b.read_text() == "b"


# ---------- through the MCP server ----------

def test_tools_through_the_server(ctx, groups, tmp_path):
    server = create_server()
    try:
        names = {t.name for t in asyncio.run(server.list_tools())}
        assert {"albums_suggest", "albums_create_local"} <= names
        assert "albums_organize_by_similarity" in {p.name for p in asyncio.run(server.list_prompts())}
        out = str(tmp_path / "via-mcp")
        call = lambda tool, **a: asyncio.run(server.call_tool(tool, a)).structured_content
        match_found = call("match_find_groups", mode="similar")
        assert match_found["groups_total"] == 1
        plan = call("albums_create_local", output_dir=out)
        assert plan["dry_run"] and not Path(out).exists()
        done = call("albums_create_local", output_dir=out, dry_run=False, confirm=True, link_mode="copy")
        assert done["files_created"] == 3
        with pytest.raises(Exception, match="confirm=true"):
            asyncio.run(server.call_tool("albums_create_local", {"output_dir": out, "dry_run": False}))
        with pytest.raises(Exception, match="full path"):
            asyncio.run(server.call_tool("albums_suggest", {"output_dir": "relative"}))
    finally:
        shutdown_logging()