#!/usr/bin/env python3
"""
F.R.I.D.A.Y. Configuration Loader
Loads settings from config.yaml with robust defaults and validation.
"""

import os
import re
from pathlib import Path
from typing import Dict, Any, List
import yaml

user_config_path = Path.home() / ".config" / "friday" / "config.yaml"
package_config_path = Path(__file__).parent / "config.yaml"

if user_config_path.exists():
    DEFAULT_CONFIG_PATH = user_config_path
elif package_config_path.exists():
    DEFAULT_CONFIG_PATH = package_config_path
else:
    DEFAULT_CONFIG_PATH = user_config_path


LEGACY_PROMPT_START = "Jesteś F.R.I.D.A.Y. (Female Replacement Intelligent Digital Assistant Youth)"


def _default_system_prompt() -> str:
    """The persona / working rules (resources/system_prompt.md, editable); tools are appended by LLMService."""
    p = Path(__file__).resolve().parent / "resources" / "system_prompt.md"
    try:
        return p.read_text(encoding="utf-8").strip()
    except OSError:
        return ("Jesteś F.R.I.D.A.Y. — osobistą asystentką systemową i deweloperską. "
                "Odpowiadaj po polsku, zwięźle i precyzyjnie.")


DEFAULT_CONFIG: Dict[str, Any] = {
    "llm": {
        "host": "http://localhost:11434",
        # F.R.I.D.A.Y. works only with local Ollama models — nothing is sent to cloud AI services
        "model": "gemma4:latest",
        "vision_model": "gemma4:12b",
        "system_prompt": _default_system_prompt(),
        "temperature": 0.7,
        "num_ctx": 8192,
        "num_gpu": 99,
        "max_history_turns": 6,
    },
    "audio": {
        "wake_word": "friday",
        "wake_word_threshold": 0.5,
        "stt_engine": "whisper",
        "stt_language": "pl",
        # local Piper voice (~/.local/share/friday-assistant/piper/<name>.onnx) — no cloud speech service
        "piper_voice": "pl_PL-gosia-medium",
        "tts_enabled": True,
        "tts_rate": "+0%",
        "tts_pitch": "+0Hz",
        "tts_volume": "+0%",
        "whisper_model": "small",
        "whisper_device": "cpu",
        "vad_silence_s": 0.8,
        "speech_summary": True,
        "continuous_listening": False,   # mic always on: every sentence is a query (menu ▾ next to „Mów”)
    },
    "executor": {
        "require_confirmation": True,
        "dangerous_patterns": [
            "rm -rf", "rm -r", "rm ", "mkfs", "dd if=",
            "systemctl stop", "systemctl disable", "zypper remove",
            "zypper rm", "shutdown", "reboot", "> /dev", "chmod 777", "chown -R"
        ],
        # extra look-only programs allowed without the confirmation window (see executor.READ_ONLY_COMMANDS)
        "safe_commands": [],
    },
    "vision": {
        "screenshot_dir": "~/.cache/friday-assistant/zrzuty",
        "secure_delete": True,
    },
    "ui": {
        "theme": "stark_dark",
        "hud_mode": True,
        "always_on_top": True,
        "minimize_to_tray": True,
        "width": 460,
        "height": 640,
        "pos_x": -1,
        "pos_y": -1,
        "font_family": "Inter",
        "font_size": 10,
        "startup_briefing": True,
        "briefing_speak": True,
        "user_name": "",
        # window background: empty = bundled krzywińskidev.pl logo; dim 0–0.9 darkens it for legible text
        "background_image": "",
        "background_dim": 0.62,
    },
    "media": {
        # MediaAgent: images from the UI, image generation, reels (FFmpeg)
        "image_backend": "local",           # only a local Stable Diffusion — no cloud image services
        "local_model": "sdxl-lightning",    # SDXL 1.0 + Lightning 4-step (OpenRAIL++, commercial use ok); tools/install_image_model.py
        "keep_loaded_s": 600,               # drop the image model from RAM after this many idle seconds
    },
    "workspace": {
        # where F.R.I.D.A.Y. saves generated code / websites ("" = ~/Dokumenty/FRIDAY Projekty); see code_workspace.py
        "code_dir": "",
    },
    "memory": {
        # conversation archive (rozmowy/YYYY-MM-DD.jsonl + .md) and lasting facts (fakty.md)
        "dir": str(Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share")) / "friday" / "pamiec_czatu"),
        "autosave": True,
        "restore": True,          # continue the last conversation after a restart
        "restore_hours": 12,      # … if it ended less than this many hours ago
    },
    "agents": {
        # multi-agent pipeline (/agent): PLANISTA → PROGRAMISTA → AUDYTOR; empty *_model = use "model"
        "model": "qwen2.5:latest",
        "architect_model": "",
        "coder_model": "",
        "validator_model": "",
        "max_fix_rounds": 3,
        "temperature": 0.2,
        "num_ctx": 8192,
        "timeout": 300,
        "output_dir": str(Path.home() / ".local" / "share" / "friday-assistant" / "agent_runs"),
    },
    "security": {
        "profile_path": "",
        "profiles_dir": str(Path.home() / ".local" / "share" / "friday-assistant" / "profiles"),
        "autoload": True,
        "confirm_offensive": True,
    },
    "skills": {
        "skills_dir": str(Path.home() / ".local" / "share" / "friday-assistant" / "skills"),
        "auto_install": False,
        "max_heal_attempts": 3,
    },
}


class ConfigSection:
    def __init__(self, data: Dict[str, Any]):
        for key, value in data.items():
            if isinstance(value, dict):
                setattr(self, key, ConfigSection(value))
            else:
                setattr(self, key, value)

    def get(self, key: str, default: Any = None) -> Any:
        return getattr(self, key, default)

    def to_dict(self) -> Dict[str, Any]:
        result = {}
        for key, val in self.__dict__.items():
            if isinstance(val, ConfigSection):
                result[key] = val.to_dict()
            else:
                result[key] = val
        return result


class FridayConfig:
    def __init__(self, config_path: Path = DEFAULT_CONFIG_PATH):
        self.config_path = config_path
        self._raw_config = self._load_config()
        
        self.llm = ConfigSection(self._raw_config.get("llm", DEFAULT_CONFIG["llm"]))
        # the old factory prompt (also re-saved by an app still running with it) gives way to the user's persona file
        if str(getattr(self.llm, "system_prompt", "") or "").startswith(LEGACY_PROMPT_START) or \
                not str(getattr(self.llm, "system_prompt", "") or "").strip():
            self.llm.system_prompt = _default_system_prompt()
        # local Ollama models only: a cloud model name (e.g. re-saved by an old running copy) gives way to the default
        model = str(getattr(self.llm, "model", "") or "")
        if not model or re.match(r"(?i)^(groq:|gemini|gpt-|claude|openai/)", model):
            self.llm.model = DEFAULT_CONFIG["llm"]["model"]
        self.audio = ConfigSection(self._raw_config.get("audio", DEFAULT_CONFIG["audio"]))
        self.executor = ConfigSection(self._raw_config.get("executor", DEFAULT_CONFIG["executor"]))
        self.vision = ConfigSection(self._raw_config.get("vision", DEFAULT_CONFIG["vision"]))
        self.ui = ConfigSection(self._raw_config.get("ui", DEFAULT_CONFIG["ui"]))
        self.skills = ConfigSection(self._raw_config.get("skills", DEFAULT_CONFIG["skills"]))
        self.security = ConfigSection(self._raw_config.get("security", DEFAULT_CONFIG["security"]))
        self.agents = ConfigSection(self._raw_config.get("agents", DEFAULT_CONFIG["agents"]))
        self.memory = ConfigSection({**DEFAULT_CONFIG["memory"], **(self._raw_config.get("memory") or {})})
        self.workspace = ConfigSection({**DEFAULT_CONFIG["workspace"], **(self._raw_config.get("workspace") or {})})
        self.media = ConfigSection({**DEFAULT_CONFIG["media"], **(self._raw_config.get("media") or {})})

    def _load_config(self) -> Dict[str, Any]:
        if not self.config_path.exists():
            return DEFAULT_CONFIG
        try:
            with open(self.config_path, "r", encoding="utf-8") as f:
                data = yaml.safe_load(f)
                if not isinstance(data, dict):
                    return DEFAULT_CONFIG
                # Merge top-level dicts with default config to ensure missing keys exist
                merged = DEFAULT_CONFIG.copy()
                for sec, vals in data.items():
                    if isinstance(vals, dict) and sec in merged:
                        merged[sec] = {**merged[sec], **vals}
                    else:
                        merged[sec] = vals
                return merged
        except Exception:
            return DEFAULT_CONFIG

    def save(self):
        try:
            self.config_path.parent.mkdir(parents=True, exist_ok=True)
            data = {
                "llm": self.llm.to_dict(),
                "audio": self.audio.to_dict(),
                "executor": self.executor.to_dict(),
                "vision": self.vision.to_dict(),
                "ui": self.ui.to_dict(),
                "skills": self.skills.to_dict(),
                "security": self.security.to_dict(),
                "agents": self.agents.to_dict(),
                "workspace": self.workspace.to_dict(),
                "memory": self.memory.to_dict(),
                "media": self.media.to_dict(),
            }
            with open(self.config_path, "w", encoding="utf-8") as f:
                yaml.dump(data, f, allow_unicode=True, default_flow_style=False)
            self._raw_config = data
        except Exception as e:
            print(f"[Config] Błąd zapisu konfiguracji: {e}")


# Global config instance helper
_config_instance = None


def get_config() -> FridayConfig:
    global _config_instance
    if _config_instance is None:
        _config_instance = FridayConfig()
    return _config_instance

