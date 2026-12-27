#!/usr/bin/env python3
"""
F.R.I.D.A.Y. personal phone book — phonebook.py

The user's OWN numbers: contacts imported from a vCard export (.vcf) and numbers they tag themselves
("zapamiętaj 600 123 456 jako kurier", "zablokuj 512 345 678 — oszuści"). Kept only on this computer
(~/.local/share/friday/ksiazka_numerow.json, mode 0600). A number found here is answered locally:
it is never sent to opinion sites, so the user's contacts do not leak.
"""
from __future__ import annotations

import json
import os
import re
import tempfile
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

DEFAULT_PATH = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share")) / "friday" / "ksiazka_numerow.json"
TAGS = {
    "kontakt": "👤", "zaufany": "✅", "firma": "🏢", "kurier": "📦", "spam": "🚫", "telemarketing": "📢",
    "oszustwo": "⛔", "zablokowany": "⛔",
}
BLOCKING = {"spam", "telemarketing", "oszustwo", "zablokowany"}
TAG_WORDS = {
    "oszust": "oszustwo", "oszuści": "oszustwo", "oszusci": "oszustwo", "scam": "oszustwo", "naciągacz": "oszustwo",
    "spam": "spam", "telemarketing": "telemarketing", "reklama": "telemarketing", "zablokuj": "zablokowany",
    "zablokowany": "zablokowany", "zaufany": "zaufany", "firma": "firma", "kurier": "kurier", "kontakt": "kontakt",
}
NUM = r"(\+?\d[\d\s().-]{5,18}\d)"


def _path() -> Path:
    return Path(os.environ.get("FRIDAY_PHONEBOOK") or DEFAULT_PATH)


def normalize(raw: str, region: str = "PL") -> Optional[str]:
    try:
        import phonenumbers
        n = phonenumbers.parse(raw, region)
        if phonenumbers.is_possible_number(n):
            return phonenumbers.format_number(n, phonenumbers.PhoneNumberFormat.E164)
    except Exception:
        pass
    return None


def load() -> Dict[str, Dict[str, Any]]:
    try:
        data = json.loads(_path().read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _save(book: Dict[str, Dict[str, Any]]) -> None:
    p = _path()
    p.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(p.parent), prefix=".ksiazka-")
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(book, f, ensure_ascii=False, indent=1, sort_keys=True)
    os.chmod(tmp, 0o600)
    os.replace(tmp, p)                                   # atomic: a crash never leaves half a phone book


def get(raw: str) -> Optional[Dict[str, Any]]:
    e164 = normalize(raw)
    if not e164:
        return None
    entry = load().get(e164)
    return {"e164": e164, **entry} if entry else None


def add(raw: str, name: str = "", tag: str = "kontakt", note: str = "", source: str = "ręcznie") -> Dict[str, Any]:
    e164 = normalize(raw)
    if not e164:
        return {"ok": False, "error": f"„{raw}” nie wygląda na numer telefonu."}
    tag = tag if tag in TAGS else "kontakt"
    book = load()
    old = book.get(e164, {})
    book[e164] = {"name": (name or old.get("name", "")).strip()[:120], "tag": tag, "note": (note or old.get("note", ""))[:300],
                  "source": source, "added": old.get("added") or time.strftime("%Y-%m-%d"), "updated": time.strftime("%Y-%m-%d")}
    _save(book)
    return {"ok": True, "e164": e164, "entry": book[e164], "updated": bool(old)}


def remove(raw: str) -> Dict[str, Any]:
    e164 = normalize(raw)
    book = load()
    if not e164 or e164 not in book:
        return {"ok": False, "error": "Tego numeru nie ma w Twojej książce."}
    gone = book.pop(e164)
    _save(book)
    return {"ok": True, "e164": e164, "entry": gone}


def _unfold(text: str) -> List[str]:
    """vCard lines with RFC 6350 folding and quoted-printable soft breaks joined."""
    text = text.replace("\r\n", "\n")
    text = re.sub(r"\n[ \t]", "", text)                  # folded continuation lines
    text = re.sub(r"=\n", "", text)                      # quoted-printable soft line breaks
    return text.split("\n")


def _qp(value: str, params: str) -> str:
    if "QUOTED-PRINTABLE" in params.upper():
        import quopri
        return quopri.decodestring(value.encode("latin-1", "replace")).decode("utf-8", "replace")
    return value


