#!/usr/bin/env python3
"""
Gemma 4 CLI - Ultra-modern, premium openSUSE Tumbleweed CLI assistant
integrating local Ollama (gemma4:12b) with real-time DuckDuckGo web search.

Aesthetic inspired by Claude Code & Gemini CLI.
"""

import sys
import os
from pathlib import Path

# Auto-activate project virtualenv if executed with another Python. Compare environments (sys.prefix), not
# executables: venv/bin/python3 is a symlink to the system Python, so comparing resolved paths re-executed forever.
_venv_dir = Path(__file__).parent / "venv"
_venv_py = _venv_dir / "bin" / "python3"
if _venv_py.exists() and Path(sys.prefix).resolve() != _venv_dir.resolve() and sys.argv[0].endswith("gemma_cli.py"):
    os.execv(str(_venv_py), [str(_venv_py)] + sys.argv)

import re
import json
import warnings
from typing import Any, List, Dict, Generator, Optional, Tuple

# Suppress package renaming runtime warnings in TUI
warnings.filterwarnings("ignore")

import httpx

import importlib

def _load_ddgs() -> Optional[Any]:
    """DDGS class from duckduckgo_search (older name) or ddgs (current), whichever is installed."""
    for name in ("duckduckgo_search", "ddgs"):
        try:
            return getattr(importlib.import_module(name), "DDGS", None)
        except ImportError:
            continue
    return None


DDGS: Optional[Any] = _load_ddgs()

from rich import box
from rich.console import Console
from rich.panel import Panel
from rich.markdown import Markdown
from rich.live import Live
from rich.text import Text
from rich.theme import Theme
from rich.table import Table

from prompt_toolkit import PromptSession
from prompt_toolkit.history import FileHistory
from prompt_toolkit.auto_suggest import AutoSuggestFromHistory
from prompt_toolkit.completion import WordCompleter
from prompt_toolkit.key_binding import KeyBindings, KeyPressEvent
from prompt_toolkit.styles import Style as PTStyle
from prompt_toolkit.formatted_text import HTML

# ==============================================================================
# CONFIGURATION & CONSTANTS
# ==============================================================================
MODEL = "gemma4:12b"
OLLAMA_HOST = "http://localhost:11434"
MAX_SEARCH_RESULTS = 4
MAX_HISTORY_TURNS = 10
HISTORY_FILE = os.path.expanduser("~/.gemma_cli_history")

SYSTEM_PROMPT = (
    "Jesteś inteligentnym, precyzyjnym i pomocnym asystentem AI zintegrowanym z systemem openSUSE Tumbleweed. "
    "Działasz w zaawansowanym terminalu CLI. Odpowiadaj rzeczowo, zwięźle i estetycznie w formacie Markdown. "
    "Jeśli w kontekście są obecne wyniki <web_search_results>, obowiązkowo uwzględnij je w odpowiedzi "
    "i podaj czytelne odnośniki/cytowania do źródeł w formacie [Źródło: URL]."
)

# Premium Hex Theme
CUSTOM_THEME = Theme({
    "info": "bold #00f5ff",
    "warning": "bold #ffb86c",
    "error": "bold #ff5555",
    "success": "bold #50fa7b",
    "accent": "bold #bd93f9",
    "dim": "dim #6272a4",
    "user_prompt": "bold #50fa7b",
    "banner_border": "#7952b3",
})

console = Console(theme=CUSTOM_THEME)

