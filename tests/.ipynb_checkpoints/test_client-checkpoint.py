"""Tests for the MCP client wrapper, the command table and the CLI. They start a real server process."""
from __future__ import annotations

import asyncio
import json

import pytest

from photos_toolkit_mcp_client import PhotosToolkitClient, ToolCallError
from photos_toolkit_mcp_client import cli
from photos_toolkit_mcp_client.commands import (
    BY_NAME, COMMANDS, CommandError, build_arguments, build_parser, discover, execute, parse_line,
)
from photos_toolkit_mcp_client.formatting import format_result, strip_thumbnails


def run(coro):
    return asyncio.run(coro)


@pytest.fixture
def library(make_library):
    return make_library(["original", "resized", "recompressed", "unrelated"])


def cli_run(capsys, *argv: str) -> tuple[int, str, str]:
    code = cli.main(list(argv))
    out = capsys.readouterr()
    return code, out.out, out.err


# =====================================================================
# Parsing and the command table (no server needed)
# =====================================================================

def test_every_command_has_a_parser_and_tool_commands_name_a_tool():
    parser = build_parser()
    for cmd in COMMANDS:
        assert cmd.name in parser._subparsers._group_actions[0].choices
    assert BY_NAME["scan"].tool == "library_scan_folder" and BY_NAME["tools"].tool is None


def test_parse_line_and_arguments():
    name, values = parse_line('find --mode similar --max-distance 6 --include-album-copies')
    assert name == "find"
    assert build_arguments(BY_NAME[name], values) == {
        "mode": "similar", "max_distance": 6, "include_album_copies": True}
    name, values = parse_line('scan "/my photos/trip" --limit 50 --no-recursive')
    assert build_arguments(BY_NAME[name], values) == {"path": "/my photos/trip", "limit": 50, "recursive": False}
    name, values = parse_line("preview 7")
    assert build_arguments(BY_NAME[name], values) == {"group_id": 7}
    name, values = parse_line("report csv --no-thumbnails --output-dir /tmp/r")
    assert build_arguments(BY_NAME[name], values) == {
        "format": "csv", "include_thumbnails": False, "output_dir": "/tmp/r"}


def test_create_albums_is_a_dry_run_unless_yes_is_given():
    _, values = parse_line("create-albums --output-dir /tmp/a --group-ids 1 2")
    args = build_arguments(BY_NAME["create-albums"], values)
    assert args["dry_run"] is True and args["confirm"] is False and args["group_ids"] == [1, 2]
    _, values = parse_line("create-albums --yes")
    args = build_arguments(BY_NAME["create-albums"], values)
    assert args["dry_run"] is False and args["confirm"] is True


@pytest.mark.parametrize("line, fragment", [
    ("", "Type a command"),
    ("bogus", "invalid choice"),
    ("scan", "folder"),
    ("find --mode wrong", "invalid choice"),
    ("find --max-distance many", "invalid int"),
    ("preview abc", "invalid int"),
    ("find --nope", "unrecognized"),
    ('scan "unclosed', "Could not read"),
])
def test_bad_command_lines_give_clear_errors(line, fragment):
    with pytest.raises(CommandError, match=fragment):
        parse_line(line)


def test_global_options_work_before_and_after_the_command():
    parser = build_parser()
    for argv in (["--json", "--data-dir", "/x", "status"], ["status", "--json", "--data-dir", "/x"]):
        ns = parser.parse_args(argv)
        assert ns.json is True and ns.data_dir == "/x" and ns.no_input is False
    assert parser.parse_args(["status"]).json is False


def test_help_is_not_available_in_the_command_box():
    with pytest.raises(CommandError):
        parse_line("find -h")


def test_thumbnails_are_stripped_from_output():
    data = {"members": [{"thumbnail": "data:image/jpeg;base64,AAAA", "name": "a"}, {"thumbnail": None}]}
    out = strip_thumbnails(data)
    assert out["members"][0]["thumbnail"] == "[thumbnail omitted]" and out["members"][1]["thumbnail"] is None


def test_unknown_result_shapes_fall_back_to_json():
    assert json.loads(format_result("find", {"unexpected": 1})) == {"unexpected": 1}
    assert format_result("whatever", {"a": 1}).startswith("{")


# =====================================================================
# The client against a real server
# =====================================================================

