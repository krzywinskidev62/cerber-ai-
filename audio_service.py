import os
import re
import sys
import shutil
import tempfile
import subprocess
import threading
import time
from typing import Optional, Callable
from config import get_config
from speech_text import prepare_for_speech, needs_summary, spoken_summary, split_sentences

# Try importing speech recognition and TTS libraries
try:
    from piper import PiperVoice           # local neural TTS (ONNX) — the voice never leaves the computer
    HAS_PIPER = True
except ImportError:
    PiperVoice = None
    HAS_PIPER = False

try:
    from faster_whisper import WhisperModel
    HAS_FASTER_WHISPER = True
except ImportError:
    WhisperModel = None
    HAS_FASTER_WHISPER = False

try:
    import pyttsx3
    HAS_PYTTSX3 = True
except ImportError:
    pyttsx3 = None
    HAS_PYTTSX3 = False

try:
    import sounddevice as sd
    HAS_SOUNDDEVICE = True
except ImportError:
    sd = None
    HAS_SOUNDDEVICE = False


import re
from pathlib import Path

PIPER_DIR = Path.home() / ".local" / "share" / "friday-assistant" / "piper"
XTTS_DIR = Path.home() / ".local" / "share" / "friday-assistant" / "xtts"   # cloned voices: <name>_ref.wav
DEFAULT_VOICE = "pl_PL-gosia-medium"
# speaker -> (display name, gender marker). Gender verified by ear, not guessed from the name.
VOICE_NAMES = {"gosia": ("Gosia", "♀"), "mc_speech": ("MC Speech", "♂"), "darkman": ("Darkman", "♂"),
               "bass": ("Bass", "♂"), "mls_6892": ("MLS", "")}
XTTS_NAMES = {"zofia": ("Zofia (klon — naturalny, ale wolny)", "♀")}


def xtts_voices() -> list:
    """Installed cloned voices as [("xtts:<name>", label)] — one per <name>_ref.wav in XTTS_DIR."""
    out = []
    for ref in sorted(XTTS_DIR.glob("*_ref.wav")):
        name = ref.name[:-len("_ref.wav")]
        disp, mark = XTTS_NAMES.get(name, (name.replace('_', ' ').title() + " (klon)", "♀"))
        out.append((f"xtts:{name}", f"{mark} {disp}".strip()))
    return out


def piper_voices() -> list:
    """Installed local voices as [(name, label)]: Piper voices plus any cloned (XTTS) voices."""
    out = []
    for model in sorted(PIPER_DIR.glob("*.onnx")):
        if not model.with_suffix(".onnx.json").exists():
            continue
        parts = model.stem.split("-")
        disp, mark = VOICE_NAMES.get(parts[1], (parts[1].replace("_", " ").title(), "")) if len(parts) == 3 else (model.stem, "")
        label = f"{mark} {disp} ({parts[0]}, {parts[2]})".strip() if len(parts) == 3 else model.stem
        out.append((model.stem, label))
    return out + xtts_voices()


def _signed_pct(value: str) -> float:
    m = re.match(r"^\s*([+-]?\d+(?:\.\d+)?)", str(value or ""))
    return float(m.group(1)) if m else 0.0


def _silent_unlink(path: str) -> None:
    try:
        os.unlink(path)
    except OSError:
        pass


def _audio_temp_dir() -> str:
    """Return a user-accessible cache directory (avoids Firejail private-tmp hiding /tmp files)."""
    d = Path.home() / ".cache" / "friday-assistant" / "audio"
    try:
        d.mkdir(parents=True, exist_ok=True)
        return str(d)
    except Exception:
        return tempfile.gettempdir()


def _resolve_real_binary(name: str) -> Optional[str]:
    """
    Resolve a system binary, preferring /usr/bin/<name> when /usr/local/bin/<name>
    is a symlink to /usr/bin/firejail (whose private-tmp profile breaks /tmp audio playback).
    """
    found = shutil.which(name)
    if found:
        try:
            real = os.path.realpath(found)
            if os.path.basename(real) == "firejail":
                for candidate in (f"/usr/bin/{name}", f"/bin/{name}"):
                    if os.path.exists(candidate) and os.path.basename(os.path.realpath(candidate)) != "firejail":
                        return candidate
        except Exception:
            pass
    return found


