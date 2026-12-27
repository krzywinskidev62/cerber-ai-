#!/usr/bin/env python3
"""
Antigravity Gemma 4 Agent v2.0 - Autonomous Coding & Systems Agent
Inspired by Google Antigravity & Claude Code for openSUSE Tumbleweed.

Architecture:
- ReAct Plan-Execute decision loop with dynamic task tracking & plan generation
- Self-Correction Engine with stderr analysis, pattern matching, and auto-repair (up to 5 retries)
- Precision Git-style unified diff editing (edit_file, read_file, create_file)
- Workspace search & code navigation (grep_search / ripgrep, find_files, list_dir)
- Async terminal command execution with subprocess stream capture
- Hybrid Web Search Grounding (Google + DDG + Deep Scraper via trafilatura)
- Skills/Plugin system with install/remove/create (inspired by Antigravity/Claude Code)
- Session memory persistence (save/load conversations)
- Workspace awareness with auto-detection of project root
- Interactive Control Pause Menu [Resume | Safe-Step Toggle | Manual Takeover | Exit]
"""

import sys
import os
from pathlib import Path

# Auto-activate project virtualenv if executed with system Python
if sys.prefix == sys.base_prefix:
    _venv_py = Path(__file__).parent / "friday_env" / "bin" / "python3"
    if not _venv_py.exists():
        _venv_py = Path(__file__).parent / "venv" / "bin" / "python3"
    if _venv_py.exists():
        os.execv(str(_venv_py), [str(_venv_py)] + sys.argv)

import re
import time
import json
import shutil
import asyncio
import difflib
import fnmatch
import hashlib
import subprocess
import warnings
import glob as glob_mod
from pathlib import Path
from typing import List, Dict, AsyncGenerator, Tuple, Optional, Any
from datetime import datetime
from concurrent.futures import ThreadPoolExecutor

# Suppress runtime warnings
warnings.filterwarnings("ignore")

import httpx

import importlib

DDGS = None
try:
    _ddg_mod = importlib.import_module("duckduckgo_search")
    DDGS = getattr(_ddg_mod, "DDGS", None)
except ImportError:
    try:
        _ddg_mod = importlib.import_module("ddgs")
        DDGS = getattr(_ddg_mod, "DDGS", None)
    except ImportError:
        DDGS = None

try:
    trafilatura = importlib.import_module("trafilatura")
    HAS_TRAFILATURA = True
except ImportError:
    trafilatura = None
    HAS_TRAFILATURA = False

try:
    _bs4_mod = importlib.import_module("bs4")
    BeautifulSoup = getattr(_bs4_mod, "BeautifulSoup")
    HAS_BS4 = True
except ImportError:
    BeautifulSoup = None
    HAS_BS4 = False

from rich import box
from rich.console import Console
from rich.panel import Panel
from rich.markdown import Markdown
from rich.live import Live
from rich.text import Text
from rich.table import Table
from rich.spinner import Spinner
from rich.theme import Theme
from rich.align import Align
from rich.syntax import Syntax
from rich.columns import Columns
from rich.progress import Progress, SpinnerColumn, TextColumn, BarColumn

from prompt_toolkit import PromptSession
from prompt_toolkit.history import FileHistory
from prompt_toolkit.auto_suggest import AutoSuggestFromHistory
from prompt_toolkit.completion import WordCompleter
from prompt_toolkit.key_binding import KeyBindings
from prompt_toolkit.styles import Style as PTStyle
from prompt_toolkit.formatted_text import HTML

# ==============================================================================
# CONFIGURATION & CONSTANTS
# ==============================================================================
MODEL = "gemma4:12b"
OLLAMA_HOST = "http://localhost:11434"
NUM_CTX = 32768         # 32k extended context window
NUM_PREDICT = -1        # Unlimited output tokens
MAX_RETRIES = 5         # Self-correction attempt limit (increased from 3)
HISTORY_FILE = os.path.expanduser("~/.antigravity_gemma_history")
SKILLS_DIR = os.path.expanduser("~/.antigravity_skills")
SESSIONS_DIR = os.path.expanduser("~/.antigravity_sessions")
REGISTRY_FILE = os.path.join(SKILLS_DIR, "registry.json")

# Ensure directories exist
os.makedirs(SKILLS_DIR, exist_ok=True)
os.makedirs(SESSIONS_DIR, exist_ok=True)

# Tokyo Night inspired color palette
COLORS = {
    "blue": "#7aa2f7",
    "cyan": "#7dcfff",
    "purple": "#bb9af7",
    "green": "#9ece6a",
    "red": "#f7768e",
    "yellow": "#e0af68",
    "orange": "#ff9e64",
    "gray": "#565f89",
    "fg": "#c0caf5",
    "bg": "#1a1b26",
    "bg_dark": "#16161e",
    "bg_highlight": "#414868",
}

CUSTOM_THEME = Theme({
    "info": f"bold {COLORS['cyan']}",
    "warning": f"bold {COLORS['yellow']}",
    "error": f"bold {COLORS['red']}",
    "success": f"bold {COLORS['green']}",
    "accent": f"bold {COLORS['purple']}",
    "dim": f"dim {COLORS['gray']}",
    "primary": f"bold {COLORS['blue']}",
    "orange": f"bold {COLORS['orange']}",
})

console = Console(theme=CUSTOM_THEME)

