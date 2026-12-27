"""
MediaAgent for F.R.I.D.A.Y.: images, video frames and 3D models given through the UI (📎 / Ctrl+V / drag & drop),
image generation on request, and short vertical reels (1080×1920) assembled with FFmpeg.

- Analysis: images are downscaled for the vision model; videos are sampled into 4 frames; OBJ / STL / glTF models
  are measured (size, vertices, faces) — a text model reasons about the numbers, nothing is rendered.
- Generation: only locally — SDXL 1.0 + SDXL-Lightning 4-step UNet + fp16-fix VAE (OpenRAIL++ / MIT: commercial use
  allowed, unlike SDXL-Turbo), diffusers on the GPU with CPU offload so it fits 8 GB next to Ollama. Installed once by
  tools/install_image_model.py, then fully offline. Polish prompts are translated to English first.
- Reels: every picture is centred on a blurred copy of itself (nothing is cropped away), slowly zoomed, cross-faded,
  with the caption in a translucent box and the krzywińskidev.pl signature.
"""
from __future__ import annotations

import base64
import datetime as _dt
import io
import json
import re
import shutil
import struct
import subprocess
import tempfile
import textwrap
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

import httpx

IMAGE_EXT = {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".gif", ".tif", ".tiff"}
VIDEO_EXT = {".mp4", ".mov", ".mkv", ".webm", ".avi", ".m4v"}
MODEL_EXT = {".obj", ".stl", ".gltf", ".glb"}
REEL_W, REEL_H, FPS = 1080, 1920, 30
# the real binaries: on this system /usr/local/bin/ffprobe is a firejail wrapper that refuses to start
FFMPEG = "/usr/bin/ffmpeg" if Path("/usr/bin/ffmpeg").exists() else (shutil.which("ffmpeg") or "ffmpeg")
FFPROBE = "/usr/bin/ffprobe" if Path("/usr/bin/ffprobe").exists() else (shutil.which("ffprobe") or "ffprobe")


# local image generator (commercial use allowed): SDXL 1.0 base + SDXL-Lightning 4-step UNet + fp16-fix VAE
LIGHTNING_NAME = "sdxl-lightning"
SDXL_BASE = "stabilityai/stable-diffusion-xl-base-1.0"
LIGHTNING_REPO, LIGHTNING_FILE = "ByteDance/SDXL-Lightning", "sdxl_lightning_4step_unet.safetensors"
SDXL_VAE = "madebyollin/sdxl-vae-fp16-fix"
PLATFORM_RE = re.compile(r"(?i)\b(?:na|do|pod)\s+(?:insta\w*|ig|tiktok\w*|facebook\w*|fb|youtube\w*|yt|shorts?|reels?|"
                         r"social\w*|media\s+społeczn\w*|media\s+spoleczn\w*)\b")


def split_reel_request(text: str) -> Dict[str, str]:
    """'o kawie na instagrama z napisem Dzień dobry!' → {topic: 'kawa…', caption: 'Dzień dobry!'}."""
    t = (text or "").strip(" .„”\"")
    caption = ""
    m = re.search(r"(?i)\b(?:z\s+napisem|napis|z\s+tekstem|tekst|z\s+hasłem|z\s+haslem)\s*[:„\"]*\s*(.+)$", t)
    if m:
        caption, t = m.group(1).strip(" „”\""), t[:m.start()]
    t = PLATFORM_RE.sub(" ", t)
    t = re.sub(r"(?i)^\s*(?:o|na\s+temat|temat\w*|promując\w*|promujac\w*|reklamując\w*|reklamujac\w*|pokazując\w*|"
               r"pokazujac\w*|dla)\s+", "", t)
    t = re.sub(r"\s{2,}", " ", t).strip(" ,.:-")
    return {"topic": t, "caption": caption}


