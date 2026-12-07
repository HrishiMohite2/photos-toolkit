"""Tests for the screenshot cropper's detection engine (features/edit/detect.py)."""
from __future__ import annotations

import time

import numpy as np
import pytest
from PIL import Image

from photos_toolkit_mcp_server.features.edit.detect import find_crop_candidates
from photos_toolkit_mcp_server.features.edit.models import CropCandidate

from screenshots import DARK, add_side_bars, invert, make_screenshot, stack_two_pictures


def close(value: int, expected: int, tolerance: int = 2) -> bool:
    return abs(value - expected) <= tolerance


@pytest.mark.parametrize("kind", ["quote", "photo"])
def test_a_clear_picture_is_found_and_marked_sure(kind):
    img, (top, bottom) = make_screenshot(kind)
    best = find_crop_candidates(img)[0]
    assert best.confidence == "sure"
    assert close(best.top, top + 1) and close(best.bottom, bottom - 1)      # 1 pixel inside each edge
    assert best.left == 0 and best.right == img.width


@pytest.mark.parametrize("picture_height", [400, 700, 1100])
def test_pictures_of_other_heights(picture_height):
    img, (top, bottom) = make_screenshot("photo", picture_height=picture_height)
    best = find_crop_candidates(img)[0]
    assert best.confidence == "sure" and close(best.top, top + 1) and close(best.bottom, bottom - 1)


def test_inset_can_be_changed_or_switched_off():
    img, (top, bottom) = make_screenshot("quote")
    flush = find_crop_candidates(img, inset=0)[0]
    deep = find_crop_candidates(img, inset=4)[0]
    assert close(flush.top, top) and close(flush.bottom, bottom)
    assert close(deep.top, top + 4) and close(deep.bottom, bottom - 4)


def test_story_with_a_dark_sky_is_flagged_and_the_right_box_is_offered():
    img, (top, bottom) = make_screenshot("story")
    found = find_crop_candidates(img)
    assert found[0].confidence == "check"
    assert any(close(c.top, top + 1, 3) and close(c.bottom, bottom - 1, 3) for c in found), [c.box for c in found]
    assert all(c.confidence == "check" for c in found)


def test_light_mode_screenshots_work_too():
    photo, (top, bottom) = make_screenshot("photo", dark=False)
    best = find_crop_candidates(photo)[0]
    assert best.confidence == "sure" and close(best.top, top + 1) and close(best.bottom, bottom - 1)
    dark_photo, (dtop, _) = make_screenshot("photo")
    inverted = find_crop_candidates(invert(dark_photo))[0]               # same screenshot with its colours flipped
    assert inverted.confidence == "sure" and close(inverted.top, dtop + 1)


def test_a_near_white_card_on_a_light_app_is_flagged_not_guessed():
    """White card on an almost-white app is genuinely ambiguous, so the answer must be 'check'."""
    img, (top, bottom) = make_screenshot("quote", dark=False)
    found = find_crop_candidates(img)
    assert found and all(c.confidence == "check" for c in found)


def test_heavy_text_inside_a_card_does_not_split_it():
    """Lines of dark text wider than half the card look like the app background; the card must stay in one piece."""
    img, (top, bottom) = make_screenshot("quote")
    best = find_crop_candidates(img)[0]
    assert best.confidence == "sure" and best.height >= (bottom - top) - 4


def test_a_card_the_colour_of_the_app_finds_nothing():
    img, _ = make_screenshot("same")
    assert find_crop_candidates(img) == []


def test_a_screenshot_with_no_picture_finds_nothing():
    img, _ = make_screenshot("none")
    assert find_crop_candidates(img) == []


def test_an_ordinary_photo_is_returned_whole_so_nothing_would_be_removed():
    photo = Image.fromarray(np.random.default_rng(3).integers(0, 255, (600, 800, 3), dtype=np.uint8))
    best = find_crop_candidates(photo)[0]
    assert best.box == (0, 0, 800, 600)
    assert best.removed_fraction(800, 600) == 0.0


def test_bigger_screens_give_the_same_picture_at_double_size():
    small, (top, bottom) = make_screenshot("photo", size=(720, 1600))
    big, (btop, bbottom) = make_screenshot("photo", size=(1440, 3200))
    best_small, best_big = find_crop_candidates(small)[0], find_crop_candidates(big)[0]
    assert best_big.confidence == "sure"
    assert close(best_big.top, btop + 1, 3) and close(best_big.bottom, bbottom - 1, 3)
    assert close(best_big.top, best_small.top * 2, 6)


def test_side_bars_of_the_app_colour_are_trimmed():
    img, (top, bottom) = make_screenshot("photo")
    barred = add_side_bars(img, (top, bottom), bar=60)
    best = find_crop_candidates(barred)[0]
    assert close(best.left, 61, 3) and close(best.right, 720 - 61, 3)


def test_no_side_trimming_when_there_are_no_bars():
    img, _ = make_screenshot("quote")
    best = find_crop_candidates(img)[0]
    assert (best.left, best.right) == (0, 720)


def test_two_pictures_of_similar_size_are_flagged_and_both_offered():
    img, spans = stack_two_pictures()
    found = find_crop_candidates(img)
    assert found[0].confidence == "check"
    tops = [c.top for c in found]
    assert any(close(t, spans[0][0] + 1, 3) for t in tops) and any(close(t, spans[1][0] + 1, 3) for t in tops)


def test_a_much_smaller_second_picture_is_ignored():
    img, (top, bottom) = make_screenshot("photo", picture_height=900)
    found = find_crop_candidates(img)
    assert len(found) == 1 and found[0].confidence == "sure"


def test_tiny_and_odd_images_do_not_crash():
    assert find_crop_candidates(Image.new("RGB", (10, 10), DARK)) == []
    assert find_crop_candidates(Image.new("L", (300, 900), 40)) == []
    assert find_crop_candidates(Image.new("RGBA", (300, 900), (12, 15, 20, 255))) == []
    palette = Image.new("P", (400, 900), 3)
    find_crop_candidates(palette)                                              # must simply not raise


def test_greyscale_and_alpha_screenshots_are_accepted():
    img, (top, bottom) = make_screenshot("photo")
    for mode in ("L", "RGBA"):
        best = find_crop_candidates(img.convert(mode))[0]
        assert close(best.top, top + 1, 3) and close(best.bottom, bottom - 1, 3)


def test_the_input_image_is_not_changed():
    img, _ = make_screenshot("quote")
    before = np.asarray(img).copy()
    find_crop_candidates(img)
    assert np.array_equal(before, np.asarray(img))


def test_results_are_the_same_every_time():
    img, _ = make_screenshot("story")
    assert [c.box for c in find_crop_candidates(img)] == [c.box for c in find_crop_candidates(img)]


def test_candidate_helpers():
    c = CropCandidate(left=0, top=200, right=720, bottom=1100, confidence="sure", reason="x")
    assert (c.width, c.height, c.box) == (720, 900, (0, 200, 720, 1100))
    assert c.removed_fraction(720, 1600) == pytest.approx(1 - 900 / 1600)
    with pytest.raises(Exception):
        CropCandidate(left=0, top=0, right=10, bottom=10, confidence="maybe", reason="x")


def test_one_screenshot_takes_well_under_two_seconds():
    img, _ = make_screenshot("photo")
    start = time.perf_counter()
    find_crop_candidates(img)
    assert time.perf_counter() - start < 2.0