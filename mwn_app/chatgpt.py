"""Every ChatGPT request of the app goes through ``request`` (2.9.54).

Until then each feature had its own copy. Rules:
one request per call, never sent again after a failure (it may already be
charged), the answer follows a JSON schema, nothing is stored by OpenAI
(``store: false``), and the token use is logged before anything else.
"""

from __future__ import annotations

import json
import re
import urllib.error
import urllib.request

from . import jobs, keys, openai_usage

URL = "https://api.openai.com/v1/responses"


class ChatGPTError(RuntimeError):
    """A failed request, with a message fit to show. ``kind`` tells whether
    another model could help: "setup", "credit" and "offline" would fail again."""

    def __init__(self, message: str, kind: str = "answer"):
        super().__init__(message)
        self.kind = kind

    @property
    def another_model_may_help(self) -> bool:
        return self.kind not in ("setup", "credit", "offline")


def _refused(exc: urllib.error.HTTPError) -> ChatGPTError:
    error = {}
    try:
        body = json.loads(exc.read().decode("utf-8", errors="replace"))
        if isinstance(body, dict) and isinstance(body.get("error"), dict):
            error = body["error"]
    except (OSError, ValueError):
        pass
    if exc.code == 401:  # OpenAI's own text repeats part of the key
        return ChatGPTError("OpenAI does not accept the key. Change it under Setup.", "setup")
    if error.get("code") == "insufficient_quota" or error.get("type") == "insufficient_quota":
        return ChatGPTError(
            "The OpenAI account has no credit left. Add credit on OpenAI's website, then try "
            "again.",
            "credit",
        )
    if exc.code == 429:
        return ChatGPTError("ChatGPT is busy right now (HTTP 429). Try again in a minute.", "busy")
    if exc.code >= 500:
        return ChatGPTError(
            f"ChatGPT has a problem on its side (HTTP {exc.code}). Try again later.", "busy"
        )
    detail = " ".join(str(error.get("message") or "request rejected").split())[:220]
    return ChatGPTError(f"ChatGPT refused the request (HTTP {exc.code}): {detail}", "refused")


def _answer_text(payload: dict) -> str:
    text = payload.get("output_text")
    if isinstance(text, str) and text.strip():
        return text.strip()
    parts, refusals = [], []
    for item in payload.get("output") or []:
        if not isinstance(item, dict) or item.get("type") != "message":
            continue
        for part in item.get("content") or []:
            if not isinstance(part, dict):
                continue
            if part.get("type") == "output_text" and isinstance(part.get("text"), str):
                parts.append(part["text"])
            elif part.get("type") == "refusal":
                refusals.append(str(part.get("refusal", "")))
    if refusals:
        raise ChatGPTError("ChatGPT declined to answer: " + refusals[0][:200])
    return "\n".join(parts).strip()


def _parsed(text: str) -> dict:
    if not text:
        raise ChatGPTError("ChatGPT finished without an answer.")
    try:
        result = json.loads(text)
    except ValueError:
        # tolerate one JSON object with a few words around it
        match = re.search(r"\{[\s\S]*\}", text)
        try:
            result = json.loads(match.group(0)) if match else None
        except ValueError:
            result = None
    if not isinstance(result, dict):
        raise ChatGPTError("ChatGPT's answer could not be read.")
    return result


def request(
    job_id: str,
    messages,
    schema: dict,
    label: str,
    max_output_tokens: int,
    effort: str = "low",
    timeout: float = 180,
    model: str = "",
) -> dict:
    """The answer to one request, as the dict that ``schema`` describes.

    ``messages`` is a text or a list of messages; ``label`` names the request
    in the usage log. The model is the user's choice for the job on the Setup
    tab, unless ``model`` is given.
    """
    api_key = keys.value("OPENAI_API_KEY")
    if not api_key:
        raise ChatGPTError(jobs.job(job_id).needs, "setup")
    model = model or jobs.model(job_id)
    if not model:
        raise ChatGPTError(f"{jobs.job(job_id).title} is set to run on this PC.", "setup")
    body = {
        "model": model,
        "input": messages,
        "reasoning": {"effort": effort},
        "max_output_tokens": max_output_tokens,
        "store": False,
        "text": {
            "format": {"type": "json_schema", "name": label, "strict": True, "schema": schema}
        },
    }
    sent = urllib.request.Request(
        URL,
        data=json.dumps(body).encode("utf-8"),
        headers={"Authorization": "Bearer " + api_key, "Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(sent, timeout=timeout) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        raise _refused(exc) from exc
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        if isinstance(exc, TimeoutError) or isinstance(getattr(exc, "reason", None), TimeoutError):
            raise ChatGPTError(
                "ChatGPT did not answer in time. It was not asked again, because the request "
                "may already have been charged.",
                "timeout",
            ) from exc
        raise ChatGPTError(
            "Could not reach ChatGPT. Check the internet connection.", "offline"
        ) from exc
    except ValueError as exc:
        raise ChatGPTError("ChatGPT's answer could not be read.") from exc
    if not isinstance(payload, dict):
        raise ChatGPTError("ChatGPT's answer could not be read.")
    # Logged before any other check: an unfinished answer still costs tokens.
    openai_usage.record(label, model, payload)
    if payload.get("error"):
        error = payload["error"]
        message = error.get("message", "API error") if isinstance(error, dict) else str(error)
        raise ChatGPTError("ChatGPT reported a problem: " + str(message)[:220])
    if payload.get("status") not in (None, "completed"):
        reason = (payload.get("incomplete_details") or {}).get("reason") or payload.get("status")
        raise ChatGPTError(f"ChatGPT did not finish its answer ({reason}).")
    return _parsed(_answer_text(payload))
