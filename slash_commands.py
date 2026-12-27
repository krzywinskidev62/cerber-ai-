#!/usr/bin/env python3
"""
F.R.I.D.A.Y. slash commands — slash_commands.py

One list of the "/" commands with their arguments, descriptions and sub-commands, used for:
  • the suggestion popup in the chat window (type "/" → filtered list, ↑/↓, Tab/Enter, Esc),
  • Tab completion in the terminal client (readline),
  • /help in both.
`where` says where a command works: "both", "gui" (chat window only) or "cli" (terminal only).
"""
from __future__ import annotations

from typing import Dict, List, NamedTuple, Tuple


class Cmd(NamedTuple):
    name: str
    args: str
    desc: str
    subs: Tuple[str, ...] = ()
    where: str = "both"


COMMANDS: List[Cmd] = [
    Cmd("/help", "", "lista poleceń"),
    Cmd("/agent", "<zadanie>", "zespół agentów: planista → programista → audytor (kod zapisany, nie uruchamiany)"),
    Cmd("/system", "[zasoby|czysc|autostart|uslugi|procesy|tle|pakiety|aplikacje|repo|okno]",
        "opiekun systemu (jak Stacer)",
        ("zasoby", "czysc", "autostart", "uslugi", "procesy", "tle", "pakiety", "aplikacje", "repo", "okno")),
    Cmd("/numer", "<numer telefonu>", "numer offline: typ, operator, rejestr UKE/BNetzA, mapa regionu"),
    Cmd("/ksiazka", "[lista|zablokowane|dodaj|zablokuj|usun|import|rejestr]", "Twoja książka numerów",
        ("lista", "zablokowane", "dodaj", "zablokuj", "usun", "import", "rejestr")),
    Cmd("/tapeta", "[zmien|nastepna|losowa|logo]", "tapeta okna F.R.I.D.A.Y.", ("zmien", "nastepna", "losowa", "logo"), "gui"),
    Cmd("/briefing", "", "briefing: kontrola stanu systemu"),
    Cmd("/models", "", "lista modeli Ollama"),
    Cmd("/model", "<nazwa>", "zmień model językowy"),
    Cmd("/service", "[on|off|logs]", "F.R.I.D.A.Y. jako usługa systemd (autostart)", ("on", "off", "logs")),
    Cmd("/files", "", "pliki projektu w katalogu roboczym", (), "cli"),
    Cmd("/read", "<plik>", "odczytaj plik do kontekstu", (), "cli"),
    Cmd("/search", "<fraza>", "szukaj w kodzie projektu", (), "cli"),
    Cmd("/reveal", "<plik> [linia]", "otwórz plik w VS Code", (), "cli"),
    Cmd("/watch", "[start|stop]", "nasłuchiwanie zmian plików", ("start", "stop"), "cli"),
    Cmd("/apps", "[fraza]", "zainstalowane aplikacje", (), "cli"),
    Cmd("/window", "", "aktywne i otwarte okna", (), "cli"),
    Cmd("/voice", "", "polecenie głosowe z mikrofonu", (), "cli"),
    Cmd("/tts", "[on|off|test]", "synteza mowy", ("on", "off", "test"), "cli"),
    Cmd("/cofnij", "", "cofnij ostatnie zmiany strony", (), "cli"),
    Cmd("/status", "", "stan katalogu roboczego", (), "cli"),
    Cmd("/profile", "[nazwa|list|off]", "profil narzędzi bezpieczeństwa", ("list", "off"), "cli"),
    Cmd("/clear", "", "wyczyść ekran", (), "cli"),
]
BY_NAME: Dict[str, Cmd] = {c.name: c for c in COMMANDS}
SUB_DESC: Dict[str, str] = {
    "/system zasoby": "CPU, RAM, dysk i sieć z ostatniej minuty", "/system czysc": "co można bezpiecznie wyczyścić",
    "/system autostart": "programy uruchamiane przy logowaniu", "/system uslugi": "usługi systemd (fraza filtruje)",
    "/system procesy": "procesy zużywające najwięcej CPU", "/system tle": "programy działające w tle — do zakończenia",
    "/system pakiety": "wadliwe, osierocone i niepotrzebne pakiety", "/system aplikacje": "aplikacje do odinstalowania",
    "/system repo": "repozytoria zypper", "/system okno": "otwórz okno 🛠️ System",
    "/ksiazka lista": "wszystkie zapisane numery", "/ksiazka zablokowane": "numery oznaczone jako spam/oszustwo",
    "/ksiazka dodaj": "dodaj NUMER nazwa", "/ksiazka zablokuj": "zablokuj NUMER", "/ksiazka usun": "usuń NUMER",
    "/ksiazka import": "import kontaktów z pliku .vcf", "/ksiazka rejestr": "pobierz aktualne rejestry UKE/BNetzA",
    "/tapeta zmien": "otwórz wybór tapety", "/tapeta nastepna": "następna tapeta", "/tapeta losowa": "losowa tapeta",
    "/tapeta logo": "wróć do logo krzywińskidev.pl",
    "/service on": "uruchamiaj F.R.I.D.A.Y. przy starcie", "/service off": "wyłącz usługę i autostart",
    "/service logs": "ostatnie wpisy dziennika usługi",
}


def available(where: str) -> List[Cmd]:
    return [c for c in COMMANDS if c.where in ("both", where)]


def suggest(text: str, where: str = "gui", limit: int = 16) -> List[Tuple[str, str, str]]:
    """Suggestions for what is typed: [(completion, hint, description)].
    '/sy' → [('/system', '[zasoby|…]', 'opiekun…')]; '/system t' → [('/system tle', '', '/system')]; plain text → []."""
    if not text.startswith("/") or "\n" in text:
        return []
    cmds = available(where)
    if " " not in text:
        typed = text.lower()
        exact = [c for c in cmds if c.name.startswith(typed)]
        fuzzy = [c for c in cmds if c not in exact and typed[1:] and typed[1:] in c.name]
        return [(c.name, c.args, c.desc) for c in exact + fuzzy][:limit]
    head, _, rest = text.partition(" ")
    cmd = BY_NAME.get(head.lower())
    if cmd is None or cmd not in cmds or not cmd.subs or " " in rest.strip():
        return []
    token = rest.lower()
    return [(f"{cmd.name} {s}", "", SUB_DESC.get(f"{cmd.name} {s}", cmd.desc))
            for s in cmd.subs if s.startswith(token) and s != token][:limit]


def help_text(where: str) -> str:
    rows = [f"  {c.name} {c.args}".rstrip().ljust(44) + f" — {c.desc}" for c in available(where)]
    return "Polecenia (wpisz „/”, a pokażę podpowiedzi):\n" + "\n".join(rows)


def readline_completer(where: str = "cli"):
    """A readline completer: Tab after '/sy' → '/system ', after '/system t' → '/system tle'."""
    def complete(text: str, state: int):
        try:
            import readline
            line = readline.get_line_buffer()
        except ImportError:
            line = text
        options = [s[0] + " " for s in suggest(line, where, limit=50)]
        if " " in line:                                  # readline replaces only the current word
            options = [o.split(" ", 1)[1] for o in options]
        return options[state] if state < len(options) else None
    return complete
