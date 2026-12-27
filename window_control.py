"""
Window control for F.R.I.D.A.Y. on GNOME Wayland: list, close, activate and minimize other apps' windows.

On Wayland only the compositor may touch another client's window, so the work is done by a small GNOME Shell
extension shipped in resources/gnome-extension (friday-windows@krzywinskidev.pl) and called over session D-Bus.
Its Close() is the same as clicking the window's X — apps still ask about unsaved work.

Until that extension is loaded (a freshly installed extension on Wayland needs one log-out / log-in), windows
are listed through the Window Monitor Pro extension if present, and "closing" falls back to SIGTERM for the
owning process: that closes the whole app (all its windows), so the caller must confirm it with the user first.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import signal
import subprocess
import unicodedata
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

EXT_UUID = "friday-windows@krzywinskidev.pl"
EXT_SOURCE = Path(__file__).resolve().parent / "resources" / "gnome-extension" / EXT_UUID
EXT_TARGET = Path.home() / ".local" / "share" / "gnome-shell" / "extensions" / EXT_UUID
BUS_PATH = "/pl/krzywinskidev/FridayWindows"
BUS_IFACE = "pl.krzywinskidev.FridayWindows"
MONITOR_PATH = "/org/gnome/Shell/Extensions/WindowMonitorPro"
MONITOR_IFACE = "org.gnome.Shell.Extensions.WindowMonitorPro"

# never closed: the desktop-icons layer, the shell itself and session plumbing
PROTECTED_CLASSES = {"com.rastersoft.ding", "gjs", "gnome-shell", "org.gnome.shell.extensions"}
PROTECTED_PROCESSES = {"gnome-shell", "xwayland", "gnome-session-binary", "gnome-session", "systemd", "dbus-daemon",
                       "dbus-broker", "gdm", "gjs", "gsd-xsettings"}

# spoken names → substrings of app name / wm_class (all normalized: lowercase, no Polish diacritics)
ALIASES: Dict[str, List[str]] = {
    "przegladark": ["firefox", "chrom", "brave", "epiphany", "opera", "vivaldi", "zen", "librewolf", "edge"],
    "terminal": ["terminal", "ptyxis", "kgx", "console", "konsole", "alacritty", "kitty", "wezterm", "tilix", "foot"],
    "konsol": ["terminal", "ptyxis", "kgx", "console", "konsole"],
    "vscod": ["code", "vscodium"], "vs": ["code", "vscodium"], "visual": ["code"], "kod": ["code"],
    "edytor": ["text-editor", "gedit", "kate", "gnome-text-editor", "mousepad"],
    "notatnik": ["text-editor", "gedit", "kate"],
    "plik": ["nautilus", "org.gnome.files", "dolphin", "thunar", "nemo"],
    "menedzer": ["nautilus", "org.gnome.files"],
    "kalkulator": ["calculator"], "ustawien": ["control-center", "settings"],
    "poczt": ["thunderbird", "geary", "evolution"], "muzyk": ["spotify", "rhythmbox", "lollypop", "amberol"],
    "film": ["totem", "vlc", "mpv", "showtime", "celluloid"], "wideo": ["totem", "vlc", "mpv", "showtime", "celluloid"],
    "obraz": ["loupe", "eog", "gimp", "shotwell"], "zdjec": ["loupe", "eog", "shotwell"],
    "pdf": ["papers", "evince", "okular"], "dokument": ["papers", "evince", "okular", "libreoffice"],
    "monitor": ["system-monitor", "resources"], "sklep": ["software"], "oprogramowan": ["software"],
}
STOPWORDS = {
    "zamknij", "zamknac", "pozamykaj", "zamknal", "zamknela", "wylacz", "prosze", "mi", "moje", "moj", "moja", "to",
    "ten", "te", "ta", "tego", "tej", "okno", "okna", "okien", "oknie", "okienko", "aplikacje", "aplikacja", "aplikacji",
    "aplikacjami", "program", "programy", "programu", "programow", "wszystkie", "wszystko", "wszystkich", "otwarte",
    "otwartych", "otwarty", "otwarta", "z", "ze", "w", "na", "i", "oraz", "a", "sie", "friday", "piatek", "teraz", "juz",
    "szybko", "tu", "tam", "systemie", "systemu", "pulpicie", "jakie", "jest", "sa", "aktywne", "aktywnego",
    "biezace", "obecne", "aktualne", "aktywna", "aktywny", "ostatnie", "pozostale", "inne", "reszte", "reszta",
}
ACTIVE_WORDS = re.compile(r"\b(?:aktywn\w*|bieżąc\w*|biezac\w*|obecn\w*|aktualn\w*|ostatni\w*|to\s+okno|tego\s+okna|"
                          r"poprzedni\w*)\b", re.I)
ALL_WORDS = re.compile(r"\b(?:wszystkie|wszystko|wszystkich|pozamykaj|reszt\w*|pozostał\w*|pozostal\w*)\b", re.I)
EXCEPT_RE = re.compile(r"\b(?:oprócz|oprocz|poza|z\s+wyjątkiem|z\s+wyjatkiem|bez|prócz|procz)\b(.*)$", re.I)
CLOSE_RE = re.compile(r"(?i)^\s*(?:(?:hej\s+)?(?:friday|piątek|piatek)[,!\s]+)?(?:proszę\s+|prosze\s+)?"
                      r"(?:zamknij|zamknąć|zamknac|pozamykaj)\b(.*)$")
# "zamknij port / usługę / połączenie / się / proces 1234" are not about windows (processes → end_process tool)
NOT_WINDOWS_RE = re.compile(r"(?i)\b(?:port\w*|usług\w*|uslug\w*|serwis\w*|usług|połączen\w*|polaczen\w*|sesj\w*|"
                            r"się|sie|plik\w*\s+\S+\.\w+|zgłoszeni\w*|ticket\w*|issue\w*|pr\b|pull\s+request\w*|"
                            r"transakcj\w*|pozycj\w*|zleceni\w*|proces\w*|pid\b)\b")


_ESCAPES = {"n": "\n", "t": "\t", "r": "\r", "a": "\a", "b": "\b", "f": "\f", "v": "\v"}


def _gvariant_unescape(body: str) -> str:
    r"""Body of a gdbus-printed string literal → the string (\\ \' \" \n \uXXXX \UXXXXXXXX)."""
    def sub(m: "re.Match[str]") -> str:
        e = m.group(1)
        if e[0] in "uU":
            return chr(int(e[1:], 16))
        return _ESCAPES.get(e, e)
    return re.sub(r"\\(u[0-9a-fA-F]{4}|U[0-9a-fA-F]{8}|.)", sub, body, flags=re.DOTALL)


def norm(text: str) -> str:
    text = unicodedata.normalize("NFKD", (text or "").lower().replace("ł", "l"))
    return "".join(c for c in text if not unicodedata.combining(c))


def _stem(word: str) -> str:
    """Polish inflection off a spoken app name: firefoxa → firefo, przeglądarkę → przegladark."""
    return word if len(word) <= 4 else word[:max(4, len(word) - 2)]


def close_intent(text: str) -> Optional[Dict[str, str]]:
    """'zamknij firefoxa' / 'zamknij wszystkie okna oprócz terminala' → {target, except, explicit}.
    explicit=True when the user said 'okno/aplikację/program', i.e. it is certainly about windows."""
    m = CLOSE_RE.match(text or "")
    if not m:
        return None
    rest = m.group(1).strip(" .!?")
    explicit = bool(re.search(r"(?i)\b(?:ok(?:no|na|ien|ienk\w*)|aplikacj\w*|program\w*)\b", rest))
    if not explicit and NOT_WINDOWS_RE.search(rest):
        return None
    if not rest:
        return None                                       # a bare "zamknij" is too vague to act on
    if not explicit and not ALL_WORDS.search(rest) and \
            not [w for w in re.findall(r"[a-z0-9][a-z0-9.+_-]*", norm(rest)) if w not in STOPWORDS]:
        return None                                       # "zamknij to" without "okno" is too vague
    exc = ""
    em = EXCEPT_RE.search(rest)
    if em:
        exc, rest = em.group(1).strip(" .!?,"), rest[:em.start()].strip(" ,")
    return {"target": rest or "aktywne", "except": exc, "explicit": "true" if explicit else "false"}


class WindowControl:
    def __init__(self, runner: Optional[Callable[..., Any]] = None, own_pid: Optional[int] = None):
        self._run = runner or subprocess.run
        self.own_pid = own_pid or os.getpid()

    # ── D-Bus plumbing ───────────────────────────────────────────────────────

    def _call(self, path: str, iface: str, method: str, *args: str, timeout: float = 3.0) -> Optional[str]:
        if not shutil.which("gdbus"):
            return None
        cmd = ["gdbus", "call", "--session", "--dest", "org.gnome.Shell", "--object-path", path,
               "--method", f"{iface}.{method}", *args]
        try:
            res = self._run(cmd, capture_output=True, text=True, timeout=timeout)
        except (OSError, subprocess.SubprocessError):
            return None
        if res.returncode != 0:
            return None
        out = (res.stdout or "").strip()
        m = re.match(r"""^\(\s*(['"])(.*)\1\s*,?\s*\)$""", out, re.DOTALL)
        if m:
            return _gvariant_unescape(m.group(2))
        m = re.match(r"^\(\s*(true|false)\s*,?\s*\)$", out)
        return m.group(1) if m else out

    def friday_extension_active(self) -> bool:
        return self._call(BUS_PATH, BUS_IFACE, "Version", timeout=1.5) is not None

    def extension_status(self) -> Dict[str, Any]:
        active = self.friday_extension_active()
        installed = EXT_TARGET.is_dir()
        enabled = False
        if shutil.which("gsettings"):
            try:
                res = self._run(["gsettings", "get", "org.gnome.shell", "enabled-extensions"],
                                capture_output=True, text=True, timeout=3)
                enabled = EXT_UUID in (res.stdout or "")
            except (OSError, subprocess.SubprocessError):
                pass
        if active:
            msg = "✅ Rozszerzenie F.R.I.D.A.Y. Windows działa — okna zamykam tak jak przycisk ✕ (aplikacje zapytają o niezapisane zmiany)."
        elif installed and enabled:
            msg = ("🟡 Rozszerzenie zainstalowane i włączone — GNOME na Waylandzie załaduje je po ponownym zalogowaniu. "
                   "Do tego czasu „zamknij” kończy całą aplikację (po Twoim potwierdzeniu).")
        elif installed:
            msg = "🟡 Rozszerzenie zainstalowane, ale wyłączone — kliknij „Zainstaluj / włącz”."
        else:
            msg = ("⚪ Brak rozszerzenia F.R.I.D.A.Y. Windows. Bez niego „zamknij” kończy całą aplikację (po Twoim "
                   "potwierdzeniu) zamiast zamykać pojedyncze okno.")
        return {"active": active, "installed": installed, "enabled": enabled, "message": msg}

    def install_extension(self) -> Dict[str, Any]:
        """Copy the bundled extension into ~/.local/share/gnome-shell/extensions and enable it."""
        if not EXT_SOURCE.is_dir():
            return {"ok": False, "message": f"❌ Brak plików rozszerzenia w {EXT_SOURCE}."}
        EXT_TARGET.parent.mkdir(parents=True, exist_ok=True)
        if EXT_TARGET.exists():
            shutil.rmtree(EXT_TARGET)
        shutil.copytree(EXT_SOURCE, EXT_TARGET)
        enabled = False
        if shutil.which("gnome-extensions"):
            try:
                enabled = self._run(["gnome-extensions", "enable", EXT_UUID], capture_output=True, text=True,
                                    timeout=5).returncode == 0
            except (OSError, subprocess.SubprocessError):
                pass
        if not enabled and shutil.which("gsettings"):
            # the shell does not know a just-copied extension yet: add it to the enabled list directly
            try:
                cur = self._run(["gsettings", "get", "org.gnome.shell", "enabled-extensions"],
                                capture_output=True, text=True, timeout=3).stdout.strip()
                items = re.findall(r"'([^']+)'", cur)
                if EXT_UUID not in items:
                    items.append(EXT_UUID)
                    value = "[" + ", ".join(f"'{i}'" for i in items) + "]"
                    enabled = self._run(["gsettings", "set", "org.gnome.shell", "enabled-extensions", value],
                                        capture_output=True, text=True, timeout=3).returncode == 0
                else:
                    enabled = True
            except (OSError, subprocess.SubprocessError):
                pass
        if self.friday_extension_active():
            return {"ok": True, "message": "✅ Rozszerzenie F.R.I.D.A.Y. Windows działa."}
        return {"ok": enabled, "message": ("✅ Zainstalowano i włączono rozszerzenie F.R.I.D.A.Y. Windows. GNOME na Waylandzie "
                                           "załaduje je po wylogowaniu i ponownym zalogowaniu."
                                           if enabled else "⚠️ Skopiowano rozszerzenie, ale nie udało się go włączyć — "
                                                           f"włącz „F.R.I.D.A.Y. Windows” w aplikacji Rozszerzenia.")}

    # ── listing ──────────────────────────────────────────────────────────────

    @staticmethod
    def _proc_name(pid: int) -> str:
        try:
            return Path(f"/proc/{pid}/comm").read_text(encoding="utf-8").strip()
        except OSError:
            return ""

    def list_windows(self) -> Dict[str, Any]:
        """{source, windows: [{id, title, wm_class, app, pid, focused, user_time, self, protected}]}"""
        raw, source = self._call(BUS_PATH, BUS_IFACE, "List"), "friday"
        if raw is None:
            raw, source = self._call(MONITOR_PATH, MONITOR_IFACE, "List"), "monitor"
        if raw is None:
            return {"source": "none", "windows": []}
        try:
            data: Any = json.loads(raw)
        except ValueError:
            return {"source": "none", "windows": []}
        windows: List[Dict[str, Any]] = []
        rows: List[Any] = list(data) if isinstance(data, list) else []   # type: ignore[arg-type]
        for row in rows:
            if not isinstance(row, dict):
                continue
            w: Dict[str, Any] = dict(row)   # type: ignore[arg-type]
            pid = int(w.get("pid") or 0)
            wm_class = str(w.get("wm_class") or w.get("class") or "")
            title = str(w.get("title") or "")
            mine = pid == self.own_pid or "friday" in wm_class.lower() or title.startswith("F.R.I.D.A.Y.")
            proc = self._proc_name(pid) if pid else ""
            protected = (mine or not pid or wm_class.lower() in PROTECTED_CLASSES
                         or proc.lower() in PROTECTED_PROCESSES)
            if wm_class == "com.rastersoft.ding":
                continue                                  # desktop icons are not a window to the user
            windows.append({"id": str(w.get("id", "")), "title": title, "wm_class": wm_class,
                            "app": str(w.get("app") or "") or wm_class, "pid": pid, "process": proc,
                            "focused": bool(w.get("focus")), "user_time": int(w.get("user_time") or 0),
                            "self": mine, "protected": protected})
        return {"source": source, "windows": windows}

    # ── matching ─────────────────────────────────────────────────────────────

    @staticmethod
    def _haystack(w: Dict[str, Any]) -> str:
        return norm(" ".join((w["app"], w["wm_class"], w["title"], w.get("process", ""))))

    def match(self, windows: List[Dict[str, Any]], target: str) -> List[Dict[str, Any]]:
        """Windows named by `target` (app name, alias or a word of the title); protected ones never match."""
        pool = [w for w in windows if not w["protected"]]
        t = norm(target)
        if ALL_WORDS.search(target) and not re.sub(r"\b(?:wszystkie|wszystko|wszystkich|okna|okien|aplikacje|programy|"
                                                   r"otwarte|pozostale|reszte|pozamykaj)\b", "", t).strip():
            return pool
        if ACTIVE_WORDS.search(target) or t.strip() in ("", "aktywne"):
            # "active" = the last window the user worked in other than F.R.I.D.A.Y. itself
            return sorted(pool, key=lambda w: (w["focused"], w["user_time"]), reverse=True)[:1]
        words = [x for x in re.findall(r"[a-z0-9][a-z0-9.+_-]*", t) if x not in STOPWORDS]
        if not words:                                    # "zamknij okno" → the active one
            return sorted(pool, key=lambda w: (w["focused"], w["user_time"]), reverse=True)[:1]
        hits: List[Dict[str, Any]] = []
        for w in pool:
            hay = self._haystack(w)
            for word in words:
                needles = [_stem(word)] if len(word) >= 3 else []
                for key, names in ALIASES.items():
                    if word.startswith(key) or (len(word) >= 4 and key.startswith(word)):
                        needles += names
                if any(n and n in hay for n in needles):
                    hits.append(w)
                    break
        return hits

    def select(self, target: str, except_: str = "") -> Dict[str, Any]:
        listing = self.list_windows()
        chosen = self.match(listing["windows"], target)
        if except_:
            keep = {w["id"] for w in self.match(listing["windows"], except_)}
            chosen = [w for w in chosen if w["id"] not in keep]
        return {"source": listing["source"], "windows": listing["windows"], "chosen": chosen}

    # ── actions ──────────────────────────────────────────────────────────────

    def close(self, chosen: List[Dict[str, Any]], source: str) -> Dict[str, Any]:
        """Close the chosen windows. With the F.R.I.D.A.Y. extension: graceful per-window close;
        otherwise SIGTERM to each owning process (whole app)."""
        chosen = [w for w in chosen if not w["protected"]]
        if not chosen:
            return {"ok": False, "closed": [], "failed": [], "message": "Nie ma czego zamknąć."}
        closed: List[Dict[str, Any]] = []
        failed: List[Dict[str, Any]] = []
        if source == "friday":
            raw = self._call(BUS_PATH, BUS_IFACE, "Close", json.dumps([w["id"] for w in chosen]))
            results: Dict[str, Dict[str, Any]] = {}
            try:
                parsed: List[Dict[str, Any]] = json.loads(raw or "[]")
                results = {str(r.get("id")): r for r in parsed}
            except ValueError:
                pass
            for w in chosen:
                r = results.get(w["id"], {})
                (closed if r.get("ok") else failed).append({**w, "error": r.get("error", "brak odpowiedzi")})
            mode = "window"
        else:
            done_pids: Dict[int, bool] = {}
            pid_error: Dict[int, str] = {}
            for w in chosen:
                pid = w["pid"]
                if pid not in done_pids:
                    # GNOME reports host PIDs; inside a sandbox (firejail) they may not be ours to signal
                    if not w.get("process") or self._proc_name(pid) != w["process"]:
                        done_pids[pid] = False
                        pid_error[pid] = "proces niewidoczny z sandboxa — potrzebne rozszerzenie F.R.I.D.A.Y. Windows"
                    else:
                        try:
                            os.kill(pid, signal.SIGTERM)
                            done_pids[pid] = True
                        except OSError as e:
                            done_pids[pid] = False
                            pid_error[pid] = str(e)
                (closed if done_pids[pid] else failed).append({**w, "error": pid_error.get(pid, "")})
            mode = "process"
        names = ", ".join(f"„{(w['title'] or w['app'])[:50]}”" for w in closed)
        msg = (f"🪟 Zamknięto: {names}." if closed else "") + \
              (f" ⚠️ Nie udało się: " + ", ".join(f"„{(w['title'] or w['app'])[:40]}” ({w['error']})" for w in failed)
               if failed else "")
        if closed and mode == "process":
            msg += " (zakończono całe aplikacje — rozszerzenie F.R.I.D.A.Y. Windows nie jest jeszcze załadowane)"
        return {"ok": bool(closed), "closed": closed, "failed": failed, "mode": mode, "message": msg.strip()}

    def activate(self, window_id: str) -> bool:
        return self._call(BUS_PATH, BUS_IFACE, "Activate", str(window_id)) == "true"

    def minimize(self, window_id: str) -> bool:
        return self._call(BUS_PATH, BUS_IFACE, "Minimize", str(window_id)) == "true"


def describe(w: Dict[str, Any]) -> str:
    title = w["title"] or "(bez tytułu)"
    app = w["app"] if w["app"] and norm(w["app"]) not in norm(title) else ""
    return f"„{title[:70]}”" + (f" — {app}" if app else "")


def format_windows(windows: List[Dict[str, Any]]) -> str:
    rows = [w for w in windows if not w["self"]]
    if not rows:
        return "Nie widzę żadnych otwartych okien (poza F.R.I.D.A.Y.)."
    return "🪟 **Otwarte okna:**\n" + "\n".join(f"- {describe(w)}" + (" 🔒" if w["protected"] else "") for w in rows)