# what a picture of each kind needs on top of the subject (image models follow lists of visual words, not sentences)
STYLE = {
    "logo": "centered on a plain white background, flat 2D vector icon, thick bold outlines, two solid colors, "
            "minimalist, large simple shapes, clean edges, professional brand mark",
    "icon": "flat app icon, simple bold shapes, centered, soft gradient background, no text, no letters",
    "poster": "poster artwork, bold composition, vibrant colors, high contrast, dramatic lighting, no text",
    "banner": "wide web banner background, modern clean design, soft gradients, empty space for text, no text",
    "photo": "professional photography, natural light, sharp focus, high detail, realistic",
    "illustration": "digital illustration, clean lines, vibrant colors, detailed",
}
SIZES = {"banner": (1344, 768), "poster": (896, 1152)}
# SDXL-Lightning runs without guidance, so "no X" / "not a set" cannot work — such words only add X. A logo symbol is
# therefore built from concrete objects: what the business does → one object each, inside one shield.
LOGO_OBJECTS = [
    (r"monitoring|kamer|cctv|wizyjn|bezpiecze|ochron|alarm", "a security camera lens"),
    (r"sieci|sieć|siec|network|internet|wifi|światłow|swiatlow", "three connected network nodes"),
    (r"kod|program|software|aplikac|web|stron|developer|\bdev\b|it\b|informaty", "code brackets"),
    (r"system|serwer|server|admin|linux|infrastrukt", "a gear"),
    (r"chmur|cloud", "a cloud"), (r"sklep|handel|e-?commerce", "a shopping bag"),
    (r"kaw|caf", "a coffee cup"), (r"budow|remont|dom", "a house roof"), (r"auto|samoch|mechani", "a car"),
    (r"energi|fotowolt|elektry|prąd|prad", "a lightning bolt"), (r"medy|zdrow|lekar|klinik", "a heart"),
]
ABSTRACT_RE = re.compile(r"(?i)\b(abstract|pattern|interconnected|flow|circuit|digital|stream|network lines|grid|data)\b")


def logo_symbol(request: str, subject: str) -> str:
    """A drawable logo symbol: the model's idea if it is concrete, else objects picked from the request."""
    objects = [obj for pat, obj in LOGO_OBJECTS if re.search(rf"(?i){pat}", request)]
    if subject and not ABSTRACT_RE.search(subject) and len(subject.split(",")) <= 4:
        return subject
    if not objects:
        return "a simple geometric shield emblem"
    objects = objects[:2]
    return f"a shield emblem containing {' and '.join(objects)}"
NOT_DRAWABLE = re.compile(r"(?i)\b(text|letters?|words?|typography|font|written|saying|lettering|logo text|name)\b")


class MediaError(Exception):
    pass


def user_dir(kind: str, fallback: str) -> Path:
    try:
        out = subprocess.run(["xdg-user-dir", kind], capture_output=True, text=True, timeout=3).stdout.strip()
        if out and out != str(Path.home()):
            return Path(out)
    except (OSError, subprocess.SubprocessError):
        pass
    return Path.home() / fallback


def kind_of(path: str) -> str:
    ext = Path(path).suffix.lower()
    if ext in IMAGE_EXT:
        return "image"
    if ext in VIDEO_EXT:
        return "video"
    if ext in MODEL_EXT:
        return "model3d"
    return "other"


def font_path() -> str:
    try:
        out = subprocess.run(["fc-match", "-f", "%{file}", "Roboto:bold"], capture_output=True, text=True, timeout=3)
        if out.stdout.strip() and Path(out.stdout.strip()).exists():
            return out.stdout.strip()
    except (OSError, subprocess.SubprocessError):
        pass
    for cand in ("/usr/share/fonts/truetype/DejaVuSans-Bold.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"):
        if Path(cand).exists():
            return cand
    return ""


