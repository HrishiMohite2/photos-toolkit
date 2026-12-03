"""library resources: read-only data at photo://library/..."""
from __future__ import annotations

from mcp.server.mcpserver import MCPServer

from ...core.context import AppContext
from .tools import get_status


def register_resources(mcp: MCPServer, ctx: AppContext) -> None:
    """Add the library resources to the server."""

    @mcp.resource(
        "photo://library/stats",
        name="library_stats",
        description="Current index statistics (same data as the library_get_status tool), as JSON.",
        mime_type="application/json",
    )
    def library_stats() -> str:
        """Index statistics as JSON text."""
        return get_status(ctx).model_dump_json(indent=2)