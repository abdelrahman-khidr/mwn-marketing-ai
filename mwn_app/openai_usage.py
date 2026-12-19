"""Record the tokens every OpenAI request uses.

On 2026-11-25 a batch of analysis runs used up the user's OpenAI API limit,
and the token count was lost because nothing wrote it down. Every response
from the Responses API is now logged, one JSON line per request, to
``runtime/openai_usage.log``: time, label, model, input tokens (and how many
came from OpenAI's prompt cache), output tokens (and how many were
reasoning), and the total. No transcript text is written.

The running total for this process is kept too. Each clip job runs in its own
worker process, so ``total_tokens()`` is that job's spend.
"""

from __future__ import annotations

import json
import threading
import time
from typing import Any

from .config import APP_DIR

USAGE_LOG = "openai_usage.log"
_LOCK = threading.Lock()
_TOTAL = {"tokens": 0}


def usage_numbers(payload: Any) -> dict[str, int]:
    usage = payload.get("usage") if isinstance(payload, dict) else None
    usage = usage if isinstance(usage, dict) else {}
    input_details = usage.get("input_tokens_details") or {}
    output_details = usage.get("output_tokens_details") or {}

    def number(value: Any) -> int:
        return int(value) if isinstance(value, (int, float)) else 0

    return {
        "input_tokens": number(usage.get("input_tokens")),
        "cached_input_tokens": number(input_details.get("cached_tokens")),
        "output_tokens": number(usage.get("output_tokens")),
        "reasoning_tokens": number(output_details.get("reasoning_tokens")),
        "total_tokens": number(usage.get("total_tokens")),
    }


def record(label: str, model: str, payload: Any) -> dict[str, int]:
    """Log one response's token use and add it to the running total."""
    numbers = usage_numbers(payload)
    with _LOCK:
        _TOTAL["tokens"] += numbers["total_tokens"]
        try:
            APP_DIR.mkdir(parents=True, exist_ok=True)
            with (APP_DIR / USAGE_LOG).open("a", encoding="utf-8") as log:
                log.write(
                    json.dumps(
                        {
                            "time": time.strftime("%Y-%m-%d %H:%M:%S"),
                            "label": str(label)[:80],
                            "model": model,
                            **numbers,
                        }
                    )
                    + "\n"
                )
        except OSError:
            pass
    return numbers


def total_tokens() -> int:
    with _LOCK:
        return _TOTAL["tokens"]