def test_client_connects_lists_and_calls_tools():
    async def go():
        async with PhotosToolkitClient() as client:
            assert client.server_name == "photos-toolkit"
            names = {t.name for t in await client.list_tools()}
            assert {"library_scan_folder", "match_find_groups", "albums_create_local", "reports_export"} <= names
            report = await client.call_tool("system_check_setup")
            assert report["ready"] is True
            prompts = [n for n, _ in await client.list_prompts()]
            assert "match_review_groups" in prompts
            uris = [u for u, _ in await client.list_resources()]
            assert "photo://library/stats" in uris and "photo://match/group/{group_id}" in uris
            assert "match_find_groups" in await client.get_prompt("match_review_groups")
            assert json.loads(await client.read_resource("photo://library/stats"))["total_photos"] == 0
    run(go())


def test_client_turns_tool_errors_into_readable_messages(tmp_path):
    async def go():
        async with PhotosToolkitClient() as client:
            with pytest.raises(ToolCallError) as caught:
                await client.call_tool("library_scan_folder", {"path": str(tmp_path / "nope")})
            assert "Error executing tool" not in str(caught.value) and "nope" in str(caught.value)
            with pytest.raises(ToolCallError, match="match_find_groups"):
                await client.call_tool("match_estimate_savings")
            with pytest.raises(ToolCallError):
                await client.call_tool("no_such_tool")
            with pytest.raises(ToolCallError):
                await client.call_tool("match_find_groups", {"max_distance": 99})
    run(go())


def test_none_arguments_are_left_out_so_server_defaults_apply(library):
    async def go():
        async with PhotosToolkitClient() as client:
            result = await client.call_tool("library_scan_folder", {"path": str(library), "limit": None, "source": None})
            assert result["scanned"] == 4
    run(go())


def test_progress_updates_arrive(make_library):
    folder = make_library(["original", "resized", "recompressed", "unrelated", "as_png", "as_webp"])
    seen: list[tuple] = []

    async def go():
        async with PhotosToolkitClient() as client:
            await client.call_tool("library_scan_folder", {"path": str(folder)},
                                   progress=lambda d, t, m: seen.append((d, t, m)))
    run(go())
    assert seen and seen[-1][0] == seen[-1][1] == 6 and "Read" in seen[-1][2]


def test_discovery_finds_every_friendly_command_and_extra_tools(monkeypatch):
    async def go():
        async with PhotosToolkitClient() as client:
            found = await discover(client)
            assert not found.unavailable and not found.uncovered
            assert {c.name for c in found.available} == {c.name for c in COMMANDS if c.tool}
            tools = await execute(client, "tools", {})
            assert any(t["name"] == "albums_suggest" and t["command"] == "suggest-albums" for t in tools["tools"])
    run(go())
    # a smaller or newer server: commands whose tool is missing are reported, new tools are reachable with `call`
    import photos_toolkit_mcp_client.commands as commands
    from photos_toolkit_mcp_client.client import ToolInfo

    class FakeClient:
        async def list_tools(self):
            return [ToolInfo("library_get_status", "x", {}), ToolInfo("edit_rotate_photo", "Rotate.", {})]
    found = run(commands.discover(FakeClient()))
    assert [c.name for c in found.available] == ["status"]
    assert "scan" in {c.name for c in found.unavailable}
    assert [t.name for t in found.uncovered] == ["edit_rotate_photo"]


def test_generic_call_prompt_and_resource_commands(library):
    async def go():
        async with PhotosToolkitClient() as client:
            out = await execute(client, "call", {"tool": "library_scan_folder",
                                                 "pairs": [f"path={library}", "limit=2"]})
            assert out["scanned"] == 2 and out["hit_limit"] is True
            assert "match_find_groups" in (await execute(client, "prompt", {"name": "match_review_groups", "pairs": []}))["text"]
            res = await execute(client, "resource", {"uri": "photo://library/stats"})
            assert json.loads(res["text"])["total_photos"] == 2
            with pytest.raises(CommandError, match="key=value"):
                await execute(client, "call", {"tool": "library_get_status", "pairs": ["oops"]})
    run(go())


# =====================================================================
# The CLI
# =====================================================================

def test_cli_without_a_command_prints_help(capsys):
    code, out, _ = cli_run(capsys)
    assert code == 0 and "scan" in out and "create-albums" in out


def test_cli_usage_errors_exit_with_2(capsys):
    code, _, err = cli_run(capsys, "find", "--mode", "wrong")
    assert code == 2 and "invalid choice" in err
    code, _, err = cli_run(capsys, "scan")
    assert code == 2 and "folder" in err


