"""Which AI does which job, and what steps in when it can't (2.9.54).

One table for the whole app. The Setup tab shows it and saves the user's
choices in ``runtime/settings.json``; the code that does a job only asks
``model(job)`` or ``runs_on_pc(job)``. The defaults are what the app used
before there was a choice.

Backups: a free one steps in by itself. A paid one is only offered, with its
price, and used if the user says yes: a failed request may already have been
charged, so nothing is ever sent again silently.
"""

from __future__ import annotations

import threading
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Any

from . import keys
from .config import (
    OPENAI_BEST_MODEL,
    OPENAI_LOW_MODEL,
    OPENAI_RESPONSE_MODEL,
)
from .settings import load_settings, save_settings

# USD per 1M tokens: input, input from OpenAI's cache, output
# (developers.openai.com/api/docs/pricing, read 2026-12-26; requests above
# 272,000 input tokens cost more, far beyond any talk).
PRICES = {
    OPENAI_BEST_MODEL: (8.0, 0.40, 40.0),
    OPENAI_RESPONSE_MODEL: (2.0, 0.10, 10.0),
    OPENAI_LOW_MODEL: (1.0, 0.05, 5.0),
    "gpt-6-luna": (0.10, 0.01, 0.50),
    "gpt-6.2-astra": (8.0, 0.40, 40.0),
    "gpt-6.1-sol": (2.0, 0.10, 10.0),
    "gpt-6-astra": (10.0, 1.00, 50.0),
    "gpt-6-sol": (2.0, 0.20, 10.0),
    "gpt-5.6-sol": (5.0, 0.50, 30.0),
    "gpt-5.6-terra": (2.0, 0.20, 12.0),
    "gpt-5.6-luna": (0.20, 0.02, 1.20),
    "gpt-5.5": (5.0, 0.50, 30.0),
    "gpt-5.4": (2.50, 0.25, 15.0),
    "gpt-5.4-mini": (0.75, 0.075, 4.50),
    "gpt-5.2": (1.75, 0.175, 14.0),
}
SUGGESTED = {
    "best": OPENAI_BEST_MODEL,
    "balanced": OPENAI_RESPONSE_MODEL,
    "low": OPENAI_LOW_MODEL,
}
# Every other model that takes the app's requests: the Responses API with a JSON
# schema and "low" and "medium" reasoning (each model's own page, 2026-12-26).
# Left out: the Pro models (no JSON schema, or minutes per answer, so a request
# could be paid for and given up on) and those OpenAI marks as deprecated.
OTHER_MODELS = tuple(name for name in PRICES if name not in SUGGESTED.values())
MODELS = {**SUGGESTED, **{name: name for name in OTHER_MODELS}}


def model_title(name: str) -> str:
    """'gpt-6.2-sol' as 'GPT-6.2 Sol'"""
    maker, version, *kind = name.split("-")
    return " ".join([f"{maker.upper()}-{version}", *(word.title() for word in kind)])


LABELS = {**{level: model_title(name) for level, name in MODELS.items()}, "pc": "This PC"}
_NOTES = {"best": " (best quality)", "balanced": " (balanced)", "low": " (low cost)"}
_CHATGPT = tuple(SUGGESTED)


@dataclass(frozen=True)
class Job:
    id: str
    title: str
    text: str  # what it does, in plain words
    sends: str  # what leaves this PC
    levels: tuple[str, ...]
    default: str
    backups: tuple[str, ...] = ()  # "pc", "ask", "off"; the first is the default
    unit: str = ""  # "a talk": what one use is
    tokens: tuple[int, int] = (0, 0)  # input and output of a usual use, from the usage log
    labels: tuple[str, ...] = ()  # its requests' names in the usage log
    needs: str = ""  # shown when ChatGPT is not connected


JOBS = (
    Job(
        "transcribe",
        "Transcribe talks",
        "Turns the talk into text and captions.",
        "Nothing is sent.",
        ("pc",),
        "pc",
    ),
    Job(
        "clips",
        "Choose clips",
        "Reads the whole talk and picks the best moments.",
        "Sends the talk's transcript, unless it runs on this PC.",
        (*_CHATGPT, "pc", *OTHER_MODELS),
        "balanced",
        ("pc", "off"),
        "a talk",
        (12_500, 5_800),
        ("story_clips", "referent_check", "clip_analysis", "pass1_candidates", "pass2_ranking"),
        "ChatGPT is not connected, so it can't choose clips. Connect it under Setup.",
    ),
    Job(
        "posts",
        "Post text",
        "Writes a clip's caption and hashtags.",
        "Sends that clip's transcript.",
        (*_CHATGPT, *OTHER_MODELS),
        "balanced",
        ("ask", "off"),
        "a post",
        (1100, 120),
        ("clip_social_post",),
        "Post text needs ChatGPT. Connect it under Setup, then try again, or write your own: "
        "More, then Edit post text.",
    ),
    Job(
        "covers",
        "Cover titles",
        "Writes a clip's short cover title.",
        "Sends that clip's transcript.",
        (*_CHATGPT, *OTHER_MODELS),
        "balanced",
        ("ask", "off"),
        "a cover",
        (430, 30),
        ("clip_cover_brief",),
        "ChatGPT is not connected, so it can't write a cover title. Connect it under Setup.",
    ),
)
_BY_ID = {item.id: item for item in JOBS}
_trying = threading.local()