# ==============================================================================
# OLLAMA CLIENT
# ==============================================================================
class OllamaClient:
    def __init__(self, host: str = OLLAMA_HOST, model: str = MODEL):
        self.host = host.rstrip('/')
        self.model = model

    def check_connection(self) -> Tuple[bool, str]:
        """Check if Ollama server is running and accessible."""
        try:
            res = httpx.get(f"{self.host}/api/tags", timeout=3.0)
            if res.status_code == 200:
                models_data = res.json().get("models", [])
                installed_models = [m.get("name") for m in models_data]
                has_model = any(self.model in m for m in installed_models)
                if not has_model:
                    return True, (
                        f"[warning]⚠️ Ollama działa, ale model '{self.model}' nie został jeszcze pobrany.[/warning]\n"
                        f"Uruchom w osobnym terminalu: [bold info]ollama pull {self.model}[/bold info]"
                    )
                return True, "OK"
            return False, f"Serwer Ollama odpowiedział kodem HTTP {res.status_code}"
        except httpx.ConnectError:
            return False, (
                f"[error]❌ Nie można połączyć się z Ollama pod adresem {self.host}[/error]\n\n"
                "Uruchom usługę na openSUSE Tumbleweed za pomocą:\n"
                "  ▶ [bold info]sudo systemctl start ollama[/bold info]\n"
                "  lub w tle: [bold info]ollama serve[/bold info]"
            )
        except Exception as e:
            return False, f"Błąd połączenia z Ollama: {str(e)}"

    def chat_stream(self, messages: List[Dict[str, str]]) -> Generator[str, None, None]:
        """Stream completion chunks from Ollama API."""
        url = f"{self.host}/api/chat"
        payload = {
            "model": self.model,
            "messages": messages,
            "stream": True,
            "options": {"temperature": 0.6}
        }
        
        with httpx.stream("POST", url, json=payload, timeout=60.0) as response:
            if response.status_code != 200:
                raise RuntimeError(f"Ollama API zwróciło status HTTP {response.status_code}")
            for line in response.iter_lines():
                if line:
                    try:
                        data = json.loads(line)
                        chunk = data.get("message", {}).get("content", "")
                        if chunk:
                            yield chunk
                    except json.JSONDecodeError:
                        continue

# ==============================================================================
# SEARCH ENGINE & ROUTER
# ==============================================================================
class WebSearcher:
    """Wrapper around duckduckgo-search with robust exception handling."""
    
    @staticmethod
    def search(query: str, max_results: int = MAX_SEARCH_RESULTS) -> List[Dict[str, str]]:
        if DDGS is None:
            console.print("[warning]⚠️ Brak pakietu duckduckgo-search. Korzystanie z wiedzy lokalnej.[/warning]")
            return []
        try:
            with DDGS() as ddgs:
                results: List[Dict[str, Any]] = list(ddgs.text(query, max_results=max_results))
                formatted: List[Dict[str, str]] = []
                for r in results:
                    formatted.append({
                        "title": str(r.get("title", "Brak tytułu")),
                        "url": str(r.get("href", r.get("link", ""))),
                        "snippet": str(r.get("body", r.get("snippet", "")))
                    })
                return formatted
        except Exception as e:
            console.print(f"[warning]⚠️ Błąd wyszukiwania DuckDuckGo ({e}). Korzystanie z wiedzy lokalnej.[/warning]")
            return []

class QueryRouter:
    """Heuristic logic to decide when real-time web grounding is needed."""
    
    SEARCH_TRIGGERS = [
        r'\b(dzisiaj|jutro|wczoraj|aktualn[ea]|najnowsz[ea]|pogoda|wiadomoś[ci]|cena|kurs|wynik|mecz|wersja|release)\b',
        r'\b(kto jest|co to jest|ile kosztuje|kiedy|ostatni|aktualny|dzisiejszy)\b',
        r'\b(2025|2026|2027)\b',
        r'\b(openSUSE|Tumbleweed|zypper|kernel|linux)\b.*\b(update|bug|issue|problem|patch)\b',
        r'https?://',
    ]

    @classmethod
    def needs_search(cls, user_input: str) -> bool:
        user_input_lower = user_input.lower().strip()
        if len(user_input_lower) < 6 or user_input_lower in ["cześć", "hej", "siema", "kim jesteś", "pomoc", "help"]:
            return False

        for pattern in cls.SEARCH_TRIGGERS:
            if re.search(pattern, user_input_lower):
                return True
        
        if user_input_lower.endswith('?') and len(user_input_lower.split()) > 3:
            return True
            
        return False

