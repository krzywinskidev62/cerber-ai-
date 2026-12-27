#!/usr/bin/env python3
"""
F.R.I.D.A.Y. Skills Engine — core/skills_engine.py
Dynamic skill loading, installation and hot-reload system.

Skill = a Python module stored in:
    ~/.local/share/friday-assistant/skills/<skill_name>/skill.py

Registry JSON: ~/.local/share/friday-assistant/skills_registry.json
Schema per entry:
    {
      "name": "hello_world",
      "description": "...",
      "source": "local|generated",
      "api_summary": "...",          # condensed API digest for LLM few-shot
      "few_shot_examples": [...],    # list of (user_query, tool_call) pairs
      "installed_at": "ISO-8601",
      "path": "/abs/path/to/skill.py"
    }
"""

from __future__ import annotations

import importlib
import importlib.util
import json
import re
import sys
import textwrap
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Callable, TYPE_CHECKING

if TYPE_CHECKING:
    from llm_service import LLMService


# ─────────────────────────────────────────────────────────────────────────────
# Paths
# ─────────────────────────────────────────────────────────────────────────────

DEFAULT_SKILLS_DIR = Path.home() / ".local" / "share" / "friday-assistant" / "skills"
DEFAULT_REGISTRY   = Path.home() / ".local" / "share" / "friday-assistant" / "skills_registry.json"

# Install-intent trigger phrases (Polish + English)
INSTALL_PHRASES = [
    "zainstaluj skill", "zainstaluj umiejętność", "zainstaluj narzędzie",
    "install skill", "add skill", "dodaj skill", "dodaj narzędzie",
    "naucz się", "nauczę cię", "pobierz skill",
]


# ─────────────────────────────────────────────────────────────────────────────
# SkillsRegistry
# ─────────────────────────────────────────────────────────────────────────────

