#!/usr/bin/env python3
"""
F.R.I.D.A.Y. tool registry — tool_registry.py
Single source of truth for agent tools: canonical names, aliases the models tend to invent,
argument signatures and descriptions. Used by the system prompt, the tool-call parser and the dispatcher.
"""

from typing import Dict, List, NamedTuple, Tuple


class ToolSpec(NamedTuple):
    name: str
    signature: str
    description: str
    aliases: Tuple[str, ...] = ()
    group: str = ""


TOOLS: List[ToolSpec] = [
    # System / shell
    ToolSpec("execute_command", "command, background=false", "wykonaj polecenie powłoki bash (niebezpieczne wymagają potwierdzenia)", (), "System"),
    ToolSpec("system_diagnostics", "", "raport sprzętu i systemu: CPU, RAM, dyski, GPU/VRAM, temperatury, usługi failed", ("hardware_diagnostics", "system_info"), "System"),
    ToolSpec("failed_services", "", "lista usług systemd w stanie failed", (), "System"),
    ToolSpec("morning_briefing", "", "briefing: przywitanie i kontrola stanu systemu", ("briefing", "daily_briefing", "weather"), "System"),
    ToolSpec("manage_service", "action(start|stop|restart|enable|disable|status|is-active), service_name, user=false", "zarządzanie usługą systemd", ("service_status",), "System"),
    ToolSpec("manage_firewall", "action(add-port|remove-port|add-service|remove-service|list), port, protocol=tcp, service", "reguły FirewallD", (), "System"),
    ToolSpec("snapper_list", "", "ostatnie migawki Btrfs/Snapper", (), "System"),
    # Stacer-style system care (system_care.py)
    ToolSpec("resource_history", "", "zasoby z ostatnich 60 s: CPU (każdy rdzeń), RAM, swap, odczyt/zapis dysku, ruch sieci, load",
             ("resources", "cpu_history", "resource_monitor"), "System"),
    ToolSpec("system_cleaner", "action(scan|clean), items=[]", "czyszczenie: scan pokazuje co zwolnić (miniatury, kosz, cache aplikacji, "
             "journald, cache zypper, coredumpy, stare jądra); clean usuwa wybrane klucze ze skanu (potwierdzenie)",
             ("clean_system", "system_clean", "cleanup", "disk_cleanup"), "System"),
    ToolSpec("startup_apps", "action(list|enable|disable|add|remove), app=", "programy uruchamiane przy logowaniu (autostart XDG)",
             ("autostart", "startup_programs"), "System"),
    ToolSpec("list_services", "query=, user=false, state(all|running|failed|enabled)=all", "lista/wyszukiwanie usług systemd",
             ("services", "search_services"), "System"),
    ToolSpec("end_process", "pid=, name=, force=false", "zakończ proces użytkownika (potwierdzenie; procesy sesji i systemu chronione); force=true tylko gdy użytkownik każe „zabij/wymuś”",
             ("kill_process", "kill", "terminate_process"), "System"),
    ToolSpec("phone_lookup", "number",
             "sprawdź numer telefonu offline (PhoneInfoga + libphonenumber): kraj, miasto strefy, typ (komórka/stacjonarny/"
             "infolinia/płatny), operator pierwotny, strefa czasowa i linki do sprawdzenia opinii/spamu w przeglądarce",
             ("phoneinfoga", "check_number", "lookup_phone", "phone_info", "osint_phone", "who_called"), "System"),
    ToolSpec("phonebook", "action(list|add|remove|import), number=, name=, tag(kontakt|firma|kurier|zaufany|spam|telemarketing|oszustwo|zablokowany)=, note=, path=",
             "książka numerów użytkownika (lokalna): zapisz/oznacz/zablokuj numer, usuń, pokaż, import kontaktów z pliku .vcf",
             ("contacts", "address_book", "block_number", "save_number", "ksiazka_numerow"), "System"),
    ToolSpec("service_doctor", "action(diagnose|disable|rebuild), unit=",
             "usługi systemowe z błędem: diagnose = przyczyna i co zrobić (bez unit: wszystkie failed); disable wyłącza "
             "usługę i czyści błąd (odwracalne, hasło administratora); rebuild buduje moduły VMware",
             ("fix_service", "failed_service_fix", "remove_service", "disable_service"), "System"),
    ToolSpec("background_processes", "action(list|end), targets=[], force=false",
             "procesy w tle (programy bez okna, usługi użytkownika): list = numerowana lista; end kończy numery z listy, "
             "nazwy albo „wszystkie” (potwierdzenie; sesja GNOME i F.R.I.D.A.Y. chronione)",
             ("background_tasks", "kill_background", "bg_processes", "hidden_processes"), "System"),
    ToolSpec("system_care_window", "tab=", "otwórz okno „System” (jak Stacer): zasoby, czyszczenie, autostart, usługi, procesy, "
             "deinstalator, repozytoria", ("open_system_care", "stacer", "system_window"), "System"),
    ToolSpec("process_monitor", "filter_name=, top_n=12", "analiza procesów, zużycia RAM/CPU, aktywnych programów (OBS, gry, przeglądarka) i temperatur przez psutil",
             ("psutil_status", "check_processes", "active_processes"), "System"),
    ToolSpec("list_applications", "query=", "wyszukaj zainstalowane aplikacje z plików .desktop (/usr/share/applications i ~/.local/share/applications)",
             ("desktop_apps", "installed_apps", "find_app"), "System"),
    ToolSpec("launch_application", "app_name", "uruchom zainstalowaną aplikację przez gtk-launch (GNOME) lub subprocess.Popen",
             ("open_app", "run_app", "start_app", "gtk_launch"), "System"),
    ToolSpec("active_window", "list_all=false", "sprawdź przez magistralę D-Bus GNOME, jakie okno jest aktualnie na wierzchu (tytuł, klasa, PID)",
             ("focused_window", "gnome_active_window", "current_window"), "System"),
    ToolSpec("close_windows", "target, except=",
             "zamknij okna aplikacji w GNOME (target: nazwa aplikacji/tytuł, „aktywne” albo „wszystkie”; except: co zostawić) — "
             "kilka okien wymaga potwierdzenia użytkownika", ("close_window", "close_app", "kill_window", "zamknij_okno"), "System"),
    # openSUSE packages
    ToolSpec("zypper_search", "query, installed_only=false", "wyszukaj pakiety w repozytoriach", (), "Pakiety"),
    ToolSpec("zypper_list_updates", "", "lista dostępnych aktualizacji", ("list_updates",), "Pakiety"),
    ToolSpec("zypper_remove", "packages, dry_run=false", "usuń pakiety (root, wymaga potwierdzenia)", ("remove_package",), "Pakiety"),
    ToolSpec("app_uninstaller", "action(list|remove), app=, dry_run=false", "zainstalowane aplikacje z pakietem rpm/Flatpak; remove odinstalowuje",
             ("uninstall_app", "uninstall_application", "installed_apps_packages"), "Pakiety"),
    ToolSpec("package_health", "action(scan|repair|remove|reinstall|fix_deps), packages=[]",
             "wadliwe pakiety: scan = niespełnione zależności, brakujące pliki, duplikaty, osierocone, niepotrzebne; "
             "repair naprawia i usuwa bezpieczne osierocone; remove: nazwy/numery/„bezpieczne”/„niepotrzebne” (root, potwierdzenie)",
             ("broken_packages", "orphaned_packages", "package_doctor", "check_packages", "fix_packages"), "Pakiety"),
    ToolSpec("zypper_repos", "action(list|enable|disable|autorefresh-on|autorefresh-off|remove), alias=", "repozytoria zypper (zmiany: root)",
             ("repos", "list_repos", "repository_manager"), "Pakiety"),
    # Files & code
    ToolSpec("read_file", "path, start_line=1, end_line", "odczytaj plik", ("tool_read_file", "read_workspace_file"), "Pliki"),
    ToolSpec("write_file", "path, content", "utwórz lub nadpisz plik", ("create_file", "tool_write_file", "write_workspace_file"), "Pliki"),
    ToolSpec("edit_file", "path, old_str, new_str", "chirurgiczna podmiana fragmentu pliku", ("tool_edit_block", "edit_workspace_block", "patch_file"), "Pliki"),
    ToolSpec("search_code", "pattern, file_extension", "szukaj regex w plikach katalogu roboczego", ("tool_search_code", "search_in_workspace", "codebase_search"), "Pliki"),
    ToolSpec("list_directory", "path=.", "lista plików katalogu roboczego", ("list_workspace_files", "list_dir"), "Pliki"),
    ToolSpec("scaffold_project", "directory_name, files_dict", "utwórz strukturę projektu {ścieżka: treść}", (), "Pliki"),
    ToolSpec("run_tests_and_heal", "command=pytest, max_attempts=3", "uruchom testy i automatycznie łataj błędy", ("run_tests",), "Pliki"),
    ToolSpec("watch_workspace", "action(status|start|stop), path=.", "nasłuchuj zmian plików w katalogu roboczym w czasie rzeczywistym (watchdog)",
             ("code_watchdog", "file_watcher"), "Pliki"),
    ToolSpec("analyze_code_error", "error_text, file_path=", "prześlij fragment kodu z błędem z terminala/edytora do lokalnego modelu AI z użyciem RAG i zwróć gotową poprawkę",
             ("diagnose_error", "fix_terminal_error", "rag_code_fix"), "Pliki"),
    ToolSpec("agent_pipeline", "task", "złożone zadanie programistyczne/systemowe (kilka plików, skrypt z obsługą błędów, usługa Podman): "
             "zespół agentów PLANISTA → PROGRAMISTA → AUDYTOR planuje, pisze i weryfikuje kod z pętlą poprawek; zapisuje wynik, nie uruchamia go",
             ("multi_agent", "agent_workflow", "run_agents", "agents"), "Pliki"),
    # IDE
    ToolSpec("reveal_in_vscode", "path, line=1", "otwórz plik w VS Code na danej linii", ("tool_reveal_in_vscode", "open_in_vscode"), "IDE"),
    # Media, memory, knowledge
    ToolSpec("media_generate_image", "prompt",
             "MediaAgent: wygeneruj grafikę (logo, plakat, ilustracja, baner) z opisu — wynik pokaże się w UI i zapisze w ~/Obrazy/FRIDAY",
             ("generate_image", "image_generate", "create_image"), "Multimedia"),
    ToolSpec("media_make_reel", "caption=, images=[]",
             "MediaAgent: złóż krótką pionową rolkę 1080×1920 (Reels/Shorts) z ostatnich obrazów lub podanych ścieżek, z napisem",
             ("make_reel", "create_video", "make_video"), "Multimedia"),
    ToolSpec("memory_search", "query",
             "przeszukaj zapisane wcześniejsze rozmowy z użytkownikiem (archiwum pamięci) — gdy nawiązuje do czegoś, "
             "o czym rozmawialiście wcześniej, a nie ma tego w bieżącej rozmowie", ("recall", "search_memory", "chat_history"), "Wiedza"),
    ToolSpec("query_rag", "query", "przeszukaj lokalną bazę wiedzy (RAG)", ("rag_search",), "Wiedza"),
    # Security profile
    ToolSpec("security_catalog", "category=", "katalog narzędzi bezpieczeństwa z aktywnego profilu (Kali): kategorie, "
             "narzędzia i czy są zainstalowane; opcjonalnie filtruj po kategorii",
             ("security_tools", "list_tools", "kali_tools", "pentest_tools"), "Bezpieczeństwo"),
    # Vision & skills
    ToolSpec("capture_screen", "question", "zrzut ekranu i analiza modelem wizyjnym", ("analyze_screen",), "Wizja"),
    ToolSpec("install_skill", "source", "zainstaluj skill z lokalnego pliku .py albo z opisu (kod pisze model lokalny)", (), "Skille"),
    ToolSpec("list_skills", "", "zainstalowane skille", (), "Skille"),
    ToolSpec("reload_skill", "skill_name", "przeładuj skill", (), "Skille"),
    ToolSpec("invoke_skill", "skill_name, method, …", "wywołaj metodę skilla", (), "Skille"),
]

