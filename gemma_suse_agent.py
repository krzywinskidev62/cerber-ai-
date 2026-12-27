#!/usr/bin/env python3
"""
Gemma 4 openSUSE Autonomous Agent - Senior Systems Engineer & DevOps Edition
Autonomous system management CLI for openSUSE Tumbleweed with Human-in-the-Loop (HITL) security.

Features:
- Zypper & Flatpak package management (zypper dup, search, install, remove, repos)
- Systemd service control & diagnostics (systemctl status/start/stop/restart)
- Storage & Btrfs snapshot monitoring (btrfs, snapper list, df, free)
- File searching & dotfile/config inspection
- HITL Security Panel with [y/N/e] authorization for mutating commands
- Hybrid Google + DDG + Forum Web Search Grounding
- Tokyo Night TUI with 32k context window and real-time telemetry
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
import asyncio
import warnings
from typing import List, Dict, AsyncGenerator, Tuple, Optional

# Suppress runtime package warnings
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
NUM_CTX = 32768         # 32k context buffer
NUM_PREDICT = -1        # Unlimited output
MAX_SEARCH_RESULTS = 4
SCRAPE_TIMEOUT = 4.0
HISTORY_FILE = os.path.expanduser("~/.gemma_suse_history")

SYSTEM_PROMPT = (
    "Jesteś autonomicznym inżynierem systemowym DevOps dla openSUSE Tumbleweed (Senior Linux Systems Engineer). "
    "Posiadasz możliwość wywoływania narzędzi systemowych oraz przeszukiwania sieci za pomocą struktur <tool_call>.\n\n"
    "Dostępne narzędzia:\n"
    "1. Wykonanie komendy w terminalu Linux:\n"
    "<tool_call>\n"
    "{\n"
    '  "name": "exec_cmd",\n'
    '  "command": "sudo zypper dup --no-confirm",\n'
    '  "reason": "Aktualizacja pakietów systemowych openSUSE Tumbleweed"\n'
    "}\n"
    "</tool_call>\n\n"
    "2. Przeszukiwanie sieci (Google + DDG + Fora):\n"
    "<tool_call>\n"
    "{\n"
    '  "name": "web_search",\n'
    '  "query": "openSUSE Tumbleweed zypper dup issue 2026"\n'
    "}\n"
    "</tool_call>\n\n"
    "Zasady:\n"
    "- Jeśli potrzebujesz informacji z systemu (np. status usługi, pakiety, pliki, migawki snapper, obciążenie btrfs), wywołaj odpowiednią komendę `exec_cmd`.\n"
    "- Zawsze podawaj powód wywołania w polu 'reason'.\n"
    "- Odpowiadaj zwięźle, czytelnie w języku polskim w formacie Markdown."
)

CUSTOM_THEME = Theme({
    "info": "bold #7dcfff",
    "warning": "bold #e0af68",
    "error": "bold #f7768e",
    "success": "bold #9ece6a",
    "accent": "bold #bb9af7",
    "dim": "dim #565f89",
    "primary": "bold #7aa2f7",
})

console = Console(theme=CUSTOM_THEME)

# ==============================================================================
# SYSTEM TOOL ENGINE & SAFETY CLASSIFIER
# ==============================================================================
class SystemToolEngine:
    """Classifier and async executor for openSUSE system commands."""

    # Commands that only inspect system state and don't modify data
    SAFE_READONLY_PATTERNS = [
        r'^\s*(systemctl\s+status|systemctl\s+is-active|systemctl\s+is-enabled)\b',
        r'^\s*(zypper\s+(search|se|info|if|lr|lsr))\b',
        r'^\s*(flatpak\s+search|flatpak\s+list)\b',
        r'^\s*(snapper\s+(list|status|diff))\b',
        r'^\s*(btrfs\s+(filesystem|subvolume\s+list|df))\b',
        r'^\s*(df|free|uptime|top\s+-b|lscpu|lsblk|uname|hostnamectl|cat|head|tail|grep|find|fd|locate|ls|dir)\b',
    ]

    @classmethod
    def is_read_only(cls, command: str) -> bool:
        cmd = command.strip()
        # Reject piping to shell or dangerous chaining if marked read-only
        if any(char in cmd for char in [';', '&&', '||', '|', '>']):
            if "sudo" in cmd or "rm" in cmd or "zypper in" in cmd or "zypper dup" in cmd:
                return False
        
        for pattern in cls.SAFE_READONLY_PATTERNS:
            if re.search(pattern, cmd, re.IGNORECASE):
                return True
        return False

    @classmethod
    def get_risk_level(cls, command: str) -> Tuple[str, str]:
        cmd = command.strip().lower()
        if "zypper dup" in cmd or "rm -rf" in cmd or "mkfs" in cmd or "dd " in cmd:
            return "HIGH", "Modyfikacja lub aktualizacja krytycznych pakietów/plików systemowych"
        elif "zypper in" in cmd or "zypper rm" in cmd or "flatpak install" in cmd or "systemctl stop" in cmd or "systemctl restart" in cmd:
            return "MEDIUM", "Instalacja/usuwanie pakietów lub zmiana stanu usług"
        elif "sudo" in cmd or "chmod" in cmd or "chown" in cmd:
            return "MEDIUM", "Wykonywanie polecenia z uprawnieniami administratora (root)"
        return "LOW", "Standardowe zapytanie lub odczyt danych systemowych"

    @classmethod
    async def execute_command(cls, command: str) -> Tuple[int, str, str]:
        """Asynchronously executes a shell command and captures stdout/stderr."""
        try:
            process = await asyncio.create_subprocess_shell(
                command,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE
            )
            stdout_bytes, stderr_bytes = await process.communicate()
            stdout = stdout_bytes.decode('utf-8', errors='replace').strip()
            stderr = stderr_bytes.decode('utf-8', errors='replace').strip()
            return process.returncode or 0, stdout, stderr
        except Exception as e:
            return 1, "", f"Błąd wykonania subprocess: {str(e)}"

# ==============================================================================
# HITL HUMAN-IN-THE-LOOP AUTHORIZER
# ==============================================================================
class HITLAuthorizer:
    """Interactive authorization panel for system commands."""

    @classmethod
    def request_authorization(cls, command: str, reason: str) -> Tuple[bool, str]:
        risk_level, risk_desc = SystemToolEngine.get_risk_level(command)
        
        risk_style = "bold #f7768e" if risk_level == "HIGH" else "bold #e0af68"
        
        grid = Table.grid(padding=(0, 1))
        grid.add_column(style="bold #7dcfff", width=14)
        grid.add_column(style="white")
        
        grid.add_row("Polecenie:", f"[bold #9ece6a]{command}[/bold #9ece6a]")
        grid.add_row("Cel / Powód:", reason or "Nadzór nad systemem openSUSE")
        grid.add_row("Poziom ryzyka:", f"[{risk_style}][{risk_level}][/{risk_style}] {risk_desc}")

        panel = Panel(
            grid,
            title="[bold #f7768e]🛡️ Wymagana Autoryzacja Polecenia Systemowego (Human-In-The-Loop)[/bold #f7768e]",
            title_align="left",
            border_style="#f7768e",
            box=box.ROUNDED,
            padding=(0, 1)
        )
        console.print(panel)
        
        console.print("[bold #7dcfff]Wykonać polecenie?[/bold #7dcfff] [bold #9ece6a][y][/bold #9ece6a] Tak │ [bold #f7768e][N][/bold #f7768e] Nie │ [bold #e0af68][e][/bold #e0af68] Edytuj: ", end="")
        try:
            choice = input().strip().lower()
            if choice in ['y', 'yes', 'tak', 't']:
                return True, command
            elif choice in ['e', 'edytuj', 'edit']:
                console.print("[bold #e0af68]Wpisz zmodyfikowane polecenie:[/bold #e0af68] ", end="")
                edited_cmd = input().strip()
                if edited_cmd:
                    return True, edited_cmd
                return False, command
            else:
                return False, command
        except (KeyboardInterrupt, EOFError):
            return False, command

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
                "temperature": 0.5,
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
# ASYNC HYBRID WEB SCRAPER
# ==============================================================================
class AsyncWebScraper:
    @staticmethod
    def _clean_html(html_content: str) -> str:
        if HAS_TRAFILATURA:
            extracted = trafilatura.extract(html_content, include_links=False, include_comments=False)
            if extracted:
                return extracted[:1800]

        if HAS_BS4:
            soup = BeautifulSoup(html_content, "html.parser")
            for element in soup(["script", "style", "nav", "footer", "header", "aside"]):
                element.decompose()
            text = soup.get_text(separator=" ", strip=True)
            return re.sub(r'\s+', ' ', text)[:1800]

        clean = re.sub(r'<script.*?>.*?</script>', '', html_content, flags=re.DOTALL)
        clean = re.sub(r'<style.*?>.*?</style>', '', clean, flags=re.DOTALL)
        clean = re.sub(r'<.*?>', ' ', clean)
        return re.sub(r'\s+', ' ', clean)[:1800]

    @classmethod
    async def _fetch_page_text(cls, client: httpx.AsyncClient, url: str) -> str:
        try:
            headers = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36"}
            response = await client.get(url, headers=headers, timeout=SCRAPE_TIMEOUT, follow_redirects=True)
            if response.status_code == 200:
                return cls._clean_html(response.text)
        except Exception:
            pass
        return ""

    @classmethod
    async def _google_search(cls, query: str, max_results: int = 3) -> List[Dict[str, str]]:
        results = []
        try:
            try:
                _gs_mod = importlib.import_module("googlesearch")
                gsearch = getattr(_gs_mod, "search")
                urls = await asyncio.get_running_loop().run_in_executor(
                    None, lambda: list(gsearch(query, num_results=max_results, lang="pl"))
                )
                for url in urls:
                    results.append({
                        "title": f"Google Result: {url.split('//')[-1].split('/')[0]}",
                        "url": url,
                        "snippet": "Google Search Result"
                    })
                if results:
                    return results
            except Exception:
                pass

            headers = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36"}
            async with httpx.AsyncClient(timeout=SCRAPE_TIMEOUT, headers=headers, follow_redirects=True) as client:
                resp = await client.get(f"https://html.duckduckgo.com/html/?q={query}")
                if resp.status_code == 200 and HAS_BS4:
                    soup = BeautifulSoup(resp.text, "html.parser")
                    for result in soup.find_all("div", class_="result", limit=max_results):
                        title_a = result.find("a", class_="result__a")
                        snippet_a = result.find("a", class_="result__snippet")
                        if title_a and title_a.get("href"):
                            href = title_a["href"]
                            if "//duckduckgo.com/l/?" in href:
                                match = re.search(r'uddg=(https?%3A%2F%2F[^&]+)', href)
                                if match:
                                    import urllib.parse
                                    href = urllib.parse.unquote(match.group(1))
                            results.append({
                                "title": title_a.get_text(strip=True),
                                "url": href,
                                "snippet": snippet_a.get_text(strip=True) if snippet_a else ""
                            })
        except Exception:
            pass
        return results

    @classmethod
    async def deep_search(cls, query: str, max_results: int = MAX_SEARCH_RESULTS) -> List[Dict[str, str]]:
        loop = asyncio.get_running_loop()
        
        def _ddg_call():
            if DDGS is None:
                return []
            with DDGS() as ddgs:
                return list(ddgs.text(query, max_results=max_results))

        ddg_task = loop.run_in_executor(None, _ddg_call)
        google_task = cls._google_search(query, max_results=3)

        ddg_res, google_res = await asyncio.gather(ddg_task, google_task, return_exceptions=True)

        raw_results = []
        if isinstance(ddg_res, list):
            raw_results.extend(ddg_res)
        if isinstance(google_res, list):
            raw_results.extend(google_res)

        if not raw_results:
            return []

        seen_urls = set()
        unique_results = []
        for r in raw_results:
            url = r.get("href", r.get("url", r.get("link", "")))
            if url and url not in seen_urls:
                seen_urls.add(url)
                unique_results.append(r)

        unique_results = unique_results[:max_results + 2]

        scraped_results = []
        async with httpx.AsyncClient() as client:
            scrape_tasks = [cls._fetch_page_text(client, r.get("href", r.get("url", r.get("link", "")))) for r in unique_results]
            deep_texts = await asyncio.gather(*scrape_tasks)

            for i, r in enumerate(unique_results):
                scraped_results.append({
                    "title": r.get("title", "Bez tytułu"),
                    "url": r.get("href", r.get("url", r.get("link", ""))),
                    "snippet": r.get("body", r.get("snippet", "")),
                    "deep_text": deep_texts[i] if i < len(deep_texts) else ""
                })

        return scraped_results

# ==============================================================================
# TOKYO NIGHT TUI RENDER ENGINE
# ==============================================================================
def render_header(ollama_status: str = "Online"):
    status_badge = "[bold #9ece6a]● Online[/bold #9ece6a]" if ollama_status == "Online" else "[bold #f7768e]● Offline[/bold #f7768e]"
    title = Text("🦎 OPENSUSE TUMBLEWEED DEVOPS AGENT 🦎", style="bold #7aa2f7")
    
    badge_row = (
        f"{status_badge}  │  "
        f"[bold #7dcfff]🧠 Model:[/bold #7dcfff] [white]{MODEL}[/white]  │  "
        f"[bold #bb9af7]⚙️ Tool Engine:[/bold #bb9af7] [white]Zypper/Btrfs/Systemd[/white]  │  "
        f"[bold #e0af68]🛡️ HITL Security:[/bold #e0af68] [white]Active[/white]"
    )
    
    content = Align.center(Text.from_markup(f"{badge_row}"))

    panel = Panel(
        content,
        title=title,
        title_align="center",
        subtitle="[dim #565f89]Wpisz [bold #7dcfff]/help[/bold #7dcfff] dla poleceń │ Autonomiczny nadzór systemowy openSUSE[/dim #565f89]",
        subtitle_align="center",
        border_style="#7aa2f7",
        box=box.ROUNDED,
        padding=(0, 2)
    )
    console.print(panel)

def render_help():
    table = Table(show_header=True, header_style="bold #7dcfff", border_style="#565f89", box=box.ROUNDED, expand=True)
    table.add_column("Komenda / Skrót", style="bold #bb9af7", width=24)
    table.add_column("Kategoria", style="bold #e0af68", width=14)
    table.add_column("Opis", style="white")
    
    table.add_row("Narzędzia Zypper", "Narzędzie SUSE", "Zarządzanie pakietami (zypper dup, search, in, rm, lr)")
    table.add_row("Narzędzia Systemd", "Narzędzie SUSE", "Sterowanie usługami (systemctl status/start/stop/restart)")
    table.add_row("Narzędzia Btrfs/Snapper", "Narzędzie SUSE", "Migawki i monitoring pamięci masowej (snapper, btrfs)")
    table.add_row("/search <zapytanie>", "Slash Command", "Głębokie przeszukiwanie sieci i parsowanie stron")
    table.add_row("/reset", "Slash Command", "Resetuje pamięć konwersacji i bufor narzędzi")
    table.add_row("/clear", "Slash Command", "Czyszczenie ekranu terminala")
    table.add_row("Alt + Enter", "Skrót TUI", "Tryb wielowierszowy prompru")
    table.add_row("Ctrl + C", "Skrót TUI", "Przerwanie strumieniowania / akcji")

    console.print(Panel(table, title="[bold #7dcfff]📚 Centrum Pomocy openSUSE Agent[/bold #7dcfff]", border_style="#7aa2f7", box=box.ROUNDED, padding=(0, 1)))

def render_user_card(content: str):
    panel = Panel(
        Text(content, style="bold #ffffff"),
        title="[bold #9ece6a]💬 Ty (Użytkownik)[/bold #9ece6a]",
        title_align="left",
        border_style="#9ece6a",
        box=box.ROUNDED,
        padding=(0, 2)
    )
    console.print(panel)

def render_tool_output(command: str, exit_code: int, stdout: str, stderr: str):
    """Renders executed tool stdout/stderr cleanly in a collapsible card."""
    status_style = "bold #9ece6a" if exit_code == 0 else "bold #f7768e"
    status_text = f"[{status_style}]Exit Code: {exit_code}[/{status_style}]"
    
    output_text = stdout if stdout else (stderr if stderr else "(Brak wyjścia stdout/stderr)")
    
    # Truncate output if excessively long for clean TUI
    if len(output_text) > 3000:
        output_text = output_text[:3000] + "\n... [Przycięto dłusze wyjście terminala]"

    panel = Panel(
        Text(output_text, style="white"),
        title=f"[bold #7dcfff]💻 Wykonano polecenie:[/bold #7dcfff] [bold #bb9af7]{command}[/bold #bb9af7]",
        title_align="left",
        subtitle=status_text,
        subtitle_align="right",
        border_style="#7aa2f7" if exit_code == 0 else "#f7768e",
        box=box.ROUNDED,
        padding=(0, 1)
    )
    console.print(panel)

def create_response_panel(content: str, metrics: GenerationMetrics, is_final: bool = False) -> Panel:
    md = Markdown(content if content.strip() else "...", code_theme="dracula")
    
    if is_final:
        ttft_str = f"{metrics.ttft_ms:.0f}ms" if metrics.ttft_ms else "N/A"
        tok_s_str = f"{metrics.tokens_per_sec:.1f}"
        subtitle = (
            f"[bold #7dcfff]⏱️ TTFT: {ttft_str}[/bold #7dcfff]  │  "
            f"[bold #9ece6a]⚡ Prędkość: {tok_s_str} tok/s[/bold #9ece6a]  │  "
            f"[bold #bb9af7]🏷️ Tokeny: {metrics.token_count:,}[/bold #bb9af7]"
        )
        border_color = "#7aa2f7"
    else:
        ttft_str = f"{metrics.ttft_ms:.0f}ms" if metrics.ttft_ms else "oczekiwanie..."
        subtitle = f"[bold #7dcfff]⠋ Generowanie | TTFT: {ttft_str} | Tokeny: {metrics.token_count:,} (Ctrl+C przerwij)[/bold #7dcfff]"
        border_color = "#bb9af7"

    return Panel(
        md,
        title="[bold #7aa2f7] ✦ Gemma 4 openSUSE Agent [/bold #7aa2f7]",
        title_align="left",
        subtitle=subtitle,
        subtitle_align="right",
        border_style=border_color,
        box=box.ROUNDED,
        padding=(1, 2)
    )

# ==============================================================================
# MAIN AUTONOMOUS AGENT ENGINE
# ==============================================================================
class GemmaSUSEAgentApp:
    def __init__(self):
        self.ollama = AsyncOllamaClient(OLLAMA_HOST, MODEL)
        self.messages: List[Dict[str, str]] = [{"role": "system", "content": SYSTEM_PROMPT}]
        self.session = self._init_prompt_session()

    def _init_prompt_session(self) -> PromptSession:
        kb = KeyBindings()
        
        @kb.add('escape', 'enter')
        def _(event):
            event.current_buffer.insert_text('\n')

        completer = WordCompleter(
            ['/search', '/reset', '/clear', '/help', '/exit', '/quit'],
            ignore_case=True
        )

        pt_style = PTStyle.from_dict({
            'prompt': 'bold #9ece6a',
            'symbol': 'bold #7dcfff',
            'completion-menu': 'bg:#1a1b26 #c0caf5',
            'completion-menu.completion': 'bg:#1a1b26 #c0caf5',
            'completion-menu.completion.current': 'bg:#414868 #9ece6a bold',
        })

        return PromptSession(
            history=FileHistory(HISTORY_FILE),
            auto_suggest=AutoSuggestFromHistory(),
            completer=completer,
            key_bindings=kb,
            style=pt_style
        )

    def parse_tool_call(self, text: str) -> Optional[Dict]:
        """Extract JSON tool call from model response."""
        match = re.search(r'<tool_call>(.*?)</tool_call>', text, re.DOTALL)
        if match:
            try:
                return json.loads(match.group(1).strip())
            except json.JSONDecodeError:
                pass
        return None

    async def handle_tool_execution(self, tool_data: Dict) -> str:
        tool_name = tool_data.get("name")
        
        if tool_name == "exec_cmd":
            command = tool_data.get("command", "")
            reason = tool_data.get("reason", "Wykonywanie czynności systemowych")
            
            if not command:
                return "<tool_response>Błąd: Brak polecenia do wykonania.</tool_response>"

            is_safe = SystemToolEngine.is_read_only(command)
            
            if is_safe:
                console.print(f"[dim info]⚡ Automatyczne wykonanie polecenia odczytu: {command}[/dim info]")
                approved = True
                exec_cmd = command
            else:
                # HITL authorization required
                approved, exec_cmd = HITLAuthorizer.request_authorization(command, reason)

            if approved:
                with console.status(f"[bold #7dcfff]⚙️ Wykonywanie: {exec_cmd}...[/bold #7dcfff]", spinner="dots"):
                    code, stdout, stderr = await SystemToolEngine.execute_command(exec_cmd)
                
                render_tool_output(exec_cmd, code, stdout, stderr)
                return f"<tool_response>\nExit Code: {code}\nStdout: {stdout}\nStderr: {stderr}\n</tool_response>"
            else:
                console.print("[warning]⚠️ Wykonanie polecenia zostało odrzucone przez użytkownika.[/warning]")
                return "<tool_response>Użytkownik odmówił autoryzacji wykonania tego polecenia.</tool_response>"

        elif tool_name == "web_search":
            query = tool_data.get("query", "")
            if not query:
                return "<tool_response>Błąd: Brak zapytania do wyszukiwarki.</tool_response>"

            with console.status(f"[bold #e0af68]🌐 Wyszukiwanie w sieci: {query}...[/bold #e0af68]", spinner="dots"):
                results = await AsyncWebScraper.deep_search(query)
            
            formatted = "<web_search_results>\n"
            for r in results:
                formatted += f"URL: {r['url']}\nTytuł: {r['title']}\nTreść: {r.get('deep_text', r['snippet'])}\n---\n"
            formatted += "</web_search_results>"
            return f"<tool_response>\n{formatted}\n</tool_response>"

        return "<tool_response>Nieznane narzędzie.</tool_response>"

    async def process_query(self, user_input: str):
        console.print()
        render_user_card(user_input)

        self.messages.append({"role": "user", "content": user_input})
        
        # Main Autonomous Tool Loop
        while True:
            metrics = GenerationMetrics()
            full_response = ""
            interrupted = False
            
            try:
                with Live(create_response_panel("", metrics, is_final=False), console=console, refresh_per_second=24) as live:
                    async for chunk in self.ollama.chat_stream(self.messages, metrics):
                        full_response += chunk
                        live.update(create_response_panel(full_response, metrics, is_final=False))
                        
                    live.update(create_response_panel(full_response, metrics, is_final=True))
                    
            except (asyncio.CancelledError, KeyboardInterrupt):
                interrupted = True
                console.print("\n[warning]⚠️ Generowanie przerwane (Ctrl+C).[/warning]\n")
                break
            except Exception as e:
                console.print(f"\n[error]❌ Błąd generowania: {str(e)}[/error]\n")
                break

            if interrupted or not full_response:
                break

            self.messages.append({"role": "assistant", "content": full_response})

            # Check if model requested tool call
            tool_data = self.parse_tool_call(full_response)
            if tool_data:
                console.print()
                tool_result = await self.handle_tool_execution(tool_data)
                self.messages.append({"role": "user", "content": tool_result})
                console.print("\n[dim info]🧠 Przetwarzanie wyniku narzędzia przez model...[/dim info]")
                # Continue loop to synthesize response after tool execution
                continue
            else:
                # No further tool calls, loop finishes
                break

        console.print()

    async def run(self):
        console.clear()
        
        connected, msg = await self.ollama.check_connection()
        render_header(ollama_status="Online" if connected else "Offline")
        
        if not connected:
            console.print(Panel(msg, title="[red]Błąd Połączenia z Ollama[/red]", border_style="red", box=box.ROUNDED))
            console.print("[dim #565f89]Naciśnij Enter po uruchomieniu usługi, aby ponowić próbę...[/dim #565f89]")
            try:
                await asyncio.to_thread(input)
                return await self.run()
            except KeyboardInterrupt:
                sys.exit(1)

        console.print()
        prompt_formatted = HTML('<bold fg="#7aa2f7">╭─[ 💬 Pytanie / Zlecenie Systemowe ]</bold>\n<bold fg="#7dcfff">╰─❯ </bold>')

        while True:
            try:
                user_input = await self.session.prompt_async(prompt_formatted)
                
                if not user_input.strip():
                    continue

                if user_input.strip() in ["/exit", "/quit"]:
                    console.print("\n[bold #7aa2f7]Do widzenia![/bold #7aa2f7]\n")
                    sys.exit(0)
                elif user_input.strip() == "/clear":
                    console.clear()
                    render_header()
                    continue
                elif user_input.strip() == "/reset":
                    self.messages = [{"role": "system", "content": SYSTEM_PROMPT}]
                    console.print("\n[success]✓ Pamięć konwersacji zresetowana.[/success]\n")
                    continue
                elif user_input.strip() == "/help":
                    render_help()
                    continue

                await self.process_query(user_input)

            except KeyboardInterrupt:
                console.print("\n[dim #565f89](Użyj /exit lub Ctrl+D aby wyjść)[/dim #565f89]\n")
                continue
            except EOFError:
                console.print("\n[bold #7aa2f7]Do widzenia![/bold #7aa2f7]\n")
                break

# ==============================================================================
# ENTRY POINT
# ==============================================================================
if __name__ == "__main__":
    try:
        app = GemmaSUSEAgentApp()
        asyncio.run(app.run())
    except KeyboardInterrupt:
        sys.exit(0)
