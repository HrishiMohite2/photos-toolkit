"""The script that scores the cropper against crops made by hand (scripts/score_crop_detector.py)."""
from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest
from PIL import Image

from screenshots import make_screenshot

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "score_crop_detector.py"


@pytest.fixture(scope="module")
def script():
    spec = importlib.util.spec_from_file_location("score_crop_detector", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_locate_crop_finds_an_exact_cut_out(script):
    img, _ = make_screenshot("photo")
    where = script.locate_crop(img, img.crop((0, 300, 720, 1000)))
    assert where is not None and (where[0], where[1]) == (0, 300) and where[2] < 0.5


def test_locate_crop_finds_a_cut_out_that_was_saved_as_jpeg(script, tmp_path):
    img, _ = make_screenshot("photo")
    path = tmp_path / "c.jpg"
    img.crop((10, 250, 700, 900)).save(path, quality=85)
    where = script.locate_crop(img, Image.open(path))
    assert where is not None and (where[0], where[1]) == (10, 250)


def test_locate_crop_refuses_something_that_is_not_a_cut_out(script):
    img, _ = make_screenshot("photo")
    other, _ = make_screenshot("photo", seed=99)
    assert script.locate_crop(img, other.crop((0, 300, 720, 1000))) is None
    assert script.locate_crop(img, img.crop((0, 300, 720, 1000)).resize((360, 350))) is None
    assert script.locate_crop(img.crop((0, 0, 100, 100)), img) is None


def test_overlap_of_boxes(script):
    assert script.overlap((0, 0, 10, 10), (0, 0, 10, 10)) == 1.0
    assert script.overlap((0, 0, 10, 10), (20, 20, 30, 30)) == 0.0
    assert script.overlap((0, 0, 10, 10), (0, 5, 10, 15)) == pytest.approx(1 / 3)


def make_pairs(folder: Path) -> None:
    for name, kind in (("a", "photo"), ("b", "quote"), ("c", "story")):
        img, (top, bottom) = make_screenshot(kind)
        img.save(folder / f"{name}.png")
        img.crop((0, top + 1, img.width, bottom - 1)).save(folder / f"{name}_copy.png")


def test_the_script_scores_pairs_in_one_folder(script, tmp_path, capsys):
    make_pairs(tmp_path)
    assert script.main([str(tmp_path)]) == 0
    out = capsys.readouterr().out
    assert "3 pair(s)" in out and "2 good" in out and "1 flagged" in out
    assert "a.png" in out and "a_copy.png" not in out.split("\n\n")[0]


def test_the_script_accepts_two_folders(script, tmp_path, capsys):
    shots, crops = tmp_path / "shots", tmp_path / "crops"
    shots.mkdir(), crops.mkdir()
    img, (top, bottom) = make_screenshot("photo")
    img.save(shots / "x.png")
    img.crop((0, top + 1, img.width, bottom - 1)).save(crops / "x.png")
    assert script.main([str(shots), str(crops)]) == 0
    assert "1 pair(s): 1 good" in capsys.readouterr().out


def test_a_confidently_wrong_answer_is_reported_and_fails_in_strict_mode(script, tmp_path, capsys):
    img, (top, bottom) = make_screenshot("photo")
    img.save(tmp_path / "a.png")
    img.crop((0, 300, img.width, 500)).save(tmp_path / "a_copy.png")          # a crop that is NOT the picture
    assert script.main([str(tmp_path)]) == 0
    assert "WRONG BUT SURE" in capsys.readouterr().out
    assert script.main([str(tmp_path), "--strict"]) == 1


def test_the_script_reports_a_crop_that_cannot_be_found_and_missing_pairs(script, tmp_path, capsys):
    img, _ = make_screenshot("photo")
    img.save(tmp_path / "a.png")
    img.crop((0, 300, 720, 1000)).resize((300, 300)).save(tmp_path / "a_copy.png")
    script.main([str(tmp_path)])
    assert "was not found inside it" in capsys.readouterr().out
    empty = tmp_path / "empty"
    empty.mkdir()
    assert script.main([str(empty)]) == 2
    assert script.main([str(tmp_path / "missing")]) == 2