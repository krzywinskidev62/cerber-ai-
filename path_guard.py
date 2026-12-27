"""
Protected places on disk — path_guard.py
The assistant's file tools may touch any path, so the ones that hold secrets or decide what runs
at login always need the user's explicit OK:
- secrets (keys, passwords, browser profiles, shell history): reading them would hand them to the model,
  which may be a cloud service;
- start-up and self-configuration (shell rc files, autostart, systemd units, the assistant's own code
  and config): writing there changes what runs on the computer later, unseen.
"""
from __future__ import annotations

import os
import tempfile
from pathlib import Path
from typing import Optional

HOME = Path.home()

SECRET_DIRS = [
    ".ssh", ".gnupg", ".local/share/keyrings", ".password-store", ".pki", ".mozilla", ".thunderbird",
    ".config/BraveSoftware", ".config/google-chrome", ".config/chromium", ".config/microsoft-edge",
    ".aws", ".azure", ".kube", ".docker", ".config/gcloud", ".config/gh", ".config/rclone", ".claude",
    ".local/share/friday-assistant/google",
]
SECRET_FILES = [
    ".netrc", ".git-credentials", ".pgpass", ".bash_history", ".zsh_history", ".python_history",
    ".local/share/recently-used.xbel", ".config/hub",
]
SECRET_SYSTEM = ["/etc/shadow", "/etc/gshadow", "/etc/sudoers", "/etc/sudoers.d", "/root"]
SECRET_SUFFIXES = (".pem", ".key", ".p12", ".pfx", ".kdbx", ".asc", ".gpg")
SECRET_NAMES = (".env", "id_rsa", "id_ed25519", "id_ecdsa", "credentials.json", "token.json")

STARTUP_PATHS = [
    ".bashrc", ".bash_profile", ".bash_login", ".bash_logout", ".profile", ".zshrc", ".zprofile", ".zshenv",
    ".xprofile", ".xinitrc", ".xsession", ".pam_environment", ".inputrc",
    ".config/autostart", ".config/systemd", ".config/environment.d", ".config/containers/systemd",
    ".config/fish", ".local/bin", ".local/share/applications", ".local/share/gnome-shell/extensions",
    ".local/share/systemd", ".config/friday-assistant", ".local/share/friday-assistant",
    ".vscode/extensions", ".config/Code/User/settings.json",
]
SYSTEM_PREFIXES = ["/etc", "/usr", "/boot", "/var", "/opt", "/bin", "/sbin", "/lib", "/lib64", "/srv"]


def _resolve(raw: str, base: Optional[Path] = None) -> Path:
    p = Path(os.path.expandvars(os.path.expanduser(str(raw).strip())))
    if not p.is_absolute():
        p = (base or Path.cwd()) / p
    try:
        return p.resolve()           # follows symlinks: a link inside the workspace pointing at ~/.ssh is still ~/.ssh
    except OSError:
        return p.absolute()


def _under(path: Path, root: Path) -> bool:
    return path == root or root in path.parents


def _secret_reason(p: Path) -> Optional[str]:
    for d in SECRET_DIRS:
        if _under(p, HOME / d):
            return f"katalog z sekretami (~/{d})"
    for f in SECRET_FILES:
        if p == HOME / f:
            return f"plik z sekretami (~/{f})"
    for s in SECRET_SYSTEM:
        if _under(p, Path(s)):
            return f"plik systemowy z hasłami ({s})"
    name = p.name.lower()
    if name.endswith(SECRET_SUFFIXES) or name in SECRET_NAMES or name.startswith(".env."):
        return f"plik z kluczami lub hasłami ({p.name})"
    return None


def read_reason(raw: str, base: Optional[Path] = None) -> Optional[str]:
    """Why reading this path needs confirmation, or None when it is an ordinary file."""
    if not str(raw or "").strip():
        return None
    return _secret_reason(_resolve(raw, base))


def write_reason(raw: str, base: Optional[Path] = None) -> Optional[str]:
    """Why writing (creating, editing) this path needs confirmation, or None."""
    if not str(raw or "").strip():
        return None
    p = _resolve(raw, base)
    secret = _secret_reason(p)
    if secret:
        return secret
    for s in STARTUP_PATHS:
        if _under(p, HOME / s):
            return f"miejsce startowe lub konfiguracja (~/{s}) — zmiana wpływa na to, co uruchamia się później"
    for s in SYSTEM_PREFIXES:
        if _under(p, Path(s)):
            return f"katalog systemowy ({s})"
    free_roots = [HOME, Path("/mnt"), Path("/run/media"), Path("/tmp"), Path(tempfile.gettempdir()).resolve()]
    if not any(_under(p, r) for r in free_roots):
        return f"ścieżka poza katalogiem domowym ({p})"
    return None