def test_cli_full_flow_on_a_plain_folder(capsys, library, tmp_path):
    code, out, _ = cli_run(capsys, "scan", str(library))
    assert code == 0 and "4 read" in out and "plain folder" in out
    code, out, _ = cli_run(capsys, "status")
    assert code == 0 and "4 photos" in out
    code, out, _ = cli_run(capsys, "find")
    assert code == 0 and "1 group(s)" in out and "KEEP" in out and "original.jpg" in out
    code, out, _ = cli_run(capsys, "groups")
    assert "Groups 1-1 of 1" in out
    code, out, _ = cli_run(capsys, "preview", "1")
    assert "[thumbnail ok]" in out and "base64" not in out
    code, out, _ = cli_run(capsys, "savings")
    assert "could go, freeing" in out
    reports = tmp_path / "my-reports"
    code, out, _ = cli_run(capsys, "report", "csv", "--output-dir", str(reports))
    assert code == 0 and "Report written" in out and list(reports.glob("*.csv"))
    code, out, _ = cli_run(capsys, "--json", "savings")
    assert json.loads(out)["files_removable"] >= 1


def test_cli_reports_server_errors_as_plain_messages(capsys, tmp_path):
    code, _, err = cli_run(capsys, "scan", str(tmp_path / "missing"))
    assert code == 1 and err.startswith("Error:") and "missing" in err
    code, _, err = cli_run(capsys, "savings")
    assert code == 1 and "match_find_groups" in err


def test_cli_albums_need_yes_when_not_interactive(capsys, library, tmp_path):
    cli_run(capsys, "scan", str(library))
    cli_run(capsys, "find", "--mode", "similar")
    out_dir = tmp_path / "albums-out"
    code, out, _ = cli_run(capsys, "create-albums", "--output-dir", str(out_dir), "--no-input")
    assert code == 0 and "PLAN (nothing created yet)" in out and "--yes" in out
    assert not out_dir.exists()
    code, out, _ = cli_run(capsys, "create-albums", "--output-dir", str(out_dir), "--yes", "--link-mode", "copy")
    assert code == 0 and "Created 3 file(s)" in out
    assert len(list(out_dir.glob("Similar *"))) == 1


def test_cli_asks_for_the_output_folder_and_for_confirmation(capsys, library, tmp_path, monkeypatch):
    cli_run(capsys, "scan", str(library))
    cli_run(capsys, "find", "--mode", "similar")
    chosen = tmp_path / "typed-by-the-person"
    answers = iter([str(chosen), "n"])
    monkeypatch.setattr(cli, "ask", lambda question: next(answers))
    monkeypatch.setattr("sys.stdin.isatty", lambda: True, raising=False)
    monkeypatch.setattr("sys.stdout.isatty", lambda: True, raising=False)
    code, out, _ = cli_run(capsys, "create-albums")
    assert code == 0 and "Cancelled" in out and not chosen.exists()
    answers = iter([str(chosen), "y"])
    code, out, _ = cli_run(capsys, "create-albums", "--link-mode", "copy")
    assert code == 0 and "Created 3 file(s)" in out and len(list(chosen.glob("Similar *"))) == 1


def test_cli_blank_answer_uses_the_default_folder(capsys, library, monkeypatch):
    cli_run(capsys, "scan", str(library))
    cli_run(capsys, "find", "--mode", "similar")
    monkeypatch.setattr(cli, "ask", lambda question: "")
    monkeypatch.setattr("sys.stdin.isatty", lambda: True, raising=False)
    monkeypatch.setattr("sys.stdout.isatty", lambda: True, raising=False)
    code, out, _ = cli_run(capsys, "suggest-albums")
    assert code == 0 and "app-data" in out and "albums" in out


def test_cli_data_dir_option_selects_another_index(capsys, library, tmp_path):
    other = tmp_path / "other-data"
    cli_run(capsys, "--data-dir", str(other), "scan", str(library))
    code, out, _ = cli_run(capsys, "--data-dir", str(other), "status")
    assert "4 photos" in out
    code, out, _ = cli_run(capsys, "status")
    assert "empty" in out


def test_cli_tools_listing(capsys):
    code, out, _ = cli_run(capsys, "tools")
    assert code == 0 and "library_scan_folder" in out and "command: scan" in out

def test_cli_survives_characters_the_console_cannot_show(capsys, tmp_path):
    from photos_toolkit_mcp_client.cli import _make_output_safe
    _make_output_safe()                                        # must not raise on any stream
    code, _, err = cli_run(capsys, "scan", str(tmp_path / "caf\u00e9 \u2192 photos"))
    assert code == 1 and "Error:" in err