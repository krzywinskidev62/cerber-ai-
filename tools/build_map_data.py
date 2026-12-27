#!/usr/bin/env python3
"""
Builds F.R.I.D.A.Y.'s offline map data (resources/maps/) from Natural Earth (public domain, naturalearthdata.com).

    python tools/build_map_data.py ne_50m_admin_0_countries.geojson ne_10m_populated_places.geojson

Sources: github.com/nvkelso/natural-earth-vector/tree/master/geojson — downloaded once by hand; F.R.I.D.A.Y. itself
never downloads anything. Output: compact JSON with simplified country outlines (Douglas–Peucker, 0.02°) and
the populated places with their Polish / English / local names.
"""
import json
import sys
from pathlib import Path

OUT = Path(__file__).resolve().parent.parent / "resources" / "maps"
TOL = 0.02


def _dp(points, tol):
    """Douglas–Peucker on [lon, lat] points (iterative)."""
    if len(points) < 4:
        return points
    keep = [False] * len(points)
    keep[0] = keep[-1] = True
    stack = [(0, len(points) - 1)]
    while stack:
        a, b = stack.pop()
        (x1, y1), (x2, y2) = points[a], points[b]
        dx, dy = x2 - x1, y2 - y1
        norm = (dx * dx + dy * dy) ** 0.5 or 1e-12
        best, idx = 0.0, -1
        for i in range(a + 1, b):
            x, y = points[i]
            d = abs(dy * x - dx * y + x2 * y1 - y2 * x1) / norm
            if d > best:
                best, idx = d, i
        if best > tol and idx > 0:
            keep[idx] = True
            stack += [(a, idx), (idx, b)]
    return [p for p, k in zip(points, keep) if k]


def _ring(ring):
    pts = [[round(x, 2), round(y, 2)] for x, y in ring]
    if len(pts) >= 4:          # a closed ring starts where it ends: split at the farthest point, simplify both halves
        x0, y0 = pts[0]
        k = max(range(len(pts)), key=lambda i: (pts[i][0] - x0) ** 2 + (pts[i][1] - y0) ** 2)
        pts = _dp(pts[:k + 1], TOL)[:-1] + _dp(pts[k:], TOL) if 0 < k < len(pts) - 1 else _dp(pts, TOL)
    out = []
    for p in pts:
        if not out or out[-1] != p:
            out.append(p)
    return out if len(out) >= 4 else None


def countries(src):
    data = json.load(open(src, encoding="utf-8"))
    out = {}
    for f in data["features"]:
        p = f["properties"]
        iso = p.get("ISO_A2_EH") if p.get("ISO_A2") in (None, "-99") else p.get("ISO_A2")
        if not iso or iso == "-99":
            continue
        g = f["geometry"]
        polys = g["coordinates"] if g["type"] == "MultiPolygon" else [g["coordinates"]]
        rings = [r for poly in polys for r in (_ring(poly[0]),) if r]      # outer rings only — enough for a locator map
        if rings:
            out[iso] = {"n": p.get("NAME_PL") or p.get("NAME"), "en": p.get("NAME"), "r": rings}
    return out


# Polish area-code towns that are below Natural Earth's size threshold (approximate centres, enough for a locator map)
EXTRA_PLACES = {
    "Krosno": (49.69, 21.77), "Tarnów": (50.01, 20.99), "Tarnobrzeg": (50.57, 21.68), "Przemyśl": (49.78, 22.77),
    "Nowy Sącz": (49.62, 20.69), "Ciechanów": (52.88, 20.62), "Płock": (52.55, 19.71), "Siedlce": (52.17, 22.29),
    "Ostrołęka": (53.08, 21.57), "Bielsko-Biała": (49.82, 19.04), "Częstochowa": (50.81, 19.12), "Sieradz": (51.60, 18.73),
    "Piotrków Trybunalski": (51.41, 19.70), "Skierniewice": (51.96, 20.15), "Radom": (51.40, 21.15),
    "Włocławek": (52.65, 19.07), "Toruń": (53.01, 18.60), "Słupsk": (54.46, 17.03), "Kalisz": (51.76, 18.09),
    "Konin": (52.22, 18.25), "Leszno": (51.84, 16.57), "Piła": (53.15, 16.74), "Wałbrzych": (50.77, 16.28),
    "Jelenia Góra": (50.90, 15.73), "Legnica": (51.21, 16.16), "Chełm": (51.14, 23.47), "Biała Podlaska": (52.03, 23.12),
    "Zamość": (50.72, 23.25), "Łomża": (53.18, 22.06), "Suwałki": (54.10, 22.93), "Gorzów Wielkopolski": (52.73, 15.24),
}


def places(src):
    data = json.load(open(src, encoding="utf-8"))
    rows = []
    for f in data["features"]:
        p = f["properties"]
        rows.append([p.get("NAME") or "", p.get("NAME_PL") or "", p.get("NAME_EN") or "", p.get("NAMEASCII") or "",
                     p.get("NAMEALT") or "", p.get("ISO_A2") or "", round(p["LATITUDE"], 3), round(p["LONGITUDE"], 3),
                     int(p.get("POP_MAX") or 0)])
    known = {(r[1] or r[0], r[5]) for r in rows}
    for name, (lat, lon) in EXTRA_PLACES.items():
        if (name, "PL") not in known:
            rows.append([name, name, name, name, "", "PL", lat, lon, 0])
    return rows


if __name__ == "__main__":
    OUT.mkdir(parents=True, exist_ok=True)
    c = countries(sys.argv[1])
    (OUT / "countries.json").write_text(json.dumps(c, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    pl = places(sys.argv[2])
    (OUT / "places.json").write_text(json.dumps(pl, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    (OUT / "LICENSE.txt").write_text("Map data: Natural Earth (naturalearthdata.com) — public domain.\n"
                                      "Built with tools/build_map_data.py.\n", encoding="utf-8")
    print(f"countries: {len(c)}, places: {len(pl)}")
