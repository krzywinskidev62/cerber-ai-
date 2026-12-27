#!/usr/bin/env python3
"""
F.R.I.D.A.Y. code folder — code_workspace.py

Where generated code goes (setting `workspace.code_dir`, default ~/Dokumenty/FRIDAY Projekty):
  • the chat window / the systemd service start with it as the working directory (the terminal client keeps the
    directory it was started in — there the user works on a specific project);
  • every NEW website gets its own sub-folder named after the request ("strona dla hydraulika Kowalskiego" →
    hydraulika-kowalskiego), so projects never mix;
  • "rozbuduj / popraw stronę" right after a restart continues in the most recently changed project;
  • /agent results go to <code_dir>/agenci.
FRIDAY_CODE_DIR overrides the setting (the test suite points it at a temp dir).
"""
from __future__ import annotations

import os
import re
import subprocess
import time
import unicodedata
from pathlib import Path
from typing import Any, Optional

AGENTS_SUBDIR = "agenci"
EDIT_RE = re.compile(r"(?i)\b(rozbuduj\w*|popraw\w*|zmień|zmien|dodaj|napraw\w*|ulepsz\w*|edytuj|zmodyfikuj|przerób|przerob)\b")
NAME_RE = re.compile(r"(?i)\b(?:dla|o\s+nazwie|nazwa|firmy|marki|pod\s+nazwą|pod\s+nazwa)\s+[„\"']?"
                     r"([\wąćęłńóśźżĄĆĘŁŃÓŚŹŻ.&-]+(?:\s+[A-ZĄĆĘŁŃÓŚŹŻ][\wąćęłńóśźż.&-]+){0,3})")
STOP = {"firmy", "mojej", "mojego", "nas", "mnie", "klienta", "strony", "www", "i", "a", "z", "w", "na"}


def _documents() -> Path:
    try:
        out = subprocess.run(["xdg-user-dir", "DOCUMENTS"], capture_output=True, text=True, timeout=3).stdout.strip()
        if out and Path(out).is_dir() and Path(out) != Path.home():
            return Path(out)
    except (OSError, subprocess.SubprocessError):
        pass
    return Path.home() / "Dokumenty"


def code_dir(config: Any = None) -> Path:
    env = os.environ.get("FRIDAY_CODE_DIR")
    if env:
        return Path(env).expanduser()
    section = getattr(config, "workspace", None)
    value = str(getattr(section, "code_dir", "") or "").strip() if section is not None else ""
    return Path(value).expanduser() if value else _documents() / "FRIDAY Projekty"


def ensure(path: Path) -> Optional[Path]:
    try:
        path.mkdir(parents=True, exist_ok=True)
        return path
    except OSError:
        return None


def slug(text: str, limit: int = 40) -> str:
    norm = unicodedata.normalize("NFKD", text.replace("ł", "l").replace("Ł", "L"))
    ascii_text = "".join(c for c in norm if not unicodedata.combining(c)).lower()
    words = [w for w in re.findall(r"[a-z0-9]+", ascii_text) if w not in STOP]
    return "-".join(words)[:limit].strip("-")


def project_name(query: str) -> str:
    """'zrób stronę dla hydraulika Kowalskiego' → 'hydraulika-kowalskiego'; 'stronę www firmy krzywinskidev.pl' →
    'krzywinskidev-pl'; nothing recognisable → 'strona-RRRRMMDD-GGMM'."""
    m = NAME_RE.search(query or "")
    name = slug(m.group(1)) if m else ""
    return name or f"strona-{time.strftime('%Y%m%d-%H%M')}"


def new_project_dir(base: Path, query: str) -> Path:
    """A fresh sub-folder for a new website; never reuses (and so never overwrites) an existing one."""
    name = project_name(query)
    target = base / name
    n = 2
    while target.exists() and any(target.iterdir()):
        target = base / f"{name}-{n}"
        n += 1
    return target


def latest_project(base: Path) -> Optional[Path]:
    """The most recently changed project folder (with files), skipping the /agent results folder."""
    best, best_t = None, 0.0
    try:
        for d in base.iterdir():
            if not d.is_dir() or d.name == AGENTS_SUBDIR or d.name.startswith("."):
                continue
            newest = max((f.stat().st_mtime for f in d.rglob("*") if f.is_file()), default=0.0)
            if newest > best_t:
                best, best_t = d, newest
    except OSError:
        return None
    return best


def is_inside(path: Path, base: Path) -> bool:
    try:
        Path(path).resolve().relative_to(Path(base).resolve())
        return True
    except (ValueError, OSError):
        return False
