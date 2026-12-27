#!/usr/bin/env python3
"""
F.R.I.D.A.Y. Site Improver — site_improver.py
Tryb „rozbuduj / ulepsz istniejącą stronę” dla lokalnych modeli 7–12B z oknem 8–16k tokenów.

Strona (często 50–150 KB HTML) nie mieści się w kontekście modelu, więc praca idzie etapami:
  1. ANALIZA (bez LLM)  – pliki HTML/CSS/JS, bloki strony (header/section/footer), tokeny CSS, haki JS.
  2. PLAN (LLM, JSON)   – do 6 zadań: ulepsz blok / dodaj sekcję / dopracuj CSS.
  3. EDYCJA (LLM)       – każdy blok osobno: model dostaje tylko ten fragment i zwraca jego nową wersję.
  4. WALIDACJA          – domknięte tagi, zachowane id / klasy używane przez JS / atrybuty data-*,
                          zachowany istniejący tekst, brak nowych <script>/<link>; błąd = fragment odrzucony.
  5. ZAPIS              – kopia zapasowa poza projektem (~/.local/share/friday-assistant/backups), zapis atomowy,
                          /cofnij przywraca ostatnią sesję.
"""

from __future__ import annotations

import html as html_lib
import json
import os
import re
import shutil
import tempfile
import threading
import time
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime
from html.parser import HTMLParser
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

import httpx

BACKUP_ROOT = Path.home() / ".local/share/friday-assistant/backups"
SKIP_DIRS = {".git", "node_modules", "__pycache__", ".venv", "venv", "dist", "build", "vendor", ".idea",
             ".vscode", "friday_env", ".cache"}

MAX_BLOCK_CHARS = 9000      # blok większy niż to → tylko zadanie CSS (model nie przepisze go bezpiecznie)
MAX_TASKS = 6
MIN_CTX, MAX_CTX = 8192, 16384

# ─────────────────────────────────────────────────────────────────────────────
# Wykrywanie intencji
# ─────────────────────────────────────────────────────────────────────────────

STRONG_VERBS = ("rozbuduj", "ulepsz", "dopracuj", "unowocześnij", "unowoczesnij", "zmodernizuj", "upiększ",
                "upieksz", "przeprojektuj", "redesign", "odśwież wygląd", "odswiez wyglad")
WEAK_VERBS = ("popraw", "odśwież", "odswiez", "zmień wygląd", "zmien wyglad", "zrób", "zrob", "spraw")
GOAL_WORDS = ("profesjonaln", "nowocze", "lepiej wygląda", "lepiej wyglada", "ładniej", "ladniej", "estetyczn",
              "wygląd", "wyglad", "design")
SITE_NOUNS = ("stron", "witryn", "wygląd", "wyglad", "design", "layout", "sekcj", "landing", " ui")
QUESTION_RE = re.compile(r"^\s*(jak|czy|co|dlaczego|czemu|ile|gdzie|kiedy|what|how|why)\b", re.IGNORECASE)


def find_html_files(root: Path | str, limit: int = 20) -> List[Path]:
    root = Path(root)
    found: List[Path] = []
    if not root.is_dir():
        return found
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS and not d.startswith(".")]
        for fn in sorted(filenames):
            if fn.lower().endswith((".html", ".htm")):
                found.append(Path(dirpath) / fn)
                if len(found) >= limit:
                    return found
        if Path(dirpath) != root and len(Path(dirpath).relative_to(root).parts) >= 3:
            dirnames[:] = []
    # index.html zawsze pierwszy
    found.sort(key=lambda p: (p.name.lower() != "index.html", len(p.relative_to(root).parts), p.name))
    return found


def is_site_improve_request(query: str, root: Path | str) -> bool:
    """„rozbuduj tę stronę”, „ulepsz wygląd”, „zrób żeby strona wyglądała profesjonalnie” — w katalogu z HTML."""
    q = f" {query.lower().strip()} "
    if q.strip().endswith("?") or QUESTION_RE.match(q):
        return False
    strong = any(v in q for v in STRONG_VERBS)
    weak = any(v in q for v in WEAK_VERBS)
    goal = any(g in q for g in GOAL_WORDS)
    noun = any(n in q for n in SITE_NOUNS)
    if not (strong or (weak and goal and noun)):
        return False
    return bool(find_html_files(root, limit=1))


# ─────────────────────────────────────────────────────────────────────────────
# HTML: maskowanie, bloki, walidacja
# ─────────────────────────────────────────────────────────────────────────────

VOID_TAGS = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "param", "source",
             "track", "wbr"}
OPTIONAL_CLOSE = {"p", "li", "option", "td", "tr", "th", "dt", "dd", "thead", "tbody", "tfoot", "colgroup"}
BLOCK_TAGS = ("header", "nav", "section", "footer", "aside", "article")
TAG_RE = re.compile(
    r"<(/?)([a-zA-Z][\w-]*)((?:\s+[^\s\"'>/=]+(?:\s*=\s*(?:\"[^\"]*\"|'[^']*'|[^\s\"'>]+))?)*)\s*(/?)>", re.S)
ATTR_RE = re.compile(r"([^\s\"'>/=]+)(?:\s*=\s*(\"[^\"]*\"|'[^']*'|[^\s\"'>]+))?")


def _mask(src: str) -> str:
    """Komentarze oraz zawartość <script>/<style> → spacje (pozycje znaków bez zmian)."""
    def blank(m: re.Match) -> str:
        return re.sub(r"[^\n]", " ", m.group(0))
    out = re.sub(r"<!--.*?-->", blank, src, flags=re.S)
    out = re.sub(r"(<(script|style)\b[^>]*>)(.*?)(</\2\s*>)",
                 lambda m: m.group(1) + re.sub(r"[^\n]", " ", m.group(3)) + m.group(4), out, flags=re.S | re.I)
    return out


def _attrs(attr_src: str) -> Dict[str, str]:
    res = {}
    for name, val in ATTR_RE.findall(attr_src or ""):
        v = val[1:-1] if val[:1] in "\"'" else val
        res[name.lower()] = html_lib.unescape(v)
    return res


def element_end(masked: str, start: int, tag: str) -> Optional[int]:
    """Koniec elementu <tag> otwartego na pozycji `start` (licznik zagnieżdżeń tylko dla tego tagu)."""
    depth = 0
    for m in TAG_RE.finditer(masked, start):
        if m.group(2).lower() != tag:
            continue
        if m.group(1):
            depth -= 1
            if depth == 0:
                return m.end()
        elif not m.group(4):
            depth += 1
    return None


@dataclass
class Block:
    key: str            # "#id" albo "tag:n"
    tag: str
    id: str
    classes: str
    heading: str
    start: int
    end: int

    @property
    def size(self) -> int:
        return self.end - self.start


def list_blocks(src: str) -> List[Block]:
    """Bloki najwyższego poziomu (header/nav/section/footer/aside/article), które nie są wewnątrz innego bloku."""
    masked = _mask(src)
    candidates: List[Block] = []
    counters: Counter = Counter()
    for m in TAG_RE.finditer(masked):
        tag = m.group(2).lower()
        if m.group(1) or tag not in BLOCK_TAGS:
            continue
        end = element_end(masked, m.start(), tag)
        if end is None:
            continue
        counters[tag] += 1
        a = _attrs(m.group(3))
        bid = a.get("id", "")
        inner = src[m.end():end]
        h = re.search(r"<h[1-3][^>]*>(.*?)</h[1-3]>", inner, re.S | re.I)
        heading = " ".join(html_lib.unescape(re.sub(r"<[^>]+>", " ", h.group(1))).split())[:70] if h else ""
        candidates.append(Block(f"#{bid}" if bid else f"{tag}:{counters[tag]}", tag, bid,
                                a.get("class", ""), heading, m.start(), end))
    top: List[Block] = []
    for b in candidates:
        if not any(o is not b and o.start <= b.start and b.end <= o.end for o in candidates):
            top.append(b)
    return top


def find_block(src: str, key: str) -> Optional[Block]:
    return next((b for b in list_blocks(src) if b.key == key), None)


