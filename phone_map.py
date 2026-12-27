#!/usr/bin/env python3
"""
F.R.I.D.A.Y. offline map of a phone number's REGION — phone_map.py

Shows where a number is *assigned* in the numbering plan: the country, and for landlines the town of the area code
(22 → Warszawa, 030 → Berlin). It is NOT where the phone is — that only the operator knows. Fully offline: country
outlines and towns come from Natural Earth (public domain) in resources/maps/, built by tools/build_map_data.py.
The map is drawn as SVG in pure Python and turned into PNG with Qt for the chat bubble.
"""
from __future__ import annotations

import html
import json
import math
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

DATA = Path(__file__).resolve().parent / "resources" / "maps"
CACHE = Path.home() / ".cache" / "friday-assistant" / "maps"
W, H = 560, 380
COL = {"sea": "#0b1424", "land": "#1c2c44", "border": "#2c4566", "hi": "#1f6f99", "hi_border": "#29ABE2",
       "pin": "#29ABE2", "text": "#E2E8F0", "muted": "#94A3B8", "bar": "#0f1b2e"}

_FOLD = str.maketrans("ąćęłńóśźżäöüßé", "acelnoszzaouse")


def _fold(s: str) -> str:
    return (s or "").strip().lower().translate(_FOLD)


@lru_cache(maxsize=1)
def countries() -> Dict[str, Any]:
    return json.loads((DATA / "countries.json").read_text(encoding="utf-8"))


@lru_cache(maxsize=1)
def _place_index() -> Dict[Tuple[str, str], List[Any]]:
    idx: Dict[Tuple[str, str], List[Any]] = {}
    for row in json.loads((DATA / "places.json").read_text(encoding="utf-8")):
        names = row[:4] + [n for n in row[4].split("|") if n]
        for n in names:
            key = (_fold(n), row[5])
            if n and (key not in idx or row[8] > idx[key][8]):        # the bigger town wins a shared name
                idx[key] = row
    return idx


def find_place(names: List[str], iso: str) -> Optional[Dict[str, Any]]:
    idx = _place_index()
    for n in names:
        for cand in (n, n.split(",")[0], n.split(" (")[0]):
            row = idx.get((_fold(cand), iso))
            if row:
                return {"name": row[1] or row[0], "lat": row[6], "lon": row[7]}
    return None


def locate(e164: str) -> Dict[str, Any]:
    """{iso, country, city?, lat?, lon?, kind} for a number, from libphonenumber + the offline map data."""
    import phonenumbers
    from phonenumbers import geocoder
    num = phonenumbers.parse(e164, None)
    iso = phonenumbers.region_code_for_number(num) or ""
    c = countries().get(iso, {})
    out = {"iso": iso, "country": c.get("n", iso), "city": "", "kind": "country"}
    if phonenumbers.number_type(num) in (0, 2):        # landline (or ambiguous): the area code has a town
        names = [geocoder.description_for_number(num, loc) for loc in ("pl", "en")]
        names = [n for n in names if n and _fold(n) not in (_fold(c.get("n", "")), _fold(c.get("en", "")))]
        place = find_place(names, iso) if names else None
        if place:
            out.update(city=place["name"], lat=place["lat"], lon=place["lon"], kind="city")
        elif names:
            out["area"] = names[0]
    return out


def _bbox(rings: List[List[List[float]]]) -> Tuple[float, float, float, float]:
    xs = [p[0] for r in rings for p in r]
    ys = [p[1] for r in rings for p in r]
    return min(xs), min(ys), max(xs), max(ys)


def _main_bbox(rings) -> Tuple[float, float, float, float]:
    """bbox of the biggest outline (mainland), so Alaska/overseas territories do not shrink the view."""
    best = max(rings, key=lambda r: (lambda b: (b[2] - b[0]) * (b[3] - b[1]))(_bbox([r])))
    return _bbox([best])


