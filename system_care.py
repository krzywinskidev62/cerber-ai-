#!/usr/bin/env python3
"""
F.R.I.D.A.Y. System Care — system_care.py
Stacer-style toolkit for openSUSE Tumbleweed, shared by the chat tools and the "🛠️ System" window:

  • Resources   — 1 s sampling, last 60 s of CPU (per core), RAM, swap, disk I/O, network, load average
  • Cleaner     — scan / clean caches, thumbnails, Trash, journald, zypper cache, coredumps, old kernels
  • Startup     — XDG autostart entries (~/.config/autostart over /etc/xdg/autostart): list, on/off, add, remove
  • Services    — systemd units with search and state filters (start/stop stays in OpenSUSETools.manage_service)
  • Processes   — sortable/searchable list, end a process (own processes only, session-critical ones protected)
  • Uninstaller — installed GUI apps mapped to their rpm package or Flatpak id, uninstall through zypper/flatpak
  • Repositories— zypper repos: list, enable/disable, autorefresh on/off, remove
  • Background  — processes grouped by program and systemd unit; which run without a window; end them by number/name
  • Packages    — faulty packages: unmet dependencies, missing files, duplicates; orphaned / unneeded; repair or remove
  • care_intent — chat/voice shortcuts: 'usuń procesy działające w tle', 'usuń wadliwe pakiety', 'zakończ 2 i 4'

No Qt in here. Reading is free; every change goes through a confirmation (`confirm(command, reason)`), root work
goes through OpenSUSETools._run_root (Bezpiecznik + polkit/sudo). Nothing is built as a shell string.
"""
from __future__ import annotations

import configparser
import os
import re
import shutil
import signal
import subprocess
import threading
import time
import xml.etree.ElementTree as ET
from collections import deque
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional

try:
    import psutil
except ImportError:          # pragma: no cover — psutil is in requirements.txt
    psutil = None  # type: ignore

Confirm = Callable[[str, str], bool]

HOME = Path.home()
CACHE_DIR = Path(os.environ.get("XDG_CACHE_HOME", HOME / ".cache"))
TRASH_DIR = Path(os.environ.get("XDG_DATA_HOME", HOME / ".local" / "share")) / "Trash"
AUTOSTART_USER = Path(os.environ.get("XDG_CONFIG_HOME", HOME / ".config")) / "autostart"
AUTOSTART_SYSTEM = [Path(d) / "autostart" for d in (os.environ.get("XDG_CONFIG_DIRS") or "/etc/xdg").split(":") if d]
APP_DIRS: List[Path] = [
    HOME / ".local" / "share" / "applications",
    HOME / ".local" / "share" / "flatpak" / "exports" / "share" / "applications",
    Path("/var/lib/flatpak/exports/share/applications"),
    Path("/usr/local/share/applications"),
    Path("/usr/share/applications"),
]
ZYPP_CACHE = Path("/var/cache/zypp")
COREDUMP_DIR = Path("/var/lib/systemd/coredump")

# ~/.cache entries the cleaner never touches: AI models and tools that cannot be re-downloaded offline,
# F.R.I.D.A.Y.'s own data, and databases of services that are running right now.
PROTECTED_CACHE: Dict[str, str] = {
    "huggingface": "modele AI (XTTS, Whisper, embeddingi) — offline nie da się ich pobrać ponownie",
    "whisper": "model rozpoznawania mowy",
    "chroma": "modele embeddingów bazy wiedzy RAG",
    "torch": "modele PyTorch",
    "ollama": "modele Ollama",
    "piper": "głosy Piper",
    "tts": "modele syntezy mowy",
    "friday-assistant": "dziennik F.R.I.D.A.Y.",
    "ms-playwright": "przeglądarki do testów (duże, wymagają sieci)",
    "puppeteer": "przeglądarki do testów (duże, wymagają sieci)",
    "google-chrome-for-testing-headless": "przeglądarka do testów",
    "tracker3": "baza indeksera GNOME — działa w tle, usunięcie w locie ją psuje",
    "keyring": "magazyn kluczy",
}
CACHE_NOTE = "pamięć podręczna aplikacji — po usunięciu program pierwszy raz uruchomi się wolniej"
CACHE_NOTES = {
    "pip": "paczki pip — przy kolejnej instalacji pobiorą się z sieci",
    "mesa_shader_cache": "skompilowane shadery — gry/okna pierwszy raz wczytają się wolniej",
    "nvidia": "skompilowane shadery NVIDIA — gry pierwszy raz wczytają się wolniej",
    "thumbnails": "miniatury plików — odtworzą się same",
}

DESKTOP_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._@+-]*\.desktop$")
REPO_ALIAS_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:+@-]*$")
FLATPAK_ID_RE = re.compile(r"^[A-Za-z0-9_-]+(\.[A-Za-z0-9_-]+){2,}$")

# killing any of these logs the user out, kills audio/portals, or takes F.R.I.D.A.Y.'s own model away
PROTECTED_PROCESSES = frozenset({
    "systemd", "init", "gnome-shell", "gnome-session-binary", "gnome-session", "gnome-session-service",
    "gnome-session-ctl", "gnome-shell-calendar-server", "mutter", "Xwayland", "Xorg", "gdm", "gdm-wayland-session",
    "gdm-x-session", "dbus-daemon", "dbus-broker", "dbus-broker-launch", "pipewire", "pipewire-pulse", "wireplumber",
    "gnome-keyring-daemon", "at-spi-bus-launcher", "at-spi2-registryd", "xdg-desktop-portal",
    "xdg-desktop-portal-gnome", "xdg-desktop-portal-gtk", "xdg-document-portal", "xdg-permission-store",
    "gsd-xsettings", "gsd-power", "gsd-media-keys", "polkitd", "sshd", "login", "kwin_wayland", "plasmashell",
    "sddm", "ollama", "ollama_llama_server", "mutter-x11-frames", "gnome-shell-calendar-server", "ibus-daemon",
    "ibus-portal", "ibus-x11", "goa-daemon", "goa-identity-service", "dconf-service", "gcr-ssh-agent", "ssh-agent",
    "gpg-agent", "flatpak-session-helper", "flatpak-portal", "gvfsd", "systemd-journald",
})
# user services that the desktop itself needs (settings, keys, sandboxes, file access) — never "background junk"
PROTECTED_UNIT_PREFIXES = ("dconf", "gcr-ssh-agent", "ssh-agent", "gpg-agent", "flatpak-", "xdg-", "at-spi", "gvfs",
                           "pipewire", "wireplumber", "dbus", "gnome-session", "gnome-keyring", "org.gnome.",
                           "org.freedesktop.", "p11-kit", "friday", "evolution-source-registry")
HELPER_NAMES = frozenset({"chrome_crashpad_handler", "crashpad_handler", "xdg-dbus-proxy"})
# programs F.R.I.D.A.Y. itself calls — the packages owning them are never "unneeded" (voice speed, reels, windows, root)
FRIDAY_BINARIES = ("ffmpeg", "ffprobe", "gdbus", "pkexec", "sudo", "gtk-launch", "xdg-open", "wl-copy", "wl-paste",
                   "notify-send", "paplay", "pw-play", "aplay", "espeak-ng", "sox", "mpv", "git", "flatpak", "zypper",
                   "rpm", "systemctl", "journalctl", "ollama", "snapper", "python3", "gsettings", "gnome-extensions",
                   "tesseract", "code")
# zypper calls these "unneeded" only because nothing *requires* them — yet they are the translations, fonts, branding
# and thumbnails the user sees every day
UNNEEDED_KEEP_RE = re.compile(r"(-lang|-fonts?|-branding-.*|-thumbnailer|^ffmpeg.*|^gnome-browser-connector|-icon-theme)$")
# packages whose removal breaks the desktop, the package manager, or F.R.I.D.A.Y. itself
PROTECTED_PACKAGES = frozenset({
    "gnome-shell", "mutter", "gdm", "gnome-session", "gnome-session-wayland", "gnome-control-center", "nautilus",
    "systemd", "glibc", "bash", "coreutils", "sudo", "polkit", "zypper", "rpm", "libzypp", "NetworkManager",
    "kernel-default", "grub2", "dracut", "snapper", "btrfsprogs", "pipewire", "wireplumber", "ollama",
    "python313", "python3", "xwayland", "gnome-terminal", "gnome-console",
})


def fmt_bytes(n: float) -> str:
    n = float(n or 0)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if abs(n) < 1024 or unit == "TB":
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024
    return f"{n:.1f} TB"


def _tree_size(path: Path) -> tuple:
    """(bytes, files) of a directory tree; never follows symlinks, skips what it cannot read."""
    total = files = 0
    stack = [str(path)]
    while stack:
        cur = stack.pop()
        try:
            with os.scandir(cur) as it:
                for e in it:
                    try:
                        if e.is_dir(follow_symlinks=False):
                            stack.append(e.path)
                        else:
                            st = e.stat(follow_symlinks=False)
                            total += st.st_size
                            files += 1
                    except OSError:
                        continue
        except OSError:
            continue
    return total, files


def _within(path: Path, base: Path) -> bool:
    try:
        path.resolve().relative_to(base.resolve())
        return True
    except (ValueError, OSError):
        return False


# ═════════════════════════════════════════════════════════════════════════════
# Background processes & package health — helpers and chat/voice intents
# ═════════════════════════════════════════════════════════════════════════════

PROC_ROOT = Path("/proc")
UNIT_RE = re.compile(r"^[A-Za-z0-9:_.@\\-]+\.service$")
PKG_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._+-]*$")
C_ENV = {"LC_ALL": "C", "LANG": "C"}            # rpm/zypper output parsed in English, shown translated
# a process tree's root is the first ancestor whose parent is one of these launchers
LAUNCHERS = frozenset({"systemd", "init", "gnome-shell", "gnome-session-binary", "gnome-session-service",
                       "gdm-wayland-session", "gdm-x-session", "sshd", "login", "kwin_wayland", "plasmashell"})
# wrapper / interpreter names that say nothing about which program it is
GENERIC_NAMES = frozenset({"bash", "sh", "dash", "zsh", "env", "bwrap", "flatpak-bwrap", "python", "python3",
                           "node", "electron", "java", "AppRun", "xdg-dbus-proxy", "zypak-sandbox", "zypak-helper"})
ALL_TARGETS = frozenset({"wszystkie", "wszystko", "wszystkich", "all", "*"})
SAFE_PKG_TARGETS = frozenset({"bezpieczne", "osierocone", "safe", "orphans"})
UNNEEDED_TARGETS = frozenset({"niepotrzebne", "zbedne", "unneeded"})
RECENT_S = 900                                   # numbers from a listing stay valid for 15 min
SYSTEM_UNIT_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9@._:-]*\.service$")
# system services whose disabling breaks booting, login, networking, privileges or protection — never via chat
PROTECTED_SYSTEM_UNITS = ("systemd-", "dbus", "polkit", "NetworkManager", "gdm", "display-manager", "user@", "getty@",
                          "ollama", "firewalld", "apparmor", "auditd", "sshd", "wickedd", "wicked", "udisks2", "upower",
                          "accounts-daemon", "rtkit-daemon", "chronyd", "snapperd", "zypp", "packagekit", "friday")


def _cgroup_of(pid: int) -> str:
    try:
        for line in (PROC_ROOT / str(pid) / "cgroup").read_text(encoding="utf-8").splitlines():
            if line.startswith("0::"):
                return line[3:].strip()
    except OSError:
        pass
    return ""


def _unescape_unit(unit: str) -> str:
    return re.sub(r"\\x([0-9a-fA-F]{2})", lambda m: chr(int(m.group(1), 16)), unit)


def classify_cgroup(cg: str) -> tuple:
    """systemd puts every user process into a unit → (kind, unit).
    app.slice/*.service = background service, app.slice/app-*.scope = launched application,
    session.slice/org.gnome.Shell@ = started by the shell, other session.slice units = the desktop session itself."""
    parts = [p for p in (cg or "").split("/") if p]
    for sl in ("app.slice", "background.slice"):
        if sl in parts:
            i = parts.index(sl)
            unit = parts[i + 1] if i + 1 < len(parts) else ""
            if unit.startswith("app-dbus"):             # D-Bus-activated desktop service (notifications, accounts…)
                return "dbus", unit
            return ("service" if unit.endswith(".service") else "app"), unit
    if "session.slice" in parts:
        i = parts.index("session.slice")
        unit = parts[i + 1] if i + 1 < len(parts) else ""
        return ("shell" if unit.startswith("org.gnome.Shell@") else "session"), unit
    return "session", parts[-1] if parts else ""


def _scope_app_id(unit: str) -> str:
    m = re.match(r"^app-(?:gnome-|flatpak-|kde-)?(.+?)(?:-\d+)?\.scope$", _unescape_unit(unit or ""))
    return m.group(1) if m else ""


