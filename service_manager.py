"""
systemd user-service integration — service_manager.py
Runs F.R.I.D.A.Y. at login as a **user** service (never root), with journald logging and start/stop control.
Everything goes through `systemctl --user`; nothing here needs sudo or touches the kernel. Enabling the service
also disables the old ~/.config/autostart .desktop entry, so the app is not launched twice.
"""
from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path
from typing import Dict, List

UNIT_NAME = "friday.service"
UNIT_PATH = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")) / "systemd" / "user" / UNIT_NAME
LAUNCHER = Path.home() / ".local" / "bin" / "friday"
AUTOSTART = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")) / "autostart" / "friday-assistant.desktop"
DISABLED_AUTOSTART = AUTOSTART.with_suffix(".desktop.disabled-by-service")

# GUI needs the graphical session; a user service only sees the display once these are imported into the
# systemd --user manager (the installer does `import-environment`, and GNOME re-imports them at login).
_UNIT_TEMPLATE = """[Unit]
Description=F.R.I.D.A.Y. — lokalny asystent AI (usługa użytkownika)
After=graphical-session.target
PartOf=graphical-session.target

[Service]
Type=simple
ExecStart={launcher}
Restart=on-failure
RestartSec=5
# never escalate; this is a user service
NoNewPrivileges=true

[Install]
WantedBy=graphical-session.target
"""

_IMPORT_VARS = ["DISPLAY", "WAYLAND_DISPLAY", "XDG_RUNTIME_DIR", "DBUS_SESSION_BUS_ADDRESS", "XDG_CURRENT_DESKTOP"]


def _systemctl(*args: str, check: bool = False) -> subprocess.CompletedProcess:
    return subprocess.run(["systemctl", "--user", *args], capture_output=True, text=True, timeout=20, check=check)


def available() -> bool:
    """True when a systemd user instance is reachable (not the case on a non-systemd login)."""
    if not shutil.which("systemctl"):
        return False
    try:
        return _systemctl("is-system-running").returncode is not None
    except Exception:
        return False


def status() -> Dict[str, str]:
    enabled = _systemctl("is-enabled", UNIT_NAME).stdout.strip() or "disabled"
    active = _systemctl("is-active", UNIT_NAME).stdout.strip() or "inactive"
    return {"installed": "tak" if UNIT_PATH.exists() else "nie", "enabled": enabled, "active": active}


def install_and_enable(start_now: bool = False) -> Dict[str, object]:
    """Write + enable the user unit (starts at next login). Disables the .desktop autostart to avoid a double launch.
    Does NOT start a new instance unless start_now=True (one is usually already running)."""
    if not LAUNCHER.exists():
        return {"ok": False, "error": f"Brak launchera {LAUNCHER}. Zainstaluj FRIDAY (install.sh), potem spróbuj ponownie."}
    if not available():
        return {"ok": False, "error": "Brak instancji systemd --user (ta sesja nie używa systemd). Użyj autostartu .desktop."}
    UNIT_PATH.parent.mkdir(parents=True, exist_ok=True)
    tmp = UNIT_PATH.with_suffix(".service.tmp")
    tmp.write_text(_UNIT_TEMPLATE.format(launcher=LAUNCHER), encoding="utf-8")
    os.replace(tmp, UNIT_PATH)
    # make the graphical env visible to the user manager now (GNOME re-imports at login)
    with_env = [v for v in _IMPORT_VARS if os.environ.get(v)]
    if with_env:
        _systemctl("import-environment", *with_env)
    _systemctl("daemon-reload")
    res = _systemctl("enable", UNIT_NAME)
    if res.returncode != 0:
        return {"ok": False, "error": f"systemctl enable nie powiodło się: {res.stderr.strip()[:200]}"}
    moved = False
    if AUTOSTART.exists():
        try:
            os.replace(AUTOSTART, DISABLED_AUTOSTART)      # avoid launching twice at login
            moved = True
        except OSError:
            pass
    started = ""
    if start_now and _systemctl("is-active", UNIT_NAME).stdout.strip() != "active":
        started = "uruchomiono" if _systemctl("start", UNIT_NAME).returncode == 0 else "nie udało się uruchomić"
    return {"ok": True, "status": status(), "autostart_disabled": moved, "started": started,
            "message": "Usługa włączona — F.R.I.D.A.Y. wystartuje przy logowaniu."
                       + (" Wyłączono stary autostart .desktop (był dublet)." if moved else "")}


def disable(stop_now: bool = True) -> Dict[str, object]:
    """Disable (and optionally stop) the service; restore the .desktop autostart."""
    if not available():
        return {"ok": False, "error": "Brak instancji systemd --user."}
    _systemctl("disable", UNIT_NAME)
    if stop_now:
        _systemctl("stop", UNIT_NAME)
    restored = False
    if DISABLED_AUTOSTART.exists() and not AUTOSTART.exists():
        try:
            os.replace(DISABLED_AUTOSTART, AUTOSTART)
            restored = True
        except OSError:
            pass
    return {"ok": True, "status": status(), "autostart_restored": restored,
            "message": "Usługa wyłączona." + (" Przywrócono autostart .desktop." if restored else "")}


def logs(lines: int = 40) -> str:
    """Recent journald lines for the service (never contains secrets — see logging policy)."""
    r = _systemctl("--no-pager", "-n", str(int(lines)), "status", UNIT_NAME)
    return r.stdout or r.stderr


def turn_off_all() -> Dict[str, object]:
    """Autostart fully OFF: disable+stop the service and remove both the live and the disabled .desktop entries."""
    if available():
        _systemctl("disable", UNIT_NAME)
        _systemctl("stop", UNIT_NAME)
    for p in (AUTOSTART, DISABLED_AUTOSTART):
        try:
            p.unlink()
        except OSError:
            pass
    return {"ok": True, "status": status()}


def is_on() -> bool:
    """True when F.R.I.D.A.Y. is set to start at login (service enabled, or a .desktop autostart present)."""
    if available() and status().get("enabled") == "enabled":
        return True
    return AUTOSTART.exists()