# ==============================================================================
# SKILLS / PLUGIN SYSTEM
# ==============================================================================
class SkillManager:
    """Manages installable skills/plugins for the Antigravity Agent."""

    def __init__(self, skills_dir: str = SKILLS_DIR):
        self.skills_dir = skills_dir
        self.registry_file = os.path.join(skills_dir, "registry.json")
        self.registry = self._load_registry()

    def _load_registry(self) -> Dict:
        if os.path.exists(self.registry_file):
            try:
                with open(self.registry_file, 'r') as f:
                    return json.load(f)
            except (json.JSONDecodeError, IOError):
                pass
        return {"version": "1.0", "skills": {}}

    def _save_registry(self):
        with open(self.registry_file, 'w') as f:
            json.dump(self.registry, f, indent=2, ensure_ascii=False)

    def list_skills(self, filter_source: str = "", filter_query: str = "", page: int = 1, per_page: int = 30) -> Panel:
        """Render a Rich table of installed skills with pagination and filtering."""
        all_skills = list(self.registry.get("skills", {}).items())

        # Apply filters
        if filter_source:
            all_skills = [(n, i) for n, i in all_skills if filter_source.lower() in i.get("source", "").lower()]
        if filter_query:
            all_skills = [(n, i) for n, i in all_skills if filter_query.lower() in n.lower()]

        total = len(all_skills)
        total_pages = max(1, (total + per_page - 1) // per_page)
        page = min(page, total_pages)
        start = (page - 1) * per_page
        page_skills = all_skills[start:start + per_page]

        # Count stats
        all_entries = self.registry.get("skills", {})
        sources = {}
        active_count = 0
        for info in all_entries.values():
            src = info.get("source", "unknown")
            sources[src] = sources.get(src, 0) + 1
            if info.get("enabled", True):
                active_count += 1

        # Summary header
        summary = Text()
        summary.append(f"📊 Łącznie: {total}", style=f"bold {COLORS['cyan']}")
        summary.append(f"  │  ✅ Aktywnych: {active_count}", style=f"bold {COLORS['green']}")
        for src, cnt in sorted(sources.items()):
            label = src.split('/')[-1] if '/' in src else src
            summary.append(f"  │  📦 {label}: {cnt}", style=f"dim {COLORS['fg']}")

        table = Table(
            show_header=True,
            header_style=f"bold {COLORS['cyan']}",
            border_style=COLORS['gray'],
            box=box.ROUNDED,
            expand=True,
        )
        table.add_column("Skill", style=f"bold {COLORS['purple']}", width=32)
        table.add_column("Wersja", style="white", width=8)
        table.add_column("Status", width=10)
        table.add_column("Źródło", width=20)
        table.add_column("Opis", style=f"dim {COLORS['fg']}", ratio=1)

        for name, info in page_skills:
            enabled = info.get("enabled", True)
            status = f"[bold {COLORS['green']}]● On[/]" if enabled else f"[bold {COLORS['red']}]○ Off[/]"
            source = info.get("source", "?")
            source_label = source.split('/')[-1] if '/' in source else source
            desc = self._get_skill_description(name)
            table.add_row(name, info.get("version", "?"), status, source_label, desc)

        if not page_skills:
            table.add_row("[dim]Brak wyników[/dim]", "", "", "", "")

        # Footer with pagination
        footer = Text()
        footer.append(f"\nStrona {page}/{total_pages}", style=f"bold {COLORS['cyan']}")
        if filter_source or filter_query:
            footer.append(f"  │  Filtr: ", style=f"dim {COLORS['gray']}")
            if filter_source:
                footer.append(f"source={filter_source} ", style=f"{COLORS['purple']}")
            if filter_query:
                footer.append(f"query={filter_query} ", style=f"{COLORS['purple']}")
        footer.append(f"  │  /skills [query] [page] [source:X]", style=f"dim {COLORS['gray']}")

        from rich.console import Group
        content = Group(summary, table, footer)
        return Panel(
            content,
            title=f"[bold {COLORS['blue']}]🧩 Zainstalowane Skille ({total})[/bold {COLORS['blue']}]",
            border_style=COLORS['blue'],
            box=box.ROUNDED,
            padding=(0, 1),
        )

    def _get_skill_description(self, name: str) -> str:
        skill_md = os.path.join(self.skills_dir, name, "SKILL.md")
        if os.path.exists(skill_md):
            try:
                with open(skill_md, 'r') as f:
                    content = f.read()
                # Parse YAML frontmatter description
                match = re.search(r'description:\s*["\']?(.+?)["\']?\s*$', content, re.MULTILINE)
                if match:
                    return match.group(1)[:60]
            except IOError:
                pass
        return "—"

    def get_skill_info(self, name: str) -> Optional[Panel]:
        """Show detailed info about a specific skill."""
        skill_md = os.path.join(self.skills_dir, name, "SKILL.md")
        if not os.path.exists(skill_md):
            return None

        with open(skill_md, 'r') as f:
            content = f.read()

        return Panel(
            Markdown(content),
            title=f"[bold {COLORS['blue']}]🔍 Skill: {name}[/bold {COLORS['blue']}]",
            border_style=COLORS['blue'],
            box=box.ROUNDED,
            padding=(1, 2),
        )

    def install_skill(self, source: str) -> str:
        """Install a skill from a local path or git URL."""
        if source.startswith(("http://", "https://", "git@")):
            return self._install_from_git(source)
        elif os.path.isdir(source):
            return self._install_from_local(source)
        else:
            return f"[error]Błąd: '{source}' nie jest poprawną ścieżką ani URL-em Git.[/error]"

    def _install_from_git(self, url: str) -> str:
        """Clone a skill from a Git repository."""
        # Extract repo name for skill name
        repo_name = url.rstrip('/').split('/')[-1].replace('.git', '')
        target = os.path.join(self.skills_dir, repo_name)

        if os.path.exists(target):
            return f"[warning]Skill '{repo_name}' jest już zainstalowany. Użyj /skill remove {repo_name} najpierw.[/warning]"

        try:
            result = subprocess.run(
                ["git", "clone", "--depth=1", url, target],
                capture_output=True, text=True, timeout=60
            )
            if result.returncode != 0:
                return f"[error]Błąd klonowania: {result.stderr}[/error]"

            # Verify SKILL.md exists
            skill_md = os.path.join(target, "SKILL.md")
            if not os.path.exists(skill_md):
                shutil.rmtree(target)
                return f"[error]Repozytorium nie zawiera pliku SKILL.md – to nie jest poprawny skill.[/error]"

            self.registry["skills"][repo_name] = {
                "version": "git",
                "builtin": False,
                "enabled": True,
                "source": url,
                "installed_at": datetime.now().isoformat()
            }
            self._save_registry()

            # Install pip dependencies if specified
            self._install_dependencies(repo_name)

            return f"[success]✓ Skill '{repo_name}' zainstalowany pomyślnie z {url}[/success]"
        except Exception as e:
            return f"[error]Błąd instalacji: {str(e)}[/error]"

    def _install_from_local(self, path: str) -> str:
        """Install a skill from a local directory."""
        skill_md = os.path.join(path, "SKILL.md")
        if not os.path.exists(skill_md):
            return f"[error]Katalog '{path}' nie zawiera pliku SKILL.md.[/error]"

        name = os.path.basename(os.path.abspath(path))
        target = os.path.join(self.skills_dir, name)

        if os.path.exists(target) and os.path.abspath(target) != os.path.abspath(path):
            return f"[warning]Skill '{name}' jest już zainstalowany.[/warning]"

        if os.path.abspath(target) != os.path.abspath(path):
            shutil.copytree(path, target)

        self.registry["skills"][name] = {
            "version": "local",
            "builtin": False,
            "enabled": True,
            "source": os.path.abspath(path),
            "installed_at": datetime.now().isoformat()
        }
        self._save_registry()
        self._install_dependencies(name)
        return f"[success]✓ Skill '{name}' zainstalowany z lokalnej ścieżki.[/success]"

    def remove_skill(self, name: str) -> str:
        """Remove an installed skill."""
        info = self.registry.get("skills", {}).get(name)
        if not info:
            return f"[error]Skill '{name}' nie jest zainstalowany.[/error]"
        if info.get("builtin"):
            return f"[warning]Nie można usunąć wbudowanego skilla '{name}'. Użyj /skill toggle {name} aby go wyłączyć.[/warning]"

        target = os.path.join(self.skills_dir, name)
        if os.path.exists(target):
            shutil.rmtree(target)

        del self.registry["skills"][name]
        self._save_registry()
        return f"[success]✓ Skill '{name}' usunięty pomyślnie.[/success]"

    def toggle_skill(self, name: str) -> str:
        """Enable/disable a skill."""
        info = self.registry.get("skills", {}).get(name)
        if not info:
            return f"[error]Skill '{name}' nie jest zainstalowany.[/error]"

        info["enabled"] = not info.get("enabled", True)
        self._save_registry()
        state = "włączony" if info["enabled"] else "wyłączony"
        return f"[info]Skill '{name}' został {state}.[/info]"

    def create_skill(self, name: str) -> str:
        """Scaffold a new empty skill."""
        target = os.path.join(self.skills_dir, name)
        if os.path.exists(target):
            return f"[warning]Skill '{name}' już istnieje.[/warning]"

        os.makedirs(target, exist_ok=True)
        skill_md = os.path.join(target, "SKILL.md")
        with open(skill_md, 'w') as f:
            f.write(f"""---
name: {name}
description: "Custom skill - edit this description"
version: "0.1.0"
author: "User"
tools: []
dependencies:
  pip: []
  system: []
---
# {name.replace('_', ' ').title()} Skill

Describe what this skill does here.

## Tools

Define your tool specifications here.

## Usage

When should the agent activate this skill?
""")

        self.registry["skills"][name] = {
            "version": "0.1.0",
            "builtin": False,
            "enabled": True,
            "installed_at": datetime.now().isoformat()
        }
        self._save_registry()
        return f"[success]✓ Skill '{name}' utworzony w {target}/SKILL.md – edytuj plik aby go skonfigurować.[/success]"

    def _install_dependencies(self, name: str):
        """Auto-install pip dependencies from SKILL.md frontmatter."""
        skill_md = os.path.join(self.skills_dir, name, "SKILL.md")
        if not os.path.exists(skill_md):
            return

        with open(skill_md, 'r') as f:
            content = f.read()

        # Simple YAML pip dependency extraction
        pip_deps = re.findall(r'pip:\s*\n((?:\s+-\s+.+\n?)+)', content)
        if pip_deps:
            packages = re.findall(r'-\s+(\S+)', pip_deps[0])
            if packages:
                console.print(f"[dim]📦 Instalacja zależności pip dla '{name}': {', '.join(packages)}[/dim]")
                subprocess.run(
                    [sys.executable, "-m", "pip", "install", "-q"] + packages,
                    capture_output=True
                )

    def get_active_skills_context(self, max_skills: int = 15) -> str:
        """Get combined context from active skills for the system prompt.
        
        Limits injection to builtin + max_skills custom skills to avoid
        exceeding the model's context window (32k tokens).
        """
        context_parts = []
        custom_count = 0

        for name, info in self.registry.get("skills", {}).items():
            if not info.get("enabled", True):
                continue

            is_builtin = info.get("builtin", False)

            # Always include builtins, limit custom skills
            if not is_builtin:
                custom_count += 1
                if custom_count > max_skills:
                    continue

            skill_md = os.path.join(self.skills_dir, name, "SKILL.md")
            if os.path.exists(skill_md):
                try:
                    with open(skill_md, 'r') as f:
                        content = f.read(4000)  # Limit read size
                    # Extract tools section (compact)
                    tools_match = re.search(r'## Tools\s*\n(.+?)(?=\n## |\Z)', content, re.DOTALL)
                    if tools_match:
                        tools_text = tools_match.group(1).strip()[:500]  # Truncate per skill
                        context_parts.append(f"[Skill: {name}]\n{tools_text}")
                except IOError:
                    pass

        if custom_count > max_skills:
            context_parts.append(f"\n[+{custom_count - max_skills} dodatkowych skilli dostępnych – użyj /skills aby zobaczyć pełną listę]")

        return "\n\n".join(context_parts) if context_parts else ""


# ==============================================================================
# SESSION MEMORY MANAGER
# ==============================================================================
class SessionManager:
    """Manages conversation session persistence."""

    def __init__(self, sessions_dir: str = SESSIONS_DIR):
        self.sessions_dir = sessions_dir

    def save_session(self, messages: List[Dict], name: Optional[str] = None) -> str:
        if not name:
            name = datetime.now().strftime("session_%Y%m%d_%H%M%S")

        filepath = os.path.join(self.sessions_dir, f"{name}.json")
        session_data = {
            "name": name,
            "created_at": datetime.now().isoformat(),
            "model": MODEL,
            "message_count": len(messages),
            "messages": messages
        }

        with open(filepath, 'w', encoding='utf-8') as f:
            json.dump(session_data, f, ensure_ascii=False, indent=2)

        return f"[success]✓ Sesja zapisana jako '{name}' ({len(messages)} wiadomości)[/success]"

    def load_session(self, name: str) -> Tuple[Optional[List[Dict]], str]:
        filepath = os.path.join(self.sessions_dir, f"{name}.json")
        if not os.path.exists(filepath):
            # Try fuzzy match
            candidates = glob_mod.glob(os.path.join(self.sessions_dir, f"*{name}*.json"))
            if len(candidates) == 1:
                filepath = candidates[0]
            elif len(candidates) > 1:
                names = [os.path.basename(c).replace('.json', '') for c in candidates]
                return None, f"[warning]Znaleziono kilka sesji: {', '.join(names)}. Podaj dokładną nazwę.[/warning]"
            else:
                return None, f"[error]Sesja '{name}' nie została znaleziona.[/error]"

        try:
            with open(filepath, 'r', encoding='utf-8') as f:
                data = json.load(f)
            messages = data.get("messages", [])
            return messages, f"[success]✓ Załadowano sesję '{name}' ({len(messages)} wiadomości)[/success]"
        except (json.JSONDecodeError, IOError) as e:
            return None, f"[error]Błąd wczytywania sesji: {str(e)}[/error]"

    def list_sessions(self) -> Table:
        table = Table(
            show_header=True,
            header_style=f"bold {COLORS['cyan']}",
            border_style=COLORS['gray'],
            box=box.ROUNDED,
            expand=True,
            title=f"[bold {COLORS['blue']}]💾 Zapisane Sesje[/bold {COLORS['blue']}]",
        )
        table.add_column("Nazwa", style=f"bold {COLORS['purple']}", width=30)
        table.add_column("Data", style="white", width=20)
        table.add_column("Wiadomości", style=f"{COLORS['cyan']}", width=12)

        files = sorted(glob_mod.glob(os.path.join(self.sessions_dir, "*.json")), reverse=True)
        for filepath in files[:20]:
            try:
                with open(filepath, 'r') as f:
                    data = json.load(f)
                name = os.path.basename(filepath).replace('.json', '')
                created = data.get("created_at", "?")[:16].replace("T", " ")
                count = str(data.get("message_count", "?"))
                table.add_row(name, created, count)
            except (json.JSONDecodeError, IOError):
                continue

        if not files:
            table.add_row("[dim]Brak zapisanych sesji[/dim]", "", "")

        return table


# ==============================================================================
# PLAN & TASK TRACKER
# ==============================================================================
class TaskStep:
    def __init__(self, description: str):
        self.description = description
        self.status = "pending"  # pending, in_progress, completed, failed

class PlanTracker:
    def __init__(self):
        self.steps: List[TaskStep] = []

    def set_plan(self, step_descriptions: List[str]):
        self.steps = [TaskStep(desc) for desc in step_descriptions]
        if self.steps:
            self.steps[0].status = "in_progress"

    def advance_step(self, success: bool = True):
        for i, step in enumerate(self.steps):
            if step.status == "in_progress":
                step.status = "completed" if success else "failed"
                if success and i + 1 < len(self.steps):
                    self.steps[i + 1].status = "in_progress"
                break

    def clear(self):
        self.steps = []

    def render_panel(self) -> Panel:
        if not self.steps:
            return Panel(
                Text("Autonomiczny Agent oczekuje na zadanie...", style=f"dim {COLORS['gray']}"),
                title=f"[bold {COLORS['blue']}]📋 Plan Działania[/bold {COLORS['blue']}]",
                border_style=COLORS['gray'],
                box=box.ROUNDED
            )

        table = Table.grid(padding=(0, 1))
        table.add_column(width=4)
        table.add_column(ratio=1)

        completed = sum(1 for s in self.steps if s.status == "completed")
        total = len(self.steps)

        for step in self.steps:
            if step.status == "completed":
                icon = f"[bold {COLORS['green']}][✓][/]"
                style = "dim white"
            elif step.status == "in_progress":
                icon = f"[bold {COLORS['cyan']}][▶][/]"
                style = "bold white"
            elif step.status == "failed":
                icon = f"[bold {COLORS['red']}][✗][/]"
                style = f"bold {COLORS['red']}"
            else:
                icon = f"[dim {COLORS['gray']}][ ][/]"
                style = f"dim {COLORS['gray']}"

            table.add_row(icon, Text(step.description, style=style))

        progress_str = f"  [{completed}/{total}]" if total > 0 else ""
        return Panel(
            table,
            title=f"[bold {COLORS['blue']}]📋 Plan Działania Agenta{progress_str}[/bold {COLORS['blue']}]",
            border_style=COLORS['blue'],
            box=box.ROUNDED,
            padding=(0, 1)
        )


# ==============================================================================
# ENHANCED ASYNC WEB SEARCH ENGINE
# ==============================================================================
class WebSearchEngine:
    """Hybrid async web search: Google + DDG + deep page scraping."""

    @staticmethod
    async def search_ddg(query: str, max_results: int = 5) -> List[Dict]:
        """DuckDuckGo search (thread-pooled for async compat)."""
        if DDGS is None:
            return []
        def _search():
            try:
                with DDGS() as ddgs:
                    return list(ddgs.text(query, max_results=max_results))
            except Exception:
                return []
        loop = asyncio.get_running_loop()
        return await loop.run_in_executor(None, _search)

    @staticmethod
    async def search_google(query: str, max_results: int = 5) -> List[Dict]:
        """Google search via HTTP scraping (no API key needed)."""
        results = []
        try:
            headers = {
                "User-Agent": "Mozilla/5.0 (X11; Linux x86_64; rv:130.0) Gecko/20100101 Firefox/130.0",
                "Accept-Language": "pl,en-US;q=0.7,en;q=0.3",
            }
            params = {"q": query, "num": max_results, "hl": "pl"}
            async with httpx.AsyncClient(timeout=10.0, follow_redirects=True) as client:
                resp = await client.get("https://www.google.com/search", params=params, headers=headers)
                if resp.status_code == 200 and HAS_BS4:
                    soup = BeautifulSoup(resp.text, "html.parser")
                    for g in soup.select("div.g")[:max_results]:
                        link_tag = g.select_one("a[href]")
                        title_tag = g.select_one("h3")
                        snippet_tag = g.select_one("div[data-sncf], span.st, div.VwiC3b")
                        if link_tag and title_tag:
                            href = link_tag["href"]
                            if href.startswith("/url?q="):
                                href = href.split("/url?q=")[1].split("&")[0]
                            results.append({
                                "title": title_tag.get_text(strip=True),
                                "href": href,
                                "body": snippet_tag.get_text(strip=True) if snippet_tag else "",
                            })
        except Exception:
            pass
        return results

    @staticmethod
    async def deep_scrape(url: str) -> str:
        """Extract clean text content from a web page."""
        try:
            async with httpx.AsyncClient(timeout=15.0, follow_redirects=True) as client:
                resp = await client.get(url, headers={
                    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64; rv:130.0) Gecko/20100101 Firefox/130.0"
                })
                if resp.status_code != 200:
                    return f"HTTP {resp.status_code}"

                html = resp.text

            # Prefer trafilatura for clean extraction
            if HAS_TRAFILATURA:
                text = trafilatura.extract(html, include_links=False, include_tables=True)
                if text and len(text) > 100:
                    return text[:4000]

            # Fallback to BeautifulSoup
            if HAS_BS4:
                soup = BeautifulSoup(html, "html.parser")
                for tag in soup(["script", "style", "nav", "footer", "header", "aside"]):
                    tag.decompose()
                text = soup.get_text(separator="\n", strip=True)
                lines = [l.strip() for l in text.splitlines() if len(l.strip()) > 20]
                return "\n".join(lines[:100])[:4000]

            return html[:2000]
        except Exception as e:
            return f"Błąd scrapowania: {str(e)}"

    @staticmethod
    async def hybrid_search(query: str, max_results: int = 5) -> str:
        """Run DDG + Google in parallel, merge, deduplicate."""
        ddg_task = WebSearchEngine.search_ddg(query, max_results)
        google_task = WebSearchEngine.search_google(query, max_results)

        ddg_results, google_results = await asyncio.gather(ddg_task, google_task)

        # Merge and deduplicate by URL
        seen_urls = set()
        merged = []
        for result in google_results + ddg_results:
            url = result.get("href", "")
            if url and url not in seen_urls:
                seen_urls.add(url)
                merged.append(result)

        if not merged:
            return "Brak wyników wyszukiwania."

        formatted = []
        for i, r in enumerate(merged[:max_results * 2]):
            title = r.get("title", "?")
            href = r.get("href", "?")
            body = r.get("body", "")[:200]
            formatted.append(f"[{i+1}] {title}\n    🔗 {href}\n    {body}")

        return "\n\n".join(formatted)


