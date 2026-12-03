"""Creates the MCP server and loads every feature module."""
from __future__ import annotations

from mcp.server.mcpserver import MCPServer

from .core.config import Settings, get_settings
from .core.context import AppContext
from .core.db import Database
from .core.logging import setup_logging
from .features import register_all

SERVER_NAME = "photos-toolkit"

INSTRUCTIONS = (
    "photos-toolkit works with photo libraries (Google Takeout exports or plain folders). "
    "Call system_check_setup first. The server only READS photos: it never deletes, moves, "
    "renames or modifies originals. Tools that write outside the toolkit's own data folder "
    "take dry_run=True by default and need confirm=True to apply."
)


def create_server(settings: Settings | None = None) -> MCPServer:
    """Build the server. Also does the automatic first-run setup (folders + database)."""
    settings = settings or get_settings()
    settings.ensure_dirs()
    logger = setup_logging(settings.log_dir, settings.log_level)
    first_run = not settings.db_path.exists()
    db = Database(settings.db_path)
    version = db.initialize()
    if first_run:
        logger.info("First run: created database (schema version %d) in %s", version, settings.data_dir)

    ctx = AppContext(settings=settings, db=db, logger=logger)
    mcp = MCPServer(SERVER_NAME, instructions=INSTRUCTIONS)
    register_all(mcp, ctx)
    return mcp


def main() -> None:
    """Entry point for `photos-toolkit-server` and `python -m photos_toolkit_mcp_server`."""
    create_server().run("stdio")