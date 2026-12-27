#!/usr/bin/env python3
# cspell:disable
# spell-checker: disable
"""
F.R.I.D.A.Y. spoken-Polish text preparation — speech_text.py

Turns a chat answer (Markdown, tables, code, tool chips, paths, units) into text a person would
actually say: tables become sentences, list items and headings get pauses, units are spelled out
with Polish plural forms, decimals use a comma, ISO dates become "27 września 2026", code, emoji
and URLs are described instead of spelled, and long answers end with a pointer to the screen.
"""

import re
from typing import Dict, List, Match, Optional, Pattern, Protocol, Tuple


class LLMClientProtocol(Protocol):
    """Protocol for LLM client objects supporting chat_completion."""

    def chat_completion(
        self,
        messages: List[Dict[str, str]],
        temperature: float = 0.2,
    ) -> Optional[str]:
        ...


MONTHS: List[str] = [
    "stycznia", "lutego", "marca", "kwietnia", "maja", "czerwca",
    "lipca", "sierpnia", "września", "października", "listopada", "grudnia",
]

# unit: (1, 2-4, 5+, fraction)  — fraction = genitive singular, used after decimals ("5,6 gigabajta")
UNITS: Dict[str, Tuple[str, str, str, str]] = {
    "TB": ("terabajt", "terabajty", "terabajtów", "terabajta"),
    "GB": ("gigabajt", "gigabajty", "gigabajtów", "gigabajta"),
    "MB": ("megabajt", "megabajty", "megabajtów", "megabajta"),
    "KB": ("kilobajt", "kilobajty", "kilobajtów", "kilobajta"),
    "kB": ("kilobajt", "kilobajty", "kilobajtów", "kilobajta"),
    "GiB": ("gigabajt", "gigabajty", "gigabajtów", "gigabajta"),
    "MiB": ("megabajt", "megabajty", "megabajtów", "megabajta"),
    "TiB": ("terabajt", "terabajty", "terabajtów", "terabajta"),
    "GHz": ("gigaherc", "gigaherce", "gigaherców", "gigaherca"),
    "MHz": ("megaherc", "megaherce", "megaherców", "megaherca"),
    "°C": ("stopień Celsjusza", "stopnie Celsjusza", "stopni Celsjusza", "stopnia Celsjusza"),
    "°": ("stopień", "stopnie", "stopni", "stopnia"),
    "%": ("procent", "procent", "procent", "procent"),
    "km/h": ("kilometr na godzinę", "kilometry na godzinę", "kilometrów na godzinę", "kilometra na godzinę"),
    "m/s": ("metr na sekundę", "metry na sekundę", "metrów na sekundę", "metra na sekundę"),
    "ms": ("milisekunda", "milisekundy", "milisekund", "milisekundy"),
    "zł": ("złoty", "złote", "złotych", "złotego"),
    "PLN": ("złoty", "złote", "złotych", "złotego"),
    "USD": ("dolar", "dolary", "dolarów", "dolara"),
    "EUR": ("euro", "euro", "euro", "euro"),
    "W": ("wat", "waty", "watów", "wata"),
}

ABBREVIATIONS: List[Tuple[str, str]] = [
    (r"\bnp\.", "na przykład"), (r"\bitp\.", "i tak dalej"), (r"\bitd\.", "i tak dalej"),
    (r"\btzn\.", "to znaczy"), (r"\btj\.", "to jest"), (r"\bok\.(?=\s*\d)", "około"),
    (r"\bm\.in\.", "między innymi"), (r"\bwg\b\.?", "według"), (r"\bdot\.", "dotyczy"),
    (r"\bgodz\.", "godzina"), (r"\bmin\.", "minut"), (r"\bsek\.", "sekund"), (r"\bmld\b", "miliardów"),
    (r"\bmln\b", "milionów"), (r"\btys\.", "tysięcy"), (r"\bul\.", "ulica"), (r"\bnr\b\.?", "numer"),
    (r"\bw/w\b", "wyżej wymienione"), (r"\bb\.d\.", "brak danych"),
]