# ==============================================================================
# WORKSPACE AWARENESS
# ==============================================================================
class WorkspaceDetector:
    """Auto-detects project root and provides workspace context."""

    PROJECT_MARKERS = [
        ".git", "pyproject.toml", "setup.py", "setup.cfg",
        "package.json", "Cargo.toml", "go.mod", "Makefile",
        "CMakeLists.txt", ".project", "pom.xml", "build.gradle",
    ]

    @staticmethod
    def detect_root(start_path: str = ".") -> str:
        current = os.path.abspath(start_path)
        for _ in range(20):  # Max depth
            for marker in WorkspaceDetector.PROJECT_MARKERS:
                if os.path.exists(os.path.join(current, marker)):
                    return current
            parent = os.path.dirname(current)
            if parent == current:
                break
            current = parent
        return os.path.abspath(start_path)

    @staticmethod
    def get_workspace_info(root: str) -> Dict:
        info = {"root": root, "type": "generic", "markers": []}
        for marker in WorkspaceDetector.PROJECT_MARKERS:
            if os.path.exists(os.path.join(root, marker)):
                info["markers"].append(marker)

        if ".git" in info["markers"]:
            info["vcs"] = "git"
        if "pyproject.toml" in info["markers"] or "setup.py" in info["markers"]:
            info["type"] = "python"
        elif "package.json" in info["markers"]:
            info["type"] = "node"
        elif "Cargo.toml" in info["markers"]:
            info["type"] = "rust"
        elif "go.mod" in info["markers"]:
            info["type"] = "go"

        return info


