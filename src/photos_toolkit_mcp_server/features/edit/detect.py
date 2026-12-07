"""Find the picture inside a phone screenshot. Pure Pillow + numpy: nothing to download.

How it works, in plain words
----------------------------
A screenshot of an app is a stack of horizontal strips: a status bar, a header with a name, THE PICTURE,
a row of buttons, some text, a navigation bar. The app's own strips share one flat background colour,
and the picture does not. So:

1. Look at the typical colour of every row (the median, so small icons and text do not matter).
2. Cut the screenshot into bands wherever that colour steps.
3. Label each band:
     chrome  - flat, and the same colour as the app background (taken from the four corners)
     maybe   - very smooth and close to that colour (a story's gradient, a dark sky, a black card)
     content - anything else (a photo, a white quote card, a page of a book)
4. The picture is the tallest run of content bands. A smooth band next to it might belong to it, so
   it is offered as an alternative and the answer is marked "check" instead of "sure".
5. Do the same for columns, to trim bars at the left and right.

Nothing here writes a file or touches the database; it only looks at one image at a time.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from PIL import Image

from .models import CropCandidate

ANALYSIS_WIDTH = 720      # big screenshots are shrunk to about this width first (speed, and the numbers below were tuned here)
WINDOW = 3                # compare this many rows before with this many after, so soft edges are found too
STEP = 12                 # colour step (R+G+B) that starts a new band
NEAR_BACKGROUND = 20      # a flat band this close to the background colour is app chrome
SMOOTH_NEAR = 60          # a very smooth band this close is "maybe"
FLAT_PIXEL = 6            # neighbouring pixels this alike count as flat
MIN_PICTURE_SHARE = 0.12  # the picture must be at least this share of the height
MIN_SIDE_BAR = 4          # a side bar must be at least this many pixels wide to be trimmed
MIN_IMAGE_SIDE = 32       # smaller images are not analysed
COMPETING_SHARE = 0.7     # a second picture-like run this tall (compared with the first) makes the answer "check"
ALTERNATIVE_SHARE = 0.5   # ... and one this tall is offered as an alternative
THIN_GAP = 0.04           # a thin strip between two picture bands (a line of heavy text) is part of the picture


@dataclass
class _Band:
    start: int
    end: int          # exclusive
    kind: str         # "chrome", "maybe" or "content"


def _background(a: np.ndarray) -> np.ndarray:
    """The app's background colour: the typical colour of the four corners."""
    h, w = a.shape[:2]
    k = max(2, min(8, h // 10, w // 10))
    patches = [a[2:2 + k, 2:2 + k], a[h - 2 - k:h - 2, 2:2 + k], a[2:2 + k, w - 2 - k:w - 2], a[h - 2 - k:h - 2, w - 2 - k:w - 2]]
    return np.median(np.concatenate([p.reshape(-1, 3) for p in patches]), axis=0)


def _steps(profile: np.ndarray) -> np.ndarray:
    """How much the typical colour changes at each row: the 3 rows after minus the 3 rows before."""
    n = len(profile)
    padded = np.pad(profile, ((WINDOW, WINDOW), (0, 0)), mode="edge")
    before = sum(padded[i:i + n] for i in range(WINDOW)) / WINDOW
    after = sum(padded[WINDOW + i:WINDOW + i + n] for i in range(WINDOW)) / WINDOW
    step = np.abs(after - before).sum(axis=1)
    step[0] = 0.0
    return step


def _bands(a: np.ndarray, background: np.ndarray) -> list[_Band]:
    """Cut `a` (rows x columns x RGB) into bands along its first axis and label them."""
    n = a.shape[0]
    profile = np.median(a, axis=1)
    step = _steps(profile)
    clusters: list[list[int]] = []
    for i in np.flatnonzero(step >= STEP):
        if clusters and i - clusters[-1][-1] <= 2:
            clusters[-1].append(int(i))
        else:
            clusters.append([int(i)])
    cuts = [0] + [c[int(np.argmax(step[c]))] for c in clusters] + [n]
    flat = (np.abs(np.diff(a, axis=1)).sum(axis=2) <= FLAT_PIXEL).mean(axis=1)
    bands = []
    for start, end in zip(cuts, cuts[1:]):
        if end <= start:
            continue
        typical = np.median(profile[start:end], axis=0)
        distance = float(np.abs(typical - background).sum())
        flatness = float(flat[start:end].mean())
        if distance <= NEAR_BACKGROUND and flatness >= 0.80:
            kind = "chrome"
        elif flatness >= 0.90 and distance <= SMOOTH_NEAR:
            kind = "maybe"
        else:
            kind = "content"
        bands.append(_Band(start, end, kind))
    return bands


def _absorb_thin_gaps(bands: list[_Band], total: int) -> None:
    """A line of heavy dark text can look just like the app background. If a thin strip sits between two
    picture bands it is text inside the picture, not an app bar, so it joins the picture."""
    for i in range(1, len(bands) - 1):
        band = bands[i]
        if band.kind != "content" and bands[i - 1].kind == "content" and bands[i + 1].kind == "content" \
                and (band.end - band.start) <= THIN_GAP * total:
            band.kind = "content"


def _runs(bands: list[_Band]) -> list[tuple[int, int]]:
    """Runs of content bands as (first, last) band numbers. Smooth bands between two content bands are part of it."""
    kinds = [b.kind for b in bands]
    n, i, runs = len(kinds), 0, []
    while i < n:
        if kinds[i] != "content":
            i += 1
            continue
        j = i
        while True:
            k = j + 1
            while k < n and kinds[k] == "maybe":
                k += 1
            if k < n and kinds[k] == "content":
                j = k
            else:
                break
        runs.append((i, j))
        i = j + 1
    return runs


def _refine(profile_full: np.ndarray, position: int, factor: int) -> int:
    """Move an edge found on the shrunk image to the exact row/column of the full-size one."""
    if factor == 1:
        return position
    centre = position * factor
    lo, hi = max(1, centre - factor), min(len(profile_full) - 1, centre + factor)
    if hi <= lo:
        return min(centre, len(profile_full))
    step = _steps(profile_full)[lo:hi + 1]
    return lo + int(np.argmax(step))


def find_crop_candidates(image: Image.Image, *, inset: int = 1, limit: int = 3) -> list[CropCandidate]:
    """Suggest where to crop a phone screenshot so only the picture is left.

    Returns the best guess first, then up to `limit - 1` alternatives. An empty list means no picture was
    found. For an ordinary photo the answer is the whole image (nothing would be removed).
    `inset` trims that many pixels inside every edge that was found, to hide the soft line on the border.
    """
    rgb = image.convert("RGB")
    full_w, full_h = rgb.size
    if min(full_w, full_h) < MIN_IMAGE_SIDE:
        return []
    factor = max(1, round(full_w / ANALYSIS_WIDTH))
    small = rgb.reduce(factor) if factor > 1 else rgb
    a = np.asarray(small, dtype=np.float32)
    height = a.shape[0]
    background = _background(a)
    bands = _bands(a, background)
    _absorb_thin_gaps(bands, height)
    runs = [r for r in _runs(bands) if bands[r[1]].end - bands[r[0]].start >= MIN_PICTURE_SHARE * height]
    if not runs:                                           # nothing certain: the biggest smooth area, to be checked
        runs = [(k, k) for k, b in enumerate(bands) if b.kind == "maybe" and b.end - b.start >= MIN_PICTURE_SHARE * height]
    if not runs:
        return []
    runs.sort(key=lambda r: bands[r[0]].start - bands[r[1]].end)       # tallest first

    full = np.asarray(rgb, dtype=np.float32)
    row_profile = np.median(full, axis=1)

    def run_rows(lo: int, hi: int) -> tuple[int, int]:
        top = 0 if bands[lo].start == 0 else _refine(row_profile, bands[lo].start, factor)
        bottom = full_h if bands[hi].end >= height else _refine(row_profile, bands[hi].end, factor)
        return top, bottom

    def build(top: int, bottom: int, confidence: str, reason: str) -> CropCandidate | None:
        top2 = top + inset if top > 0 else top
        bottom2 = bottom - inset if bottom < full_h else bottom
        if bottom2 - top2 < MIN_IMAGE_SIDE:
            return None
        left, right = _trim_sides(full, top2, bottom2, factor, inset, background)
        return CropCandidate(left=left, top=top2, right=right, bottom=bottom2, confidence=confidence, reason=reason)

    def uncertain(k: int) -> bool:
        return 0 <= k < len(bands) and bands[k].kind == "maybe"

    first, last = runs[0]
    competing = len(runs) > 1 and (bands[runs[1][1]].end - bands[runs[1][0]].start) >= COMPETING_SHARE * (bands[last].end - bands[first].start)
    sure = not (uncertain(first - 1) or uncertain(last + 1) or competing)
    if sure:
        reason = "The picture has clear edges."
    elif competing:
        reason = "Another part of the screenshot looks like a picture of about the same size."
    else:
        reason = "A smooth dark or flat area touches the picture and might be part of it."
    out: list[CropCandidate] = []
    top, bottom = run_rows(first, last)
    best = build(top, bottom, "sure" if sure else "check", reason)
    if best:
        out.append(best)

    seen = {(top, bottom)}
    options = []
    if uncertain(first - 1):
        options.append((first - 1, last))
    if uncertain(last + 1):
        options.append((first, last + 1))
    if len(options) == 2:
        options.append((first - 1, last + 1))
    for lo, hi in options:
        rows = run_rows(lo, hi)
        if rows not in seen and len(out) < limit:
            seen.add(rows)
            extra = build(*rows, "check", "This includes the smooth area next to the picture.")
            if extra:
                out.append(extra)
    for run in runs[1:]:
        height_run = bands[run[1]].end - bands[run[0]].start
        if height_run >= ALTERNATIVE_SHARE * (bands[last].end - bands[first].start) and len(out) < limit:
            rows = run_rows(*run)
            if rows not in seen:
                seen.add(rows)
                extra = build(*rows, "check", "Another part of the screenshot that looks like a picture.")
                if extra:
                    out.append(extra)
    return out[:limit]


def _trim_sides(full: np.ndarray, top: int, bottom: int, factor: int, inset: int, background: np.ndarray) -> tuple[int, int]:
    """Trim bars of app background at the left and right of the picture rows. Returns (left, right)."""
    width = full.shape[1]
    strip = full[top:bottom]
    small = strip[:, ::factor] if factor > 1 else strip
    columns = small.transpose(1, 0, 2)                                    # columns become the first axis
    if columns.shape[0] < 3 * MIN_SIDE_BAR:
        return 0, width
    bands = _bands(columns, background)
    left, right = 0, width
    if bands and bands[0].kind == "chrome" and bands[0].end * factor >= MIN_SIDE_BAR and len(bands) > 1:
        left = bands[0].end * factor + inset
    if len(bands) > 1 and bands[-1].kind == "chrome" and (columns.shape[0] - bands[-1].start) * factor >= MIN_SIDE_BAR:
        right = bands[-1].start * factor - inset
    if right - left < width * 0.5:                                        # never throw away more than half the width
        return 0, width
    return left, right