"""Google Photos Picker API source. Placeholder: built only in the optional last stage."""
from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

from .base import DiscoveryStats, PhotoSource, SourceItem


class PickerSource(PhotoSource):
    """Not implemented yet."""

    name = "picker"

    def iter_items(
        self, root: Path, recursive: bool, stats: DiscoveryStats
    ) -> Iterator[SourceItem]:
        raise NotImplementedError(
            "The Google Photos Picker source is an optional extra that has not been built yet."
        )