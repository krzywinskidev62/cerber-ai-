#!/usr/bin/env python3
"""
F.R.I.D.A.Y. offline numbering registers — numbering.py

Who was ASSIGNED a number block, from the regulators' open data built by tools/build_numbering.py:
Poland (UKE: every block, incl. area, VoIP, 70x/80x services, M2M, and blocks still held by UKE = unassigned) and
Germany (Bundesnetzagentur: mobile blocks). A number keeps its prefix when ported to another network, so the
register names the original holder — callers are always told so.
"""
from __future__ import annotations

import json
import subprocess
import sys
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, Optional

ROOT = Path(__file__).resolve().parent
DATA = ROOT / "resources" / "numbering"
RESERVE = "Rezerwa"                       # "Rezerwa regulacyjna / techniczna / Prezesa UKE" = not given to anyone


@lru_cache(maxsize=4)
def _load(cc: str) -> Optional[Dict[str, Any]]:
    path = DATA / f"{cc}.json"
    if not path.exists():
        return None
    return json.loads(path.read_text(encoding="utf-8"))


def reload() -> None:
    _load.cache_clear()


def lookup(e164: str) -> Optional[Dict[str, Any]]:
    """{operator, kind, note, unassigned, prefix, source, built} or None when no register covers the number."""
    import phonenumbers
    try:
        num = phonenumbers.parse(e164, None)
    except phonenumbers.NumberParseException:
        return None
    nsn = phonenumbers.national_significant_number(num)
    if num.country_code == 48:
        reg = _load("pl")
        if not reg:
            return None
        hit, prefix = reg["exact"].get(nsn), nsn
        if hit is None:
            for n in range(min(len(nsn), 9), 1, -1):
                hit = reg["prefixes"].get(nsn[:n])
                if hit is not None:
                    prefix = nsn[:n]
                    break
        if hit is None:
            return {"operator": "", "kind": "", "note": "", "unassigned": True, "prefix": "", "missing": True,
                    "source": reg["source"], "built": reg["built"]}
        op = reg["operators"][hit[0]]
        return {"operator": op, "kind": reg["kinds"][hit[1]], "note": reg["notes"][hit[2]], "prefix": prefix,
                "unassigned": op.startswith(RESERVE), "missing": False, "source": reg["source"], "built": reg["built"]}
    if num.country_code == 49:
        reg = _load("de")
        if not reg:
            return None
        for n in range(min(len(nsn), 6), 2, -1):
            op = reg["mobile_blocks"].get(nsn[:n])
            if op:
                return {"operator": op, "kind": "komórkowy", "note": "", "prefix": nsn[:n], "unassigned": False,
                        "missing": False, "source": reg["source"], "built": reg["built"]}
        return None
    return None


def describe(e164: str) -> str:
    """One line for the chat ('' when no register covers the number)."""
    r = lookup(e164)
    if not r:
        return ""
    src = "UKE" if "UKE" in r["source"] else "Bundesnetzagentur"
    if r.get("missing"):
        return (f"⚠ Numeru nie ma w rejestrze {src} ({r['built']}) — taki numer nie został nikomu przydzielony; "
                "jeśli ktoś z niego dzwoni, numer jest najpewniej sfałszowany (spoofing).")
    if r["unassigned"]:
        return (f"⚠ Rejestr {src}: blok {r['prefix']}… to „{r['operator']}” — numer NIEPRZYDZIELONY; "
                "połączenie z niego to prawie na pewno podszywanie się (spoofing).")
    extra = f", {r['note']}" if r["note"] else ""
    return (f"🏛 Rejestr {src} ({r['built']}): blok {r['prefix']}… — {r['operator']} ({r['kind']}{extra}); "
            "numer mógł zostać przeniesiony do innej sieci.")


def update(timeout: int = 300) -> Dict[str, Any]:
    """Re-download the registers: a separate process that may reach only UKE and Bundesnetzagentur."""
    script = str(ROOT / "tools" / "build_numbering.py")
    try:
        r = subprocess.run([sys.executable, "-I", script, "--download"], capture_output=True, text=True,
                           timeout=timeout, cwd=str(ROOT))
        out = json.loads((r.stdout or "").strip().splitlines()[-1])
    except (OSError, subprocess.SubprocessError, ValueError, IndexError) as e:
        return {"ok": False, "error": f"Nie udało się pobrać rejestrów ({type(e).__name__})."}
    reload()
    return {"ok": True, **out}


if __name__ == "__main__":
    print(describe(sys.argv[1] if len(sys.argv) > 1 else "+48221234567"))