# English sysadmin words the Polish voice mangles, and command prefixes nobody says out loud
GLOSSARY: List[Tuple[str, str]] = [
    (r"\bsudo\s+", ""), (r"(?i)\bload(?:\s+average)?\b", "obciążenie"), (r"(?i)\buptime\b", "czas pracy"),
    (r"\bw stanie failed\b", "z błędem"), (r"(?i)\bfailed\b", "z błędem"), (r"(?i)\bup to date\b", "aktualny"),
    (r"(?i)\bdry[- ]run\b", "symulacja"), (r"\bOK\b", "okej"), (r"(?i)\bthreads?\b", "wątki"),
]

EMOJI_RE: Pattern[str] = re.compile(
    "[\U0001F000-\U0001FAFF\U00002600-\U000027BF\U0001F900-\U0001F9FF⬀-⯿️‍⃣⌀-⏿]+"
)


def plural(n: float, forms: Tuple[str, str, str, str]) -> str:
    if n != int(n):
        return forms[3]
    abs_n: int = abs(int(n))
    if abs_n == 1:
        return forms[0]
    if 2 <= abs_n % 10 <= 4 and not 12 <= abs_n % 100 <= 14:
        return forms[1]
    return forms[2]


def _num(s: str) -> float:
    try:
        return float(s.replace(",", "."))
    except ValueError:
        return 0.0


def _spoken_number(s: str) -> str:
    """'5.6' → '5,6' (read "pięć przecinek sześć"); '1 024' stays grouped."""
    return s.replace(".", ",")


def _describe_path(path: str) -> str:
    if path in ("/", "/ "):
        return "partycja główna"
    name = path.rstrip("/").rsplit("/", 1)[-1]
    if path.startswith("/dev/"):
        return name
    if "." in name and not name.startswith("."):
        return f"plik {name}"
    return f"katalog {name}"


def _table_to_sentences(rows: List[List[str]], max_rows: int = 5) -> str:
    if not rows:
        return ""
    header, body = rows[0], rows[1:]
    if not body:
        return ", ".join(header) + "."
    out: List[str] = []
    if len(header) == 2:
        for r in body[:max_rows]:
            cells: List[str] = [c.strip() for c in r] + ["", ""]
            if cells[0] or cells[1]:
                out.append(f"{cells[0]}: {cells[1]}." if cells[1] else f"{cells[0]}.")
        if len(body) > max_rows:
            rest = len(body) - max_rows
            out.append(f"I jeszcze {rest} {plural(rest, ('pozycja', 'pozycje', 'pozycji', 'pozycji'))} na ekranie.")
        return " ".join(out)
    for r in body[:max_rows]:
        parts: List[str] = []
        for i, cell in enumerate(r):
            cell_clean = cell.strip()
            if not cell_clean:
                continue
            h = header[i].strip() if i < len(header) else ""
            parts.append(f"{h.lower()} {cell_clean}" if h and i > 0 else cell_clean)
        out.append(", ".join(parts) + ".")
    if len(body) > max_rows:
        rest = len(body) - max_rows
        out.append(f"I jeszcze {rest} {plural(rest, ('pozycja', 'pozycje', 'pozycji', 'pozycji'))} na ekranie.")
    return " ".join(out)


def _structure(text: str) -> str:
    """Markdown blocks → sentences with natural pauses."""
    lines = text.split("\n")
    out: List[str] = []
    table: List[List[str]] = []
    code_said = False
    in_code = False

    def flush_table() -> None:
        if table:
            out.append(_table_to_sentences(table))
            table.clear()

    for raw in lines:
        line = raw.strip()
        if line.startswith("```"):
            if not in_code and not code_said:
                out.append("Kod jest na ekranie.")
                code_said = True
            in_code = not in_code
            continue
        if in_code:
            continue
        if re.match(r"^\|.*\|$", line):
            if not re.match(r"^\|[\s:|\-]+\|$", line):
                table.append([c for c in line.strip("|").split("|")])
            continue
        flush_table()
        if not line or re.match(r"^(-{3,}|\*{3,}|_{3,})$", line):
            continue
        heading = re.match(r"^#{1,6}\s+(.*)$", line)
        if heading:
            out.append(heading.group(1).rstrip(":.") + ".")
            continue
        item = re.match(r"^(?:[-*•+]|\d+[.)])\s+(.*)$", line)
        if item:
            line = item.group(1)
        line = re.sub(r"^>\s?", "", line)
        if not re.search(r"[.!?:;…]$", line):
            line += "."
        out.append(line)
    flush_table()
    return " ".join(out)