def ensure_audio_unmuted(sink: bool = False, source: bool = False) -> None:
    """Ensure the default PipeWire / PulseAudio sink (speakers) or source (microphone) is not muted."""
    wpctl = _resolve_real_binary("wpctl")
    pactl = _resolve_real_binary("pactl")
    if sink:
        if wpctl:
            try:
                subprocess.run([wpctl, "set-mute", "@DEFAULT_AUDIO_SINK@", "0"],
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=1.5)
            except Exception:
                pass
        elif pactl:
            try:
                subprocess.run([pactl, "set-sink-mute", "@DEFAULT_SINK@", "0"],
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=1.5)
            except Exception:
                pass
    if source:
        if wpctl:
            try:
                subprocess.run([wpctl, "set-mute", "@DEFAULT_AUDIO_SOURCE@", "0"],
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=1.5)
            except Exception:
                pass
        elif pactl:
            try:
                subprocess.run([pactl, "set-source-mute", "@DEFAULT_SOURCE@", "0"],
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=1.5)
            except Exception:
                pass


def play_audio(file_path: str):
    """Play audio file using native system player mpv / ffplay / pw-play / pygame.mixer (PipeWire/PulseAudio)."""
    if not os.path.exists(file_path) or os.path.getsize(file_path) == 0:
        print(f"[AUDIO ERROR] Plik audio nie istnieje lub jest pusty: {file_path}")
        return None

    ensure_audio_unmuted(sink=True)
    mpv_bin = _resolve_real_binary("mpv")
    ffplay_bin = _resolve_real_binary("ffplay")
    pwplay_bin = _resolve_real_binary("pw-play")

    if mpv_bin:
        print(f"🔊 [AUDIO PLAYER] Odtwarzam: {file_path} | Metoda: mpv")
        return subprocess.Popen([mpv_bin, "--no-video", "--really-quiet", file_path])
    elif ffplay_bin:
        print(f"🔊 [AUDIO PLAYER] Odtwarzam: {file_path} | Metoda: ffplay")
        return subprocess.Popen([ffplay_bin, "-nodisp", "-autoexit", "-loglevel", "quiet", file_path])
    elif pwplay_bin:
        print(f"🔊 [AUDIO PLAYER] Odtwarzam: {file_path} | Metoda: pw-play")
        return subprocess.Popen([pwplay_bin, file_path])

    try:
        print(f"🔊 [AUDIO PLAYER] Odtwarzam: {file_path} | Metoda: pygame.mixer")
        import pygame
        if not pygame.mixer.get_init():
            pygame.mixer.init()
        pygame.mixer.music.load(file_path)
        pygame.mixer.music.play()
        return None
    except Exception as e:
        print(f"[AUDIO ERROR] Nie udało się odtworzyć dźwięku: {e}")
        return None


def clean_text_for_speech(text: str) -> str:
    """Strip code blocks, HTML tags, tool calls, markdown, and URLs for natural speech synthesis."""
    if not text:
        return ""
    text = re.sub(r'<tool_call>.*?</tool_call>', '', text, flags=re.DOTALL)
    text = re.sub(r'<[^>]+>', '', text)
    text = re.sub(r'```.*?```', '', text, flags=re.DOTALL)
    text = re.sub(r'`[^`]+`', '', text)
    text = re.sub(r'https?://\S+', '', text)
    text = re.sub(r'[*#_~>|]', '', text)
    return ' '.join(text.split()).strip()


