#!/usr/bin/env bash
set -e

# ==============================================================================
# F.R.I.D.A.Y. - Native Linux Application Installer
# ==============================================================================

APP_NAME="friday-assistant"
INSTALL_DIR="$HOME/.local/share/$APP_NAME"
VENV_DIR="$INSTALL_DIR/venv"
BIN_DIR="$HOME/.local/bin"
BIN_FILE="$BIN_DIR/friday"
APP_DIR="$HOME/.local/share/applications"
DESKTOP_FILE="$APP_DIR/friday-assistant.desktop"
ICON_SCALABLE_DIR="$HOME/.local/share/icons/hicolor/scalable/apps"
ICON_256_DIR="$HOME/.local/share/icons/hicolor/256x256/apps"

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

echo "======================================================================"
echo "🚀 Instalaor F.R.I.D.A.Y. - Autonomicznego Asystenta Systemowego AI"
echo "======================================================================"
echo "Katalog docelowy: $INSTALL_DIR"

# 1. Tworzenie struktury katalogów
mkdir -p "$INSTALL_DIR"
mkdir -p "$BIN_DIR"
mkdir -p "$APP_DIR"
mkdir -p "$ICON_SCALABLE_DIR"
KNOWLEDGE_DIR="$INSTALL_DIR/knowledge"
mkdir -p "$KNOWLEDGE_DIR"
mkdir -p "$ICON_256_DIR"

