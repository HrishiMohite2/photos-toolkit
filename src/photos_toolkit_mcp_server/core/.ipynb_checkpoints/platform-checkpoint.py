"""Small helpers that hide differences between macOS, Windows and Linux."""
from __future__ import annotations

import os
import re
import shutil
import sys
import unicodedata
from pathlib import Path

IS_WINDOWS = sys.platform.startswith("win")
IS_MACOS = sys.platform == "darwin"
IS_LINUX = sys.platform.startswith("linux")

# Junk that operating systems and zip tools add. We never treat these as photos.
_SKIP_NAMES = {
    ".ds_store",
    "thumbs.db",
    "desktop.ini",
    "__macosx",
    ".spotlight-v100",
    ".trashes",
    ".fseventsd",
}

_ILLEGAL_FILENAME_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_WINDOWS_RESERVED = {
    "con", "prn", "aux", "nul",
    *(f"com{i}" for i in range(1, 10)),
    *(f"lpt{i}" for i in range(1, 10)),
}


def should_skip_name(name: str) -> bool:
    """True for OS junk files/folders such as .DS_Store, ._IMG.jpg, __MACOSX, Thumbs.db."""
    return name.lower() in _SKIP_NAMES or name.startswith("._")


def normalize_path_text(text: str) -> str:
    """Unicode NFC form. Use for COMPARING or DISPLAYING names, never for opening files.

    macOS may store "é" as two characters (NFD) while Takeout JSON files use one (NFC).
    Normalizing both sides lets us match them.
    """
    return unicodedata.normalize("NFC", text)


def resolve_user_path(text: str | os.PathLike[str]) -> Path:
    """Turn text typed or pasted by a person into an absolute Path.

    Handles surrounding quotes, "~", and (on macOS/Linux) terminal drag-and-drop
    style escaping such as My\\ Photos.
    """
    raw = os.fspath(text).strip()
    if len(raw) >= 2 and raw[0] == raw[-1] and raw[0] in "\"'":
        raw = raw[1:-1].strip()
    if not IS_WINDOWS:
        raw = re.sub(r"\\(.)", r"\1", raw)
    path = Path(raw).expanduser()
    try:
        return path.resolve()
    except OSError:
        return path.absolute()


def windows_long_path_text(text: str, threshold: int = 240) -> str:
    """Add the \\\\?\\ prefix that lets Windows open paths longer than ~260 characters."""
    if text.startswith("\\\\?\\") or len(text) < threshold:
        return text
    if text.startswith("\\\\"):  # network path: \\server\share\...
        return "\\\\?\\UNC\\" + text[2:]
    return "\\\\?\\" + text


def to_long_path(path: Path) -> Path:
    """Return a path safe to open even when very long. No change on macOS/Linux."""
    if not IS_WINDOWS:
        return path
    return Path(windows_long_path_text(str(path.absolute())))


def is_case_insensitive_fs(directory: Path) -> bool | None:
    """Check (read-only) whether a folder's filesystem ignores letter case.

    Returns None if it cannot be determined (empty or unreadable folder).
    """
    try:
        for entry in directory.iterdir():
            swapped = entry.name.swapcase()
            if swapped == entry.name:
                continue
            other = directory / swapped
            try:
                return other.exists() and other.samefile(entry)
            except OSError:
                return None
    except OSError:
        return None
    return None


def safe_filename(name: str, max_length: int = 120, fallback: str = "untitled") -> str:
    """Make a string safe as a file or folder name on every OS."""
    cleaned = normalize_path_text(name)
    cleaned = _ILLEGAL_FILENAME_CHARS.sub("_", cleaned).strip(" .")
    if cleaned.split(".")[0].lower() in _WINDOWS_RESERVED:
        cleaned = "_" + cleaned
    if len(cleaned) > max_length:
        suffix = Path(cleaned).suffix
        if len(suffix) > 10:
            suffix = ""
        cleaned = cleaned[: max_length - len(suffix)].rstrip(" .") + suffix
    return cleaned or fallback


def format_bytes(n: int | float) -> str:
    """Human-friendly size, e.g. 1536 -> '1.5 KB'."""
    value = float(n)
    for unit in ("B", "KB", "MB", "GB"):
        if abs(value) < 1024:
            return f"{value:.0f} {unit}" if unit == "B" else f"{value:.1f} {unit}"
        value /= 1024
    return f"{value:.1f} TB"


def free_disk_bytes(path: Path) -> int:
    """Free space on the disk that holds `path` (the path itself need not exist yet)."""
    probe = path
    while not probe.exists() and probe != probe.parent:
        probe = probe.parent
    return shutil.disk_usage(probe).free