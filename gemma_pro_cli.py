#!/usr/bin/env python3
"""
Gemma 4 Pro CLI - Tokyo Night / Lazygit Style Terminal UI Agent
Senior TUI/CLI Design Engineer & Python Performance Specialist Edition.

Features:
- Tokyo Night Palette (#7aa2f7, #7dcfff, #9ece6a, #bb9af7, #565f89)
- Async Ollama Streaming with 32k context window (num_ctx: 32768, num_predict: -1)
- Deep Parallel Web Scraping (DDGS + Async HTML extraction)
- Precision Telemetry Footer (TTFT ms, tok/s, Token count, Sources)
- 24 FPS Zero-Jitter Live UI Render Loop
- Graceful Ctrl+C stream interruption
"""

import sys
import os
from pathlib import Path

# Auto-activate project virtualenv if executed with system Python
_venv_py = Path(__file__).parent / "venv" / "bin" / "python3"
if _venv_py.exists() and sys.executable != str(_venv_py.resolve()):
    os.execv(str(_venv_py), [str(_venv_py)] + sys.argv)

import re
import time
import json
import asyncio
import warnings
from typing import List, Dict, AsyncGenerator, Tuple, Optional

# Suppress package renaming runtime warnings in TUI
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
# CONFIGURATION & TOKYO NIGHT PALETTE
# ==============================================================================
MODEL = "gemma4:12b"
OLLAMA_HOST = "http://localhost:11434"
NUM_CTX = 32768         # Extended 32k context window
NUM_PREDICT = -1        # Unlimited token output
MAX_SEARCH_RESULTS = 4
SCRAPE_TIMEOUT = 4.0
HISTORY_FILE = os.path.expanduser("~/.gemma_pro_history")

SYSTEM_PROMPT = (
    "Jesteś ekspertowym, wybitnym inżynierem oprogramowania i wydajności systemowej (Senior TUI/CLI Engineer & Systems Architect). "
    "Dostarczaj wyczerpujące, niezwykle dokładne i surowe analizy, kod źródłowy, architekturę oraz skrypty w formacie Markdown. "
    "Nie stosuj żadnych obcięć tekstu, skrótów myślowych ani sztucznych limitów wyjścia. "
    "Jeśli podano sekcję <web_search_results>, przeanalizuj treść stron i zawsze cytuj źródła jako [Source: URL]."
)

# Tokyo Night Theme Tokens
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
# ASYNC TELEMETRY & OLLAMA CLIENT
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
        """Pre-flight connection validation."""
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
        """Zero-latency async stream using 32k context buffer."""
        url = f"{self.host}/api/chat"
        payload = {
            "model": self.model,
            "messages": messages,
            "stream": True,
            "options": {
                "num_ctx": NUM_CTX,
                "num_predict": NUM_PREDICT,
                "temperature": 0.6,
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
# ASYNC DEEP WEB SCRAPER & ROUTER
# ==============================================================================
class AsyncWebScraper:
    """Async DuckDuckGo search & deep HTML extraction engine."""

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
        """Fetch Google Search & HTML results without API key."""
        results = []
        try:
            # 1. Try googlesearch-python if installed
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
                        "snippet": "Google Search Index Result"
                    })
                if results:
                    return results
            except Exception:
                pass

            # 2. Fallback to HTML Search Scraping
            headers = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36"}
            async with httpx.AsyncClient(timeout=SCRAPE_TIMEOUT, headers=headers, follow_redirects=True) as client:
                resp = await client.get(f"https://html.duckduckgo.com/html/?q={query}")
                if resp.status_code == 200 and HAS_BS4:
                    soup = BeautifulSoup(resp.text, "html.parser")
                    for result in soup.find_all("div", class_="result", limit=max_results):
                        title_a = result.find("a", class_="result__a")
                        snippet_a = result.find("a", class_="result__snippet")
                        if title_a and title_a.get("href"):
                            href = title_a["href"]
                            # Clean tracking redirect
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

        # Run DDG search + Google/HTML search concurrently
        ddg_task = loop.run_in_executor(None, _ddg_call)
        google_task = cls._google_search(query, max_results=3)

        ddg_res, google_res = await asyncio.gather(
            ddg_task, google_task, return_exceptions=True
        )

        raw_results = []
        if isinstance(ddg_res, list):
            raw_results.extend(ddg_res)
        if isinstance(google_res, list):
            raw_results.extend(google_res)

        if not raw_results:
            return []

        # Deduplicate results by URL
        seen_urls = set()
        unique_results = []
        for r in raw_results:
            url = r.get("href", r.get("url", r.get("link", "")))
            if url and url not in seen_urls:
                seen_urls.add(url)
                unique_results.append(r)

        # Truncate to top max_results + 2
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

