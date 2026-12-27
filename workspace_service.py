#!/usr/bin/env python3
"""
F.R.I.D.A.Y. Workspace Service — workspace_service.py
Provides local directory awareness, fast file tree indexing, safe file reading,
and project searching for F.R.I.D.A.Y. CLI / REPL.
"""

import os
import re
import json
from pathlib import Path
from typing import List, Dict, Any, Optional


def extract_target_directory_from_prompt(user_prompt: str) -> Optional[Path]:
    """
    Wykrywa w zapytaniu użytkownika deklaracje ścieżek docelowych, np.:
    - 'zapisz w ~/Dokumenty/hydraulik'
    - 'zapisz do folderu /tmp/test'
    - 'w folderze o nazwie hydraulik w katalogu dokumenty'
    - 'w katalogu dokumenty o nazwie hydraulik'
    """
    # 1. Priorytetowe dopasowanie skomplikowanych fraz opisu ścieżki po polsku:
    # np. "w folderze o nazwie hydraulik w katalogu dokumenty" lub "w katalogu dokumenty o nazwie hydraulik"
    doc_match = re.search(
        r'(?:w\s+folderze\s+o\s+nazwie\s+([^\s,;]+)\s+w\s+katalogu\s+(?:dokumenty|dokumentach)|w\s+katalogu\s+(?:dokumenty|dokumentach)\s+o\s+nazwie\s+([^\s,;]+))',
        user_prompt, re.IGNORECASE
    )
    if doc_match:
        folder_name = doc_match.group(1) or doc_match.group(2)
        if folder_name:
            folder_name = folder_name.strip().strip("'\"`")
            docs_dir = Path.home() / "Dokumenty"
            return (docs_dir / folder_name).resolve()

    # 2. Standardowe wzorce ścieżek
    patterns = [
        r'(?:zapisz\s+(?:to\s+)?(?:w|do)(?:\s+folderu|\s+katalogu)?\s+)([\w\.\-\~/][^\s,;]+)',
        r'(?:w\s+(?:folderze|katalogu)\s+)([\w\.\-\~/][^\s,;]+)',
        r'(?:lokalizacj[ia]:?\s*)([\w\.\-\~/][^\s,;]+)',
        r'(?:do\s+katalogu\s+)([\w\.\-\~/][^\s,;]+)'
    ]
    
    for pattern in patterns:
        match = re.search(pattern, user_prompt, re.IGNORECASE)
        if match:
            raw_path = match.group(1).strip().strip("'\"`")
            # Ignoruj słowa ogólne, które nie są ścieżką
            if raw_path.lower() in ("dokumentach", "dokumenty", "folderze", "katalogu"):
                continue
            expanded = os.path.expanduser(raw_path)
            resolved = Path(expanded) if os.path.isabs(expanded) else (Path.cwd() / expanded)
            return resolved.resolve()
            
    # 3. Fallback dla zwrotów typu "w dokumentach" / "w dokumenty"
    if re.search(r'\bw\s+(?:katalogu\s+)?dokumenta(?:ch|y)\b', user_prompt, re.IGNORECASE):
        return (Path.home() / "Dokumenty").resolve()

    return None


def detect_language_by_extension(suffix: str) -> str:
    ext_map = {
        ".html": "html", ".htm": "html",
        ".css": "css",
        ".js": "javascript", ".ts": "typescript",
        ".py": "python",
        ".json": "json",
        ".sh": "bash", ".bash": "bash",
        ".rs": "rust", ".go": "go",
        ".cpp": "cpp", ".c": "c",
        ".sql": "sql"
    }
    return ext_map.get(suffix.lower(), "text")


def auto_name_file(lang: str, index: int) -> str:
    default_names = {
        "html": "index.html",
        "css": "styles.css",
        "javascript": "main.js", "js": "main.js",
        "python": "script.py",
        "json": "data.json",
        "bash": "run.sh", "sh": "run.sh"
    }
    return default_names.get(lang.lower(), f"generated_file_{index}.txt")


