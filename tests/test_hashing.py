"""Tests for core/imaging.py and core/hashing.py."""
from __future__ import annotations

import hashlib
from pathlib import Path

import pytest
from PIL import Image

from photos_toolkit_mcp_server.core.hashing import (
    fingerprint_file,
    hamming_distance,
    hamming_hex,
    sha256_file,
)
from photos_toolkit_mcp_server.core.imaging import (
    ImageReadError,
    classify_file,
    data_uri,
    ensure_thumbnail,
    heic_support,
    load_image,
)

DEFAULT_THRESHOLD = 8  # the match feature's default max_distance


@pytest.fixture(scope="module")
def fps(sample_images):
    """Fingerprint of every sample photo, computed once for this file."""
    return {name: fingerprint_file(path) for name, path in sample_images.items()}


def phash_distance(fps, a: str, b: str) -> int:
    return hamming_hex(fps[a].phash, fps[b].phash)


def dhash_distance(fps, a: str, b: str) -> int:
    return hamming_hex(fps[a].dhash, fps[b].dhash)


def test_sha256_matches_hashlib(sample_images):
    expected = hashlib.sha256(sample_images["original"].read_bytes()).hexdigest()
    assert sha256_file(sample_images["original"]) == expected


def test_hash_strings_have_16_hex_characters(fps):
    for fp in fps.values():
        assert len(fp.phash) == 16 and len(fp.dhash) == 16
        int(fp.phash, 16)
        int(fp.dhash, 16)


def test_exact_copy_is_identical(fps):
    assert fps["exact_copy"].sha256 == fps["original"].sha256
    assert phash_distance(fps, "original", "exact_copy") == 0
    assert dhash_distance(fps, "original", "exact_copy") == 0


def test_resized_copy_is_similar_but_not_exact(fps):
    assert fps["resized"].sha256 != fps["original"].sha256
    assert (fps["resized"].width, fps["resized"].height) == (320, 240)
    assert phash_distance(fps, "original", "resized") < DEFAULT_THRESHOLD
    assert dhash_distance(fps, "original", "resized") < DEFAULT_THRESHOLD


def test_recompressed_copy_is_similar_but_not_exact(fps):
    assert fps["recompressed"].sha256 != fps["original"].sha256
    assert phash_distance(fps, "original", "recompressed") < DEFAULT_THRESHOLD
    assert dhash_distance(fps, "original", "recompressed") < DEFAULT_THRESHOLD


def test_slightly_cropped_copy_is_close(fps):
    assert phash_distance(fps, "original", "cropped") <= 10


def test_unrelated_image_is_far_away(fps):
    assert phash_distance(fps, "original", "unrelated") > 16
    assert dhash_distance(fps, "original", "unrelated") > 16


def test_exif_rotation_is_applied(fps):
    """Pixels are stored on their side, but the photo is DISPLAYED upright, so it matches."""
    assert (fps["rotated_exif"].width, fps["rotated_exif"].height) == (640, 480)
    assert phash_distance(fps, "original", "rotated_exif") < DEFAULT_THRESHOLD


def test_pixel_rotated_copy_is_not_matched_by_plain_hashes(fps):
    """Known limitation: pHash/dHash are not rotation-proof. A photo whose pixels were
    really turned 90 degrees looks like a different photo to them."""
    assert (fps["rotated_pixels"].width, fps["rotated_pixels"].height) == (480, 640)
    assert phash_distance(fps, "original", "rotated_pixels") > DEFAULT_THRESHOLD


@pytest.mark.parametrize("name, expected_format", [("as_png", "PNG"), ("as_webp", "WEBP")])
def test_other_formats_are_read_and_match(fps, name, expected_format):
    assert fps[name].format == expected_format
    assert phash_distance(fps, "original", name) < DEFAULT_THRESHOLD


def test_heic_is_read_and_matches(fps):
    if "as_heic" not in fps:
        pytest.skip("HEIC encoder not available on this machine")
    assert fps["as_heic"].format == "HEIF"
    assert phash_distance(fps, "original", "as_heic") < DEFAULT_THRESHOLD


def test_heic_support_report():
    ok, message = heic_support()
    assert isinstance(ok, bool) and message


def test_corrupt_file_raises_image_read_error(tmp_path):
    bad = tmp_path / "broken.jpg"
    bad.write_bytes(b"this is not an image at all")
    with pytest.raises(ImageReadError):
        fingerprint_file(bad)


def test_truncated_file_raises_image_read_error(sample_images, tmp_path):
    data = sample_images["original"].read_bytes()
    cut = tmp_path / "cut.jpg"
    cut.write_bytes(data[: len(data) // 2])
    with pytest.raises(ImageReadError):
        fingerprint_file(cut)


def test_missing_file_raises_image_read_error(tmp_path):
    with pytest.raises(ImageReadError):
        fingerprint_file(tmp_path / "nope.jpg")


def test_transparent_png_is_flattened_onto_white(tmp_path):
    path = tmp_path / "clear.png"
    Image.new("RGBA", (40, 30), (255, 0, 0, 0)).save(path)  # fully transparent red
    loaded = load_image(path)
    assert loaded.image.mode == "RGB"
    assert loaded.image.getpixel((0, 0)) == (255, 255, 255)


def test_thumbnail_is_created_once_and_reused(sample_images, fps, tmp_path):
    thumbs = tmp_path / "thumbs"
    key = fps["original"].sha256
    first = ensure_thumbnail(sample_images["original"], key, thumbs, size=128)
    assert first.is_file()
    with Image.open(first) as thumb:
        assert max(thumb.size) == 128
    stamp = first.stat().st_mtime_ns
    second = ensure_thumbnail(sample_images["original"], key, thumbs, size=128)
    assert second == first
    assert second.stat().st_mtime_ns == stamp  # not rewritten


def test_thumbnail_key_must_be_hex(sample_images, tmp_path):
    with pytest.raises(ValueError):
        ensure_thumbnail(sample_images["original"], "../evil", tmp_path)


def test_data_uri_prefix():
    assert data_uri(b"abc").startswith("data:image/jpeg;base64,")


@pytest.mark.parametrize("name, kind", [
    ("a.JPG", "image"), ("b.heic", "image"), ("c.webp", "image"),
    ("clip.MOV", "video"), ("movie.mp4", "video"),
    ("notes.txt", "other"), ("photo.jpg.json", "other"),
])
def test_classify_file(name, kind):
    assert classify_file(Path(name)) == kind


def test_hamming_distance():
    assert hamming_distance(0b1010, 0b0110) == 2
    assert hamming_hex("0" * 16, "f" * 16) == 64


def test_distance_table_for_learning(fps, capsys):
    """Always passes. Run with -s to see how far each edited copy is from the original."""
    with capsys.disabled():
        print("\n\ncopy             phash  dhash")
        for name in fps:
            print(f"{name:<16} {phash_distance(fps, 'original', name):>5}  "
                  f"{dhash_distance(fps, 'original', name):>5}")