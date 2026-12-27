#!/usr/bin/env python3
"""
F.R.I.D.A.Y. logo composer — logo_maker.py

Image models cannot spell (SDXL turns "Krzywińskidev" into "KODZUTA"), so a logo is made in two parts:
the generator draws only the SYMBOL (no letters), and here the name is typeset with a real font — always spelled
right, Polish letters included — next to / under the symbol, in a colour taken from the symbol. Pure PIL, no Qt
(it runs in F.R.I.D.A.Y.'s worker thread).
"""
from __future__ import annotations

import colorsys
import subprocess
from pathlib import Path
from typing import List, Optional, Tuple

from PIL import Image, ImageChops, ImageDraw, ImageFont

FONT_CHOICES = [("Poppins:bold", "Poppins:regular"), ("Source Sans 3:bold", "Source Sans 3:regular"),
                ("Open Sans:bold", "Open Sans:regular"), ("Poppins:semibold", "Poppins:light")]
FALLBACK = "/usr/share/fonts/truetype/DejaVuSans-Bold.ttf"


def _font_file(pattern: str) -> str:
    try:
        out = subprocess.run(["fc-match", "-f", "%{file}", pattern], capture_output=True, text=True, timeout=3).stdout
        if out and Path(out).exists():
            return out
    except (OSError, subprocess.SubprocessError):
        pass
    return FALLBACK


