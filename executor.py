#!/usr/bin/env python3
"""
F.R.I.D.A.Y. Executor & Safety Switch (BEZPIECZNIK)
Executes terminal commands and system scripts with Human-In-The-Loop (HITL) authorization.
"""

import re
import os
import shlex
import subprocess
from typing import Tuple, Dict, Any, Optional, Callable, List
from config import get_config


# Commands that only look at the system. Anything else — and any chaining, redirection or substitution —
# goes through the confirmation window: a list of forbidden patterns can never be complete, a list of
# allowed read-only programs can. Extra programs: config `executor.safe_commands`.
READ_ONLY_COMMANDS = frozenset({
    "ls", "cat", "head", "tail", "wc", "grep", "egrep", "fgrep", "rg", "pwd", "whoami", "id", "groups", "uname",
    "hostname", "hostnamectl", "uptime", "date", "cal", "df", "du", "free", "lsblk", "lscpu", "lsusb", "lspci",
    "lsmod", "ps", "pgrep", "which", "whereis", "file", "stat", "echo", "printf", "sensors", "nvidia-smi", "tree",
    "find", "git", "systemctl", "journalctl", "ip", "ss", "cut", "sort", "uniq", "tr", "column", "basename",
    "dirname", "realpath", "readlink", "md5sum", "sha1sum", "sha256sum", "diff", "cmp", "nproc", "locale",
    "xdg-user-dir", "snapper", "ollama", "rpm", "zypper", "flatpak", "lsof", "loginctl", "timedatectl", "inxi",
    "neofetch", "fastfetch", "top", "vmstat", "iostat", "dmesg", "printenv", "true", "test", "sleep",
})
_FIND_ACTIONS = {"-exec", "-execdir", "-ok", "-okdir", "-delete", "-fprint", "-fprint0", "-fprintf", "-fls"}
_GIT_READ = {"status", "log", "diff", "show", "branch", "remote", "tag", "blame", "rev-parse", "describe", "shortlog", "ls-files"}
_SYSTEMCTL_READ = {"status", "is-active", "is-enabled", "is-failed", "list-units", "list-unit-files", "list-timers",
                   "show", "cat"}
_ZYPPER_READ = {"search", "se", "info", "if", "list-updates", "lu", "repos", "lr", "patches", "lp", "packages", "pa",
                "--no-refresh", "--non-interactive", "-n"}
_SHELL_SYNTAX = re.compile(r"[;&><`\n]|\$\(|\$\{|\|\|")


def _segment_read_only(argv: List[str], extra: frozenset) -> bool:
    if not argv:
        return False
    prog = argv[0].rsplit("/", 1)[-1]
    args = argv[1:]
    if prog not in READ_ONLY_COMMANDS and prog not in extra:
        return False
    if prog == "find":
        return not any(a in _FIND_ACTIONS for a in args)
    if prog == "sort":
        return not any(a == "-o" or a.startswith("--output") or (a.startswith("-") and not a.startswith("--") and "o" in a) for a in args)
    if prog == "git":
        sub = next((a for a in args if not a.startswith("-")), "")
        return sub in _GIT_READ and "--output" not in " ".join(args)
    if prog == "systemctl":
        sub = next((a for a in args if not a.startswith("-")), "")
        return sub in _SYSTEMCTL_READ or (not sub and "--failed" in args)
    if prog == "zypper":
        # without --no-refresh zypper may refresh its repositories over the internet: that is no longer look-only
        return "--no-refresh" in args and next((a for a in args if not a.startswith("-")), "") in _ZYPPER_READ
    if prog == "ip":
        return not any(a in ("set", "add", "del", "delete", "flush", "change", "replace", "append") for a in args)
    if prog == "snapper":
        changes = {"create", "delete", "rm", "rollback", "undochange", "modify", "cleanup", "set-config",
                   "create-config", "delete-config", "setup-quota"}
        return any(a in ("list", "ls", "list-configs") for a in args) and not any(a in changes for a in args)
    if prog == "ollama":
        return next((a for a in args if not a.startswith("-")), "") in ("list", "ls", "ps", "show")
    if prog == "rpm":
        if not args:
            return False
        if args[0] in ("-V", "-Va", "--verify"):           # verification reads only — but never runs package scriptlets
            return "--noscripts" in args
        if args[0] in ("-e", "--erase"):                    # dependency test of a removal: --test changes nothing
            return "--test" in args
        return args[0].startswith("-q")
    if prog == "flatpak":
        return next((a for a in args if not a.startswith("-")), "") in ("list", "info", "search")
    if prog == "top":
        return "-b" in args or any(a.startswith("-b") for a in args)
    if prog == "nvidia-smi":
        return all(a.startswith(("--query", "--format", "-q", "-L")) or not a.startswith("-") for a in args)
    return True


def is_read_only(command: str, extra: frozenset = frozenset()) -> bool:
    """True when every piece of the (piped) command is a known look-only program with harmless arguments."""
    command = command.strip()
    if not command or _SHELL_SYNTAX.search(command):
        return False
    for part in command.split("|"):
        try:
            argv = shlex.split(part)
        except ValueError:
            return False
        if not _segment_read_only(argv, extra):
            return False
    return True


