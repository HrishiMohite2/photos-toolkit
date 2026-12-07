"""Fake phone screenshots for testing the cropper. Nothing here is copied from a real app or person.

A screenshot is built from the top down like a real one: status bar, app header, THE PICTURE, a row of
buttons, a few lines of text, navigation bars. `make_screenshot` returns the image and the exact rows
where the picture is, so tests can check the answer.
"""
from __future__ import annotations

import numpy as np
from PIL import Image, ImageDraw

DARK = (12, 15, 20)
LIGHT = (243, 240, 235)


def _text_lines(draw: ImageDraw.ImageDraw, x: int, y: int, widths: list[int], colour, height: int = 10, gap: int = 14) -> None:
    for i, w in enumerate(widths):
        draw.rectangle([x, y + i * (height + gap), x + w, y + i * (height + gap) + height], fill=colour)


def _photo(width: int, height: int, seed: int) -> Image.Image:
    """A colourful, noisy picture, like a photo (never flat)."""
    rng = np.random.default_rng(seed)
    coarse = rng.integers(40, 220, size=(max(2, height // 60), max(2, width // 60), 3), dtype=np.uint8)
    base = Image.fromarray(coarse).resize((width, height), Image.Resampling.BICUBIC)
    arr = np.asarray(base, dtype=np.float32) + rng.normal(0, 7, size=(height, width, 3))
    return Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8))


def make_screenshot(kind: str = "quote", size: tuple[int, int] = (720, 1600), dark: bool = True,
                    picture_height: int = 900, seed: int = 1) -> tuple[Image.Image, tuple[int, int]]:
    """Return (image, (picture_top, picture_bottom)). `bottom` is exclusive.

    kind: "quote"  a flat white card with text
          "photo"  a noisy colourful photo
          "story"  a photo on a smooth gradient, whose sky is almost the colour of the background
          "same"   a card that is exactly the colour of the app (nothing can be found)
          "none"   no picture at all: only app bars and text
    """
    width, height = size
    bg = DARK if dark else LIGHT
    ink = (200, 200, 205) if dark else (40, 40, 45)
    img = Image.new("RGB", size, bg)
    d = ImageDraw.Draw(img)
    top = 207 * height // 1600
    bottom = top + picture_height * height // 1600
    nav_top = height - 185 * height // 1600

    d.rectangle([20, 14, 140, 30], fill=ink)                                  # clock
    d.rectangle([width - 200, 14, width - 30, 30], fill=ink)                  # battery and signal
    d.ellipse([24, top - 120, 84, top - 60], outline=(200, 80, 160), width=4)  # avatar ring in the header
    d.rectangle([110, top - 100, 300, top - 84], fill=ink)                     # user name
    d.rectangle([width - 40, top - 100, width - 28, top - 70], fill=ink)       # three dots
    for x in (36, 120, 205):                                                  # like, comment, share
        d.rectangle([x, bottom + 30, x + 40, bottom + 66], outline=ink, width=4)
    _text_lines(d, 28, bottom + 100, [260, 420, 180], ink)                     # likes and caption
    for i in range(5):                                                         # navigation icons
        x = 50 + i * 140
        d.rectangle([x, nav_top + 40, x + 44, nav_top + 84], outline=ink, width=4)
    d.ellipse([width // 2 - 20, nav_top + 130, width // 2 + 20, nav_top + 170], outline=ink, width=3)

    pic_h = bottom - top
    if kind == "quote":
        card = Image.new("RGB", (width, pic_h), (247, 247, 247) if dark else (252, 252, 252))
        _text_lines(ImageDraw.Draw(card), 120, pic_h // 4, [420, 380, 440, 300, 360, 400], (20, 20, 20), height=44, gap=28)
        img.paste(card, (0, top))
    elif kind == "photo":
        img.paste(_photo(width, pic_h, seed), (0, top))
    elif kind == "story":
        grad = np.linspace((13, 23, 41), (19, 13, 23), height).astype(np.uint8)[:, None, :].repeat(width, axis=1)
        img = Image.fromarray(grad)
        d = ImageDraw.Draw(img)
        d.rectangle([20, 14, 140, 30], fill=ink)
        d.ellipse([24, 100, 84, 160], outline=(220, 180, 60), width=4)
        d.rectangle([110, 120, 300, 136], fill=ink)
        d.rectangle([0, nav_top, width, height], fill=DARK)
        top, bottom = 375 * height // 1600, 1050 * height // 1600
        pic = _photo(width, bottom - top, seed)
        sky = int(0.35 * (bottom - top))
        quiet = np.random.default_rng(seed).normal(0, 0.6, size=(sky, width, 3))
        pic.paste(Image.fromarray(np.clip(np.array((13, 32, 55)) + quiet, 0, 255).astype(np.uint8)), (0, 0))
        img.paste(pic, (0, top))
    elif kind == "same":
        pass                                                                   # the "picture" stays the app colour
    elif kind == "none":
        top = bottom = 0
    else:
        raise ValueError(kind)
    return img, (top, bottom)


def add_side_bars(img: Image.Image, rows: tuple[int, int], bar: int, colour=DARK) -> Image.Image:
    """Put bars of the app colour at the left and right of the picture rows (a narrow picture on a wide screen)."""
    out = img.copy()
    d = ImageDraw.Draw(out)
    d.rectangle([0, rows[0], bar - 1, rows[1] - 1], fill=colour)
    d.rectangle([img.width - bar, rows[0], img.width - 1, rows[1] - 1], fill=colour)
    return out


def invert(img: Image.Image) -> Image.Image:
    """Turn a dark-mode screenshot into a light-mode one."""
    return Image.fromarray(255 - np.asarray(img.convert("RGB")))


def stack_two_pictures(first: int = 640, second: int = 560) -> tuple[Image.Image, list[tuple[int, int]]]:
    """A tall screenshot with two pictures of nearly the same height (two posts on the screen)."""
    img = Image.new("RGB", (720, 1600), DARK)
    gap = 140                                                                  # the header of the second post
    spans = [(150, 150 + first), (150 + first + gap, 150 + first + gap + second)]
    for n, (a, b) in enumerate(spans):
        img.paste(_photo(720, b - a, seed=10 + n), (0, a))
    return img, spans