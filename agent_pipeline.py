#!/usr/bin/env python3
"""
F.R.I.D.A.Y. multi-agent pipeline — agent_pipeline.py

Three local Ollama agents work through a complex programming / system task:

  1. PLANISTA    (Architect) — breaks the request into precise technical steps and the files to write
                               (structured JSON output);
  2. PROGRAMISTA (Coder)     — writes those files (Python / Bash / Podman units) for openSUSE + Podman;
  3. AUDYTOR     (Validator) — deterministic checks (syntax, destructive commands, risky calls, wrong distro
                               tooling) plus an LLM review. Blocking findings go back to the Coder
                               (feedback loop, at most `agents.max_fix_rounds` corrections).

Generated code is NEVER executed here: it is only validated statically and saved to a run directory
(`agents.output_dir`) for the user to review. Entry points: `/agent <zadanie>` (GUI and fridaycli),
`fridaycli --agent "<zadanie>"`, and the `agent_pipeline` tool the main model may call.
"""

import ast
import datetime as _dt
import functools
import importlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional, Tuple

import yaml

try:
    _ollama: Any = importlib.import_module("ollama")
except ImportError:
    _ollama = None

DEFAULT_OUTPUT_DIR = Path.home() / ".local" / "share" / "friday-assistant" / "agent_runs"
ROLES = ("architect", "coder", "validator")
ROLE_LABELS = {"architect": "PLANISTA", "coder": "PROGRAMISTA", "validator": "AUDYTOR"}
AGENT_COMMAND_RE = re.compile(r"^\s*/(?:agent|agenci|agents)\b\s*(.*)$", re.IGNORECASE | re.DOTALL)
OOM_MARKERS = ("cudamalloc failed", "out of memory", "failed to allocate buffer", "kv cache", "alloc_tensor_range")


def agent_command_task(query: str) -> Optional[str]:
    """'/agent <zadanie>' → '<zadanie>' ('' when no task given); None when the query is not an agent command."""
    m = AGENT_COMMAND_RE.match(query or "")
    return m.group(1).strip() if m else None


class AgentPipelineError(Exception):
    """A failure the user can act on (Ollama down, model missing, …); the message is shown as-is."""


class _Cancelled(Exception):
    pass


# ─────────────────────────────────────────────────────────────────────────────
# Data
# ─────────────────────────────────────────────────────────────────────────────

@dataclass
class Issue:
    severity: str            # critical | error | warning | info (a verified fact for the reviewer)
    message: str
    file: str = ""
    line: int = 0
    source: str = "static"   # static (deterministic check) | llm (AUDYTOR review)
    fix: str = ""

    @property
    def blocking(self) -> bool:
        return self.severity in ("critical", "error")

    def render(self) -> str:
        where = f"`{self.file}{':' + str(self.line) if self.line else ''}` " if self.file else ""
        fix = f" → {self.fix}" if self.fix else ""
        return f"[{self.severity}] {where}{self.message}{fix}"


@dataclass
class Plan:
    goal: str
    steps: List[str]
    files: List[Dict[str, str]]     # {path, language, purpose}
    risks: List[str] = field(default_factory=lambda: [])
    requirements: List[str] = field(default_factory=lambda: [])   # acceptance criteria the AUDYTOR checks one by one

    def render(self) -> str:
        lines = [f"Cel: {self.goal}", "Kroki:"]
        lines += [f"  {i}. {s}" for i, s in enumerate(self.steps, 1)]
        if self.requirements:
            lines.append("Wymagania (kryteria akceptacji):")
            lines += [f"  - {r}" for r in self.requirements]
        if self.files:
            lines.append("Pliki:")
            lines += [f"  - {f['path']} ({f.get('language', '?')}): {f.get('purpose', '')}" for f in self.files]
        if self.risks:
            lines.append("Ryzyka: " + "; ".join(self.risks))
        return "\n".join(lines)


@dataclass
class PipelineResult:
    ok: bool
    task: str
    plan: Optional[Plan] = None
    files: Dict[str, str] = field(default_factory=lambda: {})
    issues: List[Issue] = field(default_factory=lambda: [])   # findings of the last audit
    approved: bool = False
    rounds: int = 0                                            # coder passes (1 = no corrections needed)
    summary: str = ""
    run_dir: str = ""
    error: str = ""
    cancelled: bool = False

    def to_markdown(self, include_code: bool = True, max_lines: int = 200) -> str:
        if self.error and not self.files:
            return f"❌ Potok agentów: {self.error}"
        md = ["### 🤖 Potok agentów: PLANISTA → PROGRAMISTA → AUDYTOR", f"**Zadanie:** {self.task}"]
        if self.plan:
            md.append(f"\n**Plan** — {self.plan.goal}")
            md += [f"{i}. {s}" for i, s in enumerate(self.plan.steps, 1)]
        if self.files:
            md.append("\n**Pliki:** " + ", ".join(f"`{p}` ({len(c.splitlines())} linii)" for p, c in self.files.items()))
        corrections = max(self.rounds - 1, 0)
        if self.approved:
            md.append(f"\n**Weryfikacja:** ✅ zatwierdzone przez AUDYTORA"
                     + (f" po {corrections} poprawkach" if corrections else " bez poprawek") + ".")
        elif self.files:
            md.append(f"\n**Weryfikacja:** ⚠️ NIE zatwierdzone po {corrections} poprawkach — pozostałe problemy blokujące:")
            md += [f"- {i.render()}" for i in self.issues if i.blocking]
        warnings = [i for i in self.issues if not i.blocking]
        if warnings:
            md.append("\n**Uwagi audytora:**")
            md += [f"- {i.render()}" for i in warnings[:12]]
        if self.summary:
            md.append(f"\n_{self.summary}_")
        if self.error:
            md.append(f"\n⚠️ {self.error}")
        if self.run_dir:
            md.append(f"\n📁 Zapisano w: `{self.run_dir}` (pliki + RAPORT.md)")
        md.append("ℹ️ Kod nie był uruchamiany — przejrzyj go przed użyciem.")
        if include_code:
            for path, content in self.files.items():
                lines = content.splitlines()
                body = "\n".join(lines[:max_lines]) + (f"\n# … (+{len(lines) - max_lines} linii w pliku)" if len(lines) > max_lines else "")
                fence = "````" if "```" in body else "```"   # a README with its own code blocks
                md.append(f"\n**`{path}`**\n{fence}{_lang_of(path)}\n{body}\n{fence}")
        return "\n".join(md)


