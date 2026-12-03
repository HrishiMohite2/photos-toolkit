"""Tests for server.py, the feature registry and the system feature."""
from __future__ import annotations

import asyncio
import json
import shutil
import subprocess
import sys

import pytest

from photos_toolkit_mcp_server.core.config import get_settings
from photos_toolkit_mcp_server.core.logging import shutdown_logging
from photos_toolkit_mcp_server.server import create_server


@pytest.fixture
def server():
    mcp = create_server()
    yield mcp
    shutdown_logging()  # releases the log file (important on Windows)


def call(mcp, tool: str) -> dict:
    return asyncio.run(mcp.call_tool(tool, {})).structured_content


def test_server_name_and_system_tools(server):
    assert server.name == "photos-toolkit"
    names = {t.name for t in asyncio.run(server.list_tools())}
    assert {"system_check_setup", "system_bootstrap"} <= names


def test_first_run_creates_everything_and_reports_ready(server):
    settings = get_settings()
    assert settings.db_path.is_file()
    assert settings.thumbs_dir.is_dir()
    report = call(server, "system_check_setup")
    assert report["ready"] is True
    assert report["needs_bootstrap"] is False
    assert {c["name"] for c in report["checks"]} >= {"Database", "HEIC/HEIF support", "CLIP (optional)"}


def test_check_setup_changes_nothing(server):
    settings = get_settings()
    shutil.rmtree(settings.thumbs_dir)
    report = call(server, "system_check_setup")
    assert report["needs_bootstrap"] is True
    assert not settings.thumbs_dir.exists()  # a check must not repair anything


def test_bootstrap_repairs_and_is_repeatable(server):
    settings = get_settings()
    shutil.rmtree(settings.thumbs_dir)
    settings.db_path.unlink()
    result = call(server, "system_bootstrap")
    assert any("thumbnails" in a for a in result["actions"])
    assert any("Created database" in a for a in result["actions"])
    assert result["report"]["ready"] is True
    assert call(server, "system_bootstrap")["actions"] == []  # second run: nothing to do


def test_diagnostics_resource(server):
    parts = asyncio.run(server.read_resource("photo://system/diagnostics"))
    info = json.loads(parts[0].content)
    assert info["photos_toolkit"] and info["data_dir"] == str(get_settings().data_dir)


def test_stdout_stays_clean():
    """stdout is the protocol channel: starting and stopping the server must print nothing there."""
    done = subprocess.run(
        [sys.executable, "-m", "photos_toolkit_mcp_server"],
        stdin=subprocess.DEVNULL, capture_output=True, timeout=60,
    )
    assert done.stdout == b""
    assert b"Registered feature: system" in done.stderr