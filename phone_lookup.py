#!/usr/bin/env python3
"""
F.R.I.D.A.Y. phone number lookup — phone_lookup.py
PhoneInfoga (github.com/sundowndev/phoneinfoga, GPL-3.0) + libphonenumber (Python `phonenumbers`), fully offline:

  • libphonenumber — validity, number type (mobile / landline / toll-free / premium …), region or city, the operator
    that was originally assigned the number range, time zone, all formats
  • PhoneInfoga    — scanners `local` (formats, country) and `googlesearch` (ready-made search links: reputation /
    spam reports, social media, disposable-SMS sites). The links are only generated, F.R.I.D.A.Y. never opens them.

F.R.I.D.A.Y. is offline by the user's decision (offline_guard). PhoneInfoga is a separate Go program that offline_guard
cannot police, so: the online scanners (numverify, ovh, googlecse) are always disabled, it runs inside an empty
network namespace (`unshare -rn` — no network devices at all), in an empty working dir with a clean environment
(no API keys, no .env), and only a binary whose SHA-256 matches the verified v2.11.0 release is executed.
"""
from __future__ import annotations

import hashlib
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Optional

try:
    import phonenumbers
    from phonenumbers import carrier as _carrier, geocoder as _geocoder, timezone as _timezone
except ImportError:          # pragma: no cover — in requirements
    phonenumbers = None  # type: ignore

# sha256 of the `phoneinfoga` binary from phoneinfoga_Linux_x86_64.tar.gz v2.11.0 (tarball checked against the
# release's phoneinfoga_checksums.txt on 2026-11-15). A different binary is refused until this list is updated.
TRUSTED_SHA256 = {"faaeb80bff24eaffe64df4cc37ade6c5a8cf92a76498da08a85bf09f122d3955": "2.11.0"}
ONLINE_SCANNERS = ("numverify", "ovh", "googlecse")
DEFAULT_REGION = "PL"

TYPE_PL = {0: "stacjonarny", 1: "komórkowy", 2: "stacjonarny lub komórkowy", 3: "bezpłatna infolinia",
           4: "płatny (podwyższona opłata — uwaga na oszustwa)", 5: "o współdzielonym koszcie", 6: "VoIP (internetowy)",
           7: "osobisty", 8: "pager", 9: "uniwersalny (firmowy)", 10: "poczta głosowa"}
SECTION_PL = {"Social media": "Media społecznościowe", "Disposable providers": "Serwisy z numerami jednorazowymi (SMS)",
              "Reputation": "Opinie, spam i oszustwa", "Individuals": "Osoby i katalogi", "General": "Ogólne"}
# 'sprawdź numer 600 123 456', 'kto dzwonił z +48…', 'czyj to numer …', 'phoneinfoga 600…'
PHONE_IN_TEXT = re.compile(r"(\+?\d[\d\s().-]{6,18}\d)")
INTENT_RE = re.compile(r"(?i)(sprawd\w*|kto\s+(?:dzwoni\w*|to)|czyj\w*|co\s+to\s+za|info\w*|zweryfikuj\w*|skąd\s+jest|"
                       r"skad\s+jest|phoneinfoga|namierz\w*|prześwietl\w*|przeswietl\w*|jaki\s+operator|z\s+jakiego)"
                       r".{0,40}?\b(numer\w*|nr|tel\w*|telefon\w*|phoneinfoga)\b|phoneinfoga|"
                       r"\bkto\s+(?:do\s+mnie\s+)?(?:dzwoni\w*|pisał\w*|pisal\w*|esemes\w*|smsował\w*)\s+(?:z|ze|spod)\b")


NOT_PHONE_RE = re.compile(r"(?i)numer\w*\s+(zamówien|zamowien|faktur|kont|rachunk|paczk|przesył|przesyl|śledz|sledz|"
                          r"pesel|nip|regon|krs|seryjn|iban|sprawy|pokoj|dowod|paszport|rejestrac|vin|zgłosz|zglosz|"
                          r"klienta|umowy|polisy|ticket|bilet|wersji|portu|linii)")


def phone_intent(text: str) -> Optional[str]:
    """The phone number when the message asks to check one, else None."""
    if not text or not INTENT_RE.search(text) or NOT_PHONE_RE.search(text):
        return None
    m = PHONE_IN_TEXT.search(text)
    if not m or len(re.sub(r"\D", "", m.group(1))) < 7:
        return None
    if phonenumbers is not None:
        try:
            if not phonenumbers.is_possible_number(phonenumbers.parse(m.group(1), DEFAULT_REGION)):
                return None
        except phonenumbers.NumberParseException:
            return None
    return m.group(1).strip()


def find_binary() -> Optional[str]:
    for cand in (shutil.which("phoneinfoga"), str(Path.home() / ".local" / "bin" / "phoneinfoga"),
                 str(Path(__file__).resolve().parent / "bin" / "phoneinfoga")):
        if cand and os.path.isfile(cand) and os.access(cand, os.X_OK):
            return cand
    return None