class _TextAndTags(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.words: List[str] = []
        self.stack: List[str] = []
        self.errors: List[str] = []
        self.ids: List[str] = []
        self.classes: set = set()
        self.data_attrs: set = set()
        self.tags: Counter = Counter()
        self._skip = 0

    def handle_starttag(self, tag, attrs):
        self.tags[tag] += 1
        d = dict(attrs)
        if d.get("id"):
            self.ids.append(d["id"])
        self.classes.update((d.get("class") or "").split())
        self.data_attrs.update(k for k in d if k.startswith("data-"))
        if tag in ("script", "style"):
            self._skip += 1
        if tag not in VOID_TAGS:
            self.stack.append(tag)

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        if tag not in VOID_TAGS and self.stack and self.stack[-1] == tag:
            self.stack.pop()

    def handle_endtag(self, tag):
        if tag in ("script", "style"):
            self._skip = max(0, self._skip - 1)
        if tag in VOID_TAGS:
            return
        if tag in self.stack:
            while self.stack and self.stack[-1] != tag:
                dropped = self.stack.pop()
                if dropped not in OPTIONAL_CLOSE:
                    self.errors.append(f"niedomknięty <{dropped}>")
            self.stack.pop()
        elif tag not in OPTIONAL_CLOSE:
            self.errors.append(f"nadmiarowy </{tag}>")

    def handle_data(self, data):
        if not self._skip:
            self.words.extend(data.split())

    def finish(self):
        self.close()
        self.errors.extend(f"niedomknięty <{t}>" for t in self.stack if t not in OPTIONAL_CLOSE)
        return self


def inspect_html(fragment: str) -> _TextAndTags:
    p = _TextAndTags()
    p.feed(fragment)
    return p.finish()


# ─────────────────────────────────────────────────────────────────────────────
# CSS
# ─────────────────────────────────────────────────────────────────────────────

def css_balanced(css: str) -> bool:
    depth = 0
    for ch in re.sub(r"/\*.*?\*/|\"[^\"]*\"|'[^']*'", "", css, flags=re.S):
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth < 0:
                return False
    return depth == 0


def css_rules(css: str) -> List[Tuple[str, str]]:
    """Płaska lista (selektor, ciało) — reguły @media rozwijane rekurencyjnie."""
    out: List[Tuple[str, str]] = []
    css = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    i, n = 0, len(css)
    while i < n:
        j = css.find("{", i)
        if j == -1:
            break
        sel = css[i:j].strip()
        depth, k = 1, j + 1
        while k < n and depth:
            depth += {"{": 1, "}": -1}.get(css[k], 0)
            k += 1
        body = css[j + 1:k - 1]
        if sel.startswith("@media") or sel.startswith("@supports"):
            out.extend(css_rules(body))
        elif sel and not sel.startswith("@"):
            out.append((sel, body))
        i = k
    return out


def css_variables(css: str, limit: int = 40) -> List[str]:
    m = re.search(r":root\s*\{(.*?)\}", css, re.S)
    if not m:
        return []
    return [f"{k.strip()}: {v.strip()}" for k, v in re.findall(r"(--[\w-]+)\s*:\s*([^;]+);", m.group(1))][:limit]


# Istniejące elementy dostają tylko „szlif” — bez zmian układu, rozmiarów i bazowych kolorów.
POLISH_BASE = {"transition", "transition-property", "transition-duration", "transition-timing-function",
               "transition-delay", "box-shadow", "border-radius", "outline", "outline-offset", "cursor",
               "text-decoration", "text-decoration-thickness", "text-underline-offset", "accent-color",
               "scroll-margin-top", "-webkit-tap-highlight-color", "will-change"}
POLISH_STATE = POLISH_BASE | {"background-color", "background", "color", "border-color", "transform", "opacity",
                              "filter", "text-decoration-color"}
# strona bez design systemu (mało zmiennych, mały CSS): wolno zmieniać wygląd, ale nie geometrię układu
RESTYLE_BASE = POLISH_BASE | {"background-color", "background", "color", "border", "border-color", "border-width",
                              "border-style", "padding", "padding-top", "padding-bottom", "padding-left",
                              "padding-right", "gap", "row-gap", "column-gap", "font-weight", "line-height",
                              "letter-spacing", "font-size", "font-family", "text-transform", "opacity"}
STATE_RE = re.compile(r":(?:hover|focus|focus-visible|focus-within|active|disabled|checked)\b|\[aria-(?:expanded|selected|current|pressed)")
FORBIDDEN_SEL_RE = re.compile(r"^\s*(?:\*|html|body|:root)\b")
# stan (:hover…) tylko na elemencie interaktywnym i tylko w ostatnim członie selektora
INTERACTIVE_RE = re.compile(r"(?:^|[\s>+~])(?:a|button|input|select|textarea|summary|label)\b|btn|button|link|card|item|"
                            r"tab|chip|toggle|pill|switch|question|option|nav|cta|badge|tag|input|range|field|control", re.I)
SUBTLE_TRANSFORM_RE = re.compile(r"^(?:none|translate[XY]?\(\s*-?[0-4](?:\.\d+)?px\s*\)|"
                                 r"scale\(\s*(?:0\.9[5-9]|1(?:\.0[0-3]\d*)?)\s*\))$")
# dla istniejących elementów wartości tylko z design systemu strony (zmienne CSS)
TOKEN_ONLY = {"border-radius", "box-shadow", "background-color", "background", "color", "border-color"}
LIGHT_TEXT_RE = re.compile(r"text-inverse|#fff\b|#ffffff\b|\bwhite\b", re.I)


NAMED_COLORS = {"white": (255, 255, 255), "black": (0, 0, 0), "red": (255, 0, 0), "blue": (0, 0, 255),
                "gray": (128, 128, 128), "grey": (128, 128, 128), "navy": (0, 0, 128), "green": (0, 128, 0)}


def parse_color(value: str) -> Optional[Tuple[int, int, int]]:
    v = value.strip().lower()
    m = re.search(r"#([0-9a-f]{3}|[0-9a-f]{6})\b", v)
    if m:
        h = m.group(1)
        h = "".join(c * 2 for c in h) if len(h) == 3 else h
        return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))
    m = re.search(r"rgba?\(\s*(\d+)[\s,]+(\d+)[\s,]+(\d+)", v)
    if m:
        return tuple(int(x) for x in m.groups())
    return NAMED_COLORS.get(v)


