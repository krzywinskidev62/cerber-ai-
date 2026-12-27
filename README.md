# Cerber AI

Lokalny asystent AI dla Linuksa (openSUSE Tumbleweed, GNOME), działający na modelach [Ollama](https://ollama.com).
W kodzie i interfejsie asystent nosi nazwę **F.R.I.D.A.Y.**

Ta wersja nie zawiera konektorów do usług zewnętrznych: nie ma giełdy, poczty, modeli w chmurze ani integracji
z kontami. Nie wymaga kluczy API. `offline_guard.py` blokuje w procesie asystenta połączenia poza ten komputer.

## Co potrafi

- **Czat i narzędzia**: okno PyQt6 (`main.py`) oraz klient terminalowy (`cli.py`)
- **Praca z kodem**: odczyt i edycja plików, wyszukiwanie, uruchamianie testów, etapowa rozbudowa stron WWW
- **`/agent`**: potok planista → programista → audytor; kod jest zapisywany, nie uruchamiany
- **Opiekun systemu**: zasoby, czyszczenie, autostart, usługi systemd, procesy, pakiety i repozytoria zypper
- **Głos**: rozpoznawanie mowy (Faster-Whisper) i synteza (Piper), lokalnie
- **Obraz**: analiza zrzutów ekranu i plików, lokalne generowanie grafik, rolki przez FFmpeg
- **Baza wiedzy (RAG)**: pliki z `~/.local/share/friday-assistant/knowledge`
- **Numery telefonów**: typ, operator i region z rejestrów UKE/BNetzA zapisanych w repozytorium, prywatna książka numerów
- **Bezpiecznik**: niebezpieczne polecenia wymagają potwierdzenia

## Instalacja

```bash
sudo zypper in python3 python3-pip ripgrep ffmpeg ollama
sudo systemctl enable --now ollama
ollama pull gemma4:latest

git clone https://github.com/krzywinskidev62/cerber-ai-.git
cd cerber-ai-
./install.sh
```

Potem `friday` uruchamia okno, a `fridaycli` klienta terminalowego. Szczegóły: [INSTALL.md](INSTALL.md).

Głos Piper pobiera się osobno: pliki `pl_PL-gosia-medium.onnx` i `.onnx.json` umieść w
`~/.local/share/friday-assistant/piper/`.

## Konfiguracja

Domyślne ustawienia są w `config.yaml`, własne w `~/.config/friday/config.yaml`.
Rolę asystenta opisuje `resources/system_prompt.md`.

## Co mimo to korzysta z sieci

- `install.sh` pobiera pakiety Pythona, a `tools/install_image_model.py` model graficzny.
- Aktualizacja rejestrów numeracji pobiera publiczne pliki UKE i BNetzA, po potwierdzeniu.
- Starsze, samodzielne programy `gemma_cli.py`, `gemma_agent.py`, `gemma_pro_cli.py`, `gemma_suse_agent.py`
  i `antigravity_gemma_agent.py` mają własną wyszukiwarkę internetową i nie są objęte `offline_guard`.
- Polecenia uruchamiane w terminalu przez asystenta są osobnymi procesami i mogą korzystać z sieci.

## Testy

```bash
FRIDAY_E2E_OFFLINE=1 python3 tests/test_friday_e2e.py
```

## Dane

Mapy: Natural Earth (domena publiczna). Rejestry numeracji: UKE i Bundesnetzagentur
(źródła w `resources/numbering/SOURCES.txt`).