class TTSEngine:
    """Text-To-Speech with the local Piper neural voice (ONNX on the CPU) — no cloud speech service."""
    def __init__(self):
        self.config = get_config()
        self.engine_name = "piper"
        self.voice = getattr(self.config.audio, "piper_voice", "") or DEFAULT_VOICE
        self.xtts_fallback = False      # set True once when a cloned voice fell back to Piper
        self._voice_models: dict = {}
        self._voice_lock = threading.Lock()
        self.enabled = getattr(self.config.audio, "tts_enabled", True)
        self.rate = getattr(self.config.audio, "tts_rate", "+0%")
        
        self.current_process: Optional[subprocess.Popen] = None
        self._is_playing = False
        # Incremented by stop(): a synthesis that finishes after stop() must not start playing.
        self._speech_token = 0
        self._token_lock = threading.Lock()
        # LLM used to turn long/structured answers into a short spoken version (set by the orchestrator)
        self.summarizer = None

        # Check system binaries (bypassing Firejail symlinks where possible)
        self.spdsay_path = _resolve_real_binary("spd-say") or "/usr/bin/spd-say"
        self.espeak_path = _resolve_real_binary("espeak-ng") or _resolve_real_binary("espeak")
        self.mpv_path = _resolve_real_binary("mpv")
        self.ffplay_path = _resolve_real_binary("ffplay")
        self.paplay_path = _resolve_real_binary("paplay")
        self.aplay_path = _resolve_real_binary("aplay")
        self.pwplay_path = _resolve_real_binary("pw-play")
        self.prewarm()                  # all attributes ready → safe to warm the XTTS model in the background

    def stop(self):
        """Interrupt speech: cancels synthesis in progress and stops playback."""
        with self._token_lock:
            self._speech_token += 1
        self._stop_playback()

    @property
    def is_speaking(self) -> bool:
        return self._is_playing

    def _stop_playback(self):
        """Immediately stop any active audio playback and release sound resources."""
        self._is_playing = False
        proc = self.current_process
        self.current_process = None
        if proc:
            try:
                proc.terminate()
                proc.wait(timeout=0.2)
            except Exception:
                try:
                    proc.kill()
                except Exception:
                    pass

        # Stop Pygame mixer if active
        try:
            if "pygame" in sys.modules:
                import pygame
                if pygame.mixer.get_init():
                    pygame.mixer.music.stop()
                    pygame.mixer.quit()
        except Exception:
            pass

        # Stop sounddevice if active
        if HAS_SOUNDDEVICE:
            try:
                sd.stop()
            except Exception:
                pass

    def _run_player_cmd(self, cmd: list, label: str, file_path: str) -> bool:
        """Run a CLI audio player subprocess and wait for completion or cancellation."""
        try:
            print(f"🔊 [AUDIO PLAYER] Odtwarzam: {file_path} | Metoda: {label}")
            proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            self.current_process = proc
            while self._is_playing and proc.poll() is None:
                time.sleep(0.04)
            if self.current_process is proc:
                self.current_process = None
            if not self._is_playing:
                return True
            return proc.returncode == 0
        except Exception as e:
            print(f"[TTS {label} error]: {e}")
            return False

    def _play_audio_file(self, file_path: str, volume_float: float = 1.0) -> bool:
        """Play MP3/WAV audio file using mpv, ffplay, pw-play, ffmpeg->sounddevice, pygame.mixer, or paplay."""
        if not os.path.exists(file_path) or os.path.getsize(file_path) == 0:
            return False

        self._stop_playback()
        ensure_audio_unmuted(sink=True)
        self._is_playing = True
        try:
            vol_pct = max(0, min(100, int(volume_float * 100)))

            # 1. Preferred CLI Player: mpv
            if self.mpv_path and os.path.exists(self.mpv_path):
                cmd = [self.mpv_path, "--no-video", "--really-quiet", f"--volume={vol_pct}", file_path]
                if self._run_player_cmd(cmd, "mpv", file_path):
                    return True

            # 2. Preferred CLI Player: ffplay
            if self.ffplay_path and os.path.exists(self.ffplay_path):
                cmd = [self.ffplay_path, "-nodisp", "-autoexit", "-loglevel", "quiet", "-volume", str(vol_pct), file_path]
                if self._run_player_cmd(cmd, "ffplay", file_path):
                    return True

            # 3. Native PipeWire player: pw-play
            if self.pwplay_path and os.path.exists(self.pwplay_path):
                cmd = [self.pwplay_path, f"--volume={volume_float:.2f}", file_path]
                if self._run_player_cmd(cmd, "pw-play", file_path):
                    return True

            # 4. Conversion Fallback: ffmpeg -> sounddevice PCM
            ffmpeg_bin = _resolve_real_binary("ffmpeg")
            if HAS_SOUNDDEVICE and ffmpeg_bin:
                try:
                    print(f"🔊 [AUDIO PLAYER] Odtwarzam: {file_path} | Metoda: ffmpeg -> sounddevice")
                    cmd = [ffmpeg_bin, "-i", file_path, "-f", "s16le", "-ac", "1", "-ar", "24000", "-"]
                    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
                    raw_data, _ = proc.communicate(timeout=20)
                    if raw_data and self._is_playing:
                        import numpy as np
                        audio_np = np.frombuffer(raw_data, dtype=np.int16)
                        sd.play(audio_np, samplerate=24000)
                        sd.wait()
                        return True
                except Exception as e:
                    print(f"[TTS sounddevice error]: {e}")

            # 5. Python Fallback: pygame.mixer
            try:
                import pygame
                print(f"🔊 [AUDIO PLAYER] Odtwarzam: {file_path} | Metoda: pygame.mixer")
                if not pygame.mixer.get_init():
                    pygame.mixer.init()
                pygame.mixer.music.load(file_path)
                pygame.mixer.music.set_volume(volume_float)
                pygame.mixer.music.play()
                while self._is_playing and pygame.mixer.music.get_busy():
                    time.sleep(0.05)
                return True
            except Exception:
                pass

            # 6. CLI Fallback for WAV: paplay / aplay
            for player_bin in [self.paplay_path, self.aplay_path]:
                if player_bin and os.path.exists(player_bin):
                    if self._run_player_cmd([player_bin, file_path], os.path.basename(player_bin), file_path):
                        return True

            print(f"[TTS Audio File Generated]: {file_path}")
            return False
        finally:
            self._is_playing = False

    def to_spoken_text(self, text: str, allow_summary: bool = True) -> str:
        """Chat answer → what a person would say (see speech_text.py); long answers get an LLM spoken summary."""
        spoken = prepare_for_speech(text)
        if (allow_summary and self.summarizer is not None and spoken
                and getattr(self.config.audio, "speech_summary", True) and needs_summary(text, spoken)):
            summary = spoken_summary(text, self.summarizer)
            if summary:
                spoken = summary
        return spoken

    def _voice_model(self, name: str):
        """Load (once) the Piper voice `name` from PIPER_DIR; None when it is not installed."""
        with self._voice_lock:
            if name not in self._voice_models:
                path = PIPER_DIR / f"{name}.onnx"
                self._voice_models[name] = PiperVoice.load(str(path)) if HAS_PIPER and path.exists() else None
            return self._voice_models[name]

    def prewarm(self) -> None:
        """If a cloned (XTTS) voice is selected, load its heavy model in the background at start-up, so the
        first spoken line (e.g. the morning briefing) is not preceded by a ~48 s load. No-op for Piper voices."""
        if not str(self.voice).startswith("xtts:"):
            return
        threading.Thread(target=self._xtts, name="xtts-prewarm", daemon=True).start()

    def _xtts(self):
        """Load the XTTS v2 model once (heavy, CPU) — cached for the process. None when coqui-tts is not installed."""
        with self._voice_lock:
            if "xtts" not in self._voice_models:
                self._voice_models["xtts"] = None
                try:
                    os.environ.setdefault("COQUI_TOS_AGREED", "1")   # accept the model's licence non-interactively
                    from TTS.api import TTS                           # type: ignore
                    self._voice_models["xtts"] = TTS("tts_models/multilingual/multi-dataset/xtts_v2").to("cpu")
                except Exception as e:
                    print(f"[TTS XTTS]: nie udało się załadować modelu ({type(e).__name__}: {e})")
            return self._voice_models["xtts"]

    def _xtts_synth(self, text: str, path: str, voice: str, rate: str = "+0%") -> bool:
        """Clone-voice synthesis: `voice` is 'xtts:<name>' → reference XTTS_DIR/<name>_ref.wav, language Polish.
        `rate` ('+21%') speeds the delivery up: XTTS has no tempo knob here, so the finished WAV is time-stretched
        with ffmpeg `atempo` (tempo only, pitch kept), which also works when a Piper fallback produced the file."""
        ref = XTTS_DIR / f"{voice.split(':', 1)[1]}_ref.wav"
        if not ref.exists():
            print(f"[TTS XTTS]: brak próbki głosu {ref}")
            return False
        model = self._xtts()
        if model is None:
            return False
        model.tts_to_file(text=text, speaker_wav=str(ref), language="pl", file_path=path)
        if os.path.exists(path) and os.path.getsize(path) > 44:
            self._speed_up(path, rate)
        return os.path.exists(path) and os.path.getsize(path) > 44

    def _speed_up(self, path: str, rate: str) -> None:
        """Change speaking tempo in place with ffmpeg atempo (pitch unchanged). No-op at +0% or without ffmpeg."""
        factor = max(0.5, min(1.8, 1.0 + _signed_pct(rate) / 100.0))
        if abs(factor - 1.0) < 0.02:
            return
        ffmpeg = _resolve_real_binary("ffmpeg")
        if not ffmpeg:
            return
        tmp = path + ".spd.wav"
        try:
            r = subprocess.run([ffmpeg, "-nostdin", "-v", "error", "-y", "-i", path,
                                "-filter:a", f"atempo={factor:.3f}", tmp], timeout=30)
            if r.returncode == 0 and os.path.exists(tmp) and os.path.getsize(tmp) > 44:
                os.replace(tmp, path)
            else:
                _silent_unlink(tmp)
        except Exception as e:
            print(f"[TTS atempo]: {type(e).__name__}: {e}")
            _silent_unlink(tmp)

    def _synth_wav(self, text: str, path: str, voice: str, rate: str = "+0%", volume: str = "+0%") -> bool:
        """Text → audio file with the chosen voice: a cloned XTTS voice ('xtts:…'),
        or a local Piper voice. A premium voice that cannot run (no deps/model, or no network) falls back to a
        Piper voice so the assistant is never silent — the fallback is announced once via `xtts_fallback`."""
        if str(voice).startswith("edge:"):          # cloud voice saved by an older configuration
            voice = DEFAULT_VOICE
        if str(voice).startswith("xtts:"):
            try:
                if self._xtts_synth(text, path, voice, rate):
                    return True
            except Exception as e:
                print(f"[TTS XTTS]: błąd syntezy ({type(e).__name__}: {e})")
            self.xtts_fallback = True          # UI/engine may tell the user once; keep speaking with Piper
            voice = DEFAULT_VOICE
        import wave
        model = self._voice_model(voice) or self._voice_model(DEFAULT_VOICE)
        if model is None:
            print(f"[TTS Piper]: brak lokalnego głosu {voice} w {PIPER_DIR}")
            return False
        kwargs = {}
        try:
            from piper import SynthesisConfig
            kwargs["syn_config"] = SynthesisConfig(length_scale=1.0 / max(0.3, 1.0 + _signed_pct(rate) / 100.0),
                                                   volume=max(0.0, 1.0 + _signed_pct(volume) / 100.0))
        except ImportError:
            pass
        with wave.open(path, "wb") as wf:
            model.synthesize_wav(text, wf, **kwargs)
        return os.path.exists(path) and os.path.getsize(path) > 44

    def _speak_pipelined(self, sentences, voice, rate, volume, cancelled) -> Optional[bool]:
        """
        Synthesize sentence N+1 while sentence N is playing, so speech starts after the first sentence
        and flows without gaps. Returns True when played, False when cancelled, None when synthesis failed.
        """
        import queue
        q: "queue.Queue[Optional[str]]" = queue.Queue(maxsize=3)
        state = {"failed": False}
        tmp_dir = _audio_temp_dir()

        def producer():
            try:
                for sentence in sentences:
                    if cancelled():
                        break
                    fd, path = tempfile.mkstemp(prefix="friday_tts_", suffix=".wav", dir=tmp_dir)
                    os.close(fd)
                    try:
                        saved = self._synth_wav(sentence, path, voice, rate, volume)
                    except Exception as e:
                        print(f"[TTS Piper Notice]: {e}")
                        saved = False
                    if not saved:
                        state["failed"] = True
                        try:
                            os.remove(path)
                        except Exception:
                            pass
                        break
                    while not cancelled():
                        try:
                            q.put(path, timeout=0.2)
                            break
                        except queue.Full:
                            continue
                    else:
                        try:
                            os.remove(path)
                        except Exception:
                            pass
                        break
            finally:
                q.put(None)

        threading.Thread(target=producer, name="tts-synth", daemon=True).start()
        played = False
        while True:
            path = q.get()
            if path is None:
                break
            try:
                if not cancelled() and os.path.exists(path) and os.path.getsize(path) > 0:
                    self._play_audio_file(path)
                    played = True
            finally:
                try:
                    os.remove(path)
                except Exception:
                    pass
        if cancelled():
            return False
        if state["failed"] and not played:
            return None
        return True

    def speak_sync(self, text: str, voice_override: Optional[str] = None, force: bool = False,
                   allow_summary: bool = True) -> bool:
        """Synchronously synthesize and play speech using the configured neural voice."""
        self.enabled = getattr(self.config.audio, "tts_enabled", True)
        if not force and not self.enabled:
            return False

        with self._token_lock:
            token = self._speech_token
        cancelled = lambda: token != self._speech_token

        clean_txt = self.to_spoken_text(text, allow_summary=allow_summary)
        if not clean_txt or cancelled():
            return False

        # Always honor the currently selected voice from config or explicit override
        self.voice = getattr(self.config.audio, "piper_voice", "") or self.voice
        target_voice = voice_override or self.voice
        target_rate = getattr(self.config.audio, "tts_rate", "+0%")
        target_vol = getattr(self.config.audio, "tts_volume", "+0%")

        if HAS_PIPER:
            result = self._speak_pipelined(split_sentences(clean_txt), target_voice, target_rate, target_vol, cancelled)
            if result is not None:
                return result

        print(f"[TTS Notice]: Nie udało się wygenerować lokalnego głosu {target_voice} (Piper).")
        return False

    def synthesize_to_file(self, text: str, out_path: str, voice: Optional[str] = None) -> bool:
        """Local Piper synthesis to a WAV file — used by diagnostics/tests/preview."""
        cleaned = clean_text_for_speech(text) or text
        try:
            return self._synth_wav(cleaned, out_path, voice or self.voice,
                                   getattr(self.config.audio, "tts_rate", "+0%"), getattr(self.config.audio, "tts_volume", "+0%"))
        except Exception as e:
            print(f"[TTS synthesize_to_file Piper Notice]: {e}")
            return False

    def speak(self, text: str, on_complete: Optional[Callable[[], None]] = None, force: bool = False,
              allow_summary: bool = True) -> bool:
        """Synthesize and play speech asynchronously; a new utterance interrupts the previous one."""
        self.enabled = getattr(self.config.audio, "tts_enabled", True)
        if not force and not self.enabled:
            if on_complete:
                on_complete()
            return False
        self.stop()

        def _speak_thread():
            try:
                self.speak_sync(text, force=force, allow_summary=allow_summary)
            finally:
                if on_complete:
                    on_complete()

        threading.Thread(target=_speak_thread, daemon=True).start()
        return True