class MediaService:
    def __init__(self, config: Any = None, translator: Optional[Callable[[List[str]], List[str]]] = None):
        self.config = config
        self.translator = translator
        self.images_dir = user_dir("PICTURES", "Obrazy") / "FRIDAY"
        self.videos_dir = user_dir("VIDEOS", "Wideo") / "FRIDAY"
        self.attach_dir = Path.home() / ".cache" / "friday-assistant" / "zalaczniki"
        self.recent: List[str] = []          # last attached / generated images — what "zrób rolkę z tego" means
        self._pipe: Any = None
        self._release_timer: Any = None
        import threading
        self._gen_lock = threading.Lock()

    def _cfg(self, key: str, default: Any) -> Any:
        section = getattr(self.config, "media", None)
        value = getattr(section, key, None) if section is not None else None
        return default if value in (None, "") else value

    def remember(self, paths: List[str]):
        imgs = [p for p in paths if kind_of(p) == "image"]
        if imgs:
            self.recent = (imgs + [p for p in self.recent if p not in imgs])[:12]

    # ── analysis input ──────────────────────────────────────────────────────

    @staticmethod
    def image_b64(path: str, max_side: int = 1280) -> str:
        from PIL import Image
        with Image.open(path) as im:
            im = im.convert("RGB")
            im.thumbnail((max_side, max_side))
            buf = io.BytesIO()
            im.save(buf, format="PNG", optimize=True)
        return base64.b64encode(buf.getvalue()).decode()

    @staticmethod
    def video_duration(path: str) -> float:
        try:
            out = subprocess.run([FFPROBE, "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", path],
                                 capture_output=True, text=True, timeout=20).stdout.strip()
            return float(out or 0)
        except (OSError, subprocess.SubprocessError, ValueError):
            return 0.0

    def video_frames(self, path: str, count: int = 4) -> List[str]:
        """`count` evenly spaced frames as base64 PNG (10 %, 35 %, 60 %, 85 % of the clip)."""
        dur = self.video_duration(path)
        if dur <= 0:
            raise MediaError(f"Nie mogę odczytać wideo {Path(path).name}.")
        frames: List[str] = []
        with tempfile.TemporaryDirectory() as tmp:
            for i in range(count):
                t = dur * (0.1 + 0.75 * i / max(1, count - 1))
                out = Path(tmp) / f"f{i}.png"
                subprocess.run([FFMPEG, "-v", "error", "-ss", f"{t:.2f}", "-i", path, "-frames:v", "1", "-y", str(out)],
                               capture_output=True, timeout=60)
                if out.exists():
                    frames.append(self.image_b64(str(out)))
        if not frames:
            raise MediaError(f"Nie udało się wyciągnąć klatek z {Path(path).name}.")
        return frames

    @staticmethod
    def model_summary(path: str) -> str:
        """Plain measurements of an OBJ / STL / glTF model (size in the model's units, vertices, faces)."""
        p = Path(path)
        ext = p.suffix.lower()
        mins = [float("inf")] * 3
        maxs = [float("-inf")] * 3
        verts = faces = 0

        def add(x: float, y: float, z: float):
            for i, v in enumerate((x, y, z)):
                mins[i] = min(mins[i], v)
                maxs[i] = max(maxs[i], v)

        if ext == ".obj":
            for line in p.read_text(encoding="utf-8", errors="replace").splitlines():
                if line.startswith("v "):
                    parts = line.split()
                    if len(parts) >= 4:
                        verts += 1
                        add(float(parts[1]), float(parts[2]), float(parts[3]))
                elif line.startswith("f "):
                    faces += 1
        elif ext == ".stl":
            data = p.read_bytes()
            if data[:5].lower() == b"solid" and b"facet" in data[:1000]:
                for line in data.decode("utf-8", "replace").splitlines():
                    s = line.strip().split()
                    if s[:1] == ["vertex"] and len(s) >= 4:
                        verts += 1
                        add(float(s[1]), float(s[2]), float(s[3]))
                    elif s[:1] == ["facet"]:
                        faces += 1
            elif len(data) >= 84:
                faces = struct.unpack_from("<I", data, 80)[0]
                for i in range(min(faces, 200_000)):
                    base = 84 + i * 50 + 12
                    for k in range(3):
                        if base + 12 * k + 12 <= len(data):
                            add(*struct.unpack_from("<3f", data, base + 12 * k))
                verts = faces * 3
        elif ext in (".gltf", ".glb"):
            raw = p.read_bytes()
            if ext == ".glb":
                length = struct.unpack_from("<I", raw, 12)[0]
                doc: Dict[str, Any] = json.loads(raw[20:20 + length])
            else:
                doc = json.loads(raw)
            accessors: List[Dict[str, Any]] = doc.get("accessors", [])
            meshes: List[Dict[str, Any]] = doc.get("meshes", [])
            for mesh in meshes:
                prims: List[Dict[str, Any]] = mesh.get("primitives", [])
                for prim in prims:
                    attrs: Dict[str, Any] = prim.get("attributes", {})
                    if "POSITION" in attrs:
                        acc: Dict[str, Any] = accessors[int(attrs["POSITION"])]
                        verts += int(acc.get("count", 0))
                        lo: List[float] = list(acc.get("min") or [])
                        hi: List[float] = list(acc.get("max") or [])
                        if len(lo) >= 3 and len(hi) >= 3:
                            add(float(lo[0]), float(lo[1]), float(lo[2]))
                            add(float(hi[0]), float(hi[1]), float(hi[2]))
                    if "indices" in prim:
                        idx: Dict[str, Any] = accessors[int(prim["indices"])]
                        faces += int(idx.get("count", 0)) // 3
            faces = faces or verts // 3
        else:
            return f"Model {p.name}: nieobsługiwany format."
        size = [maxs[i] - mins[i] for i in range(3)] if verts else [0.0, 0.0, 0.0]
        return (f"Model 3D {p.name} ({ext[1:].upper()}, {p.stat().st_size / 1024:.0f} KB): wierzchołków {verts}, ścian {faces}, "
                f"wymiary (jednostki modelu) X={size[0]:.3g} Y={size[1]:.3g} Z={size[2]:.3g}.")

    # ── image generation ────────────────────────────────────────────────────

    def _english(self, prompt: str) -> str:
        """Stable Diffusion understands English best — translated by the local Ollama model, never a web service."""
        llm = getattr(self.config, "llm", None)
        host = str(getattr(llm, "host", "") or "http://localhost:11434")
        model = str(getattr(llm, "model", "") or "gemma4:latest")
        try:
            r = httpx.post(f"{host}/api/chat", timeout=60.0, json={
                "model": model, "stream": False, "think": False, "options": {"temperature": 0.1},
                "messages": [{"role": "system", "content": "Translate the user's text to English. Reply with the translation only."},
                             {"role": "user", "content": prompt}]})
            out = str(r.json().get("message", {}).get("content", "")).strip() if r.status_code == 200 else ""
        except (httpx.HTTPError, ValueError):
            out = ""
        return out or prompt

    def _model_name(self) -> str:
        name = str(self._cfg("local_model", LIGHTNING_NAME))
        return LIGHTNING_NAME if name in ("stabilityai/sdxl-turbo", "stabilityai/sd-turbo") else name   # non-commercial → swap

    def plan(self, request: str, kind_hint: str = "") -> Dict[str, str]:
        """The user's sentence → {kind, subject (English, only what to draw), name, tagline} via the local model.
        'średnie to logo, możesz wygenerować logo firmy … o nazwie Krzywińskidev?' → kind logo, subject 'shield with a
        camera lens and network nodes…', name 'Krzywińskidev'. Opinions and chatter are dropped."""
        llm = getattr(self.config, "llm", None)
        host = str(getattr(llm, "host", "") or "http://localhost:11434")
        model = str(getattr(llm, "model", "") or "gemma4:latest")
        system = (
            "You turn a Polish request for an image into JSON for an image generator. Keys: "
            '"kind": one of logo, icon, poster, banner, photo, illustration; '
            '"subject": a concise English list of VISUAL things to draw, comma separated, max 30 words — never text, '
            "letters or the company name; for a logo give ONE simple emblem idea built from at most 2–3 concrete "
            "objects relevant to the business plus 2 colors (e.g. 'shield with a camera lens and a network node, navy "
            "and sky blue') — no patterns, no circuit boards, no collections; "
            '"name": the exact company/brand name to write, copied letter by letter from the request (keep Polish '
            'letters), or "" if none; '
            '"tagline": max 6 Polish words naming what the company does, only for a logo, else "". '
            "Ignore opinions and chatter (e.g. 'średnie', 'spróbuj jeszcze raz'). Reply with JSON only.")
        plan: Dict[str, str] = {}
        try:
            r = httpx.post(f"{host}/api/chat", timeout=90.0, json={
                "model": model, "stream": False, "think": False, "format": "json", "options": {"temperature": 0.2},
                "messages": [{"role": "system", "content": system}, {"role": "user", "content": request}]})
            if r.status_code == 200:
                plan = json.loads(r.json().get("message", {}).get("content", "") or "{}")
        except (httpx.HTTPError, ValueError):
            plan = {}
        kind = str(plan.get("kind") or kind_hint or "illustration").lower()
        kind = kind if kind in STYLE else (kind_hint if kind_hint in STYLE else "illustration")
        if kind_hint == "logo":
            kind = "logo"
        elif kind == "logo" and not re.search(r"(?i)\blog(o|otyp)\w*|znak\w*\s+firmow|emblemat|sygnet", request):
            kind = "illustration"                         # 4 logo variants only when the user asked for a logo
        subject = NOT_DRAWABLE.sub("", str(plan.get("subject") or "")).strip(" ,.")
        name = str(plan.get("name") or "").strip(" „”\"'")
        if name and name.lower() not in request.lower():
            name = ""                                    # never typeset a name the user did not write
        if not name:
            m = re.search(r"(?i)\b(?:o\s+nazwie|nazwa(?:\s+firmy)?|dla\s+firmy|firma)\s*[:„\"]*\s*([A-ZĄĆĘŁŃÓŚŹŻ][\w.&+-]{1,40})", request)
            name = m.group(1).strip(" .,?!") if m else ""
        if not subject:
            subject = self._english(request)
        tagline = str(plan.get("tagline") or "").strip(" .") if kind == "logo" else ""
        return {"kind": kind, "subject": subject[:300], "name": name[:40], "tagline": tagline[:60]}

    def local_status(self) -> str:
        """'' when the local generator is ready, else a Polish explanation of what is missing."""
        import importlib.util
        try:
            if not (importlib.util.find_spec("diffusers") and importlib.util.find_spec("torch")
                    and importlib.util.find_spec("accelerate")):
                return "brakuje pakietów diffusers / torch / accelerate"
            import torch
            if not torch.cuda.is_available():
                return "PyTorch nie widzi karty NVIDIA (zainstalowana wersja bez CUDA)"
        except (ImportError, ValueError):
            return "brakuje pakietów diffusers / torch"
        if self._model_name() == LIGHTNING_NAME:
            try:
                from huggingface_hub import try_to_load_from_cache
                need = [(LIGHTNING_REPO, LIGHTNING_FILE), (SDXL_BASE, "model_index.json"),
                        (SDXL_BASE, "text_encoder_2/model.fp16.safetensors"), (SDXL_VAE, "diffusion_pytorch_model.safetensors")]
                if not all(isinstance(try_to_load_from_cache(r, f), str) for r, f in need):
                    return "model nie jest pobrany (python tools/install_image_model.py, ok. 7 GB, jednorazowo)"
            except ImportError:
                return "brakuje pakietu huggingface_hub"
        return ""

    def local_available(self) -> bool:
        return self.local_status() == ""

    def _free_vram(self) -> None:
        """Ask Ollama (localhost) to unload its models — SDXL and an 8 GB card cannot hold both. They reload on demand."""
        llm = getattr(self.config, "llm", None)
        host = str(getattr(llm, "host", "") or "http://localhost:11434")
        try:
            for m in httpx.get(f"{host}/api/ps", timeout=5.0).json().get("models", []):
                httpx.post(f"{host}/api/generate", json={"model": m.get("name"), "keep_alive": 0}, timeout=20.0)
        except (httpx.HTTPError, ValueError):
            pass

    def _load_pipe(self) -> Any:
        import importlib
        torch: Any = importlib.import_module("torch")            # optional: only when installed
        diffusers: Any = importlib.import_module("diffusers")
        name = self._model_name()
        try:                                                     # no loading progress bars in FRIDAY's log
            diffusers.utils.logging.set_verbosity_error()
            diffusers.utils.logging.disable_progress_bar()
            importlib.import_module("transformers").utils.logging.disable_progress_bar()
        except Exception:
            pass
        if name == LIGHTNING_NAME:
            from huggingface_hub import hf_hub_download, try_to_load_from_cache
            from safetensors.torch import load_file
            # load from the local snapshot folders: only the parts we downloaded, and never a network call
            base_dir = str(Path(try_to_load_from_cache(SDXL_BASE, "model_index.json")).parent)
            vae_dir = str(Path(try_to_load_from_cache(SDXL_VAE, "config.json")).parent)
            unet = diffusers.UNet2DConditionModel.from_config(
                diffusers.UNet2DConditionModel.load_config(base_dir, subfolder="unet"))
            unet.load_state_dict(load_file(hf_hub_download(LIGHTNING_REPO, LIGHTNING_FILE, local_files_only=True)))
            unet = unet.to(torch.float16)
            vae = diffusers.AutoencoderKL.from_pretrained(vae_dir, torch_dtype=torch.float16)
            pipe: Any = diffusers.StableDiffusionXLPipeline.from_pretrained(
                base_dir, unet=unet, vae=vae, torch_dtype=torch.float16, variant="fp16")
            pipe.scheduler = diffusers.EulerDiscreteScheduler.from_config(pipe.scheduler.config, timestep_spacing="trailing")
        else:
            pipe = diffusers.AutoPipelineForText2Image.from_pretrained(name, torch_dtype=torch.float16, variant="fp16")
        pipe.enable_model_cpu_offload()                          # only the active part sits on the GPU (≈5 GB peak)
        pipe.set_progress_bar_config(disable=True)
        return pipe

    def release(self) -> None:
        """Drop the pipeline (≈7 GB of RAM) — called after a few idle minutes."""
        self._pipe = None
        try:
            import gc
            import torch
            gc.collect()
            torch.cuda.empty_cache()
        except Exception:
            pass

    def _arm_release_timer(self) -> None:
        import threading
        if getattr(self, "_release_timer", None) is not None:
            self._release_timer.cancel()
        self._release_timer = threading.Timer(float(self._cfg("keep_loaded_s", 600)), self.release)
        self._release_timer.daemon = True
        self._release_timer.start()

    def _generate_local(self, prompt: str, width: int, height: int, seed: Optional[int] = None) -> bytes:
        import importlib
        torch: Any = importlib.import_module("torch")
        with self._gen_lock:
            if self._pipe is None:
                self._free_vram()
                self._pipe = self._load_pipe()
            else:
                self._free_vram()
            gen = torch.Generator("cpu").manual_seed(int(seed)) if seed is not None else None
            result: Any = self._pipe(prompt=prompt, negative_prompt=None, num_inference_steps=4, guidance_scale=0.0,
                                     width=width, height=height, generator=gen)
            self._arm_release_timer()
        buf = io.BytesIO()
        result.images[0].save(buf, format="PNG")
        return buf.getvalue()

    def generate_image(self, prompt: str, width: int = 1024, height: int = 1024) -> Dict[str, Any]:
        prompt = prompt.strip()
        if not prompt:
            raise MediaError("Napisz, co ma przedstawiać grafika.")
        if not self.local_available():
            raise MediaError("Grafiki generuję tylko lokalnie, a lokalny generator nie jest gotowy: "
                             f"{self.local_status() or 'brak pakietów lub modelu'}.")
        plan = self.plan(prompt)
        if plan["kind"] == "logo":
            return self.generate_logo(prompt, plan)
        english = f"{plan['subject']}, {STYLE[plan['kind']]}"
        if (width, height) == (1024, 1024) and plan["kind"] in SIZES:
            width, height = SIZES[plan["kind"]]
        try:
            data, used = self._generate_local(english, width, height), "SDXL-Lightning (lokalnie, GPU)"
        except Exception as e:
            raise MediaError(f"Lokalny generator zawiódł: {e}") from e
        path = self._save_image(data, "grafika")
        self.remember([str(path)])
        return {"path": str(path), "backend": used, "prompt_en": english, "kind": plan["kind"]}

    def generate_logo(self, request: str, plan: Optional[Dict[str, str]] = None, variants: int = 4) -> Dict[str, Any]:
        """Logo = generated symbol (no letters) + the name set in a real font. 4 variants, 2 layouts, a 2×2 sheet."""
        from PIL import Image
        import logo_maker
        plan = plan or self.plan(request, "logo")
        name = plan.get("name", "")
        symbol_idea = logo_symbol(request, plan.get("subject", ""))
        prompt = f"logo icon of {symbol_idea}, {STYLE['logo']}"   # SDXL weighs the first words most
        candidates = []
        for i in range(variants + 2):                    # a few spares: keep the cleanest symbols
            try:
                data = self._generate_local(prompt, 1024, 1024, seed=4242 + i * 1013)
            except Exception as e:
                raise MediaError(f"Lokalny generator zawiódł: {e}") from e
            img = Image.open(io.BytesIO(data)).convert("RGB")
            candidates.append((logo_maker.cleanliness(img), data, img))
        candidates.sort(key=lambda c: -c[0])
        files: List[str] = []
        composed = []
        for i, (_score, data, raw) in enumerate(candidates[:variants]):
            symbol = logo_maker.clean_symbol(raw)
            sym_path = self._save_image(data, f"logo_symbol{i + 1}")
            if name:
                layout = "stacked" if i % 2 == 0 else "horizontal"
                img = logo_maker.compose(symbol, name, plan.get("tagline", ""), layout,
                                         logo_maker.FONT_CHOICES[i % len(logo_maker.FONT_CHOICES)])
                buf = io.BytesIO()
                img.save(buf, format="PNG")
                files.append(str(self._save_image(buf.getvalue(), f"logo_{i + 1}")))
                composed.append(img)
            else:
                files.append(str(sym_path))
                composed.append(symbol.convert("RGB"))
        sheet = logo_maker.contact_sheet(composed)
        buf = io.BytesIO()
        sheet.save(buf, format="PNG")
        sheet_path = self._save_image(buf.getvalue(), "logo_warianty")
        self.remember(files)
        return {"path": str(sheet_path), "files": files, "backend": "SDXL-Lightning (symbol) + czcionka (nazwa)",
                "prompt_en": prompt, "kind": "logo", "name": name, "tagline": plan.get("tagline", "")}

    def _save_image(self, data: bytes, stem: str) -> Path:
        self.images_dir.mkdir(parents=True, exist_ok=True)
        ext = ".png" if data[:4] == b"\x89PNG" else ".jpg"
        path = self.images_dir / f"{stem}_{_dt.datetime.now():%Y%m%d_%H%M%S_%f}{ext}"
        path.write_bytes(data)
        return path

    def generate_reel_images(self, topic: str, count: int = 3,
                             progress: Optional[Callable[[int, int], None]] = None) -> List[str]:
        """Vertical (768×1344, an SDXL bucket close to 9:16) pictures for a reel — same topic, different shots."""
        if not self.local_available():
            raise MediaError("Grafiki generuję tylko lokalnie, a lokalny generator nie jest gotowy: "
                             f"{self.local_status() or 'brak pakietów lub modelu'}.")
        english = self._english(topic)
        shots = ("wide establishing shot", "close-up detail shot", "dynamic angle, people or action")
        paths: List[str] = []
        for i in range(count):
            if progress:
                progress(i + 1, count)
            prompt = (f"{english}, {shots[i % len(shots)]}, vertical composition for a social media reel, "
                      "professional photography, vivid colors, sharp focus, high quality")
            try:
                data = self._generate_local(prompt, 768, 1344, seed=1000 + i * 7919)
            except Exception as e:
                raise MediaError(f"Lokalny generator zawiódł: {e}") from e
            paths.append(str(self._save_image(data, f"rolka_kadr{i + 1}")))
        self.remember(paths)
        return paths

    # ── reels ───────────────────────────────────────────────────────────────

    @staticmethod
    def _ff_escape(path: str) -> str:
        return path.replace("\\", "\\\\").replace(":", "\\:").replace("'", "\\'")

    def make_reel(self, images: List[str], caption: str = "", seconds: float = 3.0,
                  brand: str = "krzywińskidev.pl") -> Dict[str, Any]:
        images = [p for p in images if kind_of(p) == "image" and Path(p).exists()][:20]
        if not images:
            raise MediaError("Do rolki potrzebuję zdjęć lub grafik — dołącz je przyciskiem 📎 albo wygeneruj grafikę.")
        if not Path(FFMPEG).exists() and not shutil.which("ffmpeg"):
            raise MediaError("Brak programu ffmpeg (zypper install ffmpeg).")
        fade = 0.6 if len(images) > 1 else 0.0
        frames = int(seconds * FPS)
        font = font_path()
        self.videos_dir.mkdir(parents=True, exist_ok=True)
        out = self.videos_dir / f"rolka_{_dt.datetime.now():%Y%m%d_%H%M%S}.mp4"
        args: List[str] = [FFMPEG, "-v", "error", "-y"]
        chains: List[str] = []
        for i, img in enumerate(images):
            args += ["-i", img]
            # centred picture on a blurred copy of itself, then a slow zoom (Ken Burns)
            chains.append(
                f"[{i}:v]split[a{i}][b{i}];"
                f"[a{i}]scale={REEL_W}:{REEL_H}:force_original_aspect_ratio=increase,crop={REEL_W}:{REEL_H},boxblur=28:4,"
                f"eq=brightness=-0.08,setsar=1[bg{i}];"
                f"[b{i}]scale={REEL_W}:{REEL_H}:force_original_aspect_ratio=decrease,setsar=1[fg{i}];"
                f"[bg{i}][fg{i}]overlay=(W-w)/2:(H-h)/2,"
                f"zoompan=z='min(zoom+0.0007,1.08)':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d={frames}"
                f":s={REEL_W}x{REEL_H}:fps={FPS},format=yuv420p[v{i}]")
        last = "v0"
        for i in range(1, len(images)):
            offset = i * (seconds - fade)
            chains.append(f"[{last}][v{i}]xfade=transition=fade:duration={fade}:offset={offset:.2f}[x{i}]")
            last = f"x{i}"
        with tempfile.TemporaryDirectory() as tmp:
            text_parts: List[str] = []
            if caption.strip() and font:
                cap = Path(tmp) / "caption.txt"
                cap.write_text("\n".join(textwrap.wrap(caption.strip(), 26)[:5]), encoding="utf-8")
                text_parts.append(f"drawtext=fontfile='{self._ff_escape(font)}':textfile='{self._ff_escape(str(cap))}'"
                                  ":fontsize=66:fontcolor=white:line_spacing=14:box=1:boxcolor=black@0.45:boxborderw=28"
                                  ":x=(w-text_w)/2:y=h*0.70")
            if brand and font:
                br = Path(tmp) / "brand.txt"
                br.write_text(brand, encoding="utf-8")
                text_parts.append(f"drawtext=fontfile='{self._ff_escape(font)}':textfile='{self._ff_escape(str(br))}'"
                                  ":fontsize=40:fontcolor=white@0.85:x=(w-text_w)/2:y=h-150")
            graph = ";".join(chains)
            if text_parts:
                graph += f";[{last}]" + ",".join(text_parts) + "[out]"
                last = "out"
            args += ["-filter_complex", graph, "-map", f"[{last}]", "-c:v", "libx264", "-preset", "medium", "-crf", "20",
                     "-pix_fmt", "yuv420p", "-movflags", "+faststart", "-r", str(FPS), str(out)]
            res = subprocess.run(args, capture_output=True, text=True, timeout=600)
        if res.returncode != 0 or not out.exists():
            raise MediaError(f"FFmpeg nie złożył rolki: {res.stderr.strip()[-400:]}")
        total = len(images) * seconds - (len(images) - 1) * fade
        thumb = out.with_suffix(".jpg")
        subprocess.run([FFMPEG, "-v", "error", "-ss", f"{min(1.0, total / 2):.2f}", "-i", str(out), "-frames:v", "1",
                        "-vf", "scale=360:-1", "-y", str(thumb)], capture_output=True, timeout=60)
        return {"path": str(out), "seconds": round(total, 1), "images": len(images),
                "thumb": str(thumb) if thumb.exists() else ""}