def _program_label(names: List[str], cmdlines: List[List[str]]) -> str:
    """The most telling name of a process group: commonest non-wrapper name, else an app dir from the cmdline."""
    counts: Dict[str, int] = {}
    for n in names:
        if n and n not in GENERIC_NAMES:
            counts[n] = counts.get(n, 0) + 1
    if counts:
        return max(counts, key=lambda k: counts[k])
    for argv in cmdlines:
        for a in argv[1:]:
            if a.startswith("-") or "/" not in a:
                continue
            p = Path(a)
            stem = p.parent.name if p.name in ("app", "app.asar", "main.js", "index.js", "resources", "__main__.py") else p.stem
            if stem:
                return stem
    return names[0] if names else "?"


def _rpm_name(nevra: str) -> str:
    """pipewire-spa-plugins-0_2-1.6.11-1.1.x86_64 → pipewire-spa-plugins-0_2"""
    parts = nevra.rsplit("-", 2)
    return parts[0] if len(parts) == 3 else nevra


_PL = str.maketrans("ąćęłńóśźż", "acelnoszz")


def _fold(text: str) -> str:
    return (text or "").lower().translate(_PL)


_KILL_VERBS = frozenset({"usun", "zakoncz", "zamknij", "wylacz", "zabij", "ubij", "zatrzymaj", "wyczysc", "kill", "stop",
                         "wywal", "skasuj", "zakonczy", "pozamykaj", "powylaczaj", "pozabijaj"})
_SHOW_VERBS = frozenset({"pokaz", "wyswietl", "jakie", "ktore", "lista", "sprawdz", "co", "wylistuj", "wypisz", "znajdz",
                         "przeskanuj", "czy", "ile", "jaki", "wymien"})
_BG_STOP = frozenset({
    "proces", "procesy", "procesow", "procesu", "procesami", "w", "tle", "dzialajace", "dzialajacy", "dzialajacych",
    "dzialajaca", "dziala", "dzialaja", "pracujace", "pracuja", "ktore", "dane", "te", "ten", "ta", "to", "tych", "tego",
    "aplikacje", "aplikacji", "aplikacja", "programy", "program", "programow", "uslugi", "usluge", "uslug", "zadania",
    "mi", "prosze", "i", "oraz", "a", "numer", "numery", "nr", "pozycje", "pozycja", "pozycji", "pozycjach", "z", "ze",
    "listy", "na", "sa", "jest", "mam", "moje", "moich", "teraz", "obecnie", "cos", "jakies", "sie", "uruchomione",
    "uruchomionych", "ukryte", "ukrytych", "niewidoczne", "bez", "okna", "okien", "demony", "demon", "u", "mnie",
    "systemu", "systemie", "wszystkie_w_tle", "please", "background", "processes", "process", "the", "in"})


def care_intent(text: str, bg_recent: bool = False, pkg_recent: bool = False) -> Optional[Dict[str, Any]]:
    """Chat/voice shortcuts answered without the model:
      'usuń dane procesy działające w tle' → list + ask which · 'zakończ procesy w tle: pandaos, tracker' → end those
      'zakończ 2 i 4' (right after a listing) → end by number · 'usuń wadliwe pakiety' → repair
      'pokaż uszkodzone pakiety' → scan · 'usuń niepotrzebne pakiety' / 'usuń osierocone pakiety' → remove that set
    Returns {"kind": "bg"|"pkg", "action": ..., "targets": [...], "force": bool} or None."""
    t = _fold(text).strip(" .!?")
    words = re.findall(r"[a-z0-9][a-z0-9._+-]*", t)
    if not words:
        return None
    first = words[1] if words[0] in ("prosze", "friday", "hej") and len(words) > 1 else words[0]
    kill = first in _KILL_VERBS or any(w in _KILL_VERBS for w in words[:3])
    force = bool(re.search(r"\b(zabij|ubij|kill|wymus\w*|natychmiast|sila|silowo|pozabijaj)\b", t))

    soft = re.search(r"\b(oprogramowani|soft\w*|bibliotek)", t) and \
        re.search(r"integralno|wadliw|uszkodz|zepsut|popsut|osierocon|porzucon|nie tak", t)
    if re.search(r"\b(pakiet|paczk|zaleznos|rpm)", t) or soft:
        broken = re.search(r"wadliw|uszkodz|zepsut|popsut|bledn|niespelnion|broken|niedzialaj|problem|integralno|nie tak", t)
        unneeded = re.search(r"niepotrzebn|zbedn|nieuzywan|unneeded", t)
        orphan = re.search(r"osierocon|porzucon|orphan|bez repozytori", t)
        remove = re.search(r"\b(usun|odinstaluj|wyczysc|wywal|skasuj|pozbadz)\w*", t)
        fix = re.search(r"\b(napraw|popraw|fix)\w*", t)
        if broken or unneeded or orphan:
            if first in _SHOW_VERBS and not (remove or fix):
                return {"kind": "pkg", "action": "scan", "targets": [], "force": False}
            if remove and not broken and unneeded:
                return {"kind": "pkg", "action": "remove", "targets": ["niepotrzebne"], "force": False}
            if remove and not broken and orphan:
                return {"kind": "pkg", "action": "remove", "targets": ["bezpieczne"], "force": False}
            if remove or fix:
                return {"kind": "pkg", "action": "repair", "targets": [], "force": False}
            return {"kind": "pkg", "action": "scan", "targets": [], "force": False}
        if pkg_recent and remove:                     # "usuń pakiety 1 i 3" right after a scan
            rest = [w for w in words if w not in _KILL_VERBS and w not in _BG_STOP
                    and not re.match(r"^(pakiet|paczk|odinstaluj)", w)]
            if rest and all(w.isdigit() for w in rest):
                return {"kind": "pkg", "action": "remove", "targets": rest, "force": False}
        return None

    bg = "w tle" in t or re.search(r"\b(ukryt|niewidoczn)\w* (proces|program|aplikacj)", t) \
        or (re.search(r"(proces|program|aplikacj)\w*.{0,60}\b(bez|nie maj\w*|nie ma)( zadnego| otwart\w*)? okn", t)
            and re.search(r"dziala|siedz|pracuj|chodz|zajmuj|zjada|zuzyw|pamiec|uruchomion", t)) \
        or re.search(r"\bbackground (process|task)", t)
    if bg and re.search(r"proces|program|aplikacj|uslug|zadani|demon|wszystk|dziala|uruchomion|task", t):
        if not kill:
            return {"kind": "bg", "action": "list", "targets": [], "force": False}
        targets = []
        for w in words:
            if w in _KILL_VERBS or w in _BG_STOP or w in _SHOW_VERBS or w in ("wymus", "natychmiast", "sila", "silowo"):
                continue
            targets.append("wszystkie" if w in ALL_TARGETS else w)
        return {"kind": "bg", "action": "end" if targets else "ask", "targets": list(dict.fromkeys(targets)), "force": force}
    if re.search(r"\b(zbuduj|przebuduj|skompiluj|odbuduj)\w*", t) and "vmware" in t:
        return {"kind": "svc", "action": "rebuild", "targets": ["vmware.service"], "force": False}
    unit_m = re.search(r"\b([A-Za-z0-9][A-Za-z0-9@._:-]*\.service)\b", text or "")
    failed_words = re.search(r"z bledem|z bledami|\bblad|\bbled|failed|padl|nie dziala|niedzialaj|uszkodz|wadliw|awari|"
                             r"nie startuj", t)
    svc_remove = re.search(r"\b(usun|wylacz|zatrzymaj|dezaktywuj|wywal|skasuj|disable|wyrzuc)\w*", t)
    svc_look = re.search(r"\b(napraw|sprawdz|dlaczego|czemu|diagnoz|pokaz|jakie|ktore|co z)\w*", t)
    if (unit_m and (failed_words or svc_remove or svc_look)) or \
            (re.search(r"\buslug\w*|\bserwis\w*", t) and failed_words):      # "uruchom usługę X" stays with the model
        unit = unit_m.group(1) if unit_m else ""
        if svc_remove:
            return {"kind": "svc", "action": "disable", "targets": [unit] if unit else [], "force": False}
        return {"kind": "svc", "action": "diagnose", "targets": [unit] if unit else [], "force": False}
    if bg_recent and kill:                            # "zakończ 2 i 4" / "zakończ wszystkie" right after a listing
        rest = [w for w in words if w not in _KILL_VERBS and w not in _BG_STOP]
        if rest and all(w.isdigit() or w in ALL_TARGETS for w in rest):
            return {"kind": "bg", "action": "end", "force": force,
                    "targets": list(dict.fromkeys("wszystkie" if w in ALL_TARGETS else w for w in rest))}
    return None


# ═════════════════════════════════════════════════════════════════════════════
# Resources (Stacer "Resources" + dashboard)
# ═════════════════════════════════════════════════════════════════════════════

class ResourceMonitor:
    """Samples the machine once per `interval` s and keeps the last `seconds` samples (default 60)."""

    def __init__(self, seconds: int = 60, interval: float = 1.0):
        self.interval = interval
        self.samples: deque = deque(maxlen=seconds)
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._prev_disk = self._prev_net = None
        self._prev_t = 0.0
        if psutil is not None:
            psutil.cpu_percent(percpu=True)          # prime: the first call always returns 0

    @property
    def running(self) -> bool:
        return bool(self._thread and self._thread.is_alive())

    def start(self) -> None:
        if psutil is None or self.running:
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, name="friday-resources", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()

    def _loop(self) -> None:
        while not self._stop.wait(self.interval):
            try:
                self.sample()
            except Exception:
                pass

    def sample(self) -> Dict[str, Any]:
        now = time.monotonic()
        cores = psutil.cpu_percent(percpu=True)
        vm, sw = psutil.virtual_memory(), psutil.swap_memory()
        try:
            disk = psutil.disk_io_counters()
        except Exception:
            disk = None
        net = psutil.net_io_counters()
        dt = (now - self._prev_t) if self._prev_t else 0.0
        rd = wr = rx = tx = 0.0
        if dt > 0:
            if disk is not None and self._prev_disk is not None:
                rd = max(0, disk.read_bytes - self._prev_disk.read_bytes) / dt
                wr = max(0, disk.write_bytes - self._prev_disk.write_bytes) / dt
            if self._prev_net is not None:
                rx = max(0, net.bytes_recv - self._prev_net.bytes_recv) / dt
                tx = max(0, net.bytes_sent - self._prev_net.bytes_sent) / dt
        self._prev_t, self._prev_disk, self._prev_net = now, disk, net
        try:
            load1 = os.getloadavg()[0]
        except OSError:
            load1 = 0.0
        if not dt:          # first call only primes the counters (psutil's first CPU reading is meaningless)
            return {}
        s = {"t": time.time(), "cpu": sum(cores) / max(1, len(cores)), "cores": cores,
             "mem": vm.percent, "mem_used": vm.total - vm.available, "mem_total": vm.total,
             "swap": sw.percent, "disk_read": rd, "disk_write": wr, "net_rx": rx, "net_tx": tx, "load1": load1}
        with self._lock:
            self.samples.append(s)
        return s

    def history(self) -> List[Dict[str, Any]]:
        with self._lock:
            return list(self.samples)

    def summary(self) -> str:
        h = self.history()
        if len(h) < 2:
            for _ in range(4):                        # not running yet (CLI, tests): take a short sample
                self.sample()
                time.sleep(0.4)
            h = self.history()
        n = len(h)
        avg = lambda k: sum(s[k] for s in h) / n
        peak = lambda k: max(s[k] for s in h)
        cores = len(h[-1]["cores"])
        core_txt = ", ".join(f"#{i}: {sum(s['cores'][i] for s in h) / n:.0f}%/{max(s['cores'][i] for s in h):.0f}%"
                             for i in range(cores))
        last = h[-1]
        lines = [
            f"Zasoby — ostatnie {n} s (próbka co {self.interval:.0f} s)",
            f"CPU: średnio {avg('cpu'):.0f}%, maks. {peak('cpu'):.0f}%, teraz {last['cpu']:.0f}% | load {last['load1']:.2f}",
            f"Rdzenie (śr./maks.): {core_txt}",
            f"RAM: {fmt_bytes(last['mem_used'])} / {fmt_bytes(last['mem_total'])} ({last['mem']:.0f}%, maks. {peak('mem'):.0f}%) | swap {last['swap']:.0f}%",
            f"Dysk: odczyt śr. {fmt_bytes(avg('disk_read'))}/s (maks. {fmt_bytes(peak('disk_read'))}/s), "
            f"zapis śr. {fmt_bytes(avg('disk_write'))}/s (maks. {fmt_bytes(peak('disk_write'))}/s)",
            f"Sieć: ↓ śr. {fmt_bytes(avg('net_rx'))}/s (maks. {fmt_bytes(peak('net_rx'))}/s), "
            f"↑ śr. {fmt_bytes(avg('net_tx'))}/s (maks. {fmt_bytes(peak('net_tx'))}/s)",
        ]
        return "\n".join(lines)


# ═════════════════════════════════════════════════════════════════════════════
# The toolkit
# ═════════════════════════════════════════════════════════════════════════════