class STTEngine:
    """
    Speech-To-Text: local Faster-Whisper with energy VAD — speech never goes to a cloud service.
    The Whisper model is loaded once per process and shared between instances.
    """
    SAMPLE_RATE = 16000
    BLOCK = 480  # 30 ms

    _model = None
    _model_key = None
    _model_lock = threading.Lock()
    _transcribe_lock = threading.Lock()

    def __init__(self):
        self.config = get_config()
        lang = str(getattr(self.config.audio, "stt_language", "pl") or "pl")
        self.language = lang.split("-")[0].lower()
        self.engine = str(getattr(self.config.audio, "stt_engine", "whisper") or "whisper").lower()
        self.whisper_model = str(getattr(self.config.audio, "whisper_model", "small") or "small")
        self.whisper_device = str(getattr(self.config.audio, "whisper_device", "cpu") or "cpu")
        self.silence_s = float(getattr(self.config.audio, "vad_silence_s", 0.8) or 0.8)
        self.recognizer = None          # the Google Web Speech fallback was removed: local recognition only
        self.last_error = ""

    @property
    def uses_whisper(self) -> bool:
        return self.engine in ("whisper", "faster-whisper", "faster_whisper") and HAS_FASTER_WHISPER and HAS_SOUNDDEVICE

    @property
    def available(self) -> bool:
        return self.uses_whisper

    @property
    def backend_name(self) -> str:
        if self.uses_whisper:
            return f"faster-whisper ({self.whisper_model}, {self.whisper_device})"
        return "brak (zainstaluj faster-whisper i sounddevice)"

    # ── faster-whisper ────────────────────────────────────────────────────────

    def get_model(self):
        key = (self.whisper_model, self.whisper_device)
        with STTEngine._model_lock:
            if STTEngine._model is not None and STTEngine._model_key == key:
                return STTEngine._model
            attempts = [(self.whisper_device, "float16" if self.whisper_device == "cuda" else "int8")]
            if self.whisper_device != "cpu":
                attempts.append(("cpu", "int8"))
            last = None
            for device, compute in attempts:
                try:
                    STTEngine._model = WhisperModel(self.whisper_model, device=device, compute_type=compute)
                    STTEngine._model_key = key
                    return STTEngine._model
                except Exception as e:
                    last = e
            raise RuntimeError(f"Nie udało się załadować modelu Whisper '{self.whisper_model}': {last}")

    def transcribe(self, audio) -> str:
        """audio: float32 mono 16 kHz numpy array (or path to an audio file)."""
        model = self.get_model()
        with STTEngine._transcribe_lock:
            segments, _info = model.transcribe(
                audio, language=self.language, beam_size=1, vad_filter=True,
                condition_on_previous_text=False,
            )
            return " ".join(seg.text.strip() for seg in segments).strip()

    @staticmethod
    def _find_fallback_input_device() -> Optional[int]:
        """If the default ALSA/PipeWire mic produces pure 0.0 (hardware-muted), find another working mic."""
        if not HAS_SOUNDDEVICE or not hasattr(sd, "query_devices"):
            return None
        try:
            devices = sd.query_devices()
            default_in = sd.default.device[0] if isinstance(sd.default.device, (list, tuple)) else None
            preferred = []
            others = []
            for idx, dev in enumerate(devices):
                if idx == default_in or int(dev.get("max_input_channels", 0)) < 1:
                    continue
                name = str(dev.get("name", "")).lower()
                if any(k in name for k in ("headset", "g435", "krux", "camera", "usb", "alc")):
                    preferred.append(idx)
                elif name not in ("default", "pipewire"):
                    others.append(idx)
            import numpy as np
            for idx in preferred + others:
                try:
                    with sd.InputStream(device=idx, samplerate=16000, channels=1, dtype="float32", blocksize=480) as st:
                        blk, _ = st.read(480)
                        rms = float(np.sqrt(np.mean(blk * blk)))
                        if rms > 1e-7:
                            return idx
                except Exception:
                    continue
        except Exception:
            pass
        return None

    def record_until_silence(self, timeout: float = 5.0, phrase_time_limit: float = 10.0,
                             should_stop: Optional[Callable[[], bool]] = None):
        """
        Energy VAD recorder: calibrates on 0.3 s of room noise, waits up to `timeout` for speech,
        then records until `silence_s` of silence or `phrase_time_limit`. Returns float32 array or None.
        """
        import numpy as np
        # Only run wpctl unmute when using the real sounddevice module (not mocked in unit tests)
        is_real_sd = hasattr(sd, "__file__")
        if is_real_sd:
            ensure_audio_unmuted(source=True)

        blocks_per_s = self.SAMPLE_RATE / self.BLOCK

        def _capture_from_stream(stream_kwargs: dict):
            preroll = []
            captured = []
            noise = []
            speaking = False
            loud_run = 0
            silent_blocks = 0
            waited = 0
            spoken = 0
            with sd.InputStream(**stream_kwargs) as stream:
                while True:
                    if should_stop and should_stop():
                        return None, True
                    block, _overflow = stream.read(self.BLOCK)
                    block = block[:, 0].copy()
                    rms = float(np.sqrt(np.mean(block * block)) + 1e-9)
                    if len(noise) < int(0.3 * blocks_per_s):
                        noise.append(rms)
                        continue
                    # If the default microphone stream is completely dead (all 0.0 -> rms == 1e-9), abort early to try fallback mic
                    if is_real_sd and not speaking and waited == 0 and max(noise) <= 1.05e-9 and "device" not in stream_kwargs:
                        return None, False
                    threshold = max(0.006, float(np.median(noise)) * 3.0)
                    if not speaking:
                        preroll.append(block)
                        preroll = preroll[-int(0.3 * blocks_per_s):]
                        loud_run = loud_run + 1 if rms > threshold else 0
                        waited += 1
                        if loud_run >= 3:
                            speaking = True
                            captured = list(preroll)
                        elif waited > timeout * blocks_per_s:
                            return None, True
                        else:
                            # adapt slowly to the room while nobody speaks
                            noise = (noise + [rms])[-int(1.0 * blocks_per_s):]
                        continue
                    captured.append(block)
                    spoken += 1
                    silent_blocks = silent_blocks + 1 if rms < threshold * 0.8 else 0
                    if silent_blocks > self.silence_s * blocks_per_s or spoken > phrase_time_limit * blocks_per_s:
                        break
            return (np.concatenate(captured) if captured else None), True

        base_kwargs = {"samplerate": self.SAMPLE_RATE, "channels": 1, "dtype": "float32", "blocksize": self.BLOCK}
        audio, ok = _capture_from_stream(base_kwargs)
        if not ok and is_real_sd:
            alt_dev = self._find_fallback_input_device()
            if alt_dev is not None:
                base_kwargs["device"] = alt_dev
                audio, _ = _capture_from_stream(base_kwargs)
        return audio

    def listen_and_transcribe(self, timeout: int = 5, phrase_time_limit: int = 10,
                              should_stop: Optional[Callable[[], bool]] = None) -> str:
        if self.uses_whisper:
            try:
                audio = self.record_until_silence(timeout, phrase_time_limit, should_stop)
                if audio is None or len(audio) < self.SAMPLE_RATE * 0.25:
                    return ""
                if should_stop and should_stop():
                    return ""
                text = self.transcribe(audio)
                if text:
                    print(f"🎙️ [STT faster-whisper]: {text}")
                return text
            except Exception as e:
                self.last_error = f"faster-whisper: {e}"
                print(f"[STT Whisper Notice]: {e}")
                return ""
        # no cloud fallback: speech is recognised only locally
        self.last_error = "Rozpoznawanie mowy działa tylko lokalnie (faster-whisper + sounddevice) — brak pakietów."
        return ""