def luminance(rgb: Tuple[int, int, int]) -> float:
    def ch(c):
        c /= 255
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4
    r, g, b = (ch(x) for x in rgb)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast(a: Tuple[int, int, int], b: Tuple[int, int, int]) -> float:
    la, lb = sorted((luminance(a), luminance(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


def _font_size_px(value: str) -> Optional[float]:
    m = re.match(r"\s*([\d.]+)\s*(px|rem|em)\b", value)
    if not m:
        return None
    n = float(m.group(1))
    return n if m.group(2) == "px" else n * 16


def _declarations(body: str) -> List[Tuple[str, str]]:
    out, buf, depth = [], "", 0
    for ch in body:
        depth += {"(": 1, ")": -1}.get(ch, 0)
        if ch == ";" and depth == 0:
            buf and out.append(buf)
            buf = ""
        else:
            buf += ch
    if buf.strip():
        out.append(buf)
    res = []
    for d in out:
        if ":" in d:
            k, v = d.split(":", 1)
            res.append((k.strip().lower(), v.strip()))
    return res


def _filter_rule(sel: str, body: str, free_classes: set, notes: List[str], restyle: bool = False) -> Tuple[str, str]:
    """Zwraca (selektor, przefiltrowane ciało); puste ciało = regułę odrzucić."""
    sel = ", ".join(" ".join(x.split()) for x in sel.split(","))
    if FORBIDDEN_SEL_RE.match(sel):
        notes.append(f"pominięto regułę globalną '{sel[:40]}'")
        return sel, ""
    decls = _declarations(body)
    classes = set(re.findall(r"\.([a-zA-Z][\w-]*)", sel))
    if classes and classes <= free_classes:          # element z nowej sekcji — swoboda układu
        return sel, _readability("; ".join(f"{k}: {v}" for k, v in decls) + ";", sel, notes)
    if STATE_RE.search(sel):
        parts = []
        for part in sel.split(", "):
            last = re.split(r"\s*[\s>+~]\s*", part)[-1]
            if STATE_RE.search(last) and INTERACTIVE_RE.search(" " + last.split(":")[0]):
                parts.append(part)
            else:
                notes.append(f"pominięto '{part[:45]}' (stan na elemencie nieinteraktywnym lub jego przodku)")
        if not parts:
            return sel, ""
        sel = ", ".join(parts)
    if STATE_RE.search(sel):
        allowed = POLISH_STATE
    else:
        allowed = RESTYLE_BASE if restyle else POLISH_BASE
    sets_bg = any(k in ("background", "background-color") for k, _ in decls)
    kept, dropped = [], []
    for k, v in decls:
        if k not in allowed:
            dropped.append(k)
        elif k == "color" and LIGHT_TEXT_RE.search(v) and not sets_bg:
            dropped.append(k + " (jasny tekst bez tła)")
        elif k.startswith("padding") and re.search(r"(?:^|\s)0(?:px|rem|em)?(?:\s|$)", v):
            dropped.append(k + " (zerowy odstęp przykleiłby treść do krawędzi)")
        elif k == "transform" and not SUBTLE_TRANSFORM_RE.match(v.strip()):
            dropped.append(k + " (zbyt mocny)")
        elif k in TOKEN_ONLY and not restyle and "var(" not in v and v.lower() not in ("none", "transparent", "inherit", "currentcolor", "0", "50%"):
            dropped.append(k + " (wartość spoza zmiennych CSS)")
        else:
            kept.append(f"{k}: {v}")
    if dropped:
        notes.append(f"'{sel[:40]}': pominięto {', '.join(dropped[:4])}")
    return sel, (_readability("; ".join(kept) + ";", sel, notes) if kept else "")


def _readability(body: str, sel: str, notes: List[str]) -> str:
    """Kontrast tekst/tło w regule, limit rozmiaru czcionek, czytelne linki na ciemnym tle."""
    decls = _declarations(body)
    d = {k: v for k, v in decls}
    out = []
    bg = parse_color(d.get("background-color", d.get("background", "")) or "")
    fg = parse_color(d.get("color", "") or "")
    for k, v in decls:
        if k == "font-size":
            px = _font_size_px(v)
            limit = 56 if re.search(r"\bh1\b|hero-title|display", sel) else 36
            if px and px > limit:
                notes.append(f"'{sel[:40]}': pominięto font-size {v} (za duży)")
                continue
        if k == "color" and bg and fg and contrast(bg, fg) < 4.5:
            notes.append(f"'{sel[:40]}': pominięto color {v} (kontrast {contrast(bg, fg):.1f}:1 < 4.5)")
            fg = None
            continue
        out.append(f"{k}: {v}")
    extra = ""
    if bg and luminance(bg) < 0.2 and not STATE_RE.search(sel):
        if not fg:
            out.append("color: #fff")
        # linki bez klasy dziedziczą kolor tła-przyjazny (inaczej domyślny niebieski znika na ciemnym tle)
        links = ", ".join(f"{p.strip()} a:not([class])" for p in sel.split(","))
        extra = f" }}\n{links} {{ color: inherit; text-decoration-thickness: from-font"
    return "; ".join(out) + ";" + extra


def sanitize_css(css: str, known_classes: set, free_classes: Optional[set] = None,
                 restyle: bool = False) -> Tuple[str, List[str]]:
    """
    Usuń @import i znaczniki, reguły z wymyślonymi klasami oraz deklaracje, które zmieniłyby układ lub bazowe
    kolory istniejących elementów. `free_classes` — klasy występujące wyłącznie w nowo dodanych sekcjach.
    """
    notes: List[str] = []
    free = set(free_classes or ())
    css = re.sub(r"@import[^;]*;", "", css)
    css = css.replace("<style>", "").replace("</style>", "")
    if "<" in css or not css_balanced(css):
        return "", ["CSS odrzucony: niezamknięte nawiasy lub znaczniki HTML"]
    kept: List[str] = []
    for sel, body in _top_level_rules(css):
        if sel.startswith(("@media", "@supports")):
            inner, inner_notes = sanitize_css(body, known_classes, free, restyle)
            notes.extend(inner_notes)
            if inner:
                kept.append(f"{sel} {{\n{inner}\n}}")
            continue
        if sel.startswith("@keyframes"):
            if re.match(r"@keyframes\s+fx-", sel):
                kept.append(f"{sel} {{{body}}}")
            continue
        if sel.startswith("@"):
            continue
        unknown = set(re.findall(r"\.([a-zA-Z][\w-]*)", sel)) - known_classes - free
        if unknown:
            notes.append(f"pominięto regułę '{sel[:50]}' (nieznane klasy: {', '.join(sorted(unknown))[:60]})")
            continue
        sel, body_clean = _filter_rule(sel, body, free, notes, restyle)
        if body_clean:
            kept.append(f"{sel} {{ {body_clean} }}")
    return "\n".join(kept).strip(), notes


def _top_level_rules(css: str) -> List[Tuple[str, str]]:
    out: List[Tuple[str, str]] = []
    css = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    i, n = 0, len(css)
    while i < n:
        j = css.find("{", i)
        if j == -1:
            break
        sel = css[i:j].strip()
        depth, k = 1, j + 1
        while k < n and depth:
            depth += {"{": 1, "}": -1}.get(css[k], 0)
            k += 1
        out.append((sel, css[j + 1:k - 1]))
        i = k
    return out


# ─────────────────────────────────────────────────────────────────────────────
# Kopie zapasowe
# ─────────────────────────────────────────────────────────────────────────────

def _slug(root: Path) -> str:
    return re.sub(r"[^\w.-]+", "_", str(Path(root).resolve()).strip("/"))[-120:]


class BackupSession:
    """Jedna sesja zmian = jeden katalog kopii poza projektem (nie trafi na serwer razem ze stroną)."""

    def __init__(self, root: Path):
        self.root = Path(root).resolve()
        self.dir = BACKUP_ROOT / _slug(self.root) / datetime.now().strftime("%Y%m%d-%H%M%S")
        self.files: List[str] = []

    def save(self, path: Path):
        rel = str(Path(path).resolve().relative_to(self.root))
        if rel in self.files:
            return
        dest = self.dir / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, dest)
        self.files.append(rel)
        (self.dir / "manifest.json").write_text(json.dumps(
            {"root": str(self.root), "files": self.files, "created": self.dir.name}, ensure_ascii=False, indent=1),
            encoding="utf-8")


def backup_file(path: Path | str, root: Path | str) -> Optional[Path]:
    """Pojedyncza kopia przed nadpisaniem pliku przez inny moduł (np. zapis bloków kodu z odpowiedzi)."""
    try:
        path = Path(path).resolve()
        root = Path(root).resolve()
        if not path.is_file():
            return None
        try:
            path.relative_to(root)
        except ValueError:
            root = path.parent
        s = BackupSession(root)
        s.save(path)
        return s.dir
    except Exception:
        return None


def restore_last(root: Path | str) -> Dict[str, Any]:
    """Przywróć pliki z ostatniej (nieprzywróconej) sesji kopii dla katalogu `root`."""
    base = BACKUP_ROOT / _slug(Path(root))
    sessions = sorted((d for d in base.glob("*") if d.is_dir() and not d.name.endswith("-przywrocono")),
                      reverse=True) if base.exists() else []
    if not sessions:
        return {"ok": False, "error": "Brak kopii zapasowych dla tego katalogu."}
    last = sessions[0]
    try:
        manifest = json.loads((last / "manifest.json").read_text(encoding="utf-8"))
    except Exception:
        return {"ok": False, "error": f"Uszkodzony manifest kopii: {last}"}
    restored = []
    for rel in manifest.get("files", []):
        src = last / rel
        if src.is_file():
            dest = Path(manifest["root"]) / rel
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dest)
            restored.append(rel)
    last.rename(last.with_name(last.name + "-przywrocono"))
    return {"ok": True, "files": restored, "session": last.name}


def _atomic_write(path: Path, text: str):
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=path.parent, prefix=".friday_", delete=False) as tf:
        tf.write(text)
        tmp = tf.name
    if path.exists():
        shutil.copymode(path, tmp)
    os.replace(tmp, path)


# ─────────────────────────────────────────────────────────────────────────────
# Profil projektu
# ─────────────────────────────────────────────────────────────────────────────