def render_svg(loc: Dict[str, Any], width: int = W, height: int = H) -> str:
    cs = countries()
    iso = loc.get("iso", "")
    target = cs.get(iso)
    if target:
        x0, y0, x1, y1 = _main_bbox(target["r"])
    else:
        x0, y0, x1, y1 = -170, -60, 180, 80
    if loc.get("kind") == "city":
        x0, x1 = min(x0, loc["lon"]), max(x1, loc["lon"])
        y0, y1 = min(y0, loc["lat"]), max(y1, loc["lat"])
    padx, pady = max((x1 - x0) * 0.35, 1.5), max((y1 - y0) * 0.35, 1.0)
    x0, x1, y0, y1 = x0 - padx, x1 + padx, max(y0 - pady, -85), min(y1 + pady, 85)
    k = math.cos(math.radians((y0 + y1) / 2))          # local equirectangular: correct proportions at that latitude
    bar = 46
    sw = (width - 20) / ((x1 - x0) * k)
    sh = (height - bar - 20) / (y1 - y0)
    s = min(sw, sh)
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2

    def pt(lon: float, lat: float) -> Tuple[float, float]:
        return width / 2 + (lon - cx) * k * s, (height - bar) / 2 - (lat - cy) * s

    def path(rings) -> str:
        parts = []
        for r in rings:
            rb = _bbox([r])
            if rb[2] < x0 - 5 or rb[0] > x1 + 5 or rb[3] < y0 - 5 or rb[1] > y1 + 5:
                continue
            pts = [pt(*p) for p in r]
            parts.append("M" + " L".join(f"{x:.1f},{y:.1f}" for x, y in pts) + " Z")
        return " ".join(parts)

    out = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}" '
           f'font-family="DejaVu Sans, sans-serif">',
           f'<rect width="{width}" height="{height}" rx="14" fill="{COL["sea"]}"/>']
    for code, c in cs.items():
        if code == iso:
            continue
        d = path(c["r"])
        if d:
            out.append(f'<path d="{d}" fill="{COL["land"]}" stroke="{COL["border"]}" stroke-width="0.8"/>')
    if target:
        out.append(f'<path d="{path(target["r"])}" fill="{COL["hi"]}" stroke="{COL["hi_border"]}" stroke-width="1.6"/>')
    if loc.get("kind") == "city":
        x, y = pt(loc["lon"], loc["lat"])
        out += [f'<circle cx="{x:.1f}" cy="{y:.1f}" r="26" fill="{COL["pin"]}" fill-opacity="0.18"/>',
                f'<circle cx="{x:.1f}" cy="{y:.1f}" r="7" fill="{COL["pin"]}" stroke="#ffffff" stroke-width="2"/>']
        tw = 9.2 * len(loc["city"]) + 16                   # label pill (Qt's SVG renderer has no paint-order)
        lx = x + 14 if x + 14 + tw < width - 8 else x - 14 - tw
        ly = min(max(y - 34, 40), height - bar - 30)
        out += [f'<rect x="{lx:.1f}" y="{ly:.1f}" width="{tw:.1f}" height="24" rx="7" fill="{COL["bar"]}" '
                f'fill-opacity="0.92" stroke="{COL["hi_border"]}" stroke-width="1"/>',
                f'<text x="{lx + 8:.1f}" y="{ly + 17:.1f}" fill="{COL["text"]}" font-size="15" font-weight="700">'
                f'{html.escape(loc["city"])}</text>']
    title = loc.get("country", iso)
    out.append(f'<text x="16" y="28" fill="{COL["text"]}" font-size="16" font-weight="700">{html.escape(title)}</text>')
    if loc.get("kind") == "city":
        note = f"Strefa numeracyjna: {loc['city']} — to przydział numeru, nie pozycja telefonu"
    else:
        note = "Numer komórkowy/niegeograficzny — pokazuję tylko kraj; pozycji telefonu nie da się ustalić"
    out += [f'<rect x="0" y="{height - bar}" width="{width}" height="{bar}" fill="{COL["bar"]}"/>',
            f'<text x="14" y="{height - bar + 20}" fill="{COL["text"]}" font-size="12">{html.escape(note)}</text>',
            f'<text x="14" y="{height - bar + 37}" fill="{COL["muted"]}" font-size="10">Mapa offline · Natural Earth '
            f'(domena publiczna) · F.R.I.D.A.Y.</text>', "</svg>"]
    return "\n".join(out)


def to_png(svg: str, path: Path) -> Optional[Path]:
    """SVG → PNG through Qt (needs a running Q(Gui)Application, i.e. the GUI); None when Qt is not available."""
    try:
        from PyQt6.QtCore import QByteArray
        from PyQt6.QtGui import QGuiApplication, QImage, QPainter
        from PyQt6.QtSvg import QSvgRenderer
    except ImportError:
        return None
    if QGuiApplication.instance() is None:
        return None
    r = QSvgRenderer(QByteArray(svg.encode("utf-8")))
    size = r.defaultSize()
    img = QImage(size.width() * 2, size.height() * 2, QImage.Format.Format_ARGB32)    # 2× for a sharp HiDPI bubble
    img.fill(0)
    p = QPainter(img)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    r.render(p)
    p.end()
    path.parent.mkdir(parents=True, exist_ok=True)
    return path if img.save(str(path), "PNG") else None


def map_for(e164: str) -> Dict[str, Any]:
    """{loc, svg_path, png_path?} — files in ~/.cache/friday-assistant/maps (a protected cache)."""
    loc = locate(e164)
    svg = render_svg(loc)
    CACHE.mkdir(parents=True, exist_ok=True)
    stem = "".join(ch for ch in e164 if ch.isdigit())
    svg_path = CACHE / f"{stem}.svg"
    svg_path.write_text(svg, encoding="utf-8")
    png = to_png(svg, CACHE / f"{stem}.png")
    return {"loc": loc, "svg_path": str(svg_path), "png_path": str(png) if png else ""}


if __name__ == "__main__":       # python phone_map.py +48221234567 → writes the SVG, prints where
    import sys
    print(map_for(sys.argv[1] if len(sys.argv) > 1 else "+48221234567"))