# ─────────────────────────────────────────────────────────────────────────────
# Prompts
# ─────────────────────────────────────────────────────────────────────────────

ARCHITECT_PROMPT = """Jesteś PLANISTĄ (architektem oprogramowania) w zespole agentów F.R.I.D.A.Y.
Środowisko docelowe: {env}
Rozbij zadanie użytkownika na precyzyjne, wykonalne kroki techniczne (3–10 kroków) i wskaż pliki do napisania:
Python 3 lub Bash; dla kontenerów Podman: Containerfile i/lub jednostki Quadlet (.container); usługi: jednostki systemd.
- kroki: każdy to JEDNO krótkie zdanie (co, jakim narzędziem, z jaką obsługą błędów) — BEZ kodu i bez treści plików;
- pliki: ścieżki względne w katalogu projektu (np. main.py, scripts/run.sh, systemd/app.timer), nigdy /home/… ani /etc/…;
- wymagania: sprawdzalne kryteria akceptacji wzięte wprost z zadania, z konkretnymi wartościami
  (np. "uruchamianie codziennie o 2:00", "usuwa archiwa starsze niż 7 dni", "nazwa archiwum zawiera datę").
Odpowiedz wyłącznie obiektem JSON zgodnym ze schematem."""

CODER_PROMPT = """Jesteś PROGRAMISTĄ w zespole agentów F.R.I.D.A.Y. Piszesz kompletny, działający kod według planu PLANISTY.
Środowisko docelowe: {env}
Zasady:
- zrealizuj DOKŁADNIE każde wymaganie z planu — konkretne wartości (godziny, ścieżki, liczby dni) muszą się zgadzać;
- ścieżki plików w odpowiedzi względne, tak jak w planie (bez /home/…);
- openSUSE: pakiety przez zypper (nigdy apt/yum/dnf), usługi przez systemd, zapora przez firewalld;
- kontenery przez podman (rootless, bez sudo), usługi kontenerów jako Quadlety w ~/.config/containers/systemd/;
- Python 3 — biblioteka standardowa, chyba że plan wymaga inaczej; obsługa wyjątków i czytelne komunikaty;
- Bash — `#!/usr/bin/env bash` i `set -euo pipefail`, cytowane zmienne, sprawdzanie wymaganych poleceń;
- bez destrukcyjnych operacji bez wyraźnego potwierdzenia, bez haseł i tokenów w kodzie, bez `curl | sh`.
Format odpowiedzi — KAŻDY plik w CAŁOŚCI, dokładnie tak:
### PLIK: ścieżka/względna
```język
treść pliku
```
Po plikach możesz dodać jedno krótkie zdanie podsumowania. Nic więcej."""

VALIDATOR_PROMPT = """Jesteś AUDYTOREM (testerem i audytorem bezpieczeństwa) w zespole agentów F.R.I.D.A.Y.
Środowisko docelowe: {env}
Sprawdź kod PROGRAMISTY pod kątem: błędów logicznych i składniowych, zgodności z zadaniem i planem,
bezpieczeństwa (destrukcyjne komendy, wstrzykiwanie poleceń, hasła w kodzie, brak walidacji wejścia)
oraz zgodności ze środowiskiem openSUSE / Podman.
Najpierw oceń OSOBNO każde wymaganie z listy WYMAGANIA: spelnione=true tylko wtedy, gdy kod faktycznie je realizuje —
porównaj konkretne wartości (np. godzina w OnCalendar, liczba dni w find -mtime, ścieżki). W uzasadnieniu wskaż linię kodu.
Wyniki automatycznej analizy statycznej dostaniesz osobno — nie powtarzaj ich.
Waga "error" tylko gdy kod nie zadziała, nie realizuje zadania albo jest niebezpieczny; drobiazgi i styl to "warning".
Nie wymyślaj problemów: jeśli kod jest poprawny, zwróć pustą listę problemów i zatwierdzone=true.
Odpowiedz wyłącznie obiektem JSON zgodnym ze schematem."""

