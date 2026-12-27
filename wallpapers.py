#!/usr/bin/env python3
"""
F.R.I.D.A.Y. wallpapers — wallpapers.py

The gallery behind Settings → 🖼️ Tapeta: the built-in backgrounds (the krzywińskidev.pl logo + the ones in
resources/wallpapers/), the user's imported images (~/.local/share/friday/tapety/), the system's openSUSE/GNOME
wallpapers and pictures from the user's Pictures folder. A picked file from elsewhere is COPIED into the user's
folder first, so the background survives when the original is moved or deleted. No Qt in here.
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any, Dict, List, Optional

ROOT = Path(__file__).resolve().parent
LOGO = ROOT / "resources" / "krzywinskidev-logo.jpg"
BUILTIN_DIR = ROOT / "resources" / "wallpapers"
EXTS = (".jpg", ".jpeg", ".png", ".webp", ".bmp")
MAX_BYTES = 40 * 1024 * 1024
SYSTEM_DIRS = (Path("/usr/share/wallpapers"), Path("/usr/share/backgrounds"))
BUILTIN_NAMES = {"granat": "Granat", "zorza": "Zorza polarna", "grafit": "Grafit", "konstelacja": "Konstelacja",
                 "zmierzch": "Zmierzch", "siatka": "Siatka"}


def user_dir() -> Path:
    base = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share"))
    return Path(os.environ.get("FRIDAY_WALLPAPER_DIR") or base / "friday" / "tapety")


def pictures_dir() -> Optional[Path]:
    try:
        out = subprocess.run(["xdg-user-dir", "PICTURES"], capture_output=True, text=True, timeout=3).stdout.strip()
        p = Path(out) if out else None
    except (OSError, subprocess.SubprocessError):
        p = None
    p = p or Path.home() / "Obrazy"
    return p if p.is_dir() and p != Path.home() else None


def _images(folder: Path, limit: int, recursive: bool = False) -> List[Path]:
    if not folder.is_dir():
        return []
    found: List[Path] = []
    it = folder.rglob("*") if recursive else folder.iterdir()
    try:
        for p in it:
            if p.suffix.lower() in EXTS and p.is_file() and not p.name.startswith("."):
                found.append(p)
                if len(found) >= limit * 3:
                    break
    except OSError:
        pass
    found.sort(key=lambda p: p.name.lower())
    return found[:limit]


def _label(p: Path) -> str:
    stem = re.sub(r"[_-]+", " ", p.stem)
    if p.parent.name == "images" and p.parent.parent.name == "contents":     # KDE/openSUSE layout: …/<Theme>/contents/images/1920x1080.jpg
        stem = f"{p.parent.parent.parent.name} {p.stem}"
    return stem[:40]


def gallery() -> List[Dict[str, Any]]:
    """[{name, path, group}] — group: Wbudowane | Twoje | Systemowe | Obrazy."""
    items: List[Dict[str, Any]] = []
    seen = set()

    def add(path: Path, name: str, group: str) -> None:
        key = str(path.resolve())
        if key not in seen:
            seen.add(key)
            items.append({"name": name, "path": str(path), "group": group})

    if LOGO.is_file():
        add(LOGO, "krzywińskidev.pl (domyślna)", "Wbudowane")
    for p in _images(BUILTIN_DIR, 40):
        add(p, BUILTIN_NAMES.get(p.stem, _label(p)), "Wbudowane")
    for p in _images(user_dir(), 200):
        add(p, _label(p), "Twoje")
    for d in SYSTEM_DIRS:
        for p in _images(d, 40, recursive=True):
            if re.search(r"(?i)(\d{3,4}x\d{3,4}|default|tumbleweed|adwaita|gnome|blobs|fold|morphogenesis)", str(p)) \
                    or p.parent == d:
                add(p, _label(p), "Systemowe")
    pics = pictures_dir()
    if pics:
        for sub in (pics / "Tapety", pics / "Wallpapers", pics):
            for p in _images(sub, 60):
                add(p, _label(p), "Obrazy")
    return items


def import_image(src: str) -> Dict[str, Any]:
    """Copy a picked image into the user's wallpaper folder (validated by extension, size and magic bytes)."""
    p = Path(os.path.expanduser(src or "")).resolve()
    if p.suffix.lower() not in EXTS:
        return {"ok": False, "error": "To nie jest obraz (JPG, PNG, WebP lub BMP)."}
    try:
        size = p.stat().st_size
        head = p.open("rb").read(16)
    except OSError:
        return {"ok": False, "error": f"Nie mogę odczytać pliku {p}."}
    if size > MAX_BYTES:
        return {"ok": False, "error": "Obraz jest za duży (ponad 40 MB)."}
    magic_ok = head.startswith((b"\xff\xd8\xff", b"\x89PNG", b"BM")) or (head[:4] == b"RIFF" and head[8:12] == b"WEBP")
    if not magic_ok:
        return {"ok": False, "error": "Plik nie jest poprawnym obrazem."}
    dest_dir = user_dir()
    if p.parent == dest_dir.resolve() or p.is_relative_to(BUILTIN_DIR.resolve()) or p == LOGO.resolve():
        return {"ok": True, "path": str(p), "copied": False}
    dest_dir.mkdir(parents=True, exist_ok=True)
    safe = re.sub(r"[^\w.-]+", "_", p.stem)[:60] or "tapeta"
    dest = dest_dir / f"{safe}{p.suffix.lower()}"
    n = 2
    while dest.exists() and dest.stat().st_size != size:
        dest = dest_dir / f"{safe}_{n}{p.suffix.lower()}"
        n += 1
    if not dest.exists():
        shutil.copy2(p, dest)
        os.chmod(dest, 0o644)
    return {"ok": True, "path": str(dest), "copied": True}


