"""Check the screenshot cropper against crops you made by hand.

You give it screenshots and the same screenshots after YOU cropped them. For each pair it finds where
your crop sits inside the screenshot, asks the detector for its suggestions, and prints how well they agree.

    # both files in one folder:  Photo1.jpg (screenshot) and Photo1_copy.jpg (your crop)
    uv run python scripts/score_crop_detector.py ~/crop-samples

    # or two folders with the same file names
    uv run python scripts/score_crop_detector.py ~/screenshots ~/my-crops

Nothing is written or changed. Your crops must be exact cut-outs (not resized) to be found.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import numpy as np
from PIL import Image

from photos_toolkit_mcp_server.features.edit.detect import find_crop_candidates

IMAGE_TYPES = {".jpg", ".jpeg", ".png", ".webp"}
GOOD = 0.95          # a suggestion this close to your crop (overlap, 1.0 = identical) counts as a match
MAX_DIFFERENCE = 6.0  # average brightness difference (0-255) allowed when finding your crop inside the screenshot


def locate_crop(screenshot: Image.Image, crop: Image.Image) -> tuple[int, int, float] | None:
    """Find where `crop` sits inside `screenshot`. Returns (left, top, difference) or None if it is not an exact cut-out."""
    big = np.asarray(screenshot.convert("L"), dtype=np.float32)
    small = np.asarray(crop.convert("L"), dtype=np.float32)
    height, width = big.shape
    h, w = small.shape
    if h > height or w > width:
        return None
    s = 4

    def shrink(arr: np.ndarray) -> np.ndarray:
        r, c = arr.shape[0] // s * s, arr.shape[1] // s * s
        return arr[:r, :c].reshape(r // s, s, c // s, s).mean(axis=(1, 3))

    big_s, small_s = shrink(big), shrink(small)
    hs, ws = small_s.shape
    best = (float("inf"), 0, 0)
    for y in range(0, big_s.shape[0] - hs + 1):                       # coarse search on a 4x smaller copy
        for x in range(0, big_s.shape[1] - ws + 1):
            d = float(np.abs(big_s[y:y + hs, x:x + ws] - small_s).mean())
            if d < best[0]:
                best = (d, x, y)
    _, bx, by = best
    best = (float("inf"), 0, 0)
    for y in range(max(0, by * s - s), min(height - h, by * s + s) + 1):   # then exact, around the best spot
        for x in range(max(0, bx * s - s), min(width - w, bx * s + s) + 1):
            d = float(np.abs(big[y:y + h:2, x:x + w:2] - small[::2, ::2]).mean())
            if d < best[0]:
                best = (d, x, y)
    return (best[1], best[2], best[0]) if best[0] <= MAX_DIFFERENCE else None


def overlap(a: tuple[int, int, int, int], b: tuple[int, int, int, int]) -> float:
    """Intersection over union of two (left, top, right, bottom) boxes: 1.0 means identical."""
    iw = max(0, min(a[2], b[2]) - max(a[0], b[0]))
    ih = max(0, min(a[3], b[3]) - max(a[1], b[1]))
    inter = iw * ih
    union = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - inter
    return inter / union if union else 0.0


def find_pairs(before: Path, after: Path | None, suffix: str) -> list[tuple[Path, Path]]:
    pairs = []
    same_folder = after is None or after.resolve() == before.resolve()
    after_dir = before if same_folder else after
    for path in sorted(before.iterdir()):
        if path.suffix.lower() not in IMAGE_TYPES or (same_folder and path.stem.endswith(suffix)):
            continue
        for stem in (path.stem + suffix, path.stem):
            candidates = [p for p in after_dir.glob(stem + ".*") if p.suffix.lower() in IMAGE_TYPES and p != path]
            if candidates:
                pairs.append((path, sorted(candidates)[0]))
                break
    return pairs


def judge(manual: tuple[int, int, int, int], found) -> tuple[str, float]:
    """Returns (verdict, overlap of the FIRST suggestion with your crop)."""
    if not found:
        return "nothing found", 0.0
    scores = [overlap(manual, c.box) for c in found]
    if scores[0] >= GOOD:
        return "good", scores[0]
    if found[0].confidence == "sure":
        return "WRONG BUT SURE", scores[0]
    for n, score in enumerate(scores[1:], start=2):
        if score >= GOOD:
            return f"flagged for review; alternative #{n} matches ({score:.1%})", scores[0]
    return "flagged for review; no alternative matches", scores[0]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("before", type=Path, help="folder with the screenshots (and, with --suffix, your crops)")
    parser.add_argument("after", type=Path, nargs="?", help="folder with your crops, if it is a different folder")
    parser.add_argument("--suffix", default="_copy", help="ending of your crop's file name (default _copy)")
    parser.add_argument("--inset", type=int, default=1, help="pixels trimmed inside each edge (default 1)")
    parser.add_argument("--strict", action="store_true", help="exit with 1 if any suggestion is wrong but marked sure")
    args = parser.parse_args(argv)
    if not args.before.is_dir() or (args.after and not args.after.is_dir()):
        print("Error: give existing folders.", file=sys.stderr)
        return 2
    pairs = find_pairs(args.before, args.after, args.suffix)
    if not pairs:
        print("No pairs found. Name your crops like Photo1_copy.jpg next to Photo1.jpg, or use two folders.", file=sys.stderr)
        return 2

    print(f"{'screenshot':28s} {'your crop (top-bottom)':>22s}  {'first suggestion':>22s}  {'overlap':>7s}  verdict")
    tally: dict[str, int] = {}
    for shot_path, crop_path in pairs:
        with Image.open(shot_path) as shot, Image.open(crop_path) as crop:
            where = locate_crop(shot, crop)
            if where is None:
                print(f"{shot_path.name:28s} {'-':>22s}  {'-':>22s}  {'-':>7s}  your crop was not found inside it (resized or edited?)")
                tally["not found"] = tally.get("not found", 0) + 1
                continue
            manual = (where[0], where[1], where[0] + crop.width, where[1] + crop.height)
            found = find_crop_candidates(shot, inset=args.inset)
        verdict, score = judge(manual, found)
        first = f"{found[0].top}-{found[0].bottom} {found[0].confidence}" if found else "-"
        print(f"{shot_path.name:28s} {f'{manual[1]}-{manual[3]}':>22s}  {first:>22s}  {score:7.1%}  {verdict}")
        key = "good" if verdict == "good" else ("flagged" if verdict.startswith("flagged") else verdict.lower())
        tally[key] = tally.get(key, 0) + 1
    print()
    print(f"{len(pairs)} pair(s): " + ", ".join(f"{n} {k}" for k, n in sorted(tally.items())))
    if tally.get("wrong but sure"):
        print("Some suggestions were confidently wrong. Those are the ones to send back so the rules can be improved.")
        return 1 if args.strict else 0
    return 0


if __name__ == "__main__":
    raise SystemExit(main()) 