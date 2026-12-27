#!/usr/bin/env python3
"""
F.R.I.D.A.Y. Real-Time Code Watchdog & RAG Error Assistant — modules/code_watchdog.py

1. Real-time workspace file monitoring via `watchdog`:
   - Listens for file saves/modifications in the active working directory (e.g., from VS Code).
   - Performs instant lightweight syntax/lint checks on saved files (Python AST, JSON, YAML, JS).
2. RAG-Augmented Error Analysis & Auto-Fix:
   - When an error occurs (syntax error on save or traceback from terminal), extracts the relevant code block,
     retrieves project context from local `RAGService`, queries the local LLM, and returns a ready-to-apply fix.
"""

from __future__ import annotations

import ast
import json
import os
import re
import shutil
import subprocess
import threading
import time
from collections import deque
from pathlib import Path
from typing import Any, Callable, Deque, Dict, List, Optional

try:
    from watchdog.events import FileSystemEvent, FileSystemEventHandler
    from watchdog.observers import Observer
    HAS_WATCHDOG = True
except ImportError:
    FileSystemEvent = object  # type: ignore
    FileSystemEventHandler = object  # type: ignore
    Observer = None  # type: ignore
    HAS_WATCHDOG = False


WATCHED_EXTENSIONS = {
    ".py", ".js", ".ts", ".jsx", ".tsx", ".html", ".htm", ".css",
    ".json", ".yaml", ".yml", ".sh", ".rs", ".go", ".cpp", ".c",
}

IGNORED_DIRS = {
    ".git", "__pycache__", "node_modules", ".venv", "venv", "friday_env",
    ".idea", ".vscode", ".pytest_cache", ".mypy_cache", "dist", "build", ".trash",
}


class _WorkspaceEventHandler(FileSystemEventHandler):
    def __init__(self, manager: "WorkspaceWatchdog"):
        super().__init__()
        self.manager = manager

    def on_modified(self, event: FileSystemEvent):
        if not getattr(event, "is_directory", False):
            self.manager._handle_file_event(str(event.src_path), "modified")

    def on_created(self, event: FileSystemEvent):
        if not getattr(event, "is_directory", False):
            self.manager._handle_file_event(str(event.src_path), "created")