def job(job_id: str) -> Job:
    return _BY_ID[job_id]


def _saved(setting: str) -> dict[str, Any]:
    saved = load_settings().get(setting)
    return dict(saved) if isinstance(saved, dict) else {}


def level(job_id: str) -> str:
    """The user's choice for this job, or its default."""
    trying = getattr(_trying, "level", None)
    if trying and trying[0] == job_id:
        return trying[1]
    item = job(job_id)
    chosen = _saved("job_levels").get(job_id)
    return chosen if chosen in item.levels else item.default


def set_level(job_id: str, chosen: str) -> None:
    if chosen not in job(job_id).levels:
        raise ValueError(chosen)
    save_settings(job_levels={**_saved("job_levels"), job_id: chosen})


def backup(job_id: str) -> str:
    item = job(job_id)
    chosen = _saved("job_backups").get(job_id)
    return chosen if chosen in item.backups else (item.backups[0] if item.backups else "off")


def set_backup(job_id: str, chosen: str) -> None:
    if chosen not in job(job_id).backups:
        raise ValueError(chosen)
    save_settings(job_backups={**_saved("job_backups"), job_id: chosen})


def model(job_id: str) -> str:
    """The ChatGPT model for this job now, or "" when it runs elsewhere."""
    return MODELS.get(level(job_id), "")


def uses_chatgpt(job_id: str) -> bool:
    """Will ChatGPT be asked? Not without a key, or when it runs on this PC."""
    return bool(model(job_id) and keys.value("OPENAI_API_KEY"))


@contextmanager
def trying(job_id: str, chosen: str):
    """Use another level for this job, in this thread only."""
    _trying.level = (job_id, chosen)
    try:
        yield
    finally:
        _trying.level = None


def other_level(job_id: str) -> str:
    """The ChatGPT level to offer as a backup: the next cheaper suggested one,
    or the next better one when the cheapest failed. "" when there is none."""
    choices = [name for name in job(job_id).levels if name in SUGGESTED]
    now = level(job_id)
    if now in OTHER_MODELS and choices:
        return "balanced"
    if now not in choices or len(choices) < 2:
        return ""
    place = choices.index(now)
    return choices[place + 1] if place + 1 < len(choices) else choices[place - 1]


# ---------- money ----------
def price(model_name: str) -> tuple[float, float, float] | None:
    return PRICES.get(model_name)


def request_usd(model_name: str, sent: int, answered: int, cached: int = 0) -> float | None:
    """The list price of one request, or None for a model without a known price."""
    known = price(model_name)
    if not known:
        return None
    return ((sent - cached) * known[0] + cached * known[1] + answered * known[2]) / 1_000_000


def usual_usd(job_id: str, chosen: str = "") -> float:
    """What one use usually costs at a level (the current one by default)."""
    chosen = chosen or level(job_id)
    if chosen in MODELS:
        return request_usd(MODELS[chosen], *job(job_id).tokens) or 0.0
    return 0.0


def amount(usd: float) -> str:
    """'$0.08', or in cents when it is less than one: '0.34¢'"""
    if usd >= 0.01:
        return f"${usd:.2f}"
    cents = usd * 100
    return f"{cents:.2f}¢" if cents >= 0.01 else "under 0.01¢"


def money(usd: float) -> str:
    text = amount(usd)
    return text if text.startswith("under") else f"about {text}"


def level_label(job_id: str, chosen: str = "") -> str:
    """'GPT-6.2 Sol (balanced) · $0.08 a talk'"""
    chosen = chosen or level(job_id)
    if chosen == "pc":
        return "This PC · free"
    cost = amount(usual_usd(job_id, chosen))
    return f"{LABELS[chosen]}{_NOTES.get(chosen, '')} · {cost} {job(job_id).unit}"


def backup_label(job_id: str, chosen: str = "") -> str:
    chosen = chosen or backup(job_id)
    if chosen == "off":
        return "None: stop and tell me"
    if chosen == "pc":
        return "This PC · free, by itself"
    return f"Ask me, then {LABELS[other_level(job_id)]}"
