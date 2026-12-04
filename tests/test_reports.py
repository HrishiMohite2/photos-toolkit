"""Tests for reports_export, the renderers and the latest-report resource."""
from __future__ import annotations

import asyncio
import csv
import io
import json
from pathlib import Path

import pytest

from photos_toolkit_mcp_server.core.db import MIGRATIONS
from photos_toolkit_mcp_server.core.logging import shutdown_logging
from photos_toolkit_mcp_server.features.library.scanner import run_scan
from photos_toolkit_mcp_server.features.match import service as match
from photos_toolkit_mcp_server.features.reports import render, service
from photos_toolkit_mcp_server.features.reports.service import ReportError
from photos_toolkit_mcp_server.server import create_server


@pytest.fixture
def results(ctx, make_library):
    folder = make_library(["original", "resized", "recompressed", "unrelated"])
    run_scan(ctx, str(folder))
    match.find_groups(ctx, mode="similar")
    return folder


def test_a_report_needs_results_first(ctx):
    with pytest.raises(ReportError, match="match_find_groups"):
        service.export(ctx)


def test_unknown_format_and_bad_folder(ctx, results):
    with pytest.raises(ReportError, match="Unknown format"):
        service.export(ctx, "pdf")
    with pytest.raises(ReportError, match="full path"):
        service.export(ctx, "csv", output_dir="reports")


def test_html_report_has_thumbnails_keeper_and_totals(ctx, results, tmp_path):
    out = tmp_path / "my reports"
    r = service.export(ctx, "html", output_dir=str(out))
    path = Path(r.path)
    assert path.parent == out.resolve() and path.suffix == ".html" and r.output_dir_chosen_by_caller
    text = path.read_text(encoding="utf-8")
    assert text.count("data:image/jpeg;base64,") == 3 and text.count("KEEP") >= 1
    assert "could go" in text and "Nothing was deleted" in text and r.readable in text
    assert r.thumbnails_included and r.file_bytes == path.stat().st_size and r.groups_exported == 1


def test_html_without_thumbnails_is_smaller(ctx, results, tmp_path):
    big = service.export(ctx, "html", output_dir=str(tmp_path))
    small = service.export(ctx, "html", output_dir=str(tmp_path), include_thumbnails=False)
    assert small.file_bytes < big.file_bytes and "no preview" in Path(small.path).read_text()


def test_html_escapes_file_names():
    from photos_toolkit_mcp_server.features.match.models import MatchGroup, MatchMember
    from datetime import datetime, timezone
    m = MatchMember(photo_id=1, path="/p/<script>alert(1)</script>.jpg", file_name="<script>alert(1)</script>.jpg",
                    size=1, width=1, height=1, is_keeper=True, distance_to_keeper=0, similarity=1.0)
    g = MatchGroup(group_id=1, match_type="exact", score=1.0, max_distance=0, keeper_photo_id=1, member_count=1,
                   reclaimable_files=0, reclaimable_bytes=0, members=[m])
    d = render.ReportData(created_at=datetime.now(timezone.utc), run={"message": "<b>x</b>"}, stale=False,
                          library_photos=1, groups=[g], groups_total=1, files_removable=0, bytes_reclaimable=0)
    out = render.render_html(d)
    assert "<script>" not in out and "&lt;script&gt;" in out and "<b>x</b>" not in out


def test_csv_has_one_row_per_photo(ctx, results, tmp_path):
    r = service.export(ctx, "csv", output_dir=str(tmp_path))
    raw = Path(r.path).read_bytes()
    assert raw.startswith(b"\xef\xbb\xbf")                      # BOM so Excel reads UTF-8
    rows = list(csv.DictReader(io.StringIO(raw.decode("utf-8-sig"))))
    assert len(rows) == 3 and [x["role"] for x in rows].count("keep") == 1
    assert set(render.CSV_COLUMNS) == set(rows[0])


def test_csv_neutralises_formulas():
    assert render._cell("=HYPERLINK(1)") == "'=HYPERLINK(1)" and render._cell("a=b") == "a=b"
    assert render._cell(5) == 5


def test_json_report_is_valid_and_complete(ctx, results, tmp_path):
    r = service.export(ctx, "json", output_dir=str(tmp_path))
    doc = json.loads(Path(r.path).read_text(encoding="utf-8"))
    assert doc["summary"]["groups_total"] == 1 and len(doc["groups"][0]["members"]) == 3
    assert doc["summary"]["bytes_reclaimable"] == r.bytes_reclaimable > 0
    assert doc["search"]["mode_used"] == "similar"


def test_reports_never_overwrite_and_max_groups_cuts(ctx, results, tmp_path):
    a = service.export(ctx, "csv", output_dir=str(tmp_path))
    b = service.export(ctx, "csv", output_dir=str(tmp_path))
    assert a.path != b.path and Path(a.path).exists() and Path(b.path).exists()
    assert not list(tmp_path.glob("*.part"))


def test_default_folder_and_original_photos_untouched(ctx, results):
    before = {p.name: p.read_bytes() for p in results.iterdir()}
    r = service.export(ctx, "json")
    assert Path(r.path).parent == ctx.settings.reports_dir and not r.output_dir_chosen_by_caller
    assert {p.name: p.read_bytes() for p in results.iterdir()} == before


def test_latest_report_resource_data(ctx, results, tmp_path):
    assert service.latest_report(ctx)["exists"] is False
    j = service.export(ctx, "json", output_dir=str(tmp_path))
    info = service.latest_report(ctx)
    assert info["path"] == j.path and "content" in info and json.loads(info["content"])["groups"]
    h = service.export(ctx, "html", output_dir=str(tmp_path))
    info = service.latest_report(ctx)
    assert info["path"] == h.path and "content" not in info and "browser" in info["message"]
    Path(h.path).unlink()
    assert service.latest_report(ctx)["exists"] is False


def test_migration_3_exists():
    assert len(MIGRATIONS) >= 3 and "CREATE TABLE reports" in MIGRATIONS[2]


def test_through_the_server(ctx, results, tmp_path):
    server = create_server()
    try:
        assert "reports_export" in {t.name for t in asyncio.run(server.list_tools())}
        assert "photo://reports/latest" in {str(r.uri) for r in asyncio.run(server.list_resources())}
        assert "library_monthly_cleanup" in {p.name for p in asyncio.run(server.list_prompts())}
        asyncio.run(server.call_tool("match_find_groups", {"mode": "similar"}))
        out = asyncio.run(server.call_tool("reports_export", {"format": "csv", "output_dir": str(tmp_path / "r")}))
        assert Path(out.structured_content["path"]).exists()
        res = json.loads(asyncio.run(server.read_resource("photo://reports/latest"))[0].content)
        assert res["exists"] and res["format"] == "csv"
        with pytest.raises(Exception, match="full path"):
            asyncio.run(server.call_tool("reports_export", {"output_dir": "x"}))
    finally:
        shutdown_logging()