def remove_user_image(path: str) -> bool:
    """Only images inside the user's wallpaper folder can be deleted from the gallery."""
    p = Path(path).resolve()
    try:
        if p.is_relative_to(user_dir().resolve()) and p.is_file():
            p.unlink()
            return True
    except OSError:
        pass
    return False


WALLPAPER_RE = re.compile(r"(?i)\b(zmień|zmien|ustaw|wybierz|daj|pokaż|pokaz|następn\w*|nastepn\w*|inn\w*|losow\w*|"
                          r"kolejn\w*|przywróć|przywroc)\b.{0,25}\b(tapet\w*|tło|tlo|tła|tla)\b")


def wallpaper_intent(text: str) -> Optional[str]:
    """'zmień tapetę' → open · 'następna tapeta' → next · 'losowa tapeta' → random · 'przywróć tapetę/logo' → default."""
    t = (text or "").strip()
    if not WALLPAPER_RE.search(t) or len(t) > 80:
        return None
    if re.search(r"(?i)pulpit|gnome|systemu|ekranu blokady|blokady ekranu|telefon", t):
        return None                                      # the desktop's own wallpaper, not F.R.I.D.A.Y.'s window
    low = t.lower()
    if re.search(r"przywr", low):
        return "default"
    if re.search(r"losow", low):
        return "random"
    if re.search(r"następn|nastepn|kolejn|inn", low):
        return "next"
    return "open"


def pick(current: str, mode: str) -> Optional[str]:
    """Next / random wallpaper from the built-in and the user's own ones."""
    import random
    pool = [i["path"] for i in gallery() if i["group"] in ("Wbudowane", "Twoje")]
    if not pool:
        return None
    cur = current or str(LOGO)
    if mode == "random":
        others = [p for p in pool if Path(p) != Path(cur)]
        return random.choice(others or pool)
    paths = [Path(p) for p in pool]
    i = paths.index(Path(cur)) if Path(cur) in paths else -1
    return pool[(i + 1) % len(pool)]


def config_value(path: str) -> str:
    """What goes into ui.background_image: '' for the default logo (keeps the compact-mode K mark)."""
    try:
        return "" if Path(path).resolve() == LOGO.resolve() else str(path)
    except OSError:
        return str(path)
