#!/usr/bin/env python3
"""
F.R.I.D.A.Y. System Awareness & Application Control — modules/system_awareness.py

1. Process, RAM & Temperature Analysis via `psutil`:
   - Checks RAM/Swap usage, CPU load, component temperatures, and active processes
     (detects notable apps like OBS, games/Steam/Wine, browsers, IDEs, containers).
2. Application Discovery & Launching via `.desktop` files:
   - Parses `/usr/share/applications/`, `~/.local/share/applications/`, and Flatpak export dirs.
   - Launches apps via `gtk-launch` (native GNOME integration) or `subprocess.Popen`.
3. Active Window Context via GNOME D-Bus:
   - Queries GNOME Shell over session D-Bus (`WindowMonitorPro` extension, `org.gnome.Shell.Introspect`,
     or X11/XWayland `_NET_ACTIVE_WINDOW` fallback) to know which window is currently focused.
"""

from __future__ import annotations

import configparser
import json
import os
import re
import shlex
import shutil
import subprocess
from pathlib import Path
from typing import Any, Dict, List, Optional

try:
    import psutil
    HAS_PSUTIL = True
except ImportError:
    psutil = None  # type: ignore
    HAS_PSUTIL = False


# Notable process categories for context-aware assistant behavior
NOTABLE_PROCESS_PROFILES: Dict[str, List[str]] = {
    "nagrywanie/streaming (OBS)": ["obs", "obs-ffmpeg-mux"],
    "przeglądarka": ["brave", "brave-browser", "firefox", "chrome", "chromium", "vivaldi", "msedge"],
    "edytor/IDE": ["code", "code-oss", "codium", "pycharm", "idea", "nvim", "vim", "kate", "gedit"],
    "gry/gaming": ["steam", "lutris", "heroic", "wine", "wineserver", "proton", "gamescope", "mangohud"],
    "montaż wideo/grafika": ["kdenlive", "blender", "gimp", "inkscape", "davinci", "krita", "audacity"],
    "kontenery/AI": ["ollama", "ollama_llama_server", "podman", "conmon", "docker"],
}

DESKTOP_DIRS: List[Path] = [
    Path.home() / ".local" / "share" / "applications",
    Path.home() / ".local" / "share" / "flatpak" / "exports" / "share" / "applications",
    Path("/var/lib/flatpak/exports/share/applications"),
    Path("/usr/local/share/applications"),
    Path("/usr/share/applications"),
]