def _inline(text: str) -> str:
    text = re.sub(r"\[([^\]]+)\]\((https?://[^)\s]+)\)", r"\1", text)
    text = re.sub(r"https?://(?:www\.)?([^/\s)]+)\S*", lambda m: f"strona {m.group(1)}", text)
    # inline code: keep short words (commands, package names), describe paths
    text = re.sub(r"`([^`]+)`", lambda m: str(m.group(1)), text)
    text = re.sub(r"\*\*|__|~~|(?<!\w)[*_](?!\s)|(?<!\s)[*_](?!\w)", "", text)
    text = EMOJI_RE.sub("", text)

    # ISO dates and times
    def iso_date(m: Match[str]) -> str:
        y = int(m.group(1))
        mo = int(m.group(2))
        d = int(m.group(3))
        return f"{d} {MONTHS[mo - 1]} {y}" if 1 <= mo <= 12 and 1 <= d <= 31 else str(m.group(0))

    def dot_date(m: Match[str]) -> str:
        d = int(m.group(1))
        mo = int(m.group(2))
        y = int(m.group(3))
        return f"{d} {MONTHS[mo - 1]} {y}" if 1 <= mo <= 12 and 1 <= d <= 31 else str(m.group(0))

    text = re.sub(r"\b(\d{4})-(\d{2})-(\d{2})\b", iso_date, text)
    text = re.sub(r"\b(\d{1,2})\.(\d{1,2})\.(\d{4})\b", dot_date, text)

    unit_alt = "|".join(re.escape(u) for u in sorted(UNITS, key=len, reverse=True))

    def ratio_unit(m: Match[str]) -> str:
        a: str = str(m.group(1))
        b: str = str(m.group(2))
        u: str = str(m.group(3))
        forms = UNITS[u]
        n = _num(b)
        genitive = forms[3] if (n != int(n) or int(n) == 1) else forms[2]
        return f"{_spoken_number(a)} z {_spoken_number(b)} {genitive}"

    # "11.4 / 23 GB" → "11,4 z 23 gigabajtów" (genitive after "z")
    text = re.sub(rf"(\d+(?:[.,]\d+)?)\s*/\s*(\d+(?:[.,]\d+)?)\s?({unit_alt})(?![\w/])", ratio_unit, text)
    # "5.6 / 8" → "5,6 z 8"
    text = re.sub(r"(\d)\s*/\s*(\d)", r"\1 z \2", text)
    # paths: ~/Dokumenty/a.pdf, /dev/nvme0n1p2, /home/user/app.py, a bare "/" mount point
    root_forms: Dict[str, str] = {
        "partycja": "partycja główna",
        "partycji": "partycji głównej",
        "partycję": "partycję główną",
        "partycją": "partycją główną",
        "system plików": "główny system plików",
    }
    text = re.sub(
        r"(?i)\b(partycja|partycji|partycję|partycją|system plików)\s+/(?=[\s.,)]|$)",
        lambda m: root_forms[str(m.group(1)).lower()],
        text,
    )
    lead = r"(?:\b((?i:plik|pliku|plikiem|katalog|katalogu|folder|folderze|folderu|urządzenie|urządzeniu))\s+)?"

    def path_sub(m: Match[str], prefix_home: bool = False) -> str:
        word: Optional[str] = m.group(1)
        path: str = str(m.group(2))
        spoken = _describe_path(("/" + path) if prefix_home else path)
        if word:  # "plik ~/a.pdf" → "plik a.pdf", not "plik plik a.pdf"
            return f"{word} {spoken.split(' ', 1)[-1] if ' ' in spoken else spoken}"
        return spoken

    text = re.sub(lead + r"~/([\w.\-/]+)", lambda m: path_sub(m, True), text)
    text = re.sub(lead + r"(?<![\w.~])(/(?:[\w.\-]+/?)+)", lambda m: path_sub(m, False), text)
    text = re.sub(r"(?<=\s)/(?=[\s.,):;]|$)", "partycja główna", text)
    text = re.sub(r"(?i)\b(w|we|do|z|ze|dla|od)\s+plik\b", r"\1 pliku", text)
    text = re.sub(r"(?i)\b(w|we|do|z|ze|dla|od)\s+katalog\b", r"\1 katalogu", text)

    # versions x.y.z → "x kropka y kropka z"
    text = re.sub(
        r"\b(\d+)\.(\d+)\.(\d+)(?:\.(\d+))?\b",
        lambda m: " kropka ".join(g for g in m.groups() if g),
        text,
    )

    # number + unit (with Polish plural)
    def unit(m: Match[str]) -> str:
        num: str = str(m.group(1))
        u: str = str(m.group(2))
        return f"{_spoken_number(num)} {plural(_num(num), UNITS[u])}"

    text = re.sub(rf"(\d+(?:[.,]\d+)?)\s?({unit_alt})(?![\w/])", unit, text)
    # remaining decimals
    text = re.sub(r"\b(\d+)\.(\d+)\b", r"\1,\2", text)
    # ranges and ratios: "5.6 / 8" handled above; "3-5" → "od 3 do 5"
    text = re.sub(r"\b(\d+)\s?[-–]\s?(\d+)\b", r"od \1 do \2", text)

    for pattern, repl in GLOSSARY:
        text = re.sub(pattern, repl, text)
    for pattern, repl in ABBREVIATIONS:
        text = re.sub(pattern, repl, text, flags=re.IGNORECASE)

    text = text.replace("→", ", a potem").replace("⇒", ", więc").replace("≈", "około").replace("±", "plus minus")
    text = re.sub(r"\s[—–-]\s", ", ", text)
    text = re.sub(r"(?<=[A-Za-zżźćńółęąśŻŹĆŃÓŁĘĄŚ])/(?=[A-Za-zżźćńółęąśŻŹĆŃÓŁĘĄŚ])", " i ", text)
    text = re.sub(r"[<>{}\[\]|#=^\\]", " ", text)
    text = re.sub(r"\(\s*\)", "", text)
    text = re.sub(r"\s+([.,!?;:])", r"\1", text)
    # missing space after punctuation — but keep file names and domains ("app.py", "opensuse.org") intact
    text = re.sub(r"([,!?;:])(?=[^\s\d/])", r"\1 ", text)
    text = re.sub(r"\.(?=[A-ZŻŹĆŃÓŁĘĄŚ])", ". ", text)
    text = re.sub(r"\.{2,}", ".", text)
    text = re.sub(r"([.!?])\s*[.,]", r"\1", text)
    text = re.sub(r":\s*\.", ".", text)
    text = " ".join(text.split()).strip()
    return re.sub(
        r"(^|[.!?]\s+)([a-ząćęłńóśźż])",
        lambda m: str(m.group(1)) + str(m.group(2)).upper(),
        text,
    )


