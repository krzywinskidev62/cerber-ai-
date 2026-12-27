"""
Conversation memory for F.R.I.D.A.Y.

- Every exchange (the user's own words + F.R.I.D.A.Y.'s visible answer) is saved automatically to
  <dir>/rozmowy/YYYY-MM-DD.jsonl and a readable YYYY-MM-DD.md — never the injected notes, web pages, mail bodies
  or tool output.
- After a restart the last conversation (if recent) is put back into the model's history.
- "Pamiętasz, o czym rozmawialiśmy wczoraj o BGP?" searches the archive; "zapamiętaj, że …" stores a lasting fact
  (<dir>/fakty.md) that is shown to the model in every conversation.
"""
from __future__ import annotations

import datetime as _dt
import json
import os
import re
import threading
import unicodedata
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

# portable default (XDG); a user who set a specific path keeps it via config.memory.dir / FRIDAY_MEMORY_DIR
_DATA_HOME = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share"))
DEFAULT_DIR = str(_DATA_HOME / "friday" / "pamiec_czatu")
FALLBACK_DIR = _DATA_HOME / "friday-assistant" / "pamiec_czatu"

STOPWORDS = {
    "czy", "jak", "jaki", "jaka", "jakie", "co", "to", "ten", "ta", "te", "tego", "tej", "tym", "o", "w", "we", "z", "ze",
    "na", "do", "i", "a", "ale", "sie", "mi", "mnie", "ty", "ci", "jest", "sa", "byl", "byla", "bylo", "pamietasz",
    "rozmawialismy", "rozmawialam", "mowilismy", "mowilas", "mowiles", "wczoraj", "dzisiaj", "dzis", "ostatnio",
    "wczesniej", "poprzednio", "temu", "kiedys", "tamto", "tamten", "tamta", "temat", "temacie", "tematu", "nim",
    "niej", "nas", "nam", "moze", "mozesz", "prosze", "friday", "przypomnij", "przypomnisz", "mowila", "pisalismy",
    "dyskutowalismy", "pytalem", "pytalam", "pytales", "dniu", "rano", "wieczorem", "tydzien", "tygodniu",
}

RECALL_RE = re.compile(
    r"(?i)\b(?:pamiętasz|pamietasz|przypomnij\s+(?:mi|sobie)|rozmawialiśmy|rozmawialismy|rozmawiałyśmy|mówiliśmy|"
    r"mowilismy|mówiłaś|mowilas|mówiłeś|mowiles|pisaliśmy|pisalismy|pytałem\s+cię|pytalem\s+cie|pytałam\s+cię|"
    r"w\s+poprzedniej\s+rozmowie|ostatnio\s+(?:rozmawia|mówi|pisa)|o\s+czym\s+(?:rozmawia|mówi|mowi|pisa)\w*)\b")
FOLLOWUP_RE = re.compile(
    r"(?i)^\s*(?:(?:a|i|ok|okej|dobrze|super|świetnie|swietnie|dzięki|dzieki)[,!.\s]+)?(?:"
    r"rozwiń|rozwin|rozwinąć|rozwinac|rozwiniesz|kontynuuj|dalej|więcej|wiecej|szerzej|dokładniej|dokladniej|"
    r"jeszcze|wyjaśnij|wyjasnij|opowiedz\s+więcej|opowiedz\s+wiecej|podaj\s+przykład\w*|podaj\s+przyklad\w*|"
    r"przykład\w*|przyklad\w*|dlaczego|czemu|a\s+co\s+z|a\s+jak|a\s+gdy|a\s+jeśli|a\s+jesli|a\s+czy|"
    r"a\s+(?:jak\w*|któr\w*|ktor\w*|ile|kiedy|gdzie|kto|co|czemu|dlaczego|czy)\b|"
    r"co\s+masz\s+na\s+myśli|co\s+masz\s+na\s+mysli|możesz\s+(?:to\s+)?rozwin|mozesz\s+(?:to\s+)?rozwin|"
    r"powiedz\s+więcej|powiedz\s+wiecej|streść|stresc|podsumuj|przetłumacz\s+to|przetlumacz\s+to|w\s+skrócie|"
    r"w\s+skrocie|po\s+polsku|po\s+angielsku|krócej|krocej|prościej|prosciej)\b")
ANAPHORA_RE = re.compile(r"(?i)\b(?:ten\s+temat|tego\s+tematu|o\s+tym|to\s+samo|tamto|powyższ\w*|powyzsz\w*|"
                         r"poprzedni\w*\s+odpowied\w*|twoją\s+odpowied\w*|twoja\s+odpowied\w*|ostatni\w*\s+odpowied\w*)\b")