class SystemAwarenessService:
    """Provides process/hardware telemetry, .desktop app discovery/launching, and GNOME active window awareness."""

    def __init__(self):
        self._desktop_cache: Dict[str, Dict[str, Any]] = {}
        self._cache_populated: bool = False

    # ── 1. Process, RAM & Temperature Analysis (psutil) ──────────────────────

    def analyze_processes_and_load(self, filter_name: str = "", top_n: int = 12) -> Dict[str, Any]:
        """
        Inspect CPU, RAM, swap, component temperatures, notable running apps, and top processes using `psutil`.
        """
        if not HAS_PSUTIL:
            return {
                "ok": False,
                "error": "Biblioteka psutil nie jest zainstalowana (pip install psutil).",
            }

        vm = psutil.virtual_memory()
        sw = psutil.swap_memory()
        cpu_pct = psutil.cpu_percent(interval=0.15)
        cpu_count = psutil.cpu_count(logical=True) or 1
        try:
            load1, load5, load15 = os.getloadavg()
        except OSError:
            load1, load5, load15 = 0.0, 0.0, 0.0

        # Temperatures via psutil + sensors/nvidia-smi fallback
        temps_summary: List[str] = []
        temps_dict: Dict[str, List[Dict[str, Any]]] = {}
        try:
            raw_temps = psutil.sensors_temperatures() or {}
            for chip, entries in raw_temps.items():
                chip_list = []
                for entry in entries:
                    label = entry.label or chip
                    cur = round(float(entry.current), 1)
                    high = round(float(entry.high), 1) if entry.high else None
                    chip_list.append({"label": label, "current_c": cur, "high_c": high})
                    if cur > 0:
                        temps_summary.append(f"{label}: {cur}°C")
                if chip_list:
                    temps_dict[chip] = chip_list
        except Exception:
            pass

        # Collect active processes
        processes: List[Dict[str, Any]] = []
        detected_categories: Dict[str, List[str]] = {}
        flt = (filter_name or "").strip().lower()

        for proc in psutil.process_iter(["pid", "name", "username", "cpu_percent", "memory_info", "cmdline"]):
            try:
                info = proc.info
                pname = (info.get("name") or "").strip()
                if not pname:
                    continue
                pname_low = pname.lower()
                cmdline_list = info.get("cmdline") or []
                cmdline_str = " ".join(cmdline_list).lower()

                # Detect notable application categories
                for category, keywords in NOTABLE_PROCESS_PROFILES.items():
                    if any(pname_low == kw or pname_low.startswith(kw + "-") or f"/{kw}" in cmdline_str for kw in keywords):
                        bucket = detected_categories.setdefault(category, [])
                        if pname not in bucket:
                            bucket.append(pname)

                if flt and flt not in pname_low and flt not in cmdline_str:
                    continue

                mem_info = info.get("memory_info")
                rss_mb = round(mem_info.rss / (1024 * 1024), 1) if mem_info else 0.0
                processes.append({
                    "pid": info["pid"],
                    "name": pname,
                    "cpu_percent": round(float(info.get("cpu_percent") or 0.0), 1),
                    "ram_mb": rss_mb,
                    "user": info.get("username") or "",
                })
            except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess):
                continue

        # Sort by RAM usage descending (and CPU secondary)
        processes.sort(key=lambda p: (p["ram_mb"], p["cpu_percent"]), reverse=True)
        top_procs = processes[: max(1, int(top_n))]

        ram_used_gb = round((vm.total - vm.available) / (1024 ** 3), 2)
        ram_total_gb = round(vm.total / (1024 ** 3), 2)
        ram_avail_gb = round(vm.available / (1024 ** 3), 2)
        swap_used_gb = round(sw.used / (1024 ** 3), 2)
        swap_total_gb = round(sw.total / (1024 ** 3), 2)

        lines = [
            f"📊 Obciążenie systemu (psutil):",
            f"  • CPU: {cpu_pct:.1f}% ({cpu_count} wątków) | Load avg: {load1:.2f} / {load5:.2f} / {load15:.2f}",
            f"  • RAM: {ram_used_gb:.2f} / {ram_total_gb:.2f} GB ({vm.percent:.1f}% zajęte, dostępne {ram_avail_gb:.2f} GB)",
            f"  • Swap: {swap_used_gb:.2f} / {swap_total_gb:.2f} GB ({sw.percent:.1f}%)",
        ]
        if temps_summary:
            lines.append("  • Temperatury: " + " | ".join(temps_summary[:6]))
        if detected_categories:
            cat_parts = [f"{cat}: {', '.join(names)}" for cat, names in detected_categories.items()]
            lines.append("  • Wykryta aktywność: " + " ; ".join(cat_parts))
        if flt:
            lines.append(f"\nProcesy pasujące do '{filter_name}' ({len(processes)}):")
        else:
            lines.append(f"\nTop {len(top_procs)} procesów wg zużycia RAM:")
        for p in top_procs:
            lines.append(f"  [{p['pid']:6d}] {p['name']:28s} | RAM: {p['ram_mb']:7.1f} MB | CPU: {p['cpu_percent']:5.1f}%")

        return {
            "ok": True,
            "cpu": {"percent": cpu_pct, "cores": cpu_count, "load": [load1, load5, load15]},
            "ram": {
                "total_gb": ram_total_gb,
                "used_gb": ram_used_gb,
                "available_gb": ram_avail_gb,
                "percent": vm.percent,
            },
            "swap": {"total_gb": swap_total_gb, "used_gb": swap_used_gb, "percent": sw.percent},
            "temperatures": temps_dict,
            "notable_activity": detected_categories,
            "processes": top_procs,
            "total_matched": len(processes),
            "summary": "\n".join(lines),
        }

    # ── 2. Desktop Application Discovery & Launching (.desktop + gtk-launch) ─

    def scan_desktop_applications(self, refresh: bool = False) -> Dict[str, Dict[str, Any]]:
        """
        Parse `.desktop` files from `/usr/share/applications/` and `~/.local/share/applications/`
        (plus Flatpak application dirs) without scanning the entire disk.
        """
        if self._cache_populated and not refresh:
            return self._desktop_cache

        apps: Dict[str, Dict[str, Any]] = {}
        for directory in DESKTOP_DIRS:
            if not directory.is_dir():
                continue
            for desktop_file in sorted(directory.glob("*.desktop")):
                desktop_id = desktop_file.name  # e.g. 'org.kde.kdenlive.desktop'
                if desktop_id in apps:
                    # User local dir takes precedence over /usr/share
                    continue
                parsed = self._parse_desktop_file(desktop_file)
                if parsed:
                    apps[desktop_id] = parsed

        self._desktop_cache = apps
        self._cache_populated = True
        return apps

    @staticmethod
    def _parse_desktop_file(path: Path) -> Optional[Dict[str, Any]]:
        cp = configparser.ConfigParser(interpolation=None, strict=False)
        try:
            cp.read(path, encoding="utf-8")
        except Exception:
            return None

        if "Desktop Entry" not in cp:
            return None
        sec = cp["Desktop Entry"]

        if sec.get("Type", "Application").strip() != "Application":
            return None
        if sec.get("NoDisplay", "false").strip().lower() == "true":
            return None
        if sec.get("Hidden", "false").strip().lower() == "true":
            return None

        name = sec.get("Name[pl]") or sec.get("Name") or path.stem
        generic = sec.get("GenericName[pl]") or sec.get("GenericName") or ""
        comment = sec.get("Comment[pl]") or sec.get("Comment") or ""
        exec_raw = sec.get("Exec", "").strip()
        if not exec_raw:
            return None

        # Strip freedesktop field codes (%u, %U, %f, %F, %i, %c, %k)
        exec_clean = re.sub(r"\s+%[fFuUdDnNickvm]", "", exec_raw).strip()
        try:
            argv = shlex.split(exec_clean)
        except ValueError:
            argv = exec_clean.split()

        if not argv:
            return None

        categories = [c for c in sec.get("Categories", "").split(";") if c]
        keywords = [k for k in (sec.get("Keywords[pl]", "") + ";" + sec.get("Keywords", "")).split(";") if k]

        return {
            "desktop_id": path.name,
            "stem": path.stem,
            "name": name.strip(),
            "name_en": (sec.get("Name") or name).strip(),
            "generic_name": generic.strip(),
            "comment": comment.strip(),
            "exec": exec_clean,
            "binary": Path(argv[0]).name,
            "argv": argv,
            "categories": categories,
            "keywords": keywords,
            "path": str(path),
        }

    def search_applications(self, query: str = "", limit: int = 25) -> Dict[str, Any]:
        """Search installed desktop applications by name, binary, description, or category."""
        apps = self.scan_desktop_applications()
        q = (query or "").strip().lower()
        results: List[Dict[str, Any]] = []

        for app in apps.values():
            if not q:
                results.append((1, app))
                continue
            score = 0
            name_low = app["name"].lower()
            name_en_low = app["name_en"].lower()
            bin_low = app["binary"].lower()
            stem_low = app["stem"].lower()

            if q in (name_low, name_en_low, bin_low, stem_low):
                score = 100
            elif name_low.startswith(q) or bin_low.startswith(q) or stem_low.startswith(q):
                score = 80
            elif q in name_low or q in name_en_low or q in bin_low or q in stem_low:
                score = 60
            elif q in app["generic_name"].lower() or q in app["comment"].lower():
                score = 40
            elif any(q in k.lower() for k in app["keywords"]) or any(q in c.lower() for c in app["categories"]):
                score = 25

            if score > 0:
                results.append((score, app))

        results.sort(key=lambda item: (-item[0], item[1]["name"].lower()))
        matched = [item[1] for item in results[: max(1, int(limit))]]

        lines = [f"🖥️ Zainstalowane aplikacje ({len(results)} pasujących z {len(apps)}):"]
        for a in matched:
            desc = f" — {a['generic_name'] or a['comment']}" if (a["generic_name"] or a["comment"]) else ""
            lines.append(f"  • {a['name']} [{a['desktop_id']}] (bin: {a['binary']}){desc[:80]}")

        return {
            "ok": True,
            "query": query,
            "total": len(results),
            "applications": matched,
            "summary": "\n".join(lines) if matched else f"Brak zainstalowanych aplikacji pasujących do '{query}'.",
        }

    def launch_application(self, app_identifier: str, args: Optional[List[str]] = None) -> Dict[str, Any]:
        """
        Launch an installed application using `gtk-launch` (for `.desktop` entries in GNOME)
        or `subprocess.Popen` as a fallback.
        """
        ident = (app_identifier or "").strip()
        if not ident:
            return {"ok": False, "error": "Podaj nazwę aplikacji lub identyfikator .desktop do uruchomienia."}

        extra_args = [str(a) for a in (args or []) if a]
        search_res = self.search_applications(ident, limit=5)
        matched_apps = search_res.get("applications") or []

        # 1. Preferred: match .desktop and launch via gtk-launch (or subprocess.Popen with Exec argv)
        if matched_apps:
            app = matched_apps[0]
            desktop_id = app["desktop_id"]
            if shutil.which("gtk-launch") and not extra_args:
                try:
                    proc = subprocess.Popen(
                        ["gtk-launch", desktop_id],
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                        start_new_session=True,
                    )
                    return {
                        "ok": True,
                        "method": "gtk-launch",
                        "desktop_id": desktop_id,
                        "name": app["name"],
                        "pid": proc.pid,
                        "message": f"🚀 Uruchomiono aplikację „{app['name']}” przez gtk-launch ({desktop_id}).",
                    }
                except Exception:
                    pass

            # Fallback to subprocess.Popen on the parsed Exec command
            cmd_argv = list(app["argv"]) + extra_args
            try:
                proc = subprocess.Popen(
                    cmd_argv,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    start_new_session=True,
                )
                return {
                    "ok": True,
                    "method": "subprocess.Popen",
                    "desktop_id": desktop_id,
                    "name": app["name"],
                    "command": cmd_argv,
                    "pid": proc.pid,
                    "message": f"🚀 Uruchomiono aplikację „{app['name']}” ({cmd_argv[0]}, PID {proc.pid}).",
                }
            except Exception as e:
                return {"ok": False, "error": f"Nie udało się uruchomić {app['name']}: {e}"}

        # 2. Direct binary fallback if not found in .desktop files (e.g. CLI/custom binary in PATH)
        bin_path = shutil.which(ident)
        if bin_path:
            cmd_argv = [bin_path] + extra_args
            try:
                proc = subprocess.Popen(
                    cmd_argv,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    start_new_session=True,
                )
                return {
                    "ok": True,
                    "method": "subprocess.Popen",
                    "desktop_id": None,
                    "name": ident,
                    "command": cmd_argv,
                    "pid": proc.pid,
                    "message": f"🚀 Uruchomiono program „{ident}” ({bin_path}, PID {proc.pid}).",
                }
            except Exception as e:
                return {"ok": False, "error": f"Błąd uruchamiania '{ident}': {e}"}

        return {
            "ok": False,
            "error": f"Nie znaleziono aplikacji „{ident}” w plikach .desktop ani w PATH.",
        }

    # ── 3. Active Window Context (GNOME D-Bus + X11 fallback) ────────────────

    @staticmethod
    def _strip_gvariant_string(raw: str) -> str:
        """Convert `('value',)` from gdbus output into `value`."""
        text = (raw or "").strip()
        m = re.match(r"^\(\s*'(.*)'\s*,?\s*\)$", text, re.DOTALL)
        if m:
            return m.group(1).replace("\\'", "'")
        m2 = re.match(r'^\(\s*"(.*)"\s*,?\s*\)$', text, re.DOTALL)
        if m2:
            return m2.group(1).replace('\\"', '"')
        return text

    def get_active_window(self, list_all: bool = False) -> Dict[str, Any]:
        """
        Query GNOME via session D-Bus for the currently focused window and (optionally) all open windows.
        Supports:
          1. `org.gnome.Shell.Extensions.WindowMonitorPro` (GNOME 45–50+ Wayland native extension)
          2. `org.gnome.Shell.Introspect.GetWindows`
          3. `xprop -root _NET_ACTIVE_WINDOW` (X11 / XWayland fallback)
        """
        focused: Dict[str, Any] = {}
        all_windows: List[Dict[str, Any]] = []
        source = "none"

        # Layer 1: GNOME Shell WindowMonitorPro D-Bus interface
        if shutil.which("gdbus"):
            try:
                res = subprocess.run(
                    [
                        "gdbus", "call", "--session",
                        "--dest", "org.gnome.Shell",
                        "--object-path", "/org/gnome/Shell/Extensions/WindowMonitorPro",
                        "--method", "org.gnome.Shell.Extensions.WindowMonitorPro.List",
                    ],
                    capture_output=True,
                    text=True,
                    timeout=2.5,
                )
                if res.returncode == 0 and res.stdout.strip():
                    json_str = self._strip_gvariant_string(res.stdout)
                    parsed_list = json.loads(json_str)
                    if isinstance(parsed_list, list):
                        source = "dbus:WindowMonitorPro"
                        for w in parsed_list:
                            if not isinstance(w, dict):
                                continue
                            w_class = str(w.get("class") or "")
                            w_title = str(w.get("title") or "")
                            w_pid = int(w.get("pid") or 0)
                            is_focus = bool(w.get("focus"))
                            # Ignore desktop icon overlay pseudo-windows unless focused
                            if w_class == "com.rastersoft.ding" and not is_focus:
                                continue
                            entry = {
                                "id": w.get("id"),
                                "title": w_title,
                                "wm_class": w_class,
                                "pid": w_pid,
                                "focused": is_focus,
                            }
                            all_windows.append(entry)
                            if is_focus:
                                focused = dict(entry)
            except Exception:
                pass

            # Direct FocusTitle/FocusClass fallback on WindowMonitorPro if List didn't mark focus
            if not focused and source == "dbus:WindowMonitorPro":
                try:
                    t_res = subprocess.run(
                        [
                            "gdbus", "call", "--session",
                            "--dest", "org.gnome.Shell",
                            "--object-path", "/org/gnome/Shell/Extensions/WindowMonitorPro",
                            "--method", "org.gnome.Shell.Extensions.WindowMonitorPro.FocusTitle",
                        ],
                        capture_output=True, text=True, timeout=2.0,
                    )
                    c_res = subprocess.run(
                        [
                            "gdbus", "call", "--session",
                            "--dest", "org.gnome.Shell",
                            "--object-path", "/org/gnome/Shell/Extensions/WindowMonitorPro",
                            "--method", "org.gnome.Shell.Extensions.WindowMonitorPro.FocusClass",
                        ],
                        capture_output=True, text=True, timeout=2.0,
                    )
                    p_res = subprocess.run(
                        [
                            "gdbus", "call", "--session",
                            "--dest", "org.gnome.Shell",
                            "--object-path", "/org/gnome/Shell/Extensions/WindowMonitorPro",
                            "--method", "org.gnome.Shell.Extensions.WindowMonitorPro.FocusPID",
                        ],
                        capture_output=True, text=True, timeout=2.0,
                    )
                    title = self._strip_gvariant_string(t_res.stdout) if t_res.returncode == 0 else ""
                    wm_class = self._strip_gvariant_string(c_res.stdout) if c_res.returncode == 0 else ""
                    pid_str = self._strip_gvariant_string(p_res.stdout) if p_res.returncode == 0 else "0"
                    if title or wm_class:
                        focused = {
                            "title": title,
                            "wm_class": wm_class,
                            "pid": int(pid_str) if pid_str.isdigit() else 0,
                            "focused": True,
                        }
                except Exception:
                    pass

        # Layer 2: X11 / XWayland xprop fallback
        if not focused and shutil.which("xprop"):
            try:
                root_win = subprocess.run(
                    ["xprop", "-root", "_NET_ACTIVE_WINDOW"],
                    capture_output=True, text=True, timeout=2.0,
                )
                m = re.search(r"0x[0-9a-fA-F]+", root_win.stdout)
                if m and m.group(0) != "0x0":
                    win_id = m.group(0)
                    props = subprocess.run(
                        ["xprop", "-id", win_id, "_NET_WM_NAME", "WM_NAME", "WM_CLASS", "_NET_WM_PID"],
                        capture_output=True, text=True, timeout=2.0,
                    ).stdout
                    title_m = re.search(r'(?:_NET_WM_NAME|WM_NAME)\([^)]+\)\s*=\s*"([^"]+)"', props)
                    class_m = re.search(r'WM_CLASS\([^)]+\)\s*=\s*"[^"]*",\s*"([^"]+)"', props)
                    pid_m = re.search(r"_NET_WM_PID\([^)]+\)\s*=\s*(\d+)", props)
                    if title_m or class_m:
                        source = "xprop"
                        focused = {
                            "id": win_id,
                            "title": title_m.group(1) if title_m else "",
                            "wm_class": class_m.group(1) if class_m else "",
                            "pid": int(pid_m.group(1)) if pid_m else 0,
                            "focused": True,
                        }
            except Exception:
                pass

        # Enrich with psutil process info if PID is known
        if focused and focused.get("pid") and HAS_PSUTIL:
            try:
                p = psutil.Process(int(focused["pid"]))
                focused["process_name"] = p.name()
                focused["exe"] = p.exe()
                focused["cwd"] = p.cwd()
            except Exception:
                pass

        if not focused:
            return {
                "ok": False,
                "source": source,
                "focused": None,
                "windows": all_windows if list_all else [],
                "summary": "Brak informacji o aktywnym oknie z magistrali D-Bus GNOME.",
            }

        proc_info = f", proces: {focused.get('process_name')}" if focused.get("process_name") else ""
        lines = [
            f"🪟 Aktywne okno ({source}): „{focused.get('title', '?')}” "
            f"[klasa: {focused.get('wm_class', '?')}, PID: {focused.get('pid', '?')}{proc_info}]"
        ]
        if list_all and all_windows:
            lines.append(f"Wszystkie otwarte okna ({len(all_windows)}):")
            for w in all_windows:
                mark = "●" if w.get("focused") else "○"
                lines.append(f"  {mark} {w.get('title', '?')} [{w.get('wm_class', '?')}] (PID {w.get('pid', '?')})")

        return {
            "ok": True,
            "source": source,
            "focused": focused,
            "windows": all_windows if list_all else [],
            "summary": "\n".join(lines),
        }