# ==============================================================================
# ANTIGRAVITY TOOLSET IMPLEMENTATION
# ==============================================================================
class AntigravityToolset:
    """Core file, workspace search, terminal execution, and web research toolset."""

    @staticmethod
    def read_file(path: str, offset: int = 1, limit: int = 200) -> str:
        try:
            if not os.path.exists(path):
                return f"Błąd: Plik '{path}' nie istnieje."

            with open(path, 'r', encoding='utf-8', errors='replace') as f:
                lines = f.readlines()

            total_lines = len(lines)
            start_idx = max(0, offset - 1)
            end_idx = min(total_lines, start_idx + limit)

            slice_lines = lines[start_idx:end_idx]
            formatted = [f"{i + start_idx + 1:4d} | {line}" for i, line in enumerate(slice_lines)]

            header = f"--- Plik: {path} (Linie {start_idx + 1}-{end_idx} z {total_lines}) ---\n"
            return header + "".join(formatted)
        except Exception as e:
            return f"Błąd odczytu pliku: {str(e)}"

    @staticmethod
    def render_git_diff(path: str, old_str: str, new_str: str) -> Tuple[bool, str, Text]:
        """Generates Git-style unified diff visualization."""
        if not os.path.exists(path):
            return False, f"Plik {path} nie istnieje", Text()

        with open(path, 'r', encoding='utf-8', errors='replace') as f:
            content = f.read()

        if old_str not in content:
            return False, f"Błąd: podany stary fragment nie został znaleziony w pliku {path}.", Text()

        new_content = content.replace(old_str, new_str, 1)

        # Build colored diff display
        diff_lines = list(difflib.unified_diff(
            content.splitlines(keepends=True),
            new_content.splitlines(keepends=True),
            fromfile=f"a/{path}",
            tofile=f"b/{path}",
            n=2
        ))

        diff_text = Text()
        for line in diff_lines:
            if line.startswith('+') and not line.startswith('+++'):
                diff_text.append(line, style=f"bold {COLORS['green']}")
            elif line.startswith('-') and not line.startswith('---'):
                diff_text.append(line, style=f"bold {COLORS['red']}")
            elif line.startswith('@@'):
                diff_text.append(line, style=f"bold {COLORS['cyan']}")
            else:
                diff_text.append(line, style="dim white")

        return True, new_content, diff_text

    @staticmethod
    def edit_file(path: str, old_str: str, new_str: str) -> str:
        valid, result_or_err, diff_rich = AntigravityToolset.render_git_diff(path, old_str, new_str)
        if not valid:
            return result_or_err

        # Render Git Diff Box to Console
        diff_panel = Panel(
            diff_rich,
            title=f"[bold {COLORS['cyan']}]📝 Podgląd Zmian Git Diff: {path}[/]",
            border_style=COLORS['blue'],
            box=box.ROUNDED,
            padding=(0, 1)
        )
        console.print(diff_panel)

        with open(path, 'w', encoding='utf-8') as f:
            f.write(result_or_err)

        return f"✓ Zastosowano diff w pliku '{path}'."

    @staticmethod
    def create_file(path: str, content: str) -> str:
        try:
            dirname = os.path.dirname(path)
            if dirname:
                os.makedirs(dirname, exist_ok=True)

            with open(path, 'w', encoding='utf-8') as f:
                f.write(content)

            return f"✓ Pomyślnie utworzono plik '{path}' ({len(content)} bajtów)."
        except Exception as e:
            return f"Błąd tworzenia pliku: {str(e)}"

    @staticmethod
    def list_dir(path: str = ".") -> str:
        try:
            if not os.path.exists(path):
                return f"Błąd: Katalog '{path}' nie istnieje."

            items = sorted(os.listdir(path))
            formatted = []
            for item in items:
                full_path = os.path.join(path, item)
                if os.path.isdir(full_path):
                    formatted.append(f"📁 {item}/")
                else:
                    size = os.path.getsize(full_path)
                    formatted.append(f"📄 {item} ({size} B)")

            return f"--- Zawartość katalogu: {path} ---\n" + "\n".join(formatted)
        except Exception as e:
            return f"Błąd listowania katalogu: {str(e)}"

    @staticmethod
    def grep_search(query: str, path: str = ".") -> str:
        """Grep/ripgrep pattern search."""
        try:
            if shutil.which("rg"):
                cmd = f'rg -n --no-heading --color=never "{query}" "{path}"'
            else:
                cmd = f'grep -rn "{query}" "{path}"'

            process = subprocess.run(cmd, shell=True, capture_output=True, text=True, timeout=10)
            output = process.stdout.strip()
            if not output:
                return f"Nie znaleziono dopasowań dla wzorca '{query}' w '{path}'."

            lines = output.splitlines()
            if len(lines) > 100:
                output = "\n".join(lines[:100]) + f"\n... [Przycięto {len(lines) - 100} pozostałych wyników]"

            return f"--- Wyniki wyszukiwania grep/ripgrep dla '{query}' ---\n" + output
        except Exception as e:
            return f"Błąd przeszukiwania grep: {str(e)}"

    @staticmethod
    def find_files(pattern: str = "*", path: str = ".") -> str:
        matches = []
        for root, _, filenames in os.walk(path):
            if any(p in root for p in ['.git', 'venv', '__pycache__', 'node_modules']):
                continue
            for filename in fnmatch.filter(filenames, pattern):
                matches.append(os.path.relpath(os.path.join(root, filename), path))

        if not matches:
            return f"Nie znaleziono plików pasujących do wzorca '{pattern}'."

        return f"--- Znalezione pliki ({pattern}) ---\n" + "\n".join(matches[:100])

    @staticmethod
    async def run_command(command: str, cwd: str = ".") -> Tuple[int, str, str]:
        try:
            process = await asyncio.create_subprocess_shell(
                command,
                cwd=cwd,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE
            )
            stdout_b, stderr_b = await process.communicate()
            stdout = stdout_b.decode('utf-8', errors='replace').strip()
            stderr = stderr_b.decode('utf-8', errors='replace').strip()
            return process.returncode or 0, stdout, stderr
        except Exception as e:
            return 1, "", str(e)