REMEMBER_RE = re.compile(r"(?i)^\s*(?:(?:friday|piątek|piatek)[,!\s]+)?(?:proszę\s+|prosze\s+)?"
                         r"(?:zapamiętaj|zapamietaj|zanotuj\s+sobie|zapisz\s+sobie)\s*(?:sobie\s+)?(?:[,:]\s*)?(?:że\b|ze\b)?\s*(?P<fact>.+)$")
FORGET_RE = re.compile(r"(?i)^\s*(?:(?:friday|piątek|piatek)[,!\s]+)?(?:zapomnij|usuń\s+z\s+pamięci|usun\s+z\s+pamieci)"
                       r"\s*(?:[,:]\s*)?(?:że\b|ze\b|o\b)?\s*(?P<fact>.+)$")


def _fold(text: str) -> str:
    text = unicodedata.normalize("NFKD", (text or "").lower().replace("ł", "l"))
    return "".join(c for c in text if not unicodedata.combining(c))


def _stems(text: str) -> List[str]:
    out: List[str] = []
    for w in re.findall(r"[a-z0-9]{3,}", _fold(text)):
        if w in STOPWORDS:
            continue
        out.append(w if len(w) <= 4 else w[:max(4, len(w) - (2 if len(w) <= 7 else 3))])
    return list(dict.fromkeys(out))


def is_followup(query: str) -> bool:
    """'rozwiń', 'a dlaczego?', 'podaj przykład', 'możesz rozwinąć ten temat?' — about the previous answer."""
    q = (query or "").strip()
    return bool(FOLLOWUP_RE.match(q) or (ANAPHORA_RE.search(q) and len(q) < 120))


FOLLOWUP_WORDS = {
    "rozwin", "rozwinac", "rozwiniesz", "kontynuuj", "dalej", "wiecej", "szerzej", "dokladniej", "jeszcze", "wyjasnij",
    "opowiedz", "podaj", "przyklad", "przyklady", "przykladow", "dlaczego", "czemu", "gdy", "jesli", "masz", "mysli",
    "powiedz", "stresc", "podsumuj", "przetlumacz", "skrocie", "polsku", "angielsku", "krocej", "prosciej", "tego",
    "tym", "temat", "tematu", "samo", "tamto", "odpowiedz", "odpowiedzi", "twoja", "twoja", "ostatnia", "poprzednia",
    "jak", "co", "sie", "go", "ja", "je", "ich", "nim", "niej", "nich", "dziala", "znaczy", "wlasciwie",
}


def has_new_subject(query: str) -> bool:
    """A follow-up that names something new (≥ 2 content words beyond the follow-up phrasing)."""
    words = [w for w in re.findall(r"[a-z0-9]{3,}", _fold(query)) if w not in STOPWORDS and w not in FOLLOWUP_WORDS]
    return len(words) >= 2


REFERS_BACK_RE = re.compile(r"(?i)^\s*(?:a|i|oraz|ale)\s|\b(?:go|ją|ja|je|jego|jej|ich|nim|niej|nich|to|tego|tym|"
                            r"ten|tamt\w*|powyższ\w*|powyzsz\w*|tak\w*\s+sam\w*)\b")


def refers_back(query: str) -> bool:
    """Points at the previous subject: starts with 'a …' / 'i …' or uses a pronoun (go, to, tego, nim…)."""
    return bool(REFERS_BACK_RE.search(query or ""))


INSTRUCTION_WORDS = {
    "odpowiedz", "odpowiedziec", "krotko", "zwiezle", "zdaniach", "zdania", "zdaniu", "slowach", "napisz", "wyjasnij",
    "opisz", "powiedz", "podaj", "prosze", "czym", "jest", "sa", "kto", "gdzie", "kiedy", "jaki", "jakie", "jak",
    "dlaczego", "czemu", "mozesz", "moglbys", "moglabys", "chce", "chcialbym", "wiedziec", "polsku", "punktach",
}


