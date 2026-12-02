"""Photo sources, and a helper that picks the right one for a folder."""
from __future__ import annotations

import re
from pathlib import Path

from .base import DiscoveryStats, PhotoSource, SourceError, SourceItem, walk_directories
from .local_folder import LocalFolderSource
from .takeout import TakeoutSource

SOURCE_KINDS = ("auto", "takeout", "folder")

# Names such as IMG_1.jpg.json, IMG_1.jpg.supplemental-metadata.json or IMG_1.jpg(1).json
_SIDECAR_LIKE = re.compile(
    r"\.(jpe?g|png|webp|heic|heif|gif|mp4|mov)(\.[^.]*)?(\(\d+\))?\.json$", re.IGNORECASE
)


def looks_like_takeout(root: Path, max_files: int = 5000) -> bool:
    """True if the folder contains Takeout-style sidecars (checks at most max_files names)."""
    seen = 0
    for _, files in walk_directories(root, True, DiscoveryStats()):
        for name in files:
            seen += 1
            if _SIDECAR_LIKE.search(name):
                return True
            if seen >= max_files:
                return False
    return False


def get_source(kind: str, root: Path) -> PhotoSource:
    """Return the source for `kind`: "auto" (default), "takeout" or "folder"."""
    kind = kind.strip().lower()
    if kind == "auto":
        kind = "takeout" if looks_like_takeout(root) else "folder"
    if kind == "takeout":
        return TakeoutSource()
    if kind == "folder":
        return LocalFolderSource()
    raise ValueError(f"Unknown source '{kind}'. Choose one of: {', '.join(SOURCE_KINDS)}")


__all__ = [
    "DiscoveryStats", "LocalFolderSource", "PhotoSource", "SOURCE_KINDS",
    "SourceError", "SourceItem", "TakeoutSource", "get_source", "looks_like_takeout",
]