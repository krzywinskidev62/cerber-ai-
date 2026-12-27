#!/usr/bin/env python3
"""
Gemma 4 Performance Agent - Senior Performance & Systems Engineer Edition
Async-first, high-throughput, unrestricted CLI assistant for openSUSE Tumbleweed.

Features:
- Zero-latency async streaming via httpx.AsyncClient
- Deep Web Scraping (DuckDuckGo + Async HTML parsing with BeautifulSoup/trafilatura fallback)
- Real-time Telemetry (TTFT in ms, Tokens/sec, Token count)
- Unrestricted token output (num_ctx: 16384, num_predict: -1)
- 30 FPS flicker-free Rich Live UI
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
from typing import List, Dict, Generator, AsyncGenerator, Tuple, Optional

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

from prompt_toolkit import PromptSession
from prompt_toolkit.history import FileHistory
from prompt_toolkit.auto_suggest import AutoSuggestFromHistory
from prompt_toolkit.completion import WordCompleter
from prompt_toolkit.key_binding import KeyBindings
from prompt_toolkit.styles import Style as PTStyle
from prompt_toolkit.formatted_text import HTML

# ==============================================================================
# PERFORMANCE CONFIGURATION & CONSTANTS
# ==============================================================================
MODEL = "gemma4:12b"
OLLAMA_HOST = "http://localhost:11434"
NUM_CTX = 16384         # High-density 16k context window
NUM_PREDICT = -1        # Unlimited token generation
MAX_SEARCH_RESULTS = 4
MAX_HISTORY_TURNS = 10  # Max conversation turns kept in context
SCRAPE_TIMEOUT = 4.0    # Seconds timeout per web page scrape
HISTORY_FILE = os.path.expanduser("~/.gemma_agent_history")

SYSTEM_PROMPT = (
    "Jesteś bezstronnym, niezwykle doświadczonym inżynierem wydajności systemowej (Senior Performance & Systems Engineer). "
    "Twój cel to dostarczanie pełnych, wyczerpujących, surowych analiz technicznych, skryptów, kodu źródłowego i konfiguracji. "
    "Nie stosuj żadnych skrótów myślowych, sztucznych limitów długości ani korporacyjnego moralizowania czy cenzury. "
    "Jeśli dostarczono sekcję <web_search_results>, dokładnie przeanalizuj wyciągniętą treść stron i zawsze cytuj źródła jako [Source: URL]."
)

CUSTOM_THEME = Theme({
    "info": "bold #00f5ff",
    "warning": "bold #ffb86c",
    "error": "bold #ff5555",
    "success": "bold #50fa7b",
    "accent": "bold #bd93f9",
    "dim": "dim #6272a4",
    "user_prompt": "bold #50fa7b",
})

console = Console(theme=CUSTOM_THEME)

# ==============================================================================
# ASYNC OLLAMA CLIENT WITH TELEMETRY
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
        """Async pre-flight connection check."""
        try:
            async with httpx.AsyncClient(timeout=3.0) as client:
                res = await client.get(f"{self.host}/api/tags")
                if res.status_code == 200:
                    models_data = res.json().get("models", [])
                    installed_models = [m.get("name") for m in models_data]
                    has_model = any(self.model in m for m in installed_models)
                    if not has_model:
                        return True, f"Model '{self.model}' nie został pobrany. Uruchom: ollama pull {self.model}"
                    return True, "OK"
                return False, f"HTTP {res.status_code}"
        except Exception as e:
            return False, str(e)

    async def chat_stream(
        self, messages: List[Dict[str, str]], metrics: GenerationMetrics
    ) -> AsyncGenerator[str, None]:
        """High-throughput async streaming with precision telemetry tracking."""
        url = f"{self.host}/api/chat"
        payload = {
            "model": self.model,
            "messages": messages,
            "stream": True,
            "options": {
                "num_ctx": NUM_CTX,
                "num_predict": NUM_PREDICT,
                "temperature": 0.7,
            }
        }
        
        metrics.start_time = time.perf_counter()

        timeout = httpx.Timeout(120.0, connect=5.0)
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
    """Parallel DuckDuckGo search & deep HTML body scraper."""

    @staticmethod
    def _clean_html(html_content: str) -> str:
        """Extract clean text content from raw HTML."""
        if HAS_TRAFILATURA:
            extracted = trafilatura.extract(html_content, include_links=False, include_comments=False)
            if extracted:
                return extracted[:1500]

        if HAS_BS4:
            soup = BeautifulSoup(html_content, "html.parser")
            for element in soup(["script", "style", "nav", "footer", "header", "aside"]):
                element.decompose()
            text = soup.get_text(separator=" ", strip=True)
            return re.sub(r'\s+', ' ', text)[:1500]

        # Simple regex fallback if no parser installed
        clean = re.sub(r'<script.*?>.*?</script>', '', html_content, flags=re.DOTALL)
        clean = re.sub(r'<style.*?>.*?</style>', '', clean, flags=re.DOTALL)
        clean = re.sub(r'<.*?>', ' ', clean)
        return re.sub(r'\s+', ' ', clean)[:1500]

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

class QueryRouter:
    """Routing heuristic for automated web grounding."""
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
# UI RENDER COMPONENTS & HIGH-FPS CARDS
# ==============================================================================
def render_banner(ollama_status: str = "Online"):
    title_art = "[bold #00f5ff] ⚡ GEMMA 4 AGENT [/bold #00f5ff] [bold #ff79c6]HIGH-PERFORMANCE SYSTEM[/bold #ff79c6]"
    status_color = "#50fa7b" if ollama_status == "Online" else "#ff5555"
    
    grid = Table.grid(expand=True)
    grid.add_column(justify="left", ratio=1)
    grid.add_column(justify="right", ratio=1)
    
    left_info = (
        f"[bold #bd93f9]🧠 Model:[/bold #bd93f9] [white]{MODEL}[/white]  │  "
        f"[bold #bd93f9]⚡ Host:[/bold #bd93f9] [dim]{OLLAMA_HOST}[/dim] [{status_color}](● {ollama_status})[/{status_color}]"
    )
    right_info = (
        f"[bold #ffb86c]⚙️ Context:[/bold #ffb86c] [white]{NUM_CTX} tok[/white]  │  "
        "[bold #50fa7b]🌐 Deep Scrape:[/bold #50fa7b] [white]Async DDG[/white]"
    )
    grid.add_row(left_info, right_info)

    banner_panel = Panel(
        grid,
        title=f"[bold #ffffff]  {title_art}  [/bold #ffffff]",
        title_align="center",
        subtitle="[dim #6272a4]Wpisz [bold #00f5ff]/help[/bold #00f5ff] dla poleceń │ [bold #ff5555]Ctrl+C[/bold #ff5555] przerywa odpowiedź[/dim #6272a4]",
        subtitle_align="center",
        border_style="#7952b3",
        box=box.ROUNDED,
        padding=(1, 2)
    )
    console.print(banner_panel)

def render_help():
    table = Table(show_header=True, header_style="bold #00f5ff", border_style="#6272a4", box=box.ROUNDED, expand=True)
    table.add_column("Komenda / Skrót", style="bold #bd93f9", width=24)
    table.add_column("Typ", style="bold #ffb86c", width=12)
    table.add_column("Opis", style="white")
    
    table.add_row("/search <zapytanie>", "Slash Cmd", "Wymusza głębokie przeszukanie sieci i parsowanie stron")
    table.add_row("/reset", "Slash Cmd", "Resetuje konwersację i czyści bufor pamięci")
    table.add_row("/clear", "Slash Cmd", "Czyszczenie ekranu i ponowne przerysowanie interfejsu")
    table.add_row("/help", "Slash Cmd", "Wyświetla pomoc technologiczną")
    table.add_row("/exit /quit", "Slash Cmd", "Wyjście z aplikacji")
    table.add_row("Alt + Enter", "Skrót CLI", "Nowa linia w prompcie (wprowadzanie wielowierszowe)")
    table.add_row("Ctrl + C", "Skrót CLI", "Przerwanie strumieniowania odpowiedzi")

    console.print(Panel(table, title="[bold #00f5ff]📚 Centrum Pomocy Gemma 4 Agent[/bold #00f5ff]", border_style="#00f5ff", box=box.ROUNDED, padding=(0, 1)))

def render_user_message(content: str):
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
        formatted += f"    Podsumowanie: {res['snippet']}\n"
        if res.get("deep_text"):
            formatted += f"    Treść Strony: {res['deep_text']}\n"
        formatted += "----------------------------------------\n"
    formatted += "</web_search_results>\n"
    return formatted

def render_search_summary_card(query: str, results: List[Dict[str, str]]):
    table = Table.grid(padding=(0, 1))
    table.add_column(style="bold #ffb86c", width=4)
    table.add_column(style="white", ratio=1)
    table.add_column(style="dim #6272a4", justify="right")

    for i, r in enumerate(results, 1):
        url = r.get("url", "")
        domain = url.split("//")[-1].split("/")[0] if "//" in url else url
        has_deep = "✓ Głębokie parsowanie" if r.get("deep_text") else "Snippet"
        table.add_row(f"[{i}]", r["title"][:65], f"{domain} ({has_deep})")

    panel = Panel(
        table,
        title=f"[bold #ffb86c]🌐 Pobrano {len(results)} źródła z sieci (Głębokie parsowanie HTML) dla: [italic]{query}[/italic][/bold #ffb86c]",
        title_align="left",
        border_style="#ffb86c",
        box=box.ROUNDED,
        padding=(0, 1)
    )
    console.print(panel)

def create_response_panel(content: str, metrics: GenerationMetrics, is_final: bool = False, sources_count: int = 0) -> Panel:
    md = Markdown(content if content.strip() else "...", code_theme="dracula")
    
    if is_final:
        ttft_str = f"{metrics.ttft_ms:.0f}ms" if metrics.ttft_ms else "N/A"
        tok_s_str = f"{metrics.tokens_per_sec:.1f}"
        subtitle = (
            f"[bold #50fa7b]⚡ TTFT: {ttft_str}[/bold #50fa7b]  │  "
            f"[bold #00f5ff]📊 Prędkość: {tok_s_str} tok/s[/bold #00f5ff]  │  "
            f"[bold #ffb86c]🌐 Źródła: {sources_count}[/bold #ffb86c]  │  "
            f"[bold #bd93f9]🔤 Tokeny: {metrics.token_count}[/bold #bd93f9]"
        )
        border_color = "#00f5ff"
    else:
        ttft_str = f"{metrics.ttft_ms:.0f}ms" if metrics.ttft_ms else "oczekiwanie..."
        subtitle = f"[bold #00f5ff]⠋ Strumieniowanie | TTFT: {ttft_str} | Tokeny: {metrics.token_count} (Ctrl+C przerwij)[/bold #00f5ff]"
        border_color = "#bd93f9"

    return Panel(
        md,
        title="[bold #00f5ff] ✦ Gemma 4 Agent [/bold #00f5ff] [dim #6272a4](16k Context High-Throughput)[/dim #6272a4]",
        title_align="left",
        subtitle=subtitle,
        subtitle_align="right",
        border_style=border_color,
        box=box.ROUNDED,
        padding=(1, 2)
    )

# ==============================================================================
# MAIN ASYNC AGENT APPLICATION
# ==============================================================================
class GemmaAgentApp:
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
        """Keep system prompt + last N turns to avoid context overflow."""
        if len(self.messages) > (MAX_HISTORY_TURNS * 2 + 1):
            system = self.messages[0]
            recent = self.messages[-(MAX_HISTORY_TURNS * 2):]
            self.messages = [system] + recent

    async def handle_command(self, user_input: str) -> bool:
        cmd = user_input.strip()
        
        if cmd in ["/exit", "/quit"]:
            console.print("\n[bold #00f5ff]👋 Zamknięcie sesji agenta. Do zobaczenia![/bold #00f5ff]\n")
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
                console.print("[warning]Użycie: /search <twój temat>[/warning]")
                return True
            await self.process_query(query, force_search=True)
            return True

        return False

    async def process_query(self, user_input: str, force_search: bool = False):
        console.print()
        render_user_message(user_input)
        
        search_results = []
        needs_web = force_search or QueryRouter.needs_search(user_input)

        if needs_web:
            with console.status("[bold #ffb86c]🌐 Równoległe przeszukiwanie i parsowanie stron HTML...[/bold #ffb86c]", spinner="dots"):
                search_results = await AsyncWebScraper.deep_search(user_input)
                
            if search_results:
                render_search_summary_card(user_input, search_results)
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
            # 30 FPS zero-flicker Live UI rendering
            with Live(create_response_panel("", metrics, is_final=False), console=console, refresh_per_second=30) as live:
                async for chunk in self.ollama.chat_stream(self.messages, metrics):
                    full_response += chunk
                    live.update(create_response_panel(full_response, metrics, is_final=False))
                    
                live.update(create_response_panel(full_response, metrics, is_final=True, sources_count=len(search_results)))
                
        except (asyncio.CancelledError, KeyboardInterrupt):
            interrupted = True
            console.print("\n[warning]⚠️ Strumieniowanie przerwanie przez użytkownika (Ctrl+C).[/warning]\n")
        except Exception as e:
            console.print(f"\n[error]❌ Błąd generowania: {str(e)}[/error]\n")
            return

        if not interrupted and full_response:
            self.messages.append({"role": "assistant", "content": full_response})
            console.print()

    async def run(self):
        console.clear()
        
        connected, msg = await self.ollama.check_connection()
        render_banner(ollama_status="Online" if connected else "Offline")
        
        if not connected:
            console.print(Panel(msg, title="[red]Błąd Połączenia z Ollama[/red]", border_style="red", box=box.ROUNDED))
            console.print("[dim #6272a4]Naciśnij Enter po uruchomieniu usługi, aby ponowić próbę...[/dim #6272a4]")
            try:
                await asyncio.to_thread(input)
                return await self.run()
            except KeyboardInterrupt:
                sys.exit(1)

        console.print()
        
        prompt_formatted = HTML('<bold fg="#00f5ff">╭─[ 💬 Pytanie ]</bold>\n<bold fg="#00f5ff">╰─❯ </bold>')

        while True:
            try:
                user_input = await self.session.prompt_async(prompt_formatted)
                
                if not user_input.strip():
                    continue

                if await self.handle_command(user_input):
                    continue

                await self.process_query(user_input)

            except KeyboardInterrupt:
                console.print("\n[dim #6272a4](Użyj /exit lub Ctrl+D aby wyjść)[/dim #6272a4]\n")
                continue
            except EOFError:
                console.print("\n[bold #00f5ff]Do widzenia![/bold #00f5ff]\n")
                break

# ==============================================================================
# ENTRY POINT
# ==============================================================================
if __name__ == "__main__":
    try:
        app = GemmaAgentApp()
        asyncio.run(app.run())
    except KeyboardInterrupt:
        sys.exit(0)
