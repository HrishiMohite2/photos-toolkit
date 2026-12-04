"""albums prompts."""
from __future__ import annotations

from mcp.server.mcpserver import MCPServer

from ...core.context import AppContext


def register_prompts(mcp: MCPServer, ctx: AppContext) -> None:
    """Add the albums prompts to the server."""

    @mcp.prompt(
        name="albums_organize_by_similarity",
        description="Gather look-alike photos into local album folders, previewing everything before creating anything.",
    )
    def albums_organize_by_similarity(output_dir: str = "") -> str:
        """Prompt text for building albums."""
        where = (f"Use this output folder: {output_dir}." if output_dir
                 else "Ask me which folder the albums should go in (a full path), or offer the default.")
        return (
            "Help me gather duplicate and look-alike photos into album folders using the photos-toolkit tools.\n"
            "1. If there are no recent match results, call match_find_groups (mode='similar').\n"
            f"2. {where}\n"
            "3. Call albums_suggest and summarise the albums in plain words: how many, how big, a few examples.\n"
            "4. Call albums_create_local with dry_run=true and show me what would be created.\n"
            "5. Only if I clearly agree, call albums_create_local again with dry_run=false and confirm=true.\n"
            "6. Tell me what was created and where. Originals are never moved or deleted; the album folders "
            "contain links or copies."
        )