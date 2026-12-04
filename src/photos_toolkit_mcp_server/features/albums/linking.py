"""Putting a photo into an album folder without ever changing the original.

Order in "auto" mode: symbolic link (no extra space), then hard link (no extra space, same drive
only), then a real copy. Nothing is ever overwritten.
"""
from __future__ import annotations

import os
import shutil
from pathlib import Path

LINK_MODES = ("symlink", "hardlink", "copy")


def already_placed(source: Path, target: Path) -> bool:
    """True if `target` already is a link to, or a copy of, `source` (so re-running is safe)."""
    try:
        if target.is_symlink():
            return target.resolve() == source.resolve()
        if target.is_file():
            if os.path.samefile(target, source):
                return True
            a, b = target.stat(), source.stat()
            return a.st_size == b.st_size and abs(a.st_mtime_ns - b.st_mtime_ns) < 2_000_000_000
    except OSError:
        return False
    return False


def _copy(source: Path, target: Path) -> None:
    partial = target.with_name(target.name + ".part")
    try:
        shutil.copy2(source, partial)
        os.replace(partial, target)
    finally:
        partial.unlink(missing_ok=True)


def place_file(source: Path, target: Path, mode: str = "auto") -> str:
    """Create `target` from `source`. Returns the method used. Raises FileExistsError, never overwrites."""
    if os.path.lexists(target):
        raise FileExistsError(str(target))
    if mode in ("auto", "symlink"):
        try:
            os.symlink(source.absolute(), target)
            return "symlink"
        except (OSError, NotImplementedError):
            if mode == "symlink":
                raise
    if mode in ("auto", "hardlink"):
        try:
            os.link(source, target)
            return "hardlink"
        except OSError:
            if mode == "hardlink":
                raise
    _copy(source, target)
    return "copy"