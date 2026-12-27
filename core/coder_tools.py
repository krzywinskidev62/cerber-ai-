#!/usr/bin/env python3
"""
F.R.I.D.A.Y. Coder Tools — core/coder_tools.py
IDE/CLI Agent-class file & terminal operations (Antigravity + Claude Code style).

Public API:
    CoderTools          – main facade with all file/search/exec methods
    SelfHealingRunner   – run command → auto-fix errors via LLM → retry loop
"""

from __future__ import annotations

import os
import re
import glob
import shutil
import subprocess
import tempfile
import textwrap
import time
from pathlib import Path
from typing import Optional, List, Dict, Any, Tuple, TYPE_CHECKING

if TYPE_CHECKING:
    from llm_service import LLMService
    from executor import SystemExecutor


# ─────────────────────────────────────────────────────────────────────────────
# Helpers
# ─────────────────────────────────────────────────────────────────────────────

def _resolve_path(path: str | Path) -> Path:
    """Expand ~, env vars, and make absolute."""
    return Path(os.path.expandvars(os.path.expanduser(str(path)))).resolve()


def _safe_read_lines(path: Path) -> List[str]:
    for enc in ("utf-8", "utf-8-sig", "latin-1"):
        try:
            return path.read_text(encoding=enc).splitlines(keepends=True)
        except Exception:
            continue
    return []


# ─────────────────────────────────────────────────────────────────────────────
# CoderTools
# ─────────────────────────────────────────────────────────────────────────────