class SystemCare:
    def __init__(self, os_tools, confirm: Optional[Confirm] = None):
        """os_tools: core.opensuse_tools.OpenSUSETools (executor + root elevation). confirm(command, reason) -> bool."""
        self.os_tools = os_tools
        self.executor = os_tools.executor
        self._confirm = confirm
        self.monitor = ResourceMonitor()
        self._proc_cache: Dict[int, Any] = {}
        self.window_pids: Callable[[], Optional[set]] = self._window_pids   # tests replace it
        self._bg_last: List[Dict[str, Any]] = []
        self._bg_ts = 0.0
        self._pkg_last: Dict[str, Any] = {}
        self._pkg_ts = 0.0

    def confirm(self, command: str, reason: str) -> bool:
        cb = self._confirm or getattr(self.executor, "confirmation_callback", None)
        if cb is None:
            return input(f"{reason}\n  {command}\nWykonać? [y/N]: ").strip().lower() == "y"
        return bool(cb(command, reason))

    # ── Cleaner ───────────────────────────────────────────────────────────────

    def _user_targets(self) -> List[Dict[str, Any]]:
        items = [{"key": "trash", "label": "Kosz", "paths": [TRASH_DIR / "files", TRASH_DIR / "info", TRASH_DIR / "expunged"],
                  "note": "pliki usunięte do kosza — nie da się ich potem przywrócić", "default": True}]
        try:
            entries = sorted(CACHE_DIR.iterdir(), key=lambda p: p.name.lower())
        except OSError:
            entries = []
        for p in entries:
            if p.is_symlink() or not p.is_dir():
                continue
            if p.name == "thumbnails":
                items.insert(0, {"key": "thumbnails", "label": "Miniatury", "paths": [p], "note": CACHE_NOTES["thumbnails"],
                                 "default": True})
                continue
            items.append({"key": f"cache:{p.name}", "label": f"Cache: {p.name}", "paths": [p],
                          "note": PROTECTED_CACHE.get(p.name) or CACHE_NOTES.get(p.name, CACHE_NOTE),
                          "protected": p.name in PROTECTED_CACHE, "default": False})
        return items

    def scan(self, include_protected_sizes: bool = False) -> Dict[str, Any]:
        """Sizes of everything the cleaner can free (protected caches listed, not sized, not cleanable)."""
        rows: List[Dict[str, Any]] = []
        for it in self._user_targets():
            row = {k: it.get(k) for k in ("key", "label", "note", "default")}
            row.update(root=False, protected=bool(it.get("protected")))
            if row["protected"] and not include_protected_sizes:
                row.update(size=None, files=None)
            else:
                size = files = 0
                for p in it["paths"]:
                    if p.is_dir():
                        b, f = _tree_size(p)
                        size, files = size + b, files + f
                row.update(size=size, files=files)
            rows.append(row)

        jsize = None
        res = self.executor.run_argv(["journalctl", "-q", "--disk-usage"], timeout=20)
        m = re.search(r"take up ([\d.,]+)\s*([KMGT]?)B?", res.get("stdout", ""))
        if m:
            mult = {"": 1, "K": 1024, "M": 1024 ** 2, "G": 1024 ** 3, "T": 1024 ** 4}[m.group(2)]
            jsize = int(float(m.group(1).replace(",", ".")) * mult)
        rows.append({"key": "journal", "label": "Dziennik systemd (journald)", "size": jsize, "files": None, "root": True,
                     "protected": False, "default": False,
                     "note": "usuwa zarchiwizowane wpisy starsze niż 7 dni; bieżący dziennik zostaje"})
        zs, zf = _tree_size(ZYPP_CACHE) if ZYPP_CACHE.is_dir() else (0, 0)
        rows.append({"key": "zypper", "label": "Cache zypper (pobrane pakiety, metadane)", "size": zs, "files": zf,
                     "root": True, "protected": False, "default": False,
                     "note": "metadane repozytoriów pobiorą się przy następnym odświeżeniu (wymaga sieci)"})
        cs, cf = _tree_size(COREDUMP_DIR) if COREDUMP_DIR.is_dir() else (0, 0)
        rows.append({"key": "coredumps", "label": "Zrzuty awarii (coredump)", "size": cs, "files": cf, "root": True,
                     "protected": False, "default": False, "note": "zapisy pamięci programów, które się wysypały"})
        kernels = self._installed_kernels()
        rows.append({"key": "kernels", "label": f"Stare jądra Linux (zainstalowane: {len(kernels)})", "size": None,
                     "files": None, "root": True, "protected": False, "default": False,
                     "note": "zypper purge-kernels — zostawia bieżące i najnowsze jądro (ustawienie multiversion.kernels)"})
        total = sum(r["size"] or 0 for r in rows if not r["protected"])
        return {"ok": True, "items": rows, "total": total, "kernels": kernels}

    def _installed_kernels(self) -> List[str]:
        res = self.executor.run_argv(["rpm", "-q", "--qf", "%{NAME}-%{VERSION}-%{RELEASE}\\n", "kernel-default"], timeout=20)
        return [l.strip() for l in res.get("stdout", "").splitlines() if l.strip().startswith("kernel-default-")]

    def scan_text(self) -> str:
        sc = self.scan()
        lines = ["Czyszczenie systemu — co można zwolnić:"]
        small = []
        for r in sc["items"]:
            if r["protected"] or r["size"] == 0:
                continue
            if r["key"].startswith("cache:") and (r["size"] or 0) < 50 * 1024 ** 2:
                small.append(r)                       # keep the model's context short: tiny caches go in one line
                continue
            size = "?" if r["size"] is None else fmt_bytes(r["size"])
            note = "" if r["note"] == CACHE_NOTE else f" — {r['note']}"
            lines.append(f"  [{r['key']}] {r['label']}: {size}{' (root)' if r['root'] else ''}{note}")
        if small:
            lines.append(f"  [cache] pozostałe drobne cache aplikacji ({len(small)} pozycji): "
                         f"{fmt_bytes(sum(r['size'] or 0 for r in small))} (klucz „cache” = wszystkie niechronione cache)")
        lines.append("  Cache aplikacji: po usunięciu programy pierwszy raz uruchomią się wolniej.")
        prot = [r["label"].replace("Cache: ", "") for r in sc["items"] if r["protected"]]
        if prot:
            lines.append("Chronione (nie czyszczę — modele AI i dane w użyciu): " + ", ".join(prot))
        lines.append(f"Razem do odzyskania (znane rozmiary): {fmt_bytes(sc['total'])}. "
                     "Wyczyść: clean_system(items=[klucze]) — np. thumbnails, trash, cache:pip, journal, zypper.")
        return "\n".join(lines)

    @staticmethod
    def _purge_contents(directory: Path, base: Path) -> tuple:
        """Delete everything inside `directory` (not the directory itself). Refuses symlinked/escaping targets."""
        freed = removed = 0
        errors: List[str] = []
        if directory.is_symlink() or not directory.is_dir():
            return 0, 0, []
        if not _within(directory, base) or directory.resolve() == base.resolve():
            return 0, 0, [f"{directory}: poza dozwolonym katalogiem"]
        for e in list(os.scandir(directory)):
            p = Path(e.path)
            try:
                if e.is_dir(follow_symlinks=False):
                    size, n = _tree_size(p)
                    shutil.rmtree(p)                      # fd-based on Linux: does not follow symlinks
                else:
                    st = e.stat(follow_symlinks=False)
                    size, n = st.st_size, 1
                    p.unlink()
                freed += size
                removed += n
            except OSError as ex:
                errors.append(f"{p.name}: {ex.strerror or ex}")
        return freed, removed, errors

    def clean(self, keys: Iterable[str]) -> Dict[str, Any]:
        """Clean the chosen scan items. User-level items: one confirmation for all; root items: Bezpiecznik + polkit."""
        keys = [str(k).strip() for k in (keys or []) if str(k).strip()]
        if "cache" in keys:                            # "all unprotected app caches"
            keys = [k for k in keys if k != "cache"] + [t["key"] for t in self._user_targets()
                                                       if t["key"].startswith("cache:") and not t.get("protected")]
        targets = {t["key"]: t for t in self._user_targets()}
        report: Dict[str, Any] = {"ok": True, "freed": 0, "done": [], "skipped": [], "errors": []}
        user_items = []
        for k in dict.fromkeys(keys):
            if k in ("journal", "zypper", "coredumps", "kernels"):
                continue
            t = targets.get(k)
            if t is None:
                report["skipped"].append(f"{k}: nie ma takiej pozycji")
            elif t.get("protected"):
                report["skipped"].append(f"{t['label']}: chronione — {t['note']}")
            else:
                user_items.append(t)
        if user_items:
            sizes = {t["key"]: sum(_tree_size(p)[0] for p in t["paths"] if p.is_dir()) for t in user_items}
            listing = "\n".join(f"• {t['label']} — {fmt_bytes(sizes[t['key']])}" for t in user_items)
            if self.confirm(listing, f"Trwałe usunięcie zawartości ({fmt_bytes(sum(sizes.values()))}). Tego nie da się cofnąć."):
                for t in user_items:
                    base = TRASH_DIR if t["key"] == "trash" else CACHE_DIR
                    freed = 0
                    for p in t["paths"]:
                        f, _n, errs = self._purge_contents(p, base)
                        freed += f
                        report["errors"] += [f"{t['label']}: {e}" for e in errs[:5]]
                    report["freed"] += freed
                    report["done"].append(f"{t['label']}: zwolniono {fmt_bytes(freed)}")
            else:
                report["skipped"] += [f"{t['label']}: anulowano" for t in user_items]
        root_cmds = {
            "journal": (["journalctl", "--vacuum-time=7d"], "Czyszczenie starych wpisów dziennika systemd (starsze niż 7 dni)"),
            "zypper": (["zypper", "--non-interactive", "clean", "--all"], "Czyszczenie cache zypper"),
            "coredumps": (["find", str(COREDUMP_DIR), "-mindepth", "1", "-type", "f", "-delete"],
                          "Usunięcie zrzutów awarii (coredump)"),
            "kernels": (["zypper", "--non-interactive", "purge-kernels"],
                        "Usunięcie starych jąder (zostaje bieżące i najnowsze)"),
        }
        for k in [k for k in dict.fromkeys(keys) if k in root_cmds]:
            argv, reason = root_cmds[k]
            before = None
            if k == "zypper":
                before = _tree_size(ZYPP_CACHE)[0]
            elif k == "coredumps":
                before = _tree_size(COREDUMP_DIR)[0]
            res = self.os_tools._run_root(argv, reason, 1800 if k == "kernels" else 300)
            if res.get("blocked") or not res.get("success"):
                report["skipped" if res.get("blocked") else "errors"].append(
                    f"{reason}: {(res.get('stderr') or '').strip()[:200] or 'nie powiodło się'}")
                continue
            freed_txt = ""
            if before is not None:
                after = _tree_size(ZYPP_CACHE if k == "zypper" else COREDUMP_DIR)[0]
                report["freed"] += max(0, before - after)
                freed_txt = f" — zwolniono {fmt_bytes(max(0, before - after))}"
            elif k == "journal":
                m = re.search(r"freed ([\d.,]+[KMGT]?B?)", (res.get("stdout", "") + res.get("stderr", "")))
                freed_txt = f" — zwolniono {m.group(1)}" if m else ""
            report["done"].append(reason + freed_txt)
        report["ok"] = not report["errors"]
        return report

    @staticmethod
    def clean_text(rep: Dict[str, Any]) -> str:
        lines = [f"Czyszczenie: zwolniono razem {fmt_bytes(rep['freed'])}."]
        lines += [f"✔ {d}" for d in rep["done"]]
        lines += [f"– {s}" for s in rep["skipped"]]
        lines += [f"❌ {e}" for e in rep["errors"]]
        return "\n".join(lines)

    # ── Startup apps ──────────────────────────────────────────────────────────

    @staticmethod
    def _read_desktop(path: Path) -> Dict[str, str]:
        cp = configparser.ConfigParser(interpolation=None, strict=False)
        cp.optionxform = str
        try:
            cp.read(path, encoding="utf-8")
            return dict(cp["Desktop Entry"]) if cp.has_section("Desktop Entry") else {}
        except (configparser.Error, OSError, UnicodeDecodeError):
            return {}

    @staticmethod
    def _entry_enabled(e: Dict[str, str]) -> bool:
        return (e.get("Hidden", "false").strip().lower() != "true"
                and e.get("X-GNOME-Autostart-enabled", "true").strip().lower() != "false")

    def list_startup(self) -> List[Dict[str, Any]]:
        found: Dict[str, Dict[str, Any]] = {}
        for d in reversed(AUTOSTART_SYSTEM):
            for p in sorted(d.glob("*.desktop")) if d.is_dir() else []:
                found[p.name] = {"id": p.name, "path": p, "source": "system", "system_path": p}
        for p in sorted(AUTOSTART_USER.glob("*.desktop")) if AUTOSTART_USER.is_dir() else []:
            prev = found.get(p.name, {})
            found[p.name] = {"id": p.name, "path": p, "source": "użytkownik", "system_path": prev.get("system_path")}
        desktop = (os.environ.get("XDG_CURRENT_DESKTOP") or "GNOME").split(":")
        rows = []
        for item in found.values():
            e = self._read_desktop(item["path"])
            if not e:
                continue
            only = [x for x in e.get("OnlyShowIn", "").split(";") if x]
            never = [x for x in e.get("NotShowIn", "").split(";") if x]
            applies = (not only or any(d in only for d in desktop)) and not any(d in never for d in desktop)
            rows.append({"id": item["id"], "name": e.get("Name", item["id"]), "exec": e.get("Exec", ""),
                         "comment": e.get("Comment", ""), "enabled": self._entry_enabled(e), "source": item["source"],
                         "has_system": bool(item["system_path"]), "applies": applies, "path": str(item["path"])})
        rows.sort(key=lambda r: (not r["applies"], r["name"].lower()))
        return rows

    def startup_text(self) -> str:
        rows = [r for r in self.list_startup() if r["applies"]]
        if not rows:
            return "Brak programów uruchamianych przy logowaniu."
        lines = ["Autostart (przy logowaniu do GNOME):"]
        for r in rows:
            lines.append(f"  {'✔' if r['enabled'] else '✖'} {r['name']} [{r['id']}] ({r['source']}) — {r['exec'][:80]}")
        return "\n".join(lines)

    @staticmethod
    def _write_entry(path: Path, src_text: str, updates: Dict[str, str]) -> None:
        """Rewrite [Desktop Entry] keys in `src_text` and write `path` atomically (0644)."""
        out, in_main, done = [], False, set()
        for line in src_text.splitlines():
            s = line.strip()
            if s.startswith("[") and s.endswith("]"):
                if in_main:
                    out += [f"{k}={v}" for k, v in updates.items() if k not in done]
                    done.update(updates)
                in_main = s == "[Desktop Entry]"
                out.append(line)
                continue
            key = s.split("=", 1)[0].strip() if "=" in s else None
            if in_main and key in updates:
                if key not in done:
                    out.append(f"{key}={updates[key]}")
                    done.add(key)
                continue
            out.append(line)
        if in_main:
            out += [f"{k}={v}" for k, v in updates.items() if k not in done]
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(f".{path.name}.tmp")
        tmp.write_text("\n".join(out) + "\n", encoding="utf-8")
        os.chmod(tmp, 0o644)
        os.replace(tmp, path)

    def set_startup(self, desktop_id: str, enabled: bool) -> Dict[str, Any]:
        desktop_id = (desktop_id or "").strip()
        if not desktop_id.endswith(".desktop"):
            desktop_id += ".desktop"
        if not DESKTOP_ID_RE.match(desktop_id):
            return {"ok": False, "error": f"Niepoprawny identyfikator: {desktop_id}"}
        if desktop_id == "friday-assistant.desktop":
            return {"ok": False, "error": "Autostartem F.R.I.D.A.Y. steruje przełącznik w Ustawieniach (usługa systemd) — /service on|off."}
        row = next((r for r in self.list_startup() if r["id"] == desktop_id), None)
        if row is None:
            return {"ok": False, "error": f"Nie ma takiego wpisu autostartu: {desktop_id}"}
        if row["enabled"] == enabled:
            return {"ok": True, "message": f"{row['name']}: już {'włączony' if enabled else 'wyłączony'}."}
        what = "WŁĄCZENIE" if enabled else "wyłączenie"
        if not self.confirm(f"{row['name']} [{desktop_id}]\nuruchamia: {row['exec']}",
                            f"Autostart: {what} programu przy logowaniu"):
            return {"ok": False, "blocked": True, "error": "Anulowano."}
        src = Path(row["path"])
        updates = {"Hidden": "false" if enabled else "true", "X-GNOME-Autostart-enabled": "true" if enabled else "false"}
        try:
            self._write_entry(AUTOSTART_USER / desktop_id, src.read_text(encoding="utf-8", errors="replace"), updates)
        except OSError as ex:
            return {"ok": False, "error": f"Zapis nie powiódł się: {ex}"}
        return {"ok": True, "message": f"{row['name']}: autostart {'włączony' if enabled else 'wyłączony'} (od następnego logowania)."}

    def _find_app(self, app: str) -> Optional[Dict[str, Any]]:
        """Best match for an app name / desktop id among installed .desktop files."""
        q = (app or "").strip().lower().removesuffix(".desktop")
        if not q:
            return None
        best = None
        for d in APP_DIRS:
            if not d.is_dir():
                continue
            for p in d.glob("*.desktop"):
                e = self._read_desktop(p)
                if not e or e.get("Type", "Application") != "Application" or not e.get("Exec"):
                    continue
                name = e.get("Name", "")
                stem = p.stem.lower()
                score = (3 if stem == q or name.lower() == q else
                         2 if stem.endswith("." + q) or name.lower().startswith(q) else
                         1 if q in name.lower() or q in stem else 0)
                if score and (best is None or score > best["score"]):
                    best = {"score": score, "path": p, "id": p.name, "name": name, "exec": e.get("Exec", ""),
                            "nodisplay": e.get("NoDisplay", "false").lower() == "true"}
            if best and best["score"] == 3:
                break
        return best

    def add_startup(self, app: str) -> Dict[str, Any]:
        found = self._find_app(app)
        if not found:
            return {"ok": False, "error": f"Nie znalazłam zainstalowanej aplikacji „{app}”."}
        if found["id"] == "friday-assistant.desktop":
            return {"ok": False, "error": "Autostartem F.R.I.D.A.Y. steruje przełącznik w Ustawieniach (/service on)."}
        target = AUTOSTART_USER / found["id"]
        if target.exists() and self._entry_enabled(self._read_desktop(target)):
            return {"ok": True, "message": f"{found['name']} już startuje przy logowaniu."}
        if not self.confirm(f"{found['name']} [{found['id']}]\nuruchamia: {found['exec']}",
                            "Autostart: dodanie programu, który będzie się uruchamiał przy każdym logowaniu"):
            return {"ok": False, "blocked": True, "error": "Anulowano."}
        try:
            self._write_entry(target, found["path"].read_text(encoding="utf-8", errors="replace"),
                              {"Hidden": "false", "X-GNOME-Autostart-enabled": "true"})
        except OSError as ex:
            return {"ok": False, "error": f"Zapis nie powiódł się: {ex}"}
        return {"ok": True, "message": f"Dodano do autostartu: {found['name']} (od następnego logowania)."}

    def remove_startup(self, desktop_id: str) -> Dict[str, Any]:
        """Delete a user autostart entry. For entries that override a system one this restores the system default."""
        desktop_id = (desktop_id or "").strip()
        if not desktop_id.endswith(".desktop"):
            desktop_id += ".desktop"
        if not DESKTOP_ID_RE.match(desktop_id) or desktop_id == "friday-assistant.desktop":
            return {"ok": False, "error": f"Nie mogę usunąć: {desktop_id}"}
        path = AUTOSTART_USER / desktop_id
        if not path.is_file() or path.is_symlink():
            return {"ok": False, "error": "To wpis systemowy — można go tylko wyłączyć (set_startup)."}
        row = next((r for r in self.list_startup() if r["id"] == desktop_id), {})
        restore = " Wróci ustawienie systemowe." if row.get("has_system") else ""
        if not self.confirm(str(path), f"Autostart: usunięcie wpisu {row.get('name', desktop_id)}.{restore}"):
            return {"ok": False, "blocked": True, "error": "Anulowano."}
        path.unlink()
        return {"ok": True, "message": f"Usunięto wpis autostartu {desktop_id}.{restore}"}

    # ── Services ──────────────────────────────────────────────────────────────

    def list_services(self, query: str = "", user: bool = False, state: str = "all") -> List[Dict[str, Any]]:
        base = ["systemctl", "--no-pager", "--no-legend", "--plain"] + (["--user"] if user else [])
        units = self.executor.run_argv(base + ["list-units", "--type=service", "--all"], timeout=30).get("stdout", "")
        files = self.executor.run_argv(base + ["list-unit-files", "--type=service"], timeout=30).get("stdout", "")
        enabled: Dict[str, str] = {}
        for line in files.splitlines():
            parts = line.split()
            if len(parts) >= 2:
                enabled[parts[0]] = parts[1]
        rows: Dict[str, Dict[str, Any]] = {}
        for line in units.splitlines():
            parts = line.split(None, 4)
            if len(parts) < 4 or not parts[0].endswith(".service"):
                continue
            rows[parts[0]] = {"unit": parts[0], "load": parts[1], "active": parts[2], "sub": parts[3],
                              "description": parts[4] if len(parts) > 4 else "", "enabled": enabled.get(parts[0], "")}
        for unit, st in enabled.items():                 # installed but never loaded (e.g. disabled)
            if unit not in rows and not unit.endswith("@.service"):
                rows[unit] = {"unit": unit, "load": "", "active": "inactive", "sub": "dead", "description": "", "enabled": st}
        q = (query or "").strip().lower()
        out = []
        for r in sorted(rows.values(), key=lambda r: r["unit"]):
            if q and q not in r["unit"].lower() and q not in r["description"].lower():
                continue
            if state == "running" and r["sub"] != "running":
                continue
            if state == "failed" and r["active"] != "failed":
                continue
            if state == "enabled" and r["enabled"] != "enabled":
                continue
            out.append(r)
        return out

    def services_text(self, query: str = "", user: bool = False, state: str = "all", limit: int = 40) -> str:
        rows = self.list_services(query, user, state)
        if not rows:
            return "Brak usług pasujących do filtra."
        lines = [f"Usługi systemd{' użytkownika' if user else ''}: {len(rows)}"
                 + (f" (filtr: {query})" if query else "") + (f" [{state}]" if state != "all" else "")]
        for r in rows[:limit]:
            mark = "●" if r["sub"] == "running" else ("✖" if r["active"] == "failed" else "○")
            lines.append(f"  {mark} {r['unit']} — {r['active']}/{r['sub']}, autostart: {r['enabled'] or '–'}"
                         + (f" — {r['description'][:60]}" if r["description"] else ""))
        if len(rows) > limit:
            lines.append(f"  … i {len(rows) - limit} więcej (zawęź filtrem). Zmiana stanu: manage_service.")
        return "\n".join(lines)

    # ── Processes ─────────────────────────────────────────────────────────────

    def list_processes(self, query: str = "", sort: str = "cpu", limit: int = 0) -> List[Dict[str, Any]]:
        """CPU% is measured between consecutive calls (first call: short 0.3 s sample)."""
        if psutil is None:
            return []
        first = not self._proc_cache
        live: Dict[int, Any] = {}
        for p in psutil.process_iter(["pid", "ppid", "name", "username", "uids", "memory_info", "cmdline", "status",
                                      "create_time"]):
            cached = self._proc_cache.get(p.pid)
            if cached is not None and cached.info.get("create_time") == p.info.get("create_time"):
                cached.info = p.info
                p = cached
            else:
                try:
                    p.cpu_percent(None)
                except psutil.Error:
                    continue
            live[p.pid] = p
        self._proc_cache = live
        if first:
            time.sleep(0.3)
        ncpu = psutil.cpu_count() or 1
        q = (query or "").strip().lower()
        rows = []
        for p in live.values():
            info = p.info
            name = info.get("name") or ""
            cmd = " ".join(info.get("cmdline") or [])
            if q and q not in name.lower() and q not in cmd.lower() and q != str(p.pid):
                continue
            try:
                cpu = p.cpu_percent(None) / ncpu
            except psutil.Error:
                continue
            mem = info.get("memory_info")
            uids = info.get("uids")
            rows.append({"pid": p.pid, "name": name, "user": info.get("username") or "", "cpu": cpu,
                         "mem": mem.rss if mem else 0, "status": info.get("status") or "", "cmdline": cmd,
                         "argv": info.get("cmdline") or [], "ppid": info.get("ppid") or 0,
                         "uid": uids.real if uids else -1, "create": info.get("create_time") or 0})
        key = {"cpu": lambda r: -r["cpu"], "mem": lambda r: -r["mem"], "pid": lambda r: r["pid"],
               "name": lambda r: r["name"].lower()}.get(sort, lambda r: -r["cpu"])
        rows.sort(key=key)
        return rows[:limit] if limit else rows

    def _protected_pids(self) -> set:
        pids = {0, 1, os.getpid(), os.getppid()}
        if psutil is not None:
            try:
                me = psutil.Process()
                pids.update(p.pid for p in me.parents())
                # F.R.I.D.A.Y.'s own helpers (TTS workers) run from the app dir; apps it launched stay killable
                app_dir = str(Path(__file__).resolve().parent)
                for ch in me.children(recursive=True):
                    try:
                        if any(app_dir in a for a in ch.cmdline()):
                            pids.add(ch.pid)
                    except psutil.Error:
                        continue
            except psutil.Error:
                pass
        return pids

    def end_process(self, pid: Optional[int] = None, name: str = "", force: bool = False) -> Dict[str, Any]:
        if psutil is None:
            return {"ok": False, "error": "Brak biblioteki psutil."}
        targets = []
        if pid not in (None, ""):
            try:
                targets = [psutil.Process(int(pid))]
            except (ValueError, psutil.Error):
                return {"ok": False, "error": f"Nie ma procesu o PID {pid}."}
        elif name:
            n = name.strip().lower()
            for p in psutil.process_iter(["name", "uids"]):
                if (p.info.get("name") or "").lower() == n:
                    targets.append(p)
            if not targets:
                return {"ok": False, "error": f"Nie ma działającego procesu o nazwie „{name}”."}
        else:
            return {"ok": False, "error": "Podaj pid albo name."}
        protected = self._protected_pids()
        uid = os.getuid()
        ok_targets, refused = [], []
        for p in targets[:25]:
            try:
                pname = p.name()
                if p.pid in protected:
                    refused.append(f"{pname} ({p.pid}): to F.R.I.D.A.Y. lub proces systemowy — chroniony")
                elif pname in PROTECTED_PROCESSES:
                    refused.append(f"{pname} ({p.pid}): kluczowy dla sesji/systemu — zakończenie wylogowałoby Cię lub zepsuło dźwięk/okna")
                elif p.uids().real != uid:
                    refused.append(f"{pname} ({p.pid}): należy do użytkownika {p.username()} — nie kończę cudzych/rootowych procesów "
                                   "(usługę zatrzymaj przez manage_service)")
                else:
                    ok_targets.append(p)
            except psutil.Error:
                continue
        if not ok_targets:
            return {"ok": False, "error": "; ".join(refused) or "Proces już nie istnieje."}
        sig = signal.SIGKILL if force else signal.SIGTERM
        listing = "\n".join(f"PID {p.pid}  {p.name()}  {' '.join(p.cmdline())[:140]}" for p in ok_targets)
        if not self.confirm(listing, f"Zakończenie {len(ok_targets)} proces(ów) sygnałem {'SIGKILL (natychmiast, bez zapisu)' if force else 'SIGTERM'}"
                                     " — niezapisane dane w tych programach przepadną"):
            return {"ok": False, "blocked": True, "error": "Anulowano."}
        for p in ok_targets:
            try:
                p.send_signal(sig)
            except psutil.Error:
                pass
        gone, alive = psutil.wait_procs(ok_targets, timeout=3)
        msg = f"Zakończono: {', '.join(f'{p.pid}' for p in gone) or 'żaden'}."
        if alive:
            msg += f" Nadal działa: {', '.join(str(p.pid) for p in alive)} — spróbuj force=true."
        if refused:
            msg += " Pominięto: " + "; ".join(refused)
        return {"ok": bool(gone), "message": msg, "ended": [p.pid for p in gone], "alive": [p.pid for p in alive]}

    # ── Background processes ──────────────────────────────────────────────────

    @staticmethod
    def _window_pids() -> Optional[set]:
        """PIDs that own a visible window (GNOME extension over D-Bus); None when windows cannot be listed."""
        try:
            from window_control import WindowControl
            res = WindowControl().list_windows()
        except Exception:
            return None
        if res.get("source") == "none":
            return None
        return {int(w["pid"]) for w in res.get("windows", []) if w.get("pid")}

    def background_groups(self) -> List[Dict[str, Any]]:
        """The user's processes grouped by program (process tree below a launcher) and classified by systemd unit:
        service = user service in the background · app = launched program (window True/False/None=unknown) ·
        session = part of the desktop session. background=True for services and programs without a window."""
        rows = [r for r in self.list_processes() if r["uid"] == os.getuid()]
        by_pid = {r["pid"]: r for r in rows}
        protected = self._protected_pids()
        own_unit = classify_cgroup(_cgroup_of(os.getpid()))[1]     # stopping that unit would stop F.R.I.D.A.Y. too
        windows = self.window_pids()

        def root_of(pid: int) -> int:
            seen = set()
            while pid not in seen:
                seen.add(pid)
                pp = by_pid[pid]["ppid"]
                if pp not in by_pid or pp <= 1 or by_pid[pp]["name"] in LAUNCHERS:
                    return pid
                pid = pp
            return pid

        groups: Dict[int, Dict[str, Any]] = {}
        for r in rows:
            g = groups.setdefault(root_of(r["pid"]), {"members": []})
            g["members"].append(r)
        out = []
        for root, g in groups.items():
            members = g["members"]
            rr = by_pid[root]
            kind, unit = classify_cgroup(_cgroup_of(root))
            if kind == "shell":                            # started by gnome-shell: an app, unless it is a shell extension
                kind = "session" if "gnome-shell/extensions" in rr["cmdline"] or rr["name"] in PROTECTED_PROCESSES else "app"
            pids = [m["pid"] for m in members]
            label = _scope_app_id(unit) if kind == "app" and _scope_app_id(unit) and \
                rr["name"] in GENERIC_NAMES else ""
            if kind == "service":
                label = unit.removesuffix(".service")
            label = label or _program_label([m["name"] for m in members], [m["argv"] for m in members])
            label = re.sub(r"(?i)[-_]?v?\d+(\.\d+)+.*\.appimage$|\.appimage$", "", label) or label
            reason = ""
            if protected & set(pids) or (kind == "service" and unit and unit == own_unit):
                reason = "tu działa F.R.I.D.A.Y. (albo jej okno/terminal/usługa)"
            elif kind == "dbus":
                reason = "usługa pulpitu uruchamiana przez D-Bus — po zakończeniu wróciłaby sama"
            elif kind == "session" or rr["name"] in PROTECTED_PROCESSES or rr["name"].startswith(("gsd-", "glycin")) \
                    or (kind == "service" and unit.startswith(PROTECTED_UNIT_PREFIXES)):
                reason = "część sesji GNOME — zakończenie zepsułoby pulpit, dźwięk, klucze albo okna"
            win = None if windows is None else bool(windows & set(pids))
            if rr["name"] in HELPER_NAMES:
                kind = "helper"                            # crash reporters / sandbox proxies live and die with their app
            out.append({
                "root": root, "create": rr["create"], "name": rr["name"], "label": label, "unit": unit, "kind": kind,
                "window": win, "pids": pids, "count": len(pids), "mem": sum(m["mem"] for m in members),
                "cpu": sum(m["cpu"] for m in members), "cmd": rr["cmdline"][:160], "protected": reason,
                "background": not reason and (kind == "service" or (kind == "app" and win is False)),
            })
        # an app's extra processes in the same scope (helpers, second instance window) share that scope's window
        windowed_units = {g["unit"] for g in out if g["window"] and g["unit"].endswith(".scope")}
        for g in out:
            if g["kind"] in ("app", "helper") and g["window"] is False and g["unit"] in windowed_units:
                g["window"] = True
            g["background"] = not g["protected"] and (g["kind"] == "service" or (g["kind"] == "app" and g["window"] is False))
        out.sort(key=lambda g: (not g["background"], -g["mem"]))
        return out

    def background_text(self, ask: bool = False, limit: int = 20) -> str:
        groups = self.background_groups()
        bg = [g for g in groups if g["background"]]
        self._bg_last, self._bg_ts = bg[:limit], time.time()
        windows_known = any(g["window"] is not None for g in groups)
        lines = []
        if bg:
            lines.append(f"Procesy w tle: {len(bg)} (razem {fmt_bytes(sum(g['mem'] for g in bg))} RAM)")
            for i, g in enumerate(bg[:limit], 1):
                what = f"usługa użytkownika {g['unit']}" if g["kind"] == "service" else "program bez okna"
                lines.append(f"  {i}. {g['label']} — {what}, {g['count']} proc., {fmt_bytes(g['mem'])}, CPU {g['cpu']:.1f}%")
            if len(bg) > limit:
                lines.append(f"  … i {len(bg) - limit} mniejszych.")
        else:
            lines.append("Nie ma żadnych procesów w tle do zakończenia.")
        windowed = [g["label"] for g in groups if g["window"] and not g["protected"]]
        if windowed:
            lines.append("Z otwartym oknem (zamykaj je przez „zamknij okno …”): " + ", ".join(dict.fromkeys(windowed)))
        if not windows_known:
            lines.append("⚠ Nie widzę listy okien (rozszerzenie F.R.I.D.A.Y. Windows nieaktywne) — "
                         "pokazuję tylko usługi w tle, programy z oknem i bez okna są nierozróżnialne.")
        prot = sum(1 for g in groups if g["protected"])
        lines.append(f"Chronione (sesja GNOME, F.R.I.D.A.Y.): {prot} grup — tych nie kończę.")
        if bg:
            lines.append("Które zakończyć? Powiedz np. „zakończ 1 i 3”, „zakończ procesy w tle: "
                         f"{bg[0]['label']}” albo „zakończ wszystkie w tle”." if ask else
                         "Zakończ: „zakończ 1 i 3” albo „zakończ wszystkie w tle”.")
        return "\n".join(lines)

    def bg_recent(self) -> bool:
        return bool(self._bg_last) and time.time() - self._bg_ts < RECENT_S

    @staticmethod
    def _tokens(targets: Any) -> List[str]:
        if isinstance(targets, (list, tuple, set)):
            raw = [str(t) for t in targets]
        else:
            raw = re.split(r"\s*(?:,|;|\s+i\s+|\s+oraz\s+|\s+and\s+)\s*|\s+", str(targets or ""))
        return [t.strip().strip("„”\"'.") for t in raw if t and t.strip().strip("„”\"'.")]

    def end_background(self, targets: Any, force: bool = False) -> Dict[str, Any]:
        """targets: numbers from the last listing, PIDs, program/service names, or 'wszystkie'."""
        if psutil is None:
            return {"ok": False, "error": "Brak biblioteki psutil."}
        toks = self._tokens(targets)
        if not toks:
            return {"ok": False, "error": "Podaj, które procesy w tle zakończyć (numery z listy, nazwy albo „wszystkie”)."}
        fresh = self.background_groups()
        chosen: Dict[int, Dict[str, Any]] = {}
        refused: List[str] = []
        unmatched: List[str] = []

        def take(g: Dict[str, Any], label: str) -> None:
            if g["protected"]:
                refused.append(f"{label}: {g['protected']}")
            elif g["window"]:
                refused.append(f"{label}: ma otwarte okno — powiedz „zamknij okno {g['label']}” (zapisze pracę)")
            elif not g["background"]:
                refused.append(f"{label}: nie wiem, czy ma okno (brak listy okien) — zakończ go po PID przez end_process")
            else:
                chosen[g["root"]] = g

        for t in toks:
            tl = _fold(t)
            if tl in ALL_TARGETS:
                if all(g["window"] is None for g in fresh):
                    refused.append("„wszystkie”: bez listy okien nie odróżnię programów w tle od otwartych — wskaż je po nazwie")
                    continue
                for g in fresh:
                    if g["background"]:
                        chosen[g["root"]] = g
                continue
            if tl.startswith("pid:") and tl[4:].isdigit():          # the window passes exact PIDs
                n = int(tl[4:])
                g = next((x for x in fresh if x["root"] == n), None)
                if g is None:
                    refused.append(f"PID {n}: już nie działa")
                else:
                    take(g, g["label"])
                continue
            if t.isdigit():
                n = int(t)
                if self.bg_recent() and 1 <= n <= len(self._bg_last):
                    old = self._bg_last[n - 1]
                    g = next((x for x in fresh if x["root"] == old["root"] and x["create"] == old["create"]), None)
                    if g is None:
                        refused.append(f"{n}. {old['label']}: już nie działa")
                    else:
                        take(g, f"{n}. {g['label']}")
                    continue
                g = next((x for x in fresh if n in x["pids"]), None)
                if g is None:
                    refused.append(f"{t}: nie ma takiej pozycji ani PID — najpierw „pokaż procesy w tle”")
                else:
                    take(g, f"PID {n} ({g['label']})")
                continue
            exact = [x for x in fresh if tl in (_fold(x["label"]), _fold(x["name"]), _fold(x["unit"]),
                                                _fold(x["unit"]).removesuffix(".service"))]

            def word_start(x: Dict[str, Any]) -> bool:      # "evolution" → evolution-calendar-factory; "ram" ≠ frames
                words = re.split(r"[^a-z0-9]+", " ".join(_fold(x[k]) for k in ("label", "name", "unit")))
                return any(w.startswith(tl) for w in words if w)
            matches = exact or ([x for x in fresh if word_start(x)] if len(tl) >= 4 else [])
            if not matches:
                if not any(_fold(x) in ALL_TARGETS for x in toks):   # next to "wszystkie" a stray word is just speech
                    refused.append(f"„{t}”: nie znalazłam takiego procesu")
                    unmatched.append(t)
                continue
            in_bg = [x for x in matches if x["background"]]
            for g in in_bg or matches[:1]:
                take(g, g["label"])
        if not chosen:
            return {"ok": False, "error": "; ".join(refused) or "Nic do zakończenia.",
                    "unmatched_only": bool(unmatched) and len(unmatched) == len(refused)}
        sel = list(chosen.values())
        listing = "\n".join(
            f"{g['label']} — " + (f"usługa {g['unit']} (systemctl --user stop)" if g["kind"] == "service"
                                  else f"{g['count']} proc., PID {g['root']}") + f", {fmt_bytes(g['mem'])}" for g in sel)
        how = "SIGKILL (natychmiast, bez zapisu)" if force else "SIGTERM / zatrzymanie usługi"
        if not self.confirm(listing, f"Zakończenie {len(sel)} procesów w tle ({how}) — niezapisane dane w nich przepadną"):
            return {"ok": False, "blocked": True, "error": "Anulowano."}
        protected = self._protected_pids()
        uid = os.getuid()
        procs, done, failed = [], [], []
        for g in sel:
            if g["kind"] == "service" and UNIT_RE.match(g["unit"]):
                try:
                    r = subprocess.run(["systemctl", "--user", "stop", "--", g["unit"]],
                                       capture_output=True, text=True, timeout=30)
                    ok = r.returncode == 0
                except (OSError, subprocess.SubprocessError) as e:
                    ok, r = False, None
                    failed.append(f"{g['label']}: {e}")
                if ok:
                    done.append(g["label"])
                    if not force:
                        continue
                elif r is not None:
                    failed.append(f"{g['label']}: {(r.stderr or '').strip()[:160]}")
                    continue
            for pid in g["pids"]:
                if pid in protected:
                    continue
                try:
                    p = psutil.Process(pid)
                    if p.uids().real != uid or (pid == g["root"] and p.create_time() != g["create"]):
                        continue                          # PID reused by another program in the meantime
                    p.send_signal(signal.SIGKILL if force else signal.SIGTERM)
                    procs.append(p)
                except psutil.Error:
                    continue
            if g["kind"] != "service":
                done.append(g["label"])
        _gone, alive = psutil.wait_procs(procs, timeout=3) if procs else ([], [])
        msg = f"Zakończono w tle: {', '.join(done) or 'nic'}."
        if alive:
            msg += f" Nadal działa {len(alive)} proc. (PID {', '.join(str(p.pid) for p in alive[:8])}) — powiedz „zabij …”, żeby wymusić."
        if failed:
            msg += " Błędy: " + "; ".join(failed)
        if refused:
            msg += " Pominięto: " + "; ".join(refused)
        if any(g["kind"] == "service" for g in sel):
            msg += (" Uwaga: usługi uruchamiane przez D-Bus mogą wrócić, gdy jakiś program ich zażąda — "
                    "na stałe wyłączysz je w zakładce Autostart/Usługi.")
        self._bg_last = []
        return {"ok": bool(done), "message": msg, "ended": done, "alive": [p.pid for p in alive]}

    # ── Failed system services („usługa z błędem”) ───────────────────────────

    def _svc_props(self, unit: str) -> Dict[str, str]:
        res = self.executor.run_argv(["systemctl", "show", "--no-pager", "-p",
                                      "Id,Description,LoadState,ActiveState,SubState,Result,UnitFileState,FragmentPath,"
                                      "ExecMainStatus", "--", unit], timeout=20, env=C_ENV)
        props = {}
        for line in (res.get("stdout") or "").splitlines():
            k, _, v = line.partition("=")
            props[k.strip()] = v.strip()
        return props

    @staticmethod
    def _kernel_modules_loaded(names: Iterable[str]) -> bool:
        try:
            loaded = {l.split()[0] for l in (PROC_ROOT / "modules").read_text().splitlines() if l.strip()}
        except OSError:
            return True
        return all(n in loaded for n in names)

    def _known_cause(self, unit: str, props: Dict[str, str]) -> tuple:
        """(cause, [what can be done]) for well-known failures; generic text otherwise."""
        kr = os.uname().release
        if unit.startswith("vmware") and not self._kernel_modules_loaded(("vmmon", "vmnet")):
            ver = ""
            try:
                ver = re.search(r'player\.product\.version\s*=\s*"([^"]+)"',
                                Path("/etc/vmware/config").read_text(errors="replace")).group(1)
            except (OSError, AttributeError):
                pass
            major = tuple(int(x) for x in re.findall(r"\d+", kr)[:2]) if re.match(r"\d", kr) else (0, 0)
            too_new = ver.startswith(("17.0", "17.5")) and major >= (6, 9)
            return (f"Brak modułów jądra VMware (vmmon, vmnet) dla działającego jądra {kr}. Po aktualizacji jądra "
                    "VMware Workstation trzeba je zbudować od nowa — dopóki ich nie ma, usługa nie wystartuje."
                    + (f" Uwaga: źródła VMware {ver} nie kompilują się na jądrze {kr} (vmnet używa usuniętego "
                       "dev_base_lock) — samo przebudowanie nie pomoże." if too_new else ""),
                    [("jeśli potrzebujesz VMware: nowszy VMware Workstation albo załatane moduły vmware-host-modules; "
                      "lokalną alternatywą jest KVM/virt-manager (wbudowany w openSUSE)" if too_new else
                      "jeśli używasz VMware: „zbuduj moduły vmware” (vmware-modconfig, hasło administratora)"),
                     f"jeśli nie używasz: „wyłącz usługę {unit}” — przestanie startować i zniknie z błędów "
                     f"(odwracalne: systemctl enable --now {unit})",
                     "całkowite usunięcie VMware: sudo vmware-installer -u vmware-workstation"])
        if props.get("LoadState") == "not-found":
            return ("Plik usługi już nie istnieje (program odinstalowany), a systemd pamięta tylko jej stan błędu.",
                    [f"„wyłącz usługę {unit}” — wyczyści wpis błędu (reset-failed)"])
        code = props.get("ExecMainStatus", "")
        result = props.get("Result", "")
        why = {"exit-code": f"program startowy zakończył się błędem (kod {code})", "timeout": "przekroczony czas startu",
               "signal": "program startowy został zabity sygnałem", "core-dump": "program startowy uległ awarii (core dump)",
               "start-limit-hit": "zbyt wiele nieudanych startów pod rząd"}.get(result, f"wynik: {result or '?'}")
        return (why[0].upper() + why[1:] + ".",
                [f"„wyłącz usługę {unit}”, jeśli jej nie potrzebujesz (odwracalne)",
                 f"szczegóły: journalctl -b -u {unit} (jako root albo z grupą systemd-journal)"])

    def service_report(self, unit: str) -> Dict[str, Any]:
        if not SYSTEM_UNIT_RE.match(unit or ""):
            return {"ok": False, "error": f"Niepoprawna nazwa usługi: „{unit}”."}
        p = self._svc_props(unit)
        if not p.get("Id"):
            return {"ok": False, "error": f"systemd nie zna usługi {unit}."}
        frag = p.get("FragmentPath", "")
        owner = ""
        if frag:
            out = self._rpm(["rpm", "-qf", "--qf", "%{NAME}\\n", "--", frag], 20).strip().splitlines()
            owner = out[0] if out and PKG_RE.match(out[0]) else ""
        jr = self.executor.run_argv(["journalctl", "-b", "-u", unit, "-n", "12", "--no-pager", "-o", "cat", "-q"],
                                    timeout=20, env=C_ENV)
        journal = [l for l in (jr.get("stdout") or "").splitlines() if l.strip()]
        cause, fixes = self._known_cause(unit, p)
        return {"ok": True, "unit": unit, "props": p, "owner": owner, "fragment": frag, "journal": journal,
                "failed": p.get("ActiveState") == "failed", "cause": cause, "fixes": fixes}

    def service_text(self, rep: Dict[str, Any]) -> str:
        if not rep.get("ok"):
            return rep.get("error", "")
        p = rep["props"]
        state = "❌ błąd" if rep["failed"] else ("✔ działa" if p.get("ActiveState") == "active" else p.get("ActiveState", "?"))
        L = [f"Usługa {rep['unit']} — {p.get('Description', '')}",
             f"Stan: {state} ({p.get('SubState', '')}, {p.get('Result', '')}), autostart: {p.get('UnitFileState', '?')}"]
        if rep["fragment"]:
            L.append(f"Plik: {rep['fragment']} — " + (f"pakiet {rep['owner']}" if rep["owner"] else
                                                      "spoza pakietów (dodany przez instalator programu)"))
        L.append(f"Przyczyna: {rep['cause']}")
        L.append("Co mogę zrobić:")
        L += [f"  • {f}" for f in rep["fixes"]]
        if rep["journal"]:
            L.append("Ostatnie wpisy dziennika:")
            L += [f"  {j[:200]}" for j in rep["journal"][-6:]]
        return "\n".join(L)

    def failed_text(self) -> str:
        units = self.os_tools.failed_services().get("units", []) if hasattr(self.os_tools, "failed_services") else []
        if not units:
            return "✔ Żadna usługa systemowa nie jest w stanie błędu."
        if len(units) == 1:
            return self.service_text(self.service_report(units[0]))
        L = [f"Usługi z błędem: {len(units)}"]
        for u in units[:15]:
            rep = self.service_report(u)
            L.append(f"  • {u} — {rep.get('cause', rep.get('error', ''))[:160]}")
        L.append("Powiedz np. „wyłącz usługę " + units[0] + "” albo „sprawdź usługę " + units[0] + "”.")
        return "\n".join(L)

    def _systemctl_admin(self, args: List[str], reason: str) -> Dict[str, Any]:
        """systemctl as the user: polkit asks for the admin password once (auth_admin_keep) and remembers it for a
        few minutes, so disable + reset-failed need one password. Falls back to sudo/pkexec when polkit refuses."""
        argv = ["systemctl", "--no-pager"] + args
        try:
            r = subprocess.run(argv, capture_output=True, text=True, timeout=180, env={**os.environ, **C_ENV})
            if r.returncode == 0:
                return {"ok": True, "stdout": r.stdout, "stderr": r.stderr}
            err = (r.stderr or "").lower()
            if not any(k in err for k in ("authentication", "access denied", "authorization", "interactive", "permission")):
                return {"ok": False, "stdout": r.stdout, "stderr": r.stderr}
        except (OSError, subprocess.SubprocessError) as e:
            err = str(e)
        res = self.os_tools._run_root(argv, reason, 180)
        return {"ok": res.get("exit_code") == 0 and not res.get("blocked"), "blocked": res.get("blocked", False),
                "stdout": res.get("stdout", ""), "stderr": res.get("stderr", "")}

    def disable_service(self, unit: str) -> Dict[str, Any]:
        """Stop + disable a (failed) system service and clear its failed state. Reversible with systemctl enable."""
        if not SYSTEM_UNIT_RE.match(unit or ""):
            return {"ok": False, "error": f"Niepoprawna nazwa usługi: „{unit}”."}
        if unit.startswith(PROTECTED_SYSTEM_UNITS):
            return {"ok": False, "error": f"{unit} jest potrzebna do startu systemu, logowania, sieci albo ochrony — "
                                          "nie wyłączam jej z czatu."}
        rep = self.service_report(unit)
        if not rep.get("ok"):
            return rep
        gone = rep["props"].get("LoadState") == "not-found"
        steps = [["reset-failed", unit]] if gone else [["disable", "--now", unit], ["reset-failed", unit]]
        listing = "\n".join("systemctl " + " ".join(a) for a in steps)
        if not self.confirm(listing, f"Wyłączenie usługi {unit}: przestanie się uruchamiać przy starcie, a jej błąd zniknie "
                                     f"z listy. Odwracalne: systemctl enable --now {unit}. Wymaga hasła administratora."):
            return {"ok": False, "blocked": True, "error": "Anulowano — usługa bez zmian."}
        for a in steps:
            r = self._systemctl_admin(a, f"systemctl {' '.join(a)}")
            if not r["ok"] and a[0] != "reset-failed":
                return {"ok": False, "blocked": r.get("blocked", False),
                        "error": f"systemctl {' '.join(a)} nie powiodło się: {(r.get('stderr') or '').strip()[-400:]}"}
        after = self._svc_props(unit)
        msg = (f"Usługa {unit} wyłączona (autostart: {after.get('UnitFileState', '?')}, stan: {after.get('ActiveState', '?')}). "
               f"Przyczyna błędu była taka: {rep['cause']} "
               f"Przywrócenie: systemctl enable --now {unit}.")
        if unit.startswith("vmware"):
            msg += " VMware Workstation pozostaje zainstalowany; maszyny wirtualne uruchomisz po zbudowaniu modułów."
        return {"ok": True, "message": msg}

    def rebuild_vmware(self) -> Dict[str, Any]:
        if not shutil.which("vmware-modconfig"):
            return {"ok": False, "error": "Nie ma vmware-modconfig — VMware Workstation nie jest zainstalowany."}
        kr = os.uname().release
        if not Path(f"/lib/modules/{kr}/build").exists():
            return {"ok": False, "error": f"Brak nagłówków jądra {kr} (pakiet kernel-default-devel) — zainstaluj je najpierw."}
        res = self.os_tools._run_root(["vmware-modconfig", "--console", "--install-all"],
                                      f"Budowa modułów VMware (vmmon, vmnet) dla jądra {kr}", 900)
        out = ((res.get("stdout") or "") + "\n" + (res.get("stderr") or "")).strip()
        if res.get("exit_code") != 0 or not self._kernel_modules_loaded(("vmmon", "vmnet")):
            return {"ok": False, "blocked": res.get("blocked", False),
                    "error": "Nie udało się zbudować modułów VMware dla jądra " + kr + ". VMware 17.5 często nie kompiluje się "
                             "na najnowszych jądrach — potrzebne łatki vmware-host-modules albo nowszy VMware. "
                             "Jeśli nie używasz VMware, powiedz „wyłącz usługę vmware.service”.\n" + out[-800:]}
        self._systemctl_admin(["restart", "vmware.service"], "systemctl restart vmware.service")
        st = self._svc_props("vmware.service").get("ActiveState", "?")
        return {"ok": st == "active", "message": f"Moduły VMware zbudowane i załadowane; vmware.service: {st}.",
                "error": f"Moduły zbudowane, ale vmware.service: {st}."}

    # ── Package health („wadliwe pakiety”) ───────────────────────────────────

    def _rpm(self, argv: List[str], timeout: int = 300) -> str:
        res = self.executor.run_argv(argv, timeout=timeout, env=C_ENV)
        return (res.get("stdout", "") or "") + "\n" + (res.get("stderr", "") or "")

    def _zypper_table(self, flag: str) -> List[Dict[str, Any]]:
        out = self._rpm(["zypper", "--non-interactive", "--no-refresh", "--quiet", "packages", flag], 240)
        rows, seen = [], set()
        for line in out.splitlines():
            cols = [c.strip() for c in line.split("|")]
            if len(cols) < 5 or not cols[0].startswith("i") or not PKG_RE.match(cols[2]) or cols[2] in seen:
                continue
            seen.add(cols[2])
            rows.append({"name": cols[2], "version": cols[3], "arch": cols[4], "repo": cols[1],
                         "user": cols[0].startswith("i+")})
        return rows

    def _broken_deps(self) -> Dict[str, List[str]]:
        """rpm -Va --nofiles (no root, ~10 s): installed packages whose requirements are not satisfied."""
        out = self._rpm(["rpm", "-Va", "--nofiles", "--noscripts"], 600)
        broken: Dict[str, List[str]] = {}
        cur = ""
        for line in out.splitlines():
            m = re.match(r"^Unsatisfied dependencies for (\S+)\s*(.*)$", line)
            if m:
                cur = _rpm_name(m.group(1).rstrip(":"))
                broken.setdefault(cur, [])
                if m.group(2):
                    broken[cur] += [d.strip() for d in m.group(2).split(",") if d.strip()]
                continue
            m = re.match(r"^\s+(.+?) is needed by (?:\(installed\) )?(\S+)\s*$", line)
            if m:
                broken.setdefault(_rpm_name(m.group(2)), []).append(m.group(1))
                continue
            if cur and line.startswith(("\t", " ")) and line.strip():
                broken[cur].append(line.strip())
            else:
                cur = ""
        return {k: list(dict.fromkeys(v)) for k, v in broken.items()}

    def _missing_files(self) -> Dict[str, List[str]]:
        """Files of installed packages that are gone (config/doc/ghost/license files ignored — those are often deliberate)."""
        out = self._rpm(["rpm", "-Va", "--nodeps", "--noscripts", "--nodigest", "--nosignature", "--nofiledigest",
                         "--nosize", "--nomtime", "--nomode", "--nouser", "--nogroup", "--nordev", "--nocaps",
                         "--nolinkto"], 600)
        paths = []
        for line in out.splitlines():
            m = re.match(r"^missing\s+([cdglr])?\s*(/[^\s(]+)\s*$", line)   # "(Permission denied)" = unverifiable, skip
            if m and not m.group(1):
                paths.append(m.group(2).strip())
        if not paths:
            return {}
        paths = paths[:400]
        owners = self._rpm(["rpm", "-qf", "--qf", "%{NAME}\\n", "--"] + paths, 120).strip().splitlines()
        missing: Dict[str, List[str]] = {}
        for path, owner in zip(paths, owners):
            if PKG_RE.match(owner.strip()):
                missing.setdefault(owner.strip(), []).append(path)
        return missing

    def _duplicates(self) -> Dict[str, List[str]]:
        """Same name+arch installed twice = an interrupted transaction (kernels and gpg keys are multi-version on purpose)."""
        out = self._rpm(["rpm", "-qa", "--qf", "%{NAME} %{ARCH} %{VERSION}-%{RELEASE}\\n"], 120)
        seen: Dict[str, List[str]] = {}
        for line in out.splitlines():
            parts = line.split()
            if len(parts) != 3 or parts[0].startswith(("kernel-", "gpg-pubkey")):
                continue
            seen.setdefault(f"{parts[0]}.{parts[1]}", []).append(parts[2])
        return {k.rsplit(".", 1)[0]: v for k, v in seen.items() if len(v) > 1}

    def removal_blockers(self, names: List[str]) -> List[str]:
        """rpm -e --test (no root, removes nothing): installed packages that would lose a dependency."""
        if not names:
            return []
        out = self._rpm(["rpm", "-e", "--test", "--"] + names, 120)
        return list(dict.fromkeys(
            f"{_rpm_name(m.group(2))} potrzebuje {m.group(1)}"
            for m in re.finditer(r"^\s+(.+?) is needed by (?:\(installed\) )?(\S+)\s*$", out, re.M)))

    def scan_packages(self) -> Dict[str, Any]:
        """Broken dependencies, missing files, duplicates (= faulty); orphaned and unneeded packages (= superfluous)."""
        t0 = time.time()
        if not shutil.which("rpm"):
            return {"ok": False, "error": "To nie jest system RPM (brak rpm) — kontrola pakietów działa na openSUSE."}
        have_zypper = bool(shutil.which("zypper"))
        from concurrent.futures import ThreadPoolExecutor
        with ThreadPoolExecutor(max_workers=5) as ex:
            f_broken, f_missing, f_dups = ex.submit(self._broken_deps), ex.submit(self._missing_files), ex.submit(self._duplicates)
            f_orph = ex.submit(self._zypper_table, "--orphaned") if have_zypper else None
            f_unn = ex.submit(self._zypper_table, "--unneeded") if have_zypper else None
            rep: Dict[str, Any] = {"ok": True, "broken": f_broken.result(), "missing": f_missing.result(),
                                   "duplicates": f_dups.result(), "orphans": f_orph.result() if f_orph else [],
                                   "unneeded": f_unn.result() if f_unn else []}
        for o in rep["orphans"][:60]:
            o["needed_by"] = self.removal_blockers([o["name"]])
            if o["name"] in PROTECTED_PACKAGES:
                o["verdict"], o["why"] = "keep", "część systemu/pulpitu"
            elif o["user"]:
                o["verdict"], o["why"] = "user", "zainstalowany ręcznie przez Ciebie — usunę tylko, jeśli go wskażesz"
            elif o["needed_by"]:
                o["verdict"], o["why"] = "keep", "potrzebny: " + ", ".join(b.split(" potrzebuje")[0] for b in o["needed_by"][:3])
            else:
                o["verdict"], o["why"] = "remove", "nic go nie wymaga — można bezpiecznie usunąć"
        keep = self.friday_packages() | PROTECTED_PACKAGES
        for u in rep["unneeded"]:
            if u["name"] in keep:
                u["keep"] = "używa go system albo F.R.I.D.A.Y."
            elif UNNEEDED_KEEP_RE.search(u["name"]):
                u["keep"] = "tłumaczenie/czcionka/wygląd/miniatury — widoczne na co dzień"
            else:
                u["keep"] = ""
        rep["seconds"] = round(time.time() - t0, 1)
        self._pkg_last, self._pkg_ts = rep, time.time()
        return rep

    def friday_packages(self) -> set:
        """Packages owning the binaries F.R.I.D.A.Y. runs (computed once)."""
        if getattr(self, "_friday_pkgs", None) is None:
            paths = [w for w in (shutil.which(b) for b in FRIDAY_BINARIES) if w]
            names = set()
            if paths:
                for line in self._rpm(["rpm", "-qf", "--qf", "%{NAME}\\n", "--"] + paths, 60).splitlines():
                    if PKG_RE.match(line.strip()):
                        names.add(line.strip())
            self._friday_pkgs = names
        return self._friday_pkgs

    def pkg_recent(self) -> bool:
        return bool(self._pkg_last) and time.time() - self._pkg_ts < RECENT_S

    def _numbered_pkgs(self) -> List[Dict[str, Any]]:
        return list(self._pkg_last.get("orphans", []))

    def packages_text(self, rep: Optional[Dict[str, Any]] = None) -> str:
        rep = rep or self.scan_packages()
        if not rep.get("ok"):
            return rep.get("error", "Kontrola pakietów nie powiodła się.")
        L = [f"Kontrola pakietów ({rep.get('seconds', 0)} s):"]
        if rep["broken"]:
            L.append(f"❌ Niespełnione zależności: {len(rep['broken'])} pakietów")
            L += [f"   {k} — brakuje: {', '.join(v[:3]) or '?'}" for k, v in list(rep["broken"].items())[:10]]
        else:
            L.append("✔ Zależności: wszystkie spełnione")
        if rep["missing"]:
            L.append(f"❌ Brakujące pliki: {len(rep['missing'])} pakietów (naprawa: ponowna instalacja)")
            L += [f"   {k} — {len(v)} plików, np. {v[0]}" for k, v in list(rep["missing"].items())[:10]]
        else:
            L.append("✔ Pliki pakietów: kompletne")
        if rep["duplicates"]:
            L.append("❌ Podwójnie zainstalowane (przerwana aktualizacja): "
                     + ", ".join(f"{k} ({' + '.join(v)})" for k, v in rep["duplicates"].items()))
        else:
            L.append("✔ Duplikaty: brak")
        orph = rep["orphans"]
        if orph:
            L.append(f"⚠ Osierocone (nie ma ich w żadnym repozytorium, nie dostają aktualizacji): {len(orph)}")
            mark = {"remove": "🗑", "keep": "🔒", "user": "👤"}
            L += [f"   {i}. {mark.get(o.get('verdict'), '')} {o['name']} {o['version']} — {o.get('why', '')}"
                  for i, o in enumerate(orph[:40], 1)]
        else:
            L.append("✔ Osierocone: brak")
        if rep["unneeded"]:
            free = [u["name"] for u in rep["unneeded"] if not u.get("keep")]
            kept = len(rep["unneeded"]) - len(free)
            L.append(f"ℹ Niepotrzebne (doinstalowane automatycznie, nic ich już nie wymaga): {len(rep['unneeded'])}, "
                     f"z tego do usunięcia {len(free)}" + (f" (np. {', '.join(free[:6])} …)" if free else "")
                     + (f"; zostawiam {kept} (tłumaczenia, czcionki, ffmpeg i inne używane przez F.R.I.D.A.Y.)" if kept else "")
                     + (" — „usuń niepotrzebne pakiety”" if free else ""))
        faulty = rep["broken"] or rep["missing"] or rep["duplicates"]
        safe = [o for o in orph if o.get("verdict") == "remove"]
        if faulty or safe:
            L.append("Naprawa: powiedz „usuń wadliwe pakiety” (naprawię zależności/pliki"
                     + (f" i usunę {len(safe)} bezpiecznych osieroconych" if safe else "") + ") albo „usuń pakiety 1 i 3”.")
        else:
            L.append("System pakietów jest zdrowy — nic nie trzeba naprawiać.")
        return "\n".join(L)

    def fix_dependencies(self) -> Dict[str, Any]:
        """zypper verify: installs what is missing / resolves broken requirements (root). Snapper takes a snapshot first."""
        res = self.os_tools._run_root(["zypper", "--non-interactive", "verify", "--auto-agree-with-licenses"],
                                      "Naprawa niespełnionych zależności (zypper verify) — Snapper zrobi migawkę przed zmianą",
                                      1800)
        r = self.os_tools._zypper_result(res)
        return {"ok": r["ok"], "blocked": r["blocked"], "message": f"zypper verify: {r['meaning']}\n{(r['stdout'] + r['stderr']).strip()[-1200:]}",
                "error": "" if r["ok"] else f"zypper verify: {r['meaning']} {r['stderr'].strip()[-600:]}"}

    def reinstall(self, names: List[str]) -> Dict[str, Any]:
        names = [n for n in names if PKG_RE.match(n)]
        if not names:
            return {"ok": False, "error": "Brak poprawnych nazw pakietów."}
        res = self.os_tools._run_root(["zypper", "--non-interactive", "install", "-f", "--auto-agree-with-licenses", "--"] + names,
                                      f"Ponowna instalacja pakietów z brakującymi plikami: {' '.join(names)}", 1800)
        r = self.os_tools._zypper_result(res)
        return {"ok": r["ok"], "blocked": r["blocked"], "message": f"Ponowna instalacja: {r['meaning']}",
                "error": "" if r["ok"] else f"Ponowna instalacja: {r['meaning']} {r['stderr'].strip()[-600:]}"}

    def remove_packages(self, targets: Any, dry_run: bool = False) -> Dict[str, Any]:
        """targets: names, numbers from the last scan's orphan list, 'bezpieczne' (removable orphans), 'niepotrzebne'.
        Never removes a package something else still needs (rpm -e --test first) or a protected one."""
        toks = self._tokens(targets)
        if not toks:
            return {"ok": False, "error": "Podaj pakiety (nazwy, numery z listy, „bezpieczne” albo „niepotrzebne”)."}
        needs_scan = any(t.isdigit() or _fold(t) in SAFE_PKG_TARGETS | UNNEEDED_TARGETS for t in toks)
        rep = self._pkg_last if (self.pkg_recent() or not needs_scan) else self.scan_packages()
        names: List[str] = []
        refused: List[str] = []
        for t in toks:
            tl = _fold(t)
            if tl in SAFE_PKG_TARGETS:
                names += [o["name"] for o in rep.get("orphans", []) if o.get("verdict") == "remove"]
            elif tl in UNNEEDED_TARGETS:
                names += [u["name"] for u in rep.get("unneeded", []) if not u.get("keep")]
            elif t.isdigit():
                orph = rep.get("orphans", [])
                n = int(t)
                if 1 <= n <= len(orph):
                    names.append(orph[n - 1]["name"])
                else:
                    refused.append(f"{t}: nie ma takiej pozycji na liście")
            elif PKG_RE.match(t):
                names.append(t)
            else:
                refused.append(f"„{t}”: niepoprawna nazwa pakietu")
        names = list(dict.fromkeys(names))
        for n in [n for n in names if n in PROTECTED_PACKAGES]:
            refused.append(f"{n}: część systemu/pulpitu — nie usuwam")
            names.remove(n)
        if names:
            installed = self._rpm(["rpm", "-q", "--qf", "%{NAME}\\n", "--"] + names, 60).split()
            for n in [n for n in names if n not in installed]:
                refused.append(f"{n}: nie jest zainstalowany")
                names.remove(n)
        if not names:
            return {"ok": False, "error": "; ".join(refused) or "Nie ma czego usuwać."}
        blockers = self.removal_blockers(names)
        if blockers:
            return {"ok": False, "error": "Nie usuwam — inne zainstalowane pakiety by się zepsuły: " + "; ".join(blockers[:8])
                    + ". Jeśli chcesz usunąć także je, użyj deinstalatora (zypper pokaże całą listę)."}
        if dry_run:
            return {"ok": True, "dry_run": True, "message": f"Symulacja: usunęłabym {len(names)} pakietów: {', '.join(names)}"}
        r = self.os_tools.zypper_remove(names)
        self._pkg_last, self._pkg_ts = {}, 0.0
        msg = f"Usunięto {len(names)} pakietów: {', '.join(names[:20])}{' …' if len(names) > 20 else ''}. " \
              "Snapper zrobił migawkę — cofniesz to przez „snapper undochange”." if r.get("ok") else ""
        if refused:
            msg += " Pominięto: " + "; ".join(refused)
        return {"ok": bool(r.get("ok")), "blocked": r.get("blocked", False), "message": msg, "removed": names if r.get("ok") else [],
                "error": "" if r.get("ok") else f"{r.get('meaning', '')} {(r.get('stderr') or r.get('error') or '').strip()[-600:]}"}

    def repair_packages(self) -> Dict[str, Any]:
        """'usuń wadliwe pakiety': fix broken dependencies/duplicates (zypper verify), reinstall packages with missing
        files, remove orphans nothing needs. Each root step asks for confirmation on its own."""
        rep = self._pkg_last if self.pkg_recent() else self.scan_packages()
        if not rep.get("ok"):
            return rep
        steps: List[str] = []
        ok = True
        if rep["broken"] or rep["duplicates"]:
            r = self.fix_dependencies()
            ok &= r["ok"]
            steps.append(("✔ " if r["ok"] else "❌ ") + (r["message"] if r["ok"] else r["error"]).split("\n")[0])
        if rep["missing"]:
            r = self.reinstall(list(rep["missing"])[:50])
            ok &= r["ok"]
            steps.append(("✔ " if r["ok"] else "❌ ") + (r["message"] if r["ok"] else r["error"]))
        safe = [o["name"] for o in rep["orphans"] if o.get("verdict") == "remove"]
        if safe:
            r = self.remove_packages(safe)
            ok &= r["ok"]
            steps.append(("✔ " if r["ok"] else "❌ ") + (r["message"] if r["ok"] else r["error"]))
        kept = [o for o in rep["orphans"] if o.get("verdict") != "remove"]
        if not steps:
            steps.append("✔ Nie znalazłam wadliwych pakietów — zależności spełnione, pliki kompletne, brak duplikatów"
                         + (" i bezpiecznych do usunięcia osieroconych." if rep["orphans"] else "."))
        if kept:
            steps.append("Zostawiam: " + "; ".join(f"{o['name']} ({o['why']})" for o in kept[:8]))
        free = [u for u in rep["unneeded"] if not u.get("keep")]
        if free:
            steps.append(f"Niepotrzebnych pakietów do usunięcia jest {len(free)} — usunę je tylko na wyraźne „usuń niepotrzebne pakiety”.")
        self._pkg_last, self._pkg_ts = {}, 0.0
        return {"ok": ok, "message": "\n".join(steps), "error": "\n".join(steps)}

    # ── Uninstaller ───────────────────────────────────────────────────────────

    def list_installed_apps(self, query: str = "") -> List[Dict[str, Any]]:
        """GUI applications with their origin: rpm package, Flatpak id, or a local .desktop without a package."""
        apps: Dict[str, Dict[str, Any]] = {}
        for d in APP_DIRS:
            if not d.is_dir():
                continue
            for p in sorted(d.glob("*.desktop")):
                if p.name in apps:
                    continue
                e = self._read_desktop(p)
                if not e or e.get("Type", "Application") != "Application" or e.get("NoDisplay", "").lower() == "true":
                    continue
                if "flatpak" in str(d):
                    kind = "flatpak-user" if str(d).startswith(str(HOME)) else "flatpak"
                elif str(d).startswith(str(HOME)):
                    kind = "local"
                else:
                    kind = "rpm"
                apps[p.name] = {"id": p.name, "name": e.get("Name", p.stem), "path": str(p), "kind": kind,
                                "package": p.stem if kind.startswith("flatpak") else ""}
        rpm_paths = [a["path"] for a in apps.values() if a["kind"] == "rpm"]
        if rpm_paths:
            res = self.executor.run_argv(["rpm", "-qf", "--qf", "%{NAME}\\n"] + rpm_paths, timeout=60)
            lines = res.get("stdout", "").splitlines()
            if len(lines) == len(rpm_paths):
                by_path = dict(zip(rpm_paths, lines))
                for a in apps.values():
                    if a["kind"] == "rpm":
                        pkg = by_path.get(a["path"], "")
                        a["package"] = "" if " " in pkg else pkg.strip()
        q = (query or "").strip().lower()
        rows = [a for a in apps.values() if not q or q in a["name"].lower() or q in a["id"].lower() or q in a["package"].lower()]
        rows.sort(key=lambda a: a["name"].lower())
        return rows

    def uninstall_text(self, query: str = "") -> str:
        rows = self.list_installed_apps(query)
        if not rows:
            return "Brak aplikacji pasujących do zapytania."
        lines = [f"Zainstalowane aplikacje: {len(rows)}"]
        for a in rows[:50]:
            src = {"rpm": f"rpm: {a['package'] or '?'}", "flatpak": f"Flatpak: {a['package']}",
                   "flatpak-user": f"Flatpak (użytkownik): {a['package']}", "local": "lokalny skrót"}[a["kind"]]
            lines.append(f"  {a['name']} — {src}")
        if len(rows) > 50:
            lines.append(f"  … i {len(rows) - 50} więcej (zawęź zapytaniem).")
        return "\n".join(lines)

    def uninstall_app(self, app: str, dry_run: bool = False) -> Dict[str, Any]:
        q = (app or "").strip().lower()
        rows = self.list_installed_apps()
        match = next((a for a in rows if q in (a["name"].lower(), a["id"].lower(), a["id"].lower().removesuffix(".desktop"),
                                                a["package"].lower())), None)
        if match is None:
            cands = [a for a in rows if q and (q in a["name"].lower() or q in a["package"].lower())]
            if len(cands) == 1:
                match = cands[0]
            elif cands:
                return {"ok": False, "error": "Pasuje kilka aplikacji: " + ", ".join(f"{a['name']} ({a['package']})" for a in cands[:8])
                                              + " — podaj dokładniej."}
            else:
                return {"ok": False, "error": f"Nie znalazłam aplikacji „{app}”."}
        if match["kind"] == "local":
            return {"ok": False, "error": f"{match['name']} to lokalny skrót bez pakietu ({match['path']}) — nie odinstalowuję go automatycznie."}
        if match["kind"].startswith("flatpak"):
            if not FLATPAK_ID_RE.match(match["package"]):
                return {"ok": False, "error": f"Niepoprawny identyfikator Flatpak: {match['package']}"}
            argv = ["flatpak", "uninstall", "--noninteractive", "--user" if match["kind"] == "flatpak-user" else "--system"]
            if dry_run:
                return {"ok": True, "message": f"Symulacja: {' '.join(argv + [match['package']])}", "dry_run": True}
            res = self.executor.run_argv(argv + [match["package"]], timeout=600,
                                         confirm_reason=f"Odinstalowanie aplikacji Flatpak: {match['name']}")
            return {"ok": bool(res.get("success")), "blocked": res.get("blocked", False),
                    "message": (res.get("stdout", "") + res.get("stderr", "")).strip()[-1500:] or "Gotowe."}
        pkg = match["package"]
        if not pkg:
            return {"ok": False, "error": f"Nie ustaliłam pakietu dla {match['name']}."}
        if pkg in PROTECTED_PACKAGES:
            return {"ok": False, "error": f"{match['name']} ({pkg}) to część systemu/pulpitu — nie odinstalowuję."}
        res = self.os_tools.zypper_remove(pkg, dry_run=dry_run)
        out = (res.get("stdout", "") + "\n" + res.get("stderr", "")).strip()
        return {"ok": bool(res.get("ok")), "blocked": res.get("blocked", False), "package": pkg, "dry_run": dry_run,
                "message": f"{match['name']} → pakiet {pkg}: {res.get('meaning', '')}\n{out[-1500:]}"}

    # ── Repositories ──────────────────────────────────────────────────────────

    def list_repos(self) -> List[Dict[str, Any]]:
        res = self.executor.run_argv(["zypper", "--non-interactive", "--no-refresh", "--xmlout", "repos", "--details"], timeout=60)
        repos = []
        try:
            root = ET.fromstring(res.get("stdout", "") or "<stream/>")
        except ET.ParseError:
            return repos
        for r in root.iter("repo"):
            url = r.findtext("url") or ""
            repos.append({"alias": r.get("alias", ""), "name": r.get("name", ""), "enabled": r.get("enabled") == "1",
                          "autorefresh": r.get("autorefresh") == "1", "gpgcheck": r.get("gpgcheck") == "1",
                          "priority": r.get("priority", ""), "url": url})
        return repos

    def repos_text(self) -> str:
        repos = self.list_repos()
        if not repos:
            return "Nie udało się odczytać repozytoriów (zypper)."
        lines = [f"Repozytoria zypper: {len(repos)}"]
        for r in repos:
            lines.append(f"  {'✔' if r['enabled'] else '✖'} {r['alias']} — {r['name']} | prio {r['priority']}"
                         f" | autoodśw. {'tak' if r['autorefresh'] else 'nie'} | GPG {'tak' if r['gpgcheck'] else 'NIE'} | {r['url']}")
        return "\n".join(lines)

    def set_repo(self, alias: str, action: str) -> Dict[str, Any]:
        alias = (alias or "").strip()
        actions = {"enable": ["modifyrepo", "--enable"], "disable": ["modifyrepo", "--disable"],
                   "autorefresh-on": ["modifyrepo", "--refresh"], "autorefresh-off": ["modifyrepo", "--no-refresh"],
                   "remove": ["removerepo"]}
        if action not in actions:
            return {"ok": False, "error": f"Niepoprawna akcja. Dostępne: {', '.join(actions)}"}
        if not REPO_ALIAS_RE.match(alias):
            return {"ok": False, "error": f"Niepoprawny alias repozytorium: {alias}"}
        repo = next((r for r in self.list_repos() if r["alias"] == alias), None)
        if repo is None:
            return {"ok": False, "error": f"Nie ma repozytorium o aliasie {alias}."}
        labels = {"enable": "Włączenie", "disable": "Wyłączenie", "autorefresh-on": "Włączenie autoodświeżania",
                  "autorefresh-off": "Wyłączenie autoodświeżania", "remove": "USUNIĘCIE"}
        reason = f"{labels[action]} repozytorium {alias} ({repo['url']})"
        if action == "remove":
            reason += f". Przywrócenie: zypper ar {repo['url']} {alias}"
        res = self.os_tools._run_root(["zypper", "--non-interactive"] + actions[action] + [alias], reason, 120)
        return {"ok": bool(res.get("success")), "blocked": res.get("blocked", False),
                "message": (res.get("stdout", "") + res.get("stderr", "")).strip()[-800:] or "Gotowe.", "url": repo["url"]}