_HASH_CACHE: Dict[str, tuple] = {}


def binary_version(path: str) -> Optional[str]:
    """Trusted release version of the binary at `path`, None when its hash is unknown (tampered / other build)."""
    try:
        st = os.stat(path)
    except OSError:
        return None
    key = (st.st_mtime_ns, st.st_size)
    cached = _HASH_CACHE.get(path)
    if cached and cached[0] == key:
        return cached[1]
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    ver = TRUSTED_SHA256.get(h.hexdigest())
    _HASH_CACHE[path] = (key, ver)
    return ver


def normalize(raw: str, region: str = DEFAULT_REGION) -> Dict[str, Any]:
    if phonenumbers is None:
        digits = re.sub(r"[^\d+]", "", raw or "")
        return {"ok": bool(re.fullmatch(r"\+?\d{7,15}", digits)), "e164": digits, "error": "brak biblioteki phonenumbers"}
    try:
        num = phonenumbers.parse(raw, region)
    except phonenumbers.NumberParseException:
        return {"ok": False, "error": f"„{raw}” nie wygląda na numer telefonu."}
    if not phonenumbers.is_possible_number(num):
        return {"ok": False, "error": f"„{raw}” ma złą długość jak na numer w tym kraju."}
    e164 = phonenumbers.format_number(num, phonenumbers.PhoneNumberFormat.E164)
    ntype = phonenumbers.number_type(num)
    return {
        "ok": True, "e164": e164, "valid": phonenumbers.is_valid_number(num),
        "international": phonenumbers.format_number(num, phonenumbers.PhoneNumberFormat.INTERNATIONAL),
        "national": phonenumbers.format_number(num, phonenumbers.PhoneNumberFormat.NATIONAL),
        "country_code": num.country_code, "region": phonenumbers.region_code_for_number(num) or "",
        "type": TYPE_PL.get(ntype, "nieznany"), "type_id": int(ntype),
        "place": _geocoder.description_for_number(num, "pl") or "",
        "carrier": _carrier.name_for_number(num, "pl") or "",
        "timezones": [z for z in _timezone.time_zones_for_number(num) if z != "Etc/Unknown"],
    }


def _network_isolation() -> List[str]:
    """argv prefix that gives the child no network at all; [] when user namespaces are unavailable."""
    if shutil.which("unshare"):
        try:
            if subprocess.run(["unshare", "-rn", "true"], capture_output=True, timeout=5).returncode == 0:
                return ["unshare", "-rn"]
        except (OSError, subprocess.SubprocessError):
            pass
    return []


def parse_output(text: str) -> Dict[str, Any]:
    """PhoneInfoga's text report → {scanners: {name: {key: value}}, links: {section: [url]}, failed: [...]}"""
    scanners: Dict[str, Dict[str, str]] = {}
    links: Dict[str, List[str]] = {}
    cur, section = "", ""
    for line in (text or "").splitlines():
        m = re.match(r"^Results for (\S+)", line)
        if m:
            cur, section = m.group(1), ""
            scanners.setdefault(cur, {})
            continue
        if not cur or not line.strip():
            continue
        m = re.match(r"^\s*URL:\s*(https?://\S+)", line)
        if m:
            links.setdefault(section or "General", []).append(m.group(1))
            continue
        m = re.match(r"^([A-Za-z][A-Za-z0-9 ]*):\s*(.*)$", line.strip())
        if m and not line.startswith(("\t", " ")):
            if m.group(2):
                scanners[cur][m.group(1)] = m.group(2)
            else:
                section = m.group(1)
    failed = re.findall(r"(?m)^(\S+) scanner failed|^scanner (\S+) failed", text or "")
    return {"scanners": scanners, "links": links, "failed": [a or b for a, b in failed]}


def run_phoneinfoga(e164: str, binary: Optional[str] = None, timeout: int = 30) -> Dict[str, Any]:
    binary = binary or find_binary()
    if not binary:
        return {"ok": False, "error": "PhoneInfoga nie jest zainstalowana (brak ~/.local/bin/phoneinfoga)."}
    ver = binary_version(binary)
    if ver is None:
        return {"ok": False, "error": f"{binary} nie jest zweryfikowanym wydaniem PhoneInfogi (inna suma SHA-256) — "
                                      "nie uruchamiam nieznanego programu."}
    if not re.fullmatch(r"\+\d{7,15}", e164 or ""):
        return {"ok": False, "error": "Niepoprawny numer."}
    iso = _network_isolation()
    argv = iso + [binary, "scan", "-n", e164]
    for s in ONLINE_SCANNERS:
        argv += ["-D", s]
    env = {"PATH": "/usr/bin:/bin", "HOME": "", "LANG": "C", "LC_ALL": "C"}
    with tempfile.TemporaryDirectory(prefix="friday-phone-") as work:      # no .env to pick API keys up from
        env["HOME"] = work
        try:
            r = subprocess.run(argv, capture_output=True, text=True, timeout=timeout, cwd=work, env=env)
        except (OSError, subprocess.SubprocessError) as e:
            return {"ok": False, "error": f"PhoneInfoga: {e}"}
    out = (r.stdout or "") + "\n" + (r.stderr or "")
    parsed = parse_output(out)
    if "not valid" in out and not parsed["scanners"]:
        return {"ok": False, "error": "PhoneInfoga: numer nie jest poprawny."}
    return {"ok": bool(parsed["scanners"]), "version": ver, "isolated": bool(iso), **parsed,
            "error": "" if parsed["scanners"] else out.strip()[-300:]}