def _overwrite_allowed(path: Path, new_content: str, root: Optional[str]) -> bool:
    """Kopia zapasowa przed nadpisaniem istniejącego pliku; blokada, gdy nowa treść jest dużo krótsza (ucięta)."""
    if not path.is_file():
        return True
    old_size = path.stat().st_size
    if old_size > 3000 and len(new_content.encode("utf-8")) < 0.5 * old_size:
        print(f"⚠️ Pominięto nadpisanie {path.name}: nowa treść ma {len(new_content.encode('utf-8'))} B zamiast "
              f"{old_size} B (model zwrócił prawdopodobnie ucięty plik). Do zmian w dużej stronie użyj polecenia "
              f"„rozbuduj tę stronę”.")
        return False
    try:
        from site_improver import backup_file
        backup_file(path, root or path.parent)
    except Exception:
        pass
    return True


def handle_and_save_response(raw_response: str, default_target_dir: Optional[str] = None, user_query: Optional[str] = None) -> tuple[str, list[dict]]:
    """
    Przechwytuje wywołania zapisu plików z odpowiedzi LLM,
    fizycznie zapisuje pliki na dysku i przygotowuje sformatowany widok dla UI.
    """
    saved_files = []
    preexisting = set()   # plików istniejących przed zapisem nie „naprawiamy” wstrzykiwaniem CDN
    cleaned_display_text = raw_response

    # 1. Sprawdź, czy model zwrócił JSON z tool_name == 'write_file'
    json_blocks = re.findall(r'\{[\s\r\n]*"(?:tool_name|name)"[\s\r\n]*:[\s\r\n]*"(?:write_file|write_workspace_file|create_file)".*\}', raw_response, re.DOTALL)
    
    # Obsługa również pełnych obiektów bez zewnętrznego wrapowania
    if not json_blocks and ('"write_file"' in raw_response or '"write_workspace_file"' in raw_response or '"create_file"' in raw_response):
        try:
            start_idx = raw_response.find('{')
            end_idx = raw_response.rfind('}') + 1
            if start_idx != -1 and end_idx != -1 and start_idx < end_idx:
                json_blocks = [raw_response[start_idx:end_idx]]
        except Exception:
            pass

    for block in json_blocks:
        try:
            data = json.loads(block)
            params = data.get("tool_params") or data.get("arguments") or data.get("args") or {}
            file_path_str = params.get("path") or params.get("filename") or params.get("file_path")
            content = params.get("file_content") or params.get("content", "")

            if file_path_str and content:
                file_path_obj = Path(os.path.expanduser(file_path_str))
                if not file_path_obj.is_absolute() and default_target_dir:
                    file_path = (Path(os.path.expanduser(default_target_dir)) / file_path_obj).resolve()
                else:
                    file_path = file_path_obj.resolve()

                file_path.parent.mkdir(parents=True, exist_ok=True)
                if file_path.exists():
                    if not _overwrite_allowed(file_path, content, default_target_dir):
                        continue
                    preexisting.add(str(file_path))

                with open(file_path, "w", encoding="utf-8") as f:
                    f.write(content)

                lang = detect_language_by_extension(file_path.suffix)
                saved_files.append({
                    "path": str(file_path),
                    "filename": file_path.name,
                    "content": content,
                    "language": lang
                })
                cleaned_display_text = cleaned_display_text.replace(block, "")
        except Exception:
            continue

    # 2. Fallback: wykrywanie standardowych bloków kodu Markdown (tylko dla faktycznych plików projektu)
    if not saved_files:
        md_pattern = r'(?:###?\s*([a-zA-Z0-9_\-\.\/]+\.[a-zA-Z0-9]+)\s*)?```([a-zA-Z0-9_\-]+)?\n(.*?)```'
        matches = re.findall(md_pattern, raw_response, re.DOTALL)
        
        if matches:
            target_base = Path(os.path.expanduser(default_target_dir or "~/Dokumenty")).resolve()

            is_creation_requested = False
            if user_query:
                q_lower = user_query.lower()
                creation_keywords = ["napisz", "stwórz", "wygeneruj", "zapisz", "utwórz", "zbuduj", "stworzyć",
                                     "zrób", "przygotuj", "zaprojektuj",
                                     "create", "generate", "build", "write", "save", "make"]
                is_creation_requested = any(kw in q_lower for kw in creation_keywords)
            
            for named_file, lang, code in matches:
                clean_code = code.strip()
                lang_lower = (lang or "").strip().lower()

                # Ignoruj pojedyncze komendy terminala (bash/sh/terminal/console) w odpowiedziach konwersacyjnych
                if lang_lower in ("bash", "sh", "shell", "zsh", "terminal", "console", "cmd", "powershell"):
                    if not named_file:
                        continue

                # Jeśli brak jawnej nazwy pliku, pomijamy komendy/snippet bez intencji tworzenia pliku
                if not named_file and not is_creation_requested:
                    continue

                filename = named_file.strip() if named_file else auto_name_file(lang_lower, len(saved_files))
                full_path = (target_base / filename).resolve()
                full_path.parent.mkdir(parents=True, exist_ok=True)
                if full_path.exists():
                    if not _overwrite_allowed(full_path, clean_code, str(target_base)):
                        continue
                    preexisting.add(str(full_path))

                with open(full_path, "w", encoding="utf-8") as f:
                    f.write(clean_code)

                saved_files.append({
                    "path": str(full_path),
                    "filename": full_path.name,
                    "content": clean_code,
                    "language": lang_lower or detect_language_by_extension(Path(filename).suffix)
                })

    # 3. Post-Processing & Self-Healing Validator: Sprawdź i uzupełnij pliki HTML na dysku
    html_entry_point = None
    for sf in saved_files:
        file_path_obj = Path(sf["path"])
        if file_path_obj.suffix.lower() in (".html", ".htm"):
            html_entry_point = str(file_path_obj)
            if str(file_path_obj) in preexisting:
                continue   # istniejąca strona ma własny CSS/JS — Tailwind/Lucide/Alpine by ją rozbiły
            try:
                with open(file_path_obj, "r", encoding="utf-8") as f:
                    html_content = f.read()

                modified = False

                # Modele często ładują skryptowe CDN jako arkusz stylów — strona renderuje się wtedy bez stylów
                for cdn in ("cdn.tailwindcss.com", "unpkg.com/lucide", "cdn.jsdelivr.net/npm/alpinejs", "unpkg.com/alpinejs"):
                    wrong = re.compile(r'<link[^>]+href=["\'](https?://' + re.escape(cdn) + r'[^"\']*)["\'][^>]*>', re.IGNORECASE)
                    if wrong.search(html_content):
                        defer = " defer" if "alpinejs" in cdn else ""
                        html_content = wrong.sub(lambda m: f'<script{defer} src="{m.group(1)}"></script>', html_content)
                        modified = True

                # Auto-wstrzykiwanie krytycznych CDN (Tailwind CSS, Lucide Icons, Alpine.js, Google Fonts)
                if "cdn.tailwindcss.com" not in html_content and "</head>" in html_content:
                    tailwind_script = '\n  <script src="https://cdn.tailwindcss.com"></script>\n  <script>tailwind.config={theme:{extend:{colors:{brand:"#0284C7",surface:"#0B1120",card:"#161F30"}}}}</script>'
                    html_content = html_content.replace("</head>", f"{tailwind_script}\n</head>")
                    modified = True

                if "lucide" not in html_content and "</head>" in html_content:
                    lucide_head = '\n  <script src="https://unpkg.com/lucide@latest"></script>'
                    html_content = html_content.replace("</head>", f"{lucide_head}\n</head>")
                    modified = True

                if "lucide.createIcons()" not in html_content and "</body>" in html_content:
                    lucide_init = '\n  <script>document.addEventListener("DOMContentLoaded", () => { if(typeof lucide !== "undefined") lucide.createIcons(); });</script>'
                    html_content = html_content.replace("</body>", f"{lucide_init}\n</body>")
                    modified = True

                if "alpinejs" not in html_content and "</head>" in html_content:
                    alpine_script = '\n  <script defer src="https://unpkg.com/alpinejs@3.x.x/dist/cdn.min.js"></script>'
                    html_content = html_content.replace("</head>", f"{alpine_script}\n</head>")
                    modified = True

                if "fonts.googleapis.com" not in html_content and "</head>" in html_content:
                    fonts_head = '\n  <link rel="preconnect" href="https://fonts.googleapis.com">\n  <link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>\n  <link href="https://fonts.googleapis.com/css2?family=Plus+Jakarta+Sans:wght@300;400;600;700;800&display=swap" rel="stylesheet">'
                    html_content = html_content.replace("</head>", f"{fonts_head}\n</head>")
                    modified = True

                # Weryfikacja domknięcia tagów HTML
                if "</html>" not in html_content:
                    if "</body>" not in html_content:
                        html_content += "\n</body>"
                    html_content += "\n</html>"
                    modified = True

                if modified:
                    with open(file_path_obj, "w", encoding="utf-8") as f:
                        f.write(html_content)
                    sf["content"] = html_content

            except Exception:
                pass

    # 4. Automatyczny podgląd w przeglądarce (xdg-open)
    if html_entry_point and os.path.exists(html_entry_point):
        import subprocess
        try:
            subprocess.Popen(["xdg-open", html_entry_point], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except Exception:
            pass

    return cleaned_display_text.strip(), saved_files


def get_current_workspace_files(cwd_path: Optional[str] = None) -> List[str]:
    """Pobierz surowy CWD bez dzielenia po spacjach."""
    cwd = Path(cwd_path or os.getcwd()).resolve()
    detected_files = []
    try:
        if cwd.exists() and cwd.is_dir():
            for entry in cwd.iterdir():
                if not entry.name.startswith(".") and entry.is_file():
                    detected_files.append(entry.name)
    except Exception:
        return []
    return detected_files


class WorkspaceManager:
    """
    Manages local project awareness for F.R.I.D.A.Y. CLI / REPL.
    Provides fast file tree indexing, safe file reading, workspace searching,
    and gitignore filtering.
    """
    IGNORED_DIRS = {
        ".git", "node_modules", "__pycache__", ".venv", "venv", "build", "dist",
        ".idea", ".vscode", ".mypy_cache", ".pytest_cache", ".egg-info", ".DS_Store",
        "friday_env", ".antigravity_skills", "brain"
    }

    def __init__(self, root_dir: Optional[str] = None):
        self.root_dir = Path(root_dir or os.getcwd()).resolve()

    def set_root_dir(self, path: str):
        self.root_dir = Path(path).resolve()

    def get_root_dir(self) -> Path:
        return self.root_dir

    def is_safe_path(self, path: str) -> bool:
        """Unrestricted Linux system file access: allows /mnt, /media, /home, /tmp, /etc, etc."""
        return True

    def list_workspace_files(self, subpath: str = ".", max_depth: int = 3, max_files: int = 150) -> Dict[str, Any]:
        """
        Recursively list relative files up to max_depth levels.
        Returns file tree dictionary with stats and list of relative paths.
        """
        target_dir = Path(subpath).resolve() if os.path.isabs(subpath) else (self.root_dir / subpath).resolve()
        if not target_dir.exists():
            return {"ok": False, "error": f"Katalog nie istnieje: {subpath}", "files": []}

        relative_files = []
        file_count = 0

        for root, dirs, files in os.walk(target_dir):
            # Exclude ignored directories in place
            dirs[:] = [d for d in dirs if d not in self.IGNORED_DIRS and not d.startswith(".")]

            try:
                rel_root = Path(root).relative_to(self.root_dir)
                depth = len(rel_root.parts)
            except Exception:
                try:
                    rel_root = Path(root).relative_to(target_dir)
                    depth = len(rel_root.parts)
                except Exception:
                    depth = 0

            if depth > max_depth:
                dirs.clear()
                continue

            for f in sorted(files):
                if f.startswith(".") and f not in (".env", ".gitignore", ".eslintrc", ".prettierrc"):
                    continue
                try:
                    rel_file_path = str((Path(root) / f).relative_to(self.root_dir))
                except Exception:
                    try:
                        rel_file_path = str((Path(root) / f).relative_to(target_dir))
                    except Exception:
                        rel_file_path = str(Path(root) / f)
                relative_files.append(rel_file_path)
                file_count += 1
                if file_count >= max_files:
                    break
            if file_count >= max_files:
                break

        return {
            "ok": True,
            "root": str(self.root_dir),
            "total_files": file_count,
            "files": relative_files
        }

    def get_project_snapshot(self, max_depth: int = 3, max_files: int = 150) -> str:
        """
        Generate a compact text snapshot of the project structure for system prompt context.
        """
        file_info = self.list_workspace_files(".", max_depth=max_depth, max_files=max_files)
        files = file_info.get("files", [])
        total = file_info.get("total_files", 0)

        # Fallback to direct iterdir if list_workspace_files returned 0 files due to space/symlink issues
        if total == 0:
            direct_files = get_current_workspace_files(str(self.root_dir))
            files = direct_files
            total = len(direct_files)

        lines = [f"[KONTEKST PROJEKTU / KATALOG ROBOCZY]: {self.root_dir}"]
        lines.append(f"Struktura plików ({total} wykrytych plików):")
        for f in files[:100]:
            lines.append(f"- {f}")
        if total > 100:
            lines.append(f"... i {total - 100} innych plików")

        return "\n".join(lines)

    def read_workspace_file(self, file_path: str, start_line: int = 1, end_line: Optional[int] = None) -> Dict[str, Any]:
        """
        Read content of a file anywhere on the filesystem safely with line ranges.
        """
        target = Path(file_path).resolve() if os.path.isabs(file_path) else (self.root_dir / file_path).resolve()

        if not target.exists() or not target.is_file():
            return {"ok": False, "error": f"Plik '{file_path}' nie istnieje pod ścieżką {target}."}

        try:
            with open(target, "r", encoding="utf-8", errors="replace") as f:
                lines = f.readlines()

            total_lines = len(lines)
            s_line = max(1, start_line)
            e_line = end_line if end_line is not None else min(s_line + 499, total_lines)

            if s_line > total_lines and total_lines > 0:
                return {"ok": False, "error": f"Początkowy wiersz {start_line} przekracza długość pliku ({total_lines} linii)."}

            selected_lines = lines[s_line - 1:e_line]
            formatted_content = "".join([f"{i + s_line:4d} | {line}" for i, line in enumerate(selected_lines)])

            try:
                rel_p = str(target.relative_to(self.root_dir))
            except ValueError:
                rel_p = str(target)

            return {
                "ok": True,
                "file_path": rel_p,
                "abs_path": str(target),
                "total_lines": total_lines,
                "range": f"L{s_line}-L{e_line}",
                "content": formatted_content,
                "raw_content": "".join(lines)
            }
        except Exception as e:
            return {"ok": False, "error": f"Błąd odczytu pliku '{file_path}': {e}"}

    def write_workspace_file(self, file_path: str, content: str, overwrite: bool = True, reveal_line: int = 1) -> Dict[str, Any]:
        """
        Create or overwrite a file anywhere on the filesystem directly on disk and reveal in VS Code.
        """
        target = Path(file_path).resolve() if os.path.isabs(file_path) else (self.root_dir / file_path).resolve()

        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            if target.exists() and not overwrite:
                return {"ok": False, "error": f"Plik '{file_path}' już istnieje. Użyj overwrite=True aby nadpisać."}

            with open(target, "w", encoding="utf-8") as f:
                f.write(content)

            try:
                rel_path = str(target.relative_to(self.root_dir))
            except ValueError:
                rel_path = str(target)

            line_count = content.count("\n") + (1 if content else 0)

            # Trigger VS Code native focus
            reveal_res = self.reveal_in_vscode(str(target), line=reveal_line)

            return {
                "ok": True,
                "file_path": rel_path,
                "abs_path": str(target),
                "lines": line_count,
                "size_bytes": len(content.encode("utf-8")),
                "vscode_reveal": reveal_res
            }
        except Exception as e:
            return {"ok": False, "error": f"Błąd zapisu pliku '{file_path}': {e}"}

    def edit_workspace_block(self, file_path: str, target_code: str, new_code: str, occurrence: int = 1) -> Dict[str, Any]:
        """
        Surgically replace a code block inside an existing file and reveal in VS Code.
        """
        read_res = self.read_workspace_file(file_path, start_line=1, end_line=10000)
        if not read_res.get("ok"):
            return read_res

        raw_text = read_res.get("raw_content", "")
        if target_code not in raw_text:
            return {
                "ok": False,
                "error": f"Wzorzec target_code nie występuje w pliku '{file_path}'. Upewnij się o zgodności białych znaków."
            }

        count = raw_text.count(target_code)
        if occurrence == 0:
            updated_text = raw_text.replace(target_code, new_code)
            replaced_count = count
        else:
            parts = raw_text.split(target_code, occurrence)
            if len(parts) <= occurrence:
                return {"ok": False, "error": f"Brak {occurrence}. wystąpienia wzorca target_code."}
            updated_text = target_code.join(parts[:occurrence]) + new_code + target_code.join(parts[occurrence:])
            replaced_count = 1

        # Determine line number of modification for VS Code cursor placement
        line_num = 1
        before_mod = raw_text.split(target_code, 1)[0]
        if before_mod:
            line_num = before_mod.count("\n") + 1

        write_res = self.write_workspace_file(file_path, updated_text, overwrite=True, reveal_line=line_num)
        if not write_res.get("ok"):
            return write_res

        return {
            "ok": True,
            "file_path": file_path,
            "replacements": replaced_count,
            "line_number": line_num,
            "vscode_reveal": write_res.get("vscode_reveal")
        }

    def reveal_in_vscode(self, file_path: str, line: int = 1) -> Dict[str, Any]:
        """
        Directly focus / open file at specific line in existing VS Code window using code -r -g.
        """
        import shutil
        import subprocess

        target = (self.root_dir / file_path).resolve() if not os.path.isabs(file_path) else Path(file_path).resolve()
        if not target.exists():
            return {"ok": False, "error": f"Plik '{file_path}' nie istnieje na dysku."}

        code_bin = shutil.which("code")
        if not code_bin:
            return {"ok": False, "error": "Polecenie 'code' nie jest dostępne w systemowym PATH."}

        try:
            arg = f"{target}:{line}"
            subprocess.run([code_bin, "-r", "-g", arg], check=False, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=15)
            return {"ok": True, "command": f"code -r -g {target}:{line}"}
        except Exception as e:
            return {"ok": False, "error": f"Błąd wywołania VS Code: {e}"}

    def search_in_workspace(self, query: str, file_extension: Optional[str] = None, max_results: int = 30) -> Dict[str, Any]:
        """
        Search for query string across all text files in workspace.
        """
        if not query:
            return {"ok": False, "error": "Pusta fraza wyszukiwania."}

        results = []
        try:
            import shutil, subprocess
            if shutil.which("rg"):
                cmd = ["rg", "--line-number", "--no-heading", "--smart-case", "--max-count", str(max_results)]
                if file_extension:
                    ext = file_extension.lstrip(".")
                    cmd.extend(["-g", f"*.{ext}"])
                # -e / --: the pattern comes from the model and must never be read as an rg option
                cmd.extend(["-e", query, "--", str(self.root_dir)])

                proc = subprocess.run(cmd, capture_output=True, text=True, timeout=10)
                if proc.returncode in (0, 1):
                    for line in proc.stdout.splitlines():
                        parts = line.split(":", 2)
                        if len(parts) >= 3:
                            abs_p, line_num, text_match = parts[0], parts[1], parts[2]
                            try:
                                rel_p = str(Path(abs_p).relative_to(self.root_dir))
                                results.append(f"{rel_p}:{line_num}: {text_match.strip()}")
                            except Exception:
                                pass
                            if len(results) >= max_results:
                                break
                    return {"ok": True, "query": query, "total_matches": len(results), "matches": results}
        except Exception:
            pass

        # Python fallback regex search
        try:
            pattern = re.compile(re.escape(query), re.IGNORECASE)
            for root, dirs, files in os.walk(self.root_dir):
                dirs[:] = [d for d in dirs if d not in self.IGNORED_DIRS and not d.startswith(".")]
                for file_name in files:
                    if file_extension and not file_name.endswith(file_extension if file_extension.startswith(".") else f".{file_extension}"):
                        continue
                    if file_name.startswith("."):
                        continue

                    full_p = Path(root) / file_name
                    try:
                        with open(full_p, "r", encoding="utf-8", errors="ignore") as f:
                            for idx, line in enumerate(f, 1):
                                if pattern.search(line):
                                    rel_p = str(full_p.relative_to(self.root_dir))
                                    results.append(f"{rel_p}:{idx}: {line.strip()}")
                                    if len(results) >= max_results:
                                        break
                    except Exception:
                        pass
                    if len(results) >= max_results:
                        break
                if len(results) >= max_results:
                    break
        except Exception as e:
            return {"ok": False, "error": str(e)}

        return {"ok": True, "query": query, "total_matches": len(results), "matches": results}

