"""Feature `library`: scanning photos into the index and reporting on it."""
from __future__ import annotations

from mcp.server.mcpserver import MCPServer

from ...core.context import AppContext
from .prompts import register_prompts
from .resources import register_resources
from .tools import register_tools


def register(mcp: MCPServer, ctx: AppContext) -> None:
    """Called once by the feature registry."""
    register_tools(mcp, ctx)
    register_resources(mcp, ctx)
    register_prompts(mcp, ctx)