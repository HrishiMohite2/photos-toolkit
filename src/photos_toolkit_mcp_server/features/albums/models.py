"""Pydantic models for the albums feature."""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

MemberStatus = Literal["new", "exists", "missing_source"]


class AlbumMemberPlan(BaseModel):
    photo_id: int
    source_path: str = Field(description="The original photo (never changed)")
    target_name: str = Field(description="File name inside the album folder")
    is_keeper: bool
    size: int
    status: MemberStatus = Field(description="new = will be created, exists = already there, missing_source = original not found")


class AlbumPlan(BaseModel):
    """One album folder built from one group of matching photos."""

    group_id: int
    album_name: str = Field(description="Folder name of the album")
    folder: str = Field(description="Full path where the album folder is (or would be) created")
    match_type: Literal["exact", "similar"]
    score: float
    photo_count: int
    total_bytes: int
    members: list[AlbumMemberPlan]


class SuggestResult(BaseModel):
    """What albums_suggest returns. Nothing is created."""

    run_id: int
    output_dir: str = Field(description="Where albums_create_local would put the albums")
    output_dir_chosen_by_caller: bool
    albums_total: int
    albums_returned: int
    albums: list[AlbumPlan]
    notes: list[str] = Field(default_factory=list)


class CreateResult(BaseModel):
    """What albums_create_local returns."""

    dry_run: bool = Field(description="True = nothing was created, this is only the plan")
    output_dir: str
    output_dir_chosen_by_caller: bool
    link_mode: str
    albums_planned: int
    albums_created: int = 0
    files_created: int = 0
    created_by_method: dict[str, int] = Field(default_factory=dict, description="symlink / hardlink / copy counts")
    files_already_there: int = 0
    files_missing: int = Field(0, description="Originals that could not be found (skipped)")
    files_failed: int = 0
    failures: list[str] = Field(default_factory=list)
    albums_returned: int = 0
    albums: list[AlbumPlan] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)