class WakeWordListener:
    """Low-resource background listener for wake word ('Friday' / 'Hey Friday')."""
    PHONETIC_ALIASES = ("friday", "frajdej", "fridej", "frida", "frajda", "fryday", "frejdej")

    def __init__(self, callback: Callable[[], None]):
        self.config = get_config()
        self.wake_word = self.config.audio.wake_word.lower()
        self.callback = callback
        self.listening = False
        self._paused = threading.Event()
        self._mic_idle = threading.Event()
        self._mic_idle.set()
        self._thread: Optional[threading.Thread] = None

    def pause(self):
        """Release the microphone while another component (manual voice input) records."""
        self._paused.set()
        self._mic_idle.wait(timeout=0.25)

    def resume(self):
        self._paused.clear()

    def start(self):
        if self.listening:
            return
        self.listening = True
        self._thread = threading.Thread(target=self._loop, daemon=True)
        self._thread.start()

    def stop(self):
        self.listening = False
        self._paused.set()
        if HAS_SOUNDDEVICE:
            try:
                sd.stop()
            except Exception:
                pass
        if self._thread and self._thread.is_alive() and threading.current_thread() != self._thread:
            try:
                self._thread.join(timeout=1.5)
            except Exception:
                pass
        self._thread = None

    def _matches_wake_word(self, text: str) -> bool:
        if not text:
            return False
        low = text.lower()
        if self.wake_word in low:
            return True
        if self.wake_word == "friday":
            return any(alias in low for alias in self.PHONETIC_ALIASES)
        return False

    def _loop(self):
        stt = STTEngine()
        while self.listening:
            try:
                if not self.listening:
                    break
                if self._paused.is_set():
                    time.sleep(0.2)
                    continue
                self._mic_idle.clear()
                try:
                    text = stt.listen_and_transcribe(
                        timeout=2, phrase_time_limit=3,
                        should_stop=lambda: not self.listening or self._paused.is_set(),
                    )
                finally:
                    self._mic_idle.set()
                if self._paused.is_set() or not self.listening:
                    continue
                if self._matches_wake_word(text):
                    print(f"[WakeWord Detected]: {text}")
                    if self.callback and self.listening:
                        self.callback()
            except Exception:
                self._mic_idle.set()
            time.sleep(0.3)