def topic_words(text: str, limit: int = 7) -> str:
    """'Czym jest protokół BGP? Odpowiedz krótko, w 3 zdaniach.' → 'protokół BGP' (the subject, not the phrasing)."""
    out: List[str] = []
    for raw in re.findall(r"[\w.+#-]{2,}", text or ""):
        w = raw.strip(".,-")
        f = _fold(w)
        if len(w) < 2 or f in STOPWORDS or f in INSTRUCTION_WORDS or f in FOLLOWUP_WORDS or f.isdigit() or \
                f in {"dla", "przez", "jako", "oraz", "albo", "lub", "bez", "pod", "nad", "przy", "po"}:
            continue
        out.append(w)
    return " ".join(list(dict.fromkeys(out))[:limit])


def is_recall(query: str) -> bool:
    return bool(RECALL_RE.search(query or ""))


def clean_answer(text: str) -> str:
    """Visible answer only: no tool-call JSON, no internal markers."""
    text = re.sub(r"<tool_call>.*?</tool_call>", "", text or "", flags=re.DOTALL)
    text = re.sub(r"\[przerwano przez użytkownika\]", "", text)
    return re.sub(r"\n{3,}", "\n\n", text).strip()


class ChatMemory:
    def __init__(self, config: Any = None, directory: Optional[str] = None):
        self.config = config
        section = getattr(config, "memory", None)
        # FRIDAY_MEMORY_DIR: tests and experiments must never write into (or restore from) the real archive
        wanted = directory or os.environ.get("FRIDAY_MEMORY_DIR") or str(getattr(section, "dir", "") or DEFAULT_DIR)
        self.dir = self._usable(Path(wanted).expanduser()) or self._usable(FALLBACK_DIR) or FALLBACK_DIR
        self.fallback = str(self.dir) != str(Path(wanted).expanduser())
        self.enabled = bool(getattr(section, "autosave", True)) if section is not None else True
        self._lock = threading.Lock()
        self.session = _dt.datetime.now().strftime("%Y-%m-%d_%H-%M-%S")

    @staticmethod
    def _usable(path: Path) -> Optional[Path]:
        try:
            (path / "rozmowy").mkdir(parents=True, exist_ok=True)
            probe = path / ".zapis_test"
            probe.write_text("ok", encoding="utf-8")
            probe.unlink()
            return path
        except OSError:
            return None

    @property
    def talks(self) -> Path:
        return self.dir / "rozmowy"

    @property
    def facts_file(self) -> Path:
        return self.dir / "fakty.md"

    def new_session(self):
        self.session = _dt.datetime.now().strftime("%Y-%m-%d_%H-%M-%S")

    # ── writing ─────────────────────────────────────────────────────────────

    def log_exchange(self, query: str, answer: str, model: str = "") -> None:
        answer = clean_answer(answer)
        query = (query or "").strip()
        if not self.enabled or not query or not answer:
            return
        now = _dt.datetime.now()
        day = now.strftime("%Y-%m-%d")
        rec = {"ts": now.isoformat(timespec="seconds"), "session": self.session, "model": model,
               "user": query, "assistant": answer}
        with self._lock:
            try:
                with open(self.talks / f"{day}.jsonl", "a", encoding="utf-8") as f:
                    f.write(json.dumps(rec, ensure_ascii=False) + "\n")
                md = self.talks / f"{day}.md"
                head = "" if md.exists() else f"# Rozmowy z F.R.I.D.A.Y. — {day}\n\n"
                with open(md, "a", encoding="utf-8") as f:
                    f.write(f"{head}### {now:%H:%M} · Ty\n{query}\n\n**F.R.I.D.A.Y.** ({model or 'model'}):\n{answer}\n\n---\n\n")
            except OSError:
                pass

    # ── reading ─────────────────────────────────────────────────────────────

    def _records(self, days: int = 120) -> List[Dict[str, Any]]:
        files = sorted(self.talks.glob("*.jsonl"))[-days:]
        out: List[Dict[str, Any]] = []
        for p in files:
            try:
                for line in p.read_text(encoding="utf-8").splitlines():
                    if line.strip():
                        try:
                            out.append(json.loads(line))
                        except ValueError:
                            continue
            except OSError:
                continue
        return out

    def last_session(self, max_pairs: int = 8, max_age_hours: float = 24.0) -> List[Dict[str, Any]]:
        """The newest saved session, if its last exchange is recent — to continue it after a restart."""
        recs = self._records(days=3)
        if not recs:
            return []
        last = recs[-1]
        try:
            age = _dt.datetime.now() - _dt.datetime.fromisoformat(str(last["ts"]))
        except (KeyError, ValueError):
            return []
        if age.total_seconds() > max_age_hours * 3600:
            return []
        same = [r for r in recs if r.get("session") == last.get("session")]
        return same[-max_pairs:]

    def search(self, query: str, limit: int = 4, exclude_session: str = "") -> List[Dict[str, Any]]:
        """Past exchanges sharing the most word stems with `query` (newest first among equals)."""
        terms = _stems(query)
        if not terms:
            return []
        scored: List[Tuple[int, int, Dict[str, Any]]] = []
        for n, r in enumerate(self._records()):
            if exclude_session and r.get("session") == exclude_session:
                continue
            hay = _fold(f"{r.get('user', '')} {r.get('assistant', '')}")
            user = _fold(str(r.get("user", "")))
            score = sum(2 if t in user else 1 for t in terms if t in hay)
            if score:
                scored.append((score, n, r))
        scored.sort(key=lambda x: (x[0], x[1]), reverse=True)
        return [r for _s, _n, r in scored[:limit]]

    def day(self, date: _dt.date) -> List[Dict[str, Any]]:
        p = self.talks / f"{date:%Y-%m-%d}.jsonl"
        if not p.exists():
            return []
        recs: List[Dict[str, Any]] = []
        for line in p.read_text(encoding="utf-8").splitlines():
            try:
                recs.append(json.loads(line))
            except ValueError:
                continue
        return recs

    def recall_context(self, query: str, current_session: str = "") -> str:
        """Context block for "pamiętasz…": a dated day if one is named, else the best keyword matches."""
        q = _fold(query)
        today = _dt.date.today()
        when = None
        if "przedwczoraj" in q:
            when = today - _dt.timedelta(days=2)
        elif "wczoraj" in q:
            when = today - _dt.timedelta(days=1)
        elif re.search(r"\bdzis|\bdzisiaj|\brano\b", q):
            when = today
        hits: List[Dict[str, Any]] = []
        if when is not None:
            day = [r for r in self.day(when) if r.get("session") != current_session or when == today]
            terms = _stems(query)
            matching = [r for r in day if any(t in _fold(r.get("user", "") + " " + r.get("assistant", "")) for t in terms)]
            hits = (matching or day)[-6:]
        if not hits:
            hits = self.search(query, limit=4, exclude_session=current_session)
        if not hits:
            return ""
        blocks: List[str] = []
        for r in hits:
            blocks.append(f"({str(r.get('ts', ''))[:16].replace('T', ' ')}) Użytkownik: {r.get('user', '')}\n"
                          f"F.R.I.D.A.Y.: {str(r.get('assistant', ''))[:1500]}")
        return ("[PAMIĘĆ ROZMÓW — zapisane wcześniejsze rozmowy z użytkownikiem, odpowiadaj na ich podstawie]\n"
                + "\n\n".join(blocks))

    # ── lasting facts ───────────────────────────────────────────────────────

    def facts(self) -> List[str]:
        try:
            lines = self.facts_file.read_text(encoding="utf-8").splitlines()
        except OSError:
            return []
        return [l[2:].strip() for l in lines if l.startswith("- ") and l[2:].strip()]

    def add_fact(self, fact: str) -> str:
        fact = fact.strip().rstrip(".") + "."
        facts = self.facts()
        if _fold(fact) not in {_fold(f) for f in facts}:
            facts.append(fact)
            self._write_facts(facts)
        return fact

    def forget_fact(self, text: str) -> List[str]:
        terms = _stems(text)
        facts = self.facts()
        gone = [f for f in facts if terms and all(t in _fold(f) for t in terms)]
        if gone:
            self._write_facts([f for f in facts if f not in gone])
        return gone

    def _write_facts(self, facts: List[str]):
        body = "# Pamięć F.R.I.D.A.Y. — trwałe fakty\n\n" + "".join(f"- {f}\n" for f in facts)
        try:
            self.facts_file.write_text(body, encoding="utf-8")
        except OSError:
            pass

    def facts_prompt(self) -> str:
        facts = self.facts()
        if not facts:
            return ""
        return ("[PAMIĘĆ — trwałe fakty, o których użytkownik prosił pamiętać]\n" + "\n".join(f"- {f}" for f in facts[-40:]))


def remember_intent(text: str) -> Optional[Dict[str, str]]:
    m = REMEMBER_RE.match(text or "")
    if m and len(m.group("fact").strip()) > 2:
        return {"kind": "remember", "fact": m.group("fact").strip()}
    m = FORGET_RE.match(text or "")
    if m and len(m.group("fact").strip()) > 2:
        return {"kind": "forget", "fact": m.group("fact").strip()}
    return None