def parse_vcard(text: str) -> List[Dict[str, Any]]:
    cards, cur = [], None
    for line in _unfold(text):
        up = line.upper()
        if up.startswith("BEGIN:VCARD"):
            cur = {"name": "", "numbers": []}
        elif up.startswith("END:VCARD") and cur is not None:
            cards.append(cur)
            cur = None
        elif cur is not None and ":" in line:
            key, value = line.split(":", 1)
            prop, _, params = key.partition(";")
            prop = prop.split(".")[-1].upper()           # "item1.TEL" → "TEL"
            if prop == "FN":
                cur["name"] = _qp(value, params).strip()
            elif prop == "N" and not cur["name"]:
                parts = [p for p in _qp(value, params).split(";") if p]
                cur["name"] = " ".join(reversed(parts[:2])).strip()
            elif prop == "TEL":
                cur["numbers"].append(re.sub(r"^tel:", "", value.strip(), flags=re.I))
            elif prop == "ORG" and not cur["name"]:
                cur["name"] = _qp(value, params).replace(";", " ").strip()
    return cards


def import_vcard(path: str, max_bytes: int = 20_000_000) -> Dict[str, Any]:
    p = Path(os.path.expanduser(path or "")).resolve()
    if p.suffix.lower() not in (".vcf", ".vcard"):
        return {"ok": False, "error": "Podaj plik kontaktów .vcf (eksport z telefonu lub Google Kontakty)."}
    try:
        if p.stat().st_size > max_bytes:
            return {"ok": False, "error": "Plik jest za duży jak na listę kontaktów."}
        text = p.read_bytes().decode("utf-8", "replace")
    except OSError:
        return {"ok": False, "error": f"Nie mogę odczytać pliku {p}."}
    book = load()
    added = updated = skipped = 0
    for card in parse_vcard(text):
        for raw in card["numbers"]:
            e164 = normalize(raw)
            if not e164:
                skipped += 1
                continue
            old = book.get(e164)
            if old and old.get("tag") in BLOCKING:       # the user's own block decision wins over a contact entry
                skipped += 1
                continue
            book[e164] = {"name": card["name"][:120] or (old or {}).get("name", ""), "tag": (old or {}).get("tag", "kontakt"),
                          "note": (old or {}).get("note", ""), "source": f"vcard:{p.name}",
                          "added": (old or {}).get("added") or time.strftime("%Y-%m-%d"), "updated": time.strftime("%Y-%m-%d")}
            updated += bool(old)
            added += not old
    _save(book)
    return {"ok": True, "added": added, "updated": updated, "skipped": skipped, "total": len(book)}


def describe(entry: Dict[str, Any]) -> str:
    icon = TAGS.get(entry.get("tag", ""), "📒")
    name = entry.get("name") or "bez nazwy"
    line = f"{icon} W Twojej książce: {name} ({entry.get('tag', 'kontakt')})"
    if entry.get("note"):
        line += f" — {entry['note']}"
    if entry.get("tag") in BLOCKING:
        line += ". Sam oznaczyłeś ten numer — nie odbieraj."
    return line


def list_text(tag: str = "") -> str:
    book = load()
    rows = [(e, v) for e, v in book.items() if not tag or v.get("tag") == tag or (tag == "zablokowane" and v.get("tag") in BLOCKING)]
    if not rows:
        return "📒 Twoja książka numerów jest pusta." if not tag else f"📒 Brak numerów z oznaczeniem „{tag}”."
    rows.sort(key=lambda r: (r[1].get("tag") not in BLOCKING, (r[1].get("name") or "").lower()))
    out = [f"📒 Twoja książka numerów: {len(rows)}" + (f" (filtr: {tag})" if tag else "")]
    for e164, v in rows[:60]:
        out.append(f"  {TAGS.get(v.get('tag'), '📒')} {e164}  {v.get('name') or '—'}" + (f" — {v['note']}" if v.get("note") else ""))
    if len(rows) > 60:
        out.append(f"  … i {len(rows) - 60} więcej")
    return "\n".join(out)


def _fold_word(text: str) -> str:
    return (text or "").strip(" .,!").lower()


def _tag_from(text: str) -> str:
    t = text.lower()
    for word, tag in TAG_WORDS.items():
        if re.search(rf"\b{re.escape(word)}", t):
            return tag
    return ""