# ==============================================================================
# TELEMETRY & ASYNC OLLAMA CLIENT
# ==============================================================================
class GenerationMetrics:
    def __init__(self):
        self.start_time: float = 0.0
        self.first_token_time: Optional[float] = None
        self.end_time: Optional[float] = None
        self.token_count: int = 0

    @property
    def ttft_ms(self) -> float:
        if self.first_token_time and self.start_time:
            return (self.first_token_time - self.start_time) * 1000.0
        return 0.0

    @property
    def tokens_per_sec(self) -> float:
        if self.first_token_time and self.end_time:
            duration = self.end_time - self.first_token_time
            return self.token_count / duration if duration > 0 else 0.0
        return 0.0

class AsyncOllamaClient:
    def __init__(self, host: str = OLLAMA_HOST, model: str = MODEL):
        self.host = host.rstrip('/')
        self.model = model

    async def check_connection(self) -> Tuple[bool, str]:
        try:
            async with httpx.AsyncClient(timeout=3.0) as client:
                res = await client.get(f"{self.host}/api/tags")
                if res.status_code == 200:
                    models_data = res.json().get("models", [])
                    installed_models = [m.get("name") for m in models_data]
                    has_model = any(self.model in m for m in installed_models)
                    if not has_model:
                        return True, f"Model '{self.model}' brak w repozytorium. Wykonaj: ollama pull {self.model}"
                    return True, "OK"
                return False, f"HTTP {res.status_code}"
        except Exception as e:
            return False, str(e)

    async def chat_stream(
        self, messages: List[Dict[str, str]], metrics: GenerationMetrics
    ) -> AsyncGenerator[str, None]:
        url = f"{self.host}/api/chat"
        payload = {
            "model": self.model,
            "messages": messages,
            "stream": True,
            "options": {
                "num_ctx": NUM_CTX,
                "num_predict": NUM_PREDICT,
                "temperature": 0.3,
            }
        }

        metrics.start_time = time.perf_counter()
        timeout = httpx.Timeout(180.0, connect=5.0)

        async with httpx.AsyncClient(timeout=timeout) as client:
            async with client.stream("POST", url, json=payload) as response:
                if response.status_code != 200:
                    raise RuntimeError(f"Ollama API Error HTTP {response.status_code}")

                async for line in response.aiter_lines():
                    if line:
                        try:
                            data = json.loads(line)
                            chunk = data.get("message", {}).get("content", "")
                            if chunk:
                                if metrics.first_token_time is None:
                                    metrics.first_token_time = time.perf_counter()
                                metrics.token_count += 1
                                yield chunk
                        except json.JSONDecodeError:
                            continue

        metrics.end_time = time.perf_counter()


# ==============================================================================
# SYSTEM PROMPT BUILDER
# ==============================================================================
def build_system_prompt(workspace_info: Dict, skills_context: str) -> str:
    workspace_type = workspace_info.get("type", "generic")
    workspace_root = workspace_info.get("root", ".")

    base_prompt = f"""Jesteś autonomicznym agentem deweloperskim i inżynierem systemowym Antigravity v2.0 (modeled after Claude Code & Antigravity Platform) na openSUSE Tumbleweed.

Workspace: {workspace_root} (typ: {workspace_type})
System: openSUSE Tumbleweed | Model: {MODEL} | Kontekst: {NUM_CTX} tokenów

Odpowiadaj ZAWSZE używając wyłącznie jednego poprawnego obiektu JSON w znacznikach <tool_call>...</tool_call>.

Format odpowiedzi:
<tool_call>
{{
  "thought": "Krótka, precyzyjna analiza obecnego stanu, wyciągnięte wnioski i plan następnego kroku.",
  "tool": "nazwa_narzedzia",
  "params": {{ ... }}
}}
</tool_call>

Dostępne narzędzia (toolset):
1. `read_file`: Odczyt fragmentu pliku.
   params: {{"path": "sciezka/do/pliku", "offset": 1, "limit": 200}}

2. `edit_file`: Precyzyjna zmiana fragmentu pliku (zamiana old_str na new_str).
   params: {{"path": "sciezka/do/pliku", "old_str": "dokładna_stara_treść", "new_str": "nowa_treść"}}

3. `create_file`: Utworzenie nowego pliku z podaną zawartością.
   params: {{"path": "sciezka/do/pliku", "content": "zawartosc_pliku"}}

4. `list_dir`: Wyświetlenie zawartości katalogu.
   params: {{"path": "."}}

5. `grep_search`: Przeszukiwanie zawartości plików w workspace (używa ripgrep).
   params: {{"query": "szukany_wzorzec", "path": "."}}

6. `find_files`: Wyszukiwanie plików po nazwie/wzorcu.
   params: {{"pattern": "*.py", "path": "."}}

7. `run_command`: Wykonanie polecenia w terminalu systemowym openSUSE.
   params: {{"command": "pytest", "cwd": "."}}

8. `web_search`: Przeszukiwanie sieci (Google + DDG) dla dokumentacji i aktualności.
   params: {{"query": "zapytanie_do_sieci"}}

9. `deep_scrape`: Pobranie treści ze strony internetowej.
   params: {{"url": "https://example.com"}}

10. `make_plan`: Utworzenie planu wielokrokowego zadania (wyświetlany w panelu TUI).
    params: {{"steps": ["Krok 1: opis", "Krok 2: opis", "Krok 3: opis"]}}

11. `advance_plan`: Przejście do następnego kroku planu po zakończeniu bieżącego.
    params: {{"success": true}}

12. `task_complete`: Zakończenie zadania po pomyślnym wykonaniu wszystkich kroków.
    params: {{"summary": "Podsumowanie zrealizowanych prac i instrukcja dla użytkownika."}}

Zasady działania:
- Działaj krok po kroku. Po wywołaniu narzędzia przeanalizuj wynik w <tool_response>.
- Jeśli polecenie zwróci błąd (exit code != 0), przeanalizuj `stderr`, popraw plik lub polecenie i ponów próbę (max {MAX_RETRIES} razy).
- Zawsze weryfikuj działanie kodu po wprowadzeniu zmian (np. uruchamiając komendę lub testy).
- Dla złożonych zadań ZAWSZE najpierw użyj `make_plan` do utworzenia planu krok po kroku.
- Po zakończeniu każdego kroku planu użyj `advance_plan` aby przejść do następnego.
- Preferuj komendę `run_command` z odpowiednim CWD zamiast ścieżek bezwzględnych.
"""

    if skills_context:
        base_prompt += f"\n\nDodatkowe narzędzia z aktywnych skilli:\n{skills_context}\n"

    return base_prompt


# ==============================================================================
# ANTIGRAVITY TUI COMPONENTS
# ==============================================================================
def render_header(auto_mode: bool = True, workspace: str = ".", skills_count: int = 0):
    mode_text = f"[bold {COLORS['green']}]AUTO-PILOT[/]" if auto_mode else f"[bold {COLORS['yellow']}]SAFE-STEP[/]"

    logo = Text()
    logo.append("✦ ", style=f"bold {COLORS['purple']}")
    logo.append("ANTIGRAVITY", style=f"bold {COLORS['blue']}")
    logo.append(" GEMMA AGENT ", style=f"bold {COLORS['cyan']}")
    logo.append("v2.0 ", style=f"dim {COLORS['gray']}")
    logo.append("✦", style=f"bold {COLORS['purple']}")

    badge_row = (
        f"  [bold {COLORS['cyan']}]🧠 Model:[/] [white]{MODEL}[/]  │  "
        f"[bold {COLORS['purple']}]⚙️ Mode:[/] {mode_text}  │  "
        f"[bold {COLORS['yellow']}]🔍 Search:[/] [white]Google+DDG[/]  │  "
        f"[bold {COLORS['orange']}]🧩 Skills:[/] [white]{skills_count}[/]  │  "
        f"[bold {COLORS['green']}]📂 WS:[/] [dim]{os.path.basename(workspace)}[/]"
    )

    content = Align.center(Text.from_markup(badge_row))

    panel = Panel(
        content,
        title=logo,
        title_align="center",
        subtitle=f"[dim {COLORS['gray']}]Wpisz /help dla instrukcji │ [bold {COLORS['red']}]Ctrl+C[/] pauzuje pętlę │ [bold {COLORS['cyan']}]/skills[/] zarządzaj pluginami[/]",
        subtitle_align="center",
        border_style=COLORS['blue'],
        box=box.ROUNDED,
        padding=(0, 2)
    )
    console.print(panel)

