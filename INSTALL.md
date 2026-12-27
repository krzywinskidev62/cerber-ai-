# F.R.I.D.A.Y. - Instrukcja Instalacji i Integracji ze Środowiskiem Linux

**F.R.I.D.A.Y.** (*Female Replacement Intelligent Digital Assistant Youth*) to autonomiczny, lokalny asystent AI dla systemu Linux, w pełni zintegrowany ze środowiskiem graficznym (KDE Plasma, GNOME, XFCE i inne).

---

## 🚀 1. Szybka Instalacja Jednym Poleceniem

Aby zainstalować asystenta w systemie w sposób natywny (z odizolowanym środowiskiem Python, skrótem w menu aplikacji i komendą w terminalu), uruchom w katalogu projektu:

```bash
chmod +x install.sh
./install.sh
```

### Co robi skrypt `install.sh`?
1. Tworzy bezpieczne, odizolowane środowisko wirtualne Python w `~/.local/share/friday-assistant/venv`.
2. Instaluje wszystkie niezbędne biblioteki (PyQt6, faster-whisper, ollama, mss itp.).
3. Kopiuje pliki programu, motywy oraz ikony do `~/.local/share/friday-assistant/`.
4. Instaluje dedykowany profil Firejail w `~/.config/firejail/friday-assistant.profile`.
5. Tworzy skróty wykonywalne `~/.local/bin/friday` oraz `~/.local/bin/fridaycli`, które automatycznie uruchamiają aplikację w piaskownicy **Firejail**.
6. Instaluje oficjalną ikonę w `~/.local/share/icons/hicolor/` oraz plik `.desktop` w `~/.local/share/applications/friday-assistant.desktop`.
7. Odświeża pamięć podręczną menu systemowego (`update-desktop-database` oraz `gtk-update-icon-cache`).

---

## 🔒 2. Piaskownica Firejail (Sandbox)

F.R.I.D.A.Y. zawsze uruchamia się wewnątrz odizolowanego środowiska **Firejail Sandbox**.

> [!NOTE]
> W systemie openSUSE plik wykonywalny Firejail wymaga przynależności użytkownika do grupy `firejail` lub uprawnień SUID. Jeśli Firejail zgłasza błąd uprawnień, wykonaj jedno z poniższych poleceń:
> ```bash
> sudo usermod -aG firejail $USER
> # Następnie zaloguj się ponownie, lub:
> sudo chmod 4755 /usr/bin/firejail
> ```

## 🖥️ 2. Integracja ze Środowiskiem Graficznym & Dockiem

- **Uruchamianie z menu:** Wciśnij klawisz `Super` (Windows) i wpisz **F.R.I.D.A.Y.** – ikona pojawi się w sekcji *Narzędzia / System / Programowanie*.
- **Przypinanie do docka:** Po uruchomieniu kliknij prawym przyciskiem myszy na ikonę w docku (GNOME Dash / KDE Panel) i wybierz *Przypnij do paska zadań* (dzięki parametrowi `StartupWMClass=friday-assistant` okno łączy się ściśle z własną ikoną).
- **Uruchamianie z terminala:**
  ```bash
  friday
  ```

---

## ⚡ 3. Zarządzanie Autostartem

Asystenta można skonfigurować tak, aby uruchamiał się automatycznie wraz ze startem systemu:
1. Otwórz panel ustawień F.R.I.D.A.Y. klikając ikonę ⚙️ w prawym górnym rogu okna.
2. Zaznacz opcję **Uruchamiaj automatycznie przy starcie systemu**.
3. Zapisz ustawienia. Alternatywnie plik autostartu generowany jest w `~/.config/autostart/friday-assistant.desktop`.

---

## 🧰 4. Tworzenie Wersji Przenośnej (AppImage / Standalone)

Jeśli chcesz wygenerować jednoplikowy, przenośny plik wykonywalny, który można uruchomić na dowolnym systemie Linux bez konieczności wcześniejszej instalacji Pythona:

```bash
chmod +x build_appimage.sh
./build_appimage.sh
```

Gotowy plik zostanie zapisany w katalogu:
`dist/FRIDAY-x86_64.AppImage`

Uruchomienie pakietu portable:
```bash
chmod +x dist/FRIDAY-x86_64.AppImage
./dist/FRIDAY-x86_64.AppImage
```

---

## 🗑️ 5. Odinstalowanie Programu

Aby całkowicie i czysto usunąć F.R.I.D.A.Y. z systemu (wraz ze środowiskiem venv, ikonicznym skrótem i autostartem):

```bash
chmod +x uninstall.sh
./uninstall.sh
```