# ==============================================================================
# UI COMPONENTS & DESIGN ENGINE
# ==============================================================================
def render_banner(ollama_status: str = "Online"):
    title_art = (
        "[bold #00f5ff] ✦ GEMMA 4 [/bold #00f5ff]"
        "[bold #ff79c6]AI CLI[/bold #ff79c6]"
    )
    
    status_color = "#50fa7b" if ollama_status == "Online" else "#ff5555"
    
    # Styled System Status Cards (Grid)
    grid = Table.grid(expand=True)
    grid.add_column(justify="left", ratio=1)
    grid.add_column(justify="right", ratio=1)
    
    left_info = (
        f"[bold #bd93f9]🧠 Model:[/bold #bd93f9] [white]{MODEL}[/white]  │  "
        f"[bold #bd93f9]⚡ Host:[/bold #bd93f9] [dim]{OLLAMA_HOST}[/dim] [{status_color}](● {ollama_status})[/{status_color}]"
    )
    right_info = (
        "[bold #ffb86c]🌐 Grounding:[/bold #ffb86c] [white]DDGS Active[/white]  │  "
        "[bold #50fa7b]🦎 OS:[/bold #50fa7b] [white]openSUSE Tumbleweed[/white]"
    )
    grid.add_row(left_info, right_info)

    banner_panel = Panel(
        grid,
        title=f"[bold #ffffff]  {title_art}  [/bold #ffffff]",
        title_align="center",
        subtitle="[dim #6272a4]Wpisz [bold #00f5ff]/help[/bold #00f5ff] dla instrukcji │ [bold #ff5555]Ctrl+C[/bold #ff5555] przerywa odpowiedź[/dim #6272a4]",
        subtitle_align="center",
        border_style="#7952b3",
        box=box.ROUNDED,
        padding=(1, 2)
    )
    console.print(banner_panel)

def render_help():
    table = Table(
        show_header=True,
        header_style="bold #00f5ff",
        border_style="#6272a4",
        box=box.ROUNDED,
        expand=True
    )
    table.add_column("Komenda / Skrót", style="bold #bd93f9", width=24)
    table.add_column("Typ", style="bold #ffb86c", width=12)
    table.add_column("Opis", style="white")
    
    table.add_row("/search <zapytanie>", "Slash Cmd", "Wymusza przeszukanie sieci DuckDuckGo dla podanego hasła")
    table.add_row("/reset", "Slash Cmd", "Czyszczenie historii konwersacji (reset pamięci kontekstu)")
    table.add_row("/clear", "Slash Cmd", "Wyczyszczenie ekranu terminala i przerysowanie banera")
    table.add_row("/help", "Slash Cmd", "Wyświetla niniejszą pomoc")
    table.add_row("/exit /quit", "Slash Cmd", "Zamknięcie aplikacji")
    table.add_row("Alt + Enter", "Skrót CLI", "Wstawienie nowej linii w prompcie (wprowadzanie wielowierszowe)")
    table.add_row("Ctrl + C", "Skrót CLI", "Przerwanie bieżącego strumienia odpowiedzi bez wyłączania CLI")
    table.add_row("Ctrl + D", "Skrót CLI", "Szybkie wyjście z programu")

    console.print(Panel(table, title="[bold #00f5ff]📚 Centrum Pomocy Gemma 4 CLI[/bold #00f5ff]", border_style="#00f5ff", box=box.ROUNDED, padding=(0, 1)))

def render_user_message(content: str):
    """Renders user query in a clean card bubble."""
    panel = Panel(
        Text(content, style="bold #ffffff"),
        title="[bold #50fa7b]💬 Ty (Użytkownik)[/bold #50fa7b]",
        title_align="left",
        border_style="#50fa7b",
        box=box.ROUNDED,
        padding=(0, 2)
    )
    console.print(panel)

def format_search_results_for_prompt(results: List[Dict[str, str]]) -> str:
    if not results:
        return ""
    
    formatted = "<web_search_results>\n"
    for i, res in enumerate(results, 1):
        formatted += f"[{i}] Tytuł: {res['title']}\n"
        formatted += f"    URL: {res['url']}\n"
        formatted += f"    Fragment: {res['snippet']}\n"
        formatted += "----------------------------------------\n"
    formatted += "</web_search_results>\n"
    return formatted