@dataclass
class SiteProfile:
    root: Path
    html: Path
    css: Optional[Path]
    framework: str
    blocks: List[Block]
    variables: List[str]
    fonts: List[str]
    dark_theme: bool
    js_ids: set = field(default_factory=set)
    js_classes: set = field(default_factory=set)
    known_classes: set = field(default_factory=set)
    has_testimonials: bool = False
    css_size: int = 0

    @property
    def restyle(self) -> bool:
        """Brak design systemu → wolno zmieniać tła/odstępy/typografię istniejących elementów."""
        return not self.framework.startswith("Tailwind") and len(self.variables) < 8 and self.css_size < 15000

    def outline(self) -> str:
        rows = []
        for b in self.blocks:
            label = b.heading or (b.classes.split()[0] if b.classes else "")
            rows.append(f"- {b.key} <{b.tag}> „{label}” ({b.size // 1000 or '<1'} KB)")
        return "\n".join(rows)

    def design_summary(self) -> str:
        parts = [f"Framework: {self.framework}."]
        if self.variables:
            parts.append("Zmienne CSS (używaj ich zamiast wpisywać kolory na sztywno): " + "; ".join(self.variables[:28]))
        if self.fonts:
            parts.append("Czcionki: " + ", ".join(self.fonts))
        if self.dark_theme:
            parts.append("Strona ma ciemny motyw — kolory tylko przez zmienne CSS, żeby działały w obu motywach.")
        return "\n".join(parts)


def analyze_site(root: Path | str, html_file: Optional[Path | str] = None) -> SiteProfile:
    root = Path(root).resolve()
    htmls = find_html_files(root)
    if not htmls:
        raise FileNotFoundError(f"Brak plików HTML w {root}")
    main = Path(html_file).resolve() if html_file else htmls[0]
    src = main.read_text(encoding="utf-8", errors="replace")

    css_path = None
    for href in re.findall(r"<link[^>]+rel=[\"']?stylesheet[^>]*>", src, re.I):
        m = re.search(r"href=[\"']([^\"'?#]+)", href)
        if m and not m.group(1).startswith(("http", "//")):
            cand = (main.parent / m.group(1)).resolve()
            if cand.is_file():
                css_path = cand
                break
    css = css_path.read_text(encoding="utf-8", errors="replace") if css_path else \
        "\n".join(re.findall(r"<style[^>]*>(.*?)</style>", src, re.S | re.I))

    low = src.lower()
    if "cdn.tailwindcss.com" in low or re.search(r'class="[^"]*\b(?:px|py|md|lg):?-?\d', src):
        framework = "Tailwind CSS (używaj klas Tailwind)"
    elif "bootstrap" in low:
        framework = "Bootstrap"
    else:
        framework = "własny CSS" + (f" ({css_path.name})" if css_path else " (<style> w HTML)")

    fonts = []
    for f in re.findall(r"font-family\s*:\s*([^;]+);", css)[:30]:
        name = f.split(",")[0].strip().strip("'\"")
        if name and not name.startswith("var(") and name not in fonts:
            fonts.append(name)

    js_src = "\n".join(re.findall(r"<script(?![^>]*\bsrc=)[^>]*>(.*?)</script>", src, re.S | re.I))
    for sm in re.findall(r"<script[^>]+src=[\"']([^\"'?#]+)", src, re.I):
        if not sm.startswith(("http", "//")):
            p = (main.parent / sm).resolve()
            if p.is_file():
                js_src += "\n" + p.read_text(encoding="utf-8", errors="replace")
    js_ids = set(re.findall(r"getElementById\(\s*['\"]([\w-]+)", js_src)) | \
        set(re.findall(r"querySelector(?:All)?\(\s*['\"][^'\"]*#([\w-]+)", js_src))
    js_classes = set(re.findall(r"classList\.(?:add|remove|toggle|contains|replace)\(\s*['\"]([\w-]+)", js_src)) | \
        set(re.findall(r"getElementsByClassName\(\s*['\"]([\w-]+)", js_src))
    for sel in re.findall(r"(?:querySelector(?:All)?|closest|matches)\(\s*['\"]([^'\"]+)", js_src):
        js_classes |= set(re.findall(r"\.([a-zA-Z][\w-]*)", sel))

    known = set()
    for c in re.findall(r'class="([^"]*)"', src):
        known.update(c.split())
    known |= set(re.findall(r"\.([a-zA-Z][\w-]*)", css))

    return SiteProfile(
        root=root, html=main, css=css_path, framework=framework, blocks=list_blocks(src),
        variables=css_variables(css), fonts=fonts[:3],
        dark_theme=bool(re.search(r"data-theme|prefers-color-scheme:\s*dark|\.dark\b", css + src)),
        js_ids=js_ids, js_classes=js_classes, known_classes=known,
        has_testimonials=bool(re.search(r"opini|testimonial|recenzj|referencj", low)),
        css_size=len(css),
    )


# ─────────────────────────────────────────────────────────────────────────────
# Prompty
# ─────────────────────────────────────────────────────────────────────────────

SYSTEM_EDITOR = (
    "Jesteś doświadczonym front-end developerem i projektantem UI. Poprawiasz fragmenty istniejących stron WWW "
    "tak, by wyglądały profesjonalnie: spójne odstępy, hierarchia typografii, siatki, karty, stany hover/focus, "
    "subtelne cienie i przejścia, dostępność (alt, aria, kontrast), pełna responsywność. Odpowiadasz wyłącznie "
    "kodem w blokach ```html i ```css — bez wstępów, bez wyjaśnień, bez znaczników <html>/<head>/<body>."
)

HONESTY_RULES = (
    "- NIE wymyślaj faktów: opinii klientów, nazwisk, liczb, ocen, certyfikatów, cen, logotypów partnerów ani dat. "
    "Nowe teksty buduj wyłącznie z informacji, które już są na stronie.\n"
    "- Bez „Lorem ipsum”, bez placeholderów typu [Twoja firma] czy „tu wpisz tekst”.\n"
    "- Nie dodawaj nowych obrazów <img> ani linków do nieistniejących sekcji — zamiast zdjęć użyj ikon/kształtów CSS.\n"    "- Nie dodawaj formularzy ani pól (<form>, <input>, <textarea>) — nie mają backendu i nic by nie wysłały.\n"
)

PLAN_SCHEMA = {
    "type": "object",
    "properties": {"tasks": {"type": "array", "maxItems": MAX_TASKS, "items": {
        "type": "object",
        "properties": {
            "type": {"type": "string", "enum": ["improve", "add_section", "css"]},
            "target": {"type": "string"},
            "goal": {"type": "string"},
        },
        "required": ["type", "target", "goal"]}}},
    "required": ["tasks"],
}


def plan_prompt(profile: SiteProfile, request: str) -> str:
    return (
        f"Polecenie użytkownika: „{request}”\n\n"
        f"Plik: {profile.html.name}. {profile.design_summary()}\n\n"
        f"Bloki strony (klucz, tag, nagłówek, rozmiar):\n{profile.outline()}\n\n"
        f"Zaplanuj maksymalnie {MAX_TASKS} konkretnych zadań, które najbardziej podniosą profesjonalny wygląd strony. "
        "Typy zadań:\n"
        "- improve: przebuduj wygląd jednego bloku (target = klucz z listy, np. #hero). Tekst zostaje, zmienia się "
        "struktura, klasy i styl.\n"
        "- add_section: dodaj nową sekcję PO bloku target (tylko gdy użytkownik chce rozbudowy, a stronie czegoś "
        "brakuje, np. pasek zaufania z faktami ze strony, podsumowanie oferty, wezwanie do działania). "
        "Nie proponuj opinii klientów ani statystyk, których nie ma na stronie.\n"
        "- css: globalne dopracowanie stylów (target = \"global\"): przyciski, karty, formularze, odstępy, przejścia.\n"
        "Cel (goal) pisz po polsku, konkretnie, 1–2 zdania. Nie wybieraj bloków większych niż 9 KB do improve.\n"
        "Odpowiedz JSON: {\"tasks\": [{\"type\": ..., \"target\": ..., \"goal\": ...}]}"
    )


