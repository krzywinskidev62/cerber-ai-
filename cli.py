import sys
import os
import re
import shutil
import subprocess
import argparse
import atexit
from pathlib import Path
from typing import List, Optional, Dict, Any

# Ensure app directory is in sys.path when invoked via standalone entrypoint script
APP_DIR = Path(__file__).resolve().parent
if str(APP_DIR) not in sys.path:
    sys.path.insert(0, str(APP_DIR))

# Ensure fast loading without PyQt6 overhead
from friday import FridayOrchestrator
from site_improver import restore_last


# ANSI Color formatting
CLR_RESET = "\033[0m"
CLR_BOLD = "\033[1m"
CLR_CYAN = "\033[1;36m"
CLR_GREEN = "\033[1;32m"
CLR_YELLOW = "\033[1;33m"
CLR_RED = "\033[1;31m"
CLR_MAGENTA = "\033[1;35m"
CLR_GRAY = "\033[90m"


def copy_to_clipboard(text: str) -> bool:
    """Copy text to system clipboard using wl-copy, xclip, xsel, or python."""
    if shutil.which("wl-copy"):
        try:
            p = subprocess.Popen(["wl-copy"], stdin=subprocess.PIPE)
            p.communicate(input=text.encode("utf-8"))
            return True
        except Exception:
            pass

    if shutil.which("xclip"):
        try:
            p = subprocess.Popen(["xclip", "-selection", "clipboard"], stdin=subprocess.PIPE)
            p.communicate(input=text.encode("utf-8"))
            return True
        except Exception:
            pass

    if shutil.which("xsel"):
        try:
            p = subprocess.Popen(["xsel", "-b", "-i"], stdin=subprocess.PIPE)
            p.communicate(input=text.encode("utf-8"))
            return True
        except Exception:
            pass

    try:
        import pyperclip
        pyperclip.copy(text)
        return True
    except Exception:
        pass

    return False