# ── intents ──────────────────────────────────────────────────────────────────

GEN_RE = re.compile(
    r"(?i)^\s*(?:(?:friday|piątek|piatek)[,!\s]+)?(?:proszę\s+|prosze\s+)?"
    r"(?:wygeneruj|wygenerować|wygenerowac|generuj|narysuj|stwórz|stworz|zrób|zrob|zaprojektuj|przygotuj)\s+"
    r"(?:mi\s+)?(?:\w+\s+)?(?P<noun>grafik\w*|obraz\w*|obrazek|ilustracj\w*|logo|logotyp\w*|plakat\w*|baner\w*|banner\w*|"
    r"zdjęci\w*|zdjeci\w*|ikon\w*|miniatur\w*|thumbnail\w*|wizualizacj\w*|tło|tlo)\b[\s:,-]*(?P<prompt>.*)$")
REEL_RE = re.compile(
    r"(?i)^\s*(?:(?:friday|piątek|piatek)[,!\s]+)?(?:proszę\s+|prosze\s+)?"
    r"(?:zrób|zrob|złóż|zloz|stwórz|stworz|wygeneruj|przygotuj|zmontuj)\s+(?:mi\s+)?(?:krótk\w+\s+|krotk\w+\s+)?"
    r"(?:rolk\w*|reel\w*|film\w*|wideo|video|klip\w*|short\w*|tiktok\w*)\b[\s:,-]*(?P<caption>.*)$")


def media_intent(text: str) -> Optional[Dict[str, str]]:
    m = REEL_RE.match(text or "")
    if m:
        cap = re.sub(r"(?i)^(?:z\s+(?:tych|tego|tej|ostatni\w*|wygenerowan\w*|załączon\w*|zalaczon\w*)\s+"
                     r"(?:zdjęć|zdjec|grafik|obrazów|obrazow|obrazk\w*|plików|plikow)\s*)?(?:z\s+napisem|napis|z\s+tekstem|tekst)?[\s:„\"]*",
                     "", m.group("caption").strip()).strip(" „”\"")
        return {"kind": "reel", "caption": cap}
    m = GEN_RE.match(text or "")
    if m and len(m.group("prompt").strip()) >= 3:
        noun = m.group("noun").lower()
        # "grafikę: X" → X; "plakat na promocję" → "plakat na promocję" (the noun says what to draw)
        generic = noun.startswith(("grafik", "obraz", "ilustracj", "zdjęci", "zdjeci"))
        prompt = m.group("prompt").strip(" „”\"")
        return {"kind": "image", "prompt": prompt if generic else f"{m.group('noun')} {prompt}"}
    return None
