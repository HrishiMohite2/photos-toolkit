"""The end-to-end demo from docs/DEMO.md, run for real through the command line."""
from __future__ import annotations

import importlib.util
from pathlib import Path

from photos_toolkit_mcp_client import cli

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "make_demo_photos.py"


def load_script():
    spec = importlib.util.spec_from_file_location("make_demo_photos", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def cli_run(capsys, *argv: str):
    code = cli.main(["--no-input", *argv])
    out = capsys.readouterr()
    return code, out.out, out.err


def test_demo_photos_have_no_byte_identical_copies(tmp_path):
    import hashlib
    made = load_script().make(tmp_path / "photos")
    assert len(made) == 11
    assert len({hashlib.sha256(p.read_bytes()).hexdigest() for p in made}) == 11


def test_demo_script_refuses_a_folder_that_is_not_empty(tmp_path, capsys):
    (tmp_path / "x.txt").write_text("hi")
    assert load_script().main([str(tmp_path)]) == 1
    assert "not empty" in capsys.readouterr().err


def test_demo_end_to_end_auto_falls_back_to_similar_and_writes_a_report(tmp_path, capsys):
    photos, reports, albums = tmp_path / "photos", tmp_path / "reports", tmp_path / "albums"
    load_script().make(photos)

    code, out, _ = cli_run(capsys, "scan", str(photos))
    assert code == 0 and "11 read" in out and "plain folder" in out

    code, out, _ = cli_run(capsys, "find")
    assert code == 0
    assert "No exact duplicates were found" in out and "continued with a similar-photo search" in out
    assert "2 group(s): 0 exact, 2 similar" in out
    assert "KEEP  beach-original.jpg" in out and "KEEP  hills-original.png" in out

    code, out, _ = cli_run(capsys, "report", "--output-dir", str(reports))
    assert code == 0
    html_files = list(reports.glob("*.html"))
    assert len(html_files) == 1 and "beach-original.jpg" in html_files[0].read_text(encoding="utf-8")

    code, out, _ = cli_run(capsys, "create-albums", "--output-dir", str(albums))
    assert code == 0 and "PLAN (nothing created yet)" in out
    assert not albums.exists() or not any(albums.iterdir())
    assert len(list(photos.iterdir())) == 11          # the originals are untouched