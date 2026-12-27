#!/usr/bin/env bash
# Skrypt automatycznej konfiguracji autostartu F.R.I.D.A.Y. po starcie systemu openSUSE Tumbleweed
CDIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
AUTOSTART_DIR="$HOME/.config/autostart"

mkdir -p "$AUTOSTART_DIR"

DESKTOP_FILE="$AUTOSTART_DIR/friday.desktop"

cat << EOF > "$DESKTOP_FILE"
[Desktop Entry]
Type=Application
Name=F.R.I.D.A.Y. System Assistant
Comment=Autonomiczny Asystent Systemowy F.R.I.D.A.Y. (Linux Local Copilot)
Exec=$CDIR/run_friday.sh
Icon=utilities-terminal
Terminal=false
Categories=Utility;Development;System;
X-GNOME-Autostart-enabled=true
X-KDE-autostart-after=panel
EOF

chmod +x "$DESKTOP_FILE"
chmod +x "$CDIR/run_friday.sh"

echo "✅ Autostart F.R.I.D.A.Y. został pomyślnie skonfigurowany!"
echo "Plik autostartu: $DESKTOP_FILE"
