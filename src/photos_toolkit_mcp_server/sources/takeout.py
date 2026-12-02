"""Google Takeout: photos plus the .json "sidecar" files Google puts beside them.

Sidecar naming patterns handled (Google does not document them and has changed them before):

  IMG_1.jpg                 ->  IMG_1.jpg.json                         classic
  IMG_1.jpg                 ->  IMG_1.jpg.supplemental-metadata.json   newer exports
  IMG_1.jpg                 ->  IMG_1.jpg.supplemental-meta.json       newer, name cut short
  IMG_1-edited.jpg          ->  IMG_1.jpg.json                         edited copies reuse the original's sidecar
  IMG_1(1).jpg              ->  IMG_1.jpg(1).json                      duplicate numbers move after the extension
  IMG_1(1).jpg              ->  IMG_1.jpg.supplemental-metadata(1).json
  very_long_name....jpg     ->  first ~46 characters + .json           long names are cut short
"""
from __future__ import annotations

import json
import re
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path, PurePath

from ..core.logging import safe_text
from ..core.platform import normalize_path_text
from .base import DiscoveryStats, PhotoSource, SourceItem, build_item, split_files, walk_directories


def _key(text: str) -> str:
    """Comparison form of a name: Unicode-normalized and case-folded."""
    return normalize_path_text(text).casefold()


# Google adds this to the file name of photos you edited, in the language of your account.
# Add more here if your export uses another language.
EDITED_SUFFIXES = tuple(
    _key(s) for s in ("-edited", "-bearbeitet", "-modifié", "-editado", "-modificato", "-bewerkt")
)
SUPPLEMENTAL = ".supplemental-metadata"
MIN_TRUNCATED_MATCH = 30          # a cut-short sidecar name must keep at least this many characters
MAX_SIDECAR_BYTES = 1_000_000     # real sidecars are about 1 KB; refuse anything absurd
EARLIEST_PLAUSIBLE = datetime(1971, 1, 1, tzinfo=timezone.utc)  # rejects the "0" placeholder
LATEST_PLAUSIBLE = datetime(2100, 1, 1, tzinfo=timezone.utc)
_NUMBER_AT_END = re.compile(r"^(?P<base>.*)\((?P<n>\d+)\)$", re.DOTALL)

SidecarIndex = dict[tuple[str, int | None], str]  # (name without .json, number) -> real file name


@dataclass(frozen=True)
class SidecarData:
    """The facts we use from one sidecar file."""

    taken_at: datetime | None
    original_name: str | None


def index_sidecars(json_names: list[str]) -> SidecarIndex:
    """Index the .json files of one folder for fast lookup."""
    index: SidecarIndex = {}
    for name in json_names:
        stem = _key(name[: -len(".json")])
        match = _NUMBER_AT_END.match(stem)
        if match:
            index.setdefault((match["base"], int(match["n"])), name)
        else:
            index.setdefault((stem, None), name)
    return index


def candidate_readings(file_name: str) -> tuple[list[tuple[str, int | None]], bool]:
    """All sensible ways to read a photo's name as (sidecar title, duplicate number).

    Also returns whether the name looks like an edited copy.
    """
    path = PurePath(file_name)
    ext = _key(path.suffix)
    stem = _key(path.stem)
    stems: list[tuple[str, int | None]] = [(stem, None)]  # the name exactly as it is
    match = _NUMBER_AT_END.match(stem)
    if match:  # "IMG_1(1)" may really mean "IMG_1, duplicate number 1"
        stems.append((match["base"], int(match["n"])))

    readings = [(s + ext, n) for s, n in stems]
    is_edited = False
    for s, n in stems:
        for suffix in EDITED_SUFFIXES:
            if s.endswith(suffix):
                is_edited = True
                readings.append((s[: -len(suffix)] + ext, n))
    return readings, is_edited


def match_sidecar(file_name: str, index: SidecarIndex) -> tuple[str | None, bool]:
    """Find the sidecar file name for a photo. Returns (sidecar name or None, is_edited)."""
    readings, is_edited = candidate_readings(file_name)
    if not index:
        return None, is_edited
    for title, number in readings:
        hit = index.get((title, number))
        if hit:
            return hit, is_edited
        # Newer exports append ".supplemental-metadata", and long names get cut short.
        # So try every shortened form of "title.supplemental-metadata", longest first.
        full = title + SUPPLEMENTAL
        shortest = min(len(title), MIN_TRUNCATED_MATCH)
        for length in range(len(full), shortest - 1, -1):
            hit = index.get((full[:length], number))
            if hit:
                return hit, is_edited
    return None, is_edited


def parse_timestamp(value: object) -> datetime | None:
    """Takeout stores the taken time as seconds since 1970 (UTC), written as text."""
    try:
        moment = datetime.fromtimestamp(int(float(str(value))), tz=timezone.utc)
    except (ValueError, OverflowError, OSError):
        return None
    if not (EARLIEST_PLAUSIBLE <= moment < LATEST_PLAUSIBLE):
        return None
    return moment


def read_sidecar(path: Path, stats: DiscoveryStats) -> SidecarData | None:
    """Read one sidecar. The file is untrusted input: any problem becomes a warning."""
    try:
        if path.stat().st_size > MAX_SIDECAR_BYTES:
            stats.warn(f"Ignoring oversized sidecar '{safe_text(path.name)}'")
            return None
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError, RecursionError) as exc:
        stats.warn(f"Cannot read sidecar '{safe_text(path.name)}': {safe_text(exc)}")
        return None
    if not isinstance(data, dict):
        stats.warn(f"Sidecar '{safe_text(path.name)}' is not a JSON object")
        return None

    taken = data.get("photoTakenTime")
    taken_at = parse_timestamp(taken.get("timestamp")) if isinstance(taken, dict) else None
    title = data.get("title")
    original_name = safe_text(title, 255) if isinstance(title, str) and title.strip() else None
    return SidecarData(taken_at=taken_at, original_name=original_name)


class TakeoutSource(PhotoSource):
    """Lists photos in an unzipped Google Takeout and reads their sidecars."""

    name = "takeout"

    def iter_items(
        self, root: Path, recursive: bool, stats: DiscoveryStats
    ) -> Iterator[SourceItem]:
        for directory, files in walk_directories(root, recursive, stats):
            images, json_names = split_files(files, stats, keep_json=True)
            index = index_sidecars(json_names)
            cache: dict[str, SidecarData | None] = {}  # edited + original share one sidecar
            for file_name in images:
                sidecar_name, is_edited = match_sidecar(file_name, index)
                data: SidecarData | None = None
                if sidecar_name is not None:
                    if sidecar_name not in cache:
                        cache[sidecar_name] = read_sidecar(directory / sidecar_name, stats)
                    data = cache[sidecar_name]
                item = build_item(
                    directory / file_name,
                    stats,
                    sidecar_taken_at=data.taken_at if data else None,
                    original_name=data.original_name if data else None,
                    is_edited=is_edited,
                )
                if item is None:
                    continue
                if data is not None:
                    stats.sidecars_used += 1
                else:
                    stats.images_without_sidecar += 1
                yield item