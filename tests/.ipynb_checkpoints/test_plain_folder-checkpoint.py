"""A plain folder of photos (no Google Takeout files) works from scan to match."""
from __future__ import annotations

from photos_toolkit_mcp_server.features.library.scanner import run_scan
from photos_toolkit_mcp_server.features.match import service


def test_plain_folder_scan_then_match(ctx, make_library):
    folder = make_library(["original", "resized", "unrelated"])
    (folder / "holiday").mkdir()
    result = run_scan(ctx, str(folder))
    assert result.source == "folder" and result.scanned == 3
    assert any("plain folder" in n and "normal" in n for n in result.notes)
    assert any("match_find_groups" in n for n in result.notes)
    found = service.find_groups(ctx)
    assert found.groups_total == 1 and found.fallback_used
    assert {m.file_name for m in found.groups[0].members} == {"original.jpg", "resized.jpg"}


def test_plain_folder_without_matches_says_so(ctx, make_library):
    folder = make_library(["original", "unrelated"])
    run_scan(ctx, str(folder))
    found = service.find_groups(ctx)
    assert found.groups_total == 0 and "0 groups" in found.message