PLAN_SCHEMA: Dict[str, Any] = {
    "type": "object",
    "properties": {
        "cel": {"type": "string"},
        "kroki": {"type": "array", "items": {"type": "string"}},
        "pliki": {"type": "array", "items": {
            "type": "object",
            "properties": {"sciezka": {"type": "string"}, "jezyk": {"type": "string"},
                           "przeznaczenie": {"type": "string"}},
            "required": ["sciezka", "jezyk", "przeznaczenie"]}},
        "ryzyka": {"type": "array", "items": {"type": "string"}},
        "wymagania": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["cel", "kroki", "pliki", "wymagania"],
}

REVIEW_SCHEMA: Dict[str, Any] = {
    "type": "object",
    "properties": {
        "zatwierdzone": {"type": "boolean"},
        "problemy": {"type": "array", "items": {
            "type": "object",
            "properties": {"waga": {"type": "string", "enum": ["error", "warning"]}, "plik": {"type": "string"},
                           "linia": {"type": "integer"}, "opis": {"type": "string"}, "poprawka": {"type": "string"}},
            "required": ["waga", "opis"]}},
        "wymagania": {"type": "array", "items": {
            "type": "object",
            "properties": {"wymaganie": {"type": "string"}, "spelnione": {"type": "boolean"},
                           "uzasadnienie": {"type": "string"}},
            "required": ["wymaganie", "spelnione", "uzasadnienie"]}},
        "podsumowanie": {"type": "string"},
    },
    "required": ["wymagania", "zatwierdzone", "problemy", "podsumowanie"],
}


@functools.lru_cache(maxsize=1)
def detect_environment() -> str:
    """Short description of the machine the generated code targets (distro, Python, Podman)."""
    distro = "openSUSE Tumbleweed"
    try:
        m = re.search(r'^PRETTY_NAME="?([^"\n]+)"?', Path("/etc/os-release").read_text(encoding="utf-8"), re.MULTILINE)
        if m:
            distro = m.group(1)
    except OSError:
        pass
    podman = "Podman dostępny (rootless)" if shutil.which("podman") else "Podman niezainstalowany (zypper in podman)"
    return f"{distro}, Python {sys.version_info.major}.{sys.version_info.minor}, Bash, systemd, {podman}"


# ─────────────────────────────────────────────────────────────────────────────
# Parsing helpers
# ─────────────────────────────────────────────────────────────────────────────

_EXT_BY_LANG = {"python": "py", "py": "py", "bash": "sh", "sh": "sh", "shell": "sh", "zsh": "sh",
                "yaml": "yaml", "yml": "yaml", "json": "json", "dockerfile": "Containerfile",
                "containerfile": "Containerfile", "ini": "container", "systemd": "container", "toml": "toml"}
_LANG_BY_EXT = {".py": "python", ".sh": "bash", ".bash": "bash", ".yaml": "yaml", ".yml": "yaml", ".json": "json",
                ".toml": "toml", ".container": "ini", ".service": "ini", ".timer": "ini"}

_FILE_HEADER_RE = re.compile(r"^(?:#{1,4}\s*)?\**\s*(?:PLIK|FILE)\s*:?\s*\**\s*`?([^\n`*]+?)`?\s*\**\s*$",
                             re.IGNORECASE | re.MULTILINE)
_BARE_BLOCK_RE = re.compile(r"```([\w+.-]*)[ \t]*\n(.*?)\n?```", re.DOTALL)


def _lang_of(path: str) -> str:
    name = Path(path).name
    if name in ("Containerfile", "Dockerfile"):
        return "dockerfile"
    return _LANG_BY_EXT.get(Path(path).suffix.lower(), "")


def safe_rel_path(path: str) -> Optional[str]:
    """A generated path made safe to write under the run directory (relative, no '..', sane characters)."""
    parts = [p for p in re.split(r"[\\/]+", path.strip().strip("`'\"")) if p not in ("", ".", "..", "~")]
    parts = [re.sub(r"[^\w.+-]", "_", p) for p in parts]
    return "/".join(parts) if parts else None


def parse_coder_files(text: str, planned: Iterable[str] = ()) -> Dict[str, str]:
    """Files from the Coder's answer: '### PLIK: path' + fenced block; bare blocks fall back to planned names."""
    files: Dict[str, str] = {}
    headers = list(_FILE_HEADER_RE.finditer(text))
    for i, h in enumerate(headers):
        # the file runs from its opening fence to the LAST closing fence before the next header, so a README
        # that itself contains ``` blocks is not cut short
        segment = text[h.end():headers[i + 1].start() if i + 1 < len(headers) else len(text)]
        opening = re.search(r"^[ \t]*```[\w+.-]*[ \t]*$", segment, re.MULTILINE)
        if not opening:
            continue
        body = segment[opening.end():]
        closings = list(re.finditer(r"^[ \t]*```[ \t]*$", body, re.MULTILINE))
        if closings:
            body = body[:closings[-1].start()]
        path = safe_rel_path(h.group(1))
        if path and body.strip():
            files[path] = body.strip("\n").rstrip() + "\n"
    if files:
        return files
    names = list(planned)
    for i, m in enumerate(_BARE_BLOCK_RE.finditer(text)):
        lang, body = m.group(1).lower(), m.group(2)
        if not body.strip():
            continue
        if i < len(names) and (path := safe_rel_path(names[i])):
            files[path] = body.rstrip() + "\n"
        else:
            ext = _EXT_BY_LANG.get(lang, "txt")
            files[ext if ext == "Containerfile" else f"plik_{i + 1}.{ext}"] = body.rstrip() + "\n"
    return files


def _parse_json(text: str) -> Optional[Dict[str, Any]]:
    for candidate in (text, *(m.group(0) for m in re.finditer(r"\{.*\}", text, re.DOTALL))):
        try:
            data = json.loads(candidate)
        except (ValueError, TypeError):
            continue
        if isinstance(data, dict):
            return data  # type: ignore[return-value]
    return None


def _as_list(value: Any) -> List[Any]:
    if isinstance(value, list):
        items: List[Any] = list(value)  # type: ignore[arg-type]
        return items
    return [] if value in (None, "") else [value]


def _first(d: Dict[str, Any], *keys: str, default: Any = None) -> Any:
    for k in keys:
        if d.get(k) not in (None, ""):
            return d[k]
    return default


def _step_text(step: Any, limit: int = 220) -> str:
    """First line of a plan step, capped — models like to paste whole files into a 'step'."""
    if isinstance(step, dict):
        spec: Dict[str, Any] = step  # type: ignore[assignment]
        step = _first(spec, "opis", "description", "krok", default=spec)
    first = next((ln.strip() for ln in str(step).splitlines() if ln.strip()), "")
    first = first.rstrip(":").strip()
    return first if len(first) <= limit else first[:limit - 1].rstrip() + "…"


def parse_plan(text: str, task: str) -> Plan:
    data = _parse_json(text)
    if data is None:  # not JSON — keep the model's lines as steps rather than failing the run
        steps = [re.sub(r"^\s*(?:\d+[.)]|[-*•])\s*", "", ln).strip() for ln in text.splitlines()]
        return Plan(goal=task, steps=[s for s in steps if s][:12] or [task], files=[])
    steps = [_step_text(s) for s in _as_list(_first(data, "kroki", "steps", default=[]))]
    files: List[Dict[str, str]] = []
    for f in _as_list(_first(data, "pliki", "files", default=[])):
        spec: Dict[str, Any] = f if isinstance(f, dict) else {"sciezka": str(f)}
        path = safe_rel_path(str(_first(spec, "sciezka", "ścieżka", "path", "plik", default="")))
        if path:
            files.append({"path": path,
                          "language": str(_first(spec, "jezyk", "język", "language", default=_lang_of(path))),
                          "purpose": str(_first(spec, "przeznaczenie", "purpose", "opis", default=""))})
    return Plan(goal=_step_text(_first(data, "cel", "goal", default=task), limit=300),
                steps=[s for s in steps if s] or [task], files=files,
                risks=[_step_text(r) for r in _as_list(_first(data, "ryzyka", "risks", default=[]))],
                requirements=[r for r in (_step_text(x) for x in
                                          _as_list(_first(data, "wymagania", "requirements", default=[]))) if r])


def _severity(value: Any) -> str:
    v = str(value or "").lower()
    if v.startswith(("crit", "kryt")):
        return "critical"
    if v.startswith(("err", "błą", "bla", "high", "wysok")):
        return "error"
    return "warning"


def parse_review(text: str) -> Tuple[List[Issue], str]:
    data = _parse_json(text)
    if data is None:
        return [Issue("warning", "AUDYTOR nie zwrócił poprawnego JSON — przegląd LLM pominięty.", source="llm")], ""
    issues: List[Issue] = []
    for p in _as_list(_first(data, "problemy", "issues", default=[])):
        if not isinstance(p, dict):
            continue
        item: Dict[str, Any] = p
        desc = str(_first(item, "opis", "description", "message", default="")).strip()
        if not desc:
            continue
        try:
            line = int(_first(item, "linia", "line", default=0) or 0)
        except (TypeError, ValueError):
            line = 0
        issues.append(Issue(_severity(_first(item, "waga", "severity")), desc,
                            file=str(_first(item, "plik", "file", default="")), line=line, source="llm",
                            fix=str(_first(item, "poprawka", "fix", default="")).strip()))
    for w in _as_list(_first(data, "wymagania", "requirements", default=[])):
        if isinstance(w, dict):
            req: Dict[str, Any] = w  # type: ignore[assignment]
            if _first(req, "spelnione", "spełnione", "met", default=True) is False:
                why = str(_first(req, "uzasadnienie", "reason", default="")).strip()
                issues.append(Issue("error", f"niespełnione wymaganie: {_first(req, 'wymaganie', 'requirement', default='?')}"
                                    + (f" — {why}" if why else ""), source="llm"))
    return issues, str(_first(data, "podsumowanie", "summary", default="")).strip()


# ─────────────────────────────────────────────────────────────────────────────
# Deterministic checks (AUDYTOR, part 1) — nothing is executed
# ─────────────────────────────────────────────────────────────────────────────

# (regex, message) — patterns in shell lines and in Python string literals
CRITICAL_SHELL: List[Tuple[str, str]] = [
    (r"\brm\s+(?=[^;|&\n]*-[a-zA-Z]*[rR])(?:-\S+\s+)*(?:--no-preserve-root\s+)?(?:/|/\*|~/?|\$HOME/?|\$\{HOME\}/?|\*)(?=[\s;|&\"')]|$)",
     "rm -r na katalogu głównym / domowym / wszystkim w bieżącym katalogu"),
    (r"\bmkfs(?:\.\w+)?\s", "formatowanie systemu plików (mkfs)"),
    (r"\bdd\b[^\n]*\bof=/dev/(?:sd|nvme|vd|hd|mmcblk|xvd)", "dd nadpisuje urządzenie dyskowe"),
    (r">\s*/dev/(?:sd|nvme|vd|hd|mmcblk)\w*", "zapis bezpośrednio na urządzenie dyskowe"),
    (r"\b(?:curl|wget)\b[^|\n]*\|\s*(?:sudo\s+)?(?:ba|z|da)?sh\b", "pobieranie i uruchamianie skryptu z sieci bez weryfikacji (curl | sh)"),
    (r":\(\)\s*\{\s*:\s*\|\s*:\s*&\s*\}\s*;\s*:", "fork bomb"),
    (r"\bchmod\s+(?:-R\s+)?0?777\s+/(?=[\s;]|$)", "chmod 777 na katalogu głównym"),
]
ERROR_SHELL: List[Tuple[str, str]] = [
    (r"\b(?:apt|apt-get|yum|dnf)\s+(?:-\S+\s+)*(?:install|update|upgrade|remove)\b",
     "menedżer pakietów spoza openSUSE — użyj zypper"),
]
WARNING_SHELL: List[Tuple[str, str]] = [
    (r"\bchmod\s+(?:-R\s+)?0?777\b", "chmod 777 — zbyt szerokie uprawnienia"),
    (r"\bzypper\s+(?:-\S+\s+)*(?:rm|remove|dup|dist-upgrade)\b(?![^\n]*(?:--dry-run|\s-D\b))",
     "zypper zmienia system — rozważ --dry-run / potwierdzenie"),
    (r"\bsystemctl\s+(?:--\S+\s+)*(?:stop|disable|mask|poweroff|reboot)\b", "systemctl zatrzymuje/wyłącza usługę lub system"),
    (r"^\s*(?:sudo\s+)?(?:shutdown|reboot|poweroff)\b", "wyłączenie / restart systemu"),
    (r"\bpodman\s+run\b[^\n]*--privileged", "kontener --privileged"),
    (r"\bpodman\s+run\b[^\n]*-v\s+/:/", "montowanie całego / w kontenerze"),
    (r"\b(?:curl|wget)\b[^\n]*(?:\s-k\b|--insecure|--no-check-certificate)", "wyłączona weryfikacja TLS"),
    (r"\bdocker\s+(?:run|build|compose|pull)\b", "docker — w tym środowisku używaj podman"),
]
SECRET_RE = re.compile(r"(?i)\b(?:password|passwd|hasło|haslo|secret|token|api_key|apikey)\w*\s*[:=]\s*[\"'][^\"'\s$]{6,}[\"']")


def _scan_text(text: str, path: str, line: int, shell_line: bool) -> List[Issue]:
    issues: List[Issue] = []
    for table, sev in ((CRITICAL_SHELL, "critical"), (ERROR_SHELL, "error"), (WARNING_SHELL, "warning")):
        for rx, msg in table:
            if re.search(rx, text, re.MULTILINE):
                issues.append(Issue(sev, msg, path, line))
                if sev != "warning":
                    return issues  # one finding per line is enough; the worst wins
    if shell_line and re.match(r"\s*sudo\b", text):
        issues.append(Issue("warning", "skrypt wymaga uprawnień root (sudo)", path, line))
    return issues


def _call_name(func: ast.expr) -> str:
    if isinstance(func, ast.Name):
        return func.id
    if isinstance(func, ast.Attribute):
        base = _call_name(func.value)
        return f"{base}.{func.attr}" if base else func.attr
    return ""


def _is_const(node: Optional[ast.expr], value: Any) -> bool:
    return isinstance(node, ast.Constant) and node.value is value


def _check_python(path: str, src: str) -> List[Issue]:
    try:
        tree = ast.parse(src, filename=path)
    except SyntaxError as e:
        return [Issue("error", f"błąd składni Pythona: {e.msg}", path, e.lineno or 0)]
    issues: List[Issue] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and len(node.value) > 3:
            issues += [i for i in _scan_text(node.value, path, getattr(node, "lineno", 0), False)]
        elif isinstance(node, ast.Call):
            name = _call_name(node.func)
            kw = {k.arg: k.value for k in node.keywords if k.arg}
            if name in ("eval", "exec"):
                issues.append(Issue("warning", f"{name}() — ryzyko wykonania dowolnego kodu", path, node.lineno))
            elif name in ("os.system", "os.popen"):
                issues.append(Issue("warning", f"{name}() — użyj subprocess.run z listą argumentów", path, node.lineno))
            elif name.startswith("subprocess.") and _is_const(kw.get("shell"), True):
                issues.append(Issue("warning", "subprocess z shell=True — ryzyko wstrzyknięcia poleceń", path, node.lineno))
            elif name == "yaml.load" and "Loader" not in kw:
                issues.append(Issue("warning", "yaml.load bez Loadera — użyj yaml.safe_load", path, node.lineno))
            elif name in ("pickle.load", "pickle.loads"):
                issues.append(Issue("warning", "pickle na niezaufanych danych pozwala wykonać kod", path, node.lineno))
            if _is_const(kw.get("verify"), False):
                issues.append(Issue("warning", "verify=False — wyłączona weryfikacja TLS", path, node.lineno))
    return issues


def _check_shell(path: str, src: str) -> List[Issue]:
    issues: List[Issue] = []
    bash = shutil.which("bash")
    if bash:
        with tempfile.NamedTemporaryFile("w", suffix=".sh", encoding="utf-8", delete=False) as tmp:
            tmp.write(src)
        try:
            p = subprocess.run([bash, "-n", tmp.name], capture_output=True, text=True, timeout=10,
                               stdin=subprocess.DEVNULL)   # -n: parse only, never executes
            if p.returncode != 0:
                err = p.stderr.replace(tmp.name, path).strip()
                m = re.search(r"(?:line|linia|wiersz)\s+(\d+)", err)
                issues.append(Issue("error", f"błąd składni Bash: {err.splitlines()[-1] if err else 'bash -n'}",
                                    path, int(m.group(1)) if m else 0))
        except (OSError, subprocess.SubprocessError):
            pass
        finally:
            Path(tmp.name).unlink(missing_ok=True)
    if not re.search(r"^\s*set\s+(?:-[a-zA-Z]*e|-o\s+errexit)", src, re.MULTILINE):
        issues.append(Issue("error", "brak `set -euo pipefail` — skrypt będzie kontynuował po błędzie", path, 1))
    for no, ln in enumerate(src.splitlines(), 1):
        if ln.lstrip().startswith("#"):
            continue
        issues += _scan_text(ln, path, no, True)
    return issues


def static_checks(files: Dict[str, str]) -> List[Issue]:
    """Syntax + dangerous-pattern checks for every generated file (no code is run)."""
    issues: List[Issue] = []
    for path, src in files.items():
        if not src.strip():
            issues.append(Issue("error", "pusty plik", path))
            continue
        lang = _lang_of(path) or ("bash" if src.startswith("#!") and "sh" in src.split("\n", 1)[0] else "")
        if lang == "python":
            issues += _check_python(path, src)
        elif lang == "bash":
            issues += _check_shell(path, src)
        else:
            if lang == "yaml":
                try:
                    yaml.safe_load(src)
                except yaml.YAMLError as e:
                    issues.append(Issue("error", f"niepoprawny YAML: {str(e).splitlines()[0]}", path))
            elif lang == "json":
                try:
                    json.loads(src)
                except ValueError as e:
                    issues.append(Issue("error", f"niepoprawny JSON: {e}", path))
            for no, ln in enumerate(src.splitlines(), 1):   # Containerfile RUN lines, Quadlet Exec= …
                if not ln.lstrip().startswith("#"):
                    issues += _scan_text(ln, path, no, False)
        for no, ln in enumerate(src.splitlines(), 1):
            if SECRET_RE.search(ln):
                issues.append(Issue("warning", "wygląda na hasło/token zapisane w kodzie", path, no))
    issues += _check_systemd_units(files)
    return issues


SYSTEMD_UNIT_SUFFIXES = (".service", ".timer", ".socket", ".path", ".mount")


def _check_systemd_units(files: Dict[str, str]) -> List[Issue]:
    """systemd-analyze verify (parses the units, never starts anything) + the real meaning of every OnCalendar=."""
    units = {p: c for p, c in files.items() if p.endswith(SYSTEMD_UNIT_SUFFIXES)}
    tool = shutil.which("systemd-analyze")
    if not units or not tool:
        return []
    issues: List[Issue] = []
    env = {**os.environ, "LC_ALL": "C", "SYSTEMD_LOG_COLOR": "0"}   # --user needs XDG_RUNTIME_DIR from the session
    names: Dict[str, str] = {}
    with tempfile.TemporaryDirectory(prefix="friday_units_") as tmp:
        for path, content in units.items():
            name = Path(path).name
            (Path(tmp) / name).write_text(content, encoding="utf-8")
            names[name] = path
        out = ""
        for scope in (["--user"], []):   # system scope when there is no user manager (sandbox, no session)
            try:
                p = subprocess.run([tool, *scope, "--man=no", "verify", *(str(Path(tmp) / n) for n in names)],
                                   cwd=tmp, env=env, capture_output=True, text=True, timeout=20, stdin=subprocess.DEVNULL)
            except (OSError, subprocess.SubprocessError):
                break
            out = (p.stdout + p.stderr).replace(tmp + "/", "")
            if "Failed to initialize manager" not in out:
                break
    for ln in out.splitlines():
        m = re.match(r"(?:\./)?([^\s:]+?):(?:(\d+):)?\s*(.+)$", ln.strip())
        if not m or m.group(1) not in names:
            continue
        path, line, msg = names[m.group(1)], int(m.group(2) or 0), m.group(3)
        if msg.startswith("Unknown key"):
            issues.append(Issue("error", f"systemd ignoruje nieistniejący klucz: {msg}", path, line))
        elif "is not executable" in msg and "$" in msg:
            issues.append(Issue("error", "systemd nie rozwija zmiennych ($USER, $HOME) w ścieżce ExecStart — użyj %h "
                                         f"(katalog domowy) lub pełnej ścieżki ({msg})", path, line))
        elif "is not executable" in msg:
            issues.append(Issue("warning", f"ExecStart wskazuje plik, którego jeszcze nie ma — zainstaluj go pod tą ścieżką ({msg})",
                                path, line))
        elif "Failed to" in msg or "Invalid" in msg or "bad" in msg.lower():
            issues.append(Issue("error", f"systemd-analyze: {msg}", path, line))
    for path, content in units.items():
        for no, ln in enumerate(content.splitlines(), 1):
            cal = re.match(r"\s*OnCalendar\s*=\s*(.+?)\s*$", ln)
            if not cal:
                continue
            try:
                p = subprocess.run([tool, "calendar", cal.group(1)], env=env, capture_output=True, text=True,
                                   timeout=10, stdin=subprocess.DEVNULL)
            except (OSError, subprocess.SubprocessError):
                continue
            norm = re.search(r"Normalized form:\s*(.+)", p.stdout)
            if p.returncode != 0 or not norm:
                issues.append(Issue("error", f"niepoprawne OnCalendar={cal.group(1)}", path, no))
            else:
                issues.append(Issue("info", f"OnCalendar={cal.group(1)} oznacza dokładnie: {norm.group(1).strip()} "
                                            "(systemd-analyze calendar) — porównaj z wymaganiami", path, no))
    return issues


# ─────────────────────────────────────────────────────────────────────────────
# Pipeline
# ─────────────────────────────────────────────────────────────────────────────

def _cfg(section: Any, key: str, default: Any = None) -> Any:
    value = getattr(section, key, None) if section is not None else None
    return default if value in (None, "") else value


def _model_key(name: str) -> str:
    return name if ":" in name else f"{name}:latest"


class AgentPipeline:
    def __init__(self, config: Any = None, client: Any = None,
                 status_cb: Optional[Callable[[str], None]] = None,
                 cancel_event: Optional[threading.Event] = None):
        if config is None:
            from config import get_config
            config = get_config()
        llm = getattr(config, "llm", None)
        agents = getattr(config, "agents", None)
        self.host: str = str(_cfg(llm, "host", "http://localhost:11434"))
        base_model = str(_cfg(agents, "model", None) or _cfg(llm, "model", "qwen2.5:latest"))
        self.models: Dict[str, str] = {r: str(_cfg(agents, f"{r}_model", base_model)) for r in ROLES}
        self.max_fix_rounds = max(0, int(_cfg(agents, "max_fix_rounds", 3)))
        self.temperature = float(_cfg(agents, "temperature", 0.2))
        self.num_ctx = int(_cfg(agents, "num_ctx", 8192))
        self.num_gpu = int(_cfg(llm, "num_gpu", 99))
        self.timeout = float(_cfg(agents, "timeout", 300))
        configured = Path(str(_cfg(agents, "output_dir", DEFAULT_OUTPUT_DIR))).expanduser()
        if configured == DEFAULT_OUTPUT_DIR:             # not chosen by the user → next to the rest of generated code
            import code_workspace
            configured = code_workspace.code_dir(config) / code_workspace.AGENTS_SUBDIR
        self.output_dir = configured
        self.status_cb = status_cb
        self.cancel_event = cancel_event or threading.Event()
        self._client = client
        self._thinking: Dict[str, bool] = {}

    # ── Ollama plumbing ──────────────────────────────────────────────────────

    @property
    def client(self) -> Any:
        if self._client is None:
            if _ollama is None:
                raise AgentPipelineError("Brak biblioteki Pythona `ollama` — zainstaluj: pip install ollama")
            self._client = _ollama.Client(host=self.host, timeout=self.timeout)
        return self._client

    def _status(self, msg: str):
        if self.status_cb:
            try:
                self.status_cb(msg)
            except Exception:
                pass

    def _check_cancel(self):
        if self.cancel_event.is_set():
            raise _Cancelled()

    def _explain(self, e: Exception, model: str = "") -> AgentPipelineError:
        """Turn a client exception into a message the user can act on."""
        text = str(e)
        status = getattr(e, "status_code", None)
        if status == 404 or "not found" in text.lower() and "model" in text.lower():
            return AgentPipelineError(f"Model `{model}` nie jest pobrany w Ollamie — uruchom: ollama pull {model}")
        if isinstance(e, ConnectionError) or "connect" in text.lower() or "connection" in type(e).__name__.lower():
            return AgentPipelineError(f"Brak połączenia z Ollamą ({self.host}). Uruchom demona: "
                                      "`systemctl start ollama` (albo `ollama serve`) i spróbuj ponownie.")
        if "timeout" in type(e).__name__.lower() or "timed out" in text.lower():
            return AgentPipelineError(f"Ollama nie odpowiedziała w {int(self.timeout)} s (model {model}). "
                                      "Spróbuj mniejszego zadania lub zwiększ agents.timeout.")
        return AgentPipelineError(f"Błąd Ollamy ({type(e).__name__}): {text[:300]}")

    def preflight(self):
        """Fail fast — before any stage starts — when Ollama is down or a role's model is missing."""
        try:
            listing: Any = self.client.list()
        except AgentPipelineError:
            raise
        except Exception as e:
            raise self._explain(e) from e
        installed = {_model_key(str(m["model"])) for m in _as_list(listing["models"])}
        for model in dict.fromkeys(self.models.values()):
            if _model_key(model) not in installed:
                raise AgentPipelineError(f"Model `{model}` nie jest pobrany w Ollamie — uruchom: ollama pull {model}")

    def _supports_thinking(self, model: str) -> bool:
        if model not in self._thinking:
            try:
                caps: Any = self.client.show(model)["capabilities"] or []
                self._thinking[model] = "thinking" in caps
            except Exception:
                self._thinking[model] = False
        return self._thinking[model]

    def _chat(self, role: str, system: str, user: str, fmt: Optional[Dict[str, Any]] = None) -> str:
        """One streamed chat call (so Stop interrupts mid-generation); one retry with lighter options after an OOM."""
        model = self.models[role]
        temperature = 0.0 if role == "validator" else self.temperature   # the reviewer should be deterministic
        options: Dict[str, Any] = {"temperature": temperature, "num_ctx": self.num_ctx, "num_gpu": self.num_gpu}
        kwargs: Dict[str, Any] = {"think": False} if self._supports_thinking(model) else {}
        if fmt is not None:
            kwargs["format"] = fmt
        messages = [{"role": "system", "content": system}, {"role": "user", "content": user}]
        for attempt in (1, 2):
            self._check_cancel()
            parts: List[str] = []
            try:
                for chunk in self.client.chat(model=model, messages=messages, stream=True, options=options, **kwargs):
                    if self.cancel_event.is_set():
                        raise _Cancelled()
                    parts.append(str(chunk["message"]["content"] or ""))
                return "".join(parts)
            except (_Cancelled, AgentPipelineError):
                raise
            except Exception as e:
                if attempt == 1 and any(k in str(e).lower() for k in OOM_MARKERS):
                    self._status(f"⚠️ {ROLE_LABELS[role]}: brak VRAM — ponawiam z mniejszym kontekstem.")
                    options = {"temperature": temperature, "num_ctx": 4096}   # let Ollama split layers GPU/CPU
                    continue
                raise self._explain(e, model) from e
        return ""

    # ── Agents ───────────────────────────────────────────────────────────────

    def plan(self, task: str) -> Plan:
        raw = self._chat("architect", ARCHITECT_PROMPT.format(env=detect_environment()),
                         f"ZADANIE UŻYTKOWNIKA:\n{task}", fmt=PLAN_SCHEMA)
        return parse_plan(raw, task)

    def code(self, task: str, plan: Plan, previous: Optional[Dict[str, str]] = None,
             issues: Optional[List[Issue]] = None) -> Dict[str, str]:
        parts = [f"ZADANIE UŻYTKOWNIKA:\n{task}", f"PLAN PLANISTY:\n{plan.render()}"]
        if previous:
            parts.append("TWOJA POPRZEDNIA WERSJA:\n" + _files_block(previous, numbered=False))
            parts.append("AUDYTOR ZNALAZŁ PROBLEMY (popraw wszystkie):\n" + "\n".join(f"- {i.render()}" for i in issues or []))
            parts.append("Zwróć PONOWNIE wszystkie pliki w całości, w wymaganym formacie.")
        raw = self._chat("coder", CODER_PROMPT.format(env=detect_environment()), "\n\n".join(parts))
        return parse_coder_files(raw, [f["path"] for f in plan.files])

    def review(self, task: str, plan: Plan, files: Dict[str, str], static: List[Issue]) -> Tuple[List[Issue], str]:
        static_txt = "\n".join(f"- {i.render()}" for i in static) or "- brak uwag"
        user = (f"ZADANIE UŻYTKOWNIKA:\n{task}\n\nPLAN:\n{plan.render()}\n\n"
                f"KOD (z numerami linii):\n{_files_block(files, numbered=True)}\n\n"
                f"ANALIZA STATYCZNA (już zgłoszone; pozycje [info] to sprawdzone fakty — użyj ich przy ocenie wymagań):\n{static_txt}")
        return parse_review(self._chat("validator", VALIDATOR_PROMPT.format(env=detect_environment()), user,
                                       fmt=REVIEW_SCHEMA))

    def validate(self, task: str, plan: Plan, files: Dict[str, str]) -> Tuple[List[Issue], str]:
        static = static_checks(files)
        llm_issues, summary = self.review(task, plan, files, static)
        return static + llm_issues, summary

    # ── Workflow ─────────────────────────────────────────────────────────────

    def run(self, task: str) -> PipelineResult:
        task = (task or "").strip()
        res = PipelineResult(ok=False, task=task)
        if not task:
            res.error = "Podaj zadanie, np. /agent napisz skrypt kopii zapasowej ~/Dokumenty z rotacją 7 dni"
            return res
        try:
            self.preflight()
            self._status(f"🧭 PLANISTA ({self.models['architect']}): rozbijam zadanie na kroki…")
            plan = res.plan = self.plan(task)
            self._status("📋 Plan:\n" + "\n".join(f"{i}. {s}" for i, s in enumerate(plan.steps, 1)))

            files: Dict[str, str] = {}
            issues: List[Issue] = []
            for rnd in range(1, self.max_fix_rounds + 2):
                res.rounds = rnd
                self._status(f"💻 PROGRAMISTA ({self.models['coder']}): "
                             + ("piszę kod…" if rnd == 1 else f"poprawka {rnd - 1}/{self.max_fix_rounds}…"))
                new_files = self.code(task, plan, files or None, issues if files else None)
                if new_files:
                    files.update(new_files)   # a correction may resend only the files it changed
                if not files:
                    issues = [Issue("error", "PROGRAMISTA nie zwrócił żadnego pliku w formacie '### PLIK: …' + blok kodu.")]
                    self._status("⚠️ AUDYTOR: brak plików w odpowiedzi — odsyłam do PROGRAMISTY.")
                    continue
                res.files = dict(files)
                self._status(f"🔍 AUDYTOR ({self.models['validator']}): sprawdzam {len(files)} plik(i)…")
                issues, res.summary = self.validate(task, plan, files)
                res.issues = issues
                blocking = [i for i in issues if i.blocking]
                if not blocking:
                    res.approved = True
                    self._status("✅ AUDYTOR: kod zatwierdzony.")
                    break
                if rnd <= self.max_fix_rounds:
                    self._status(f"🔁 AUDYTOR: {len(blocking)} problem(ów) blokujących → wracam do PROGRAMISTY:\n"
                                 + "\n".join(f"- {i.render()}" for i in blocking[:6]))
            if not files:
                res.issues = issues
                res.error = "PROGRAMISTA nie wygenerował kodu w wymaganym formacie."
            else:
                res.ok = True
                res.run_dir = self.save(res)
        except _Cancelled:
            res.cancelled = True
            res.error = "Przerwano na żądanie użytkownika."
        except AgentPipelineError as e:
            res.error = str(e)
        return res

    def save(self, res: PipelineResult) -> str:
        """Write the files and RAPORT.md to a fresh run directory; returns its path ('' when it can't be written)."""
        slug = re.sub(r"[^\w]+", "_", res.task.lower())[:40].strip("_") or "zadanie"
        run_dir = self.output_dir / f"{_dt.datetime.now():%Y%m%d_%H%M%S}_{slug}"
        try:
            for rel, content in res.files.items():
                target = run_dir / rel
                if run_dir.resolve() not in target.resolve().parents:
                    continue   # never write outside the run directory
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(content, encoding="utf-8")
                if content.startswith("#!"):
                    target.chmod(0o755)
            run_dir.mkdir(parents=True, exist_ok=True)
            res.run_dir = str(run_dir)
            (run_dir / "RAPORT.md").write_text(res.to_markdown(include_code=False) + "\n", encoding="utf-8")
            return str(run_dir)
        except OSError as e:
            res.error = f"Nie udało się zapisać plików: {e}"
            return ""


def _files_block(files: Dict[str, str], numbered: bool, max_lines: int = 400) -> str:
    out: List[str] = []
    for path, content in files.items():
        lines = content.splitlines()[:max_lines]
        body = "\n".join(f"{n:4}| {ln}" for n, ln in enumerate(lines, 1)) if numbered else "\n".join(lines)
        out.append(f"### PLIK: {path}\n```{_lang_of(path)}\n{body}\n```")
    return "\n\n".join(out)