def phonebook_intent(text: str) -> Optional[Dict[str, Any]]:
    """'zapamiętaj 600 123 456 jako kurier InPost', 'zablokuj numer 512… — oszuści', 'usuń 600… z książki',
    'pokaż moją książkę numerów', 'jakie numery zablokowałem', 'zaimportuj kontakty z ~/Pobrane/kontakty.vcf'."""
    t = (text or "").strip()
    low = t.lower()
    m = re.search(r"(?i)\b(zaimportuj|importuj|wczytaj|dodaj)\b.{0,40}\b(kontakt\w*|vcard|vcf|książk\w*)\b.{0,20}?((?:~|/)\S+\.vcf)", t)
    if m:
        return {"action": "import", "path": m.group(3)}
    if re.search(r"(?i)\b(pokaż|pokaz|wyświetl|wyswietl|lista|jakie|co mam w)\b.{0,30}\b(książk\w*|ksiazk\w*|zablokowa\w*|zapisan\w* numer\w*)", t) \
            and not re.search(NUM, t):
        return {"action": "list", "tag": "zablokowane" if "zablok" in low else ""}
    num = re.search(NUM, t)
    if not num:
        return None
    rest = (t[:num.start()] + " " + t[num.end():]).strip()
    if re.search(r"(?i)\b(usuń|usun|wykreśl|wykresl|skasuj|wyrzuć|wyrzuc|odblokuj)\b", rest) and \
            re.search(r"(?i)książk|ksiazk|kontakt|zablokowan|odblokuj", rest):
        return {"action": "remove", "number": num.group(1)}
    if re.search(r"(?i)\b(zablokuj|oznacz|to (są |jest )?(oszu|spam|telemarket))", rest):
        tag = _tag_from(rest) or "zablokowany"
        if tag not in BLOCKING and not re.search(r"(?i)\boznacz", rest):
            tag = "zablokowany"
        parts = re.split(r"(?i)\bjako\b|\bbo\b|\s[—–-]\s|:", rest, maxsplit=1)
        note = parts[1].strip(" .,") if len(parts) > 1 else ""
        if _fold_word(note) in TAG_WORDS or _fold_word(note) in TAGS:
            note = ""                                     # "oznacz … jako spam": the tag already says it
        return {"action": "add", "number": num.group(1), "tag": tag, "name": "", "note": note[:200]}
    m = re.search(r"(?i)\b(zapamiętaj|zapamietaj|zapisz|dodaj)\b", rest)
    if m:
        after = re.split(r"(?i)\bjako\b|\bto\b|—|:", rest, maxsplit=1)
        name = after[1].strip(" .") if len(after) > 1 else ""
        name = re.sub(r"(?i)\b(do (mojej )?(książki|ksiazki)( numerów| telefonicznej)?|do kontaktów)\b", "", name).strip(" .,")
        if not name:                                     # "dodaj mamę do kontaktów: 604…" — the name sits before "do kontaktów"
            m2 = re.search(r"(?i)\b(?:zapamiętaj|zapamietaj|zapisz|dodaj)\s+(?:numer\w*\s+)?(.+?)\s*(?:\bdo\s+(?:moich\s+)?"
                           r"(?:kontaktów|kontaktow|książki|ksiazki)\w*|:|$)", rest)
            cand = (m2.group(1) if m2 else "").strip(" .,:")
            if cand and not re.fullmatch(r"(?i)(numer\w*|nr|ten|to|go|mi)", cand):
                name = cand
        return {"action": "add", "number": num.group(1), "tag": _tag_from(name) or "kontakt", "name": name, "note": ""}
    return None


def handle(req: Dict[str, Any]) -> str:
    a = req.get("action")
    if a == "list":
        return list_text(req.get("tag", ""))
    if a == "import":
        r = import_vcard(req.get("path", ""))
        if not r["ok"]:
            return "❌ " + r["error"]
        return (f"📒 Zaimportowano kontakty: {r['added']} nowych, {r['updated']} zaktualizowanych"
                + (f", pominięto {r['skipped']}" if r["skipped"] else "") + f". Razem w książce: {r['total']}.")
    if a == "remove":
        r = remove(req.get("number", ""))
        return f"🗑 Usunęłam {r['e164']} ({r['entry'].get('name') or r['entry'].get('tag')}) z Twojej książki." if r["ok"] else "❌ " + r["error"]
    if a == "add":
        r = add(req.get("number", ""), req.get("name", ""), req.get("tag", "kontakt"), req.get("note", ""))
        if not r["ok"]:
            return "❌ " + r["error"]
        e = r["entry"]
        what = f"{TAGS.get(e['tag'], '📒')} {e['name'] or e['tag']}" + (f" — {e['note']}" if e["note"] else "")
        return (f"📒 {'Zaktualizowałam' if r['updated'] else 'Zapisałam'} {r['e164']}: {what}. "
                + ("Przy sprawdzaniu tego numeru od razu powiem, że go zablokowałeś." if e["tag"] in BLOCKING else
                   "Przy sprawdzaniu tego numeru powiem, kto to — bez wysyłania go do serwisów z opiniami."))
    return "❌ Nie rozumiem polecenia książki numerów."
