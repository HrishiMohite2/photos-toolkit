"""library prompts."""
from __future__ import annotations

from mcp.server.mcpserver import MCPServer

from ...core.context import AppContext


def register_prompts(mcp: MCPServer, ctx: AppContext) -> None:
    """Add the library prompts to the server."""

    @mcp.prompt(
        name="library_monthly_cleanup",
        description="A routine check-up: scan new photos, find duplicates, estimate savings and produce a report.",
    )
    def library_monthly_cleanup(folder: str = "", report_dir: str = "") -> str:
        """Prompt text for a monthly clean-up routine."""
        where = f"the folder {folder}" if folder else "my photo folder (ask me for the full path if you do not know it)"
        report = (f" in {report_dir}" if report_dir else "")
        return (
            "Run my monthly photo clean-up check using the photos-toolkit tools.\n"
            f"1. Call library_scan_folder on {where}. Already-indexed photos are skipped, so this is quick.\n"
            "2. Call library_get_status and tell me how many photos there are and what is new.\n"
            "3. Call match_find_groups (mode='auto') and tell me what it found, in plain words.\n"
            "4. Call match_estimate_savings and tell me how much space could be freed.\n"
            f"5. Call reports_export with format='html'{report} and give me the file path.\n"
            "6. Suggest the three groups worth my attention first. Do not delete or change anything: "
            "nothing here can, and I will clean up by hand."
        )