# 2. Kopiowanie plików aplikacji
echo "📦 Kopiowanie plików aplikacji..."
cp -r "$SCRIPT_DIR"/*.py "$INSTALL_DIR/" 2>/dev/null || true
if [ ! -f "$INSTALL_DIR/config.yaml" ]; then
    cp -r "$SCRIPT_DIR"/config.yaml "$INSTALL_DIR/" 2>/dev/null || true
fi
cp -r "$SCRIPT_DIR"/requirements.txt "$INSTALL_DIR/" 2>/dev/null || true
for subdir in core resources modules tools; do
    if [ -d "$SCRIPT_DIR/$subdir" ]; then
        cp -rf "$SCRIPT_DIR/$subdir" "$INSTALL_DIR/"
    fi
done

# 3. Tworzenie i izolacja środowiska wirtualnego Python
echo "🐍 Tworzenie środowiska wirtualnego Python (venv)..."
if [ ! -d "$VENV_DIR" ]; then
    python3 -m venv "$VENV_DIR"
fi

# openSUSE / SUSE Fix for Qt6 libgthread symlink inside venv
if [ -d "/usr/lib64" ] && [ -f "/usr/lib64/libglib-2.0.so.0" ]; then
    VENV_LIB64="$VENV_DIR/lib64"
    if [ -d "$VENV_LIB64" ]; then
        if [ ! -f "$VENV_LIB64/libgthread-2.0.so.0" ]; then
            ln -sf /usr/lib64/libglib-2.0.so.0 "$VENV_LIB64/libgthread-2.0.so.0" 2>/dev/null || true
        fi
    fi
fi

# Instalacja zależności
echo "📥 Instalacja bibliotek z requirements.txt..."
"$VENV_DIR/bin/pip" install --upgrade pip setuptools wheel --quiet 2>/dev/null || true
if ! "$VENV_DIR/bin/pip" install -r "$INSTALL_DIR/requirements.txt" --quiet 2>/dev/null; then
    echo "⚠️ Wykryto brak kółek dla starszych zależności w Python 3.13. Instalowanie pakietów z odpornością na błędy..."
    while IFS= read -r pkg || [ -n "$pkg" ]; do
        [[ -z "$pkg" || "$pkg" =~ ^# ]] && continue
        echo "  - Instalowanie: $pkg"
        "$VENV_DIR/bin/pip" install "$pkg" --quiet 2>/dev/null || "$VENV_DIR/bin/pip" install "$pkg" --no-deps --quiet 2>/dev/null || true
    done < "$INSTALL_DIR/requirements.txt"
fi

# 4. Instalacja profilu Firejail oraz tworzenie poleceń wykonywalnych w ~/.local/bin/
FIREJAIL_CFG_DIR="$HOME/.config/firejail"
mkdir -p "$FIREJAIL_CFG_DIR"
if [ -f "$SCRIPT_DIR/resources/friday-assistant.profile" ]; then
    cp "$SCRIPT_DIR/resources/friday-assistant.profile" "$FIREJAIL_CFG_DIR/friday-assistant.profile"
    echo "🔒 Zainstalowano profil Firejail w $FIREJAIL_CFG_DIR/friday-assistant.profile"
fi

# Launchers use Firejail only when it actually works for this user: on openSUSE the binary
# is executable for the "firejail" group, but /etc/firejail/firejail.users may still refuse the user.
write_launcher() {
    local target="$1" entry="$2"
    cat << 'EOF' > "$target"
#!/usr/bin/env bash
INSTALL_DIR="$HOME/.local/share/friday-assistant"
VENV_DIR="$INSTALL_DIR/venv"
ENTRY="__ENTRY__"

ENV_LD="$VENV_DIR/lib:$VENV_DIR/lib64:${LD_LIBRARY_PATH}"
export LD_LIBRARY_PATH="$ENV_LD"
export PWD="${PWD:-$(pwd)}"

# Started from the menu/dock (no terminal): keep a log so failures are visible.
if [ ! -t 1 ]; then
    LOG_DIR="$HOME/.cache/friday-assistant"
    mkdir -p "$LOG_DIR"
    exec >>"$LOG_DIR/friday.log" 2>&1
    echo "=== $(date '+%F %T') start: $ENTRY $* ==="
fi

FIREJAIL_BIN=$(command -v firejail 2>/dev/null || echo "/usr/bin/firejail")
PROFILE_FILE="$HOME/.config/firejail/friday-assistant.profile"

if [ -z "$FRIDAY_NO_FIREJAIL" ] && [ -x "$FIREJAIL_BIN" ] && "$FIREJAIL_BIN" --quiet --noprofile /bin/true >/dev/null 2>&1; then
    if [ -f "$PROFILE_FILE" ]; then
        exec "$FIREJAIL_BIN" --profile="$PROFILE_FILE" --env=LD_LIBRARY_PATH="$ENV_LD" "$VENV_DIR/bin/python3" "$INSTALL_DIR/$ENTRY" "$@"
    fi
    exec "$FIREJAIL_BIN" --noprofile --env=LD_LIBRARY_PATH="$ENV_LD" "$VENV_DIR/bin/python3" "$INSTALL_DIR/$ENTRY" "$@"
fi

if [ -z "$FRIDAY_NO_FIREJAIL" ] && [ -f "$FIREJAIL_BIN" ]; then
    echo "⚠️ Firejail jest zainstalowany, ale nie pozwala temu użytkownikowi na uruchomienie sandboxa — start bez sandboxa."
    echo "💡 Aby włączyć sandbox: echo \"$USER\" | sudo tee -a /etc/firejail/firejail.users"
fi
exec "$VENV_DIR/bin/python3" "$INSTALL_DIR/$ENTRY" "$@"
EOF
    sed -i "s|__ENTRY__|$entry|" "$target"
    chmod +x "$target"
}

echo "⚙️ Tworzenie polecenia GUI: $BIN_FILE..."
write_launcher "$BIN_FILE" "main.py"

CLI_BIN_FILE="$BIN_DIR/fridaycli"
echo "⚙️ Tworzenie polecenia CLI: $CLI_BIN_FILE..."
write_launcher "$CLI_BIN_FILE" "cli.py"

# 4a. Profile bezpieczeństwa (katalogi narzędzi Kali itp.)
PROFILES_DIR="$INSTALL_DIR/profiles"
mkdir -p "$PROFILES_DIR"
if [ -d "$SCRIPT_DIR/Json do testów" ]; then
    cp "$SCRIPT_DIR/Json do testów/"*.json "$PROFILES_DIR/" 2>/dev/null && \
        echo "🛡️ Skopiowano profile bezpieczeństwa do $PROFILES_DIR"
fi

# 5. Kopiowanie ikon i skrótu .desktop
echo "🎨 Instalacja ikon i pliku skrótu pulpitu..."
if [ -f "$INSTALL_DIR/resources/friday-assistant.svg" ]; then
    cp "$INSTALL_DIR/resources/friday-assistant.svg" "$ICON_SCALABLE_DIR/friday-assistant.svg"
fi
if [ -f "$INSTALL_DIR/resources/friday-assistant.png" ]; then
    cp "$INSTALL_DIR/resources/friday-assistant.png" "$ICON_256_DIR/friday-assistant.png"
fi

cat << EOF > "$DESKTOP_FILE"
[Desktop Entry]
Name=F.R.I.D.A.Y.
Comment=Autonomiczny Asystent Systemowy AI
Exec=$BIN_FILE
Icon=friday-assistant
Terminal=false
Type=Application
Categories=Utility;
StartupWMClass=friday-assistant
Keywords=ai;assistant;ollama;friday;voice;
EOF

chmod +x "$DESKTOP_FILE"

# 6. Odświeżanie bazy skrótów i ikonek systemowych
echo "🔄 Odświeżanie pamięci podręcznej menu systemowego..."
if command -v update-desktop-database >/dev/null 2>&1; then
    update-desktop-database "$APP_DIR" 2>/dev/null || true
fi
if command -v gtk-update-icon-cache >/dev/null 2>&1; then
    gtk-update-icon-cache -f -t "$HOME/.local/share/icons/hicolor" 2>/dev/null || true
fi

# GNOME Shell extension: lets F.R.I.D.A.Y. close single windows on Wayland (loaded after the next log-in)
if command -v gnome-shell >/dev/null 2>&1; then
    echo "🪟 Instalacja rozszerzenia GNOME „F.R.I.D.A.Y. Windows” (zamykanie okien)..."
    "$VENV_DIR/bin/python3" -c "import sys; sys.path.insert(0, '$SCRIPT_DIR'); from window_control import WindowControl; print(WindowControl().install_extension()['message'])" || true
fi

echo "======================================================================"
echo "✅ Instalacja zakończona sukcesem!"
echo "======================================================================"
echo "Dostępne komendy systemowe F.R.I.D.A.Y.:"
echo "1. 'friday'    -> Pełny tryb okienkowy GUI (HUD, czat, głos, panel ustawień)"
echo "2. 'fridaycli' -> Błyskawiczny Terminal Coding Copilot REPL z wstrzykiwaniem kodu"
echo ""
if [[ ":$PATH:" != *":$HOME/.local/bin:"* ]]; then
    echo "⚠️ UWAGA: Upewnij się, że katalog ~/.local/bin znajduje się w Twojej zmiennej PATH:"
    echo "   export PATH=\"\$HOME/.local/bin:\$PATH\""
fi