def split_sentences(text: str, max_len: int = 220) -> List[str]:
    """Sentence chunks for pipelined synthesis; long sentences are split at commas."""
    sentences = re.split(r"(?<=[.!?…])\s+(?=[A-ZŻŹĆŃÓŁĘĄŚ0-9„\"])", text)
    chunks: List[str] = []
    for s in sentences:
        s = s.strip()
        while len(s) > max_len:
            cut = s.rfind(", ", 0, max_len)
            cut = cut if cut > 40 else s.rfind(" ", 0, max_len)
            if cut <= 0:
                break
            chunks.append(s[:cut + 1].strip())
            s = s[cut + 1:].strip()
        if s:
            chunks.append(s)
    # glue very short fragments to the previous one so the voice doesn't stutter
    merged: List[str] = []
    for c in chunks:
        if merged and len(c) < 25 and len(merged[-1]) + len(c) < max_len:
            merged[-1] = f"{merged[-1]} {c}"
        else:
            merged.append(c)
    return merged


def prepare_for_speech(text: str, max_chars: int = 650) -> str:
    """Full pipeline: strip machine parts, restructure Markdown, speak units/dates, cap the length."""
    if not text:
        return ""
    t = re.sub(r"<tool_call>.*?(</tool_call>|$)", " ", text, flags=re.DOTALL)
    t = re.sub(r"\[(?:WYNIK NARZĘDZIA|WYNIK KOMENDY)[^\]]*\].*", " ", t, flags=re.DOTALL)
    t = re.sub(r"\{\s*\"name\"\s*:.*", " ", t, flags=re.DOTALL)
    t = re.sub(r"<[^>]+>", " ", t)
    t = t.replace("⏹", "").replace("*Przerwano na Twoje polecenie.*", "")
    spoken = _inline(_structure(t))
    if len(spoken) <= max_chars:
        return spoken
    kept: List[str] = []
    total: int = 0
    for s in split_sentences(spoken, max_len=400):
        if total + len(s) > max_chars and kept:
            break
        kept.append(s)
        total += len(s) + 1
    return " ".join(kept) + " Pozostałe szczegóły masz na ekranie."


