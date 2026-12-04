"""Pydantic models for the reports feature."""
from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field


class ExportResult(BaseModel):
    """What reports_export returns."""

    format: Literal["csv", "json", "html"]
    path: str = Field(description="Full path of the report file that was written")
    output_dir: str
    output_dir_chosen_by_caller: bool
    created_at: datetime
    run_id: int
    groups_exported: int
    groups_total: int = Field(description="Groups in the latest results (more than groups_exported if max_groups cut the report)")
    files_removable: int
    bytes_reclaimable: int
    readable: str
    file_bytes: int
    thumbnails_included: bool
    notes: list[str] = Field(default_factory=list)