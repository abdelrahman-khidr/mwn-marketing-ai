"""User settings that persist between sessions (``runtime/settings.json``).

Only small, user-chosen preferences live here; paths and model constants stay
in :mod:`mwn_app.config`. A missing or unreadable file means defaults, and
keys that are no longer used are ignored.
"""

from __future__ import annotations

import json
from typing import Any

from .config import APP_DIR
from .utilities import write_json_atomic

SETTINGS_PATH = APP_DIR / "settings.json"
DEFAULTS: dict[str, Any] = {
    # "caption_cleanup" (local AI punctuation pass on captions) was removed in
    # 2.8.20; a saved value is ignored like any other unknown key.
    # Each new clip gets a random, readable caption look (color, font, outline,
    # box/glow/shadow, spoken-word highlight). Off = the classic white style.
    "random_caption_styles": True,
    # New clips cut to a closer framing on key lines (2.10.0).
    "key_line_zooms": True,
    # The pace of new clips (2.11.0): long pauses shortened, a finished sentence
    # at the end, the strongest line first, and slow zooms between the cuts.
    "shorter_pauses": True,
    "clean_endings": True,
    "strong_openings": True,
    "slow_zooms": True,
    # New clips get a matching nasheed when the library has any (2.9.57).
    "auto_nasheed": True,
    # How loud that nasheed is, 5 to 100 (2.9.69). 50 is the recommended level.
    "nasheed_volume": 50,
    # Interface colors: "dark" (original) or "light" (white with the logo's blue).
    "theme": "dark",
    # The Setup tab's last test of each service: state, text, date and a short
    # hash that tells whether the key changed since. Never a key (2.9.53).
    "connection_checks": {},
    # The Setup tab's choices, only where they differ from jobs.py's defaults:
    # {job: level} and {job: backup}, and the monthly amount to warn at (0: none).
    "job_levels": {},
    "job_backups": {},
    "spend_limit_usd": 0.0,
}


def load_settings() -> dict[str, Any]:
    settings = dict(DEFAULTS)
    try:
        saved = json.loads(SETTINGS_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return settings
    if isinstance(saved, dict):
        settings.update({key: saved[key] for key in DEFAULTS if key in saved})
    return settings


def save_settings(**changes: Any) -> dict[str, Any]:
    """Merge known keys into the saved settings and write them atomically."""
    settings = load_settings()
    settings.update({key: value for key, value in changes.items() if key in DEFAULTS})
    APP_DIR.mkdir(parents=True, exist_ok=True)
    write_json_atomic(SETTINGS_PATH, settings)
    return settings


def current_theme() -> str:
    from .themes import THEMES

    theme = str(load_settings().get("theme") or "dark")
    return theme if theme in THEMES else "dark"


def auto_nasheed_enabled() -> bool:
    return bool(load_settings().get("auto_nasheed", True))


def default_nasheed_volume() -> int:
    try:
        return max(5, min(100, int(load_settings()["nasheed_volume"])))
    except (TypeError, ValueError):
        return DEFAULTS["nasheed_volume"]


def key_line_zooms_enabled() -> bool:
    return bool(load_settings().get("key_line_zooms", True))


def shorter_pauses_enabled() -> bool:
    return bool(load_settings().get("shorter_pauses", True))


def clean_endings_enabled() -> bool:
    return bool(load_settings().get("clean_endings", True))


def strong_openings_enabled() -> bool:
    return bool(load_settings().get("strong_openings", True))


def slow_zooms_enabled() -> bool:
    return bool(load_settings().get("slow_zooms", True))


def random_caption_styles_enabled() -> bool:
    return bool(load_settings().get("random_caption_styles", True))
