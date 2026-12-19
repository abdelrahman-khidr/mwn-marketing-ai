"""Portable paths and process environment for MWN Marketing AI."""

from __future__ import annotations

import os
import re
import sys
import tempfile
from pathlib import Path

APP_NAME = "MWN Marketing AI"
PROJECT_DIR = Path(__file__).resolve().parent.parent
APP_DIR = PROJECT_DIR / "runtime"
MODEL_DIR = APP_DIR / "models" / "faster-whisper-large-v3-turbo"
TEMP_DIR = APP_DIR / "temp"
OUT_DIR = PROJECT_DIR / "outputs" / "transcripts"
CLIPS_DIR = OUT_DIR / "Instagram Clips"
PROJECTS_DIR = PROJECT_DIR / "projects"
OLLAMA_MODELS_DIR = APP_DIR / "ollama-models"
OLLAMA_BASE = "http://127.0.0.1:11435"

MODEL_REPO = "mobiuslabsgmbh/faster-whisper-large-v3-turbo"
# Every OpenAI request (clip analysis, post copy, cover titles) uses this model.
# gpt-6.2-sol since 2.8.12: $2 input / $10 output per 1M tokens against $10 / $50
# for gpt-6-astra (developers.openai.com/api/docs/pricing, 2026-11-25), chosen
# to fit the user's monthly budget. gpt-6.1-terra ($1 / $5) is cheaper still.
OPENAI_RESPONSE_MODEL = "gpt-6.2-sol"
# 2.9.41: small, structured picks (the 10 Takeaways "Refine with ChatGPT"
# button) use the cheapest model with Structured Outputs: gpt-6-luna,
# $0.10 input / $0.50 output per 1M tokens (pricing page, 2026-12-13).
OPENAI_CHEAP_MODEL = "gpt-6-luna"
# 2.9.44: the 10 Takeaways text (Generate with ChatGPT and "4 more" alternates)
# uses OpenAI's flagship, gpt-6.3-astra ($8 input / $40 output per 1M tokens,
# pricing page read 2026-12-17), at medium reasoning effort: the user wants the
# best reading of the transcript. Clips, posts and covers keep the model above.
TAKEAWAYS_MODEL = "gpt-6.3-astra"
TAKEAWAYS_EFFORT = "medium"
TAKEAWAYS_PRICE_PER_M = (8.0, 40.0)  # USD per 1M tokens: input, output
# Clip length limits. "Allow longer clips" raises the limit from 60 s to
# LONG_CLIP_SECONDS; since 2.8.15 that is 120 s (was 90 s), so ChatGPT can
# pick whole stories and complete beats that run past 90 s. Instagram
# recommends Reels up to 3 minutes to non-followers.
CLIP_SECONDS = 60
LONG_CLIP_SECONDS = 120
MODEL_FILES = [
    "config.json",
    "model.bin",
    "preprocessor_config.json",
    "tokenizer.json",
    "vocabulary.txt",
    "vocabulary.json",
]
MODEL_EXPECTED_BYTES = 1_700_000_000
MODEL_MARKER = MODEL_DIR / ".mwn_complete"

LANGUAGES = {
    "Auto-detect": None,
    "English": "en",
    "Spanish": "es",
    "French": "fr",
    "German": "de",
    "Italian": "it",
    "Portuguese": "pt",
    "Dutch": "nl",
    "Russian": "ru",
    "Arabic": "ar",
    "Hindi": "hi",
    "Urdu": "ur",
    "Turkish": "tr",
    "Polish": "pl",
    "Indonesian": "id",
    "Japanese": "ja",
    "Korean": "ko",
    "Chinese": "zh",
}
TASKS = {"Transcribe (original language)": "transcribe", "Translate to English": "translate"}
YT_RE = re.compile(
    r"^(https?://)?(www\.|m\.|music\.)?(youtube\.com|youtu\.be|youtube-nocookie\.com)/", re.I
)


def configure_environment() -> None:
    """Keep app data, temporary files, and model caches beside this installation."""
    locations = {
        "TEMP": TEMP_DIR,
        "TMP": TEMP_DIR,
        "HF_HOME": APP_DIR / "cache" / "huggingface",
        "HUGGINGFACE_HUB_CACHE": APP_DIR / "cache" / "huggingface" / "hub",
        "TORCH_HOME": APP_DIR / "cache" / "torch",
        "XDG_CACHE_HOME": APP_DIR / "cache",
        "PIP_CACHE_DIR": APP_DIR / "cache" / "pip",
        "CUDA_CACHE_PATH": APP_DIR / "cache" / "cuda",
        "OLLAMA_MODELS": OLLAMA_MODELS_DIR,
    }
    for name, path in locations.items():
        path.mkdir(parents=True, exist_ok=True)
        os.environ[name] = str(path)
    tempfile.tempdir = str(TEMP_DIR)
    os.environ["OLLAMA_HOST"] = "127.0.0.1:11435"
    os.environ["MWN_OLLAMA_BASE"] = OLLAMA_BASE
    os.environ.setdefault("HF_HUB_DISABLE_TELEMETRY", "1")
    os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")
    if "--download-model" not in sys.argv:
        os.environ.setdefault("HF_HUB_DISABLE_PROGRESS_BARS", "1")
    python_scripts = str(Path(sys.executable).parent)
    os.environ["PATH"] = python_scripts + os.pathsep + os.environ.get("PATH", "")


configure_environment()