def simulate_paste_keystroke() -> bool:
    """Simulate Ctrl+V keystroke into active window using xdotool or ydotool."""
    if shutil.which("xdotool"):
        try:
            subprocess.run(["xdotool", "key", "--clearmodifiers", "ctrl+v"], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return True
        except Exception:
            pass

    if shutil.which("ydotool"):
        try:
            subprocess.run(["ydotool", "key", "29:1", "47:1", "47:0", "29:0"], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return True
        except Exception:
            pass

    return False


def inject_code(target_file: str, code_snippet: str, line_number: Optional[int] = None) -> bool:
    """Directly patch code snippet into a target file."""
    try:
        path = Path(target_file).resolve()
        if not path.parent.exists():
            path.parent.mkdir(parents=True, exist_ok=True)

        if not path.exists():
            with open(path, "w", encoding="utf-8") as f:
                f.write(code_snippet.strip() + "\n")
            print(f"{CLR_GREEN}✅ Utworzono plik i wstrzyknięto kod: {path}{CLR_RESET}")
            return True

        with open(path, "r", encoding="utf-8") as f:
            lines = f.readlines()

        if line_number is not None and 1 <= line_number <= len(lines) + 1:
            idx = line_number - 1
            snippet_lines = [l + "\n" if not l.endswith("\n") else l for l in code_snippet.splitlines()]
            lines[idx:idx] = snippet_lines
            with open(path, "w", encoding="utf-8") as f:
                f.writelines(lines)
            print(f"{CLR_GREEN}✅ Wstrzyknięto kod w wierszu {line_number} pliku: {path}{CLR_RESET}")
        else:
            with open(path, "a", encoding="utf-8") as f:
                f.write("\n" + code_snippet.strip() + "\n")
            print(f"{CLR_GREEN}✅ Dołączono kod do pliku: {path}{CLR_RESET}")
        return True
    except Exception as e:
        print(f"{CLR_RED}❌ [INJECT ERROR]: {e}{CLR_RESET}")
        return False


# ─────────────────────────────────────────────────────────────────────────────
# SILNIK OPERACJI PLIKOWYCH (FS TOOLKIT)
# ─────────────────────────────────────────────────────────────────────────────

def agent_read_file(path_str: str) -> str:
    """Read content of any file on the Linux filesystem directly."""
    path = Path(path_str) if Path(path_str).is_absolute() else (Path.cwd() / path_str)
    if path.is_file():
        try:
            with open(path, "r", encoding="utf-8", errors="ignore") as f:
                return f.read()
        except Exception as e:
            return f"BŁĄD: Nie można odczytać {path}: {e}"
    return f"BŁĄD: Plik {path} nie istnieje."


def agent_write_file(path_str: str, content: str) -> str:
    """Write content to any file on the Linux filesystem directly."""
    path = Path(path_str) if Path(path_str).is_absolute() else (Path.cwd() / path_str)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            f.write(content)
        return f"SUKCES: Zapisano plik {path}"
    except Exception as e:
        return f"BŁĄD: Nie można zapisać {path}: {e}"


def agent_list_dir(path_str: Optional[str] = None):
    """List relative entries of any directory on the Linux filesystem."""
    target = Path(path_str).resolve() if path_str else Path.cwd()
    if target.is_dir():
        try:
            return [str(p.relative_to(target)) for p in target.glob("*") if not p.name.startswith(".")]
        except Exception:
            return [str(p) for p in target.glob("*") if not p.name.startswith(".")]
    return f"BŁĄD: Katalog {target} nie istnieje."


def markdown_to_terminal(md: str) -> str:
    text = re.sub(r"\*\*(.+?)\*\*", lambda m: f"{CLR_BOLD}{m.group(1)}{CLR_RESET}", md)
    text = re.sub(r"`([^`]+)`", lambda m: f"{CLR_CYAN}{m.group(1)}{CLR_RESET}", text)
    return re.sub(r"^- ", "  • ", text, flags=re.M)


def print_briefing(orchestrator):
    print(f"{CLR_GRAY}🌅 Przygotowuję briefing (stan systemu)…{CLR_RESET}")
    try:
        b = orchestrator.startup_briefing(speak=False)
        print("\n" + markdown_to_terminal(b["markdown"]) + "\n")
    except Exception as e:
        print(f"{CLR_YELLOW}⚠️ Briefing niedostępny: {e}{CLR_RESET}")


def profile_command(orchestrator, line: str):
    """/profile — show active security profile; /profile <name> — load; /profile off — unload; /profile list."""
    import security_profile as sp
    arg = line.split(maxsplit=1)[1].strip() if len(line.split(maxsplit=1)) > 1 else ""
    cfg = getattr(orchestrator.config, "security", None)
    pdir = getattr(cfg, "profiles_dir", "") if cfg else ""
    if arg.lower() in ("off", "wyłącz", "wylacz", "none"):
        orchestrator.unload_security_profile()
        print(f"{CLR_GREEN}✔ Wyłączono profil bezpieczeństwa.{CLR_RESET}")
        return
    if arg.lower() in ("list", "lista", "-l"):
        found = sp.discover(pdir, str(APP_DIR))
        print(f"{CLR_CYAN}Dostępne profile:{CLR_RESET}")
        for f in found:
            print(f"  • {Path(f).stem}  {CLR_GRAY}({f}){CLR_RESET}")
        if not found:
            print("  (brak — umieść plik .json w folderze „Json do testów” lub w profiles_dir)")
        return
    if arg:
        res = orchestrator.load_security_profile(arg)
        if res.get("ok"):
            print(f"{CLR_GREEN}✔ Wczytano profil „{res['name']}” ({res['tools']} narzędzi).{CLR_RESET}")
            print(f"{CLR_YELLOW}⚠ Używaj wyłącznie na systemach, które posiadasz lub masz zgodę na testy. "
                  f"Narzędzia ofensywne wymagają potwierdzenia.{CLR_RESET}")
        else:
            print(f"{CLR_RED}❌ {res['error']}{CLR_RESET}")
        return
    prof = orchestrator.security_profile
    if prof is None:
        print(f"{CLR_GRAY}Brak aktywnego profilu. /profile list — pokaż dostępne, /profile <nazwa> — wczytaj.{CLR_RESET}")
    else:
        print(f"{CLR_GREEN}📋 Aktywny profil: {prof.name} ({len(prof.all_tools())} narzędzi, {prof.os_name}).{CLR_RESET}")
        print(prof.catalog_text())


def first_run_today() -> bool:
    """True once per calendar day (the CLI is opened often from editor terminals)."""
    import datetime
    stamp = Path.home() / ".cache" / "friday-assistant" / "cli_briefing_date"
    today = datetime.date.today().isoformat()
    try:
        if stamp.read_text(encoding="utf-8").strip() == today:
            return False
    except OSError:
        pass
    try:
        stamp.parent.mkdir(parents=True, exist_ok=True)
        stamp.write_text(today, encoding="utf-8")
    except OSError:
        pass
    return True


def extract_code_blocks(text: str) -> List[str]:
    """Extract code blocks from markdown response."""
    blocks = re.findall(r'```(?:\w+)?\n(.*?)```', text, re.DOTALL)
    if not blocks:
        lines = [line for line in text.splitlines() if not line.strip().startswith("```")]
        raw = "\n".join(lines).strip()
        if any(kw in raw for kw in ["def ", "class ", "import ", "from ", "return ", "if __name__"]):
            return [raw]
    return [b.strip() for b in blocks]


last_code_response: str = ""

def open_cli_code_inspector(text_or_code: str):
    """Open CodeInspectorDialog in PyQt6 if GUI environment available, else copy & print."""
    if not text_or_code:
        print(f"{CLR_YELLOW}⚠️ Brak wygenerowanego kodu do wyświetlenia.{CLR_RESET}")
        return

    code = text_or_code
    filename = "index.html"
    language = "auto"

    if "```" in text_or_code:
        matches = re.findall(r"```(\w+)?\n(.*?)```", text_or_code, re.DOTALL)
        if matches:
            lang, extracted_code = matches[-1]
            code = extracted_code.strip()
            if lang:
                language = lang.strip()

    # Try GUI Dialog
    if os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY"):
        try:
            from PyQt6.QtWidgets import QApplication
            from friday_ui import CodeInspectorDialog

            app = QApplication.instance()
            created_app = False
            if not app:
                app = QApplication(sys.argv)
                created_app = True

            dialog = CodeInspectorDialog(code_text=code, filename=filename, language=language)
            dialog.exec()
            return
        except Exception:
            pass

    # Terminal Fallback
    copy_to_clipboard(code)
    lines = code.splitlines()
    print(f"\n{CLR_BOLD}{CLR_CYAN}── PODGLĄD KODU ({language.upper()} • {len(lines)} linii) [Skopiowano do schowka!] ──{CLR_RESET}")
    for idx, l in enumerate(lines[:100], 1):
        print(f"{CLR_GRAY}{idx:4d} | {CLR_RESET}{l}")
    if len(lines) > 100:
        print(f"{CLR_GRAY}... i {len(lines) - 100} innych linii{CLR_RESET}")
    print(f"{CLR_BOLD}{CLR_CYAN}─────────────────────────────────────────────────────────────{CLR_RESET}\n")


def main():
    global last_code_response
    parser = argparse.ArgumentParser(description="F.R.I.D.A.Y. Autonomous Coding Agent (VS Code Integrated)")
    parser.add_argument("query", nargs="*", help="Opcjonalne zapytanie jednorazowe")
    parser.add_argument("-i", "--inject", action="store_true", help="Automatyczne wstrzykiwanie wygenerowanego kodu")
    parser.add_argument("-f", "--file", type=str, help="Docelowy plik do wstrzyknięcia kodu")
    parser.add_argument("-a", "--agent", metavar="ZADANIE",
                        help="Potok agentów: PLANISTA → PROGRAMISTA → AUDYTOR (pętla poprawek) dla złożonego zadania")
    args = parser.parse_args()

    orchestrator = FridayOrchestrator()
    atexit.register(orchestrator.shutdown)

    # Dynamic Working Directory ($PWD) awareness
    current_dir = Path(os.environ.get("PWD", os.getcwd())).resolve()
    workspace = str(current_dir)
    orchestrator.workspace_mgr.set_root_dir(workspace)

    ws_info = orchestrator.workspace_mgr.list_workspace_files(".")
    file_count = ws_info.get("total_files", 0)

    model_name = orchestrator.config.llm.model

    # Exact requested banner header
    print(f"{CLR_BOLD}{CLR_CYAN}============================================================{CLR_RESET}")
    print(f"{CLR_BOLD}{CLR_CYAN}  F.R.I.D.A.Y. | AUTONOMOUS CODING AGENT{CLR_RESET}")
    print(f"  Katalog roboczy: {workspace}")
    print(f"  Wykryto plików: {file_count} | Sieć: offline")
    if getattr(orchestrator, "security_profile", None) is not None:
        print(f"  {CLR_YELLOW}Profil bezpieczeństwa: {orchestrator.security_profile.name} "
              f"({len(orchestrator.security_profile.all_tools())} narzędzi) — tylko autoryzowane testy{CLR_RESET}")
    print(f"{CLR_BOLD}{CLR_CYAN}============================================================{CLR_RESET}")
    print(f"{CLR_GRAY}Model: {model_name} | Komendy: /agent <zadanie>, /files, /read <plik>, /code, /search <fraza>, /reveal <plik>, /cofnij, /briefing, /profile, /status, /help, exit{CLR_RESET}")
    print(f"{CLR_GRAY}Tip: „rozbuduj tę stronę” / „ulepsz wygląd strony” — etapowa przebudowa strony w tym katalogu (z kopią zapasową).{CLR_RESET}\n")

    sender_colors = {"TERMINAL": CLR_GREEN, "SIEĆ": CLR_CYAN, "RAG": CLR_MAGENTA, "STRONA": CLR_CYAN,
                     "RAPORT": CLR_GREEN, "BEZPIECZNIK": CLR_RED, "SYSTEM": CLR_YELLOW}

    def print_bubble(sender: str, text: str, is_html: bool = False):
        from friday import _plain_text
        body = _plain_text(text) if is_html or "<pre>" in text else text
        color = sender_colors.get(sender, CLR_GRAY)
        lines = body.strip().splitlines() or [""]
        if len(lines) > 40:
            lines = lines[:40] + [f"… (+{len(lines) - 40} linii)"]
        print(f"\n{color}[{sender}]{CLR_RESET} " + ("\n    ".join(lines)))

    def process_and_print(prompt_text: str):
        global last_code_response
        import threading
        print(f"\n{CLR_BOLD}{CLR_MAGENTA}⚡ F.R.I.D.A.Y.{CLR_RESET} {CLR_GRAY}(Ctrl+C przerywa odpowiedź){CLR_RESET}")

        def _stream_write(chunk: str):
            sys.stdout.write(chunk)
            sys.stdout.flush()

        result = {}

        def run():
            try:
                result["text"] = orchestrator.process_query_cli_autonomous(prompt_text, stream_cb=_stream_write, bubble_cb=print_bubble)
            except Exception as e:
                result["error"] = e

        worker = threading.Thread(target=run, daemon=True)
        worker.start()
        while worker.is_alive():
            try:
                worker.join(0.2)
            except KeyboardInterrupt:
                orchestrator.cancel_current()
                print(f"\n{CLR_YELLOW}⏹ Przerywam…{CLR_RESET}")
                worker.join(15)
                break
        print()
        if "error" in result:
            print(f"\n{CLR_RED}❌ [BŁĄD]: {result['error']}{CLR_RESET}")
            return
        last_code_response = result.get("text", "")
        if "```" in last_code_response:
            print(f"{CLR_GRAY}[/code — podgląd i skopiowanie ostatniego kodu]{CLR_RESET}")

    # One-shot mode
    if args.agent:
        process_and_print("/agent " + args.agent)
        orchestrator.shutdown()
        sys.exit(0)

    if not args.query and getattr(orchestrator.config.ui, "startup_briefing", True) and first_run_today():
        print_briefing(orchestrator)

    if args.query:
        query_str = " ".join(args.query)
        process_and_print(query_str)
        orchestrator.shutdown()
        sys.exit(0)

    # Tab completion of "/" commands (and their sub-commands) — the same list as the chat window's suggestions
    try:
        import readline
        from slash_commands import readline_completer
        readline.set_completer_delims(" \t\n")
        readline.set_completer(readline_completer("cli"))
        readline.parse_and_bind("tab: complete")
    except ImportError:
        pass

    # Interactive REPL Loop
    while True:
        try:
            prompt_label = f"{CLR_BOLD}{CLR_CYAN}friday [{Path(workspace).name}] > {CLR_RESET}"
            user_input = input(prompt_label).strip()

            if not user_input:
                continue

            if user_input.lower() in ["exit", "quit", "q", ":q"]:
                print(f"{CLR_GRAY}Zamykanie F.R.I.D.A.Y. CLI...{CLR_RESET}")
                break

            if user_input.lower() == "/clear":
                os.system("clear")
                continue

            if user_input.lower() in ["/files", "/ls"]:
                res = orchestrator.workspace_mgr.list_workspace_files(".")
                print(f"{CLR_CYAN}📁 Widoczne pliki projektu ({res.get('total_files', 0)}):{CLR_RESET}")
                for f in res.get("files", []):
                    print(f"  • {f}")
                continue

            if user_input.lower() in ["/code", "/inspect", "/inspector"]:
                open_cli_code_inspector(last_code_response)
                continue

            if user_input.lower().startswith("/read "):
                target_path = user_input.split(maxsplit=1)[1].strip()
                res = orchestrator.workspace_mgr.read_workspace_file(target_path)
                if res.get("ok"):
                    print(f"{CLR_GREEN}📄 {res['file_path']} ({res['range']} z {res['total_lines']} linii):{CLR_RESET}")
                    print(res["content"])
                    orchestrator.conversation_history.append({
                        "role": "user",
                        "content": f"[ZAŁADOWANO PLIK DO KONTEKSTU]: {res['file_path']}\n{res['content']}"
                    })
                    print(f"{CLR_GRAY}✓ Plik {res['file_path']} załadowany do kontekstu asystenta.{CLR_RESET}")
                else:
                    print(f"{CLR_RED}❌ {res.get('error')}{CLR_RESET}")
                continue

            if user_input.lower().startswith("/search "):
                q_term = user_input.split(maxsplit=1)[1].strip()
                res = orchestrator.workspace_mgr.search_in_workspace(q_term)
                if res.get("ok"):
                    print(f"{CLR_CYAN}🔍 Wyszukiwanie '{q_term}' ({res.get('total_matches', 0)} trafień):{CLR_RESET}")
                    for match in res.get("matches", []):
                        print(f"  • {match}")
                else:
                    print(f"{CLR_RED}❌ {res.get('error')}{CLR_RESET}")
                continue

            if user_input.lower().startswith("/reveal "):
                parts = user_input.split(maxsplit=2)
                f_path = parts[1] if len(parts) > 1 else ""
                l_num = int(parts[2]) if len(parts) > 2 and parts[2].isdigit() else 1
                res = orchestrator.workspace_mgr.reveal_in_vscode(f_path, line=l_num)
                if res.get("ok"):
                    print(f"{CLR_GREEN}⚡ VS Code focus: {f_path}:{l_num}{CLR_RESET}")
                else:
                    print(f"{CLR_RED}❌ {res.get('error')}{CLR_RESET}")
                continue

            if user_input.lower() in ("/cofnij", "/undo"):
                res = restore_last(workspace)
                if res.get("ok"):
                    print(f"{CLR_GREEN}↩️  Przywrócono stan sprzed sesji {res['session']}: {', '.join(res['files'])}{CLR_RESET}")
                else:
                    print(f"{CLR_YELLOW}⚠️ {res.get('error')}{CLR_RESET}")
                continue

            if user_input.lower() == "/status":
                info = orchestrator.workspace_mgr.list_workspace_files(".")
                print(f"{CLR_BOLD}📊 Status F.R.I.D.A.Y. Coding Agent:{CLR_RESET}")
                print(f"  • Katalog roboczy: {workspace}")
                print(f"  • Liczba plików:   {info.get('total_files', 0)}")
                print(f"  • Aktywny model:   {model_name}")
                print(f"  • Rozmiar bufora:  {len(orchestrator.conversation_history)} wiadomości")
                continue

            if user_input.lower().startswith("/profile") or user_input.lower().startswith("/profil"):
                profile_command(orchestrator, user_input)
                continue

            if user_input.lower().startswith("/apps"):
                q_app = user_input.split(maxsplit=1)[1].strip() if len(user_input.split(maxsplit=1)) > 1 else ""
                res = orchestrator.sys_awareness.search_applications(q_app)
                print(res["summary"])
                continue

            if user_input.lower().startswith("/window"):
                res = orchestrator.sys_awareness.get_active_window(list_all=True)
                print(res["summary"])
                continue

            if user_input.lower().startswith("/service") or user_input.lower().startswith("/usluga"):
                import service_manager as sm
                arg = user_input.split(maxsplit=1)[1].strip().lower() if len(user_input.split(maxsplit=1)) > 1 else "status"
                if not sm.available():
                    print(f"{CLR_YELLOW}systemd --user niedostępny w tej sesji.{CLR_RESET}")
                elif arg in ("on", "enable", "wlacz", "włącz"):
                    r = sm.install_and_enable(); print((CLR_GREEN if r.get("ok") else CLR_RED) + str(r.get("message") or r.get("error")) + CLR_RESET)
                elif arg in ("off", "disable", "wylacz", "wyłącz"):
                    r = sm.turn_off_all(); print(f"{CLR_GREEN}Usługa wyłączona, autostart usunięty.{CLR_RESET}")
                elif arg in ("logs", "log", "dziennik"):
                    print(sm.logs(30))
                else:
                    st = sm.status(); print(f"{CLR_CYAN}Usługa friday: zainstalowana={st['installed']} włączona={st['enabled']} aktywna={st['active']}{CLR_RESET}")
                    print(f"{CLR_GRAY}/service on | off | logs{CLR_RESET}")
                continue

            if user_input.lower().startswith(("/ksiazka", "/książka", "/kontakty")):
                import phonebook
                parts = user_input.split(maxsplit=2)
                sub = parts[1].lower() if len(parts) > 1 else "lista"
                rest = parts[2] if len(parts) > 2 else ""
                if sub in ("import", "importuj"):
                    print(phonebook.handle({"action": "import", "path": rest}))
                elif sub in ("usun", "usuń"):
                    print(phonebook.handle({"action": "remove", "number": rest}))
                elif sub in ("dodaj", "zapisz", "zablokuj"):
                    num, _, name = rest.partition(" ")
                    print(phonebook.handle({"action": "add", "number": num, "name": name,
                                            "tag": "zablokowany" if sub == "zablokuj" else "kontakt"}))
                elif sub in ("zablokowane", "spam"):
                    print(phonebook.list_text("zablokowane"))
                elif sub in ("aktualizuj", "rejestr"):
                    print(orchestrator.update_numbering_registers())
                else:
                    print(phonebook.list_text())
                    print(f"{CLR_GRAY}/ksiazka [lista|zablokowane|dodaj NUMER nazwa|zablokuj NUMER|usun NUMER|import plik.vcf|rejestr]{CLR_RESET}")
                continue

            if user_input.lower().startswith(("/numer", "/phone")):
                from phone_lookup import answer as phone_answer, lookup_text
                arg = user_input.split(maxsplit=1)[1] if len(user_input.split(maxsplit=1)) > 1 else ""
                links = arg.endswith(" --linki")
                arg = arg.removesuffix(" --linki")
                if arg and not links:
                    try:
                        import phone_map
                        from phone_lookup import normalize
                        _info = normalize(arg)
                        if _info.get("ok"):
                            print(f"{CLR_GRAY}Mapa regionu numeru: {phone_map.map_for(_info['e164'])['svg_path']}{CLR_RESET}")
                    except Exception:
                        pass
                print((lookup_text(arg) if links else phone_answer(arg)) if arg else f"{CLR_GRAY}/numer +48 600 123 456 — sprawdzenie numeru offline (PhoneInfoga){CLR_RESET}")
                continue

            if user_input.lower().startswith("/system"):
                care = orchestrator.system_care
                parts = user_input.split()
                sub = parts[1].lower() if len(parts) > 1 else "zasoby"
                rest = " ".join(parts[2:])
                if sub in ("czysc", "czyść", "clean", "czyszczenie"):
                    if rest:
                        print(care.clean_text(care.clean(rest.replace(",", " ").split())))
                    else:
                        print(care.scan_text())
                elif sub in ("autostart", "startup"):
                    print(care.startup_text())
                elif sub in ("uslugi", "usługi", "services"):
                    print(care.services_text(rest))
                elif sub in ("procesy", "processes", "ps"):
                    for r in care.list_processes(rest, sort="cpu", limit=20):
                        print(f"{r['pid']:>7}  {r['cpu']:5.1f}%  {r['mem'] / 1048576:8.0f} MB  {r['user']:<10} {r['name']}")
                elif sub in ("tle", "wtle", "background", "bg"):
                    words = rest.split()
                    if words and words[0].lower() in ("zakoncz", "zakończ", "end", "kill", "zabij"):
                        res = care.end_background(words[1:], force=words[0].lower() in ("kill", "zabij"))
                        print(res.get("message") or res.get("error"))
                    else:
                        print(care.background_text(ask=True))
                elif sub in ("pakiety", "packages", "pkg"):
                    words = rest.split()
                    act = words[0].lower() if words else ""
                    if act in ("napraw", "repair", "fix"):
                        res = care.repair_packages()
                        print(res.get("message") or res.get("error"))
                    elif act in ("usun", "usuń", "remove"):
                        res = care.remove_packages(words[1:])
                        print(res.get("message") or res.get("error"))
                    else:
                        print(f"{CLR_GRAY}Sprawdzam pakiety (ok. 15 s)…{CLR_RESET}")
                        print(care.packages_text())
                elif sub in ("aplikacje", "apps", "deinstalator"):
                    print(care.uninstall_text(rest))
                elif sub in ("repo", "repozytoria", "repos"):
                    print(care.repos_text())
                elif sub in ("okno", "window", "gui"):
                    subprocess.Popen([sys.executable, str(Path(__file__).resolve().parent / "system_care_window.py")],
                                     start_new_session=True)
                    print(f"{CLR_GREEN}Otwieram okno „System”…{CLR_RESET}")
                else:
                    print(care.monitor.summary())
                    print(f"{CLR_GRAY}/system [zasoby|czysc [klucze]|autostart|uslugi [fraza]|procesy [fraza]|tle [zakończ 1 3|nazwa|wszystkie]|pakiety [napraw|usuń 1 3|bezpieczne|niepotrzebne]|aplikacje [fraza]|repo|okno]{CLR_RESET}")
                continue

            if user_input.lower().startswith("/watch"):
                arg = user_input.split(maxsplit=1)[1].strip().lower() if len(user_input.split(maxsplit=1)) > 1 else "status"
                if arg == "start":
                    print(orchestrator.code_watchdog.start(workspace).get("message"))
                elif arg == "stop":
                    print(orchestrator.code_watchdog.stop().get("message"))
                else:
                    print(orchestrator.code_watchdog.status()["summary"])
                continue

            if user_input.lower() in ("/briefing", "/brief"):
                print_briefing(orchestrator)
                continue

            if user_input.lower() == "/models":
                models = orchestrator.llm.list_models()
                print(f"{CLR_CYAN}Dostępne modele: {', '.join(models)}{CLR_RESET}")
                continue

            if user_input.lower().startswith("/model "):
                new_m = user_input.split(maxsplit=1)[1].strip()
                orchestrator.config.llm.model = new_m
                orchestrator.llm.model = new_m
                model_name = new_m
                print(f"{CLR_GREEN}Zmieniono model na: {new_m}{CLR_RESET}")
                continue

            if user_input.lower() in ("/voice", "/mic", "/glos", "/głos"):
                if not getattr(orchestrator.stt, "available", False):
                    print(f"{CLR_RED}❌ Rozpoznawanie mowy (STT) jest niedostępne.{CLR_RESET}")
                    continue
                print(f"{CLR_CYAN}🎙️ Nasłuchuję… (mów teraz do mikrofonu){CLR_RESET}")
                raw_text = orchestrator.stt.listen_and_transcribe(timeout=6)
                if not raw_text:
                    print(f"{CLR_YELLOW}🎤 Nie wykryto mowy — spróbuj ponownie.{CLR_RESET}")
                    continue
                cleaned_text = orchestrator.llm.clean_transcript(raw_text)
                print(f"{CLR_GREEN}[GŁOS]: {cleaned_text}{CLR_RESET}")
                process_and_print(cleaned_text)
                if last_code_response and orchestrator.config.audio.tts_enabled:
                    orchestrator.tts.speak(last_code_response)
                continue

            if user_input.lower().startswith("/tts"):
                arg = user_input.split(maxsplit=1)[1].strip() if len(user_input.split(maxsplit=1)) > 1 else ""
                if arg.lower() in ("on", "włącz", "wlacz", "true", "1"):
                    orchestrator.config.audio.tts_enabled = True
                    orchestrator.config.save()
                    print(f"{CLR_GREEN}🔊 Synteza mowy (TTS) włączona ({orchestrator.tts.voice}).{CLR_RESET}")
                elif arg.lower() in ("off", "wyłącz", "wylacz", "false", "0"):
                    orchestrator.config.audio.tts_enabled = False
                    orchestrator.tts.stop()
                    orchestrator.config.save()
                    print(f"{CLR_YELLOW}🔇 Synteza mowy (TTS) wyłączona.{CLR_RESET}")
                elif arg:
                    say_text = "Dzień dobry bossie. System głosowy F.R.I.D.A.Y. działa poprawnie." if arg.lower() == "test" else arg
                    print(f"{CLR_CYAN}🔊 Odtwarzam ({orchestrator.tts.voice}): {say_text}{CLR_RESET}")
                    orchestrator.tts.speak_sync(say_text, force=True, allow_summary=False)
                else:
                    state = f"{CLR_GREEN}WŁĄCZONY{CLR_RESET}" if orchestrator.config.audio.tts_enabled else f"{CLR_YELLOW}WYŁĄCZONY{CLR_RESET}"
                    print(f"🔊 TTS: {state} | Głos: {orchestrator.tts.voice} "
                          f"{CLR_GRAY}(/tts on | /tts off | /tts test | /tts <tekst>){CLR_RESET}")
                continue

            if user_input.lower() == "/help":
                print(f"{CLR_BOLD}Dostępne polecenia CLI F.R.I.D.A.Y.:{CLR_RESET}")
                print("  /agent <zadanie>  - Zespół agentów: PLANISTA → PROGRAMISTA → AUDYTOR (pętla poprawek, kod zapisany, nie uruchamiany)")
                print("  /files, /ls       - Wyświetl listę plików w projekcie")
                print("  /read <plik>      - Odczytaj plik i załaduj do kontekstu LLM")
                print("  /search <fraza>   - Szybkie wyszukiwanie w kodzie projektu")
                print("  /reveal <plik> [L]- Otwórz i przenieś kursor w aktywnym VS Code (code -r -g)")
                print("  /watch [start|stop]- Nasłuchiwanie zmian plików w katalogu roboczym (watchdog)")
                print("  /apps [fraza]     - Wyszukaj zainstalowane aplikacje (.desktop)")
                print("  /window           - Aktywne okno i lista otwartych okien (GNOME D-Bus)")
                print("  /voice, /mic      - Nagraj polecenie głosowe z mikrofonu (STT + odpowiedź)")
                print("  /tts [on|off|test]- Status / przełączanie / test syntezy mowy (TTS)")
                print("  /cofnij           - Cofnij ostatnie zmiany trybu „rozbuduj/ulepsz stronę” (przywraca kopię)")
                print("  /status           - Pokaż status katalogu roboczego")
                print("  /briefing         - Kontrola stanu systemu")
                print("  /service [on|off|logs] - Uruchamianie przy starcie jako usługa systemd użytkownika")
                print("  /system [zasoby|czysc|autostart|uslugi|procesy|tle|pakiety|aplikacje|repo|okno] - Opiekun systemu (jak Stacer)")
                print("  /numer +48 600 123 456 - Sprawdzenie numeru telefonu offline (PhoneInfoga + libphonenumber)")
                print("  /ksiazka [lista|zablokowane|dodaj|zablokuj|usun|import plik.vcf|rejestr] - Twoja książka numerów + rejestry UKE/BNetzA")
                print("  /profile [nazwa|list|off] - Profil narzędzi bezpieczeństwa (Kali)")
                print("  zamknij firefoxa / zamknij wszystkie okna oprócz terminala - Zamykanie okien (GNOME)")
                print("  przełącz na <model> / wróć do lokalnego modelu - Zmiana lokalnego modelu Ollama")
                print("  wygeneruj grafikę: <opis> / zrób rolkę: <napis> - MediaAgent (grafiki, rolki 1080×1920)")
                print("  /models           - Lista dostępnych modeli Ollama")
                print("  /model <nazwa>    - Zmiana modelu LLM")
                print("  /clear            - Wyczyść ekran")
                print("  exit, quit        - Wyjście z CLI")
                continue

            process_and_print(user_input)

        except KeyboardInterrupt:
            print(f"\n{CLR_GRAY}Zamykanie F.R.I.D.A.Y. CLI...{CLR_RESET}")
            break

    orchestrator.shutdown()
    sys.exit(0)


if __name__ == "__main__":
    main()
