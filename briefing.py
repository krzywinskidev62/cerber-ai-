#!/usr/bin/env python3
"""
F.R.I.D.A.Y. welcome briefing — briefing.py

Greeting for the time of day, a system health check with thresholds, rendered twice:
Markdown for the chat and a short spoken version. Everything comes from this computer.
"""

import concurrent.futures as _cf
import datetime as _dt
import re
import shutil
import subprocess
from typing import Any, Dict, List, Optional, Tuple

WEEKDAYS = ["poniedziałek", "wtorek", "środa", "czwartek", "piątek", "sobota", "niedziela"]
MONTHS = ["stycznia", "lutego", "marca", "kwietnia", "maja", "czerwca", "lipca", "sierpnia",
          "września", "października", "listopada", "grudnia"]

# per-source budget for the parallel briefing (s): a slow source is reported as unchecked, never blocks the rest
BUDGET = {"system": 20.0, "updates": 25.0}

LIMITS = {"disk_pct": 90, "ram_pct": 90, "swap_pct": 50, "load_per_core": 1.5, "cpu_temp": 85, "gpu_temp": 80}

def _disks() -> List[Tuple[str, int, str, str]]:
    """(mount, percent_used, used, size) for real filesystems, one entry per device."""
    out = subprocess.run(["df", "-h", "-x", "tmpfs", "-x", "devtmpfs", "-x", "squashfs", "-x", "overlay", "-x", "efivarfs",
                          "--output=source,pcent,used,size,target"], capture_output=True, text=True, timeout=10).stdout
    seen, disks = set(), []
    for line in out.splitlines()[1:]:
        parts = line.split(None, 4)
        if len(parts) < 5 or parts[0] in seen:
            continue
        seen.add(parts[0])
        disks.append((parts[4], int(parts[1].rstrip("%") or 0), parts[2], parts[3]))
    return disks


def friendly_mount(mount: str) -> str:
    """'/' → 'dysk systemowy', '/mnt/<uuid>' with label GRY → 'dysk GRY'."""
    if mount == "/":
        return "dysk systemowy"
    if mount == "/home":
        return "katalog domowy"
    try:
        label = subprocess.run(["findmnt", "-no", "LABEL", mount], capture_output=True, text=True, timeout=5).stdout.strip()
    except Exception:
        label = ""
    if label:
        return f"dysk {label}"
    tail = mount.rstrip("/").rsplit("/", 1)[-1]
    return "dysk danych" if re.fullmatch(r"[0-9a-f\-]{16,}", tail) else f"dysk {tail}"


def _pending_updates() -> Optional[int]:
    if not shutil.which("zypper"):
        return None
    try:
        out = subprocess.run(["zypper", "--non-interactive", "--no-refresh", "list-updates"],
                             capture_output=True, text=True, timeout=60).stdout
    except Exception:
        return None
    return sum(1 for line in out.splitlines() if re.match(r"^v\s*\|", line))


def _cpu_temp() -> Optional[float]:
    if not shutil.which("sensors"):
        return None
    try:
        out = subprocess.run(["sensors"], capture_output=True, text=True, timeout=10).stdout
    except Exception:
        return None
    m = re.search(r"(?:Tctl|Tdie|Package id \d+|CPU)\s*:\s*\+?(\d+(?:\.\d+)?)°C", out)
    return float(m.group(1)) if m else None


