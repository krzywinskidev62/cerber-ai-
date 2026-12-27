#!/usr/bin/env bash
# Launcher script for F.R.I.D.A.Y. iMessage Glassmorphism Desktop UI
CDIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

# If executed as root, drop privileges to normal desktop user for GUI display access
if [ "$EUID" -eq 0 ]; then
    TARGET_USER="${SUDO_USER:-$(id -un 1000)}"
    TARGET_UID=$(id -u "$TARGET_USER" 2>/dev/null || echo "1000")
    echo "⚠️ Uruchamianie z konta root. Przełączanie na użytkownika $TARGET_USER dla sesji graficznej..."
    exec sudo -u "$TARGET_USER" DISPLAY="${DISPLAY:-:0}" WAYLAND_DISPLAY="${WAYLAND_DISPLAY:-wayland-0}" XDG_RUNTIME_DIR="/run/user/$TARGET_UID" LD_LIBRARY_PATH="$CDIR/friday_env/lib64:$LD_LIBRARY_PATH" "$CDIR/friday_env/bin/python3" "$CDIR/friday.py" "$@"
fi

VENV_LIB_DIR="$HOME/.local/share/friday-assistant/venv/lib"
VENV_LIB64_DIR="$HOME/.local/share/friday-assistant/venv/lib64"
ENV_LD="$CDIR/friday_env/lib64:$VENV_LIB_DIR:$VENV_LIB64_DIR:$LD_LIBRARY_PATH"
export LD_LIBRARY_PATH="$ENV_LD"

FIREJAIL_BIN=$(command -v firejail 2>/dev/null || echo "/usr/bin/firejail")
PROFILE_FILE="$HOME/.config/firejail/friday-assistant.profile"
if [ ! -f "$PROFILE_FILE" ] && [ -f "$CDIR/resources/friday-assistant.profile" ]; then
    PROFILE_FILE="$CDIR/resources/friday-assistant.profile"
fi

PYTHON_BIN="$CDIR/friday_env/bin/python3"
if [ ! -f "$PYTHON_BIN" ]; then
    PYTHON_BIN="$HOME/.local/share/friday-assistant/venv/bin/python3"
fi

# The binary may be executable (group "firejail") while /etc/firejail/firejail.users still refuses the user.
if [ -z "$FRIDAY_NO_FIREJAIL" ] && [ -x "$FIREJAIL_BIN" ] && "$FIREJAIL_BIN" --quiet --noprofile /bin/true >/dev/null 2>&1; then
    echo "🔒 Uruchamianie F.R.I.D.A.Y. w sandboxie Firejail..."
    if [ -f "$PROFILE_FILE" ]; then
        exec "$FIREJAIL_BIN" --profile="$PROFILE_FILE" --env=LD_LIBRARY_PATH="$ENV_LD" "$PYTHON_BIN" "$CDIR/friday.py" "$@"
    else
        exec "$FIREJAIL_BIN" --noprofile --env=LD_LIBRARY_PATH="$ENV_LD" "$PYTHON_BIN" "$CDIR/friday.py" "$@"
    fi
else
    if [ -z "$FRIDAY_NO_FIREJAIL" ] && [ -f "$FIREJAIL_BIN" ]; then
        echo "⚠️ Firejail nie pozwala temu użytkownikowi na uruchomienie sandboxa — start bez sandboxa."
        echo "💡 Aby włączyć sandbox: echo \"$USER\" | sudo tee -a /etc/firejail/firejail.users"
    fi
    exec "$PYTHON_BIN" "$CDIR/friday.py" "$@"
fi
