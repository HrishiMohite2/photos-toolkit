"""Opening images safely, fixing rotation, and making thumbnails.

Photo files are untrusted input: any of them can be corrupt, truncated or
hostile. Every problem is reported as ImageReadError so callers can skip the
file with a warning instead of crashing.
"""
from __future__ import annotations

import base64
import io
import os
import re
import warnings
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal

import numpy as np
import pillow_heif
from PIL import Image, ImageOps

from .logging import safe_text
from .platform import to_long_path

IMAGE_EXTENSIONS = frozenset({".jpg", ".jpeg", ".png", ".webp", ".heic", ".heif"})
VIDEO_EXTENSIONS = frozenset({
    ".mp4", ".mov", ".m4v", ".avi", ".mkv", ".3gp", ".webm",
    ".mts", ".m2ts", ".wmv", ".mpg", ".mpeg",
})

FileKind = Literal["image", "video", "other"]

_EXIF_ORIENTATION = 0x0112
_SWAPS_WIDTH_AND_HEIGHT = {5, 6, 7, 8}  # EXIF orientations that turn the photo on its side
_THUMB_KEY = re.compile(r"[0-9a-f]{8,64}")
_heif_registered = False


class ImageReadError(Exception):
    """A file could not be read as an image (corrupt, truncated, unsupported, too large)."""


@dataclass(frozen=True)
class LoadedImage:
    """An opened photo, ready for hashing or thumbnails."""

    image: Image.Image  # RGB, upright, possibly reduced in size
    width: int          # true width as displayed (after rotation), NOT the reduced size
    height: int         # true height as displayed
    format: str         # "JPEG", "PNG", "WEBP", "HEIF", ...


def register_heif() -> None:
    """Teach Pillow to open (and, for tests, write) HEIC/HEIF. Safe to call many times."""
    global _heif_registered
    if not _heif_registered:
        pillow_heif.register_heif_opener()
        _heif_registered = True


def heic_support() -> tuple[bool, str]:
    """Check that HEIC really works by encoding and decoding a tiny image in memory."""
    try:
        register_heif()
        buffer = io.BytesIO()
        Image.new("RGB", (16, 16), (200, 30, 30)).save(buffer, format="HEIF")
        buffer.seek(0)
        with Image.open(buffer) as check:
            check.load()
        return True, f"HEIC/HEIF works (pillow-heif {pillow_heif.__version__})"
    except Exception as exc:  # any failure means "not supported here"
        return False, f"HEIC/HEIF is not working: {exc}"


def classify_file(path: Path) -> FileKind:
    """Decide by extension: a supported image, a video (skipped in v1), or something else."""
    suffix = path.suffix.lower()
    if suffix in IMAGE_EXTENSIONS:
        return "image"
    if suffix in VIDEO_EXTENSIONS:
        return "video"
    return "other"


def to_rgb(img: Image.Image) -> Image.Image:
    """Convert any Pillow mode to plain RGB. Transparency is flattened onto white."""
    if img.mode == "RGB":
        return img
    if img.mode in ("RGBA", "LA") or (img.mode == "P" and "transparency" in img.info):
        rgba = img.convert("RGBA")
        background = Image.new("RGB", rgba.size, (255, 255, 255))
        background.paste(rgba, mask=rgba.getchannel("A"))
        return background
    if img.mode in ("I", "I;16", "I;16L", "I;16B"):  # 16-bit grayscale
        scaled = np.clip(np.asarray(img, dtype=np.float32) / 256.0, 0, 255).astype("uint8")
        return Image.fromarray(scaled, "L").convert("RGB")
    return img.convert("RGB")


