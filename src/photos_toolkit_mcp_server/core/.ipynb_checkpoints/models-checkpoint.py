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
    scanned: int = 0
    skipped_cached: int = 0
    skipped_unsupported: int = 0
    skipped_videos: int = 0
    failed: int = 0
    hit_limit: bool = False
    elapsed_seconds: float = 0.0
    warnings: list[str] = Field(default_factory=list, description="First few problems found")


class LibraryStatus(BaseModel):
    """What library_get_status returns."""

    total_photos: int = 0
    formats: dict[str, int] = Field(default_factory=dict)
    earliest_taken_at: datetime | None = None
    latest_taken_at: datetime | None = None
    last_scan_at: datetime | None = None
    database_path: str = ""
    notes: list[str] = Field(default_factory=list)