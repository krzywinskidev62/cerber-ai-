#!/usr/bin/env python3
"""
One-time download of F.R.I.D.A.Y.'s local image generator (then it works fully offline):

  • SDXL 1.0 base — text encoders, tokenizers, scheduler (stabilityai/stable-diffusion-xl-base-1.0, CreativeML OpenRAIL++-M)
  • SDXL-Lightning 4-step UNet (ByteDance/SDXL-Lightning, OpenRAIL++) — 4 steps instead of 30–50
  • SDXL VAE fp16-fix (madebyollin/sdxl-vae-fp16-fix, MIT) — no black/NaN images in float16

All three allow commercial use (within OpenRAIL++'s use restrictions) — unlike SDXL-Turbo / SD-Turbo, whose
Stability AI licence is non-commercial. ~6.9 GB into the Hugging Face cache (~/.cache/huggingface).

    python tools/install_image_model.py
"""
import sys

from huggingface_hub import hf_hub_download, snapshot_download

BASE = "stabilityai/stable-diffusion-xl-base-1.0"
LIGHTNING = ("ByteDance/SDXL-Lightning", "sdxl_lightning_4step_unet.safetensors")
VAE = "madebyollin/sdxl-vae-fp16-fix"


def main() -> int:
    snapshot_download(BASE, allow_patterns=[
        "model_index.json", "scheduler/*", "tokenizer/*", "tokenizer_2/*", "unet/config.json",
        "text_encoder/config.json", "text_encoder/model.fp16.safetensors",
        "text_encoder_2/config.json", "text_encoder_2/model.fp16.safetensors"])
    snapshot_download(VAE, allow_patterns=["config.json", "diffusion_pytorch_model.safetensors"])
    hf_hub_download(*LIGHTNING)
    print("OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