class ContinuousListener:
    """
    Always-on dictation: every spoken sentence is transcribed and handed to `callback(text)`.
    `can_listen()` gates the microphone — it must be False while the assistant is answering or speaking,
    otherwise F.R.I.D.A.Y. would transcribe her own voice. Recording in progress is dropped when it turns False.
    """
    # what Whisper tends to "hear" in room noise or silence — never a real command
    NOISE_PHRASES = ("dziękuję", "dzięki", "dziękuję za uwagę", "dzięki za obejrzenie", "napisy stworzone przez",
                     "amara.org", "do zobaczenia", "thank you", "thanks for watching", "you", "...")

    def __init__(self, stt: "STTEngine", callback: Callable[[str], None], can_listen: Callable[[], bool]):
        self.stt = stt
        self.callback = callback
        self.can_listen = can_listen
        self.listening = False
        self._paused = threading.Event()
        self._mic_idle = threading.Event()
        self._mic_idle.set()
        self._thread: Optional[threading.Thread] = None

    @classmethod
    def is_noise(cls, text: str) -> bool:
        t = re.sub(r"[^\w\s.]", "", (text or "").lower()).strip(" .")
        return len(t) < 2 or any(t == p or (p.endswith(".org") and p in t) or (len(p) > 12 and t.startswith(p))
                                 for p in cls.NOISE_PHRASES)

    def pause(self):
        """Release the microphone for a manual one-shot recording."""
        self._paused.set()
        self._mic_idle.wait(timeout=0.5)

    def resume(self):
        self._paused.clear()

    def start(self):
        if self.listening:
            return
        self.listening = True
        self._paused.clear()
        self._thread = threading.Thread(target=self._loop, daemon=True, name="friday-continuous-listen")
        self._thread.start()

    def stop(self):
        self.listening = False
        self._paused.set()
        if self._thread and self._thread.is_alive() and threading.current_thread() != self._thread:
            self._thread.join(timeout=1.5)
        self._thread = None

    def _blocked(self) -> bool:
        return not self.listening or self._paused.is_set() or not self.can_listen()

    def _loop(self):
        while self.listening:
            if self._blocked():
                time.sleep(0.2)
                continue
            text = ""
            self._mic_idle.clear()
            try:
                text = self.stt.listen_and_transcribe(timeout=4, phrase_time_limit=15, should_stop=self._blocked)
            except Exception as e:
                print(f"[ContinuousListener Notice]: {e}")
                time.sleep(1.0)
            finally:
                self._mic_idle.set()
            if text and not self._blocked() and not self.is_noise(text):
                try:
                    self.callback(text.strip())   # blocks while the query runs — the mic stays closed meanwhile
                except Exception as e:
                    print(f"[ContinuousListener callback]: {e}")
            time.sleep(0.15)


if __name__ == "__main__":
    tts = TTSEngine()
    tts.speak_sync("Test modułu syntezy mowy F.R.I.D.A.Y.", force=True)