def improve_prompt(profile: SiteProfile, block_html: str, goal: str, tailwind: bool) -> str:
    style_rule = ("Stylizuj klasami Tailwind." if tailwind else
                  "Nowe klasy zaczynaj od prefiksu fx- (np. fx-card) i podaj ich style w bloku ```css; "
                  "istniejących klas nie usuwaj — możesz dodawać nowe obok nich. Style dla istniejących elementów "
                  "ograniczaj do przejść, cieni, zaokrągleń i stanów :hover/:focus-visible — nie zmieniaj ich "
                  "szerokości, odstępów ani rozmiaru czcionek.")
    return (
        f"{profile.design_summary()}\n\nZADANIE: {goal}\n\n"
        "ZASADY (obowiązkowe):\n"
        "- Zwróć CAŁY poprawiony fragment w jednym bloku ```html (ten sam element główny, ten sam id).\n"
        "- Zachowaj DOSŁOWNIE cały istniejący tekst, wszystkie id, href, atrybuty data-*, aria-* oraz klasy "
        "używane przez JavaScript. Możesz dodawać elementy, klasy, ikony i atrybuty dostępności.\n"
        "- Nie dodawaj <script>, <link> ani <style>. Nie używaj stylów inline.\n"
        f"- {style_rule}\n"
        f"{HONESTY_RULES}\n"
        f"FRAGMENT DO POPRAWY:\n```html\n{block_html}\n```"
    )


def add_section_prompt(profile: SiteProfile, reference_html: str, goal: str, new_id: str, facts: str,
                       tailwind: bool) -> str:
    style_rule = "Stylizuj klasami Tailwind." if tailwind else \
        "Użyj istniejących klas z wzoru (np. container, section-title) i ewentualnie nowych z prefiksem fx- ze stylami w ```css."
    return (
        f"{profile.design_summary()}\n\nZADANIE: {goal}\n\n"
        f"Napisz JEDNĄ nową sekcję: <section id=\"{new_id}\"> … </section> w bloku ```html, spójną wizualnie "
        "z wzorem poniżej (te same kontenery, nagłówki i odstępy). Treść po polsku.\n"
        f"- {style_rule}\n- Nie dodawaj <script>, <link>, <style> ani stylów inline.\n{HONESTY_RULES}\n"
        f"FAKTY ZE STRONY (jedyne źródło treści):\n{facts}\n\n"
        f"WZÓR STYLU (istniejąca sekcja, skrócona):\n```html\n{reference_html}\n```"
    )


def css_prompt(profile: SiteProfile, selectors: List[str], goal: str) -> str:
    if profile.restyle:
        return (
            f"{profile.design_summary()}\n\nZADANIE: {goal}\n\n"
            "Strona ma prosty, surowy wygląd. Napisz DODATKOWE reguły CSS (dopisane na końcu arkusza), które nadadzą "
            "jej profesjonalny charakter: spójna paleta (zdefiniuj ją w selektorach, nie w :root), tła sekcji i kart, "
            "obramowania, zaokrąglenia, cienie, odstępy wewnętrzne (padding, gap), typografia (font-weight, "
            "line-height, letter-spacing), stany :hover/:focus-visible/:active, płynne przejścia. "
            "NIE zmieniaj width/max-width/height, display, position, float ani układu flex/grid. "
            "Używaj WYŁĄCZNIE selektorów z listy poniżej. Maksymalnie 80 linii. Tylko blok ```css.\n\n"
            "SELEKTORY KOMPONENTÓW:\n" + "\n".join(selectors)
        )
    return (
        f"{profile.design_summary()}\n\nZADANIE: {goal}\n\n"
        "Napisz DODATKOWE reguły CSS (zostaną dopisane na końcu arkusza), które dopracują wygląd istniejących "
        "komponentów. Dozwolone właściwości: transition, box-shadow, border-radius, outline/outline-offset, cursor; "
        "w stanach :hover/:focus-visible/:active dodatkowo background-color, color, border-color, transform, opacity. "
        "NIE zmieniaj: width/max-width, padding, margin, display, flex/grid, font-size ani bazowych kolorów — układ "
        "strony ma zostać taki sam. Kolory tylko przez zmienne CSS. Używaj WYŁĄCZNIE selektorów z listy poniżej. "
        "Maksymalnie 50 linii. Tylko blok ```css.\n\n"
        "SELEKTORY KOMPONENTÓW:\n" + "\n".join(selectors)
    )


# ─────────────────────────────────────────────────────────────────────────────
# Klient LLM (bez globalnego promptu narzędzi — mały model, mały kontekst)
# ─────────────────────────────────────────────────────────────────────────────

def _est_tokens(text: str) -> int:
    return int(len(text) / 3.2) + 1


class _LLM:
    def __init__(self, llm: Any, cancel_event: Optional[threading.Event], progress: Callable[[str], None]):
        self.host = getattr(llm, "host", "http://localhost:11434")
        cfg_llm = getattr(getattr(llm, "config", None), "llm", None)
        self.model = getattr(cfg_llm, "site_improver_model", None) or getattr(llm, "model", "qwen2.5:latest")
        self.num_gpu = getattr(llm, "num_gpu", None)
        self.cancel = cancel_event or threading.Event()
        self.progress = progress

    def chat(self, system: str, user: str, expected_out_tokens: int, temperature: float = 0.3,
             fmt: Any = None) -> str:
        need = _est_tokens(system + user) + expected_out_tokens + 256
        ctx = max(MIN_CTX, min(MAX_CTX, 1 << (need - 1).bit_length()))
        opts: Dict[str, Any] = {"temperature": temperature, "num_ctx": ctx, "num_predict": expected_out_tokens + 512}
        if self.num_gpu is not None:
            opts["num_gpu"] = self.num_gpu
        payload: Dict[str, Any] = {"model": self.model, "stream": True, "options": opts,
                                   "messages": [{"role": "system", "content": system},
                                                {"role": "user", "content": user}]}
        if fmt is not None:
            payload["format"] = fmt
        for attempt in (1, 2):
            try:
                return self._stream(payload)
            except _OOM:
                if attempt == 2:
                    raise RuntimeError("Za mało VRAM dla tego fragmentu (także przy mniejszym kontekście).")
                payload["options"].pop("num_gpu", None)
                payload["options"]["num_ctx"] = MIN_CTX
                self.progress(" [mało VRAM — ponawiam z mniejszym kontekstem]")
        return ""

    def _stream(self, payload: Dict[str, Any]) -> str:
        out: List[str] = []
        shown = 0
        with httpx.stream("POST", f"{self.host}/api/chat", json=payload, timeout=httpx.Timeout(600, connect=10)) as r:
            if r.status_code != 200:
                body = r.read().decode("utf-8", "replace")
                if "memory" in body.lower() or "alloc" in body.lower():
                    raise _OOM()
                raise RuntimeError(f"Ollama HTTP {r.status_code}: {body[:200]}")
            for line in r.iter_lines():
                if self.cancel.is_set():
                    raise _Cancelled()
                if not line:
                    continue
                data = json.loads(line)
                if data.get("error"):
                    if "memory" in data["error"].lower():
                        raise _OOM()
                    raise RuntimeError(data["error"])
                out.append(data.get("message", {}).get("content", ""))
                total = sum(len(x) for x in out)
                while total - shown >= 400:
                    shown += 400
                    self.progress("·")
                if data.get("done"):
                    break
        return "".join(out)


class _OOM(Exception):
    pass


class _Cancelled(Exception):
    pass


def _code_block(text: str, lang: str) -> Optional[str]:
    blocks = re.findall(rf"```{lang}\s*\n(.*?)```", text, re.S | re.I)
    if blocks:
        return max(blocks, key=len).strip()
    if lang == "html":
        m = re.search(r"```\s*\n(\s*<.*?)```", text, re.S)
        if m:
            return m.group(1).strip()
        if text.strip().startswith("<"):
            return text.strip()
    return None


# ─────────────────────────────────────────────────────────────────────────────
# Walidacja fragmentów
# ─────────────────────────────────────────────────────────────────────────────

# tematy sekcji: słowa w celu zadania → ślady istniejącego bloku (id/klasa/nagłówek)
SECTION_TOPICS = {
    r"faq|pytani": r"faq|pytani",
    r"kontakt|formularz": r"contact|kontakt",
    r"usług|oferta|oferty": r"service|usług|oferta",
    r"o mnie|o firmie|o nas|autor": r"about|o mnie|o firmie|o nas",
    r"portfolio|realizac|projekt": r"portfolio|realizac|projekt",
    r"proces|etap|krok": r"process|proces|krok",
    r"cennik|kalkulator|wycen": r"pricing|cennik|calculator|kalkulator",
    r"technolog|stack": r"tech|technolog",
    r"lokalizac|zasięg|region|miast": r"location|lokalizac|region|zasięg",
}


def duplicate_topic(goal: str, blocks: List["Block"]) -> Optional[str]:
    g = goal.lower()
    for goal_re, block_re in SECTION_TOPICS.items():
        if re.search(goal_re, g):
            for b in blocks:
                if re.search(block_re, f"{b.id} {b.classes} {b.heading}".lower()):
                    return b.key
    return None


