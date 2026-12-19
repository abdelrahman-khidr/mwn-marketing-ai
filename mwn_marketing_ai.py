"""Compatibility entry point retained for existing launchers and saved workflows."""

import os
import sys

if sys.stdout is None:
    sys.stdout = open(os.devnull, "w")
if sys.stderr is None:
    sys.stderr = open(os.devnull, "w")

from mwn_app.config import (
    APP_DIR,
    APP_NAME,
    CLIPS_DIR,
    LANGUAGES,
    MODEL_DIR,
    MODEL_EXPECTED_BYTES,
    MODEL_FILES,
    MODEL_MARKER,
    MODEL_REPO,
    OLLAMA_BASE,
    OLLAMA_MODELS_DIR,
    OUT_DIR,
    PROJECT_DIR,
    PROJECTS_DIR,
    TASKS,
    TEMP_DIR,
    YT_RE,
)
from mwn_app.transcription import (
    Engine,
    ensure_model,
    model_ready,
    run_job,
    transcribe_clip_window,
)
from mwn_app.utilities import (
    Cancelled,
    _rebase_project_path,
    caption_cues,
    clean_post_text,
    dir_size,
    hms,
    safe_name,
    srt_time,
)

__all__ = [
    "APP_NAME",
    "PROJECT_DIR",
    "APP_DIR",
    "MODEL_DIR",
    "TEMP_DIR",
    "OUT_DIR",
    "CLIPS_DIR",
    "PROJECTS_DIR",
    "OLLAMA_MODELS_DIR",
    "OLLAMA_BASE",
    "MODEL_REPO",
    "MODEL_FILES",
    "MODEL_EXPECTED_BYTES",
    "MODEL_MARKER",
    "LANGUAGES",
    "TASKS",
    "YT_RE",
    "Cancelled",
    "dir_size",
    "safe_name",
    "_rebase_project_path",
    "clean_post_text",
    "srt_time",
    "caption_cues",
    "hms",
    "model_ready",
    "ensure_model",
    "transcribe_clip_window",
    "run_job",
    "Engine",
]
if __name__ == "__main__":
    from mwn_app.cli import main

    raise SystemExit(main())
