"""The guides must not rot: valid JSON examples, working links, and the commands they mention must exist."""
from __future__ import annotations

import json
import re
from pathlib import Path

from photos_toolkit_mcp_client.commands import BY_NAME

ROOT = Path(__file__).resolve().parent.parent
DOCS = sorted((ROOT / "docs").glob("*.md")) + [ROOT / "README.md"]


def test_json_examples_in_the_guides_are_valid_and_register_the_right_server():
    text = (ROOT / "docs" / "CLAUDE_SETUP.md").read_text(encoding="utf-8")
    blocks = re.findall(r"```json\n(.*?)```", text, re.S)
    assert len(blocks) >= 2
    for block in blocks:
        server = json.loads(block)["mcpServers"]["photos-toolkit"]
        assert server["args"][-1] == "photos-toolkit-server" and "--directory" in server["args"]


def test_relative_links_in_the_guides_point_at_files_that_exist():
    for doc in DOCS:
        for target in re.findall(r"\]\(((?:docs/|\.\./|scripts/)[^)#]+)\)", doc.read_text(encoding="utf-8")):
            base = doc.parent
            assert (base / target).resolve().exists() or (ROOT / target).exists(), f"{doc.name}: {target}"


def test_client_commands_named_in_the_guides_exist():
    for doc in DOCS:
        for name in re.findall(r"photos-toolkit-client (?:--[a-z-]+ )*([a-z][a-z-]*)", doc.read_text(encoding="utf-8")):
            assert name in BY_NAME, f"{doc.name} mentions unknown command {name!r}"


def test_the_demo_guide_uses_the_script_that_exists():
    assert (ROOT / "scripts" / "make_demo_photos.py").is_file()
    assert "scripts/make_demo_photos.py" in (ROOT / "docs" / "DEMO.md").read_text(encoding="utf-8")