PLACEHOLDER_RE = re.compile(r"lorem ipsum|\[(?:twoja|twój|nazwa|wpisz|tu )|tu wpisz|placeholder text|xxx-xxx", re.I)


CLAIM_RE = re.compile(r"\bl(?:i|ea)der\w*|najlepsz\w*|\bnr\.?\s*1\b|numer jeden|wiodąc\w*|jedyn\w+ w\b|"
                      r"najwyższ\w* jakoś\w*|gwarant\w* 100|zaszczytn\w*|renomowan\w*|nagradzan\w*|certyfikowan\w*", re.I)
NUMBER_RE = re.compile(r"\d+(?:[.,]\d+)?")


def fact_errors(old_words: List[str], new_words: List[str], page_text: str, max_new_words: Optional[int]) -> List[str]:
    """
    Model 7B ignoruje „nie wymyślaj faktów” — sprawdzamy to w kodzie:
    nowe liczby/lata muszą już być na stronie, bez nowych superlatywów, ograniczona ilość nowej prozy.
    """
    errs: List[str] = []
    added = list((Counter(new_words) - Counter(old_words)).elements())
    added_text = " ".join(added)
    page_numbers = set(NUMBER_RE.findall(page_text))
    invented = sorted({n for n in NUMBER_RE.findall(added_text) if n not in page_numbers})
    if invented:
        errs.append("nowe liczby/daty, których nie ma na stronie: " + ", ".join(invented[:5]) + " (nie wymyślaj faktów)")
    page_low = page_text.lower()
    claims = sorted({m.group(0).lower() for m in CLAIM_RE.finditer(added_text) if m.group(0).lower() not in page_low})
    if claims:
        errs.append("niepotwierdzone twierdzenia marketingowe: " + ", ".join(claims[:4]))
    if max_new_words is not None and len(added) > max_new_words:
        errs.append(f"za dużo nowego tekstu ({len(added)} słów) — przy ulepszaniu bloku dopisuj tylko krótkie etykiety")
    return errs


def _new_asset_errors(old: str, new: str, profile: "SiteProfile", page_ids: set) -> List[str]:
    errs: List[str] = []
    old_srcs = set(re.findall(r"<img[^>]+src=[\"']([^\"']+)", old, re.I))
    for src in set(re.findall(r"<img[^>]+src=[\"']([^\"']+)", new, re.I)) - old_srcs:
        if src.startswith(("http://", "https://", "//", "data:")) or not (profile.html.parent / src.split("?")[0]).is_file():
            errs.append(f"obraz „{src[:40]}” nie istnieje w projekcie (nie dodawaj nowych obrazów)")
    old_hrefs = set(re.findall(r'href="#([\w-]+)"', old))
    for anchor in set(re.findall(r'href="#([\w-]+)"', new)) - old_hrefs:
        if anchor not in page_ids:
            errs.append(f"link do nieistniejącej kotwicy #{anchor}")
    return errs


def tidy_new_markup(old: str, new: str) -> str:
    """Usuń typowe „śmieci” małych modeli: nowe aria-label na linkach/przyciskach z tekstem (nadpisują czytelną
    nazwę), wymyślone atrybuty data-fx-*, puste <span></span> bez klasy."""
    old_labels = set(re.findall(r'aria-label="([^"]*)"', old))

    def fix_tag(m: re.Match) -> str:
        tag = m.group(0)
        lab = re.search(r'\saria-label="([^"]*)"', tag)
        if lab and lab.group(1) not in old_labels:
            tag = tag.replace(lab.group(0), "")
        return tag
    new = re.sub(r"<(?:a|button)\b[^>]*>(?=[^<]*\w)", fix_tag, new)
    old_data = set(re.findall(r"\s(data-[\w-]+)=", old))
    for attr in set(re.findall(r"\s(data-fx-[\w-]+)=", new)) - old_data:
        new = re.sub(rf'\s{re.escape(attr)}="[^"]*"', "", new)
    new = re.sub(r"<span>\s*</span>\s?", "", new)
    return new