def _border(img: Image.Image) -> List[Tuple[int, int, int]]:
    w, h = img.size
    pts = [(x, y) for x in range(0, w, max(1, w // 32)) for y in (0, h - 1)] + \
          [(x, y) for y in range(0, h, max(1, h // 32)) for x in (0, w - 1)]
    return [img.getpixel(p) for p in pts]


def _lum(c: Tuple[int, int, int]) -> float:
    return (0.299 * c[0] + 0.587 * c[1] + 0.114 * c[2]) / 255


def cleanliness(img: Image.Image) -> float:
    """Higher = better logo candidate: a light, even border (isolated symbol) and not too busy (few edges)."""
    from PIL import ImageFilter, ImageStat
    rgb = img.convert("RGB")
    border = _border(rgb)
    light = sum(_lum(c) for c in border) / len(border)
    spread = sum(abs(_lum(c) - light) for c in border) / len(border)
    edges = ImageStat.Stat(rgb.convert("L").resize((256, 256)).filter(ImageFilter.FIND_EDGES)).mean[0] / 255
    return light * 2.0 - spread * 4.0 - edges * 3.0


def clean_symbol(img: Image.Image) -> Image.Image:
    """Light background → flood it to pure white from the edges; dark background → keep it as a rounded badge."""
    rgb = img.convert("RGB")
    border = _border(rgb)
    if sum(_lum(c) for c in border) / len(border) >= 0.62:
        out = rgb.copy()
        w, h = out.size
        for seed in [(0, 0), (w - 1, 0), (0, h - 1), (w - 1, h - 1), (w // 2, 0), (w // 2, h - 1), (0, h // 2), (w - 1, h // 2)]:
            if _lum(out.getpixel(seed)) > 0.55 and out.getpixel(seed) != (255, 255, 255):
                ImageDraw.floodfill(out, seed, (255, 255, 255), thresh=42)
        # soft grey halo / paper texture around the emblem: very light, almost colourless pixels become white
        def whiten(px):
            r, g, b = px
            hi, lo = max(px), min(px)
            return (255, 255, 255) if lo > 205 and hi - lo < 18 else px
        out.putdata([whiten(px) for px in out.getdata()])
        return out
    side = min(rgb.size)
    mask = Image.new("L", rgb.size, 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, rgb.width - 1, rgb.height - 1), radius=int(side * 0.18), fill=255)
    badge = Image.new("RGB", rgb.size, "white")
    badge.paste(rgb, (0, 0), mask)
    return badge


def trim(img: Image.Image, pad: int = 24) -> Image.Image:
    """Crop the symbol to its content: everything that differs from the (near-white) corner colour."""
    rgb = img.convert("RGB")
    bg = Image.new("RGB", rgb.size, rgb.getpixel((2, 2)))
    diff = ImageChops.difference(rgb, bg).convert("L").point(lambda v: 255 if v > 28 else 0)
    box = diff.getbbox()
    if not box:
        return rgb
    l, t, r, b = box
    return rgb.crop((max(0, l - pad), max(0, t - pad), min(rgb.width, r + pad), min(rgb.height, b + pad)))


def brand_colour(img: Image.Image) -> Tuple[int, int, int]:
    """The symbol's most saturated common colour, darkened enough for text on white."""
    small = img.convert("RGB").resize((64, 64))
    best, score = (11, 20, 36), 0.0
    counts = {}
    for px in small.getdata():
        q = tuple(c // 24 * 24 for c in px)
        counts[q] = counts.get(q, 0) + 1
    for (r, g, b), n in counts.items():
        h, l, s = colorsys.rgb_to_hls(r / 255, g / 255, b / 255)
        if 0.12 < l < 0.75 and s > 0.25 and n * s > score:
            best, score = (r, g, b), n * s
    h, l, s = colorsys.rgb_to_hls(*(c / 255 for c in best))
    r, g, b = colorsys.hls_to_rgb(h, min(l, 0.38), max(s, 0.35) if score else s)
    return int(r * 255), int(g * 255), int(b * 255)


def _fit_font(draw: ImageDraw.ImageDraw, text: str, path: str, max_w: int, start: int) -> ImageFont.FreeTypeFont:
    size = start
    while size > 18:
        f = ImageFont.truetype(path, size)
        if draw.textlength(text, font=f) <= max_w:
            return f
        size -= 4
    return ImageFont.truetype(path, size)


def compose(symbol: Image.Image, name: str, tagline: str = "", layout: str = "stacked",
            fonts: Tuple[str, str] = FONT_CHOICES[0]) -> Image.Image:
    """stacked: symbol above the name (1200×1200) · horizontal: symbol left, name right (1800×800). White background."""
    sym = trim(symbol)
    colour = brand_colour(sym)
    bold, regular = _font_file(fonts[0]), _font_file(fonts[1])
    W, H = (1200, 1200) if layout == "stacked" else (1800, 800)
    canvas = Image.new("RGB", (W, H), "white")
    draw = ImageDraw.Draw(canvas)
    if layout == "stacked":
        side = 620
        s = sym.copy()
        s.thumbnail((side, side), Image.Resampling.LANCZOS)
        canvas.paste(s, ((W - s.width) // 2, 90 + (side - s.height) // 2))
        f = _fit_font(draw, name, bold, W - 160, 150)
        y = 90 + side + 60
        draw.text((W / 2, y), name, font=f, fill=colour, anchor="ma")
        if tagline:
            ft = _fit_font(draw, tagline, regular, W - 200, 54)
            draw.text((W / 2, y + f.size + 40), tagline, font=ft, fill=(100, 116, 139), anchor="ma")
    else:
        side = 560
        s = sym.copy()
        s.thumbnail((side, side), Image.Resampling.LANCZOS)
        x0 = 110
        canvas.paste(s, (x0, (H - s.height) // 2))
        tx = x0 + side + 80
        f = _fit_font(draw, name, bold, W - tx - 90, 170)
        block = f.size + (60 + 20 if tagline else 0)
        y = (H - block) // 2
        draw.text((tx, y), name, font=f, fill=colour, anchor="la")
        if tagline:
            ft = _fit_font(draw, tagline, regular, W - tx - 90, 52)
            draw.text((tx + 4, y + f.size + 26), tagline, font=ft, fill=(100, 116, 139), anchor="la")
    return canvas


def contact_sheet(images: List[Image.Image], labels: Optional[List[str]] = None, cell: int = 520) -> Image.Image:
    """2×2 overview to pick from, numbered."""
    cols = 2
    rows = (len(images) + 1) // 2
    sheet = Image.new("RGB", (cols * cell + 30, rows * cell + 30), (226, 232, 240))
    draw = ImageDraw.Draw(sheet)
    font = ImageFont.truetype(_font_file("Poppins:bold"), 34)
    for i, im in enumerate(images):
        t = im.copy()
        t.thumbnail((cell - 20, cell - 20), Image.Resampling.LANCZOS)
        x = 15 + (i % cols) * cell + (cell - t.width) // 2
        y = 15 + (i // cols) * cell + (cell - t.height) // 2
        sheet.paste(t, (x, y))
        draw.text((15 + (i % cols) * cell + 14, 15 + (i // cols) * cell + 8), (labels or [])[i] if labels else str(i + 1),
                  font=font, fill=(41, 171, 226))
    return sheet
