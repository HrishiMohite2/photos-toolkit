"""reports resources."""
from __future__ import annotations

import json

from mcp.server.mcpserver import MCPServer

from ...core.context import AppContext
from . import service


def register_resources(mcp: MCPServer, ctx: AppContext) -> None:
    """Add the reports resources to the server."""

    @mcp.resource(
        "photo://reports/latest",
        name="reports_latest",
        description=(
            "The most recently exported report: its file path, format, totals and, for small CSV or JSON "
            "reports, its text. Says so if no report exists yet."
        ),
        mime_type="application/json",
    )
    def reports_latest() -> str:
        """Latest report as JSON text."""
        return json.dumps(service.latest_report(ctx), indent=2, ensure_ascii=False)