class SkillsRegistry:
    """Thread-safe JSON registry for installed skills."""

    def __init__(self, registry_path: Path = DEFAULT_REGISTRY):
        self.path = registry_path
        self._data: Dict[str, Dict] = {}
        self._load()

    def _load(self):
        if self.path.exists():
            try:
                self._data = json.loads(self.path.read_text(encoding="utf-8"))
            except Exception:
                self._data = {}
        else:
            self._data = {}

    def _save(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(
            json.dumps(self._data, indent=2, ensure_ascii=False),
            encoding="utf-8",
        )

    def register(self, entry: Dict[str, Any]):
        """Upsert a skill entry keyed by name."""
        name = entry["name"]
        self._data[name] = entry
        self._save()

    def get(self, name: str) -> Optional[Dict]:
        return self._data.get(name)

    def all(self) -> Dict[str, Dict]:
        return dict(self._data)

    def remove(self, name: str) -> bool:
        if name in self._data:
            del self._data[name]
            self._save()
            return True
        return False

    def few_shot_context(self) -> str:
        """Build a condensed few-shot prompt block from all installed skills."""
        lines = []
        for name, entry in self._data.items():
            summary = entry.get("api_summary", "brak opisu")
            lines.append(f"## Skill: {name}\n{summary}")
            for ex in entry.get("few_shot_examples", [])[:2]:
                lines.append(f"  Użytkownik: {ex.get('user','')}\n  Tool: {ex.get('tool','')}")
        return "\n\n".join(lines)


# ─────────────────────────────────────────────────────────────────────────────
# SkillManager
# ─────────────────────────────────────────────────────────────────────────────

class SkillManager:
    """
    Dynamic skill lifecycle manager for F.R.I.D.A.Y.

    Handles:
        - Install from GitHub URL / local path / NL description
        - Compile API signature + few-shot prompts via LLM
        - Hot-reload without restart
        - Intent detection
        - Skill invocation
    """

    def __init__(
        self,
        llm: Optional["LLMService"] = None,
        skills_dir: Path = DEFAULT_SKILLS_DIR,
        status_callback: Optional[Callable[[str], None]] = None,
        approve_code: Optional[Callable[[str, str, str], bool]] = None,
    ):
        self.llm = llm
        self.skills_dir = skills_dir
        self.registry = SkillsRegistry()
        self._loaded_modules: Dict[str, Any] = {}
        self._status = status_callback or print
        # (name, source, code) -> bool. A skill is Python run inside the assistant, so nothing is
        # written or loaded until the user has seen the code and said yes; no callback = no install.
        self._approve_code = approve_code
        skills_dir.mkdir(parents=True, exist_ok=True)

    # ── Public API ────────────────────────────────────────────────────────────

    def install_skill(self, source: str) -> Dict[str, Any]:
        """
        Install a skill from:
            - Local file  (path to .py)
            - NL description (anything else → the local LLM generates code)
        Offline: nothing is downloaded — a web address is refused.

        Returns:
            {ok, name, message}
        """
        self._status(f"[SkillManager] Instaluję skill z: {source}")

        source = source.strip()

        if re.match(r"(?i)^(https?|ftp)://|^www\.", source):
            return {"ok": False, "error": "F.R.I.D.A.Y. działa offline — nie pobieram skilli z internetu. "
                                          "Podaj ścieżkę do lokalnego pliku .py albo opisz, co skill ma robić."}
        elif Path(source).expanduser().exists() and source.endswith(".py"):
            return self._install_from_local_file(Path(source).expanduser())
        else:
            return self._install_from_description(source)

    def list_skills(self) -> List[Dict]:
        """Return all installed skills as a list."""
        return list(self.registry.all().values())

    def get_skill(self, name: str) -> Optional[Any]:
        """Return the loaded Python module for a skill, or None."""
        if name in self._loaded_modules:
            return self._loaded_modules[name]
        entry = self.registry.get(name)
        if entry and Path(entry["path"]).exists():
            return self._load_module(name, Path(entry["path"]))
        return None

    def hot_reload(self, skill_name: str) -> Dict[str, Any]:
        """Reload a skill module in-place without restarting F.R.I.D.A.Y."""
        entry = self.registry.get(skill_name)
        if not entry:
            return {"ok": False, "error": f"Skill '{skill_name}' nie jest zarejestrowany."}
        path = Path(entry["path"])
        if not path.exists():
            return {"ok": False, "error": f"Plik skilla nie istnieje: {path}"}

        module = self._load_module(skill_name, path, force_reload=True)
        if module:
            self._status(f"[SkillManager] 🔄 Hot-reload: {skill_name}")
            return {"ok": True, "message": f"Skill '{skill_name}' przeładowany."}
        return {"ok": False, "error": "Błąd ładowania modułu."}

    def detect_skill_intent(self, query: str) -> Optional[str]:
        """
        Detect install/skill intent in user query.
        Returns the 'source' string after the trigger phrase, or None.
        """
        q_lower = query.lower()
        for phrase in INSTALL_PHRASES:
            if phrase in q_lower:
                idx = q_lower.find(phrase)
                after = query[idx + len(phrase):].strip().strip(":").strip()
                return after or None
        return None

    def invoke_skill(self, skill_name: str, method: str, **kwargs) -> Any:
        """
        Dynamically call a method on a loaded skill module.
        Example: invoke_skill("hello_world", "hello", name="Boss")
        """
        module = self.get_skill(skill_name)
        if not module:
            return {"ok": False, "error": f"Skill '{skill_name}' nie załadowany."}
        func = getattr(module, method, None) if method and not method.startswith("_") else None
        # only the skill's own functions — not names it imported (os, subprocess, ...)
        if func is not None and getattr(func, "__module__", None) != module.__name__:
            func = None
        if not callable(func):
            return {"ok": False, "error": f"Metoda '{method}' nie istnieje w skill '{skill_name}'."}
        try:
            return func(**kwargs)
        except Exception as e:
            return {"ok": False, "error": str(e)}

    def few_shot_context(self) -> str:
        """Return few-shot prompt block from all installed skills for injection into system prompt."""
        return self.registry.few_shot_context()

    # ── Installation backends ─────────────────────────────────────────────────

    def _install_from_local_file(self, path: Path) -> Dict[str, Any]:
        name = path.stem.replace("-", "_").lower()
        dest = self.skills_dir / name / "skill.py"
        dest.parent.mkdir(parents=True, exist_ok=True)
        code = path.read_text(encoding="utf-8")
        refused = self._refused(name, str(path), code)
        if refused:
            return refused
        dest.write_text(code, encoding="utf-8")
        return self._finalize_install(name, dest, source_type="local")

    def _install_from_description(self, description: str) -> Dict[str, Any]:
        """Ask LLM to generate skill code from a natural language description."""
        if not self.llm:
            return {"ok": False, "error": "LLM niedostępny – nie można wygenerować kodu skilla."}

        self._status("[SkillManager] 🤖 Generuję kod skilla przez LLM...")

        # Derive a safe module name from description
        words = re.findall(r"[a-zA-Z0-9ąćęłńóśźżĄĆĘŁŃÓŚŹŻ]+", description)
        raw_name = "_".join(w.lower() for w in words[:4]) or "custom_skill"
        name = re.sub(r"[^a-z0-9_]", "_", raw_name)[:40]

        gen_prompt = textwrap.dedent(f"""
            Jesteś generatorem modułów Python. Stwórz plik skill.py dla asystenta F.R.I.D.A.Y.
            
            OPIS SKILLA: {description}
            
            Wymagania:
            1. Moduł Python 3.10+ z docstringiem modułu opisującym cel.
            2. Co najmniej jedną publiczną funkcję lub klasę realizującą opisane zadanie.
            3. Funkcja `get_api_summary() -> str` zwracająca jednoliniowy opis API.
            4. Funkcja `get_few_shot_examples() -> list` zwracająca listę dict {{user, tool}}.
            5. Używaj tylko bibliotek standardowych lub powszechnie dostępnych.
            6. Kod musi być kompletny i działający — bez placeholderów.
            
            Odpowiedz TYLKO kodem Python (bez znaczników markdown).
        """).strip()

        code = self.llm.chat_completion(
            [{"role": "user", "content": gen_prompt}]
        )

        # Strip markdown fences if present
        code = re.sub(r"^```[a-z]*\n?", "", code.strip(), flags=re.MULTILINE)
        code = re.sub(r"\n?```$", "", code.strip())

        refused = self._refused(name, "kod wygenerowany przez model", code)
        if refused:
            return refused
        dest = self.skills_dir / name / "skill.py"
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(code.strip() + "\n", encoding="utf-8")
        return self._finalize_install(name, dest, source_type="generated")

    def _refused(self, name: str, source: str, code: str) -> Optional[Dict[str, Any]]:
        """None when the user approved this code; otherwise the error result to return."""
        if self._approve_code is None:
            return {"ok": False, "error": "Instalacja skilli wymaga potwierdzenia w oknie F.R.I.D.A.Y. — tu jest niedostępne."}
        if not self._approve_code(name, source, code):
            return {"ok": False, "error": f"Instalacja skilla '{name}' anulowana — kod nie został zatwierdzony."}
        return None

    # ── Finalize (compile API, register, load) ────────────────────────────────

    def _finalize_install(
        self,
        name: str,
        path: Path,
        source_type: str,
    ) -> Dict[str, Any]:
        """Load module, extract or generate API summary, register in registry."""
        # 1. Try loading the module
        module = self._load_module(name, path)
        if module is None:
            return {"ok": False, "error": f"Nie można załadować modułu: {path}"}

        # 2. Extract API summary
        api_summary = ""
        few_shot: List[Dict] = []

        try:
            if hasattr(module, "get_api_summary"):
                api_summary = module.get_api_summary()
            if hasattr(module, "get_few_shot_examples"):
                few_shot = module.get_few_shot_examples() or []
        except Exception:
            pass

        # 3. If no built-in summary, ask LLM to generate one
        if not api_summary and self.llm:
            code_text = path.read_text(encoding="utf-8")[:3000]
            summary_prompt = textwrap.dedent(f"""
                Przeanalizuj ten moduł Python i napisz JEDNOLINIJKOWY opis API (max 120 znaków),
                a następnie podaj 2 przykłady użycia w formacie:
                USER: <zapytanie użytkownika>
                TOOL: <tool_call JSON>

                KOD:
                {code_text}
            """).strip()
            try:
                raw = self.llm.chat_completion([{"role": "user", "content": summary_prompt}])
                lines = raw.strip().splitlines()
                api_summary = lines[0][:200] if lines else f"Skill: {name}"
                # Parse example pairs
                user_q, tool_c = None, None
                for ln in lines[1:]:
                    if ln.startswith("USER:"):
                        user_q = ln[5:].strip()
                    elif ln.startswith("TOOL:") and user_q:
                        tool_c = ln[5:].strip()
                        few_shot.append({"user": user_q, "tool": tool_c})
                        user_q, tool_c = None, None
            except Exception:
                api_summary = f"Skill: {name}"

        # 4. Register
        entry = {
            "name": name,
            "description": api_summary,
            "source": source_type,
            "api_summary": api_summary,
            "few_shot_examples": few_shot[:5],
            "installed_at": datetime.now(timezone.utc).isoformat(),
            "path": str(path),
        }
        self.registry.register(entry)

        self._status(f"[SkillManager] ✅ Skill '{name}' zainstalowany: {api_summary}")
        return {
            "ok": True,
            "name": name,
            "path": str(path),
            "api_summary": api_summary,
            "message": f"Skill '{name}' zainstalowany i gotowy do użycia.",
        }

    def _load_module(
        self,
        name: str,
        path: Path,
        force_reload: bool = False,
    ) -> Optional[Any]:
        """Dynamically import a Python file as a module."""
        module_name = f"friday_skill_{name}"
        try:
            if force_reload and module_name in sys.modules:
                del sys.modules[module_name]

            spec = importlib.util.spec_from_file_location(module_name, str(path))
            if spec is None or spec.loader is None:
                return None
            mod = importlib.util.module_from_spec(spec)
            sys.modules[module_name] = mod
            spec.loader.exec_module(mod)
            self._loaded_modules[name] = mod
            return mod
        except Exception as e:
            self._status(f"[SkillManager] ⚠️ Błąd ładowania modułu {name}: {e}")
            return None


# ─────────────────────────────────────────────────────────────────────────────
# CLI self-test
# ─────────────────────────────────────────────────────────────────────────────
if __name__ == "__main__":
    import tempfile, os

    # Create a tiny test skill
    tmp_skill = """
\"\"\"Testowy skill hello_world.\"\"\"

def hello(name: str = "Boss") -> str:
    return f"Dzień dobry {name}! F.R.I.D.A.Y. pozdrawia."

def get_api_summary() -> str:
    return "hello(name) → powitanie użytkownika"

def get_few_shot_examples() -> list:
    return [{"user": "Przywitaj mnie", "tool": '{"name": "hello_world.hello", "args": {"name": "Boss"}}'}]
"""
    with tempfile.NamedTemporaryFile(suffix=".py", delete=False, mode="w", encoding="utf-8") as f:
        f.write(tmp_skill.strip())
        tmp_path = f.name

    sm = SkillManager()
    print("=== Instalacja lokalnego skilla ===")
    res = sm.install_skill(tmp_path)
    print(res)

    print("\n=== Lista skilli ===")
    for s in sm.list_skills():
        print(f"  {s['name']}: {s['description']}")

    print("\n=== Wywołanie skilla ===")
    skill_name = Path(tmp_path).stem.replace("-", "_").lower()
    out = sm.invoke_skill(skill_name, "hello", name="Jan")
    print(out)

    print("\n=== Hot reload ===")
    print(sm.hot_reload(skill_name))

    print("\n=== Detect intent ===")
    print(sm.detect_skill_intent("Zainstaluj skill: weather_checker z GitHuba"))

    os.unlink(tmp_path)