def check_system(orchestrator=None, include_updates: bool = True) -> Dict[str, Any]:
    """Returns {"ok": bool, "warnings": [...], "facts": [...], "updates": int|None}.
    include_updates=False skips the slow `zypper list-updates` (build_briefing runs it in parallel)."""
    import os
    warnings: List[Dict[str, str]] = []
    facts: List[str] = []

    def warn(text: str, spoken: str = ""):
        warnings.append({"text": text, "spoken": spoken or text})

    cores = os.cpu_count() or 1
    load1 = os.getloadavg()[0]
    facts.append(f"obciążenie CPU {load1:.2f} na {cores} wątków")
    if load1 / cores > LIMITS["load_per_core"]:
        warn(f"Wysokie obciążenie procesora: {load1:.1f} przy {cores} wątkach", "procesor jest mocno obciążony")

    mem = {}
    with open("/proc/meminfo") as f:
        for line in f:
            k, v = line.split(":", 1)
            mem[k] = int(v.split()[0])
    ram_pct = round(100 * (1 - mem.get("MemAvailable", 0) / mem["MemTotal"]))
    facts.append(f"RAM {ram_pct}% zajęte")
    if ram_pct >= LIMITS["ram_pct"]:
        warn(f"Mało wolnej pamięci RAM: zajęte {ram_pct}%", f"pamięć RAM jest zajęta w {ram_pct} procentach")
    if mem.get("SwapTotal"):
        swap_pct = round(100 * (1 - mem.get("SwapFree", 0) / mem["SwapTotal"]))
        if swap_pct >= LIMITS["swap_pct"]:
            warn(f"Intensywne użycie swapu: {swap_pct}%", "system intensywnie korzysta z pliku wymiany")

    try:
        for mount, pct, used, size in _disks():
            if mount == "/":
                facts.append(f"dysk systemowy {pct}% zajęty ({used} z {size})")
            if pct >= LIMITS["disk_pct"]:
                name = friendly_mount(mount)
                # a /mnt/<uuid> path is noise next to the label (and breaks the line in a narrow window)
                where = "" if re.search(r"[0-9a-f]{8}-[0-9a-f]{4}-", mount) else f" ({mount})"
                warn(f"Kończy się miejsce: {name}{where} — zajęte {pct}% ({used} z {size})",
                     f"na {name.replace('dysk ', 'dysku ', 1)} kończy się miejsce, zajęte jest {pct} procent")
    except Exception:
        pass

    t = _cpu_temp()
    if t is not None:
        facts.append(f"procesor {t:.0f}°C")
        if t >= LIMITS["cpu_temp"]:
            warn(f"Wysoka temperatura procesora: {t:.0f}°C", f"procesor ma wysoką temperaturę, {t:.0f} stopni")

    if shutil.which("nvidia-smi"):
        try:
            res = subprocess.run(["nvidia-smi", "--query-gpu=name,temperature.gpu,memory.used,memory.total",
                                  "--format=csv,noheader,nounits"], capture_output=True, text=True, timeout=10)
            out = (res.stdout + res.stderr).strip()
            if "mismatch" in out.lower():
                # Tumbleweed: `zypper dup` replaced the NVIDIA libraries but the old kernel module is still loaded
                warn("Sterownik NVIDIA nie działa — biblioteki zaktualizowane, moduł jądra jeszcze stary. Uruchom ponownie komputer.",
                     "sterownik karty graficznej czeka na restart po aktualizacji")
            elif res.returncode != 0 or "," not in out:
                warn(f"Karta graficzna nie odpowiada (nvidia-smi: {out.splitlines()[0][:80] if out else 'brak odpowiedzi'})",
                     "karta graficzna nie odpowiada")
            else:
                name, temp, used, total = [x.strip() for x in out.splitlines()[0].split(",")]
                facts.append(f"karta {name.replace('NVIDIA ', '').replace('GeForce ', '')} {temp}°C")
                if int(temp) >= LIMITS["gpu_temp"]:
                    warn(f"Wysoka temperatura karty graficznej: {temp}°C", f"karta graficzna ma {temp} stopni")
        except Exception:
            pass

    if os.path.exists("/run/reboot-needed"):
        warn("Po aktualizacji systemu wymagany jest restart (zypper needs-rebooting).",
             "po aktualizacji system wymaga ponownego uruchomienia")

    try:
        out = subprocess.run(["systemctl", "--no-pager", "--no-legend", "--failed"], capture_output=True, text=True, timeout=15).stdout
        units = [u for u in (line.replace("●", " ").split()[0] for line in out.splitlines() if line.strip()) if u]
        if units:
            warn("Usługi z błędem: " + ", ".join(units[:5]) + (f" i {len(units) - 5} innych" if len(units) > 5 else ""),
                 f"{len(units)} {'usługa zgłasza' if len(units) == 1 else 'usługi zgłaszają'} błąd: "
                 + ", ".join(u.rsplit('.', 1)[0] for u in units[:3]))
    except Exception:
        pass

    if orchestrator is not None:
        llm = orchestrator.llm
        if not llm.check_connection():
            warn(f"Serwer Ollama nie odpowiada ({llm.host})", "serwer modeli językowych Ollama nie odpowiada")
        elif llm.model not in llm.list_models():
            warn(f"Model {llm.model} nie jest pobrany w Ollama", "wybrany model językowy nie jest pobrany")

    updates = _pending_updates() if include_updates else None
    return {"ok": not warnings, "warnings": warnings, "facts": facts, "updates": updates}