class QueryRouter:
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
# TOKYO NIGHT TUI COMPONENTS
# ==============================================================================
def render_header(ollama_status: str = "Online"):
    """Centered Tokyo Night header panel inspired by Lazygit / Claude Code."""
    status_badge = "[bold #9ece6a]● Online[/bold #9ece6a]" if ollama_status == "Online" else "[bold #f7768e]● Offline[/bold #f7768e]"
    
    title = Text("✦ GEMMA 4 PRO CLI AGENT ✦", style="bold #7aa2f7")
    
    badge_row = (
        f"{status_badge}  │  "
        f"[bold #7dcfff]🧠 Model:[/bold #7dcfff] [white]{MODEL}[/white]  │  "
        f"[bold #bb9af7]⚙️ Context:[/bold #bb9af7] [white]32k Window[/white]  │  "
        f"[bold #e0af68]🌐 Grounding:[/bold #e0af68] [white]Google + DDG + Forums[/white]"
    )
    
    content = Align.center(Text.from_markup(f"{badge_row}"))

    panel = Panel(
        content,
        title=title,
        title_align="center",
        subtitle="[dim #565f89]Wpisz [bold #7dcfff]/help[/bold #7dcfff] dla komend │ [bold #f7768e]Ctrl+C[/bold #f7768e] anuluje generowanie[/dim #565f89]",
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
    
    table.add_row("/search <zapytanie>", "Slash Command", "Wymusza głębokie przeszukanie i parsowanie treści ze stron")
    table.add_row("/reset", "Slash Command", "Resetuje pamięć konwersacji i czyści bufor 32k")
    table.add_row("/clear", "Slash Command", "Czyszczenie terminala i odświeżenie nagłówka")
    table.add_row("/help", "Slash Command", "Wyświetla centrum pomocy")
    table.add_row("/exit /quit", "Slash Command", "Zamknięcie programu")
    table.add_row("Alt + Enter", "Skrót TUI", "Wstawienie nowej linii w prompcie (tryb wielowierszowy)")
    table.add_row("Ctrl + C", "Skrót TUI", "Natychmiastowe przerwanie generatora bez zamykania CLI")

    console.print(Panel(table, title="[bold #7dcfff]📚 Centrum Pomocy Gemma 4 Pro[/bold #7dcfff]", border_style="#7aa2f7", box=box.ROUNDED, padding=(0, 1)))

def render_user_card(content: str):
    """Renders user message in Tokyo Night emerald card."""
    panel = Panel(
        Text(content, style="bold #ffffff"),
        title="[bold #9ece6a]💬 Ty (Użytkownik)[/bold #9ece6a]",
        title_align="left",
        border_style="#9ece6a",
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
        formatted += f"    Snippet: {res['snippet']}\n"
        if res.get("deep_text"):
            formatted += f"    Treść Strony: {res['deep_text']}\n"
        formatted += "----------------------------------------\n"
    formatted += "</web_search_results>\n"
    return formatted

def render_sources_card(query: str, results: List[Dict[str, str]]):
    """Renders Tokyo Night sources card with parsing badges."""
    table = Table.grid(padding=(0, 1))
    table.add_column(style="bold #e0af68", width=4)
    table.add_column(style="white", ratio=1)
    table.add_column(style="dim #565f89", justify="right")

    for i, r in enumerate(results, 1):
        url = r.get("url", "")
        domain = url.split("//")[-1].split("/")[0] if "//" in url else url
        badge = "[bold #9ece6a]✓ Parsed[/bold #9ece6a]" if r.get("deep_text") else "[dim]Snippet[/dim]"
        table.add_row(f"[{i}]", r["title"][:65], f"{domain} ({badge})")

    panel = Panel(
        table,
        title=f"[bold #e0af68]🌐 Źródła z sieci (Google + DuckDuckGo + Forums) dla: [italic]{query}[/italic][/bold #e0af68]",
        title_align="left",
        border_style="#e0af68",
        box=box.ROUNDED,
        padding=(0, 1)
    )
    console.print(panel)

def create_response_panel(content: str, metrics: GenerationMetrics, is_final: bool = False, sources_count: int = 0) -> Panel:
    md = Markdown(content if content.strip() else "...", code_theme="dracula")
    
    if is_final:
        ttft_str = f"{metrics.ttft_ms:.0f}ms" if metrics.ttft_ms else "N/A"
        tok_s_str = f"{metrics.tokens_per_sec:.1f}"
        formatted_tokens = f"{metrics.token_count:,}"
        subtitle = (
            f"[bold #7dcfff]⏱️ TTFT: {ttft_str}[/bold #7dcfff]  │  "
            f"[bold #9ece6a]⚡ Prędkość: {tok_s_str} tok/s[/bold #9ece6a]  │  "
            f"[bold #e0af68]🌐 Źródła: {sources_count}[/bold #e0af68]  │  "
            f"[bold #bb9af7]🏷️ Tokeny: {formatted_tokens}[/bold #bb9af7]"
        )
        border_color = "#7aa2f7"
    else:
        ttft_str = f"{metrics.ttft_ms:.0f}ms" if metrics.ttft_ms else "oczekiwanie..."
        subtitle = f"[bold #7dcfff]⠋ Strumieniowanie | TTFT: {ttft_str} | Tokeny: {metrics.token_count:,} (Ctrl+C przerwij)[/bold #7dcfff]"
        border_color = "#bb9af7"

    return Panel(
        md,
        title="[bold #7aa2f7] ✦ Gemma 4 Pro [/bold #7aa2f7] [dim #565f89](32k Context)[/dim #565f89]",
        title_align="left",
        subtitle=subtitle,
        subtitle_align="right",
        border_style=border_color,
        box=box.ROUNDED,
        padding=(1, 2)
    )

# ==============================================================================
# MAIN TUI APPLICATION
# ==============================================================================
class GemmaProApp:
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

    def prune_history(self):
        """Prune turns to keep system prompt + recent 20 turns within 32k context."""
        if len(self.messages) > 41:
            system = self.messages[0]
            recent = self.messages[-40:]
            self.messages = [system] + recent

    async def handle_command(self, user_input: str) -> bool:
        cmd = user_input.strip()
        
        if cmd in ["/exit", "/quit"]:
            console.print("\n[bold #7aa2f7]👋 Zamknięcie programu Gemma 4 Pro CLI. Do widzenia![/bold #7aa2f7]\n")
            sys.exit(0)
            
        elif cmd == "/clear":
            console.clear()
            render_header()
            return True
            
        elif cmd == "/reset":
            self.messages = [{"role": "system", "content": SYSTEM_PROMPT}]
            console.print("\n[success]✓ Pamięć konwersacji (bufor 32k) została zresetowana.[/success]\n")
            return True
            
        elif cmd == "/help":
            console.print()
            render_help()
            console.print()
            return True
            
        elif cmd.startswith("/search"):
            query = cmd[7:].strip()
            if not query:
                console.print("[warning]Użycie: /search <twój temat>[/warning]")
                return True
            await self.process_query(query, force_search=True)
            return True

        return False

    async def process_query(self, user_input: str, force_search: bool = False):
        console.print()
        render_user_card(user_input)
        
        search_results = []
        needs_web = force_search or QueryRouter.needs_search(user_input)

        if needs_web:
            with console.status("[bold #e0af68]🔍 Przeszukiwanie i głębokie parsowanie treści...[/bold #e0af68]", spinner="dots"):
                search_results = await AsyncWebScraper.deep_search(user_input)
                
            if search_results:
                render_sources_card(user_input, search_results)
                search_context = format_search_results_for_prompt(search_results)
                prompt_content = f"{search_context}\nPytanie użytkownika: {user_input}"
            else:
                prompt_content = user_input
        else:
            prompt_content = user_input

        self.messages.append({"role": "user", "content": prompt_content})
        self.prune_history()

        metrics = GenerationMetrics()
        full_response = ""
        interrupted = False
        
        try:
            # 24 FPS zero-jitter rendering
            with Live(create_response_panel("", metrics, is_final=False), console=console, refresh_per_second=24) as live:
                async for chunk in self.ollama.chat_stream(self.messages, metrics):
                    full_response += chunk
                    live.update(create_response_panel(full_response, metrics, is_final=False))
                    
                live.update(create_response_panel(full_response, metrics, is_final=True, sources_count=len(search_results)))
                
        except (asyncio.CancelledError, KeyboardInterrupt):
            interrupted = True
            console.print("\n[warning]⚠️ Strumieniowanie przerwane przez użytkownika (Ctrl+C).[/warning]\n")
        except Exception as e:
            console.print(f"\n[error]❌ Błąd generowania: {str(e)}[/error]\n")
            return

        if not interrupted and full_response:
            self.messages.append({"role": "assistant", "content": full_response})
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
        
        prompt_formatted = HTML('<bold fg="#7aa2f7">╭─[ 💬 Pytanie ]</bold>\n<bold fg="#7dcfff">╰─❯ </bold>')

        while True:
            try:
                user_input = await self.session.prompt_async(prompt_formatted)
                
                if not user_input.strip():
                    continue

                if await self.handle_command(user_input):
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
        app = GemmaProApp()
        asyncio.run(app.run())
    except KeyboardInterrupt:
        sys.exit(0)