def validate_block(old: str, new: str, root_tag: str, root_id: str, profile: SiteProfile,
                   page_ids: Optional[set] = None) -> List[str]:
    errs: List[str] = _new_asset_errors(old, new, profile, page_ids or set())
    first = TAG_RE.search(_mask(new))
    if not first or first.group(2).lower() != root_tag or (root_id and _attrs(first.group(3)).get("id") != root_id):
        errs.append(f"zmieniony element główny (oczekiwano <{root_tag}{' id=' + root_id if root_id else ''}>)")
    o, n = inspect_html(old), inspect_html(new)
    if n.errors:
        errs.append("błędna struktura HTML: " + ", ".join(n.errors[:3]))
    missing_ids = [i for i in o.ids if i not in n.ids]
    if missing_ids:
        errs.append("usunięte id: " + ", ".join(missing_ids[:5]))
    lost_js = sorted((o.classes & profile.js_classes) - n.classes)
    if lost_js:
        errs.append("usunięte klasy używane przez JS: " + ", ".join(lost_js[:5]))
    lost_data = sorted(o.data_attrs - n.data_attrs)
    if lost_data:
        errs.append("usunięte atrybuty: " + ", ".join(lost_data[:5]))
    page_text = " ".join(inspect_html(profile.html.read_text(encoding="utf-8", errors="replace")).words)
    errs.extend(fact_errors(o.words, n.words, page_text, max_new_words=max(30, len(o.words) // 4)))
    old_words, new_words = Counter(o.words), Counter(n.words)
    kept = sum((old_words & new_words).values())
    if old_words and kept / sum(old_words.values()) < 0.97:
        errs.append(f"zmieniony tekst strony (zachowano {kept}/{sum(old_words.values())} słów)")
    for tag in ("script", "link", "style", "iframe", "form", "input", "textarea", "select"):
        if n.tags[tag] > o.tags[tag]:
            errs.append(f"dodano niedozwolony <{tag}>" + (" (formularz bez backendu nic nie wyśle)" if tag == "form" else ""))
    if len(new) < 0.8 * len(old):
        errs.append("fragment wyraźnie krótszy od oryginału (prawdopodobnie ucięty)")
    if re.search(r"\sstyle=\"", new) and new.count(' style="') > old.count(' style="'):
        errs.append("dodano style inline")
    if PLACEHOLDER_RE.search(" ".join(n.words)) and not PLACEHOLDER_RE.search(" ".join(o.words)):
        errs.append("zawiera placeholder / lorem ipsum")
    return errs


def validate_new_section(new: str, new_id: str, existing_ids: set, profile: Optional["SiteProfile"] = None) -> List[str]:
    errs: List[str] = _new_asset_errors("", new, profile, existing_ids | {new_id}) if profile else []
    n = inspect_html(new)
    first = TAG_RE.search(_mask(new))
    if not first or first.group(2).lower() != "section":
        errs.append("nowy fragment nie jest elementem <section>")
    if n.errors:
        errs.append("błędna struktura HTML: " + ", ".join(n.errors[:3]))
    dup = [i for i in n.ids if i in existing_ids]
    if dup:
        errs.append("zduplikowane id: " + ", ".join(dup[:5]))
    if new_id not in n.ids:
        errs.append(f"brak id=\"{new_id}\"")
    for tag in ("script", "link", "style", "iframe", "form"):
        if n.tags[tag]:
            errs.append(f"niedozwolony <{tag}>")
    if PLACEHOLDER_RE.search(" ".join(n.words)):
        errs.append("zawiera placeholder / lorem ipsum")
    if profile:
        page_text = " ".join(inspect_html(profile.html.read_text(encoding="utf-8", errors="replace")).words)
        errs.extend(fact_errors([], n.words, page_text, max_new_words=None))
    if len(n.words) < 8:
        errs.append("za mało treści")
    return errs


# ─────────────────────────────────────────────────────────────────────────────
# Orkiestracja
# ─────────────────────────────────────────────────────────────────────────────

@dataclass
class TaskResult:
    task: Dict[str, str]
    ok: bool
    detail: str
    delta: int = 0


class SiteImprover:
    """
    Użycie:
        SiteImprover(llm_service, "/ścieżka/projektu", emit=..., progress=...).run("rozbuduj tę stronę")
    emit(sender, text)  – komunikaty etapów; progress(str) – postęp generowania (kropki).
    """

    def __init__(self, llm: Any, root: Path | str, emit: Callable[[str, str], None] = None,
                 progress: Callable[[str], None] = None, cancel_event: Optional[threading.Event] = None,
                 reveal: Optional[Callable[[str, int], Any]] = None, html_file: Optional[str] = None):
        self.root = Path(root).resolve()
        self.emit = emit or (lambda s, t: print(f"[{s}] {t}"))
        self.progress = progress or (lambda c: print(c, end="", flush=True))
        self.cancel = cancel_event or threading.Event()
        self.reveal = reveal
        self.html_file = html_file
        self.llm = _LLM(llm, self.cancel, self.progress)
        self.backup = BackupSession(self.root)
        self.css_additions: List[str] = []
        self.fresh_classes: set = set()      # klasy występujące wyłącznie w nowo dodanych sekcjach

    # ── publiczne ────────────────────────────────────────────────────────────

    def run(self, request: str) -> str:
        t0 = time.time()
        results: List[TaskResult] = []
        try:
            profile = analyze_site(self.root, self.html_file)
        except FileNotFoundError as e:
            return f"❌ {e}"
        self.emit("STRONA", f"🔎 Analiza: {profile.html.relative_to(self.root)} — {len(profile.blocks)} bloków, "
                            f"{profile.framework}, CSS: {profile.css.name if profile.css else 'brak pliku'}, "
                            f"{len(profile.variables)} zmiennych CSS.")
        try:
            tasks = self._plan(profile, request)
            self.emit("STRONA", "🗺️ Plan:\n" + "\n".join(
                f"{i}. [{t['type']}] {t['target']}: {t['goal']}" for i, t in enumerate(tasks, 1)))
            for i, task in enumerate(tasks, 1):
                if self.cancel.is_set():
                    break
                self.progress(f"\n⚙️  {i}/{len(tasks)} {task['target']} ")
                res = self._run_task(profile, task)
                results.append(res)
                self.progress((" ✅" if res.ok else " ⏭") + f" {res.detail}\n")
                if res.ok:
                    profile = analyze_site(self.root, profile.html)   # pozycje bloków się przesunęły
            if self.css_additions and not self.cancel.is_set():
                self._write_css(profile)
            self._strip_unused_fx(profile)
            self._final_check(profile)
        except _Cancelled:
            self.emit("STRONA", "⏹ Przerwano — zapisane zostały tylko ukończone kroki.")
        except Exception as e:
            self.emit("SYSTEM", f"❌ Tryb ulepszania strony: {type(e).__name__}: {e}")
        return self._report(results, time.time() - t0, profile)

    # ── planowanie ───────────────────────────────────────────────────────────

    def _plan(self, profile: SiteProfile, request: str) -> List[Dict[str, str]]:
        tasks: List[Dict[str, str]] = []
        try:
            raw = self.llm.chat(SYSTEM_EDITOR.split(" Odpowiadasz")[0] + " Planujesz prace nad stroną.",
                                plan_prompt(profile, request), expected_out_tokens=700, temperature=0.2,
                                fmt=PLAN_SCHEMA)
            tasks = json.loads(raw).get("tasks", [])
        except _Cancelled:
            raise
        except Exception:
            tasks = []
        return self._sanitize_plan(profile, tasks, request)

    def _sanitize_plan(self, profile: SiteProfile, tasks: List[Dict[str, Any]], request: str) -> List[Dict[str, str]]:
        keys = {b.key: b for b in profile.blocks}
        wants_more = any(w in request.lower() for w in ("rozbuduj", "dodaj", "rozszerz", "więcej", "wiecej"))
        clean: List[Dict[str, str]] = []
        seen = set()
        for t in tasks if isinstance(tasks, list) else []:
            if not isinstance(t, dict):
                continue
            typ, target, goal = str(t.get("type", "")), str(t.get("target", "")).strip(), str(t.get("goal", "")).strip()
            if not goal:
                continue
            if target and not target.startswith("#") and f"#{target}" in keys:
                target = f"#{target}"
            if typ == "css":
                target = "global"
            elif target not in keys:
                continue
            if typ == "improve" and keys[target].size > MAX_BLOCK_CHARS:
                typ, goal = "css", f"{goal} (dopracowanie stylów bloku {target})"
                target = "global"
            if typ == "add_section":
                if not wants_more:
                    continue
                if re.search(r"opini|testimonial|recenzj|referencj|statystyk|liczb", goal, re.I) and not profile.has_testimonials:
                    continue
                if duplicate_topic(goal, profile.blocks):
                    continue
            sig = (typ, target)
            if sig in seen and typ != "add_section":
                continue
            seen.add(sig)
            clean.append({"type": typ, "target": target, "goal": goal})
        if not clean:
            clean = self._default_plan(profile, wants_more)
        # CSS globalnie na końcu, maksymalnie jedno takie zadanie
        css_tasks = [t for t in clean if t["type"] == "css"]
        other = [t for t in clean if t["type"] != "css"]
        if css_tasks:
            merged = {"type": "css", "target": "global", "goal": " ".join(dict.fromkeys(t["goal"] for t in css_tasks))[:400]}
            other.append(merged)
        return other[:MAX_TASKS]

    def _default_plan(self, profile: SiteProfile, wants_more: bool) -> List[Dict[str, str]]:
        plan: List[Dict[str, str]] = []
        fitting = [b for b in profile.blocks if 600 < b.size <= MAX_BLOCK_CHARS]
        hero = next((b for b in fitting if re.search(r"hero|banner|intro|home", b.key + b.classes, re.I)), None)
        order = ([hero] if hero else []) + sorted((b for b in fitting if b is not hero), key=lambda b: -b.size)
        for b in order[:3]:
            plan.append({"type": "improve", "target": b.key,
                         "goal": "Nadaj blokowi profesjonalny wygląd: czytelna hierarchia nagłówków, równe odstępy, "
                                 "karty z subtelnym cieniem i stanem hover, lepsza responsywność."})
        plan.append({"type": "css", "target": "global",
                     "goal": "Dopracuj przyciski, karty, linki i pola formularzy: przejścia, hover/focus-visible, "
                             "spójne cienie i zaokrąglenia."})
        return plan

    # ── wykonanie ────────────────────────────────────────────────────────────

    def _run_task(self, profile: SiteProfile, task: Dict[str, str]) -> TaskResult:
        try:
            if task["type"] == "improve":
                return self._improve_block(profile, task)
            if task["type"] == "add_section":
                return self._add_section(profile, task)
            return self._css_task(profile, task)
        except _Cancelled:
            raise
        except Exception as e:
            return TaskResult(task, False, f"błąd: {type(e).__name__}: {str(e)[:120]}")

    def _ask_html(self, prompt: str, size_hint: int) -> str:
        return self.llm.chat(SYSTEM_EDITOR, prompt, expected_out_tokens=min(6000, _est_tokens("x" * size_hint) * 2 + 600))

    def _improve_block(self, profile: SiteProfile, task: Dict[str, str]) -> TaskResult:
        src = profile.html.read_text(encoding="utf-8")
        block = find_block(src, task["target"])
        if not block:
            return TaskResult(task, False, "nie znaleziono bloku")
        old = src[block.start:block.end]
        tailwind = profile.framework.startswith("Tailwind")
        errs: List[str] = []
        for attempt in (1, 2):
            prompt = improve_prompt(profile, old, task["goal"], tailwind)
            if errs:
                prompt += "\n\nPOPRZEDNIA WERSJA ZOSTAŁA ODRZUCONA, bo: " + "; ".join(errs) + ". Popraw to."
            answer = self._ask_html(prompt, len(old))
            new = _code_block(answer, "html")
            if not new:
                errs = ["brak bloku ```html w odpowiedzi"]
                continue
            new = tidy_new_markup(old, new)
            errs = validate_block(old, new, block.tag, block.id, profile, set(inspect_html(src).ids))
            if not errs:
                css = _code_block(answer, "css")
                self._apply(profile.html, src, block.start, block.end, new)
                if css:
                    self._queue_css(css, profile, extra_classes=inspect_html(new).classes)
                return TaskResult(task, True, f"{profile.html.name}: blok {task['target']}", len(new) - len(old))
        return TaskResult(task, False, "odrzucono: " + "; ".join(errs[:2]))

    def _add_section(self, profile: SiteProfile, task: Dict[str, str]) -> TaskResult:
        src = profile.html.read_text(encoding="utf-8")
        anchor = find_block(src, task["target"])
        if not anchor:
            return TaskResult(task, False, "nie znaleziono bloku docelowego")
        existing_ids = set(inspect_html(src).ids)
        base = "fx-" + (re.sub(r"[^a-z0-9]+", "-", task["goal"].lower()[:24]).strip("-") or "sekcja")
        new_id, n = base, 2
        while new_id in existing_ids:
            new_id, n = f"{base}-{n}", n + 1
        ref = next((b for b in profile.blocks if b.tag == "section" and 800 < b.size < 6000), anchor)
        reference = src[ref.start:ref.end][:3500]
        page_text = " ".join(inspect_html(src[anchor.start:anchor.end]).words)[:1500] + " … " + \
            " ".join(inspect_html(src).words)[:2500]
        tailwind = profile.framework.startswith("Tailwind")
        errs: List[str] = []
        for attempt in (1, 2):
            prompt = add_section_prompt(profile, reference, task["goal"], new_id, page_text, tailwind)
            if errs:
                prompt += "\n\nPOPRZEDNIA WERSJA ZOSTAŁA ODRZUCONA, bo: " + "; ".join(errs) + ". Popraw to."
            answer = self._ask_html(prompt, 3000)
            new = _code_block(answer, "html")
            if not new:
                errs = ["brak bloku ```html w odpowiedzi"]
                continue
            new = tidy_new_markup("", new)
            errs = validate_new_section(new, new_id, existing_ids, profile)
            if not errs:
                indent = re.search(r"([ \t]*)$", src[:anchor.start]).group(1)
                insertion = "\n\n" + indent + ("\n" + indent).join(new.splitlines())
                self._apply(profile.html, src, anchor.end, anchor.end, insertion)
                self.fresh_classes |= inspect_html(new).classes - profile.known_classes
                css = _code_block(answer, "css")
                if css:
                    self._queue_css(css, profile, extra_classes=inspect_html(new).classes)
                return TaskResult(task, True, f"{profile.html.name}: nowa sekcja #{new_id} po {task['target']}",
                                  len(insertion))
        return TaskResult(task, False, "odrzucono: " + "; ".join(errs[:2]))

    def _css_task(self, profile: SiteProfile, task: Dict[str, str]) -> TaskResult:
        css_src = profile.css.read_text(encoding="utf-8") if profile.css else \
            "\n".join(re.findall(r"<style[^>]*>(.*?)</style>", profile.html.read_text(encoding="utf-8"), re.S))
        wanted = re.compile(r"btn|button|card|nav|link|hero|section|title|form|input|textarea|badge|tag|footer|header|cta|faq"
                            + (r"|^[a-z0-9]+$|^[.#]?[\w-]+(?: [a-z0-9]+)?$" if profile.restyle else ""), re.I)
        selectors: List[str] = []
        for sel, _ in css_rules(css_src):
            if ":" in sel or "," in sel or len(sel) > 50 or not wanted.search(sel):
                continue
            if sel not in selectors:
                selectors.append(sel)
            if len(selectors) >= 70:
                break
        if not selectors:
            return TaskResult(task, False, "brak komponentów CSS do dopracowania")
        answer = self.llm.chat(SYSTEM_EDITOR, css_prompt(profile, selectors, task["goal"]), expected_out_tokens=1600)
        css = _code_block(answer, "css") or (answer if "{" in answer and "<" not in answer else "")
        before = len(self.css_additions)
        notes = self._queue_css(css, profile)
        if len(self.css_additions) == before:
            return TaskResult(task, False, "odrzucono CSS" + (f": {notes[0]}" if notes else ""))
        return TaskResult(task, True, f"{profile.css.name if profile.css else 'style'}: dopisane reguły CSS",
                          len(self.css_additions[-1]))

    # ── zapis ────────────────────────────────────────────────────────────────

    def _queue_css(self, css: str, profile: SiteProfile, extra_classes: Optional[set] = None) -> List[str]:
        known = set(profile.known_classes) | set(extra_classes or ())
        clean, notes = sanitize_css(css or "", known, self.fresh_classes, restyle=profile.restyle)
        if clean and len(clean) < 12000:
            self.css_additions.append(clean)
        return notes

    def _apply(self, path: Path, src: str, start: int, end: int, replacement: str):
        self.backup.save(path)
        _atomic_write(path, src[:start] + replacement + src[end:])

    def _write_css(self, profile: SiteProfile):
        stamp = datetime.now().strftime("%Y-%m-%d %H:%M")
        block = (f"\n\n/* ==========================================================================\n"
                 f"   F.R.I.D.A.Y. — ulepszenia wyglądu ({stamp})\n"
                 f"   ========================================================================== */\n"
                 + "\n\n".join(self.css_additions) + "\n")
        if profile.css:
            self.backup.save(profile.css)
            _atomic_write(profile.css, profile.css.read_text(encoding="utf-8").rstrip() + block)
        else:
            src = profile.html.read_text(encoding="utf-8")
            if "</head>" in src:
                self.backup.save(profile.html)
                _atomic_write(profile.html, src.replace("</head>", f"<style id=\"friday-improvements\">{block}</style>\n</head>", 1))

    def _strip_unused_fx(self, profile: SiteProfile):
        """Klasy fx-* dopisane przez model, dla których nie powstała żadna reguła CSS — usuń (szum w HTML)."""
        rel = str(profile.html.relative_to(self.root))
        if rel not in self.backup.files:
            return
        src = profile.html.read_text(encoding="utf-8")
        original = (self.backup.dir / rel).read_text(encoding="utf-8")
        css_text = (profile.css.read_text(encoding="utf-8") if profile.css else "") + \
            "\n".join(re.findall(r"<style[^>]*>(.*?)</style>", src, re.S))
        styled = set(re.findall(r"\.(fx-[\w-]+)", css_text))
        preexisting = set(re.findall(r"\b(fx-[\w-]+)\b", original))

        def clean_attr(m: re.Match) -> str:
            classes = [c for c in m.group(2).split()
                       if not (c.startswith("fx-") and c not in styled and c not in preexisting)]
            return f'{m.group(1)}"{" ".join(classes)}"'
        cleaned = re.sub(r'(\sclass=)"([^"]*)"', clean_attr, src)
        cleaned = cleaned.replace(' class=""', "")
        if cleaned != src:
            _atomic_write(profile.html, cleaned)

    def _final_check(self, profile: SiteProfile):
        """Cały plik po zmianach musi mieć poprawną strukturę — inaczej przywracamy kopię."""
        if not self.backup.files:
            return
        rel = str(profile.html.relative_to(self.root))
        if rel in self.backup.files:
            errs = inspect_html(profile.html.read_text(encoding="utf-8")).errors
            orig_errs = inspect_html((self.backup.dir / rel).read_text(encoding="utf-8")).errors
            if len(errs) > len(orig_errs):
                shutil.copy2(self.backup.dir / rel, profile.html)
                self.emit("SYSTEM", f"⚠️ Po zmianach {rel} miał błędy struktury ({errs[0]}) — przywrócono oryginał.")
        if profile.css and str(profile.css.relative_to(self.root)) in self.backup.files:
            if not css_balanced(profile.css.read_text(encoding="utf-8")):
                shutil.copy2(self.backup.dir / str(profile.css.relative_to(self.root)), profile.css)
                self.emit("SYSTEM", "⚠️ Arkusz CSS po zmianach był niepoprawny — przywrócono oryginał.")

    def _report(self, results: List[TaskResult], seconds: float, profile: SiteProfile) -> str:
        done = [r for r in results if r.ok]
        lines = [f"Tryb ulepszania strony — {len(done)}/{len(results)} zadań wykonanych ({seconds / 60:.1f} min)."]
        for r in results:
            mark = "✅" if r.ok else "⏭"
            delta = f" ({r.delta:+,} znaków)".replace(",", " ") if r.ok and r.delta else ""
            lines.append(f"{mark} {r.task['goal'][:90]} → {r.detail}{delta}")
        if self.backup.files:
            lines.append(f"💾 Kopia oryginałów: {self.backup.dir}")
            lines.append("↩️  Cofnięcie wszystkich zmian: /cofnij")
            if self.reveal:
                try:
                    self.reveal(str(profile.html), 1)
                except Exception:
                    pass
        else:
            lines.append("Nie zmieniono żadnego pliku.")
        return "\n".join(lines)
