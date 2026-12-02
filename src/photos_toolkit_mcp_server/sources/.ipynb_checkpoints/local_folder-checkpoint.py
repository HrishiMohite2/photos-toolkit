"""A plain folder of photos: no extra information, just the files."""
from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

from .base import DiscoveryStats, PhotoSource, SourceItem, build_item, split_files, walk_directories


class LocalFolderSource(PhotoSource):
    """Lists supported images in any folder."""

    name = "folder"

    def iter_items(
        self, root: Path, recursive: bool, stats: DiscoveryStats
    ) -> Iterator[SourceItem]:
        for directory, files in walk_directories(root, recursive, stats):
            images, _ = split_files(files, stats, keep_json=False)
            for file_name in images:
                item = build_item(directory / file_name, stats)
                if item is not None:
                    yield item