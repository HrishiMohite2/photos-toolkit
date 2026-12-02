"""The common interface for places photos can come from, plus helpers every source shares."""
from __future__ import annotations

import os
from abc import ABC, abstractmethod
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from ..core.imaging import classify_file
from ..core.logging import safe_text
from ..core.platform import should_skip_name

MAX_WARNINGS = 20  # keep only the first few warning texts; the counters keep counting


class SourceError(Exception):
    """The chosen source cannot be used (for example, the folder does not exist)."""


@dataclass(frozen=True)
class SourceItem:
    """One photo file found by a source. No pixels have been read yet."""

    path: Path
    size: int
    mtime_ns: int
    sidecar_taken_at: datetime | None = None  # UTC, from a Takeout .json file if there was one
    original_name: str | None = None          # filename recorded by Google, if known
    is_edited: bool = False                   # True for Google's "-edited" copies


@dataclass
class DiscoveryStats:
    """Counters filled in while a source walks a folder."""

    images_found: int = 0
    videos_skipped: int = 0
    other_skipped: int = 0
    sidecars_used: int = 0
    images_without_sidecar: int = 0
    failed: int = 0
    warnings: list[str] = field(default_factory=list)

    def warn(self, message: str) -> None:
        if len(self.warnings) < MAX_WARNINGS:
            self.warnings.append(message)


class PhotoSource(ABC):
    """Anything that can list photos. Subclasses implement iter_items."""

    name: str = "base"

    @abstractmethod
    def iter_items(
        self, root: Path, recursive: bool, stats: DiscoveryStats
    ) -> Iterator[SourceItem]:
        """Yield one SourceItem per supported photo under root. Must never modify anything."""


def check_root(root: Path) -> Path:
    """Make sure root is an existing folder, with a clear message if not."""
    if not root.exists():
        raise SourceError(
            f"Folder not found: {safe_text(root)}. Check the path and that the drive is connected."
        )
    if not root.is_dir():
        raise SourceError(f"This is a file, not a folder: {safe_text(root)}")
    return root


def walk_directories(
    root: Path, recursive: bool, stats: DiscoveryStats
) -> Iterator[tuple[Path, list[str]]]:
    """Yield (folder, file names) for root and, if recursive, every folder below it.

    - Results are sorted, so every run sees the same order.
    - OS junk (.DS_Store, ._files, __MACOSX, Thumbs.db) is skipped.
    - Symbolic links to folders are NOT followed (this avoids endless loops).
    - A folder we are not allowed to read becomes a warning, not a crash.
    """
    check_root(root)

    def on_error(exc: OSError) -> None:
        stats.failed += 1
        stats.warn(f"Cannot read folder '{safe_text(getattr(exc, 'filename', root))}': {safe_text(exc)}")

    for dirpath, dirnames, filenames in os.walk(root, onerror=on_error, followlinks=False):
        dirnames[:] = sorted(d for d in dirnames if not should_skip_name(d)) if recursive else []
        files = sorted(f for f in filenames if not should_skip_name(f))
        yield Path(dirpath), files


def split_files(
    files: list[str], stats: DiscoveryStats, keep_json: bool
) -> tuple[list[str], list[str]]:
    """Sort file names into (images, json files). Videos and other files are only counted.

    With keep_json=True, .json files are returned as possible sidecars instead of being
    counted as "other".
    """
    images: list[str] = []
    jsons: list[str] = []
    for name in files:
        if keep_json and name.lower().endswith(".json"):
            jsons.append(name)
            continue
        kind = classify_file(Path(name))
        if kind == "image":
            images.append(name)
        elif kind == "video":
            stats.videos_skipped += 1
        else:
            stats.other_skipped += 1
    return images, jsons


def build_item(
    path: Path,
    stats: DiscoveryStats,
    *,
    sidecar_taken_at: datetime | None = None,
    original_name: str | None = None,
    is_edited: bool = False,
) -> SourceItem | None:
    """Look at one file's size and modified time (nothing else). None if it cannot be read."""
    try:
        info = path.stat()
    except OSError as exc:  # for example a broken symbolic link
        stats.failed += 1
        stats.warn(f"Cannot read file '{safe_text(path.name)}': {safe_text(exc)}")
        return None
    stats.images_found += 1
    return SourceItem(
        path=path,
        size=info.st_size,
        mtime_ns=info.st_mtime_ns,
        sidecar_taken_at=sidecar_taken_at,
        original_name=original_name,
        is_edited=is_edited,
    )