class WorkspaceWatchdog:
    """
    Real-time workspace watcher using `watchdog` with automatic syntax check
    and RAG + LLM error diagnosis.
    """

    def __init__(
        self,
        root_dir: str | Path,
        rag_service: Optional[Any] = None,
        llm_service: Optional[Any] = None,
        on_diagnostic: Optional[Callable[[Dict[str, Any]], None]] = None,
    ):
        self.root_dir = Path(root_dir).resolve()
        self.rag = rag_service
        self.llm = llm_service
        self.on_diagnostic = on_diagnostic
        self._observer: Optional[Any] = None
        self._lock = threading.Lock()
        self._last_event_ts: Dict[str, float] = {}
        self.recent_events: Deque[Dict[str, Any]] = deque(maxlen=40)
        self.last_diagnosis: Optional[Dict[str, Any]] = None

    @property
    def running(self) -> bool:
        return bool(self._observer is not None and self._observer.is_alive())

    def start(self, root_dir: Optional[str | Path] = None) -> Dict[str, Any]:
        """Start watching `root_dir` in a background daemon thread."""
        if not HAS_WATCHDOG:
            return {"ok": False, "error": "Biblioteka watchdog nie jest zainstalowana (pip install watchdog)."}

        if root_dir:
            self.root_dir = Path(root_dir).resolve()
        if not self.root_dir.is_dir():
            return {"ok": False, "error": f"Katalog nie istnieje: {self.root_dir}"}

        self.stop()
        try:
            handler = _WorkspaceEventHandler(self)
            observer = Observer()
            observer.daemon = True
            observer.schedule(handler, str(self.root_dir), recursive=True)
            observer.start()
            self._observer = observer
            return {
                "ok": True,
                "watching": str(self.root_dir),
                "message": f"👁️ Watchdog aktywny — nasłuchuję zmian w katalogu: {self.root_dir}",
            }
        except Exception as e:
            self._observer = None
            return {"ok": False, "error": f"Nie udało się uruchomić watchdog: {e}"}

    def stop(self) -> Dict[str, Any]:
        if self._observer is not None:
            try:
                self._observer.stop()
                self._observer.join(timeout=2.0)
            except Exception:
                pass
            finally:
                self._observer = None
        return {"ok": True, "watching": None, "message": "⏹ Zatrzymano nasłuchiwanie katalogu (watchdog)."}

    def status(self) -> Dict[str, Any]:
        events = list(self.recent_events)[-10:]
        lines = [
            f"👁️ Watchdog: {'AKTYWNY' if self.running else 'WYŁĄCZONY'} | Katalog: {self.root_dir}",
            f"Ostatnie zdarzenia zapisu ({len(events)}):",
        ]
        for ev in events:
            err_badge = f" ❌ BŁĄD: {ev['syntax_error']}" if ev.get("syntax_error") else " ✔ OK"
            lines.append(f"  • [{ev['time']}] {ev['event']}: {ev['rel_path']}{err_badge}")
        if not events:
            lines.append("  (brak zarejestrowanych zmian)")
        return {
            "ok": True,
            "running": self.running,
            "root_dir": str(self.root_dir),
            "recent_events": events,
            "last_diagnosis": self.last_diagnosis,
            "summary": "\n".join(lines),
        }

    # ── Internal Event Handling & Syntax Verification ─────────────────────────

    def _should_ignore(self, path: Path) -> bool:
        try:
            rel = path.relative_to(self.root_dir)
            parts = rel.parts
        except ValueError:
            parts = path.parts
        if any(p in IGNORED_DIRS or p.startswith(".friday_edit_") for p in parts):
            return True
        if path.name.startswith(".") or path.suffix.lower() not in WATCHED_EXTENSIONS:
            return True
        return False

    def _handle_file_event(self, src_path: str, event_type: str):
        path = Path(src_path).resolve()
        if self._should_ignore(path) or not path.is_file():
            return

        now = time.monotonic()
        with self._lock:
            # Debounce rapid editor save events (0.4s window)
            if now - self._last_event_ts.get(str(path), 0.0) < 0.4:
                return
            self._last_event_ts[str(path)] = now

        try:
            rel_path = str(path.relative_to(self.root_dir))
        except ValueError:
            rel_path = str(path)

        syntax_err = self.check_file_syntax(path)
        record = {
            "time": time.strftime("%H:%M:%S"),
            "event": event_type,
            "path": str(path),
            "rel_path": rel_path,
            "syntax_error": syntax_err,
        }
        self.recent_events.append(record)

        if syntax_err and self.on_diagnostic:
            try:
                self.on_diagnostic(record)
            except Exception:
                pass

    @staticmethod
    def check_file_syntax(path: Path) -> Optional[str]:
        """Fast, non-destructive syntax check for saved files."""
        suffix = path.suffix.lower()
        try:
            content = path.read_text(encoding="utf-8", errors="replace")
        except Exception:
            return None

        if suffix == ".py":
            try:
                ast.parse(content, filename=str(path))
            except SyntaxError as e:
                return f"SyntaxError w {path.name}:{e.lineno}: {e.msg}"
        elif suffix == ".json":
            try:
                json.loads(content)
            except json.JSONDecodeError as e:
                return f"JSONDecodeError w {path.name}:{e.lineno}: {e.msg}"
        elif suffix in (".js", ".mjs") and shutil.which("node"):
            try:
                r = subprocess.run(["node", "--check", str(path)], capture_output=True, text=True, timeout=3)
                if r.returncode != 0:
                    first_err = (r.stderr or "").strip().splitlines()
                    return first_err[0] if first_err else "Błąd składni JavaScript"
            except Exception:
                pass
        return None

    # ── RAG + Local LLM Error Diagnosis & Fix Generator ───────────────────────

    @staticmethod
    def extract_file_and_line(error_text: str, root_dir: Path) -> tuple[Optional[Path], Optional[int]]:
        """Extract file path and line number from Python traceback, JS/TS error, or compiler output."""
        # Python traceback: File "/path/to/file.py", line 42
        py_matches = re.findall(r'File "([^"]+)", line (\d+)', error_text)
        for f_str, line_str in reversed(py_matches):
            cand = Path(f_str) if os.path.isabs(f_str) else (root_dir / f_str)
            if cand.is_file():
                return cand.resolve(), int(line_str)

        # Generic file:line pattern (e.g., script.py:24: or app.js:15:3)
        gen_matches = re.findall(r'([\w./\-]+\.(?:py|js|ts|html|css|json|sh)):(\d+)', error_text)
        for f_str, line_str in gen_matches:
            cand = Path(f_str) if os.path.isabs(f_str) else (root_dir / f_str)
            if cand.is_file():
                return cand.resolve(), int(line_str)

        return None, None

    @staticmethod
    def read_code_window(file_path: Path, center_line: Optional[int] = None, radius: int = 25) -> str:
        """Read lines around `center_line` with line numbers."""
        try:
            lines = file_path.read_text(encoding="utf-8", errors="replace").splitlines()
        except Exception as e:
            return f"(nie można odczytać pliku {file_path}: {e})"

        total = len(lines)
        if center_line is None or center_line < 1:
            start, end = 1, min(total, 80)
        else:
            start = max(1, center_line - radius)
            end = min(total, center_line + radius)

        out = []
        for idx in range(start, end + 1):
            marker = ">>" if idx == center_line else "  "
            out.append(f"{marker} {idx:4d} | {lines[idx - 1]}")
        return "\n".join(out)

    def analyze_error_with_rag(
        self,
        error_text: str,
        file_path: str = "",
        line_number: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Combine the code snippet around the error + RAG knowledge base retrieval + local LLM
        to diagnose a terminal/editor error and return a ready-to-apply fix.
        """
        err_clean = (error_text or "").strip()
        if not err_clean and not file_path:
            # Check if there is a recent syntax error captured by watchdog
            for ev in reversed(self.recent_events):
                if ev.get("syntax_error"):
                    err_clean = ev["syntax_error"]
                    file_path = ev["path"]
                    break
        if not err_clean:
            return {"ok": False, "error": "Podaj treść błędu z terminala lub ścieżkę pliku do analizy."}

        target_file: Optional[Path] = None
        target_line: Optional[int] = line_number

        if file_path:
            cand = Path(file_path).expanduser()
            if not cand.is_absolute():
                cand = (self.root_dir / cand).resolve()
            if cand.is_file():
                target_file = cand

        if target_file is None or target_line is None:
            det_file, det_line = self.extract_file_and_line(err_clean, self.root_dir)
            target_file = target_file or det_file
            target_line = target_line or det_line

        code_snippet = ""
        if target_file and target_file.is_file():
            code_snippet = self.read_code_window(target_file, center_line=target_line, radius=25)

        # Query local RAG knowledge base for related code/docs
        rag_context = ""
        rag_sources: List[str] = []
        if self.rag is not None:
            try:
                rag_query = f"{target_file.name if target_file else ''} {err_clean[:300]}".strip()
                rag_res = self.rag.query_knowledge_base(rag_query, top_k=3)
                rag_context = rag_res.get("context") or ""
                rag_sources = rag_res.get("sources") or []
            except Exception:
                pass

        prompt_parts = [
            "Wykryto błąd w kodzie / terminalu. Zdiagnozuj przyczynę po polsku i podaj gotową poprawkę kodu.",
            f"[BŁĄD Z TERMINALA / EDYTORA]:\n{err_clean[:3000]}",
        ]
        if target_file:
            prompt_parts.append(
                f"[FRAGMENT KODU Z PLIKU {target_file}"
                + (f" (okolice linii {target_line})" if target_line else "")
                + f"]:\n{code_snippet}"
            )
        if rag_context:
            prompt_parts.append(f"[KONTEKST Z BAZY WIEDZY RAG]:\n{rag_context[:2500]}")

        fix_suggestion = ""
        if self.llm is not None:
            try:
                fix_suggestion = str(
                    self.llm.chat_completion([{"role": "user", "content": "\n\n".join(prompt_parts)}]) or ""
                ).strip()
            except Exception as e:
                fix_suggestion = f"(Lokalny model LLM niedostępny: {e})"

        if not fix_suggestion:
            fix_suggestion = (
                f"Wykryto błąd: {err_clean.splitlines()[-1] if err_clean.splitlines() else err_clean}\n"
                + (f"Plik: {target_file} (linia {target_line or '?'})\n{code_snippet}" if target_file else "")
            )

        result = {
            "ok": True,
            "file": str(target_file) if target_file else None,
            "line": target_line,
            "error": err_clean,
            "code_snippet": code_snippet,
            "rag_sources": rag_sources,
            "fix_suggestion": fix_suggestion,
            "summary": (
                f"🔧 Analiza błędu (RAG + LLM)"
                + (f" — {target_file.name}:{target_line or '?'}" if target_file else "")
                + f":\n{fix_suggestion}"
            ),
        }
        self.last_diagnosis = result
        return result
