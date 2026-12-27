#!/usr/bin/env bash
set -e

# ==============================================================================
# F.R.I.D.A.Y. - Portable Distribution & AppImage / PyInstaller Builder
# ==============================================================================

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
BUILD_DIR="$SCRIPT_DIR/build_dist"
DIST_DIR="$SCRIPT_DIR/dist"

echo "======================================================================"
echo "🛠️ Budowanie samodzielnej, jednoplikowej dystrybucji F.R.I.D.A.Y."
echo "======================================================================"

# 1. Sprawdzanie środowiska i PyInstaller
PYTHON_BIN="$SCRIPT_DIR/friday_env/bin/python3"
if [ ! -f "$PYTHON_BIN" ]; then
    PYTHON_BIN="python3"
fi

if [ -d "$SCRIPT_DIR/friday_env/lib64" ]; then
    export LD_LIBRARY_PATH="$SCRIPT_DIR/friday_env/lib64:${LD_LIBRARY_PATH}"
fi

echo "🔍 Sprawdzanie dostępności PyInstaller..."
if ! "$PYTHON_BIN" -m pyinstaller --version >/dev/null 2>&1; then
    echo "📥 Instalacja PyInstaller w środowisku roboczym..."
    "$PYTHON_BIN" -m pip install pyinstaller --quiet
fi

# 2. Przygotowywanie katalogów budowania
mkdir -p "$BUILD_DIR"
mkdir -p "$DIST_DIR"

# 3. Uruchamianie kompilacji PyInstaller
echo "📦 Kompilacja pakietu w pojedynczy plik wykonywalny..."

"$PYTHON_BIN" -m pyinstaller \
    --name="FRIDAY-x86_64.AppImage" \
    --onefile \
    --windowed \
    --clean \
    --noconfirm \
    --add-data="resources:resources" \
    --add-data="config.yaml:." \
    --icon="resources/friday-assistant.png" \
    --distpath="$DIST_DIR" \
    --workpath="$BUILD_DIR" \
    "$SCRIPT_DIR/friday.py"

echo "======================================================================"
echo "✅ Gotowe! Utworzono plik wykonywalny AppImage / Standalone Portable:"
echo "👉 $DIST_DIR/FRIDAY-x86_64.AppImage"
echo "======================================================================"
echo "Możesz przenieść ten plik na dowolny system Linux i uruchomić go bez instalacji:"
echo "   chmod +x $DIST_DIR/FRIDAY-x86_64.AppImage"
echo "   ./$DIST_DIR/FRIDAY-x86_64.AppImage"
