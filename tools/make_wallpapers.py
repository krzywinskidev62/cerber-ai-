#!/usr/bin/env python3
"""
Renders F.R.I.D.A.Y.'s built-in wallpapers into resources/wallpapers/ (1920×1080 JPG) — procedurally with QPainter,
deterministic (fixed seeds), nothing downloaded, our own artwork.

    QT_QPA_PLATFORM=offscreen python tools/make_wallpapers.py
"""
import math
import random
import sys
from pathlib import Path

from PyQt6.QtCore import QPointF, QRectF, Qt
from PyQt6.QtGui import (QBrush, QColor, QGuiApplication, QImage, QLinearGradient, QPainter, QPainterPath, QPen,
                         QRadialGradient)

OUT = Path(__file__).resolve().parent.parent / "resources" / "wallpapers"
W, H = 1920, 1080
ACCENT = QColor("#29ABE2")


def canvas():
    img = QImage(W, H, QImage.Format.Format_RGB32)
    p = QPainter(img)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    return img, p


def glow(p, x, y, r, color, alpha):
    g = QRadialGradient(QPointF(x, y), r)
    c = QColor(color)
    c.setAlpha(alpha)
    g.setColorAt(0.0, c)
    c2 = QColor(color)
    c2.setAlpha(0)
    g.setColorAt(1.0, c2)
    p.fillRect(QRectF(0, 0, W, H), QBrush(g))


def granat():
    img, p = canvas()
    bg = QLinearGradient(0, 0, W, H)
    bg.setColorAt(0, QColor("#06101f"))
    bg.setColorAt(1, QColor("#0d2140"))
    p.fillRect(0, 0, W, H, bg)
    glow(p, W * 0.72, H * 0.38, 900, ACCENT, 70)
    glow(p, W * 0.15, H * 0.9, 700, QColor("#1d4ed8"), 55)
    return img, p


def zorza():
    img, p = canvas()
    bg = QLinearGradient(0, 0, 0, H)
    bg.setColorAt(0, QColor("#01040d"))
    bg.setColorAt(0.7, QColor("#06142a"))
    bg.setColorAt(1, QColor("#0a1f33"))
    p.fillRect(0, 0, W, H, bg)
    rnd = random.Random(7)
    p.setPen(Qt.PenStyle.NoPen)
    for _ in range(320):                                   # stars first, the aurora glows over them
        p.setBrush(QColor(255, 255, 255, rnd.randint(30, 170)))
        r = rnd.random() * 1.5
        p.drawEllipse(QPointF(rnd.random() * W, rnd.random() * H * 0.8), r, r)
    # curtains: thin vertical rays standing on a slowly waving base line, bright at the foot, fading upwards
    for base_y, amp, ph, top_col, foot_col, height in (
            (H * 0.62, 70, 0.4, QColor("#34d399"), QColor("#a7f3d0"), 360),
            (H * 0.50, 95, 2.1, QColor("#22d3ee"), QColor("#bae6fd"), 300),
            (H * 0.42, 60, 4.0, QColor("#8b5cf6"), QColor("#c4b5fd"), 240)):
        for x in range(0, W, 3):
            y = base_y + amp * math.sin(x / W * 6.28 * 1.3 + ph) + 18 * math.sin(x / 53 + ph)
            h = height * (0.55 + 0.45 * (0.5 + 0.5 * math.sin(x / 41 + ph * 3))) * (0.7 + 0.3 * rnd.random())
            g = QLinearGradient(0, y, 0, y - h)
            c0 = QColor(foot_col)
            c0.setAlpha(70)
            c1 = QColor(top_col)
            c1.setAlpha(34)
            c2 = QColor(top_col)
            c2.setAlpha(0)
            g.setColorAt(0.0, c0)
            g.setColorAt(0.25, c1)
            g.setColorAt(1.0, c2)
            p.fillRect(QRectF(x, y - h, 3, h), QBrush(g))
    glow(p, W * 0.5, H * 0.55, 900, QColor("#10b981"), 28)
    hills = QPainterPath()                                 # dark forest horizon
    hills.moveTo(0, H)
    for x in range(0, W + 20, 20):
        hills.lineTo(x, H * 0.9 - 30 * math.sin(x / 260) - rnd.uniform(0, 26))
    hills.lineTo(W, H)
    p.fillPath(hills, QColor("#020812"))
    return img, p


