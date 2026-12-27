#!/usr/bin/env python3
"""
F.R.I.D.A.Y. openSUSE Integration Tools — core/opensuse_tools.py
Zypper, Snapper, systemd, FirewallD and hardware diagnostics for openSUSE Tumbleweed / Leap.

Every command is built as an argument list (never a shell string) from validated names,
root operations go through the safety switch, and long package transactions get long timeouts.
"""

import os
import re
import shutil
import subprocess
import xml.etree.ElementTree as ET
from typing import Dict, Any, List, Optional

PKG_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._+:@-]*$")
SERVICE_RE = re.compile(r"^[A-Za-z0-9@._:-]+$")

# zypper exit codes (man zypper, "EXIT CODES")
ZYPPER_EXIT = {
    0: "OK",
    1: "błąd wewnętrzny zypper",
    2: "błędna składnia polecenia",
    3: "nieprawidłowe argumenty",
    4: "problem z zależnościami lub transakcją",
    5: "wymagane uprawnienia root",
    6: "brak skonfigurowanych repozytoriów",
    7: "zypper jest zablokowany przez inny proces (np. PackageKit / YaST)",
    8: "błąd podczas commit transakcji",
    100: "dostępne są aktualizacje",
    101: "dostępne są poprawki bezpieczeństwa",
    102: "wymagany restart systemu",
    103: "wymagany restart menedżera pakietów",
    104: "nie znaleziono pakietu (capability not found)",
    105: "przerwano sygnałem",
    106: "niektóre repozytoria nie zostały odświeżone",
    107: "błąd skryptu RPM (pakiet zainstalowany)",
}
ZYPPER_OK_CODES = {0, 100, 101, 102, 103, 106, 107}

INSTALL_TIMEOUT = 1800
DUP_TIMEOUT = 5400


def _clean_names(raw) -> List[str]:
    names = raw.split() if isinstance(raw, str) else [str(x) for x in (raw or [])]
    bad = [n for n in names if not PKG_NAME_RE.match(n)]
    if bad:
        raise ValueError(f"Niedozwolone znaki w nazwie pakietu: {', '.join(bad)}")
    if not names:
        raise ValueError("Nie podano nazwy pakietu.")
    return names