class SystemExecutor:
    def __init__(self, confirmation_callback: Optional[Callable[[str, str], bool]] = None):
        self.config = get_config()
        self.require_confirmation = self.config.executor.require_confirmation
        self.dangerous_patterns = self.config.executor.dangerous_patterns
        self.safe_commands = frozenset(str(c) for c in (getattr(self.config.executor, "safe_commands", None) or []))
        self.confirmation_callback = confirmation_callback
        # tool binaries that must be confirmed while a security profile is active
        self.extra_confirm_tools: set = set()

    def is_dangerous(self, command: str, argv: Optional[List[str]] = None) -> Tuple[bool, str]:
        """Check if command contains dangerous or system-altering patterns."""
        cmd_lower = command.lower()
        if self.extra_confirm_tools:
            import re as _re
            first = _re.split(r"[\s|&;]+", command.strip(), 1)[0]
            binary = first.rsplit("/", 1)[-1].lower()
            if binary in self.extra_confirm_tools:
                return True, f"Narzędzie bezpieczeństwa '{binary}' — potwierdź autoryzowany cel testu"
        for pattern in self.dangerous_patterns:
            if pattern.lower() in cmd_lower:
                return True, f"Weryfikacja Bezpiecznika: Wykryto wzorzec '{pattern}'"
        
        # Additional dangerous regex patterns
        regex_patterns = [
            r"rm\s+-r", r"rm\s+-f", r">\s*/dev/", r"chmod\s+777",
            r"zypper\s+(rm|remove|dup)", r"systemctl\s+(stop|disable|poweroff|reboot)"
        ]
        for rp in regex_patterns:
            if re.search(rp, cmd_lower):
                return True, f"Weryfikacja Bezpiecznika: Wykryto wzorzec niebezpieczny '{rp}'"

        # argv runs without a shell, so only the program and its arguments matter there
        read_only = _segment_read_only(argv, self.safe_commands) if argv is not None else is_read_only(command, self.safe_commands)
        if not read_only:
            return True, "Polecenie spoza listy bezpiecznych (tylko do odczytu) — sprawdź, co robi, zanim je uruchomisz"
        return False, "Komenda bezpieczna"

    def check_approval(self, command: str, argv: Optional[List[str]] = None) -> Optional[Dict[str, Any]]:
        """Run the safety switch for `command`. Returns a 'blocked' result dict, or None when allowed."""
        dangerous, reason = self.is_dangerous(command, argv)
        if not (self.require_confirmation and dangerous):
            return None

        if self.confirmation_callback:
            approved = self.confirmation_callback(command, reason)
            stderr = f"OPERACJA ANULOWANA PRZEZ BEZPIECZNIK ({reason})"
        else:
            print(f"\n[F.R.I.D.A.Y. BEZPIECZNIK]: Komenda '{command}' wymaga akceptacji! ({reason})")
            approved = input("Czy wykonać tę komendę? [y/N]: ").strip().lower() == 'y'
            stderr = f"OPERACJA ANULOWANA PRZEZ UŻYTKOWNIKA ({reason})"

        if approved:
            return None
        return {"success": False, "stdout": "", "stderr": stderr, "exit_code": -1, "blocked": True}

    def run_argv(
        self,
        argv: List[str],
        timeout: int = 60,
        confirm_reason: Optional[str] = None,
        env: Optional[Dict[str, str]] = None,
    ) -> Dict[str, Any]:
        """
        Run a command given as an argument list (no shell, so arguments cannot inject commands).
        `confirm_reason` forces the safety switch prompt even when no dangerous pattern matches
        (package installs, service changes, anything run as root).
        """
        display = " ".join(shlex.quote(a) for a in argv)
        if confirm_reason and self.require_confirmation:
            approved = (
                self.confirmation_callback(display, confirm_reason)
                if self.confirmation_callback
                else input(f"{confirm_reason}\n  {display}\nWykonać? [y/N]: ").strip().lower() == "y"
            )
            if not approved:
                return {"success": False, "stdout": "", "stderr": f"OPERACJA ANULOWANA PRZEZ BEZPIECZNIK ({confirm_reason})",
                        "exit_code": -1, "blocked": True, "command": display}
        else:
            blocked = self.check_approval(display, argv)
            if blocked:
                blocked["command"] = display
                return blocked

        run_env = dict(os.environ)
        if env:
            run_env.update(env)
        try:
            proc = subprocess.run(
                argv, capture_output=True, text=True, encoding="utf-8", errors="replace",
                timeout=timeout, env=run_env, stdin=subprocess.DEVNULL,
            )
            return {"success": proc.returncode == 0, "stdout": proc.stdout, "stderr": proc.stderr,
                    "exit_code": proc.returncode, "blocked": False, "command": display}
        except FileNotFoundError:
            return {"success": False, "stdout": "", "stderr": f"Nie znaleziono programu: {argv[0]}",
                    "exit_code": 127, "blocked": False, "command": display}
        except subprocess.TimeoutExpired:
            return {"success": False, "stdout": "", "stderr": f"Przekroczono limit czasu wykonywania ({timeout}s)",
                    "exit_code": -2, "blocked": False, "command": display}

    def execute_command(self, command: str, timeout: int = 30, cwd: Optional[str] = None) -> Dict[str, Any]:
        """
        Execute system bash command synchronously.
        Enforces safety switch confirmation if require_confirmation is True and command is dangerous.
        """
        blocked = self.check_approval(command)
        if blocked:
            return blocked

        try:
            proc = subprocess.run(
                command,
                shell=True,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=timeout,
                cwd=cwd,
                stdin=subprocess.DEVNULL,
            )
            return {
                "success": proc.returncode == 0,
                "stdout": proc.stdout,
                "stderr": proc.stderr,
                "exit_code": proc.returncode,
                "blocked": False
            }
        except subprocess.TimeoutExpired:
            return {
                "success": False,
                "stdout": "",
                "stderr": f"Przekroczono limit czasu wykonywania ({timeout}s)",
                "exit_code": -2,
                "blocked": False
            }
        except Exception as e:
            return {
                "success": False,
                "stdout": "",
                "stderr": str(e),
                "exit_code": -3,
                "blocked": False
            }


if __name__ == "__main__":
    executor = SystemExecutor()
    res = executor.execute_command("ls -la")
    print("Safe command output exit code:", res["exit_code"])
