"""Fingerprints of a photo: SHA-256 (exact), pHash and dHash (similar)."""
from __future__ import annotations

import hashlib
from dataclasses import dataclass
from pathlib import Path

import imagehash
from PIL import Image

from .imaging import ImageReadError, load_image
from .logging import safe_text
from .platform import to_long_path

HASH_SIZE = 8            # 8 x 8 = 64 bits per perceptual hash
ANALYSIS_MAX_SIDE = 512  # photos are shrunk to this before hashing (faster, same result quality)


@dataclass(frozen=True)
class Fingerprint:
    """Everything we learn about a photo's pixels."""

    sha256: str
    phash: str   # 16 hex characters = 64 bits
    dhash: str   # 16 hex characters = 64 bits
    width: int
    height: int
    format: str


def sha256_file(path: Path, chunk_size: int = 1024 * 1024) -> str:
    """SHA-256 of the file's bytes, read in 1 MB pieces so huge files do not fill memory."""
    digest = hashlib.sha256()
    with open(to_long_path(path), "rb") as handle:
        while chunk := handle.read(chunk_size):
            digest.update(chunk)
    return digest.hexdigest()


def compute_perceptual_hashes(img: Image.Image) -> tuple[str, str]:
    """Return (phash, dhash) as 16-character hex strings."""
    return (
        str(imagehash.phash(img, hash_size=HASH_SIZE)),
        str(imagehash.dhash(img, hash_size=HASH_SIZE)),
    )


def hamming_distance(a: int, b: int) -> int:
    """Number of bits that differ between two hashes stored as integers."""
    return (a ^ b).bit_count()


def hamming_hex(a: str, b: str) -> int:
    """Same as hamming_distance, for hashes stored as hex strings."""
    return hamming_distance(int(a, 16), int(b, 16))


def fingerprint_file(path: Path) -> Fingerprint:
    """Read one photo and compute all its fingerprints. Raises ImageReadError on a bad file."""
    try:
        sha = sha256_file(path)
    except OSError as exc:
        raise ImageReadError(f"Cannot read file '{safe_text(path.name)}': {safe_text(exc)}") from exc
    loaded = load_image(path, max_side=ANALYSIS_MAX_SIDE)
    phash, dhash = compute_perceptual_hashes(loaded.image)
    return Fingerprint(
        sha256=sha,
        phash=phash,
        dhash=dhash,
        width=loaded.width,
        height=loaded.height,
        format=loaded.format,
    )