class OpenSUSETools:
    def __init__(self, executor):
        self.executor = executor

    # ── privilege handling ────────────────────────────────────────────────────

    def privilege_prefix(self) -> Optional[List[str]]:
        """
        How to run a root command from the GUI: already root → nothing; passwordless sudo → `sudo -n`;
        graphical session → `pkexec` (polkit password dialog). None = cannot elevate.
        """
        if hasattr(os, "geteuid") and os.geteuid() == 0:
            return []
        if shutil.which("sudo"):
            try:
                if subprocess.run(["sudo", "-n", "true"], capture_output=True, timeout=5).returncode == 0:
                    return ["sudo", "-n"]
            except Exception:
                pass
        if shutil.which("pkexec") and (os.environ.get("WAYLAND_DISPLAY") or os.environ.get("DISPLAY")):
            return ["pkexec"]
        return None

    def _run_root(self, argv: List[str], reason: str, timeout: int) -> Dict[str, Any]:
        prefix = self.privilege_prefix()
        if prefix is None:
            return {"success": False, "stdout": "", "exit_code": 5, "blocked": False,
                    "stderr": "Brak możliwości uzyskania uprawnień root (brak sudo bez hasła i pkexec). "
                              f"Uruchom ręcznie: sudo {' '.join(argv)}"}
        return self.executor.run_argv(prefix + argv, timeout=timeout, confirm_reason=reason,
                                      env={"ZYPP_LOCK_TIMEOUT": "30"})

    @staticmethod
    def _zypper_result(res: Dict[str, Any], dry_run: bool = False) -> Dict[str, Any]:
        code = res.get("exit_code")
        ok = (code in ZYPPER_OK_CODES) and not res.get("blocked")
        return {
            "ok": ok,
            "exit_code": code,
            "meaning": ZYPPER_EXIT.get(code, "nieznany kod") if isinstance(code, int) and code >= 0 else res.get("stderr", ""),
            "dry_run": dry_run,
            "command": res.get("command", ""),
            "stdout": res.get("stdout", ""),
            "stderr": res.get("stderr", ""),
            "blocked": res.get("blocked", False),
        }

    # ── zypper ────────────────────────────────────────────────────────────────

    def zypper_search(self, query: str, installed_only: bool = False, limit: int = 25) -> Dict[str, Any]:
        """Search packages (no root needed); parses zypper's XML output into a compact list."""
        query = (query or "").strip()
        if not query or not PKG_NAME_RE.match(query.replace("*", "a")):
            return {"ok": False, "error": f"Niepoprawne zapytanie: '{query}'", "packages": [], "stdout": "", "stderr": ""}
        argv = ["zypper", "--non-interactive", "--no-refresh", "--xmlout", "search", "--details"]
        if installed_only:
            argv.append("--installed-only")
        argv.append(query)
        res = self.executor.run_argv(argv, timeout=90)
        packages = []
        try:
            root = ET.fromstring(res.get("stdout", "") or "<stream/>")
            seen = set()
            for s in root.iter("solvable"):
                key = (s.get("name"), s.get("edition"), s.get("repository"))
                if key in seen:
                    continue
                seen.add(key)
                packages.append({
                    "name": s.get("name", ""),
                    "version": s.get("edition", ""),
                    "arch": s.get("arch", ""),
                    "repo": s.get("repository", ""),
                    "installed": s.get("status") == "installed",
                    "summary": s.get("summary", ""),
                    "kind": s.get("kind", "package"),
                })
        except ET.ParseError:
            pass
        code = res.get("exit_code")
        lines = [
            f"{'✔' if p['installed'] else ' '} {p['name']} {p['version']} [{p['repo']}] — {p['summary']}"
            for p in packages[:limit]
        ]
        text = "\n".join(lines) if lines else ("Brak pakietów pasujących do zapytania." if code in (0, 104) else res.get("stderr", ""))
        return {"ok": code in (0, 104), "exit_code": code, "packages": packages[:limit],
                "total": len(packages), "stdout": text, "stderr": res.get("stderr", "")}

    def zypper_list_updates(self) -> Dict[str, Any]:
        """List pending updates (no root needed; uses cached repo metadata)."""
        res = self.executor.run_argv(["zypper", "--non-interactive", "--no-refresh", "list-updates"], timeout=120)
        return self._zypper_result(res)

    def zypper_install(self, packages, dry_run: bool = False) -> Dict[str, Any]:
        """Install packages non-interactively (root, confirmed). Snapper pre/post snapshots come from snapper-zypp-plugin."""
        try:
            names = _clean_names(packages)
        except ValueError as e:
            return {"ok": False, "error": str(e), "stdout": "", "stderr": str(e)}
        argv = ["zypper", "--non-interactive", "install", "--auto-agree-with-licenses"]
        if dry_run:
            argv.append("--dry-run")
        argv += names
        reason = f"Instalacja pakietów jako root{' (symulacja --dry-run)' if dry_run else ''}: {' '.join(names)}"
        return self._zypper_result(self._run_root(argv, reason, INSTALL_TIMEOUT), dry_run)

    def zypper_remove(self, packages, dry_run: bool = False) -> Dict[str, Any]:
        try:
            names = _clean_names(packages)
        except ValueError as e:
            return {"ok": False, "error": str(e), "stdout": "", "stderr": str(e)}
        argv = ["zypper", "--non-interactive", "remove"]
        if dry_run:
            argv.append("--dry-run")
        argv += names
        return self._zypper_result(self._run_root(argv, f"USUWANIE pakietów jako root: {' '.join(names)}", INSTALL_TIMEOUT), dry_run)

    def zypper_update(self, dry_run: bool = False) -> Dict[str, Any]:
        """Tumbleweed distribution upgrade (`zypper dup`)."""
        argv = ["zypper", "--non-interactive", "dist-upgrade", "--auto-agree-with-licenses"]
        if dry_run:
            argv.append("--dry-run")
        reason = "Aktualizacja całego systemu (zypper dup)" + (" — symulacja" if dry_run else "")
        return self._zypper_result(self._run_root(argv, reason, DUP_TIMEOUT), dry_run)

    def zypper_refresh(self) -> Dict[str, Any]:
        return self._zypper_result(self._run_root(["zypper", "--non-interactive", "refresh"], "Odświeżenie repozytoriów zypper", 600))

    # ── snapper ───────────────────────────────────────────────────────────────

    def snapper_list(self, limit: int = 10) -> Dict[str, Any]:
        if not shutil.which("snapper"):
            return {"ok": False, "stdout": "", "stderr": "snapper nie jest zainstalowany."}
        res = self.executor.run_argv(["snapper", "--no-headers", "--machine-readable", "csv", "list"], timeout=30)
        if res.get("exit_code") != 0:
            res = self._run_root(["snapper", "list"], "Odczyt listy migawek Snapper", 30)
            return {"ok": res.get("success"), "stdout": res.get("stdout", ""), "stderr": res.get("stderr", "")}
        rows = [r for r in res.get("stdout", "").splitlines() if r.strip()]
        return {"ok": True, "stdout": "\n".join(rows[-limit:]), "stderr": ""}

    # ── systemd ───────────────────────────────────────────────────────────────

    def manage_service(self, action: str, service_name: str, user: bool = False) -> Dict[str, Any]:
        """start / stop / restart / enable / disable (root, confirmed) and status / is-active (read-only)."""
        valid_actions = ["start", "stop", "restart", "enable", "disable", "status", "is-active"]
        if action not in valid_actions:
            return {"ok": False, "error": f"Niepoprawna akcja. Dostępne: {valid_actions}", "stdout": "", "stderr": ""}
        if not service_name or not SERVICE_RE.match(service_name):
            return {"ok": False, "error": f"Niepoprawna nazwa usługi: '{service_name}'", "stdout": "", "stderr": ""}
        base = ["systemctl", "--no-pager"] + (["--user"] if user else [])
        if action in ("status", "is-active") or user:
            argv = base + [action, service_name]
            if action in ("status", "is-active"):
                res = self.executor.run_argv(argv, timeout=30)
            else:
                res = self.executor.run_argv(argv, timeout=60, confirm_reason=f"systemctl --user {action} {service_name}")
        else:
            res = self._run_root(base + [action, service_name], f"Zmiana stanu usługi systemowej: {action} {service_name}", 90)
        # `status` returns 3 for an inactive unit — that's a valid answer, not a failure
        ok = res.get("exit_code") == 0 or (action in ("status", "is-active") and res.get("exit_code") in (3, 4))
        return {"ok": ok, "exit_code": res.get("exit_code"), "stdout": res.get("stdout", ""), "stderr": res.get("stderr", ""),
                "blocked": res.get("blocked", False)}

    def failed_services(self) -> Dict[str, Any]:
        res = self.executor.run_argv(["systemctl", "--no-pager", "--no-legend", "--failed"], timeout=20)
        units = [line.split()[0].lstrip("●").strip() or line.split()[1] for line in res.get("stdout", "").splitlines() if line.strip()]
        return {"ok": res.get("exit_code") == 0, "units": units, "stdout": res.get("stdout", "").strip() or "Brak usług w stanie failed.",
                "stderr": res.get("stderr", "")}

    # ── firewalld ─────────────────────────────────────────────────────────────

    def manage_firewall(self, action: str, port: str = "", protocol: str = "tcp", service: str = "") -> Dict[str, Any]:
        """add-port / remove-port / add-service / remove-service (permanent + reload), list (read-only)."""
        if not shutil.which("firewall-cmd"):
            return {"ok": False, "error": "firewall-cmd nie jest zainstalowany.", "stdout": "", "stderr": "firewall-cmd nie jest zainstalowany."}
        if action == "list":
            res = self._run_root(["firewall-cmd", "--list-all"], "Odczyt konfiguracji zapory", 30)
            return {"ok": res.get("success"), "stdout": res.get("stdout", ""), "stderr": res.get("stderr", "")}
        if action in ("add-port", "remove-port"):
            if not re.match(r"^\d{1,5}(-\d{1,5})?$", str(port)) or protocol not in ("tcp", "udp"):
                return {"ok": False, "error": "Port musi mieć postać 8080 lub 8000-8100, protokół tcp/udp.", "stdout": "", "stderr": ""}
            arg = f"--{action}={port}/{protocol}"
        elif action in ("add-service", "remove-service"):
            if not service or not SERVICE_RE.match(service):
                return {"ok": False, "error": "Niepoprawna nazwa usługi zapory.", "stdout": "", "stderr": ""}
            arg = f"--{action}={service}"
        else:
            return {"ok": False, "error": "Brak poprawnej argumentacji dla firewalld.", "stdout": "", "stderr": ""}

        res = self._run_root(["firewall-cmd", "--permanent", arg], f"Zmiana reguł zapory: {arg}", 60)
        if res.get("success"):
            reload = self._run_root(["firewall-cmd", "--reload"], "Przeładowanie zapory", 60)
            res["stdout"] = res.get("stdout", "") + reload.get("stdout", "")
        return {"ok": res.get("success"), "stdout": res.get("stdout", ""), "stderr": res.get("stderr", ""),
                "blocked": res.get("blocked", False)}

    # ── diagnostics ───────────────────────────────────────────────────────────

    def system_diagnostics(self) -> Dict[str, Any]:
        """Read-only hardware/OS health report: CPU, RAM, disks, GPU/VRAM, temperatures, failed units, pending updates."""
        report: Dict[str, Any] = {}
        lines: List[str] = []

        try:
            with open("/etc/os-release", encoding="utf-8") as f:
                osr = dict(line.rstrip("\n").split("=", 1) for line in f if "=" in line)
            report["os"] = osr.get("PRETTY_NAME", "").strip('"')
            lines.append(f"System: {report['os']} | kernel {os.uname().release}")
        except Exception:
            pass

        try:
            load1, load5, load15 = os.getloadavg()
            cpus = os.cpu_count() or 1
            with open("/proc/uptime") as f:
                up = float(f.read().split()[0])
            report["cpu"] = {"cores": cpus, "load": [load1, load5, load15]}
            lines.append(f"CPU: {cpus} wątków, load {load1:.2f} / {load5:.2f} / {load15:.2f} | uptime {up / 3600:.1f} h")
        except Exception:
            pass

        try:
            mem = {}
            with open("/proc/meminfo") as f:
                for line in f:
                    k, v = line.split(":", 1)
                    mem[k] = int(v.split()[0])
            total = mem["MemTotal"] / 1048576
            avail = mem.get("MemAvailable", 0) / 1048576
            swap_t = mem.get("SwapTotal", 0) / 1048576
            swap_f = mem.get("SwapFree", 0) / 1048576
            report["ram"] = {"total_gb": round(total, 1), "available_gb": round(avail, 1)}
            lines.append(f"RAM: {total - avail:.1f} / {total:.1f} GB zajęte | swap {swap_t - swap_f:.1f} / {swap_t:.1f} GB")
        except Exception:
            pass

        try:
            df = subprocess.run(["df", "-h", "-x", "tmpfs", "-x", "devtmpfs", "-x", "squashfs", "-x", "overlay",
                                 "--output=source,fstype,size,used,avail,pcent,target"],
                                capture_output=True, text=True, timeout=10)
            report["disks"] = df.stdout.strip()
            lines.append("Dyski:\n" + df.stdout.strip())
        except Exception:
            pass

        if shutil.which("nvidia-smi"):
            try:
                g = subprocess.run(["nvidia-smi", "--query-gpu=name,utilization.gpu,memory.used,memory.total,temperature.gpu,driver_version",
                                    "--format=csv,noheader,nounits"], capture_output=True, text=True, timeout=10)
                if g.returncode != 0:
                    err = (g.stdout + g.stderr).strip().splitlines()
                    hint = " — uruchom ponownie komputer (moduł jądra starszy niż biblioteki)" if "mismatch" in " ".join(err).lower() else ""
                    report["gpu_error"] = err[0] if err else "nvidia-smi error"
                    lines.append(f"GPU: Sterownik NVIDIA nie odpowiada ({report['gpu_error']}){hint}")
                for row in (g.stdout.strip().splitlines() if g.returncode == 0 else []):
                    name, util, used, total, temp, drv = [x.strip() for x in row.split(",")]
                    report.setdefault("gpu", []).append({"name": name, "util": util, "vram_used_mb": used, "vram_total_mb": total, "temp_c": temp})
                    lines.append(f"GPU: {name} | obciążenie {util}% | VRAM {int(used) / 1024:.1f}/{int(total) / 1024:.1f} GB | {temp}°C | sterownik {drv}")
            except Exception:
                pass

        if shutil.which("sensors"):
            try:
                s = subprocess.run(["sensors"], capture_output=True, text=True, timeout=10)
                temps = [l.strip() for l in s.stdout.splitlines() if re.search(r"(Tctl|Tdie|Package id|Composite|edge|temp1)\s*:", l)]
                if temps:
                    report["temps"] = temps
                    lines.append("Temperatury: " + " | ".join(t.split("(")[0].strip() for t in temps[:6]))
            except Exception:
                pass

        if os.path.exists("/run/reboot-needed"):
            report["reboot_needed"] = True
            lines.append("Restart: wymagany po aktualizacji systemu (zypper needs-rebooting)")

        failed = self.failed_services()
        report["failed_units"] = failed["units"]
        lines.append("Usługi failed: " + (", ".join(failed["units"]) if failed["units"] else "brak"))

        text = "\n".join(lines)
        return {"ok": True, "report": report, "stdout": text, "stderr": ""}