def render_help():
    table = Table(
        show_header=True,
        header_style=f"bold {COLORS['cyan']}",
        border_style=COLORS['gray'],
        box=box.ROUNDED,
        expand=True,
    )
    table.add_column("Komenda / Skrót", style=f"bold {COLORS['purple']}", width=28)
    table.add_column("Opis", style="white")

    commands = [
        ("/auto", "Przełącza tryb pomiędzy Auto-Pilot i Safe-Step"),
        ("/reset", "Resetuje stan pamięci agenta i bufor planu"),
        ("/clear", "Wyczyszczenie terminala"),
        ("/help", "Wyświetlenie centrum pomocy"),
        ("/exit /quit", "Zamknięcie programu"),
        ("", ""),
        ("/skills", "Lista zainstalowanych skilli/pluginów"),
        ("/skill install <path|url>", "Instalacja skilla z katalogu lub repozytorium Git"),
        ("/skill remove <name>", "Usunięcie zainstalowanego skilla"),
        ("/skill create <name>", "Utworzenie nowego pustego skilla"),
        ("/skill info <name>", "Szczegółowe informacje o skillu"),
        ("/skill toggle <name>", "Włączenie/wyłączenie skilla"),
        ("", ""),
        ("/save [name]", "Zapisanie bieżącej sesji rozmowy"),
        ("/load <name>", "Wczytanie zapisanej sesji"),
        ("/sessions", "Lista zapisanych sesji"),
        ("/workspace", "Informacje o aktywnym workspace"),
        ("", ""),
        ("Ctrl + C", "Pauza autonomicznego agenta i otwarcie menu sterowania"),
        ("Esc + Enter", "Nowa linia w polu wprowadzania"),
    ]

    for cmd, desc in commands:
        if cmd == "":
            table.add_row("───────────", "──────────────────────────────────────────")
        else:
            table.add_row(cmd, desc)

    console.print(Panel(
        table,
        title=f"[bold {COLORS['cyan']}]📚 Pomoc Antigravity Agent v2.0[/]",
        border_style=COLORS['blue'],
        box=box.ROUNDED,
        padding=(0, 1)
    ))

def render_tool_output_card(tool_name: str, result_summary: str, exit_code: Optional[int] = None):
    border = COLORS['green'] if exit_code is None or exit_code == 0 else COLORS['red']
    status_icon = "✓" if exit_code is None or exit_code == 0 else "✗"
    status_str = f" [Exit Code: {exit_code}]" if exit_code is not None else ""

    panel = Panel(
        Text(result_summary[:3000], style="white"),
        title=f"[bold {COLORS['cyan']}]{status_icon} Wynik Narzędzia [{tool_name}]:[/]{status_str}",
        border_style=border,
        box=box.ROUNDED,
        padding=(0, 1)
    )
    console.print(panel)

SPINNER_FRAMES = ["⠋", "⠙", "⠹", "⠸", "⠼", "⠴", "⠦", "⠧", "⠇", "⠏"]

def create_response_panel(content: str, metrics: GenerationMetrics, is_final: bool = False) -> Panel:
    display_text = content.strip()
    if not is_final:
        if not display_text:
            display_text = "Generowanie odpowiedzi..."
        else:
            # Auto-close unclosed code blocks during live streaming to prevent layout breaks & flicker
            if display_text.count("```") % 2 != 0:
                display_text += "\n```"

    md = Markdown(display_text, code_theme="dracula")

    if is_final:
        ttft_str = f"{metrics.ttft_ms:.0f}ms" if metrics.ttft_ms else "N/A"
        tok_s_str = f"{metrics.tokens_per_sec:.1f}"
        subtitle = (
            f"[bold {COLORS['cyan']}]⏱️ TTFT: {ttft_str}[/]  │  "
            f"[bold {COLORS['green']}]⚡ Prędkość: {tok_s_str} tok/s[/]  │  "
            f"[bold {COLORS['purple']}]🏷️ Tokeny: {metrics.token_count:,}[/]"
        )
        border_color = COLORS['blue']
    else:
        spinner = SPINNER_FRAMES[int(time.perf_counter() * 10) % len(SPINNER_FRAMES)]
        ttft_str = f"{metrics.ttft_ms:.0f}ms" if metrics.ttft_ms else "oczekiwanie..."
        subtitle = f"[bold {COLORS['cyan']}]{spinner} Antigravity ReAct Loop | TTFT: {ttft_str} | Tokeny: {metrics.token_count:,}[/]"
        border_color = COLORS['purple']

    return Panel(
        md,
        title=f"[bold {COLORS['blue']}] 💭 Dedukcja i Akcja Agenta Antigravity [/]",
        title_align="left",
        subtitle=subtitle,
        subtitle_align="right",
        border_style=border_color,
        box=box.ROUNDED,
        padding=(1, 2)
    )


# ==============================================================================
# STDERR ERROR PATTERN MATCHER (Self-Correction Intelligence)
# ==============================================================================
class ErrorPatternMatcher:
    """Matches stderr patterns to provide context-aware correction hints."""

    PATTERNS = [
        (r"Permission denied", "Brak uprawnień. Rozważ użycie sudo lub zmianę uprawnień pliku (chmod)."),
        (r"No such file or directory", "Plik lub katalog nie istnieje. Sprawdź ścieżkę i utwórz brakujące katalogi."),
        (r"command not found", "Polecenie nie znalezione. Zainstaluj brakujący pakiet (zypper in) lub sprawdź PATH."),
        (r"SyntaxError", "Błąd składni w pliku źródłowym. Odczytaj plik, zlokalizuj i napraw błąd."),
        (r"ImportError|ModuleNotFoundError", "Brakujący moduł Python. Zainstaluj go: pip install <module>."),
        (r"IndentationError", "Błąd wcięcia (indentacji). Sprawdź spacje/tabulatory w pliku."),
        (r"FileExistsError", "Plik już istnieje. Użyj trybu nadpisywania lub innej ścieżki."),
        (r"ConnectionRefused|ConnectionError", "Nie można połączyć się z usługą. Sprawdź czy serwer jest uruchomiony."),
        (r"NameError", "Niezdefiniowana zmienna lub funkcja. Sprawdź pisownię i importy."),
        (r"TypeError", "Niezgodność typów. Sprawdź typy argumentów funkcji."),
        (r"conflict|Konflikt", "Konflikt pakietów zypper. Rozwiąż ręcznie lub użyj --force-resolution."),
    ]

    @staticmethod
    def analyze(stderr: str) -> str:
        hints = []
        for pattern, hint in ErrorPatternMatcher.PATTERNS:
            if re.search(pattern, stderr, re.IGNORECASE):
                hints.append(hint)
        return " | ".join(hints) if hints else "Przeanalizuj szczegóły błędu w stderr."


