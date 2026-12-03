"""library_* tools: read photos into the index and report on it."""
from __future__ import annotations

import asyncio
from typing import Literal

from mcp.server.mcpserver import Context, MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations

from ...core.context import AppContext
from ...core.models import LibraryStatus, ScanResult
from ...sources.base import SourceError
from . import store
from .scanner import ScanBusyError, run_scan


def get_status(ctx: AppContext) -> LibraryStatus:
    """Read the current library status from the database."""
    with ctx.db.session() as conn:
        return store.read_status(conn, ctx.settings.db_path)


def register_tools(mcp: MCPServer, ctx: AppContext) -> None:
    """Add the library tools to the server."""

    @mcp.tool(
        name="library_scan_folder",
        description=(
            "Read the photos in a folder and add them to the toolkit's index (an internal database). "
            "Run this before any matching. Works on an unzipped Google Takeout folder (it then uses the "
            ".json files for real dates and original names) or any plain folder of JPEG, PNG, WEBP or "
            "HEIC photos. It only READS photos and never changes them. Incremental and resumable: "
            "photos already indexed and unchanged are skipped, so re-running is cheap, and if it is "
            "interrupted or stopped by `limit`, running the same call again continues where it left off. "
            "Tip: try limit=50 first on a big library. Videos are skipped. Returns counts (scanned, "
            "skipped_cached, failed, ...), warnings about unreadable files, and plain-language notes."
        ),
        annotations=ToolAnnotations(
            readOnlyHint=False, destructiveHint=False, idempotentHint=True, openWorldHint=False
        ),
    )
    async def library_scan_folder(
        path: str,
        request: Context,
        recursive: bool = True,
        limit: int | None = None,
        source: Literal["auto", "takeout", "folder"] = "auto",
    ) -> ScanResult:
        """Scan a folder into the index."""
        loop = asyncio.get_running_loop()

        def report(done: int, total: int, message: str) -> None:
            # Called from the worker thread; hand the message to the event loop.
            asyncio.run_coroutine_threadsafe(request.report_progress(done, total, message), loop)

        try:
            result = await asyncio.to_thread(run_scan, ctx, path, recursive, limit, source, report)
        except (SourceError, ScanBusyError, ValueError) as exc:
            raise ToolError(str(exc)) from exc  # ToolError text reaches the caller; other errors are hidden
        await asyncio.sleep(0)  # let the last progress message go out before the result
        return result

    @mcp.tool(
        name="library_get_status",
        description=(
            "Show what is in the photo index: number of photos, total size, formats, where the dates "
            "came from, the date range of the photos, and when the last scan finished. Use it to check "
            "that a scan worked, or to see whether the library is still empty. Changes nothing."
        ),
        annotations=ToolAnnotations(readOnlyHint=True, openWorldHint=False),
    )
    def library_get_status() -> LibraryStatus:
        """Report index statistics."""
        return get_status(ctx)