def lookup(raw: str, region: str = DEFAULT_REGION) -> Dict[str, Any]:
    info = normalize(raw, region)
    if not info.get("ok"):
        return info
    pi = run_phoneinfoga(info["e164"])
    return {**info, "phoneinfoga": pi}


def lookup_text(raw: str, region: str = DEFAULT_REGION) -> str:
    rep = lookup(raw, region)
    if not rep.get("ok"):
        return "❌ " + rep.get("error", "Nie udało się sprawdzić numeru.")
    L = [f"📞 {rep['international']}" + ("" if rep["valid"] else "  ⚠ numer nieprzydzielony w planie numeracji — może być fałszywy")]
    try:
        import numbering
        reg_line = numbering.describe(rep["e164"])
        if reg_line:
            L.append("• " + reg_line)
    except Exception:
        pass
    where = rep["place"] or rep["region"]
    L.append(f"• Typ: {rep['type']} · {('Miejscowość/strefa: ' if rep['type_id'] == 0 else 'Kraj/region: ') + where}")
    if rep["carrier"]:
        L.append(f"• Operator pierwotny (z zakresu numeracji): {rep['carrier']} — numer mógł zostać przeniesiony do innej sieci")
    if rep["timezones"]:
        L.append(f"• Strefa czasowa: {', '.join(rep['timezones'])}")
    L.append(f"• Formaty: E.164 {rep['e164']} · krajowy {rep['national']} · międzynarodowy {rep['international']}")
    pi = rep["phoneinfoga"]
    if pi.get("ok"):
        if pi["links"]:
            L.append("Do sprawdzenia w przeglądarce (PhoneInfoga generuje linki — F.R.I.D.A.Y. ich nie otwiera):")
            order = ["Reputation", "Individuals", "Social media", "Disposable providers", "General"]
            for sec in sorted(pi["links"], key=lambda k: order.index(k) if k in order else 99):
                urls = pi["links"][sec]
                L.append(f"  {SECTION_PL.get(sec, sec)}:")
                L += [f"    {u}" for u in urls[:4]]
                if len(urls) > 4:
                    L.append(f"    … i {len(urls) - 4} więcej")
        L.append(f"Źródło: PhoneInfoga {pi['version']} (skanery local + googlesearch, "
                 f"{'w izolacji bez sieci' if pi['isolated'] else 'bez skanerów sieciowych'}) + libphonenumber.")
    else:
        L.append(f"PhoneInfoga: {pi.get('error', 'niedostępna')} — powyższe dane pochodzą z libphonenumber.")
    return "\n".join(L)


# ── the chat answer ──────────────────────────────────────────────────────────────────────────────────────────

def answer(raw: str, region: str = DEFAULT_REGION) -> str:
    """What the number is (register, type, operator) plus the user's own phone-book entry — all offline."""
    info = normalize(raw, region)
    if not info.get("ok"):
        return "❌ " + info.get("error", "Nie udało się sprawdzić numeru.")
    where = info["place"] or info["region"]
    head = f"📞 {info['international']} — {info['type']}, {where}" + (f" ({info['carrier']})" if info["carrier"] else "")
    if not info["valid"]:
        head += " · ⚠ numer spoza planu numeracji — może być sfałszowany"
    register_line = ""
    try:
        import numbering
        register_line = numbering.describe(info["e164"])
    except Exception:                                    # registers missing or unreadable — the rest still works
        pass
    head_lines = [head] + ([register_line] if register_line else [])
    # the user's own phone book
    try:
        import phonebook
        entry = phonebook.get(info["e164"])
    except Exception:
        entry = None
    if entry:
        return "\n".join(head_lines + [phonebook.describe(entry),
                                        "Źródło: Twoja książka numerów."])
    return "\n".join(head_lines) + "\n" + lookup_text(raw, region).split("\n", 1)[1]


if __name__ == "__main__":       # python phone_lookup.py +48600000000
    import sys
    print(lookup_text(" ".join(sys.argv[1:]) or "+48600000000"))