_ALIASES: Dict[str, str] = {}
for _t in TOOLS:
    _ALIASES[_t.name] = _t.name
    for _a in _t.aliases:
        _ALIASES[_a] = _t.name

ALL_TOOL_NAMES = frozenset(_ALIASES)
FILE_WRITE_TOOLS = frozenset({"write_file"})


def canonical_name(name: str) -> str:
    """Map an alias (or unknown name) to the canonical tool name; unknown names are returned unchanged."""
    return _ALIASES.get((name or "").strip(), (name or "").strip())


def tools_prompt(compact: bool = False) -> str:
    """compact=True: names and arguments only (≈1/3 of the size) — for cloud models with a small per-minute budget."""
    if compact:
        lines = [
            "## NARZĘDZIA",
            'Wywołanie: <tool_call>{"name": "nazwa", "arguments": {"argument": "wartość"}}</tool_call> — jedno na blok. '
            "Wynik przyjdzie jako [WYNIK NARZĘDZIA …]; nie wymyślaj go. Operacje root zatwierdza użytkownik. "
            "Pracujesz OFFLINE — nie masz dostępu do internetu; gdy pytanie wymaga danych z sieci, powiedz to wprost.",
        ]
        groups: Dict[str, List[str]] = {}
        for t in TOOLS:
            groups.setdefault(t.group, []).append(f"{t.name}({t.signature})")
        lines += [f"[{g}] " + "; ".join(items) for g, items in groups.items()]
        return "\n".join(lines)
    lines = [
        "## NARZĘDZIA",
        "Aby użyć narzędzia, odpowiedz dokładnie w formacie (poprawny JSON, jedno wywołanie na blok):",
        '<tool_call>{"name": "nazwa_narzędzia", "arguments": {"argument": "wartość"}}</tool_call>',
        "Po wywołaniu dostaniesz wynik jako wiadomość [WYNIK NARZĘDZIA …]; wtedy odpowiedz użytkownikowi po polsku, "
        "interpretując wynik. Nie wymyślaj wyników — jeśli narzędzie zwróciło błąd, powiedz o tym.",
        "Operacje root (zmiany usług, zapora, usuwanie pakietów) system zatwierdza z użytkownikiem — możesz je wywoływać.",
        "Pracujesz OFFLINE, bez dostępu do internetu. Nie masz "
        "wyszukiwarki, poczty, pogody, wiadomości, map ani kalendarza — gdy pytanie wymaga takich danych, powiedz to wprost.",
        "Dostępne narzędzia:",
    ]
    group = None
    for t in TOOLS:
        if t.group != group:
            group = t.group
            lines.append(f"[{group}]")
        lines.append(f"- {t.name}({t.signature}) — {t.description}")
    return "\n".join(lines)
