#!/usr/bin/env bash
set -e

# ==============================================================================
# F.R.I.D.A.Y. - Linux Application Uninstaller
# ==============================================================================

APP_NAME="friday-assistant"
INSTALL_DIR="$HOME/.local/share/$APP_NAME"
BIN_FILE="$HOME/.local/bin/friday"
CLI_BIN_FILE="$HOME/.local/bin/fridaycli"
FIREJAIL_PROFILE="$HOME/.config/firejail/friday-assistant.profile"
APP_DIR="$HOME/.local/share/applications"
DESKTOP_FILE="$APP_DIR/friday-assistant.desktop"
AUTOSTART_FILE="$HOME/.config/autostart/friday-assistant.desktop"
LEGACY_AUTOSTART="$HOME/.config/autostart/friday.desktop"
ICON_SVG="$HOME/.local/share/icons/hicolor/scalable/apps/friday-assistant.svg"
ICON_PNG="$HOME/.local/share/icons/hicolor/256x256/apps/friday-assistant.png"

echo "======================================================================"
echo "🗑️ Odinstalowywanie F.R.I.D.A.Y. Asystenta Systemowego..."
echo "======================================================================"

# 1. Usunięcie plików aplikacji i venv
if [ -d "$INSTALL_DIR" ]; then
    echo "❌ Usuwanie katalogu aplikacji: $INSTALL_DIR"
    rm -rf "$INSTALL_DIR"
fi

# 2. Usunięcie binarek
if [ -f "$BIN_FILE" ]; then
    echo "❌ Usuwanie polecenia systemowego: $BIN_FILE"
    rm -f "$BIN_FILE"
fi

if [ -f "$CLI_BIN_FILE" ]; then
    echo "❌ Usuwanie polecenia systemowego CLI: $CLI_BIN_FILE"
    rm -f "$CLI_BIN_FILE"
fi

if [ -f "$FIREJAIL_PROFILE" ]; then
    echo "❌ Usuwanie profilu Firejail: $FIREJAIL_PROFILE"
    rm -f "$FIREJAIL_PROFILE"
fi

# 3. Usunięcie skrótów desktop i autostartu
if [ -f "$DESKTOP_FILE" ]; then
    echo "❌ Usuwanie pliku .desktop: $DESKTOP_FILE"
    rm -f "$DESKTOP_FILE"
fi

if [ -f "$AUTOSTART_FILE" ]; then
    echo "❌ Usuwanie autostartu: $AUTOSTART_FILE"
    rm -f "$AUTOSTART_FILE"
fi

if [ -f "$LEGACY_AUTOSTART" ]; then
    rm -f "$LEGACY_AUTOSTART"
fi

# 4. Usunięcie ikon
if [ -f "$ICON_SVG" ]; then
    echo "❌ Usuwanie ikony SVG: $ICON_SVG"
    rm -f "$ICON_SVG"
fi

if [ -f "$ICON_PNG" ]; then
    echo "❌ Usuwanie ikony PNG: $ICON_PNG"
    rm -f "$ICON_PNG"
fi

# 5. Odświeżenie bazy skrótów
echo "🔄 Odświeżanie pamięci podręcznej menu systemowego..."
if command -v update-desktop-database >/dev/null 2>&1; then
    update-desktop-database "$APP_DIR" 2>/dev/null || true
fi
if command -v gtk-update-icon-cache >/dev/null 2>&1; then
    gtk-update-icon-cache -f -t "$HOME/.local/share/icons/hicolor" 2>/dev/null || true
fi

echo "======================================================================"
echo "✅ F.R.I.D.A.Y. został w całości usunięty z systemu!"
echo "======================================================================"
