"""Shared Pydantic models used by several features."""
from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

TakenAtSource = Literal["sidecar", "exif", "file"]


class PhotoRecord(BaseModel):
    """One indexed photo, as stored in the database."""

    id: int | None = None
    path: str
    size: int = Field(description="File size in bytes")
    mtime_ns: int = Field(description="Last-modified time in nanoseconds")
    sha256: str
    phash: str = Field(description="64-bit perceptual hash as 16 hex characters")
    dhash: str = Field(description="64-bit difference hash as 16 hex characters")
    width: int
    height: int
    format: str
    taken_at: datetime | None = Field(default=None, description="When the photo was taken (UTC)")
    taken_at_source: TakenAtSource = "file"
    original_name: str | None = None
    is_edited: bool = False

    @property
    def pixels(self) -> int:
        return self.width * self.height


class ScanResult(BaseModel):
    """What library_scan_folder returns."""

    folder: str
    source: str = Field(description="Which reader was used: takeout (with .json sidecars) or folder")
    images_found: int = Field(0, description="Supported photos found in the folder")
    scanned: int = Field(0, description="Photos newly read and added or updated in the index")
    skipped_cached: int = Field(0, description="Photos already in the index and unchanged (not re-read)")
    metadata_updated: int = Field(0, description="Cached photos whose date was improved from a Takeout sidecar")
    skipped_unsupported: int = Field(0, description="Files that are not supported photos (e.g. text files)")
    skipped_videos: int = Field(0, description="Video files, skipped in this version")
    failed: int = Field(0, description="Files or folders that could not be read")
    removed_from_index: int = Field(0, description="Index entries dropped because the file is gone from the folder")
    sidecars_used: int = 0
    images_without_sidecar: int = 0
    hit_limit: bool = Field(False, description="True if the limit stopped the scan early")
    remaining: int = Field(0, description="New or changed photos still waiting (only when hit_limit is true)")
    elapsed_seconds: float = 0.0
    warnings: list[str] = Field(default_factory=list, description="First few problems found")
    notes: list[str] = Field(default_factory=list, description="Plain-language remarks about the result")


class LibraryStatus(BaseModel):
    """What library_get_status returns."""

    total_photos: int = 0
    total_size_bytes: int = 0
    formats: dict[str, int] = Field(default_factory=dict)
    taken_at_sources: dict[str, int] = Field(
        default_factory=dict, description="How many dates came from sidecar, exif or file time"
    )
    edited_copies: int = Field(0, description="Photos that are Google's '-edited' versions")
    earliest_taken_at: datetime | None = None
    latest_taken_at: datetime | None = None
    last_scan_at: datetime | None = None
    last_scan_folder: str | None = None
    database_path: str = ""
    notes: list[str] = Field(default_factory=list)