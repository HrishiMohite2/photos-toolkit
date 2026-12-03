"""match resources: read-only data at photo://match/..."""
from __future__ import annotations

import json

from mcp.server.mcpserver import MCPServer

from ...core.context import AppContext
from . import service
from .service import MatchError


def register_resources(mcp: MCPServer, ctx: AppContext) -> None:
    """Add the match resources to the server."""

    @mcp.resource(
        "photo://match/group/{group_id}",
        name="match_group",
        description=(
            "One saved group of matching photos (members, keeper, scores) as JSON, without thumbnails. "
            "If the group does not exist the JSON has an 'error' field instead."
        ),
        mime_type="application/json",
    )
    def match_group(group_id: str) -> str:
        """A group as JSON text. Problems are returned as {"error": ...}: this SDK hides errors raised by resources."""
        try:
            group, _ = service.get_group(ctx, int(group_id))
        except ValueError:
            return json.dumps({"error": f"'{group_id}' is not a group id. Use a number from match_find_groups."})
        except MatchError as exc:
            return json.dumps({"error": str(exc)})
        return group.model_dump_json(indent=2)