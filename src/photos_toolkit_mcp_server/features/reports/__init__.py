"""Feature `reports`: exporting match results as CSV, JSON or HTML files."""
from __future__ import annotations

from mcp.server.mcpserver import MCPServer

from ...core.context import AppContext
from .resources import register_resources
from .tools import register_tools


def register(mcp: MCPServer, ctx: AppContext) -> None:
    """Called once by the feature registry."""
    register_tools(mcp, ctx)
    register_resources(mcp, ctx)