def grafit():
    img, p = canvas()
    bg = QLinearGradient(0, 0, W, H)
    bg.setColorAt(0, QColor("#111318"))
    bg.setColorAt(0.5, QColor("#1b1f27"))
    bg.setColorAt(1, QColor("#0c0e12"))
    p.fillRect(0, 0, W, H, bg)
    for i in range(14):                                    # soft diagonal light blades
        g = QLinearGradient(0, 0, W, 0)
        c = QColor(255, 255, 255, 0)
        g.setColorAt(0, c)
        g.setColorAt(0.5, QColor(255, 255, 255, 10 + i))
        g.setColorAt(1, c)
        path = QPainterPath()
        x = -400 + i * 170
        path.moveTo(x, H)
        path.lineTo(x + 600, 0)
        path.lineTo(x + 660, 0)
        path.lineTo(x + 60, H)
        p.fillPath(path, QBrush(g))
    glow(p, W * 0.8, H * 0.2, 600, ACCENT, 35)
    return img, p


def konstelacja():
    img, p = canvas()
    bg = QRadialGradient(QPointF(W * 0.5, H * 0.45), W * 0.8)
    bg.setColorAt(0, QColor("#0f2747"))
    bg.setColorAt(1, QColor("#040b17"))
    p.fillRect(0, 0, W, H, QBrush(bg))
    rnd = random.Random(42)
    pts = [QPointF(rnd.random() * W, rnd.random() * H) for _ in range(150)]
    for i, a in enumerate(pts):                            # network: link close neighbours
        for b in pts[i + 1:]:
            d = math.hypot(a.x() - b.x(), a.y() - b.y())
            if d < 190:
                c = QColor(ACCENT)
                c.setAlpha(int(70 * (1 - d / 190)))
                p.setPen(QPen(c, 1.2))
                p.drawLine(a, b)
    p.setPen(Qt.PenStyle.NoPen)
    for a in pts:
        r = 1.5 + rnd.random() * 2.8
        glow_c = QColor(ACCENT)
        glow_c.setAlpha(60)
        p.setBrush(glow_c)
        p.drawEllipse(a, r * 3, r * 3)
        p.setBrush(QColor(220, 240, 255, 230))
        p.drawEllipse(a, r, r)
    return img, p


def zmierzch():
    img, p = canvas()
    sky = QLinearGradient(0, 0, 0, H)
    sky.setColorAt(0.0, QColor("#0b1026"))
    sky.setColorAt(0.45, QColor("#3b1e54"))
    sky.setColorAt(0.75, QColor("#b4456b"))
    sky.setColorAt(1.0, QColor("#f59e6b"))
    p.fillRect(0, 0, W, H, sky)
    glow(p, W * 0.62, H * 0.78, 520, QColor("#fde68a"), 120)
    rnd = random.Random(3)
    for layer, col in enumerate(("#2a1a3d", "#1c1230", "#0e0a1c")):   # three mountain ranges
        path = QPainterPath()
        base = H * (0.70 + 0.09 * layer)
        path.moveTo(0, H)
        x, y = 0.0, base
        path.lineTo(0, y)
        while x < W:
            x += rnd.uniform(60, 160)
            y = base - rnd.uniform(0, 160 - 40 * layer)
            path.lineTo(x, y)
        path.lineTo(W, H)
        p.fillPath(path, QColor(col))
    return img, p


def siatka():
    img, p = canvas()
    bg = QLinearGradient(0, 0, 0, H)
    bg.setColorAt(0, QColor("#030712"))
    bg.setColorAt(1, QColor("#0a1a33"))
    p.fillRect(0, 0, W, H, bg)
    horizon = H * 0.55
    c = QColor(ACCENT)
    for i in range(1, 19):                                  # perspective floor grid
        y = horizon + (H - horizon) * (i / 18) ** 2.0
        c.setAlpha(int(30 + 110 * i / 18))
        p.setPen(QPen(c, 1.3))
        p.drawLine(QPointF(0, y), QPointF(W, y))
    for i in range(-30, 31):
        c.setAlpha(80)
        p.setPen(QPen(c, 1.2))
        p.drawLine(QPointF(W / 2 + i * 12, horizon), QPointF(W / 2 + i * 150, H))
    glow(p, W / 2, horizon, 700, ACCENT, 90)
    return img, p


if __name__ == "__main__":
    app = QGuiApplication(sys.argv)
    OUT.mkdir(parents=True, exist_ok=True)
    for fn in (granat, zorza, grafit, konstelacja, zmierzch, siatka):
        img, p = fn()
        p.end()
        path = OUT / f"{fn.__name__}.jpg"
        img.save(str(path), "JPG", 88)
        print(path.name, path.stat().st_size // 1024, "KB")