def render_search_summary_card(query: str, results: List[Dict[str, str]]):
    """Renders search results in an elegant box before AI responds."""
    table = Table.grid(padding=(0, 1))
    table.add_column(style="bold #ffb86c", width=4)
    table.add_column(style="white", ratio=1)
    table.add_column(style="dim #6272a4", justify="right")

    for i, r in enumerate(results, 1):
        # Extract domain name for neat display
        url = r.get("url", "")
        domain = url.split("//")[-1].split("/")[0] if "//" in url else url
        table.add_row(f"[{i}]", r["title"][:70], domain)

    panel = Panel(
        table,
        title=f"[bold #ffb86c]🌐 Znalezione źródła w sieci (DuckDuckGo) dla: [italic]{query}[/italic][/bold #ffb86c]",
        title_align="left",
        border_style="#ffb86c",
        box=box.ROUNDED,
        padding=(0, 1)
    )
    console.print(panel)

def create_response_panel(content: str, is_final: bool = False) -> Panel:
    md = Markdown(content if content.strip() else "...", code_theme="dracula")
    
    if is_final:
        subtitle = "[bold #50fa7b]✓ Odpowiedź wygenerowana[/bold #50fa7b]"
        border_color = "#00f5ff"
    else:
        subtitle = "[bold #00f5ff]⠋ Generowanie w toku... [dim #6272a4](Ctrl+C przerwij)[/dim #6272a4][/bold #00f5ff]"
        border_color = "#bd93f9"

    return Panel(
        md,
        title="[bold #00f5ff] ✦ Gemma 4 [/bold #00f5ff] [dim #6272a4](12B)[/dim #6272a4]",
        title_align="left",
        subtitle=subtitle,
        subtitle_align="right",
        border_style=border_color,
        box=box.ROUNDED,
        padding=(1, 2)
    )