def load_image(path: Path, max_side: int | None = None) -> LoadedImage:
    """Open a photo as an upright RGB image.

    If max_side is given, the returned image is shrunk so its longest side is at
    most max_side. For JPEGs this is much faster, because the decoder can skip
    detail we do not need. width/height always report the true, full size.
    """
    register_heif()
    try:
        with warnings.catch_warnings():
            # Treat "suspiciously huge image" warnings as errors (decompression-bomb protection).
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(to_long_path(path)) as img:
                fmt = (img.format or "UNKNOWN").upper()
                if fmt == "MPO":  # iPhone multi-picture JPEG
                    fmt = "JPEG"
                width, height = img.size
                orientation = img.getexif().get(_EXIF_ORIENTATION, 1)
                if orientation in _SWAPS_WIDTH_AND_HEIGHT:
                    width, height = height, width
                if max_side and fmt == "JPEG":
                    img.draft("RGB", (max_side, max_side))
                img.load()  # a truncated file fails here, inside our try block
                upright = ImageOps.exif_transpose(img)
                rgb = to_rgb(upright)
                if max_side:
                    rgb.thumbnail((max_side, max_side), Image.Resampling.LANCZOS)
                return LoadedImage(image=rgb, width=width, height=height, format=fmt)
    except Exception as exc:  # decoders raise many different error types on bad files
        raise ImageReadError(
            f"Cannot read image '{safe_text(path.name)}': {type(exc).__name__}: {safe_text(exc)}"
        ) from exc


def jpeg_bytes(img: Image.Image, quality: int = 80) -> bytes:
    """Encode an RGB image as JPEG bytes."""
    buffer = io.BytesIO()
    img.save(buffer, format="JPEG", quality=quality, optimize=True)
    return buffer.getvalue()


def thumbnail_bytes(path: Path, size: int = 256, quality: int = 80) -> bytes:
    """Make a small JPEG thumbnail (longest side = size) and return its bytes."""
    return jpeg_bytes(load_image(path, max_side=size).image, quality)


def data_uri(jpeg: bytes) -> str:
    """Turn JPEG bytes into a data: URI, so a thumbnail can travel inside JSON or HTML."""
    return "data:image/jpeg;base64," + base64.b64encode(jpeg).decode("ascii")


def ensure_thumbnail(
    path: Path, key: str, thumbs_dir: Path, size: int = 256, quality: int = 80
) -> Path:
    """Return the cached thumbnail file for a photo, creating it if needed.

    `key` is the photo's SHA-256, so identical photos share one thumbnail.
    """
    if not _THUMB_KEY.fullmatch(key):
        raise ValueError("thumbnail key must be 8-64 lowercase hex characters")
    target = thumbs_dir / key[:2] / f"{key}_{size}.jpg"
    if target.exists():
        return target
    data = thumbnail_bytes(path, size, quality)
    target.parent.mkdir(parents=True, exist_ok=True)
    temp = target.with_name(f"{target.name}.{os.getpid()}.tmp")
    temp.write_bytes(data)
    os.replace(temp, target)  # atomic: nobody ever sees a half-written thumbnail
    return target
    # ---------- EXIF "taken" time ----------

_EXIF_IFD = 0x8769          # pointer to the block that holds the camera details
_DATETIME_ORIGINAL = 0x9003  # when the shutter was pressed
_DATETIME_DIGITIZED = 0x9004
_DATETIME = 0x0132           # when the file was last saved (weakest hint)


def parse_exif_datetime(raw: object) -> datetime | None:
    """Parse "2021:01:31 14:05:09". EXIF has no timezone, so the result is labelled UTC."""
    if isinstance(raw, bytes):
        raw = raw.decode("ascii", "ignore")
    if not isinstance(raw, str):
        return None
    try:
        moment = datetime.strptime(raw.strip().strip("\x00")[:19], "%Y:%m:%d %H:%M:%S")
    except ValueError:  # includes the "0000:00:00 00:00:00" placeholder some cameras write
        return None
    moment = moment.replace(tzinfo=timezone.utc)
    return moment if 1971 <= moment.year < 2100 else None


def read_exif_datetime(path: Path) -> datetime | None:
    """The time a photo was taken according to its EXIF data, or None if it has none."""
    register_heif()
    try:
        with Image.open(to_long_path(path)) as img:
            exif = img.getexif()
            details = exif.get_ifd(_EXIF_IFD)
            raw = details.get(_DATETIME_ORIGINAL) or details.get(_DATETIME_DIGITIZED) or exif.get(_DATETIME)
    except Exception:  # corrupt files are reported by the fingerprint step, not here
        return None
    return parse_exif_datetime(raw)