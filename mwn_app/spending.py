"""What the app's paid requests cost this month, from its own logs (2.9.54).

Amounts are estimates at list prices, from the token counts in
``runtime/openai_usage.log``. OpenAI's own page shows the real bill, including
use outside this app.
"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass

from . import jobs, openai_usage
from .settings import load_settings, save_settings

OTHER = "Other ChatGPT use"


def _lines(month: str):
    try:
        text = (openai_usage.APP_DIR / openai_usage.USAGE_LOG).read_text(
            encoding="utf-8", errors="replace"
        )
    except OSError:
        return
    for line in text.splitlines():
        try:
            entry = json.loads(line)
        except ValueError:
            continue
        if isinstance(entry, dict) and str(entry.get("time", "")).startswith(month):
            yield entry


def _number(entry: dict, name: str) -> int:
    value = entry.get(name)
    return max(0, int(value)) if isinstance(value, (int, float)) else 0


@dataclass(frozen=True)
class Row:
    title: str
    requests: int
    usd: float


@dataclass(frozen=True)
class Month:
    rows: tuple[Row, ...]  # the most expensive first
    usd: float
    unpriced: int  # requests to a model whose price the app doesn't know


def month(which: str = "") -> Month:
    """The month's use per job; ``which`` is "2026-12", this month by default."""
    which = which or time.strftime("%Y-%m")
    titles = {label: item.title for item in jobs.JOBS for label in item.labels}
    totals: dict[str, list[float]] = {}
    unpriced = 0

    def add(title, usd):
        total = totals.setdefault(title, [0, 0.0])
        total[0] += 1
        total[1] += usd

    for entry in _lines(which):
        sent, answered = _number(entry, "input_tokens"), _number(entry, "output_tokens")
        if not sent and not answered:
            continue
        cached = min(sent, _number(entry, "cached_input_tokens"))
        usd = jobs.request_usd(str(entry.get("model")), sent, answered, cached)
        if usd is None:
            unpriced += 1
        else:
            add(titles.get(str(entry.get("label")), OTHER), usd)
    rows = sorted(
        (Row(title, int(count), usd) for title, (count, usd) in totals.items()),
        key=lambda row: -row.usd,
    )
    return Month(tuple(rows), sum(row.usd for row in rows), unpriced)


def limit() -> float:
    """The monthly amount to warn at, or 0 for none."""
    saved = load_settings().get("spend_limit_usd")
    return float(saved) if isinstance(saved, (int, float)) and 0 < saved < 100_000 else 0.0


def set_limit(text: str) -> float:
    """Save the limit as typed ("5", "$7.50", "" for none)."""
    cleaned = text.strip().lstrip("$").replace(",", ".").strip()
    try:
        value = float(cleaned) if cleaned else 0.0
    except ValueError:
        value = -1.0
    if not 0 <= value < 100_000:
        raise ValueError("Type an amount in dollars, such as 5, or leave it empty.")
    save_settings(spend_limit_usd=round(value, 2))
    return limit()


def over_limit() -> tuple[float, float] | None:
    """(spent, limit) once this month's estimate has reached the limit."""
    most = limit()
    if not most:
        return None
    spent = month().usd
    return (spent, most) if spent >= most else None