# ==============================================================================
# MAIN CLI APPLICATION
# ==============================================================================
class GemmaCLIApp:
    def __init__(self):
        self.ollama = OllamaClient(OLLAMA_HOST, MODEL)
        self.messages: List[Dict[str, str]] = [{"role": "system", "content": SYSTEM_PROMPT}]
        self.session = self._init_prompt_session()

    def _init_prompt_session(self) -> "PromptSession[str]":
        kb = KeyBindings()
        
        # Alt+Enter inserts newline
        @kb.add('escape', 'enter')
        def _(event: KeyPressEvent) -> None:
            event.current_buffer.insert_text('\n')

        completer = WordCompleter(
            ['/search', '/reset', '/clear', '/help', '/exit', '/quit'],
            ignore_case=True
        )

        pt_style = PTStyle.from_dict({
            'prompt': 'bold #50fa7b',
            'symbol': 'bold #00f5ff',
            'completion-menu': 'bg:#282a36 #f8f8f2',
            'completion-menu.completion': 'bg:#282a36 #f8f8f2',
            'completion-menu.completion.current': 'bg:#6272a4 #50fa7b bold',
        })

        return PromptSession(
            history=FileHistory(HISTORY_FILE),
            auto_suggest=AutoSuggestFromHistory(),
            completer=completer,
            key_bindings=kb,
            style=pt_style
        )

    def prune_history(self):
        """Keep system prompt + last N turns to prevent exceeding context window."""
        if len(self.messages) > (MAX_HISTORY_TURNS * 2 + 1):
            system = self.messages[0]
            recent = self.messages[-(MAX_HISTORY_TURNS * 2):]
            self.messages = [system] + recent

    def handle_command(self, user_input: str) -> bool:
        """Handle slash commands. Returns True if handled, False if regular prompt."""
        cmd = user_input.strip()
        
        if cmd in ["/exit", "/quit"]:
            console.print("\n[bold #00f5ff]👋 Dziękujemy za korzystanie z Gemma 4 CLI! Do widzenia.[/bold #00f5ff]\n")
            sys.exit(0)
            
        elif cmd == "/clear":
            console.clear()
            render_banner()
            return True
            
        elif cmd == "/reset":
            self.messages = [{"role": "system", "content": SYSTEM_PROMPT}]
            console.print("\n[success]✓ Pamięć konwersacji została zresetowana.[/success]\n")
            return True
            
        elif cmd == "/help":
            console.print()
            render_help()
            console.print()
            return True
            
        elif cmd.startswith("/search"):
            query = cmd[7:].strip()
            if not query:
                console.print("[warning]Użycie: /search <twój temat/pytanie>[/warning]")
                return True
            self.process_query(query, force_search=True)
            return True

        return False

    def process_query(self, user_input: str, force_search: bool = False):
        console.print()
        render_user_message(user_input)
        
        search_results = []
        needs_web = force_search or QueryRouter.needs_search(user_input)

        if needs_web:
            with console.status("[bold #ffb86c]🌐 Przeszukiwanie sieci DuckDuckGo...[/bold #ffb86c]", spinner="earth"):
                search_results = WebSearcher.search(user_input)
                
            if search_results:
                render_search_summary_card(user_input, search_results)
                search_context = format_search_results_for_prompt(search_results)
                prompt_content = f"{search_context}\nPytanie użytkownika: {user_input}"
            else:
                prompt_content = user_input
        else:
            prompt_content = user_input

        # Save turn to history
        self.messages.append({"role": "user", "content": prompt_content})
        self.prune_history()

        # Stream response
        full_response = ""
        interrupted = False
        
        try:
            with Live(create_response_panel("", is_final=False), console=console, refresh_per_second=14) as live:
                for chunk in self.ollama.chat_stream(self.messages):
                    full_response += chunk
                    live.update(create_response_panel(full_response, is_final=False))
                    
                live.update(create_response_panel(full_response, is_final=True))
                
        except KeyboardInterrupt:
            interrupted = True
            console.print("\n[warning]⚠️ Strumieniowanie przerwanie przez użytkownika (Ctrl+C).[/warning]\n")
        except Exception as e:
            console.print(f"\n[error]❌ Błąd generowania: {str(e)}[/error]\n")
            return

        if not interrupted and full_response:
            self.messages.append({"role": "assistant", "content": full_response})
            console.print()

    def run(self) -> None:
        console.clear()
        
        # Pre-flight check
        connected, msg = self.ollama.check_connection()
        render_banner(ollama_status="Online" if connected else "Offline")
        
        if not connected:
            console.print(Panel(msg, title="[red]Błąd Połączenia z Ollama[/red]", border_style="red", box=box.ROUNDED))
            console.print("[dim #6272a4]Naciśnij Enter po uruchomieniu usługi, aby ponowić próbę...[/dim #6272a4]")
            try:
                input()
                self.run()
                return
            except KeyboardInterrupt:
                sys.exit(1)

        if "nie został jeszcze pobrany" in msg:
            console.print(Panel(msg, title="[yellow]Brak Wymaganego Modelu[/yellow]", border_style="yellow", box=box.ROUNDED))

        console.print()
        
        prompt_formatted = HTML('<bold fg="#00f5ff">╭─[ 💬 Pytanie ]</bold>\n<bold fg="#00f5ff">╰─❯ </bold>')

        while True:
            try:
                user_input = self.session.prompt(prompt_formatted)
                
                if not user_input.strip():
                    continue

                if self.handle_command(user_input):
                    continue

                self.process_query(user_input)

            except KeyboardInterrupt:
                # Ctrl+C at prompt line clears buffer cleanly
                console.print("\n[dim #6272a4](Użyj /exit lub Ctrl+D aby wyjść)[/dim #6272a4]\n")
                continue
            except EOFError:
                console.print("\n[bold #00f5ff]Do widzenia![/bold #00f5ff]\n")
                break

# ==============================================================================
# ENTRY POINT
# ==============================================================================
if __name__ == "__main__":
    app = GemmaCLIApp()
    app.run()