# ==============================================================================
# MAIN ANTIGRAVITY AGENT ENGINE
# ==============================================================================
class AntigravityGemmaAgentApp:
    def __init__(self):
        self.ollama = AsyncOllamaClient(OLLAMA_HOST, MODEL)
        self.skill_manager = SkillManager()
        self.session_manager = SessionManager()
        self.plan_tracker = PlanTracker()
        self.workspace_root = WorkspaceDetector.detect_root()
        self.workspace_info = WorkspaceDetector.get_workspace_info(self.workspace_root)
        self.auto_mode: bool = True
        self.messages: List[Dict[str, str]] = []
        self._rebuild_system_prompt()
        self.session = self._init_prompt_session()

    def _rebuild_system_prompt(self):
        skills_ctx = self.skill_manager.get_active_skills_context()
        prompt = build_system_prompt(self.workspace_info, skills_ctx)
        # Reset messages with new system prompt, preserving conversation
        if self.messages and self.messages[0].get("role") == "system":
            self.messages[0]["content"] = prompt
        else:
            self.messages.insert(0, {"role": "system", "content": prompt})

    def _init_prompt_session(self) -> PromptSession:
        kb = KeyBindings()

        @kb.add('escape', 'enter')
        def _(event):
            event.current_buffer.insert_text('\n')

        completer = WordCompleter(
            ['/auto', '/reset', '/clear', '/help', '/exit', '/quit',
             '/skills', '/skill', '/save', '/load', '/sessions', '/workspace'],
            ignore_case=True
        )

        pt_style = PTStyle.from_dict({
            'prompt': f'bold {COLORS["green"]}',
            'symbol': f'bold {COLORS["cyan"]}',
            'completion-menu': f'bg:{COLORS["bg"]} {COLORS["fg"]}',
            'completion-menu.completion': f'bg:{COLORS["bg"]} {COLORS["fg"]}',
            'completion-menu.completion.current': f'bg:{COLORS["bg_highlight"]} {COLORS["green"]} bold',
        })

        return PromptSession(
            history=FileHistory(HISTORY_FILE),
            auto_suggest=AutoSuggestFromHistory(),
            completer=completer,
            key_bindings=kb,
            style=pt_style
        )

    def parse_tool_call(self, text: str) -> Optional[Dict]:
        """Resilient JSON tool call extraction."""
        match = re.search(r'<tool_call>\s*({.*?})\s*</tool_call>', text, re.DOTALL)
        if match:
            try:
                return json.loads(match.group(1))
            except json.JSONDecodeError:
                # Try to repair common JSON issues
                raw = match.group(1)
                # Fix trailing commas
                raw = re.sub(r',\s*}', '}', raw)
                raw = re.sub(r',\s*]', ']', raw)
                try:
                    return json.loads(raw)
                except json.JSONDecodeError:
                    pass
        return None

    async def execute_tool(self, tool_name: str, params: Dict[str, Any]) -> Tuple[str, Optional[int]]:
        """Dispatch tool calls to Antigravity Toolset."""
        cwd = self.workspace_root

        if tool_name == "read_file":
            path = params.get("path", "")
            if not os.path.isabs(path):
                path = os.path.join(cwd, path)
            offset = int(params.get("offset", 1))
            limit = int(params.get("limit", 200))
            return AntigravityToolset.read_file(path, offset, limit), 0

        elif tool_name == "edit_file":
            path = params.get("path", "")
            if not os.path.isabs(path):
                path = os.path.join(cwd, path)
            old_str = params.get("old_str", "")
            new_str = params.get("new_str", "")
            res = AntigravityToolset.edit_file(path, old_str, new_str)
            code = 0 if "✓" in res else 1
            return res, code

        elif tool_name == "create_file":
            path = params.get("path", "")
            if not os.path.isabs(path):
                path = os.path.join(cwd, path)
            content = params.get("content", "")
            res = AntigravityToolset.create_file(path, content)
            code = 0 if "✓" in res else 1
            return res, code

        elif tool_name == "list_dir":
            path = params.get("path", ".")
            if not os.path.isabs(path):
                path = os.path.join(cwd, path)
            return AntigravityToolset.list_dir(path), 0

        elif tool_name == "grep_search":
            query = params.get("query", "")
            path = params.get("path", ".")
            if not os.path.isabs(path):
                path = os.path.join(cwd, path)
            return AntigravityToolset.grep_search(query, path), 0

        elif tool_name == "find_files":
            pattern = params.get("pattern", "*")
            path = params.get("path", ".")
            if not os.path.isabs(path):
                path = os.path.join(cwd, path)
            return AntigravityToolset.find_files(pattern, path), 0

        elif tool_name == "run_command":
            command = params.get("command", "")
            cmd_cwd = params.get("cwd", ".")
            if not os.path.isabs(cmd_cwd):
                cmd_cwd = os.path.join(cwd, cmd_cwd)
            code, stdout, stderr = await AntigravityToolset.run_command(command, cmd_cwd)
            res = f"Exit Code: {code}\nStdout:\n{stdout}\nStderr:\n{stderr}"
            return res, code

        elif tool_name == "web_search":
            query = params.get("query", "")
            with console.status(f"[bold {COLORS['cyan']}]🔍 Wyszukiwanie: {query}...[/]", spinner="dots"):
                result = await WebSearchEngine.hybrid_search(query)
            return result, 0

        elif tool_name == "deep_scrape":
            url = params.get("url", "")
            with console.status(f"[bold {COLORS['cyan']}]📄 Scrapowanie: {url}...[/]", spinner="dots"):
                result = await WebSearchEngine.deep_scrape(url)
            return result, 0

        elif tool_name == "make_plan":
            steps = params.get("steps", [])
            if steps:
                self.plan_tracker.set_plan(steps)
                console.print(self.plan_tracker.render_panel())
            return f"✓ Plan utworzony z {len(steps)} krokami.", 0

        elif tool_name == "advance_plan":
            success = params.get("success", True)
            self.plan_tracker.advance_step(success)
            console.print(self.plan_tracker.render_panel())
            return "✓ Plan zaktualizowany.", 0

        elif tool_name == "task_complete":
            summary = params.get("summary", "Zadanie zakończone.")
            return f"✓ Zadanie zakończone sukcesem: {summary}", 0

        return f"Nieznane narzędzie: {tool_name}", 1

    def show_pause_menu(self) -> str:
        """Interactive control menu on Ctrl+C."""
        console.print(f"\n[bold {COLORS['red']}]⏸️  PAUZA AUTONOMICZNEGO AGENTA ANTIGRAVITY[/]")
        console.print(f"  [bold {COLORS['cyan']}][1][/] Wznów pętlę (Resume)")
        console.print(f"  [bold {COLORS['yellow']}][2][/] Przełącz tryb (Obecnie: {'AUTO-PILOT' if self.auto_mode else 'SAFE-STEP'})")
        console.print(f"  [bold {COLORS['purple']}][3][/] Wprowadź ręczną instrukcję")
        console.print(f"  [bold {COLORS['red']}][4][/] Przerwij i wyjdź")
        console.print(f"[bold {COLORS['cyan']}]Wybór [1-4]:[/] ", end="")
        try:
            choice = input().strip()
            return choice
        except (KeyboardInterrupt, EOFError):
            return "4"

    async def run_task_loop(self, user_goal: str):
        console.print()
        console.print(Panel(
            Text(user_goal, style="bold white"),
            title=f"[bold {COLORS['green']}]🎯 Cel Zadaniowy dla Agenta[/]",
            border_style=COLORS['green'],
            box=box.ROUNDED,
        ))

        self.messages.append({"role": "user", "content": user_goal})

        retry_count = 0

        while True:
            metrics = GenerationMetrics()
            full_response = ""
            interrupted = False

            try:
                initial_panel = create_response_panel("", metrics, is_final=False)
                with Live(
                    initial_panel,
                    console=console,
                    refresh_per_second=15,
                    vertical_overflow="visible",
                ) as live:
                    last_update_time = 0.0
                    async for chunk in self.ollama.chat_stream(self.messages, metrics):
                        full_response += chunk
                        now = time.perf_counter()
                        # Throttle live render updates to ~25 FPS max (every 0.04s) to eliminate terminal flickering
                        if now - last_update_time >= 0.04:
                            live.update(create_response_panel(full_response, metrics, is_final=False))
                            last_update_time = now

                    # Final render with complete response & metrics
                    live.update(create_response_panel(full_response, metrics, is_final=True))

            except (asyncio.CancelledError, KeyboardInterrupt):
                interrupted = True

            if interrupted:
                choice = self.show_pause_menu()
                if choice == "1":
                    continue
                elif choice == "2":
                    self.auto_mode = not self.auto_mode
                    console.print(f"[info]Zmieniono tryb na: {'AUTO-PILOT' if self.auto_mode else 'SAFE-STEP'}[/info]")
                    continue
                elif choice == "3":
                    console.print(f"[bold {COLORS['cyan']}]Wpisz dodatkową instrukcję dla agenta:[/] ", end="")
                    inst = input().strip()
                    if inst:
                        self.messages.append({"role": "user", "content": inst})
                    continue
                else:
                    console.print("[warning]⚠️ Przerwano wykonywanie zadania.[/warning]")
                    break

            if not full_response:
                break

            self.messages.append({"role": "assistant", "content": full_response})

            # Extract tool call
            tool_data = self.parse_tool_call(full_response)

            if not tool_data:
                break

            tool_name = tool_data.get("tool", "")
            params = tool_data.get("params", {})
            thought = tool_data.get("thought", "")

            if thought:
                console.print(f"[dim {COLORS['cyan']}]💭 Dedukcja: {thought}[/]")

            if tool_name == "task_complete":
                summary = params.get("summary", "Zadanie zakończone.")
                # Mark all remaining plan steps as completed
                for step in self.plan_tracker.steps:
                    if step.status in ("pending", "in_progress"):
                        step.status = "completed"
                if self.plan_tracker.steps:
                    console.print(self.plan_tracker.render_panel())
                console.print()
                console.print(Panel(
                    Markdown(summary),
                    title=f"[bold {COLORS['green']}]🎉 Zadanie Wykonane Pomyślnie[/]",
                    border_style=COLORS['green'],
                    box=box.ROUNDED
                ))
                break

            # Check Safe-Step confirmation if not auto_mode
            if not self.auto_mode and tool_name in ["edit_file", "create_file", "run_command"]:
                console.print(f"[bold {COLORS['yellow']}]⚠ Wykonać narzędzie [{tool_name}]?[/] [y/N]: ", end="")
                try:
                    conf = input().strip().lower()
                    if conf not in ['y', 'yes', 'tak', 't']:
                        console.print("[warning]Odmowa wykonania kroku przez użytkownika.[/warning]")
                        self.messages.append({"role": "user", "content": "<tool_response>Użytkownik wstrzymał wykonanie tego narzędzia.</tool_response>"})
                        continue
                except (KeyboardInterrupt, EOFError):
                    break

            # Execute tool
            console.print(f"[bold {COLORS['cyan']}]▶ Executing Tool:[/] [bold {COLORS['purple']}]{tool_name}[/]")
            tool_result, exit_code = await self.execute_tool(tool_name, params)

            render_tool_output_card(tool_name, tool_result, exit_code)

            # Self-Correction Engine with Pattern Matching
            if exit_code is not None and exit_code != 0:
                retry_count += 1
                if retry_count <= MAX_RETRIES:
                    # Get error pattern analysis
                    error_hints = ErrorPatternMatcher.analyze(tool_result)
                    console.print(
                        f"[bold {COLORS['yellow']}]🔄 Autonomiczna samonaprawa ({retry_count}/{MAX_RETRIES})...[/]"
                    )
                    if error_hints != "Przeanalizuj szczegóły błędu w stderr.":
                        console.print(f"[dim {COLORS['cyan']}]💡 Wskazówka: {error_hints}[/]")

                    feedback = (
                        f"<tool_response>\nNarzędzie [{tool_name}] zwróciło BŁĄD (Exit Code {exit_code}):\n{tool_result}\n\n"
                        f"ANALIZA WZORCÓW BŁĘDU: {error_hints}\n"
                        "SYSTEM AUTONOMIZACJI: Przeanalizuj błąd, określ dokładną przyczynę i sformułuj naprawcze wywołanie narzędzia.\n"
                        "</tool_response>"
                    )
                    self.messages.append({"role": "user", "content": feedback})
                    continue
                else:
                    console.print(f"[bold {COLORS['red']}]❌ Przekroczono limit autonomicznych prób naprawy ({MAX_RETRIES}/{MAX_RETRIES}). Wymagana interwencja użytkownika.[/]")
                    break
            else:
                retry_count = 0  # Reset retry counter on successful tool execution

            # Inject result into conversation history
            self.messages.append({"role": "user", "content": f"<tool_response>\n{tool_result}\n</tool_response>"})

    def handle_skill_command(self, args: str):
        """Handle /skill subcommands."""
        parts = args.strip().split(maxsplit=1)
        if not parts:
            console.print(self.skill_manager.list_skills())
            return

        subcmd = parts[0].lower()
        arg = parts[1] if len(parts) > 1 else ""

        if subcmd == "install" and arg:
            result = self.skill_manager.install_skill(arg)
            console.print(result)
            self._rebuild_system_prompt()
        elif subcmd == "remove" and arg:
            result = self.skill_manager.remove_skill(arg)
            console.print(result)
            self._rebuild_system_prompt()
        elif subcmd == "create" and arg:
            result = self.skill_manager.create_skill(arg)
            console.print(result)
            self._rebuild_system_prompt()
        elif subcmd == "info" and arg:
            panel = self.skill_manager.get_skill_info(arg)
            if panel:
                console.print(panel)
            else:
                console.print(f"[error]Skill '{arg}' nie znaleziony lub brak SKILL.md.[/error]")
        elif subcmd == "toggle" and arg:
            result = self.skill_manager.toggle_skill(arg)
            console.print(result)
            self._rebuild_system_prompt()
        else:
            console.print(f"[warning]Użycie: /skill install|remove|create|info|toggle <name|path|url>[/warning]")

    async def run(self):
        console.clear()

        connected, msg = await self.ollama.check_connection()
        active_skills = len([s for s in self.skill_manager.registry.get("skills", {}).values() if s.get("enabled")])
        render_header(
            auto_mode=self.auto_mode,
            workspace=self.workspace_root,
            skills_count=active_skills
        )

        if not connected:
            console.print(Panel(
                msg,
                title=f"[{COLORS['red']}]Błąd Połączenia z Ollama[/]",
                border_style=COLORS['red'],
                box=box.ROUNDED
            ))
            console.print(f"[dim {COLORS['gray']}]Naciśnij Enter po uruchomieniu usługi, aby ponowić próbę...[/]")
            try:
                await asyncio.to_thread(input)
                return await self.run()
            except KeyboardInterrupt:
                sys.exit(1)

        console.print()
        prompt_formatted = HTML(
            f'<bold fg="{COLORS["blue"]}">╭─[ 🎯 Podaj Cel / Zadanie dla Agenta Antigravity ]</bold>\n'
            f'<bold fg="{COLORS["cyan"]}">╰─❯ </bold>'
        )

        while True:
            try:
                user_input = await self.session.prompt_async(prompt_formatted)

                if not user_input.strip():
                    continue

                cmd = user_input.strip()

                # ── Slash Commands ──
                if cmd in ["/exit", "/quit"]:
                    # Auto-save before exit
                    if len(self.messages) > 1:
                        self.session_manager.save_session(self.messages)
                    console.print(f"\n[bold {COLORS['blue']}]Do widzenia! 👋[/]\n")
                    sys.exit(0)

                elif cmd == "/clear":
                    console.clear()
                    render_header(
                        auto_mode=self.auto_mode,
                        workspace=self.workspace_root,
                        skills_count=active_skills
                    )
                    continue

                elif cmd == "/reset":
                    self.messages = []
                    self._rebuild_system_prompt()
                    self.plan_tracker = PlanTracker()
                    console.print(f"\n[success]✓ Stan pamięci i planu agenta został zresetowany.[/success]\n")
                    continue

                elif cmd == "/auto":
                    self.auto_mode = not self.auto_mode
                    console.print(f"\n[info]Zmieniono tryb na: {'AUTO-PILOT' if self.auto_mode else 'SAFE-STEP'}[/info]\n")
                    continue

                elif cmd == "/help":
                    render_help()
                    continue

                elif cmd == "/skills" or cmd.startswith("/skills "):
                    # Parse /skills [query] [page] [source:X]
                    args = cmd[7:].strip().split() if len(cmd) > 7 else []
                    query_filter = ""
                    source_filter = ""
                    page_num = 1
                    for a in args:
                        if a.startswith("source:"):
                            source_filter = a[7:]
                        elif a.isdigit():
                            page_num = int(a)
                        else:
                            query_filter = a
                    console.print(self.skill_manager.list_skills(
                        filter_source=source_filter,
                        filter_query=query_filter,
                        page=page_num,
                    ))
                    continue

                elif cmd.startswith("/skill "):
                    self.handle_skill_command(cmd[7:])
                    continue

                elif cmd.startswith("/save"):
                    name = cmd[5:].strip() or None
                    result = self.session_manager.save_session(self.messages, name)
                    console.print(result)
                    continue

                elif cmd.startswith("/load "):
                    name = cmd[6:].strip()
                    messages, result = self.session_manager.load_session(name)
                    console.print(result)
                    if messages:
                        self.messages = messages
                        self._rebuild_system_prompt()
                    continue

                elif cmd == "/sessions":
                    console.print(self.session_manager.list_sessions())
                    continue

                elif cmd == "/workspace":
                    info = self.workspace_info
                    ws_table = Table(box=box.ROUNDED, border_style=COLORS['gray'], expand=True)
                    ws_table.add_column("Parametr", style=f"bold {COLORS['purple']}")
                    ws_table.add_column("Wartość", style="white")
                    ws_table.add_row("Root", info.get("root", "?"))
                    ws_table.add_row("Typ projektu", info.get("type", "generic"))
                    ws_table.add_row("VCS", info.get("vcs", "brak"))
                    ws_table.add_row("Markery", ", ".join(info.get("markers", [])) or "brak")
                    console.print(Panel(
                        ws_table,
                        title=f"[bold {COLORS['blue']}]📂 Workspace[/]",
                        border_style=COLORS['blue'],
                        box=box.ROUNDED,
                    ))
                    continue

                # ── Task Execution ──
                await self.run_task_loop(user_input)

            except KeyboardInterrupt:
                console.print(f"\n[dim {COLORS['gray']}](Użyj /exit lub Ctrl+D aby wyjść)[/]\n")
                continue
            except EOFError:
                if len(self.messages) > 1:
                    self.session_manager.save_session(self.messages)
                console.print(f"\n[bold {COLORS['blue']}]Do widzenia! 👋[/]\n")
                break


# ==============================================================================
# ENTRY POINT
# ==============================================================================
if __name__ == "__main__":
    try:
        app = AntigravityGemmaAgentApp()
        asyncio.run(app.run())
    except KeyboardInterrupt:
        sys.exit(0)
