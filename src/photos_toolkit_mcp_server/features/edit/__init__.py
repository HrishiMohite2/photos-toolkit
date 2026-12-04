"""Feature `edit`: a placeholder. It registers nothing yet.

Editing photos (crop, rotate, fix dates, ...) will live here later. Its job today is to prove the
feature registry: it is listed in FEATURES, imported at start-up and has a register() function,
and the server still has exactly the same tools. See README.md in this folder and
docs/ADDING_A_FEATURE.md for how to fill it in.
"""
from __future__ import annotations

from mcp.server.mcpserver import MCPServer

from ...core.context import AppContext


def register(mcp: MCPServer, ctx: AppContext) -> None:
    """Called once by the feature registry. Nothing to register yet."""
    ctx.logger.debug("Feature 'edit' is a placeholder: no tools registered.")