# ── composition ────────────────────────────────────────────────────────────────

def _greeting(now: _dt.datetime) -> str:
    if 5 <= now.hour < 18:
        return "Dzień dobry"
    if 18 <= now.hour < 23:
        return "Dobry wieczór"
    return "Witaj — pracujesz do późna"


def _updates_phrase(n: int) -> str:
    if n == 1:
        return "1 aktualizacja"
    if 2 <= n % 10 <= 4 and not 12 <= n % 100 <= 14:
        return f"{n} aktualizacje"
    return f"{n} aktualizacji"


def compose(now: _dt.datetime, health: Dict[str, Any], name: str = "") -> Dict[str, str]:
    greet = _greeting(now)
    date = f"{WEEKDAYS[now.weekday()]}, {now.day} {MONTHS[now.month - 1]} {now.year}"
    who = f", {name}" if name else ""
    md = [f"**{greet}{who}!** Jest {date}, godz. {now:%H:%M}."]
    spoken = [f"{greet}{who}. Jest {WEEKDAYS[now.weekday()]}, {now.day} {MONTHS[now.month - 1]}, godzina {now:%H:%M}."]

    updates = health.get("updates")
    upd_md = f" Do zainstalowania: {_updates_phrase(updates)} (`zypper dup`)." if updates else ""
    if health["ok"]:
        md.append(f"\n✅ **Stan systemu: wszystko w normie** — " + ", ".join(health["facts"]) + "." + upd_md)
        spoken.append("Sprawdziłam system — wszystko działa w normie."
                      + (f" Czeka {_updates_phrase(updates)} do zainstalowania." if updates else ""))
    else:
        n = len(health["warnings"])
        md.append(f"\n⚠️ **Stan systemu: {n} {'uwaga' if n == 1 else ('uwagi' if n < 5 else 'uwag')}**")
        md += [f"- {w['text']}" for w in health["warnings"]]
        md.append("\nPozostałe parametry: " + ", ".join(health["facts"]) + "." + upd_md)
        spoken.append(f"Sprawdziłam system. {'Jedna rzecz wymaga' if n == 1 else f'{n} rzeczy wymagają'} uwagi: "
                      + "; ".join(w["spoken"] for w in health["warnings"][:3]) + ".")
        if updates:
            spoken.append(f"Czeka też {_updates_phrase(updates)}.")
    spoken.append("W czym mogę dziś pomóc?")
    return {"markdown": "\n".join(md), "spoken": " ".join(spoken), "history": "\n".join(md)}


def build_briefing(orchestrator=None, config=None, now: Optional[_dt.datetime] = None) -> Dict[str, Any]:
    if config is None:
        from config import get_config
        config = get_config()
    now = now or _dt.datetime.now()
    # all checks at once: the briefing takes as long as the slowest one, not their sum
    ex = _cf.ThreadPoolExecutor(max_workers=2, thread_name_prefix="briefing")
    f_system = ex.submit(check_system, orchestrator, False)
    f_updates = ex.submit(_pending_updates)
    started = _dt.datetime.now()

    def result(fut, budget: float):
        """Value of `fut`, waiting at most until `budget` seconds after the briefing started."""
        left = budget - (_dt.datetime.now() - started).total_seconds()
        return fut.result(timeout=max(0.0, left))

    try:
        health = result(f_system, BUDGET["system"])
    except Exception as e:
        health = {"ok": False, "facts": [], "updates": None,
                  "warnings": [{"text": f"Nie udało się sprawdzić systemu ({e or 'przekroczono czas'})",
                                "spoken": "nie udało się sprawdzić stanu systemu"}]}
    try:
        health["updates"] = result(f_updates, BUDGET["updates"])
    except Exception:
        health["updates"] = None   # zypper locked / slow: just omit the update count
    ex.shutdown(wait=False, cancel_futures=True)   # a hung check must not hold the briefing
    name = getattr(config.ui, "user_name", "") or ""
    out = compose(now, health, name)
    out.update({"health": health})
    return out