def needs_summary(original: str, spoken: str, threshold: int = 600) -> bool:
    """Only long answers get an LLM spoken summary; tables and code are already handled deterministically."""
    return len(spoken) > threshold


NUMBER_WORDS_RE: Pattern[str] = re.compile(
    r"\b(dwa|dwie|dwóch|trzy|trzech|cztery|czterech|pięć|sześć|siedem|osiem|dziewięć|dziesięć|"
    r"\w+naście|\w+dzieści|\w+dziesiąt|sto|stu|dwieście|trzysta|czterysta|\w+set|tysiąc\w*|milion\w*)\b"
)

SUMMARY_PROMPT: str = (
    "Przerób poniższą odpowiedź asystenta na krótką wypowiedź do przeczytania na głos po polsku, "
    "tak jak powiedziałby to człowiek w rozmowie: 2–4 naturalne zdania, bez list, tabel, znaczników, "
    "kodu, ścieżek ani adresów URL, bez angielskich słów (np. zamiast 'load' powiedz 'obciążenie'). Podaj najważniejsze liczby i wnioski dokładnie tak, jak są w tekście — "
    "nic nie dodawaj i nie zmieniaj faktów. Liczby zapisuj wyłącznie cyframi. "
    "Jeśli był kod, nie opisuj jego treści — powiedz tylko, że kod jest na ekranie. "
    "Zwróć wyłącznie tekst wypowiedzi.\n\nODPOWIEDŹ:\n"
)


def spoken_summary(text: str, llm: LLMClientProtocol, max_chars: int = 650) -> Optional[str]:
    """Ask the LLM for a conversational spoken version; returns None when it fails or looks unsafe."""
    try:
        out: Optional[str] = llm.chat_completion(
            [{"role": "system", "content": "Jesteś redaktorem tekstu mówionego. Odpowiadasz tylko wypowiedzią."},
             {"role": "user", "content": SUMMARY_PROMPT + text[:6000]}],
            temperature=0.2,
        )
    except Exception:
        return None
    if not isinstance(out, str) or not out or out.startswith(("Błąd", "❌")) or "<tool_call>" in out:
        return None
    # numbers spelled out as words can't be checked against the source — reject rather than risk a made-up value
    if NUMBER_WORDS_RE.search(out.lower()):
        return None
    # every number the summary says must appear in the original answer (no invented facts)
    src_numbers = set(re.findall(r"\d+(?:[.,]\d+)?", text.replace(",", ".")))
    for n in re.findall(r"\d+(?:[.,]\d+)?", out.replace(",", ".")):
        if n not in src_numbers:
            return None
    return prepare_for_speech(out, max_chars=max_chars)