class CoderTools:
    """
    File system and code manipulation toolkit for F.R.I.D.A.Y.
    Designed to be used from tool_call dispatch in the orchestrator.
    All write operations return a structured result dict.
    """

    MAX_READ_BYTES = 256_000   # 256 KB safety cap per read
    MAX_SEARCH_RESULTS = 80

    def __init__(self, executor: Optional["SystemExecutor"] = None):
        self._executor = executor

    # ── READ ──────────────────────────────────────────────────────────────────

    def read_file(
        self,
        path: str,
        start_line: int = 1,
        end_line: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Read file content (or a precise line range).

        Returns:
            {ok, content, total_lines, path, truncated}
        """
        try:
            p = _resolve_path(path)
            if not p.exists():
                return {"ok": False, "error": f"Plik nie istnieje: {p}"}
            if not p.is_file():
                return {"ok": False, "error": f"Ścieżka nie jest plikiem: {p}"}

            lines = _safe_read_lines(p)
            total = len(lines)

            s = max(1, start_line) - 1          # 0-indexed
            e = (end_line or total)              # inclusive end (1-indexed)
            selected = lines[s:e]

            content = "".join(selected)
            truncated = False
            if len(content.encode()) > self.MAX_READ_BYTES:
                content = content[: self.MAX_READ_BYTES].rsplit("\n", 1)[0]
                truncated = True

            # Prefix each line with number for LLM reference
            numbered = ""
            for i, ln in enumerate(selected, start=s + 1):
                numbered += f"{i:5d}: {ln}"

            return {
                "ok": True,
                "content": numbered,
                "raw": content,
                "total_lines": total,
                "shown_lines": f"{s+1}-{min(e, total)}",
                "path": str(p),
                "truncated": truncated,
            }
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    # ── EDIT (surgical, Claude Code style) ───────────────────────────────────

    def edit_file(
        self,
        path: str,
        old_str: str,
        new_str: str,
        occurrence: int = 1,
    ) -> Dict[str, Any]:
        """
        Replace the Nth occurrence of `old_str` with `new_str` in a file.
        Does NOT rewrite the whole file — only the targeted region.

        Args:
            occurrence: Which occurrence to replace (1-based). 0 = all.

        Returns:
            {ok, path, replacements_made, diff_preview}
        """
        try:
            p = _resolve_path(path)
            if not p.exists():
                return {"ok": False, "error": f"Plik nie istnieje: {p}"}

            original = p.read_text(encoding="utf-8")

            if old_str not in original:
                return {
                    "ok": False,
                    "error": f"Wzorzec nie znaleziony w pliku. Upewnij się o dokładnej zgodności białych znaków.",
                    "path": str(p),
                }

            count = original.count(old_str)

            if occurrence == 0:
                updated = original.replace(old_str, new_str)
                made = count
            else:
                # Replace only the Nth occurrence
                parts = original.split(old_str, occurrence)
                if len(parts) <= occurrence:
                    return {"ok": False, "error": f"Brak {occurrence}. wystąpienia wzorca."}
                updated = old_str.join(parts[: occurrence]) + new_str + old_str.join(parts[occurrence:])
                made = 1

            # Atomic write via temp file
            with tempfile.NamedTemporaryFile(
                mode="w", encoding="utf-8", dir=p.parent,
                prefix=".friday_edit_", delete=False, suffix=p.suffix
            ) as tf:
                tf.write(updated)
                tmp_path = tf.name
            shutil.move(tmp_path, p)

            # Generate mini diff preview (first 20 lines context)
            old_lines = old_str.splitlines()
            new_lines = new_str.splitlines()
            diff_preview = "\n".join(
                [f"- {l}" for l in old_lines[:10]]
                + ["..."] * (len(old_lines) > 10)
                + [f"+ {l}" for l in new_lines[:10]]
            )

            return {
                "ok": True,
                "path": str(p),
                "replacements_made": made,
                "diff_preview": diff_preview,
            }
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    # ── CREATE ────────────────────────────────────────────────────────────────

    def create_file(
        self,
        path: str,
        content: str,
        overwrite: bool = False,
    ) -> Dict[str, Any]:
        """
        Create a new file (and any missing parent directories).
        By default refuses to overwrite existing files.
        """
        try:
            p = _resolve_path(path)
            if p.exists() and not overwrite:
                return {
                    "ok": False,
                    "error": f"Plik już istnieje: {p}. Użyj overwrite=True aby nadpisać.",
                }
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(content, encoding="utf-8")
            return {
                "ok": True,
                "path": str(p),
                "size_bytes": p.stat().st_size,
                "lines": content.count("\n") + 1,
            }
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    # ── SCAFFOLD PROJECT ──────────────────────────────────────────────────────

    def scaffold_project(self, directory_name: str, files_dict: Dict[str, str]) -> Dict[str, Any]:
        """
        Creates a directory and generates multiple files inside it.
        Args:
            directory_name: The target base directory path.
            files_dict: A dictionary where keys are relative file paths and values are their content.
        """
        try:
            base_dir = _resolve_path(directory_name)
            base_dir.mkdir(parents=True, exist_ok=True)
            
            created_files = []
            for rel_path, content in files_dict.items():
                file_path = base_dir / rel_path
                file_path.parent.mkdir(parents=True, exist_ok=True)
                file_path.write_text(content, encoding="utf-8")
                created_files.append(str(rel_path))
                
            return {
                "ok": True,
                "base_dir": str(base_dir),
                "created_files": created_files,
                "count": len(created_files)
            }
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    # ── LIST DIRECTORY ────────────────────────────────────────────────────────

    def list_directory(
        self,
        path: str = ".",
        recursive: bool = False,
        max_depth: int = 3,
        include_hidden: bool = False,
    ) -> Dict[str, Any]:
        """
        Return a formatted file tree for a directory.
        """
        try:
            p = _resolve_path(path)
            if not p.exists():
                return {"ok": False, "error": f"Katalog nie istnieje: {p}"}

            entries: List[str] = []
            self._walk_dir(p, p, entries, recursive, max_depth, 0, include_hidden)

            return {
                "ok": True,
                "path": str(p),
                "tree": "\n".join(entries),
                "entry_count": len(entries),
            }
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    def _walk_dir(
        self,
        root: Path,
        current: Path,
        out: List[str],
        recursive: bool,
        max_depth: int,
        depth: int,
        hidden: bool,
    ):
        SKIP = {"__pycache__", ".git", "node_modules", ".venv", "venv", "friday_env", ".idea"}
        indent = "  " * depth
        try:
            items = sorted(current.iterdir(), key=lambda x: (x.is_file(), x.name.lower()))
        except PermissionError:
            return

        for item in items:
            if not hidden and item.name.startswith("."):
                continue
            if item.name in SKIP:
                continue
            rel = item.relative_to(root)
            if item.is_dir():
                out.append(f"{indent}📁 {rel}/")
                if recursive and depth < max_depth - 1:
                    self._walk_dir(root, item, out, recursive, max_depth, depth + 1, hidden)
            else:
                size = item.stat().st_size
                size_str = f"{size:,} B" if size < 1024 else f"{size // 1024:,} KB"
                out.append(f"{indent}📄 {rel}  [{size_str}]")

    # ── CODEBASE SEARCH ───────────────────────────────────────────────────────

    def codebase_search(
        self,
        pattern: str,
        directory: str = ".",
        include_glob: str = "*.py",
        case_insensitive: bool = False,
        max_results: int = 50,
    ) -> Dict[str, Any]:
        """
        Search files matching include_glob for regex `pattern`.
        Returns file paths and matching line snippets.
        """
        try:
            base = _resolve_path(directory)
            if not base.exists():
                return {"ok": False, "error": f"Katalog nie istnieje: {base}"}

            flags = re.IGNORECASE if case_insensitive else 0
            try:
                compiled = re.compile(pattern, flags)
            except re.error as e:
                return {"ok": False, "error": f"Nieprawidłowy regex: {e}"}

            results: List[Dict[str, Any]] = []
            glob_pattern = str(base / "**" / include_glob)
            for fpath in glob.glob(glob_pattern, recursive=True):
                if len(results) >= max_results:
                    break
                p = Path(fpath)
                lines = _safe_read_lines(p)
                for lineno, line in enumerate(lines, 1):
                    if compiled.search(line):
                        results.append({
                            "file": str(p.relative_to(base)),
                            "line": lineno,
                            "content": line.rstrip(),
                        })
                        if len(results) >= max_results:
                            break

            formatted = "\n".join(
                f"{r['file']}:{r['line']}: {r['content']}" for r in results
            )
            return {
                "ok": True,
                "pattern": pattern,
                "directory": str(base),
                "matches": len(results),
                "results": results,
                "formatted": formatted,
            }
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    # ── EXECUTE COMMAND (wraps SystemExecutor) ────────────────────────────────

    def execute_command(
        self,
        command: str,
        timeout: int = 30,
        background: bool = False,
        cwd: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        Run a shell command. Delegates safety checks to SystemExecutor if set.
        When background=True, starts the process without waiting.
        """
        try:
            if self._executor:
                if not background:
                    return self._executor.execute_command(command, timeout=timeout, cwd=cwd)
                else:
                    blocked = self._executor.check_approval(command)
                    if blocked:
                        return blocked
                    proc = subprocess.Popen(
                        command, shell=True,
                        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                        cwd=cwd
                    )
                    return {
                        "success": True,
                        "pid": proc.pid,
                        "background": True,
                        "exit_code": None,
                        "stdout": "",
                        "stderr": "",
                    }
            else:
                if background:
                    proc = subprocess.Popen(
                        command, shell=True,
                        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                        cwd=cwd
                    )
                    return {"success": True, "pid": proc.pid, "background": True, "exit_code": None}
                proc = subprocess.run(
                    command, shell=True, capture_output=True,
                    text=True, timeout=timeout, cwd=cwd
                )
                return {
                    "success": proc.returncode == 0,
                    "stdout": proc.stdout,
                    "stderr": proc.stderr,
                    "exit_code": proc.returncode,
                    "blocked": False,
                }
        except subprocess.TimeoutExpired:
            return {"success": False, "stdout": "", "stderr": f"Timeout ({timeout}s)", "exit_code": -2}
        except Exception as exc:
            return {"success": False, "stdout": "", "stderr": str(exc), "exit_code": -3}


# ─────────────────────────────────────────────────────────────────────────────
# Self-Healing Runner
# ─────────────────────────────────────────────────────────────────────────────

class SelfHealingRunner:
    """
    Run a command/test in a loop: if it fails, send stderr + source context to
    LLM for a patch suggestion, apply the patch via CoderTools.edit_file(),
    then retry — up to `max_attempts` times.

    Usage:
        runner = SelfHealingRunner(coder_tools, llm_service)
        result = runner.run_with_heal("python3 tests/test_foo.py", max_attempts=3)
    """

    def __init__(
        self,
        coder: CoderTools,
        llm: "LLMService",
        status_callback=None,
    ):
        self.coder = coder
        self.llm = llm
        self._status_cb = status_callback  # callable(str) for UI updates

    def _emit(self, msg: str):
        if self._status_cb:
            self._status_cb(msg)
        else:
            print(f"[SelfHeal] {msg}")

    def run_with_heal(
        self,
        command: str,
        max_attempts: int = 3,
        target_files: Optional[List[str]] = None,
        cwd: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        Execute `command` repeatedly until success or `max_attempts` exceeded.

        Args:
            target_files: Hint list of files that may need patching. If None,
                          the runner tries to auto-detect from stderr.

        Returns:
            {success, attempts, last_exit_code, stdout, stderr, patches_applied}
        """
        attempts = 0
        patches_applied: List[Dict] = []

        while attempts < max_attempts:
            attempts += 1
            self._emit(f"▶ Próba {attempts}/{max_attempts}: {command}")

            res = self.coder.execute_command(command, timeout=60, cwd=cwd)

            if res.get("success") or res.get("exit_code") == 0:
                self._emit(f"✅ Sukces po {attempts} próbach.")
                return {
                    "success": True,
                    "attempts": attempts,
                    "last_exit_code": 0,
                    "stdout": res.get("stdout", ""),
                    "stderr": res.get("stderr", ""),
                    "patches_applied": patches_applied,
                }

            stderr = res.get("stderr", "") or ""
            stdout = res.get("stdout", "") or ""
            error_text = (stderr + "\n" + stdout).strip()

            self._emit(f"❌ Błąd (exit {res.get('exit_code')}). Analizuję przez LLM...")

            if attempts >= max_attempts:
                break

            # --- Gather file context from error trace ---
            files_to_patch = target_files or self._extract_files_from_error(error_text, cwd)

            context_blocks = []
            for fp in files_to_patch[:3]:
                fc = self.coder.read_file(fp, 1, 100)
                if fc.get("ok"):
                    context_blocks.append(
                        f"=== {fp} ===\n{fc['content']}\n"
                    )

            context_str = "\n".join(context_blocks) or "(brak kontekstu pliku)"

            # --- Ask LLM for patch ---
            heal_prompt = textwrap.dedent(f"""
                Poniższe polecenie zakończyło się błędem. Zaproponuj DOKŁADNIE jedną poprawkę.

                KOMENDA: {command}
                BŁĄD:
                {error_text[:2000]}

                KONTEKST PLIKU:
                {context_str[:3000]}

                Odpowiedz TYLKO formatem JSON:
                {{
                  "file": "ścieżka/do/pliku.py",
                  "old_str": "dokładny fragment do zastąpienia",
                  "new_str": "nowa wersja fragmentu",
                  "reason": "wyjaśnienie poprawki"
                }}
                Jeśli błąd jest nienaprawialny kodem, zwróć {{"file": null}}.
            """).strip()

            try:
                patch_json_str = self.llm.chat_completion(
                    [{"role": "user", "content": heal_prompt}],
                    model_override=None,
                )
                patch_data = self._extract_json(patch_json_str)

                if not patch_data or not patch_data.get("file"):
                    self._emit("LLM nie znalazł poprawki — przerywam pętlę.")
                    break

                self._emit(f"🔧 Aplying patch na: {patch_data['file']} | Powód: {patch_data.get('reason', '')}")

                edit_res = self.coder.edit_file(
                    patch_data["file"],
                    patch_data["old_str"],
                    patch_data["new_str"],
                )
                if not edit_res.get("ok"):
                    self._emit(f"⚠️ Patch nieudany: {edit_res.get('error')}")
                    break

                patches_applied.append({
                    "attempt": attempts,
                    "file": patch_data["file"],
                    "reason": patch_data.get("reason", ""),
                    "diff": edit_res.get("diff_preview", ""),
                })
                self._emit(f"✏️ Patch zastosowany. Ponawiam próbę...")

            except Exception as e:
                self._emit(f"⚠️ Błąd analizy LLM: {e}")
                break

        return {
            "success": False,
            "attempts": attempts,
            "last_exit_code": res.get("exit_code"),
            "stdout": res.get("stdout", ""),
            "stderr": res.get("stderr", ""),
            "patches_applied": patches_applied,
        }

    @staticmethod
    def _extract_files_from_error(error_text: str, cwd: Optional[str]) -> List[str]:
        """Heuristically extract Python file paths from a traceback."""
        matches = re.findall(r'File "([^"]+\.py)"', error_text)
        base = Path(cwd) if cwd else Path.cwd()
        found = []
        for m in matches:
            p = Path(m) if Path(m).is_absolute() else base / m
            if p.exists():
                found.append(str(p))
        return list(dict.fromkeys(found))  # deduplicate, preserve order

    @staticmethod
    def _extract_json(text: str) -> Optional[Dict]:
        """Extract first JSON object from LLM text response."""
        m = re.search(r"\{.*\}", text, re.DOTALL)
        if m:
            import json
            try:
                return json.loads(m.group())
            except Exception:
                pass
        return None


# ─────────────────────────────────────────────────────────────────────────────
# CLI self-test
# ─────────────────────────────────────────────────────────────────────────────
if __name__ == "__main__":
    ct = CoderTools()
    print("=== list_directory ===")
    res = ct.list_directory(".", recursive=True, max_depth=2)
    print(res["tree"][:800])

    print("\n=== read_file config.py 1-10 ===")
    res = ct.read_file("../config.py", 1, 10)
    print(res.get("content", res.get("error")))

    print("\n=== codebase_search 'def ' ===")
    res = ct.codebase_search("def ", "..", max_results=5)
    print(res.get("formatted", res.get("error")))
