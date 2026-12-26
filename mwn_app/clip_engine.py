"""Offline SRT-based Instagram clip selection, captioning, and rendering."""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time
import unicodedata
import urllib.error
import urllib.request
from functools import lru_cache
from pathlib import Path
from typing import Any

from . import audio_mix, caption_styles, chatgpt, effects, jobs, pacing, story_clips
from .clip_context import (
    annotate_caption_entries,
    annotate_pronoun,
    clean_label,
    context_before,
    echo_lines,
    opening_pronoun,
    referent_is_grounded,
    resolve_referent,
)
from .config import APP_DIR, CLIP_SECONDS, LONG_CLIP_SECONDS
from .config import OLLAMA_BASE as _DEFAULT_OLLAMA_BASE
from .semantic_boundaries import (
    BOUNDARY_ENGINE_VERSION,
    build_thought_units,
    clean_ranges_within,
    extend_to_minimum,
    units_as_entries,
    validate_candidate,
)
from .settings import (
    auto_nasheed_enabled,
    random_caption_styles_enabled,
    zoom_effect_enabled,
)
from .utilities import _caption_words, caption_cues_for_range, limit_cue_words

SRT_TIME = re.compile(
    r"(?P<sh>\d{2}):(?P<sm>\d{2}):(?P<ss>\d{2})[,.](?P<sms>\d{3})\s*-->\s*"
    r"(?P<eh>\d{2}):(?P<em>\d{2}):(?P<es>\d{2})[,.](?P<ems>\d{3})"
)

OLLAMA_BASE = os.environ.get("MWN_OLLAMA_BASE", _DEFAULT_OLLAMA_BASE).rstrip("/")
OLLAMA_CONTEXT = 4096
OLLAMA_KEEP_ALIVE = "2m"
OLLAMA_CPU_THREADS = max(2, min(6, (os.cpu_count() or 4) - 2))
_OLLAMA_LOCK = threading.Lock()
_OLLAMA_LAST_MODEL: str | None = None
_OLLAMA_SHOW_CACHE: dict[tuple[str, str], Any] = {}


def _seconds(match, prefix):
    return (
        int(match.group(prefix + "h")) * 3600
        + int(match.group(prefix + "m")) * 60
        + int(match.group(prefix + "s"))
        + int(match.group(prefix + "ms")) / 1000
    )


def read_srt(path: Path, progress_cb=None):
    content = Path(path).read_text(encoding="utf-8-sig", errors="replace")
    entries = []
    blocks = re.split(r"\n\s*\n", content.strip())
    total = max(1, len(blocks))
    update_every = max(1, total // 50)
    if progress_cb:
        progress_cb("analysis", 0, "Reading the captions")
    for block_index, block in enumerate(blocks, 1):
        lines = block.splitlines()
        time_line = next((line for line in lines if SRT_TIME.search(line)), None)
        if not time_line:
            if block.strip():
                raise RuntimeError(
                    f"Subtitle block {block_index} has no valid timestamp; no transcript text was skipped."
                )
            continue
        match = SRT_TIME.search(time_line)
        text_index = lines.index(time_line) + 1
        text = " ".join(line.strip() for line in lines[text_index:] if line.strip())
        start, end = _seconds(match, "s"), _seconds(match, "e")
        if end <= start:
            # Whisper can emit a word with identical start/end times. Keep the
            # text and give the cue a short display time instead of aborting.
            end = start + 0.2
        if not text:
            raise RuntimeError(f"Subtitle block {block_index} has no transcript text.")
        entries.append({"start": start, "end": end, "text": text})
        if progress_cb and (block_index % update_every == 0 or block_index == total):
            progress_cb(
                "analysis",
                20 * block_index / total,
                f"Reading the captions ({block_index} of {total})",
            )
    return entries


def _clean_name(text):
    text = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "", text).strip(" .")
    return text[:75].strip(" .") or "instagram-clips"


def _engagement_score(text):
    low = text.lower()
    score = 0.0
    if "?" in text or "؟" in text:
        score += 3.0
    if "!" in text or "！" in text:
        score += 1.2
    prompts = (
        "why",
        "how",
        "what if",
        "the truth",
        "remember",
        "important",
        "the lesson",
        "because",
        "but",
        "imagine",
        "never",
        "always",
        "كيف",
        "لماذا",
        "ما معنى",
        "الحقيقة",
        "تذكر",
        "المهم",
        "العبرة",
        "لكن",
        "لأن",
        "تخيل",
        "دائما",
        "أبدا",
        "هل",
    )
    score += min(4.0, sum(1.0 for cue in prompts if cue in low))
    words = re.findall(r"[\w\u0600-\u06ff]{3,}", low)
    score += min(2.5, len(set(words)) / 18)
    if re.search(r"(?:^|\s)(?:and|but|so|because|ثم|لكن|و|ف)(?:\s|$)", low):
        score -= 0.8
    if not re.search(r"[.!?؟؛:]\s*$", text):
        score -= 0.35
    return score


def _memory_snapshot():
    """Best-effort available system RAM and NVIDIA VRAM in MiB."""
    ram_free = total_vram = free_vram = 0
    try:
        import ctypes

        class MemoryStatus(ctypes.Structure):
            _fields_ = [
                ("length", ctypes.c_ulong),
                ("load", ctypes.c_ulong),
                ("total", ctypes.c_ulonglong),
                ("available", ctypes.c_ulonglong),
                ("page_total", ctypes.c_ulonglong),
                ("page_available", ctypes.c_ulonglong),
                ("virtual_total", ctypes.c_ulonglong),
                ("virtual_available", ctypes.c_ulonglong),
                ("extended_available", ctypes.c_ulonglong),
            ]

        status = MemoryStatus()
        status.length = ctypes.sizeof(status)
        if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
            ram_free = int(status.available / (1024 * 1024))
    except Exception:
        pass
    try:
        result = subprocess.run(
            ["nvidia-smi", "--query-gpu=memory.total,memory.free", "--format=csv,noheader,nounits"],
            capture_output=True,
            text=True,
            timeout=8,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        values = result.stdout.strip().splitlines()[0].split(",")
        total_vram, free_vram = int(values[0].strip()), int(values[1].strip())
    except Exception:
        pass
    return ram_free, total_vram, free_vram


def _is_supported_local_model(name):
    """The local clip analysis uses installed Qwen3 models only."""
    return str(name).casefold().startswith("qwen3")


def _fetch_ollama_tags():
    request = urllib.request.Request(OLLAMA_BASE + "/api/tags")
    with urllib.request.urlopen(request, timeout=8) as response:
        return json.loads(response.read().decode("utf-8")).get("models", [])


def _ollama_model_candidates():
    """Discover installed Qwen3 models; never pull models automatically."""
    try:
        records = _fetch_ollama_tags()
    except Exception:
        # The project's Ollama server is started once when the window opens. It can
        # stop later (for example, when the Ollama desktop app's updater force-closes
        # every ollama.exe), so start it again and retry once before giving up.
        try:
            from .transcription import ensure_local_ollama

            ensure_local_ollama()
            records = _fetch_ollama_tags()
        except Exception as exc:
            raise RuntimeError(
                f"Ollama is not responding on this PC. Start Ollama and retry. Details: {exc}"
            ) from exc

    ram, total_vram, free_vram = _memory_snapshot()
    models = []
    for record in records:
        name = str(record.get("name") or record.get("model") or "")
        if not _is_supported_local_model(name):
            continue
        details = record.get("details", {})
        size_text = str(details.get("parameter_size", ""))
        try:
            key = (OLLAMA_BASE, name)
            if key not in _OLLAMA_SHOW_CACHE:
                show_request = urllib.request.Request(
                    OLLAMA_BASE + "/api/show",
                    data=json.dumps({"model": name}).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                )
                with urllib.request.urlopen(show_request, timeout=12) as response:
                    _OLLAMA_SHOW_CACHE[key] = json.loads(response.read().decode("utf-8"))
            show_details = _OLLAMA_SHOW_CACHE[key].get("details", {})
            size_text = str(show_details.get("parameter_size") or size_text)
            details = {**details, **show_details}
        except Exception:
            pass
        match = re.search(r"([0-9]+(?:\.[0-9]+)?)\s*b", size_text.lower())
        if not match:
            match = re.search(r"(?:^|:)(\d+(?:\.\d+)?)b(?:[-_:]|$)", name.lower())
        size = float(match.group(1)) if match else 0.0
        if not size or size > 8:
            continue
        quantization = str(details.get("quantization_level", ""))
        quant_rank = 0 if not quantization or "q4" in quantization.lower() else 1
        # 7-8B class. qwen3.5:4b reports 4.2B parameters, so the cut-off sits
        # above the 4B class rather than at exactly 4.
        if size > 5:
            fit = 0 if free_vram >= 9000 and ram >= 3000 and quant_rank == 0 else 5
        elif size > 1.8:
            threshold = 7000 if quant_rank else 5000
            fit = (
                (0 if free_vram >= threshold else 3 if free_vram >= 3200 else 5)
                if total_vram
                else (0 if ram >= threshold else 3 if ram >= 3500 else 5)
            )
        else:
            fit = (1 if size > 1.0 else 4) if not ram or ram >= 1500 else 4
        version_match = re.match(r"qwen(\d+(?:\.\d+)?)", name.casefold())
        models.append(
            {
                "name": name,
                "size": size,
                "quantization": quantization,
                "quant_rank": quant_rank,
                "fit": fit,
                "version": float(version_match.group(1)) if version_match else 0.0,
            }
        )
    if not models:
        raise RuntimeError(
            "No compatible Qwen3 model is installed in Ollama. "
            "Close the app, run Install.bat again to install qwen3.5:4b, then retry."
        )
    # When models fit equally, the newer Qwen generation is used first
    # (qwen3.5:4b before qwen3:4b: better picks in the 2026-11-14 comparison,
    # somewhat slower). The others stay as automatic fallbacks.
    ranked = sorted(
        models, key=lambda item: (item["fit"], item["quant_rank"], -item["version"], item["size"])
    )
    usable = [item for item in ranked if item["fit"] < 5]
    return usable or [min(models, key=lambda item: item["size"])]


def _ollama_unload(model):
    if not model:
        return
    try:
        request = urllib.request.Request(
            OLLAMA_BASE + "/api/generate",
            data=json.dumps({"model": model, "keep_alive": 0}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
        )
        urllib.request.urlopen(request, timeout=15).read()
    except Exception:
        pass


def release_local_model():
    """Release loaded Ollama models before Whisper needs shared GPU memory."""
    global _OLLAMA_LAST_MODEL
    with _OLLAMA_LOCK:
        loaded_models = {_OLLAMA_LAST_MODEL} if _OLLAMA_LAST_MODEL else set()
        # Worker jobs run in separate processes, so their module-level model
        # name may be empty even when the shared Ollama server kept Qwen alive.
        try:
            with urllib.request.urlopen(OLLAMA_BASE + "/api/ps", timeout=1) as response:
                state = json.loads(response.read().decode("utf-8"))
            for item in state.get("models", []):
                if isinstance(item, dict):
                    model = item.get("name") or item.get("model")
                    if model and _is_supported_local_model(model):
                        loaded_models.add(str(model))
        except Exception:
            pass
        for model in loaded_models:
            _ollama_unload(model)
        _OLLAMA_LAST_MODEL = None


def _ollama_chat_request(payload, progress_cb, progress_percent, progress_end=None):
    stop_monitor = threading.Event()
    current_progress = [float(progress_percent)]

    def monitor_resources():
        while not stop_monitor.wait(6):
            ram, total_vram, free_vram = _memory_snapshot()
            gpu = (
                f"graphics card {free_vram / 1024:.1f} GB free"
                if total_vram
                else "no graphics card"
            )
            if progress_cb:
                progress_cb(
                    "analysis",
                    current_progress[0],
                    f"The AI on this PC is working · {ram / 1024:.1f} GB memory free · {gpu}",
                )

    monitor = threading.Thread(target=monitor_resources, daemon=True)
    monitor.start()
    try:
        request = urllib.request.Request(
            OLLAMA_BASE + "/api/chat",
            data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            headers={"Content-Type": "application/json"},
        )
        with urllib.request.urlopen(request, timeout=300) as response:
            if not payload.get("stream"):
                return json.loads(response.read().decode("utf-8"))

            pieces = []
            generated_chars = 0
            last_reported_percent = float(progress_percent)
            last_reported_at = time.monotonic()
            for line in response:
                if not line.strip():
                    continue
                event = json.loads(line.decode("utf-8"))
                if event.get("error"):
                    raise RuntimeError(str(event["error"]))
                delta = event.get("message", {}).get("content", "")
                if delta:
                    pieces.append(delta)
                    generated_chars += len(delta)
                    if progress_cb and progress_end is not None and progress_end > progress_percent:
                        # Ollama reports exact token counts only in its final event.
                        estimated_tokens = max(1, round(generated_chars / 3.2))
                        token_limit = max(
                            1, int(payload.get("options", {}).get("num_predict", 1024))
                        )
                        fraction = min(0.9, estimated_tokens / token_limit)
                        current_progress[0] = (
                            progress_percent + (progress_end - progress_percent) * fraction
                        )
                        now = time.monotonic()
                        if (
                            current_progress[0] - last_reported_percent >= 0.5
                            or now - last_reported_at >= 1.0
                        ):
                            progress_cb(
                                "analysis",
                                current_progress[0],
                                "The AI on this PC is answering",
                            )
                            last_reported_percent = current_progress[0]
                            last_reported_at = now
                if event.get("done"):
                    message = event.get("message", {})
                    event["message"] = {**message, "content": "".join(pieces)}
                    return event
            raise ValueError("Ollama ended its streamed response before completion.")
    finally:
        stop_monitor.set()
        monitor.join(timeout=1)


def _parse_json_object(content):
    """Parse model JSON, allowing harmless prose or a Markdown fence around it."""
    text = str(content or "").strip()
    try:
        parsed = json.loads(text)
        if isinstance(parsed, dict):
            return parsed
    except json.JSONDecodeError as initial_error:
        start = text.find("{")
        if start < 0:
            raise initial_error
        depth, in_string, escaped = 0, False, False
        for index in range(start, len(text)):
            char = text[index]
            if in_string:
                if escaped:
                    escaped = False
                elif char == "\\":
                    escaped = True
                elif char == '"':
                    in_string = False
                continue
            if char == '"':
                in_string = True
            elif char == "{":
                depth += 1
            elif char == "}":
                depth -= 1
                if depth == 0:
                    parsed = json.loads(text[start : index + 1])
                    if isinstance(parsed, dict):
                        return parsed
                    break
        raise initial_error
    raise ValueError("Ollama returned an invalid structured response.")


OLLAMA_USAGE_LOG = "analysis_tokens.log"


def _log_ollama_usage(label, payload, result):
    """Append one JSON line per local-model request to runtime/analysis_tokens.log.

    ``prompt_tokens`` is Ollama's ``prompt_eval_count``: the prompt tokens it
    evaluated for this request. When consecutive requests share a prefix (the
    same system prompt), Ollama may reuse it and count only the new part, so
    the first request of a run gives the most complete figure.
    ``headroom_tokens`` is what is left of ``num_ctx`` after the prompt and the
    full output allowance; below zero, the answer may not have room.
    ``likely_truncated`` flags a prompt Ollama cut because it was longer than
    ``num_ctx``. No transcript text is written.
    """
    try:
        options = payload.get("options", {})
        num_ctx = int(options.get("num_ctx") or 0)
        num_predict = int(options.get("num_predict") or 0)
        prompt_tokens = result.get("prompt_eval_count")
        output_tokens = result.get("eval_count")
        record = {
            "time": time.strftime("%Y-%m-%d %H:%M:%S"),
            "label": label or "local model",
            "model": payload.get("model"),
            "num_ctx": num_ctx,
            "num_predict": num_predict,
            "prompt_chars": sum(
                len(str(m.get("content", ""))) for m in payload.get("messages", [])
            ),
            "prompt_tokens": prompt_tokens,
            "output_tokens": output_tokens,
            "seconds": round(int(result.get("total_duration") or 0) / 1e9, 1),
        }
        if isinstance(prompt_tokens, int) and prompt_tokens and num_ctx:
            record["headroom_tokens"] = num_ctx - prompt_tokens - num_predict
            record["near_limit"] = record["headroom_tokens"] < 0
            # When a prompt is longer than num_ctx, Ollama keeps only about half
            # of the context ("truncating input prompt ... new=2050" in its log)
            # and reports that smaller count. A count right at half the context
            # with far more characters per token than real text has is that cut.
            record["likely_truncated"] = (
                abs(prompt_tokens - num_ctx // 2) <= 8
                and record["prompt_chars"] / prompt_tokens > 4.5
            )
        APP_DIR.mkdir(parents=True, exist_ok=True)
        with (APP_DIR / OLLAMA_USAGE_LOG).open("a", encoding="utf-8") as log:
            log.write(json.dumps(record, ensure_ascii=False) + "\n")
    except Exception:
        pass


def _ollama_chat_json(
    messages,
    schema,
    candidates=None,
    progress_cb=None,
    progress_percent=20,
    progress_end=None,
    num_predict=1024,
    stream=False,
    label=None,
):
    """Call Ollama serially with schema output, then lower context/model on memory errors."""
    global _OLLAMA_LAST_MODEL
    candidates = candidates or _ollama_model_candidates()
    last_error = None
    with _OLLAMA_LOCK:
        for model_index, model_info in enumerate(candidates):
            model = model_info["name"]
            ram, total_vram, free_vram = _memory_snapshot()
            if progress_cb:
                gpu = (
                    f"graphics card {free_vram / 1024:.1f} GB free"
                    if total_vram
                    else "no graphics card"
                )
                # A fallback is announced, never silent.
                fallback = (
                    f"Falling back to {model} after {candidates[model_index - 1]['name']} "
                    f"failed ({str(last_error)[:80]}) · "
                    if model_index
                    else ""
                )
                progress_cb(
                    "analysis",
                    progress_percent,
                    f"{fallback}Asking the AI on this PC · {ram / 1024:.1f} GB memory free · {gpu}",
                )
            if _OLLAMA_LAST_MODEL and _OLLAMA_LAST_MODEL != model:
                _ollama_unload(_OLLAMA_LAST_MODEL)
                _OLLAMA_LAST_MODEL = None
            for context_size in (OLLAMA_CONTEXT, 2048, 1024):
                payload = {
                    "model": model,
                    "messages": messages,
                    "format": schema,
                    "stream": stream,
                    "keep_alive": OLLAMA_KEEP_ALIVE,
                    "think": False,
                    "options": {
                        "temperature": 0,
                        "num_ctx": context_size,
                        "num_thread": OLLAMA_CPU_THREADS,
                        "num_predict": num_predict,
                    },
                }
                try:
                    result = _ollama_chat_request(
                        payload, progress_cb, progress_percent, progress_end
                    )
                    _log_ollama_usage(label, payload, result)
                    parsed = _parse_json_object(result.get("message", {}).get("content", ""))
                    _OLLAMA_LAST_MODEL = model
                    return parsed, model
                except Exception as exc:
                    last_error = exc
                    detail = str(exc).lower()
                    if any(
                        word in detail for word in ("out of memory", "cuda", "cublas", "memory")
                    ):
                        _ollama_unload(model)
                        _OLLAMA_LAST_MODEL = None
                        continue
                    if stream and isinstance(exc, json.JSONDecodeError):
                        # A truncated structured response is an output-limit
                        # problem, not a context-size problem. Retry once with
                        # more room instead of repeating it at smaller contexts.
                        retry_limit = min(
                            max(num_predict + 256, 1024),
                            max(1024, context_size - 512),
                        )
                        retry_options = dict(payload["options"])
                        retry_options["num_predict"] = retry_limit
                        retry_payload = dict(payload, options=retry_options)
                        retry_percent = (
                            progress_percent + (progress_end - progress_percent) * 0.9
                            if progress_end is not None and progress_end > progress_percent
                            else progress_percent
                        )
                        try:
                            retry_result = _ollama_chat_request(
                                retry_payload, progress_cb, retry_percent, progress_end
                            )
                            _log_ollama_usage(
                                f"{label or 'local model'} (retry)", retry_payload, retry_result
                            )
                            parsed = _parse_json_object(
                                retry_result.get("message", {}).get("content", "")
                            )
                        except Exception as retry_error:
                            last_error = retry_error
                            if any(
                                word in str(retry_error).lower()
                                for word in ("out of memory", "cuda", "cublas", "memory")
                            ):
                                _ollama_unload(model)
                                _OLLAMA_LAST_MODEL = None
                                continue
                            break
                        _OLLAMA_LAST_MODEL = model
                        return parsed, model
                    if isinstance(exc, urllib.error.HTTPError) and exc.code in (400, 404, 422):
                        try:
                            fallback = dict(payload, format="json")
                            fallback.pop("think", None)
                            result = _ollama_chat_request(
                                fallback, progress_cb, progress_percent, progress_end
                            )
                            _log_ollama_usage(
                                f"{label or 'local model'} (json fallback)", fallback, result
                            )
                            parsed = _parse_json_object(
                                result.get("message", {}).get("content", "")
                            )
                            _OLLAMA_LAST_MODEL = model
                            return parsed, model
                        except Exception as fallback_error:
                            last_error = fallback_error
                            if stream and isinstance(fallback_error, json.JSONDecodeError):
                                break
            if model_index < len(candidates) - 1:
                _ollama_unload(model)
                _OLLAMA_LAST_MODEL = None
    if isinstance(last_error, json.JSONDecodeError):
        raise RuntimeError(
            "The AI on this PC gave an incomplete answer, also after a second try. "
            "No clips were made; the transcript is safe. Try again. "
            f"Details: {last_error}"
        ) from last_error
    raise RuntimeError(
        "The AI on this PC could not finish. "
        "Close other programs to free memory, then try again. The transcript is safe. "
        f"Details: {last_error}"
    ) from last_error


def _analysis_units_text(chunk, max_seconds):
    """Pass-one input: one plain line per thought unit, ``ID | seconds | text``.

    The model answers with unit IDs and only needs each unit's length, so the
    absolute timestamps and repeated JSON keys are left out. On saved projects
    this makes a window 20-55% shorter than the earlier JSON list, which keeps
    dense (especially Arabic) windows well inside ``OLLAMA_CONTEXT``.
    """
    lines = [
        f"Maximum highlight length: {max_seconds} seconds.",
        "Thought units, one per line: ID | length in seconds | text",
    ]
    for index, item in chunk:
        text = " ".join(str(item["text"]).split())
        lines.append(f"{index} | {item['end'] - item['start']:.1f}s | {text}")
    return "\n".join(lines)


def _transcript_chunks(entries, max_chars=8500, max_seconds=300):
    """Split on cue boundaries while preserving each original timestamp."""
    chunks, current = [], []
    start_time = entries[0]["start"] if entries else 0
    char_count = 0
    for index, cue in enumerate(entries):
        cue_cost = len(cue["text"]) + 70
        if current and (char_count + cue_cost > max_chars or cue["end"] - start_time > max_seconds):
            chunks.append(current)
            current, char_count, start_time = [], 0, cue["start"]
        current.append((index, cue))
        char_count += cue_cost
    if current:
        chunks.append(current)
    return chunks


# Reels closer together than this usually split one scene: the first ends on a
# set-up line and the second starts without its context.
MIN_REEL_GAP_SECONDS = 10.0
# Clips kept from one analysis run: every one that passes the checks, up to
# the number ChatGPT may propose (2.9.5; it was 5 until then).
MAX_CLIPS_PER_RUN = story_clips.MAX_STORY_CLIPS
# A new clip that is this much (of its playing time) inside clips the project
# already has repeats them, so it is not rendered (2.9.5).
REPEAT_OVERLAP_SHARE = 0.5
# Speech with no transcript plays without captions (usually Arabic Whisper
# dropped). Clips with a long gap, or a lot of it, are demoted.
UNTRANSCRIBED_GAP_SECONDS = 4.0
UNTRANSCRIBED_TOTAL_SECONDS = 6.0
UNTRANSCRIBED_PENALTY = 15
# The ranking model sometimes scores a clip above the cut-off while its own
# reason says why it does not work ("Unclear hadith theme", 72; "Good source
# intro", 78). Such reasons cap the score below the cut-off.
NEGATIVE_REASON_CAP = 55
# "lacks" alone is too broad: qwen3.5:4b writes a reason for every clip, as the
# ranking prompt asks ("Minor weakness: lacks explicit hook" for a score of 82).
# Only a lack of context, payoff or ending caps the score.
_NEGATIVE_REASON = re.compile(
    # Up to 3 words may sit between "lacks" and the noun ("lacks the specific
    # narrative payoff", scored 62 by qwen3.5:4b), but not across "but"/"and"
    # ("lacks hook but payoff is clear" is not capped).
    r"\b(unclear|incomplete|lack(?:s|ing)?(?: (?!but\b|and\b)[\w'-]+){0,3}? "
    r"(?:context|payoff|conclusion|ending|resolution|point)|cuts? off|cut short|"
    r"mid[- ](?:sentence|story|thought)|"
    r"no context|missing context|needs? (?:more )?context|out of context|not standalone|"
    r"not self[- ]contained|confusing|vague|intro|introduction|housekeeping|"
    r"sources?|chain|isnad|sanad|narrators?|citations?|grading|aside|tangent|abrupt|unfinished|"
    r"before (?:the )?payoff|no payoff|repetitive|duplicate)\b",
    re.IGNORECASE,
)


# A clip from a mostly English talk needs some English: one pick was a 31 s
# Arabic-only hadith recitation (0% English letters) that English viewers can't
# follow. Good mixed picks (Arabic quote plus translation) measured 63-100%.
MIN_CLIP_ENGLISH_SHARE = 0.30
ENGLISH_TALK_SHARE = 0.50


def _english_share(text):
    """Share of Latin letters among Latin and Arabic letters (0 when neither)."""
    latin = len(re.findall(r"[A-Za-z]", str(text)))
    arabic = len(re.findall(r"[؀-ۿ]", str(text)))
    return latin / (latin + arabic) if latin + arabic else 0.0


def _untranscribed_gaps(entries, first, last):
    gaps = [
        max(0.0, float(entries[i + 1]["start"]) - float(entries[i]["end"]))
        for i in range(first, last)
    ]
    return {
        "longest": round(max(gaps, default=0.0), 2),
        "total": round(sum(gap for gap in gaps if gap >= 1.5), 2),
    }


def adjusted_highlight_score(score, reason, untranscribed, context_status=None, reason_cap=True):
    """Apply deterministic checks to the ranking model's score.

    A reason naming a serious weakness caps the score below the cut-off,
    unless the model itself calls the weakness minor. So does an opening
    "he/she/they" whose person could not be named (see ``clip_context``).

    The reason cap exists for the local model, whose scores contradict its own
    reasons. ChatGPT scores consistently with its reasons but always names a
    weakness ("Unclear servant setup; strong payoff", 81), so for ChatGPT
    (``reason_cap=False``) the cap discarded good clips and is skipped.
    """
    reason = str(reason or "")
    if (
        reason_cap
        and _NEGATIVE_REASON.search(reason)
        and not re.search(r"\bminor\b", reason, re.IGNORECASE)
    ):
        score = min(score, NEGATIVE_REASON_CAP)
    if context_status == "unresolved":
        score = min(score, NEGATIVE_REASON_CAP)
    if (untranscribed or {}).get("longest", 0) > UNTRANSCRIBED_GAP_SECONDS or (
        untranscribed or {}
    ).get("total", 0) > UNTRANSCRIBED_TOTAL_SECONDS:
        score -= UNTRANSCRIBED_PENALTY
    return max(0, min(100, int(score)))


def select_separated(ranked, limit=5, min_gap=MIN_REEL_GAP_SECONDS):
    """Pick the best clips that neither overlap nor sit within ``min_gap`` seconds."""
    selected = []
    for candidate in ranked:
        if all(
            candidate["start"] >= chosen["end"] + min_gap
            or candidate["end"] <= chosen["start"] - min_gap
            for chosen in selected
        ):
            selected.append(candidate)
        if len(selected) >= limit:
            break
    return selected


def _openai_analysis_enabled():
    """ChatGPT chooses the clips: a key is set and the user did not pick "This PC"."""
    return jobs.uses_chatgpt("clips")


def _analysis_chat_json(
    messages,
    schema,
    models,
    progress_cb,
    progress_percent,
    progress_end=None,
    num_predict=1024,
    label=None,
    reasoning_effort="low",
    allow_local=True,
    use_openai=True,
    timeout=90,
):
    """Clip analysis answer: ChatGPT when a key is set, else local Qwen.

    qwen3.5:4b scored a 31 s description of hunger 88 ("clear payoff") although
    it stopped 20 s before the speaker's point, and named the wrong companion
    for an opening "he". ChatGPT judges story context far better; the app
    already uses it for post copy. If the request fails, the local model
    answers instead, and the progress line says so.
    With ``allow_local=False`` (whole-talk requests that Qwen's 4,096-token
    context cannot hold) a failure raises ``RuntimeError`` instead.
    ``use_openai=False`` asks the local model directly: after the story-map
    request has failed, the window analysis must not spend ChatGPT tokens a
    second time.
    Returns ``(parsed_json, model_name)``.
    """
    if not allow_local and not _openai_analysis_enabled():
        raise RuntimeError("This analysis step needs ChatGPT, which is not connected (see Setup).")
    if use_openai and _openai_analysis_enabled():
        try:
            result = _request_openai_post(
                messages,
                schema,
                progress_cb=(
                    (lambda _s, _p, detail: progress_cb("analysis", progress_percent, detail))
                    if progress_cb
                    else None
                ),
                schema_name=re.sub(r"[^a-z0-9_]", "_", str(label or "clip_analysis").lower())[:60],
                progress_message="ChatGPT is reading the talk",
                # Reasoning tokens count against this limit.
                max_output_tokens=max(2000, num_predict * 3)
                * (3 if reasoning_effort != "low" else 1),
                reasoning_effort=reasoning_effort,
                timeout=timeout,
                job="clips",
            )
            return result, jobs.model("clips")
        except RuntimeError as exc:
            if not allow_local or jobs.backup("clips") == "off":
                raise
            if progress_cb:
                progress_cb(
                    "analysis",
                    progress_percent,
                    f"ChatGPT failed ({str(exc)[:80]}); using the AI on this PC",
                )
    return _ollama_chat_json(
        messages,
        schema,
        models,
        progress_cb,
        progress_percent,
        progress_end=progress_end,
        num_predict=num_predict,
        stream=True,
        label=label,
    )


def _referent_model(models=None, progress_cb=None, use_openai=True):
    """Who-is-"he" answers come from ChatGPT when a key is set, else local Qwen.

    Measured on the hadith talk, qwen3.5:4b named the wrong companion twice in
    a row for "He left his house hungry" (the Prophet ﷺ). The app already uses
    ChatGPT for post copy, so it is used here too; only the short excerpt
    before the clip and the clip opening are sent.
    """

    def ask(messages, schema):
        return _analysis_chat_json(
            messages,
            schema,
            models,
            progress_cb,
            70,
            num_predict=96,
            label="referent check",
            use_openai=use_openai,
        )[0]

    return ask


def resolve_opening_referents(
    candidates, models=None, progress_cb=None, ask_model=None, use_openai=True
):
    """Name the person behind each candidate's opening "he/she/they".

    Sets ``context_pronoun``, ``context_status`` (named/clear/unresolved) and
    ``context_label`` on every candidate whose opening uses a pronoun before
    naming anyone. Only those candidates cost a (short) model call.
    """
    if ask_model is None:
        ask_model = _referent_model(models, progress_cb, use_openai)
    for item in candidates:
        pronoun = opening_pronoun(item.get("text", ""))
        if not pronoun:
            continue
        resolved = resolve_referent(
            pronoun,
            item.get("context_before", ""),
            item.get("text", ""),
            ask_model,
            item.get("context_echoes", ()),
        )
        item["context_pronoun"] = pronoun
        item["context_status"] = resolved["status"]
        item["context_label"] = resolved["label"]
    return candidates


def _has_audio_problem(untranscribed):
    untranscribed = untranscribed or {}
    return (
        untranscribed.get("longest", 0) > UNTRANSCRIBED_GAP_SECONDS
        or untranscribed.get("total", 0) > UNTRANSCRIBED_TOTAL_SECONDS
    )


def _parts_text(entries, parts):
    return " ".join(cue["text"] for a, b in parts for cue in entries[a : b + 1])


def _parts_untranscribed(entries, parts):
    gaps = [_untranscribed_gaps(entries, a, b) for a, b in parts]
    return {
        "longest": max((gap.get("longest", 0) for gap in gaps), default=0),
        "total": round(sum(gap.get("total", 0) for gap in gaps), 2),
    }


def _candidate_record(entries, first, last, segments=None, **fields):
    """A clip candidate for ranges ``first..last`` (shared by both analysis routes).

    ``segments`` are the kept parts of a stitched clip as ``[(first, last)]``
    unit IDs (2.9.0). The candidate then keeps ``segments`` in seconds,
    ``duration`` is the parts added up and ``text`` their joined words, while
    ``start`` / ``end`` still span the first to the last part.
    """
    parts = [tuple(part) for part in segments] if segments else [(first, last)]
    first, last = parts[0][0], parts[-1][1]
    start, end = entries[first]["start"], entries[last]["end"]
    text = _parts_text(entries, parts)
    stitched = len(parts) > 1
    extra = (
        {
            "segments": [
                {"start": entries[a]["start"], "end": entries[b]["end"]} for a, b in parts
            ],
            "segment_units": [list(part) for part in parts],
        }
        if stitched
        else {}
    )
    return {
        "start": start,
        "end": end,
        "duration": (
            sum(entries[b]["end"] - entries[a]["start"] for a, b in parts)
            if stitched
            else end - start
        ),
        "text": text,
        **extra,
        "text_before": str(entries[first - 1]["text"])[-200:] if first else "",
        "text_after": str(entries[last + 1]["text"])[:200] if last + 1 < len(entries) else "",
        "untranscribed": (
            _parts_untranscribed(entries, parts)
            if stitched
            else _untranscribed_gaps(entries, first, last)
        ),
        "context_before": context_before(entries, first),
        "context_echoes": echo_lines(entries, first, text),
        "boundary_validation": {
            "start_unit_id": entries[first].get("unit_id", first),
            "end_unit_id": entries[last].get("unit_id", last),
            "start_confidence": entries[first].get("start_confidence"),
            "end_confidence": entries[last].get("end_confidence"),
        },
        "score": _engagement_score(text),
        **fields,
    }


def _considered_record(item, **fields):
    """One line of ``considered``: why a candidate was (not) picked."""
    return {
        "start": round(float(item["start"]), 2),
        "end": round(float(item["end"]), 2),
        "summary": item.get("summary", ""),
        "context_status": item.get("context_status", ""),
        "context_label": item.get("context_label", ""),
        **fields,
    }


_NOT_ONE_PERSON = {"people in general", "not a person"}


def _opening_from_story_answer(candidate):
    """Name an opening "he/she/they" from the story answer, without extra requests.

    The story request has read the whole talk and says who the pronoun is
    (``opening_refers_to``). That name is used only if it is found word for
    word in what was said before the clip (``referent_is_grounded``), so a
    name on screen always comes from the transcript. Returns ``True`` when the
    opening is settled; ``False`` sends the clip to the two-request check.
    The 2.8.16 check run spent about 5,700 tokens on those checks for one
    talk (8 requests), more than the story request itself.
    """
    pronoun = opening_pronoun(candidate.get("text", ""))
    if not pronoun:
        return True
    answer = str(candidate.get("opening_refers_to", "")).strip()
    if answer.lower() in _NOT_ONE_PERSON:
        candidate.update(context_pronoun=pronoun, context_status="clear", context_label="")
        return True
    source = " ".join(
        [*candidate.get("context_echoes", ()), str(candidate.get("context_before", ""))]
    )
    if answer and referent_is_grounded(answer, source):
        label = clean_label(answer)
        if label:
            candidate.update(context_pronoun=pronoun, context_status="named", context_label=label)
            return True
    return False


def _select_named(ranked, progress_cb=None, limit=5, min_gap=MIN_REEL_GAP_SECONDS):
    """``select_separated``, naming an opening "he/she/they" only for the clips kept.

    The two-answer "who is he" check costs two short ChatGPT requests per
    clip, so it runs on a clip only once that clip would be selected. A clip
    whose person cannot be confirmed fails gate G5 and the next one is tried.
    Returns ``(selected, g5_rejected)``.
    """
    selected, g5_rejected = [], []
    for candidate in ranked:
        if not all(
            candidate["start"] >= chosen["end"] + min_gap
            or candidate["end"] <= chosen["start"] - min_gap
            for chosen in selected
        ):
            continue
        if not _opening_from_story_answer(candidate):
            resolve_opening_referents([candidate], None, progress_cb)
        if candidate.get("context_status") == "unresolved":
            g5_rejected.append(candidate)
            continue
        selected.append(candidate)
        if len(selected) >= limit:
            break
    return selected, g5_rejected


def _story_highlight_scores(
    entries, max_seconds, progress_cb=None, story_map_path=None, existing_spans=None
):
    """Clips chosen from a whole-talk story map and scored strictly, in one request.

    See ``story_clips``. The request needs ChatGPT (``allow_local=False``); a
    failure raises ``RuntimeError`` so the caller can fall back to the
    window-based analysis with the local model.
    Returns ``(selected, considered, extra)`` where ``extra`` holds the story
    map and the number of clips each gate rejected.
    """
    if progress_cb:
        progress_cb("analysis", 22, "Finding the talk's stories and best moments")
    answer, _model = _analysis_chat_json(
        story_clips.story_clips_messages(
            entries, max_seconds, story_clips.existing_unit_ranges(entries, existing_spans)
        ),
        story_clips.STORY_CLIPS_SCHEMA,
        None,
        progress_cb,
        22,
        # A ceiling, not a charge: up to 15 clips need about 9-11k output
        # tokens (2.9.5); only the tokens actually returned are billed.
        num_predict=5000,
        label="story clips",
        reasoning_effort=story_clips.STORY_REASONING_EFFORT,
        allow_local=False,
        # A whole talk takes longer to answer than one window.
        timeout=240,
    )
    stories, problems = story_clips.validate_story_map(answer, entries)
    story_map = {
        "schema_version": 2,
        "story_map_version": story_clips.STORY_MAP_VERSION,
        "boundary_engine_version": BOUNDARY_ENGINE_VERSION,
        "model": jobs.model("clips"),
        "max_seconds": max_seconds,
        "stories": story_clips.readable_story_map(stories, entries),
        "problems": problems,
    }
    if story_map_path:
        try:
            Path(story_map_path).write_text(
                json.dumps(story_map, ensure_ascii=False, indent=2), encoding="utf-8"
            )
        except OSError:
            pass
    chosen, considered = story_clips.clips_from_answer(answer, stories, entries, max_seconds)
    gate_counts = {gate: 0 for gate in story_clips.GATES}
    extra = {"story_map": story_map, "gate_rejections": gate_counts}
    english_talk = (
        _english_share(" ".join(str(entry["text"]) for entry in entries)) >= ENGLISH_TALK_SHARE
    )
    scored, ranked = [], []
    cutoff = story_clips.SCORE_CUTOFF
    for item in chosen:
        first, last = item["first"], item["last"]
        parts = [tuple(part) for part in item.get("segments") or [(first, last)]]
        candidate = _candidate_record(
            entries,
            first,
            last,
            segments=parts,
            cut_out=item.get("cut_out", ""),
            reason="",
            hook="",
            summary=item["summary"][:300],
            story=item["story"],
            story_part=item["kind"],
            completeness=item["completeness"],
            missing=item["missing"],
            start_note=item["start_note"],
            opening_refers_to=item["opening_refers_to"],
        )
        failures = {}
        # Every edge of every kept part, so no join cuts into a quote (2.9.0).
        quote = story_clips.joins_quote_gate(entries, parts)
        if quote:
            failures["G1"] = quote
        dropped_qualifier = story_clips.cut_gate(entries, parts)
        if dropped_qualifier:
            failures["G3"] = dropped_qualifier
        if english_talk:
            share = _english_share(candidate["text"])
            untranslated = story_clips.translation_gate(candidate["text"])
            if share < MIN_CLIP_ENGLISH_SHARE:
                failures["G2"] = f"only {share:.0%} English in a mostly English talk"
            elif untranslated:
                failures["G2"] = untranslated
        audio_problem = _has_audio_problem(candidate["untranscribed"])
        outcome = story_clips.strict_score(item["evaluation"], failures, audio_problem)
        final = max(0, min(100, outcome["score"] - (UNTRANSCRIBED_PENALTY if audio_problem else 0)))
        review = list(outcome["review_reasons"])
        if candidate.get("start_note") == story_clips.MID_STORY_NOTE:
            # Too long to move back to its story's set-up: kept, but checked.
            review.append(story_clips.MID_STORY_NOTE)
        if item.get("edge_note"):
            review.append(item["edge_note"])
        if len(parts) > 1:
            # Every stitched clip is checked by a person at first (user
            # decision, 2026-11-30).
            note = story_clips.STITCHED_REVIEW_NOTE.format(count=len(parts))
            if candidate.get("cut_out"):
                note += f" (cut: {candidate['cut_out'][:120]})"
            review.append(note)
        if outcome["passed"] and cutoff <= final < cutoff + story_clips.BORDERLINE_POINTS:
            review.append(f"score {final} is within {story_clips.BORDERLINE_POINTS} of the cut-off")
        if not outcome["passed"]:
            rejected_at = "gates"
        elif final < cutoff:
            rejected_at = "score"
        elif candidate["duration"] < 30 and final < 85:
            rejected_at = "under 30 s"
        else:
            rejected_at = ""
        candidate.update(
            {
                "score": final,
                "reason": story_clips.short_reason(outcome),
                "criteria": outcome["criteria"],
                "lines": story_clips.judged_lines(item["evaluation"]),
                "needs_review": bool(review),
                "review_reasons": review,
            }
        )
        scored.append([candidate, outcome, rejected_at])
        if not rejected_at:
            ranked.append(candidate)
    ranked.sort(key=lambda item: item["score"], reverse=True)
    selected, unnamed = _select_named(
        ranked,
        progress_cb,
        limit=MAX_CLIPS_PER_RUN,
        min_gap=story_clips.STORY_CLIP_GAP_SECONDS,
    )
    # Only now, so a plain first line never costs a clip its place (2.15.0).
    for candidate in ranked:
        candidate["score"] = story_clips.shown_score(candidate["score"], candidate["lines"], cutoff)
    selected.sort(key=lambda item: item["score"], reverse=True)
    for entry in scored:
        candidate, outcome = entry[0], entry[1]
        if any(candidate is item for item in unnamed):
            outcome["gates_failed"].append(
                f"G5 {story_clips.GATES['G5']}: opening '{candidate['context_pronoun']}' "
                "could not be matched to a person"
            )
            entry[2] = "gates"
        for failure in outcome["gates_failed"]:
            gate = failure.split(" ", 1)[0]
            if gate in gate_counts:
                gate_counts[gate] += 1
    for candidate, outcome, rejected_at in scored:
        is_selected = any(candidate is clip for clip in selected)
        if not rejected_at and not is_selected:
            rejected_at = (
                f"not selected: overlaps a better clip, or {MAX_CLIPS_PER_RUN} already chosen"
            )
        considered.append(
            _considered_record(
                candidate,
                story=candidate.get("story", ""),
                story_part=candidate.get("story_part", ""),
                completeness=candidate.get("completeness", ""),
                missing=candidate.get("missing", ""),
                start_note=candidate.get("start_note", ""),
                segments=candidate.get("segments", []),
                cut_out=candidate.get("cut_out", ""),
                model_score=outcome["score"],
                final_score=candidate["score"],
                reason=candidate["reason"],
                rejected_at="" if is_selected else rejected_at,
                gates_failed=outcome["gates_failed"],
                low_criteria=outcome["low_criteria"],
                criteria=outcome["criteria"],
                lines=candidate["lines"],
                needs_review=candidate["needs_review"],
                review_reasons=candidate["review_reasons"],
                selected=is_selected,
            )
        )
    for candidate, _outcome, _rejected in scored:
        candidate.pop("context_before", None)
        candidate.pop("context_echoes", None)
    if progress_cb:
        progress_cb(
            "analysis",
            98,
            f"Found {len(stories)} stories; {len(selected)} clips passed every check",
        )
    return selected, considered, extra


def _write_highlight_cache(cache_path, cache_key, model, selected, considered, extra=None):
    if not cache_path:
        return
    try:
        # Every ranked candidate with its final score and reason is kept, so
        # "why was this clip (not) picked?" can be answered from the file.
        Path(cache_path).write_text(
            json.dumps(
                {
                    "key": cache_key,
                    "model": model,
                    "clips": selected,
                    "considered": considered,
                    **(extra or {}),
                },
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )
    except OSError:
        pass


def _two_pass_highlight_scores(
    entries,
    max_seconds,
    cache_path=None,
    progress_cb=None,
    story_map_path=None,
    existing_spans=None,
):
    """Choose clips: from a whole-talk story map with ChatGPT, else from windows.

    With ``OPENAI_API_KEY`` the story-map route runs (``_story_highlight_scores``).
    Without a key, for a transcript too long for one request, or when a
    ChatGPT request fails, the window-based two-pass analysis below runs.
    """
    digest = hashlib.sha256(
        json.dumps(entries, ensure_ascii=False, sort_keys=True).encode("utf-8")
    ).hexdigest()
    semantic_entries = bool(entries and "unit_id" in entries[0])
    cache_key = hashlib.sha256(
        # v7 (2.8.2): plain-line pass-one input. Results cached under v6 may come
        # from windows Ollama silently cut in half, so they are not reused.
        # v8 (2.8.6): too-long picks keep their reel-length parts; the model's
        # own clean flags are advice only; minor-weakness reasons are not capped.
        # v9 (2.8.7): English-share check on clips; wider "lacks … payoff" cap.
        # v10 (2.8.8): an opening "he/she/they" is named on screen or capped.
        # The backend is part of the key: switching between ChatGPT and the
        # local model re-runs the analysis instead of reusing the other's picks.
        # v11 (2.8.9): reason-word cap for local scores only; medium-effort ranking.
        # v12 (2.8.10): ChatGPT picks whole stories or complete beats from a
        # story map and scores them with the Islamic-content gates.
        # story-map-v2 (2.8.11): all of that in one request.
        f"two-pass-v12|{story_clips.STORY_MAP_VERSION}|{BOUNDARY_ENGINE_VERSION}|{digest}|{max_seconds}|semantic={semantic_entries}"
        # The OpenAI model is part of the key too (2.8.12): a cheaper model
        # re-runs the analysis instead of reusing the previous model's picks.
        f"|backend={jobs.model('clips') if _openai_analysis_enabled() else 'local'}"
        # The clips the project already has (2.9.5): with new ones, ChatGPT is
        # asked for other moments instead of the cached answer being reused.
        f"|existing={sorted((round(a, 1), round(b, 1)) for a, b in existing_spans or [])}".encode()
    ).hexdigest()
    if cache_path:
        try:
            cached = json.loads(Path(cache_path).read_text(encoding="utf-8"))
            if cached.get("key") == cache_key and isinstance(cached.get("clips"), list):
                verified = []
                for item in cached["clips"][:MAX_CLIPS_PER_RUN]:
                    start_matches = [
                        cue for cue in entries if abs(cue["start"] - float(item["start"])) < 0.002
                    ]
                    end_matches = [
                        cue for cue in entries if abs(cue["end"] - float(item["end"])) < 0.002
                    ]
                    duration = float(item["end"]) - float(item["start"])
                    if type(item.get("score")) is not int:
                        continue
                    score = item["score"]
                    first_index = next(
                        (
                            i
                            for i, cue in enumerate(entries)
                            if abs(cue["start"] - float(item["start"])) < 0.002
                        ),
                        -1,
                    )
                    last_index = next(
                        (
                            i
                            for i, cue in enumerate(entries)
                            if abs(cue["end"] - float(item["end"])) < 0.002
                        ),
                        -1,
                    )
                    expected_text = (
                        " ".join(cue["text"] for cue in entries[first_index : last_index + 1])
                        if 0 <= first_index <= last_index
                        else ""
                    )
                    units = item.get("segment_units")
                    if units:
                        # A stitched clip: its parts must still be the same
                        # units, with the same words and length.
                        try:
                            parts = [(int(a), int(b)) for a, b in units]
                        except (TypeError, ValueError):
                            continue
                        if not all(0 <= a <= b < len(entries) for a, b in parts):
                            continue
                        expected_text = _parts_text(entries, parts)
                        duration = sum(entries[b]["end"] - entries[a]["start"] for a, b in parts)
                    if (
                        start_matches
                        and end_matches
                        and 25 <= duration <= max_seconds
                        and 60 <= score <= 100
                        and item.get("text") == expected_text
                    ):
                        verified.append(
                            {
                                **item,
                                "start": float(item["start"]),
                                "end": float(item["end"]),
                                "duration": duration,
                                "score": score,
                            }
                        )
                # An empty result is never reused: "Create clips" after a run
                # that found nothing replayed the failure in 2 s without asking
                # the model again.
                if verified and len(verified) == len(cached["clips"]):
                    if progress_cb:
                        progress_cb("analysis", 98, "Using the moments found last time")
                    return verified
        except Exception:
            pass
    talk_chars = sum(len(str(entry["text"])) for entry in entries)
    # After a failed story request the windows go to the local model: retrying
    # the same talk with ChatGPT would spend its tokens a second time.
    use_openai = _openai_analysis_enabled()
    if not use_openai and jobs.model("clips") and jobs.backup("clips") == "off":
        raise RuntimeError(jobs.job("clips").needs)
    if use_openai and semantic_entries and talk_chars <= story_clips.STORY_MAP_MAX_CHARS:
        try:
            selected, considered, extra = _story_highlight_scores(
                entries, max_seconds, progress_cb, story_map_path, existing_spans
            )
            _write_highlight_cache(
                cache_path,
                cache_key,
                jobs.model("clips"),
                selected,
                considered,
                {"route": "story map", **extra},
            )
            return selected
        except RuntimeError as exc:
            # The window-based analysis below still works with the local
            # model; it may split stories. The user can turn that backup off.
            if jobs.backup("clips") == "off":
                raise RuntimeError(
                    f"{exc} No clips were made, because the backup for choosing clips is off "
                    "(see Setup)."
                ) from exc
            use_openai = False
            if progress_cb:
                progress_cb(
                    "analysis",
                    20,
                    f"ChatGPT failed ({str(exc)[:80]}); using the AI on this PC",
                )
    # Query a model only when no completed analysis can be reused. With
    # ChatGPT, local models are looked up only if a request falls back.
    models = None if use_openai else _ollama_model_candidates()

    pass_one_schema = {
        "type": "object",
        "properties": {
            "summary": {"type": "string"},
            "topics": {"type": "array", "items": {"type": "string"}, "maxItems": 3},
            "candidates": {
                "type": "array",
                "maxItems": 3,
                "items": {
                    "type": "object",
                    "properties": {
                        "start_unit_id": {"type": "integer"},
                        "end_unit_id": {"type": "integer"},
                        "reason": {"type": "string"},
                        "hook": {"type": "string"},
                        "summary": {"type": "string"},
                        "starts_cleanly": {"type": "boolean"},
                        "ends_cleanly": {"type": "boolean"},
                    },
                    "required": [
                        "start_unit_id",
                        "end_unit_id",
                        "reason",
                        "hook",
                        "summary",
                        "starts_cleanly",
                        "ends_cleanly",
                    ],
                    "additionalProperties": False,
                },
            },
        },
        "required": ["summary", "topics", "candidates"],
        "additionalProperties": False,
    }
    chunks, topics, chunk_summaries, candidates = _transcript_chunks(entries), [], [], []
    # Only a mostly English talk requires English in each clip; a talk given in
    # Arabic keeps every candidate.
    english_talk = (
        _english_share(" ".join(str(entry["text"]) for entry in entries)) >= ENGLISH_TALK_SHARE
    )
    for chunk_no, chunk in enumerate(chunks, 1):
        # Small models cannot reliably subtract timestamps, so each unit carries
        # its own length; the model returns unit IDs, never times.
        units_text = _analysis_units_text(chunk, max_seconds)
        messages = [
            {
                "role": "system",
                "content": (
                    "Analyze this English, Arabic, or mixed-language transcript chunk of numbered thought units. Return one short "
                    "factual sentence for the chunk summary and up to three short topic labels. Note stories, reminders, "
                    "lessons, warnings and calls to action. Suggest up to three complete, "
                    "coherent highlights between 25 and the supplied maximum seconds. Return exact supplied thought "
                    "unit IDs for boundaries; never invent or alter timestamps. A candidate is invalid unless it "
                    "starts cleanly and lets the speaker finish a complete thought. Assess standalone context, opening "
                    "completeness, and ending completeness, but return only the clean-start/clean-end booleans. Prefer "
                    "complete ideas and preserve necessary "
                    "religious context. Keep each candidate reason, hook and summary to a brief phrase of at most 12 words. "
                    "Do not verify religious claims, issue rulings, or invent citations. For each candidate reason, briefly "
                    "summarize its central point and whether it makes sense on its own. Empty candidates are valid. "
                    "LENGTH RULE: each unit lists its own length in seconds. A highlight is a RANGE of consecutive "
                    "units from start_unit_id to end_unit_id whose seconds add up to between 30 and the maximum; "
                    "that is usually 6 to 20 units. A single unit or two short units is never a valid highlight. "
                    "Add up the seconds before answering: a range longer than the maximum is invalid. If a strong "
                    "passage runs longer, return only its best self-contained part that fits. "
                    "Choose the most meaningful, self-contained passages anywhere in the chunk, not simply the "
                    "first units. "
                    "WHAT MAKES A GOOD REEL: a stranger scrolling Instagram should stop and understand it without "
                    "the rest of the talk. Prefer a story moment together with its payoff, a vivid scene, a "
                    "relatable confession, or a clear lesson or reminder. NEVER suggest: the speaker's introduction "
                    "or plans for the talk, housekeeping, which books or scholars record a hadith, its grading or "
                    "chain of narration, or side remarks. A highlight must not end just before the payoff or "
                    "lesson it builds up to. It may open with 'he', 'she' or 'they' when the talk makes clear who "
                    "that is: the app writes the person's name into the captions. When a chunk has a good "
                    "story moment or lesson, propose it; a later ranking step filters weak candidates."
                ),
            },
            {"role": "user", "content": units_text},
        ]
        percent = 20 + 48 * (chunk_no - 1) / max(1, len(chunks))
        percent_end = 20 + 48 * chunk_no / max(1, len(chunks))
        result, _model = _analysis_chat_json(
            messages,
            pass_one_schema,
            models,
            progress_cb,
            percent,
            progress_end=percent_end,
            num_predict=768,
            label=f"pass1 chunk {chunk_no}/{len(chunks)}",
            use_openai=use_openai,
        )
        if isinstance(result.get("summary"), str):
            chunk_summaries.append(result["summary"][:500])
        topics.extend(text[:180] for text in result.get("topics", []) if isinstance(text, str))
        for item in result.get("candidates", []):
            try:
                if type(item["start_unit_id"]) is not int or type(item["end_unit_id"]) is not int:
                    continue
                first, last = item["start_unit_id"], item["end_unit_id"]
                if first > last or first < chunk[0][0] or last > chunk[-1][0]:
                    continue
                # The model's own clean-start/clean-end flags are advice only:
                # the deterministic boundary check below moves an unclean edge
                # to the nearest complete thought (qwen3.5:4b often marks its
                # ending "not clean" honestly; skipping those lost good picks).
                # Lengthen picks that are too short to stand alone rather than
                # discarding them; pass two still scores the extended passage.
                first, last = extend_to_minimum(entries, first, last)
                if semantic_entries:
                    repaired = validate_candidate(entries, first, last, max_seconds)
                    # A pick longer than a reel (qwen3.5:4b often marks 80-180 s
                    # passages) keeps its best complete reel-length parts.
                    ranges = (
                        [repaired]
                        if repaired
                        else clean_ranges_within(entries, first, last, max_seconds)
                        # Never dropped for its edges alone (2.11.1).
                        or [(first, last)]
                    )
                else:
                    ranges = [(first, last)]
            except (TypeError, ValueError, KeyError, IndexError):
                continue
            for first, last in ranges:
                start, end = entries[first]["start"], entries[last]["end"]
                duration = end - start
                if not 25 <= duration <= max_seconds:
                    continue
                text = " ".join(cue["text"] for cue in entries[first : last + 1])
                if english_talk and _english_share(text) < MIN_CLIP_ENGLISH_SHARE:
                    continue
                candidates.append(
                    {
                        "start": start,
                        "end": end,
                        "duration": duration,
                        "text": text,
                        "text_before": str(entries[first - 1]["text"])[-200:] if first else "",
                        "text_after": (
                            str(entries[last + 1]["text"])[:200] if last + 1 < len(entries) else ""
                        ),
                        "untranscribed": _untranscribed_gaps(entries, first, last),
                        "context_before": context_before(entries, first),
                        "context_echoes": echo_lines(entries, first, text),
                        "reason": str(item.get("reason", ""))[:240],
                        "hook": str(item.get("hook", ""))[:180],
                        "summary": str(item.get("summary", ""))[:300],
                        "boundary_validation": {
                            "start_unit_id": entries[first].get("unit_id", first),
                            "end_unit_id": entries[last].get("unit_id", last),
                            "start_confidence": entries[first].get("start_confidence"),
                            "end_confidence": entries[last].get("end_confidence"),
                        },
                        "score": _engagement_score(text),
                    }
                )
        if progress_cb:
            progress_cb(
                "analysis",
                20 + 48 * chunk_no / max(1, len(chunks)),
                f"Reading the talk, part {chunk_no} of {len(chunks)}",
            )

    shortlist = []
    for candidate in sorted(candidates, key=lambda item: item["score"], reverse=True):
        if all(
            max(0, min(candidate["end"], saved["end"]) - max(candidate["start"], saved["start"]))
            < 10
            for saved in shortlist
        ):
            shortlist.append(candidate)
        if len(shortlist) >= 8:
            break
    if not shortlist:
        return []
    resolve_opening_referents(shortlist, models, progress_cb, use_openai=use_openai)
    pass_two_schema = {
        "type": "object",
        "properties": {
            "ranked": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "candidate_id": {"type": "integer"},
                        "score": {"type": "integer", "minimum": 0, "maximum": 100},
                        "reason": {"type": "string"},
                    },
                    "required": ["candidate_id", "score", "reason"],
                    "additionalProperties": False,
                },
            }
        },
        "required": ["ranked"],
        "additionalProperties": False,
    }
    summary_count = min(26, len(chunk_summaries))
    summary_indexes = (
        [
            round(i * (len(chunk_summaries) - 1) / max(1, summary_count - 1))
            for i in range(summary_count)
        ]
        if summary_count
        else []
    )
    narrative_map = [chunk_summaries[i][:90] for i in summary_indexes]
    topic_map = list(dict.fromkeys(topic[:60] for topic in topics if topic.strip()))[:12]
    candidate_data = []
    for i, item in enumerate(shortlist):
        transcript = item["text"]
        edge = 240
        evidence = (
            transcript
            if len(transcript) <= edge * 2 + 40
            else transcript[:edge] + " … [middle summarized by pass one] … " + transcript[-edge:]
        )
        data = {
            "candidate_id": i + 1,
            "start": round(item["start"], 3),
            "end": round(item["end"], 3),
            "duration": round(item["duration"], 1),
            "candidate_reason": item["reason"],
            "said_just_before": item.get("text_before", ""),
            "start_and_end_transcript": evidence,
            "said_just_after": item.get("text_after", ""),
        }
        if item.get("context_label"):
            data["named_on_screen"] = (
                f"'{item['context_pronoun']}' is shown on screen as {item['context_label']}"
            )
        candidate_data.append(data)
    messages = [
        {
            "role": "system",
            "content": (
                "Rank these proposed Instagram Reel excerpts using their transcript and the chunk-by-chunk summary "
                "of the whole talk. Judge each one as a stranger scrolling Instagram would: does it hook "
                "attention, make sense with no other context, and deliver its payoff? Use this scale: "
                "85-100 a complete story beat or lesson with a clear hook and payoff that stands alone; "
                "60-84 good and self-contained, with a minor weakness; 30-59 needs earlier context, starts on "
                "an unexplained 'he' or 'she', or ends before the payoff it builds to (check said_just_after); "
                "0-29 the speaker's introduction, plans for the talk, housekeeping, which books or scholars "
                "record a hadith, its grading or chain of narration, or a side remark. Penalize two candidates "
                "that tell the same moment. Do not reward detail or specificity by itself. Do not change "
                "timestamps, verify religious truth, issue rulings, or invent missing context. A high score is "
                "not religious verification. Return a score for each supplied candidate ID. Each reason is a "
                "phrase of at most eight words that names the main weakness if there is one. A candidate "
                "with named_on_screen has its opening 'he' or 'she' named in the captions, so do not "
                "treat that pronoun as unexplained."
            ),
        },
        {
            "role": "user",
            "content": json.dumps(
                {
                    "whole_talk_chunk_summaries": narrative_map,
                    "topic_map": topic_map,
                    "maximum_seconds": max_seconds,
                    "candidates": candidate_data,
                },
                ensure_ascii=False,
            ),
        },
    ]
    result, used_model = _analysis_chat_json(
        messages,
        pass_two_schema,
        models,
        progress_cb,
        72,
        progress_end=98,
        num_predict=512,
        label="pass2 ranking",
        # With low effort the same clip scored 56, 81 and 70 in three runs.
        reasoning_effort="medium",
        use_openai=use_openai,
    )
    evaluations = {}
    for item in result.get("ranked", []):
        try:
            if type(item["candidate_id"]) is not int or type(item["score"]) is not int:
                continue
            index = item["candidate_id"] - 1
            if 0 <= index < len(shortlist):
                score = item["score"]
                if not 0 <= score <= 100:
                    continue
                evaluations[index] = {"score": score, "reason": str(item["reason"])[:240]}
        except (KeyError, TypeError, ValueError):
            continue
    if len(evaluations) != len(shortlist):
        raise RuntimeError(
            "The AI on this PC gave an incomplete answer. No clips were made; try again."
        )
    model_scores = [evaluations.get(index, {}).get("score") for index in range(len(shortlist))]
    for index, item in enumerate(shortlist):
        if index in evaluations:
            evaluations[index]["score"] = adjusted_highlight_score(
                evaluations[index]["score"],
                evaluations[index]["reason"],
                item.get("untranscribed", {}),
                item.get("context_status"),
                reason_cap=used_model != jobs.model("clips"),
            )
            if item.get("context_status") == "unresolved":
                evaluations[index]["reason"] = (
                    f"Opening '{item['context_pronoun']}' names nobody; "
                    + evaluations[index]["reason"]
                )[:240]
    for item in shortlist:
        item.pop("context_before", None)
        item.pop("context_echoes", None)
    ranked = [
        {**item, **evaluations[index]}
        for index, item in enumerate(shortlist)
        if index in evaluations
        and evaluations[index]["score"] >= 60
        and (item["duration"] >= 30 or evaluations[index]["score"] >= 85)
    ]
    ranked.sort(key=lambda item: item["score"], reverse=True)
    selected = select_separated(ranked, limit=MAX_CLIPS_PER_RUN)
    considered = [
        _considered_record(
            item,
            model_score=item_score,
            final_score=evaluations[index]["score"],
            reason=evaluations[index]["reason"],
            selected=any(item["start"] == clip["start"] for clip in selected),
        )
        for index, (item, item_score) in enumerate(zip(shortlist, model_scores))
        if index in evaluations
    ]
    _write_highlight_cache(
        cache_path, cache_key, used_model, selected, considered, {"route": "windows"}
    )
    if progress_cb:
        progress_cb("analysis", 98, f"Compared the moments; chose {len(selected)}")
    return selected


def clip_length_limit(allow_longer):
    """Longest clip in seconds: 60, or 120 with "Allow longer clips" (90 until 2.8.15)."""
    return LONG_CLIP_SECONDS if allow_longer else CLIP_SECONDS


def _choose_windows(
    entries,
    allow_longer,
    progress_cb=None,
    cache_path=None,
    story_map_path=None,
    existing_spans=None,
):
    if not entries:
        return []
    max_seconds = clip_length_limit(allow_longer)
    return _two_pass_highlight_scores(
        entries,
        max_seconds,
        cache_path=cache_path,
        progress_cb=progress_cb,
        story_map_path=story_map_path,
        existing_spans=existing_spans,
    )


def _clip_spans(clip):
    """The source-second ranges a clip plays: its kept parts, or start-end.

    The opening line and shortened pauses (2.11.0) do not split them.
    """
    parts = clip.get("segments") or []
    try:
        parts = talk_parts(clip) if parts else []
    except (KeyError, TypeError, ValueError):
        pass
    spans = []
    for part in parts:
        try:
            spans.append((float(part["start"]), float(part["end"])))
        except (KeyError, TypeError, ValueError):
            continue
    if not spans:
        try:
            spans = [(float(clip["start"]), float(clip["end"]))]
        except (KeyError, TypeError, ValueError):
            spans = []
    return spans


def repeats_existing_clip(window, existing_spans, share=REPEAT_OVERLAP_SHARE):
    """True when ``share`` or more of ``window``'s playing time is already a clip.

    A new run keeps every clip the project has (2.9.5), so a moment that is
    mostly already clipped is skipped instead of rendered twice.
    """
    spans = _clip_spans(window)
    total = sum(max(0.0, end - start) for start, end in spans)
    if total <= 0 or not existing_spans:
        return False
    covered = 0.0
    # Existing spans can overlap each other: merge them first.
    merged = _merged_spans(existing_spans)
    for start, end in spans:
        for ex_start, ex_end in merged:
            covered += max(0.0, min(end, ex_end) - max(start, ex_start))
    return covered >= share * total


def _merged_spans(spans):
    merged = []
    for start, end in sorted(spans):
        if merged and start <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], end))
        else:
            merged.append((start, end))
    return merged


def next_clip_number(folder, existing_clips=(), covers_dir=None):
    """First "Instagram Reel NN" number not used by any file, clip or cover.

    New clips are added after the ones the project keeps, so no existing
    clip, caption file or cover is ever overwritten (2.9.5).
    """
    pattern = re.compile(r"Instagram[ _]Reel[ _](\d+)", re.IGNORECASE)
    used = [0]
    names = [str(clip.get("path", "")) for clip in existing_clips or [] if isinstance(clip, dict)]
    for directory in (folder, covers_dir):
        if directory and Path(directory).is_dir():
            names.extend(child.name for child in Path(directory).iterdir())
    for name in names:
        match = pattern.search(Path(name).name)
        if match:
            used.append(int(match.group(1)))
    return max(used) + 1


def _caption_tokens(text):
    normalized = unicodedata.normalize("NFKC", str(text)).replace("ـ", "")
    normalized = "".join(
        char for char in normalized if unicodedata.category(char) not in {"Mn", "Me"}
    )
    return re.findall(r"[^\W_]+", normalized.casefold(), flags=re.UNICODE)


def _caption_needs_human_review(text):
    # Keep Arabic and explicit source quotations verbatim unless a person
    # verifies them; speech recognition alone cannot authenticate sacred text.
    return bool(
        re.search(
            r"[\u0600-\u06ff]|\b(?:qur['’]?an|quranic|hadith|surah|ayah|verse|"
            r"the prophet|messenger of allah)\b",
            text,
            flags=re.IGNORECASE,
        )
    )


def _optimize_caption_entries(entries, progress_cb=None):
    """Clip captions keep Whisper's text; flag the cues a person should check.

    Arabic and Qur'an/hadith wording is flagged for review: speech
    recognition alone cannot authenticate sacred text. The optional local "AI
    caption cleanup" was removed in 2.8.20 at the user's request. It only
    adjusted punctuation and capitals (measured: 0 edits in 47 cues) and took
    about 5 minutes per 5 clips on the local model. Returns
    ``(entries, review_positions)`` with 1-based positions; ``progress_cb``
    is accepted for callers and not used.
    """
    review = [
        index for index, cue in enumerate(entries, 1) if _caption_needs_human_review(cue["text"])
    ]
    return [dict(entry) for entry in entries], review


def trim_caption_srt(srt_text, trim_start, trim_end):
    """Keep only cues inside a clip-relative trim and shift them back to zero."""
    left_bound, right_bound = float(trim_start), float(trim_end)
    entries = []
    for block in re.split(r"\n\s*\n", str(srt_text).strip()):
        lines = block.splitlines()
        time_line = next((line for line in lines if SRT_TIME.search(line)), None)
        if not time_line:
            continue
        match = SRT_TIME.search(time_line)
        text_index = lines.index(time_line) + 1
        caption = " ".join(line.strip() for line in lines[text_index:] if line.strip())
        if not caption:
            continue
        start = max(left_bound, _seconds(match, "s"))
        end = min(right_bound, _seconds(match, "e"))
        if end > start:
            entries.append({"start": start - left_bound, "end": end - left_bound, "text": caption})
    entries = limit_cue_words(entries, max_words=7)
    blocks = [
        f"{index}\n{_srt_timestamp(cue['start'])} --> {_srt_timestamp(cue['end'])}\n{cue['text']}"
        for index, cue in enumerate(entries, 1)
    ]
    return "\n\n".join(blocks) + ("\n" if blocks else "")


def _words_left(text, start, end, left, right, words):
    """The words of a caption from ``start`` to ``end`` that are said in ``left``-``right``.

    ``words`` are the talk's words in clip seconds. When the caption was
    rewritten and does not have as many, its words share its time by length.
    """
    written = text.split()
    said = [word for word in words if start - 0.02 <= (word["start"] + word["end"]) / 2 <= end + 0.02]
    if len(said) == len(written):
        middles = [(word["start"] + word["end"]) / 2 for word in said]
    else:
        lengths = [len(word) + 1 for word in written]
        middles = [
            start + (end - start) * (sum(lengths[:number]) + length / 2) / sum(lengths)
            for number, length in enumerate(lengths)
        ]
    return " ".join(word for word, middle in zip(written, middles) if left <= middle <= right)


def cut_caption_srt(srt_text, ranges, words=()):
    """The captions of the kept ``ranges``, moved onto the shorter timeline (2.9.57).

    A caption with a cut inside it stays one caption over what is left of it,
    without the words that were cut out (2.12.1).
    """
    entries, offset = [], 0.0
    for left, right in ranges:
        for match in re.finditer(r"[^\n](?:[^\n]|\n(?!\s*\n))*", str(srt_text)):
            timing = SRT_TIME.search(match.group(0))
            if not timing:
                continue
            text = " ".join(match.group(0)[timing.end() :].split())
            start, end = max(left, _seconds(timing, "s")), min(right, _seconds(timing, "e"))
            if not text or end - start <= 0.01:
                continue
            whole = _seconds(timing, "s"), _seconds(timing, "e")
            if start > whole[0] or end < whole[1]:
                text = _words_left(text, *whole, start, end, words)
                if not text:
                    continue
            start, end = start - left + offset, end - left + offset
            if entries and entries[-1]["cue"] == match.start() and start - entries[-1]["end"] < 0.05:
                entries[-1]["end"] = end
                entries[-1]["text"] += " " + text
            else:
                entries.append({"cue": match.start(), "start": start, "end": end, "text": text})
        offset += right - left
    entries = limit_cue_words(entries, max_words=7)
    return "".join(
        f"{index}\n{_srt_timestamp(cue['start'])} --> {_srt_timestamp(cue['end'])}\n{cue['text']}\n\n"
        for index, cue in enumerate(entries, 1)
    ).rstrip("\n") + ("\n" if entries else "")


def _sentences(text):
    return [part.strip() for part in re.split(r"(?<=[.!?؟؛])\s+", text) if part.strip()]


_POST_COPY_STOP_WORDS = frozenset(
    """
    a an and are as at be been being but by can could did do does for from had has have he her
    about above again all also am an and any are as at away be because been being but by can could
    did do does doing for from get gets go got had has have he her here hers him his how i if in into
    is it its just lot may me more most much my no not of off on one or other our ours out really said
    say says see she so some than that the their them then there these they this those through to too
    up us very was we well were what when where which who why will with would you your hook
    actually agree against achieve basically better bit difficult easy first highly little mainly
    maybe now right saying thing things time talk talking think want way everywhere recommend
    recommends encourage
    encourages sticking happened cant im theres theyre thats fought brother father son family
    families epiphany
    هذا هذه ذلك تلك التي الذي الذين اللاتي اللذين على من في عن كان كانت يكون يكونوا ليس ليست
    إلى الى مع بين وهو وهي ثم أو او إن أن لأن لان لكن كما حتى عند بعد قبل حول مثل كل بعض هو هي
    lo la el los las un una unos unas y o de del al en por para con sin que es son fue era como
    le les des du et est sont dans sur avec pour par mais ou une un il elle nous vous ils elles
    der die das den dem des ein eine einer und oder aber mit von zu im in am an auf ist sind war
    het de een van voor met op is zijn
    o a os as um uma e de do da dos das em por para com não nao que se no na mas como sobre
    bir bu şu şü ve veya ile için da de ki mi mı mu mü değil olan olarak gibi ama çünkü
    اور یہ وہ اس ان ہے ہیں تھا تھی تھے سے میں پر کو کا کی کے اور یا جو نہیں لیکن ایک
    """.split()
)
_GENERIC_POST_TAGS = frozenset(
    {"instagram", "reels", "reel", "viral", "fyp", "explore", "trending", "follow", "like"}
)


def _post_words(text):
    normalized = re.sub(
        r"(?<=[\w\u0600-\u06ff])['’](?=[\w\u0600-\u06ff])", "", str(text).casefold()
    )
    return re.findall(r"[\w\u0600-\u06ff]{2,}", normalized)


_ARABIC_LETTER_VARIANTS = str.maketrans(
    {"أ": "ا", "إ": "ا", "آ": "ا", "ٱ": "ا", "ى": "ي", "ة": "ه"}
)


def _match_words(text):
    """Words for hashtag grounding only; displayed hashtags are never altered.

    Whisper often writes Arabic with full vowel marks (عَبْدَ الرَّحْمَانِ) while
    hashtags are unvoweled (#عبدالرحمن_بن_عوف), so marks, tatweel, and common
    letter variants are normalized, and underscores in hashtags split words.
    """
    normalized = unicodedata.normalize("NFKC", str(text)).replace("ـ", "")
    normalized = "".join(char for char in normalized if unicodedata.category(char) != "Mn")
    normalized = normalized.translate(_ARABIC_LETTER_VARIANTS).replace("_", " ")
    return _post_words(normalized)


def _post_tag_overlap(tag_words, transcript_words):
    for tag_word in tag_words:
        if len(tag_word) < 3 or tag_word in _POST_COPY_STOP_WORDS:
            continue
        if any(
            tag_word == transcript_word
            or (len(transcript_word) >= 4 and tag_word in transcript_word)
            or (len(tag_word) >= 4 and transcript_word in tag_word)
            # Same word family, e.g. Sahaba/Sahabi or prayer/prayed.
            or (
                len(tag_word) >= 5
                and len(transcript_word) >= 5
                and tag_word[:5] == transcript_word[:5]
            )
            for transcript_word in transcript_words
        ):
            return True
    return False


def _normalize_post_hashtags(values, transcript):
    """Keep unique hashtag phrases that have lexical evidence in the clip transcript."""
    if not isinstance(values, list):
        return []
    transcript_words = set(_match_words(transcript))
    tags, seen = [], set()
    for value in values:
        if not isinstance(value, str):
            continue
        value = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", value.strip().lstrip("#"))
        parts = _post_words(value)
        if not parts or "speaker" in parts or any(part in _GENERIC_POST_TAGS for part in parts):
            continue
        if not _post_tag_overlap(_match_words(value), transcript_words):
            continue
        tag = "#" + "".join(part[:1].upper() + part[1:] for part in parts)
        key = tag.casefold()
        if key in seen:
            continue
        seen.add(key)
        tags.append(tag)
        if len(tags) == 10:
            break
    return tags


# Generated community posts, caption plus hashtags, never exceed this length.
POST_MAX_CHARACTERS = 700


def _check_post_copy(result, transcript):
    """Return ``(post, None)`` when the copy passes, otherwise ``(None, reason)``."""
    if not isinstance(result, dict) or not isinstance(result.get("caption"), str):
        return None, "the response had no caption"
    caption = result["caption"].strip()
    caption = re.sub(r"(?im)^\s*(?:caption|post)\s*[:：]\s*", "", caption)
    caption = re.sub(r"#[\w\u0600-\u06ff]+", "", caption)
    caption = re.sub(r"[ \t]{2,}", " ", caption).strip()
    if re.search(r"\bspeaker\b", caption, flags=re.IGNORECASE):
        return None, "the caption used the word 'speaker'"
    if not 60 <= len(caption) <= POST_MAX_CHARACTERS:
        return None, (
            f"the caption was {len(caption)} characters long "
            f"(needs 60-{POST_MAX_CHARACTERS}, hashtags included)"
        )
    words = _post_words(caption)
    if len(words) < 10:
        return None, f"the caption had {len(words)} words (needs at least 10)"
    if len(_sentences(caption)) < 2:
        return None, "the caption was a single sentence (needs 2-4 sentences)"
    tags = _normalize_post_hashtags(result.get("hashtags"), transcript)
    if not 5 <= len(tags) <= 10:
        return None, (
            f"only {len(tags)} hashtag(s) were distinct, specific, and grounded in words from "
            "this clip's transcript (needs 5-10)"
        )
    # The whole post (caption, blank line, hashtags) is capped. Slightly long
    # posts drop their last hashtags (keeping at least 5) before a retry.
    while len(tags) > 5 and len(caption) + 2 + len(" ".join(tags)) > POST_MAX_CHARACTERS:
        tags.pop()
    post = caption + "\n\n" + " ".join(tags)
    if len(post) > POST_MAX_CHARACTERS:
        return None, (
            f"the whole post was {len(post)} characters long with its hashtags "
            f"(must be at most {POST_MAX_CHARACTERS}); shorten the caption"
        )
    return post, None


def _validated_post_copy(result, transcript):
    return _check_post_copy(result, transcript)[0]


def _post_hook(text):
    """The most engaging of the first few transcript sentences (clip title/hook).

    It is the speaker's own sentence, so the word "hook" is kept as spoken
    (it used to be removed, turning "off the hook" into "off the").
    """
    sentences = _sentences(str(text).strip())
    return max(sentences[:5] or [str(text).strip()], key=_engagement_score)[:180].strip()


def _request_openai_post(
    messages,
    schema,
    progress_cb=None,
    schema_name="clip_social_post",
    progress_message="ChatGPT is writing the post text",
    max_output_tokens=800,
    reasoning_effort="low",
    timeout=90,
    job="posts",
):
    if progress_cb:
        progress_cb("render", 0, progress_message)
    return chatgpt.request(
        job, messages, schema, schema_name, max_output_tokens, reasoning_effort, timeout
    )


def _post_text(text, language, video_title="", clip_context="", progress_cb=None):
    """Generate and validate a clip-specific, transcript-grounded post with OpenAI."""
    source = str(text).strip()
    if not source:
        raise RuntimeError("This clip has no transcript text for social post generation.")
    schema = {
        "type": "object",
        "properties": {
            "caption": {"type": "string"},
            "hashtags": {
                "type": "array",
                "items": {"type": "string"},
                "minItems": 5,
                "maxItems": 10,
            },
        },
        "required": ["caption", "hashtags"],
        "additionalProperties": False,
    }
    messages = [
        {
            "role": "system",
            "content": (
                "Write the Instagram caption for a short clip from a talk at a mosque. Write it the way a "
                "thoughtful person from that community would type it to people they know: plain, warm and "
                "direct, in everyday words. It must not read like marketing or like AI wrote it.\n"
                "How to write it:\n"
                "- Make one point, the most specific one in the transcript. Leave the rest out instead of "
                "listing everything that was covered. Also leave out side remarks and 'even if' or "
                "'even without' asides, unless the point would be wrong without them.\n"
                "- Open with that point or with a concrete detail from the transcript, not with a "
                "question or a general statement about life.\n"
                "- Use the transcript's own plain or striking words where they fit, but do not report "
                "what someone said or describe the talk or clip.\n"
                "- Write two sentences. Add a third only if the point needs it. Join closely related "
                "thoughts instead of starting sentence after sentence with 'That' or 'This'. Use "
                "contractions if the language has them.\n"
                "- Speak as one of the community, with 'we' and 'our'. Only when the transcript itself "
                "urges people to act, say 'we should', not 'we can'. Otherwise state the point without "
                "'we should'. Do not make something sound like a duty or a religious ruling when the "
                "transcript does not.\n"
                "- If the transcript mainly tells a story, tell its best moment: name who was there, as "
                "the transcript names them, and say what happened. Do not add a lesson or advice that "
                "the transcript does not give.\n"
                "- Stop when the point is made. End on a statement, such as one that ties the point to "
                "the clip's main idea. Ask a question only if the "
                "transcript itself asks it, and never more than one.\n"
                "Avoid what gives AI writing away: a question, then a lesson, then another question; "
                "'let's', 'let us', 'together', 'as a community', 'take a moment', 'ask yourself', "
                "'imagine' and 'remember' as ready-made openings or endings; 'it's not about X, it's "
                "about Y'; lists of three or more (naming the people in a story is fine); dashes and semicolons; emojis; and grand words such "
                "as journey, embrace, foster, meaningful, powerful, transform or navigate. In other "
                "languages, avoid the same habits.\n"
                "This post has the right style. Match its tone and length, never its topic, wording "
                "or sentence pattern: "
                "We should speak up for the rights of parents and students and have a say in what our "
                "children are taught. That's one way we go from being a population to being a "
                "community.\n"
                "Rules that always apply: Use the transcript as the factual basis, and use the title "
                "and clip context only to clarify it. Match the transcript's dominant language and "
                "subject. Preserve its meaning, terminology, and uncertainty. Never pretend to a "
                "personal experience. Never "
                "invent facts, names, quotes, citations, rulings, promises, or claims. Never use the exact "
                "word speaker anywhere in the caption or hashtags. Return 5-10 relevant, specific, distinct "
                "hashtags in the same language, grounded in this clip. Do not add generic reach tags or "
                "unrelated hashtags. Prefer 5 or 6 simple ones of one or two words, such as #Schools and "
                "#Curriculums instead of #SchoolCurriculums, and let one name the clip's main idea, "
                "such as #PopulationsToCommunities. Build every hashtag from words that actually appear in the "
                "transcript. End each caption sentence with a period, question mark, or exclamation "
                f"mark. The whole post, caption plus hashtags, must be at most {POST_MAX_CHARACTERS} "
                "characters. Return only the requested JSON object."
            ),
        },
        {
            "role": "user",
            "content": json.dumps(
                {
                    "language": str(language or "auto-detect")[:80],
                    "video_title": str(video_title)[:240],
                    "clip_context": str(clip_context)[:500],
                    "transcript": source[:6500],
                },
                ensure_ascii=False,
            ),
        },
    ]
    # Generation is not deterministic, so one rejected answer is retried once,
    # telling ChatGPT exactly which quality check it missed.
    reason = None
    for _attempt in range(2):
        attempt_messages = messages
        if reason:
            attempt_messages = messages + [
                {
                    "role": "user",
                    "content": (
                        f"Your previous answer was rejected because {reason}. Return a corrected "
                        "JSON object that fixes this and follows every rule above."
                    ),
                }
            ]
        result = _request_openai_post(attempt_messages, schema, progress_cb=progress_cb)
        post, reason = _check_post_copy(result, source)
        if post:
            return _post_hook(source), post
    raise chatgpt.ChatGPTError(
        f"ChatGPT's post text did not pass the checks twice: {reason}. "
        "To try again: More, then Write post text."
    )


def _caption_png(text, path, width=864, height=360):
    import arabic_reshaper
    from bidi.algorithm import get_display
    from PIL import Image, ImageDraw, ImageFont

    candidates = [
        Path(r"C:\Windows\Fonts\segoeuib.ttf"),
        Path(r"C:\Windows\Fonts\arialbd.ttf"),
        Path(r"C:\Windows\Fonts\segoeui.ttf"),
    ]
    font_path = next((item for item in candidates if item.exists()), None)
    safe_width = width - 112
    words = text.split()

    def measure(value, font):
        visual = get_display(arabic_reshaper.reshape(value))
        bounds = draw.textbbox((0, 0), visual, font=font, stroke_width=4)
        return bounds[2] - bounds[0]

    def wrap(font):
        result, current = [], ""
        for word in words:
            trial = (current + " " + word).strip()
            if current and measure(trial, font) > safe_width:
                result.append(current)
                current = word
            else:
                current = trial
        if current:
            result.append(current)
        return result

    # Same fixed size as libass captions (caption_styles.CAPTION_FONT_SIZE),
    # never shrunk for long cues: a cue has at most 7 words, so it wraps onto
    # more lines instead. Until 2.8.14 long cues dropped to 30 px type.
    draw = ImageDraw.Draw(Image.new("RGBA", (1, 1)))
    try:
        font = caption_styles._measuring_font("Segoe UI", caption_styles.CAPTION_FONT_SIZE)
    except Exception:
        font = ImageFont.truetype(str(font_path), 76) if font_path else ImageFont.load_default()
    lines = wrap(font)

    line_height = max(42, int((font.getbbox("Ag")[3] - font.getbbox("Ag")[1]) * 1.32))
    # Room for every line of the fixed-size text (was capped at 480 px).
    height = max(height, len(lines) * line_height + 40)
    image = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    y = (height - len(lines) * line_height) // 2
    for index, line in enumerate(lines):
        visual = get_display(arabic_reshaper.reshape(line))
        draw.text(
            (width // 2, y + index * line_height + 3),
            visual,
            font=font,
            fill=(0, 0, 0, 220),
            anchor="mt",
            align="center",
            stroke_width=8,
            stroke_fill=(0, 0, 0, 220),
        )
        draw.text(
            (width // 2, y + index * line_height),
            visual,
            font=font,
            fill=(255, 255, 255, 255),
            anchor="mt",
            align="center",
            stroke_width=4,
            stroke_fill=(10, 12, 18, 245),
        )
    image.save(path)


def _write_clip_srt(entries, start, end, path):
    blocks = []
    for index, entry in enumerate(entries, 1):
        left, right = max(start, entry["start"]), min(end, entry["end"])
        if right <= left:
            continue
        blocks.append(
            f"{len(blocks) + 1}\n{_srt_timestamp(left - start)} --> "
            f"{_srt_timestamp(right - start)}\n{entry['text']}"
        )
    Path(path).write_text("\n\n".join(blocks) + "\n", encoding="utf-8")


def _resolve_caption_overlaps(entries, minimum_display=0.08):
    """Make caption cues sequential so two caption images never cover each other."""
    resolved = []
    for item in sorted(entries, key=lambda cue: (cue["start"], cue["end"])):
        cue = dict(item)
        cue["start"] = float(cue["start"])
        cue["end"] = float(cue["end"])
        if cue["end"] <= cue["start"]:
            continue
        if not resolved:
            resolved.append(cue)
            continue

        previous = resolved[-1]
        if cue["start"] <= previous["start"] + 0.001:
            combined = (previous["text"].rstrip() + " " + cue["text"].lstrip()).strip()
            if len(combined.split()) <= 7:
                previous["text"] = combined
                previous["end"] = max(previous["end"], cue["end"])
            else:
                cue["start"] = max(previous["end"], previous["start"] + minimum_display)
                cue["end"] = max(cue["end"], cue["start"] + minimum_display)
                resolved.append(cue)
            continue

        if cue["start"] < previous["end"]:
            original_end = previous["end"]
            previous["end"] = cue["start"]
            if previous["end"] - previous["start"] < minimum_display:
                combined = (previous["text"].rstrip() + " " + cue["text"].lstrip()).strip()
                if len(combined.split()) <= 7:
                    previous["text"] = combined
                    previous["end"] = max(original_end, cue["end"])
                else:
                    previous["end"] = max(cue["start"], previous["start"] + minimum_display)
                    cue["start"] = previous["end"]
                    cue["end"] = max(cue["end"], cue["start"] + minimum_display)
                    resolved.append(cue)
                continue
        resolved.append(cue)
    return resolved


def _srt_timestamp(seconds):
    milliseconds = max(0, int(round(seconds * 1000)))
    hours, milliseconds = divmod(milliseconds, 3_600_000)
    minutes, milliseconds = divmod(milliseconds, 60_000)
    secs, milliseconds = divmod(milliseconds, 1000)
    return f"{hours:02}:{minutes:02}:{secs:02},{milliseconds:03}"


# Burned-in caption style (1080x1920 canvas). Text sits in the lower area,
# bottom edge at y=1536, 20% from the bottom (caption_styles.CAPTION_BOTTOM_Y),
# never reaching the speaker's face, inside a 752 px safe width,
# clear of the Reel's side buttons and description.
CAPTION_ASS_NAME = "captions.ass"
CAPTION_STYLE = {
    # Font, size, outline and shadow come from caption_styles: every style is
    # sized so its letters are CAPTION_X_HEIGHT (40 px) tall (2.8.14).
    "side_margin": 164,
}


@lru_cache(maxsize=4)
def _ffmpeg_has_libass(ffmpeg):
    """True when this FFmpeg build has the libass ``subtitles`` filter."""
    try:
        result = subprocess.run(
            [ffmpeg, "-hide_banner", "-filters"],
            capture_output=True,
            text=True,
            timeout=30,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        return bool(re.search(r"\bsubtitles\b", result.stdout or ""))
    except Exception:
        return False


def _libass_filter():
    """``subtitles`` filter for the ASS file in FFmpeg's working folder."""
    fonts = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts"
    escaped = str(fonts).replace("\\", "/").replace(":", "\\:").replace("'", "")
    return f"subtitles={CAPTION_ASS_NAME}:fontsdir='{escaped}'"


def _ass_text(text):
    """Caption text as literal ASS: braces and backslashes would be read as tags."""
    return str(text).replace("\\", "\u2216").replace("{", "(").replace("}", ")")


def _pysubs_color(hex_color, alpha=0):
    import pysubs2

    value = hex_color.lstrip("#")
    return pysubs2.Color(int(value[0:2], 16), int(value[2:4], 16), int(value[4:6], 16), alpha)


def _write_caption_ass(cues, clip_start, path, style=None):
    """Write clip-relative cues as an ASS file in this clip's caption style.

    ``style`` is a :class:`caption_styles.CaptionStyle`; ``None`` keeps the
    original white-on-dark-outline look.
    """
    import pysubs2

    style = style or caption_styles.classic_style()
    side_margin = CAPTION_STYLE["side_margin"]
    subs = pysubs2.SSAFile()
    subs.info.update({"PlayResX": "1080", "PlayResY": "1920", "WrapStyle": "0"})
    box = style.look == "box"
    subs.styles["Default"] = pysubs2.SSAStyle(
        fontname=style.fontname,
        fontsize=style.fontsize,
        bold=style.bold,
        primarycolor=_pysubs_color(style.text_color),
        # Box captions: plain text here; the rectangle is a separate drawn
        # layer (caption_styles._box_layout). libass's BorderStyle 3 boxed each
        # glyph and gave a ragged outline, so it is never used.
        outlinecolor=_pysubs_color(style.outline_color),
        backcolor=_pysubs_color(style.shadow_color, style.shadow_alpha),
        outline=0 if box else style.outline,
        shadow=0 if box else style.shadow,
        borderstyle=1,
        alignment=pysubs2.Alignment.MIDDLE_CENTER,
        marginl=side_margin,
        marginr=side_margin,
    )
    for cue in cues:
        first = max(0.0, float(cue["start"]) - clip_start)
        last = max(first + 0.04, float(cue["end"]) - clip_start)
        for layer, event_start, event_end, text in caption_styles.cue_events(
            style, _ass_text(cue["text"]), int(round(first * 1000)), int(round(last * 1000))
        ):
            subs.append(pysubs2.SSAEvent(start=event_start, end=event_end, layer=layer, text=text))
    subs.save(str(path), encoding="utf-8")


@lru_cache(maxsize=4)
def _has_working_nvenc(ffmpeg):
    """Use NVIDIA's fast hardware encoder only when this FFmpeg can run it."""
    try:
        encoders = subprocess.run(
            [ffmpeg, "-hide_banner", "-encoders"],
            capture_output=True,
            text=True,
            timeout=30,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        if "h264_nvenc" not in (encoders.stdout or ""):
            return False
        probe = subprocess.run(
            [
                ffmpeg,
                "-hide_banner",
                "-loglevel",
                "error",
                "-f",
                "lavfi",
                "-i",
                "color=c=black:s=128x128:d=0.1",
                "-frames:v",
                "1",
                "-c:v",
                "h264_nvenc",
                "-f",
                "null",
                "-",
            ],
            capture_output=True,
            text=True,
            timeout=30,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        return probe.returncode == 0
    except Exception:
        return False


def _speaker_center_x(ffmpeg, video_path, start, end, progress_cb=None):
    """Horizontal centre (0-1) of the dominant face, for the 9:16 crop."""
    return _speaker_face(ffmpeg, video_path, start, end, progress_cb)[0]


def _speaker_face(ffmpeg, video_path, start, end, progress_cb=None):
    """``(center_x, face_bottom)`` of the dominant face from a few fast FFmpeg samples.

    ``center_x`` is 0-1 across the source frame. ``face_bottom`` is the bottom
    of the face (chin) as a share of the frame height, or ``None`` without a
    face. The 9:16 crop keeps the full height, so it is also the share of the
    1920 px clip height; captions must stay below it (2.8.19).
    """
    try:
        import cv2
        import numpy as np

        detector = cv2.CascadeClassifier(
            str(Path(cv2.data.haarcascades) / "haarcascade_frontalface_default.xml")
        )
        # OpenCV random seeks can decode from the start of a long/VFR source
        # repeatedly. FFmpeg's input seek is much faster and each sample is
        # bounded, so the trim UI cannot sit silently for a long time here.
        sample_count = min(4, max(3, int((end - start) / 18)))
        centers, bottoms = [], []
        for sample in range(sample_count):
            timestamp = start + (end - start) * (sample + 0.5) / sample_count
            try:
                result = subprocess.run(
                    [
                        ffmpeg,
                        "-hide_banner",
                        "-loglevel",
                        "error",
                        "-ss",
                        f"{timestamp:.3f}",
                        "-i",
                        str(video_path),
                        "-frames:v",
                        "1",
                        "-vf",
                        "scale=640:-2",
                        "-f",
                        "image2pipe",
                        "-vcodec",
                        "mjpeg",
                        "pipe:1",
                    ],
                    capture_output=True,
                    timeout=8,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                )
                frame = (
                    cv2.imdecode(np.frombuffer(result.stdout, dtype=np.uint8), cv2.IMREAD_COLOR)
                    if result.returncode == 0 and result.stdout
                    else None
                )
            except (subprocess.TimeoutExpired, OSError):
                frame = None
            if progress_cb:
                progress_cb((sample + 1) / sample_count)
            if frame is None:
                continue
            gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
            faces = detector.detectMultiScale(
                gray, scaleFactor=1.1, minNeighbors=5, minSize=(32, 32)
            )
            if len(faces):
                x, y, width, height = max(faces, key=lambda rect: rect[2] * rect[3])
                centers.append((x + width / 2) / frame.shape[1])
                bottoms.append((y + height) / frame.shape[0])
        if centers:
            centers.sort()
            # The lowest the face came in any sample: the speaker leans and nods.
            return max(0.05, min(0.95, centers[len(centers) // 2])), max(bottoms)
        return 0.5, None
    except Exception:
        return 0.5, None


# Stitched clips (2.9.0). Each join gets a short audio fade so it does not
# click, and every second part is framed this much closer: the usual way an
# editor hides a jump cut on one speaker.
JOIN_FADE_SECONDS = 0.04
JOIN_PUNCH_IN = 1.08
# After each part but the last, the clip runs on up to this long so the
# speaker finishes the word (Whisper often times a word's end early).
JOIN_BUFFER_SECONDS = 0.35


def clip_timeline(window):
    """The clip's parts as ``[{"start", "end"}]`` source seconds.

    A continuous clip is one part from ``start`` to ``end``; a stitched clip
    (2.9.0) has its own ``segments``.
    """
    segments = window.get("segments") or []
    parts = [
        {"start": float(part["start"]), "end": float(part["end"])}
        for part in segments
        if float(part["end"]) > float(part["start"])
    ]
    return parts or [{"start": float(window["start"]), "end": float(window["end"])}]


def timeline_duration(parts):
    return sum(part["end"] - part["start"] for part in parts)


def talk_parts(clip):
    """The parts of the talk a clip was made of, without the opening line in
    front and with the shortened pauses closed again (2.11.0)."""
    joined = []
    for part in pacing.split_opening(clip_timeline(clip))[1]:
        if joined and pacing.is_shortened_pause(joined[-1], part, clip.get("pauses_cut")):
            joined[-1]["end"] = part["end"]
        else:
            joined.append(dict(part))
    return joined


def captions_on_timeline(cues, parts):
    """``cues_on_timeline`` for a clip with an opening line or shortened pauses.

    The opening line has its own cues (``"opening"``). A cue with a shortened
    pause inside it stays one cue.
    """
    opening, body = pacing.split_opening(parts)
    moved, offset, latest = [], 0.0, None
    for number, part in enumerate(parts):
        for index, cue in enumerate(cues):
            if bool(cue.get("opening")) != (number < len(opening)):
                continue
            left = max(float(cue["start"]), part["start"])
            right = min(float(cue["end"]), part["end"])
            if right - left <= 0.01:
                continue
            start = round(left - part["start"] + offset, 3)
            end = round(right - part["start"] + offset, 3)
            if latest == index and start - moved[-1]["end"] < 0.05:
                moved[-1]["end"] = end
                continue
            moved.append(
                {**{k: v for k, v in cue.items() if k != "opening"}, "start": start, "end": end}
            )
            latest = index
        offset += part["end"] - part["start"]
    return moved


def cues_on_timeline(cues, parts):
    """Source-time caption cues moved onto the joined clip's own timeline.

    A cue keeps only what overlaps a kept part; the time cut out between
    parts disappears, so the captions stay on the words heard.
    """
    moved, offset = [], 0.0
    for part in parts:
        for cue in cues:
            left = max(float(cue["start"]), part["start"])
            right = min(float(cue["end"]), part["end"])
            if right - left > 0.01:
                moved.append(
                    {
                        **cue,
                        "start": round(left - part["start"] + offset, 3),
                        "end": round(right - part["start"] + offset, 3),
                    }
                )
        offset += part["end"] - part["start"]
    return moved


def trim_timeline(parts, left, right):
    """The source parts that remain after trimming the joined clip to ``left..right`` s."""
    trimmed, offset = [], 0.0
    for part in parts:
        length = part["end"] - part["start"]
        keep_from = max(left, offset)
        keep_to = min(right, offset + length)
        if keep_to - keep_from > 0.01:
            trimmed.append(
                {
                    "start": round(part["start"] + keep_from - offset, 3),
                    "end": round(part["start"] + keep_to - offset, 3),
                }
            )
        offset += length
    return trimmed


def trimmed_clip(clip, left, right):
    """A copy of ``clip`` with its source range trimmed to ``left..right`` s
    of the rendered clip. A stitched clip keeps the parts that remain."""
    updated = dict(clip)
    if clip.get("segments"):
        parts = trim_timeline(clip_timeline(clip), left, right)
        updated["start"] = pacing.split_opening(parts)[1][0]["start"]
        updated["end"] = parts[-1]["end"]
        if len(parts) > 1:
            updated["segments"] = parts
        else:
            updated.pop("segments", None)
    else:
        original_start = float(clip["start"])
        updated["start"] = original_start + left
        updated["end"] = original_start + right
    updated["duration"] = right - left
    updated["caption_review"] = []
    return updated


def words_on_clip(clip):
    """The words of the talk in the clip's own seconds, from the project's files."""
    if not clip.get("source_video"):
        return []
    parts = clip_timeline(clip)
    return cues_on_timeline(saved_speech(clip["source_video"], clip)["words"], parts)


# A trim is moved to the quietest place this close to the edge of a word.
WORD_EDGE_SECONDS = 0.08


def whole_word_ranges(clip, ranges, words):
    """``ranges`` without edges inside a word (2.12.1).

    An edge in a word moves to that word's nearer end, and from there to the
    quietest place close by. The clip's own start and end stay.
    """
    duration = clip_output_duration(clip)
    parts = clip_timeline(clip)

    def quietest(moment):
        """``moment`` moved a little, to where the sound is lowest."""
        passed = 0.0
        for part in parts:
            length = part["end"] - part["start"]
            if passed <= moment < passed + length:
                place = part["start"] + moment - passed
                near = {
                    "start": max(part["start"], place - WORD_EDGE_SECONDS),
                    "end": min(part["end"], place + WORD_EDGE_SECONDS),
                }
                try:
                    from imageio_ffmpeg import get_ffmpeg_exe

                    levels = effects._levels(get_ffmpeg_exe(), clip["source_video"], near)
                except (OSError, subprocess.SubprocessError, ImportError):
                    return moment
                if levels is None:
                    return moment
                return near["start"] + (int(levels.argmin()) + 0.5) * 0.02 - part["start"] + passed
            passed += length
        return moment

    def edge(moment):
        if moment < 0.05 or moment > duration - 0.05:
            return moment
        for word in words:
            if word["start"] + 0.02 < moment < word["end"] - 0.02:
                nearer = min((word["start"], word["end"]), key=lambda end: abs(end - moment))
                return round(min(duration, max(0.0, quietest(nearer))), 3)
        return moment

    moved, before = [], 0.0
    for left, right in ranges:
        new = max(before, edge(left)), edge(right)
        # A part that would be gone stays as it was chosen.
        new = new if new[1] - new[0] > 0.1 else (left, right)
        moved.append(new)
        before = new[1]
    return moved


def cut_clip(clip, ranges):
    """A copy of ``clip`` that plays only ``ranges`` (its own seconds, in order).

    One range is a trim. More make it a stitched clip, like the ones ChatGPT
    stitches, so later edits and renders treat it the same (2.9.57).
    """
    if len(ranges) == 1:
        updated = trimmed_clip(clip, *ranges[0])
    else:
        timeline, parts = clip_timeline(clip), []
        for left, right in ranges:
            for part in trim_timeline(timeline, left, right):
                if parts and abs(part["start"] - parts[-1]["end"]) < 0.002:
                    parts[-1]["end"] = part["end"]
                else:
                    parts.append(part)
        body = pacing.split_opening(parts)[1]
        updated = {**clip, "start": body[0]["start"], "end": body[-1]["end"]}
        updated["segments"] = parts if len(parts) > 1 else []
        updated["duration"] = timeline_duration(parts)
        updated["caption_review"] = []
    # Saved as an empty list, so an earlier list is really replaced.
    updated.setdefault("segments", [])
    return updated


def clip_output_duration(clip):
    """Length of the rendered clip in seconds (the parts added up when stitched)."""
    if clip.get("segments"):
        return timeline_duration(clip_timeline(clip))
    return max(0.0, float(clip.get("end", 0)) - float(clip.get("start", 0)))


def _has_audio_stream(ffmpeg, source):
    try:
        probe = subprocess.run(
            [ffmpeg, "-hide_banner", "-i", os.path.abspath(source)],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=30,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except (OSError, subprocess.SubprocessError):
        return True
    return "Audio:" in (probe.stderr or "")


def _vertical_crop(speaker_x, zoom=1.0):
    """FFmpeg crop to 9:16 around the speaker, ``zoom`` times closer, top kept."""
    divisor = f"/{zoom:.4f}" if zoom != 1.0 else ""
    return (
        f"crop=w='trunc(ih*9/16{divisor}/2)*2':h='trunc(ih{divisor}/2)*2':"
        f"x='max(0,min(iw-ow,{speaker_x:.5f}*iw-ow/2))':y=0,"
        "scale=1080:1920,setsar=1"
    )


def _closer_parts(parts, cuts):
    """Which parts get the closer framing when there are no zooms.

    Every second one. A join that only shortens a pause (2.11.0) changes the
    framing when the last change was a few seconds ago, not more often.
    """
    closer, held = [False], parts[0]["end"] - parts[0]["start"]
    for before, part in zip(parts, parts[1:]):
        change = held >= 4.0 or not pacing.is_shortened_pause(before, part, cuts)
        closer.append(closer[-1] != change)
        held = part["end"] - part["start"] + (0.0 if change else held)
    return closer


def stitch_filters(
    parts, speaker_x, with_audio, origin, zooms=None, opening=0, cuts=None, join_zoom=True
):
    """``filter_complex`` lines that cut each part and join them.

    ``origin`` is the source time the input was opened at (``-ss``). Returns
    ``(lines, video_label, audio_label)``; the labels name the joined streams.
    With ``zooms`` the zooms on key lines set the framing of every part, joins
    included, instead of the closer framing of every second part (2.10.0).
    The first ``opening`` parts come from inputs 1, 2 …, each opened at its own
    start: read from the main input, everything before them would have to wait
    in memory. ``cuts`` are the shortened pauses (2.11.0). Without
    ``join_zoom`` every part keeps the normal framing (2.12.0).
    """
    lines, inputs, passed = [], [], 0.0
    closer = _closer_parts(parts, cuts)
    for number, part in enumerate(parts):
        source = number + 1 if number < opening else 0
        opened = part["start"] if number < opening else origin
        start = max(0.0, part["start"] - opened)
        end = max(start, part["end"] - opened)
        zoom = JOIN_PUNCH_IN if join_zoom and closer[number] else 1.0
        cut = f"[{source}:v]trim=start={start:.3f}:end={end:.3f},setpts=PTS-STARTPTS"
        if zooms:
            length = part["end"] - part["start"]
            near = effects.stretches_in_part(zooms["shown"], passed, length)
            centres = effects.stretches_in_part(zooms.get("normal") or [], passed, length)
            passed += length
            lines.append(f"{cut}[part{number}]")
            lines += effects.zoom_filters(
                f"part{number}",
                f"v{number}",
                speaker_x,
                zooms["level"],
                near,
                number,
                centres,
            )
        else:
            lines.append(f"{cut},{_vertical_crop(speaker_x, zoom)}[v{number}]")
        inputs.append(f"[v{number}]")
        if with_audio:
            length = end - start
            fade = min(JOIN_FADE_SECONDS, length / 4)
            lines.append(
                f"[{source}:a]atrim=start={start:.3f}:end={end:.3f},asetpts=PTS-STARTPTS,"
                f"afade=t=in:st=0:d={fade:.3f},"
                f"afade=t=out:st={max(0.0, length - fade):.3f}:d={fade:.3f}[a{number}]"
            )
            inputs.append(f"[a{number}]")
    lines.append(
        "".join(inputs)
        + f"concat=n={len(parts)}:v=1:a={1 if with_audio else 0}[joined_v]"
        + ("[joined_a]" if with_audio else "")
    )
    return lines, "joined_v", "joined_a" if with_audio else None


def _source_picture(ffmpeg, source):
    """``(height in pixels or None, pictures per second)`` of the source video."""
    try:
        probe = subprocess.run(
            [ffmpeg, "-hide_banner", "-i", os.path.abspath(source)],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=30,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except (OSError, subprocess.SubprocessError):
        return None, 30.0
    size = re.search(r"Video:.*?\b\d{2,5}x(\d{2,5})\b", probe.stderr or "")
    rate = re.search(r"Video:.*?\b(\d+(?:\.\d+)?) fps", probe.stderr or "")
    fps = float(rate.group(1)) if rate else 30.0
    # "29.97" and "23.98" are short for 30000/1001 and 24000/1001.
    fps = round(fps) * 1000 / 1001 if abs(fps - round(fps) * 1000 / 1001) < 0.006 else fps
    return (int(size.group(1)) if size else None), (fps if fps > 1 else 30.0)


def units_in_parts(units, parts):
    """The thought units said inside the clip's parts."""
    return [
        unit
        for unit in units or []
        if any(
            float(unit["start"]) >= part["start"] - 0.2 and float(unit["end"]) <= part["end"] + 0.2
            for part in parts
        )
    ]


def _said_in(clip):
    """Where a clip's sentences may be: a sentence can go on over a shortened pause."""
    return [*clip_timeline(clip), *talk_parts(clip)]


def saved_speech(video_path, clip):
    """The clip's ``{"units", "words"}``, from the project's own files."""
    parts = clip_timeline(clip)
    folder = Path(video_path).parent
    try:
        transcript = json.loads((folder / "transcript.json").read_text(encoding="utf-8"))
        words = _caption_words(transcript.get("segments", []))
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return {"units": [], "words": []}
    try:
        # Made with the pauses heard in the sound, so better than a new split.
        units = json.loads((folder / "thought_units.json").read_text(encoding="utf-8"))["units"]
    except (OSError, ValueError, KeyError, TypeError):
        units = units_as_entries(build_thought_units(transcript))
    return {"units": units_in_parts(units, _said_in(clip)), "words": words_in_parts(words, parts)}


def words_in_parts(words, parts):
    return [
        word
        for word in words
        if any(word["end"] > part["start"] and word["start"] < part["end"] for part in parts)
    ]


def _faces_on_clip(window, parts):
    """The tracked face with ``start`` in clip seconds."""
    track = window.get("face_track") or []
    return cues_on_timeline(
        [{**face, "start": face["t"], "end": face["t"] + 0.1} for face in track], parts
    )


def _keeps_zoom_plan(wanted, parts):
    """True when the saved zooms still fit the clip."""
    fits = wanted.get("parts") == parts and not wanted.get("slow")
    return fits and ("shown" in wanted or "closer" in wanted)


def _plan_zooms(ffmpeg, source, window, parts):
    """The zooms on key lines for one render (2.10.0), or ``None``.

    Returns the plan: ``shown`` are the closer stretches in clip seconds and
    ``normal`` the ones between them, each with the speaker centred. It
    is saved in ``window`` and made again only when the clip's parts have
    changed, or when it is one with the slow zooms that 2.11.0 had.
    """
    wanted = window.get("zooms") or {}
    if not wanted.get("on"):
        return None
    keep = _keeps_zoom_plan(wanted, parts)
    if keep and "shown" in wanted:
        plan = dict(wanted)
    elif keep:
        # Saved by 2.10.0, in seconds of the talk.
        plan = {**wanted, "shown": cues_on_timeline(wanted["closer"], parts)}
    else:
        level = effects.zoom_level(_source_picture(ffmpeg, source)[0])
        faces, closer, normal = _faces_on_clip(window, parts), [], []
        units, words = window.get("units") or [], window.get("words") or []
        if level > 1.0:
            spoken = effects.spoken_lines(units, words)
            values = effects.line_strengths([line["text"] for line in spoken])
            lines = [{**line, "strength": value} for line, value in zip(spoken, values)]
            said = [
                (line["start"], line["end"], line["strength"])
                for line in cues_on_timeline(lines, parts)
            ]
            speaker_x = window["speaker_center_x"]

            def strength(a, b):
                overlaps = (max(0.0, min(b, end) - max(a, start)) * value for start, end, value in said)
                return sum(overlaps) / max(0.1, b - a)

            def framing(a, b):
                return effects.best_framing(faces, a, b, level, speaker_x)

            joins, shortened, passed = [], [], 0.0
            for part, after in zip(parts, parts[1:]):
                passed += part["end"] - part["start"]
                pause = pacing.is_shortened_pause(part, after, window.get("pauses_cut"))
                (shortened if pause else joins).append(round(passed, 3))
            moments, inside = effects.cut_moments(ffmpeg, source, units, words, parts)
            duration = round(timeline_duration(parts), 3)
            closer = effects.plan_zooms(
                duration, moments, joins, strength, framing, inside, shortened
            )
            normal = effects.normal_stretches(closer, joins, duration, faces, speaker_x)
        plan = {
            "on": True,
            "parts": parts,
            "level": level,
            "shown": closer,
            "normal": normal,
            "plan": effects.PLAN,
        }
    window["zooms"] = plan
    return plan if plan["shown"] or plan.get("normal") else None


def has_zooms(clip):
    return bool((clip.get("zooms") or {}).get("on"))


# What the zooms and the pace save with a clip.
ZOOM_FIELDS = ("zooms", "face_track", "pauses_cut")


def _render_one(
    ffmpeg,
    source,
    window,
    entries,
    output,
    poster,
    sidecar_srt,
    language,
    progress_cb=None,
    speaker_x=None,
    caption_style_seed=None,
    cues_on_clip_time=False,
    avoid_style_seeds=(),
):
    """Render one captioned 9:16 clip.

    ``caption_style_seed`` picks the caption look: ``None`` draws a new random
    style (or the classic one when random styles are off). The seed used and
    a style summary are stored on ``window``. A new random style never repeats
    the palette or main caption color of ``avoid_style_seeds`` (2.9.8): the
    clip's earlier renders, or the clips rendered just before it.

    ``entries`` are caption cues in source seconds, or in the clip's own
    seconds with ``cues_on_clip_time`` (re-renders from the clip's .srt). A
    window with ``segments`` is a stitched clip (2.9.0): its parts are cut
    and joined, and the captions follow the joined timeline.

    ``window["zooms"]`` asks for the zooms on key lines (2.10.0). A window
    without it, like a clip made earlier, is rendered as before.
    """
    start, end = window["start"], window["end"]
    parts = clip_timeline(window)
    stitched = len(parts) > 1
    opening, body = pacing.split_opening(parts)
    if not cues_on_clip_time:
        paced = opening or window.get("pauses_cut")
        entries = (captions_on_timeline if paced else cues_on_timeline)(entries, parts)
    if caption_style_seed is None:
        caption_style_seed = (
            caption_styles.new_seed(avoid=list(avoid_style_seeds or ()))
            if random_caption_styles_enabled()
            else caption_styles.CLASSIC_SEED
        )
    caption_style = caption_styles.generate_style(caption_style_seed)
    # A clip that keeps its look also keeps the words that are coloured (2.15.0).
    caption_style.key_words = 1 if window.get("old_key_words") else 2
    window["caption_style_seed"] = caption_style.seed
    window["caption_style"] = caption_style.summary()
    duration = max(1, timeline_duration(parts))
    # Enforce the seven-word cap on each cue without regrouping across cues.
    entries = _resolve_caption_overlaps(limit_cue_words(entries, max_words=7))
    progress_floor = [0.0]

    def report_progress(fraction):
        fraction = max(progress_floor[0], min(1.0, fraction))
        progress_floor[0] = fraction
        if progress_cb:
            progress_cb(fraction)

    report_progress(0.01)
    face_bottom = window.get("speaker_face_bottom")
    if has_zooms(window):
        wanted = window["zooms"]
        older = wanted.get("plan") != effects.PLAN and not _keeps_zoom_plan(wanted, parts)
        if window.get("face_track") is None or older:
            window["face_track"] = effects.track_faces(
                ffmpeg, source, talk_parts(window), lambda fraction: report_progress(0.01 + 0.11 * fraction)
            )
        usual = sorted(face["x"] for face in window["face_track"])
        if usual:
            speaker_x = usual[len(usual) // 2] if speaker_x is None else speaker_x
            if face_bottom is None:
                face_bottom = max(face["bottom"] for face in window["face_track"])
    if speaker_x is None or face_bottom is None:
        detected_x, face_bottom = _speaker_face(
            ffmpeg, source, start, end, lambda fraction: report_progress(0.01 + 0.13 * fraction)
        )
        # Re-renders keep the exact crop chosen for the original clip; clips
        # saved before 2.8.19 only lack the face position, found here once.
        speaker_x = detected_x if speaker_x is None else speaker_x
    speaker_x = max(0.05, min(0.95, float(speaker_x)))
    window["speaker_center_x"] = speaker_x
    window["speaker_face_bottom"] = face_bottom
    report_progress(0.14)
    # From here on every time is on the clip's own timeline (0 = first frame).
    _write_clip_srt(entries, 0.0, duration, sidecar_srt)
    report_progress(0.17)
    cues = [item for item in entries if item["end"] > 0 and item["start"] < duration]
    zooms = _plan_zooms(ffmpeg, source, window, parts)
    # The Zoom effect box is unticked: no zoom at all, at the joins neither.
    join_zoom = (window.get("zooms") or {}).get("on") is not False
    if zooms and face_bottom is not None:
        face_bottom = min(1.0, max([face_bottom, *(item["chin"] for item in zooms["shown"])]))
    elif stitched and join_zoom and face_bottom is not None:
        # Every second part is framed closer from the top, so the face
        # reaches lower there; captions stay below it in every part.
        face_bottom = min(1.0, face_bottom * JOIN_PUNCH_IN)
    # Captions sit 20% from the bottom and grow upward, at most two lines; a
    # caption that would be longer or reach the speaker's face is split into
    # shorter ones over the same time.
    max_lines = caption_styles.max_caption_lines(
        caption_style, face_bottom * 1920 if face_bottom is not None else None
    )
    cues = caption_styles.split_cues_to_fit(cues, caption_style, max_lines)
    # No full stop at the end of a burned-in caption (user decision, 2.8.21).
    # Only the burned text changes; the clip's .srt keeps Whisper's punctuation.
    cues = [
        {**cue, "text": caption_styles.without_end_dots(cue["text"])}
        for cue in cues
        if caption_styles.without_end_dots(cue["text"])
    ]
    window["caption_max_lines"] = max_lines
    if caption_styles.caption_covers_face(
        caption_style, face_bottom * 1920 if face_bottom is not None else None
    ):
        # The speaker is framed so low that even one line reaches the face.
        reason = "captions may cover the speaker's mouth (speaker framed very low)"
        window["needs_review"] = True
        window["review_reasons"] = [*window.get("review_reasons", []), reason]
    # Caption images go to a short temporary folder and FFmpeg runs there with
    # bare PNG names. That keeps the command line under Windows' 32,767-character
    # limit and the working folder under the ~258-character limit Windows sets for
    # a process's current directory; the clip's own folder can be far longer.
    assets = Path(tempfile.mkdtemp(prefix="mwn-captions-"))
    try:
        args = [
            ffmpeg,
            "-hide_banner",
            "-loglevel",
            "error",
            "-y",
            "-ss",
            f"{start:.3f}",
            "-i",
            os.path.abspath(source),
        ]
        for part in opening:
            length = part["end"] - part["start"] + 0.5
            args += ["-ss", f"{part['start']:.3f}", "-t", f"{length:.3f}"]
            args += ["-i", os.path.abspath(source)]
        cue_meta = []
        use_libass = _ffmpeg_has_libass(ffmpeg)
        if use_libass:
            # One ASS file rendered by libass (HarfBuzz/FriBidi shaping) instead
            # of one PNG input per cue; mixed Arabic/English lines stay in order.
            _write_caption_ass(cues, 0.0, assets / CAPTION_ASS_NAME, caption_style)
            report_progress(0.34)
        for number, cue in enumerate([] if use_libass else cues):
            caption = assets / f"caption_{number:04}.png"
            _caption_png(cue["text"], caption)
            # The drawn text, not the transparent image, ends at the caption
            # line 20% from the bottom; taller captions grow upward.
            from PIL import Image

            try:
                with Image.open(caption) as picture:
                    text_bottom = (picture.getbbox() or (0, 0, 0, picture.height))[3]
            except OSError:
                text_bottom = 340  # the 360 px default image, text centred
            caption_top = max(0, caption_styles.CAPTION_BOTTOM_Y - text_bottom)
            cue_start = max(0, cue["start"])
            cue_end = min(duration, cue["end"])
            cue_duration = max(0.04, cue_end - cue_start)
            # Give each still caption input only its own cue interval. Previously
            # every PNG was looped for the entire clip and gated by a filter
            # expression, making long multi-caption filter graphs unnecessarily
            # expensive on laptop CPUs.
            args.extend(
                [
                    "-itsoffset",
                    f"{cue_start:.3f}",
                    "-loop",
                    "1",
                    "-framerate",
                    "30",
                    "-t",
                    f"{cue_duration:.3f}",
                    "-i",
                    caption.name,
                ]
            )
            cue_meta.append((cue_start, cue_end, caption_top))
            report_progress(0.17 + 0.17 * (number + 1) / max(1, len(cues)))

        captions_filter = f",{_libass_filter()}" if use_libass else ""
        audio_map = "0:a?"
        if stitched:
            with_audio = _has_audio_stream(ffmpeg, source)
            filters, video_label, audio_label = stitch_filters(
                parts, speaker_x, with_audio, origin=float(start), zooms=zooms,
                opening=len(opening), cuts=window.get("pauses_cut"), join_zoom=join_zoom,
            )  # fmt: skip
            filters.append(f"[{video_label}]null{captions_filter}[base]")
            audio_map = f"[{audio_label}]" if audio_label else ""
        elif zooms:
            near, centres = (
                effects.stretches_in_part(zooms.get(kind) or [], 0.0, timeline_duration(parts))
                for kind in ("shown", "normal")
            )
            filters = effects.zoom_filters(
                "0:v", "framed", speaker_x, zooms["level"], near, centres=centres
            )
            filters.append(f"[framed]null{captions_filter}[base]")
        else:
            filters = [f"[0:v]{_vertical_crop(speaker_x)}{captions_filter}[base]"]
        previous = "base"
        for number, (_cue_start, _cue_end, caption_top) in enumerate(cue_meta):
            next_label = f"cap{number}"
            # Keep captions centered in an 80%-width safe area, with the text
            # ending at the same line as libass captions (CAPTION_BOTTOM_Y).
            filters.append(
                f"[{previous}][{number + 1 + len(opening)}:v]overlay=108:{caption_top}:"
                f"eof_action=pass:repeatlast=0[{next_label}]"
            )
            previous = next_label
        filters.append(f"[{previous}]format=yuv420p[vout]")
        use_nvenc = _has_working_nvenc(ffmpeg)
        report_progress(0.38)
        if use_nvenc:
            video_encoding = [
                "-c:v",
                "h264_nvenc",
                "-preset",
                "p4",
                "-rc",
                "vbr",
                "-cq",
                "19",
                "-b:v",
                "0",
            ]
        else:
            video_encoding = [
                "-c:v",
                "libx264",
                "-preset",
                "ultrafast",
                "-crf",
                "18",
                "-threads",
                "4",
            ]
        args.extend(
            [
                "-filter_complex",
                ";".join(filters),
                "-map",
                "[vout]",
            ]
            + (["-map", audio_map] if audio_map else [])
            + [
                # This is an output limit: trim the original source to the
                # selected excerpt, regardless of the full video's duration.
                "-t",
                f"{duration:.3f}",
            ]
            + video_encoding
            + [
                "-pix_fmt",
                "yuv420p",
                "-c:a",
                "aac",
                "-b:a",
                "128k",
                "-movflags",
                "+faststart",
                "-progress",
                "pipe:1",
                "-stats_period",
                "1",
                os.path.abspath(output),
            ]
        )
        timeout = max(900, int(duration * 40))
        with tempfile.TemporaryFile(mode="w+t", encoding="utf-8", errors="replace") as error_log:
            proc = subprocess.Popen(
                args,
                cwd=str(assets),
                stdout=subprocess.PIPE,
                stderr=error_log,
                text=True,
                encoding="utf-8",
                errors="replace",
                bufsize=1,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            report_progress(0.40)
            latest = [0.0]

            def read_progress():
                for line in proc.stdout:
                    if line.startswith(("out_time_us=", "out_time_ms=")):
                        try:
                            latest[0] = min(1.0, int(line.split("=", 1)[1]) / 1_000_000 / duration)
                        except (ValueError, ZeroDivisionError):
                            pass

            reader = threading.Thread(target=read_progress, daemon=True)
            reader.start()
            started = time.monotonic()
            last_reported = -1
            while proc.poll() is None:
                if time.monotonic() - started > timeout:
                    proc.kill()
                    proc.wait()
                    raise RuntimeError(f"Rendering exceeded the {timeout // 60}-minute time limit.")
                pct = int(latest[0] * 100)
                if pct != last_reported:
                    report_progress(0.40 + 0.58 * latest[0])
                    last_reported = pct
                time.sleep(0.4)
            reader.join(timeout=2)
            if proc.returncode == 0:
                report_progress(0.99)
            if proc.returncode:
                error_log.seek(0)
                raise RuntimeError(
                    (error_log.read() or "FFmpeg could not render this clip.")[-1200:]
                )
    finally:
        shutil.rmtree(assets, ignore_errors=True)

    poster_result = subprocess.run(
        [
            ffmpeg,
            "-hide_banner",
            "-loglevel",
            "error",
            "-y",
            "-ss",
            "1",
            "-i",
            str(output),
            "-frames:v",
            "1",
            "-vf",
            "scale=360:640",
            str(poster),
        ],
        capture_output=True,
        text=True,
        timeout=60,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    if poster_result.returncode:
        poster = None
    report_progress(1.0)
    return poster


def rerender_clip(
    video_path, clip, edited_srt_text, language="en", progress_cb=None, new_style=None
):
    """Update a saved clip from edited clip-relative SRT cues.

    ``new_style`` (2.9.15, the Edit clip checkbox): ``True`` draws a new random
    caption look, ``False`` keeps the clip's current look (clips saved before
    looks were recorded keep the classic look), and ``None`` follows the
    "Random caption styles" setting as before.

    The clip gets the zooms on key lines unless ``clip["zooms"]["on"]`` is
    ``False``, so also one made before them (2.11.3). Zooms saved with it
    (``ZOOM_FIELDS``) are used again; a new look also gets the zooms of 2.12.0.
    """
    from imageio_ffmpeg import get_ffmpeg_exe

    clip_path = Path(clip["path"])
    start, end = float(clip["start"]), float(clip["end"])
    srt_path = Path(clip["srt"])
    if progress_cb:
        progress_cb(0.05)
    temp_srt = srt_path.with_name(srt_path.stem + ".working.srt")
    temp_srt.write_text(edited_srt_text.strip() + "\n", encoding="utf-8")
    try:
        relative = read_srt(temp_srt)
    finally:
        temp_srt.unlink(missing_ok=True)
    # The edited cues stay on the clip's own timeline: a stitched clip has no
    # single offset back to the source (2.9.0).
    duration = clip_output_duration(clip)
    entries = []
    for item in relative:
        cue_start = max(0.0, item["start"])
        cue_end = min(duration, item["end"])
        if cue_end > cue_start:
            entries.append({"start": cue_start, "end": cue_end, "text": item["text"]})
    window = {
        "start": start,
        "end": end,
        "duration": duration,
        **({"segments": clip["segments"]} if clip.get("segments") else {}),
        # The saved face position keeps captions below the speaker's face
        # without detecting it again (missing for clips made before 2.8.19).
        "speaker_face_bottom": clip.get("speaker_face_bottom"),
        **{field: clip[field] for field in ZOOM_FIELDS if clip.get(field) is not None},
    }
    window["zooms"] = {"on": True, **(window.get("zooms") or {})}
    if new_style is False and (clip.get("caption_style") or {}).get("key_words", 1) < 2:
        window["old_key_words"] = True
    if new_style and window["zooms"].get("plan") != effects.PLAN:
        window["zooms"] = {"on": window["zooms"]["on"]}
    window.update(saved_speech(video_path, window))
    poster = (
        Path(clip["poster"])
        if clip.get("poster")
        else clip_path.with_name(clip_path.stem + " poster.png")
    )

    def render_progress(fraction):
        if progress_cb:
            progress_cb(0.05 + min(1.0, fraction) * 0.95)

    # Render into working files and replace the saved clip, poster, and SRT only
    # after FFmpeg succeeds, so a failed re-render leaves the existing clip intact.
    working_video = clip_path.with_name(clip_path.stem + ".rerender-working.mp4")
    working_poster = poster.with_name(poster.stem + ".rerender-working.png")
    working_srt = srt_path.with_name(srt_path.stem + ".rerender-working.srt")
    working_captions = working_video.parent / (working_video.stem + "_captions")

    def render():
        return _render_one(
            get_ffmpeg_exe(),
            video_path,
            window,
            entries,
            working_video,
            working_poster,
            working_srt,
            language,
            render_progress,
            speaker_x=clip.get("speaker_center_x"),
            # A new look never repeats the palette or main color of this
            # clip's recent renders (2.9.8); the seed is saved below.
            caption_style_seed=(
                str(clip.get("caption_style_seed") or caption_styles.CLASSIC_SEED)
                if new_style is False
                else caption_styles.new_seed(avoid=_style_history(clip))
                if new_style
                else None  # the "Random caption styles" setting decides
            ),
            cues_on_clip_time=True,
            avoid_style_seeds=_style_history(clip),
        )

    try:
        try:
            result = render()
        except Exception:
            if not has_zooms(window):
                raise
            # An edit is never lost to the zooms: it is saved without them.
            window["zooms"] = {"on": False}
            result = render()
        if working_video.exists():
            os.replace(working_video, clip_path)
            # The new file has only the speaker's sound; the caller mixes again.
            audio_mix.forget_speech(clip_path)
        if working_srt.exists():
            os.replace(working_srt, srt_path)
        if result and Path(result).exists():
            os.replace(result, poster)
            result = poster
    finally:
        for temporary in (working_video, working_poster, working_srt):
            try:
                temporary.unlink(missing_ok=True)
            except OSError:
                pass
        shutil.rmtree(working_captions, ignore_errors=True)
    clip["poster"] = str(result) if result else ""
    clip["speaker_center_x"] = window["speaker_center_x"]
    clip["speaker_face_bottom"] = window.get("speaker_face_bottom")
    for field in ZOOM_FIELDS:
        if field in window:
            clip[field] = window[field]
    if window.get("caption_style_seed"):
        history = _style_history(clip)
        clip["caption_style_seed"] = window["caption_style_seed"]
        clip["caption_style"] = window.get("caption_style", {})
        if not history or history[-1] != window["caption_style_seed"]:
            # A kept look is already the newest entry: not added twice.
            history.append(window["caption_style_seed"])
        clip["caption_style_history"] = history[-STYLE_HISTORY_LENGTH:]
    if progress_cb:
        progress_cb(1.0)
    return clip


# How many of a clip's recent caption looks a re-render avoids (2.9.8).
STYLE_HISTORY_LENGTH = 4
# A new clip's caption look differs from this many clips rendered before it.
RUN_STYLE_SPREAD = 6


def _style_history(clip):
    """Seeds of the clip's recent caption looks, oldest first, newest last."""
    history = [
        str(seed)
        for seed in clip.get("caption_style_history") or []
        if seed and str(seed) != caption_styles.CLASSIC_SEED
    ]
    current = clip.get("caption_style_seed")
    if current and str(current) != caption_styles.CLASSIC_SEED and (
        not history or history[-1] != str(current)
    ):
        history.append(str(current))
    return history[-STYLE_HISTORY_LENGTH:]


def _cut_filters(ranges, audio_input):
    """FFmpeg filters that keep ``ranges`` of a finished clip and join them."""
    lines, inputs = [], ""
    for number, (left, right) in enumerate(ranges):
        fade = min(JOIN_FADE_SECONDS, (right - left) / 4)
        lines.append(
            f"[0:v]trim=start={left:.3f}:end={right:.3f},setpts=PTS-STARTPTS[v{number}]"
        )
        inputs += f"[v{number}]"
        if audio_input is not None:
            lines.append(
                f"[{audio_input}:a]atrim=start={left:.3f}:end={right:.3f},asetpts=PTS-STARTPTS,"
                f"afade=t=in:st=0:d={fade:.3f},"
                f"afade=t=out:st={right - left - fade:.3f}:d={fade:.3f}[a{number}]"
            )
            inputs += f"[a{number}]"
    with_audio = audio_input is not None
    lines.append(
        f"{inputs}concat=n={len(ranges)}:v=1:a={int(with_audio)}[v]" + ("[a]" * with_audio)
    )
    return ";".join(lines)


def trim_rendered_clip(
    clip,
    trim_start,
    trim_end,
    progress_cb=None,
    cancel_event=None,
    process_cb=None,
    ranges=None,
):
    """Trim the already-captioned 9:16 clip, preserving its framing and captions.

    With more than one of ``ranges`` (2.9.57) the parts between them are cut
    out too. The result has only the speaker's sound, without a nasheed.
    """
    if progress_cb:
        progress_cb(0.01)
    from imageio_ffmpeg import get_ffmpeg_exe

    clip_path = Path(clip["path"])
    ranges = [(float(left), float(right)) for left, right in ranges or [(trim_start, trim_end)]]
    duration = sum(right - left for left, right in ranges)
    if ranges[0][0] < 0 or duration < 1:
        raise ValueError("Choose a trim range that is at least one second long.")
    ffmpeg = get_ffmpeg_exe()
    speech = audio_mix.speech_source(clip_path)
    own_sound = speech == clip_path
    seek = ["-ss", f"{ranges[0][0]:.3f}"] if len(ranges) == 1 else []
    if len(ranges) == 1:
        chosen = ["-map", "0:v:0", "-map", "0:a?" if own_sound else "1:a:0"]
    else:
        audio_input = 1 if not own_sound else 0 if _has_audio_stream(ffmpeg, clip_path) else None
        chosen = ["-filter_complex", _cut_filters(ranges, audio_input), "-map", "[v]"]
        chosen += ["-map", "[a]"] if audio_input is not None else []
    temp_video = clip_path.with_name(clip_path.stem + ".trim-working.mp4")
    poster = (
        Path(clip["poster"])
        if clip.get("poster")
        else clip_path.with_name(clip_path.stem + " poster.png")
    )
    temp_poster = poster.with_name(poster.stem + ".trim-working.png")
    active_process = [None]

    def set_process(proc):
        active_process[0] = proc
        if process_cb:
            process_cb(proc)

    def stop_if_cancelled(proc=None):
        if cancel_event is None or not cancel_event.is_set():
            return
        proc = proc or active_process[0]
        if proc is not None and proc.poll() is None:
            try:
                proc.terminate()
                proc.wait(timeout=1.5)
            except Exception:
                try:
                    proc.kill()
                    proc.wait(timeout=1.5)
                except Exception:
                    pass
        raise InterruptedError("Trim cancelled.")

    try:
        stop_if_cancelled()
        args = [
            ffmpeg,
            "-hide_banner",
            "-loglevel",
            "error",
            "-y",
            *seek,
            "-i",
            str(clip_path),
            *([] if own_sound else [*seek, "-i", str(speech)]),
            "-t",
            f"{duration:.3f}",
            *chosen,
            "-c:v",
            "libx264",
            "-preset",
            "ultrafast",
            "-crf",
            "18",
            "-threads",
            "4",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            "-b:a",
            "128k",
            "-movflags",
            "+faststart",
            "-progress",
            "pipe:1",
            "-stats_period",
            "0.5",
            str(temp_video),
        ]
        with tempfile.TemporaryFile(mode="w+t", encoding="utf-8", errors="replace") as error_log:
            proc = subprocess.Popen(
                args,
                stdout=subprocess.PIPE,
                stderr=error_log,
                text=True,
                encoding="utf-8",
                errors="replace",
                bufsize=1,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            set_process(proc)
            latest = [0.0]

            def read_progress():
                for line in proc.stdout:
                    if line.startswith(("out_time_us=", "out_time_ms=")):
                        try:
                            latest[0] = min(1.0, int(line.split("=", 1)[1]) / 1_000_000 / duration)
                            if progress_cb:
                                progress_cb(0.02 + 0.88 * latest[0])
                        except (ValueError, ZeroDivisionError):
                            pass

            reader = threading.Thread(target=read_progress, daemon=True)
            reader.start()
            # Wait inside the error-log context so FFmpeg's message can still be
            # read on failure, and always wait even without a progress callback.
            if progress_cb:
                progress_cb(0.02)
            started = time.monotonic()
            timeout = max(180, int(duration * 20))
            while proc.poll() is None:
                stop_if_cancelled(proc)
                if time.monotonic() - started > timeout:
                    proc.kill()
                    proc.wait()
                    raise RuntimeError(f"Trimming exceeded the {timeout // 60}-minute time limit.")
                time.sleep(0.2)
            reader.join(timeout=2)
            set_process(None)
            stop_if_cancelled()
            if proc.returncode:
                error_log.seek(0)
                raise RuntimeError((error_log.read() or "FFmpeg could not trim this clip.")[-1200:])

        poster_proc = subprocess.Popen(
            [
                ffmpeg,
                "-hide_banner",
                "-loglevel",
                "error",
                "-y",
                "-ss",
                "1",
                "-i",
                str(temp_video),
                "-frames:v",
                "1",
                "-vf",
                "scale=360:640",
                str(temp_poster),
            ],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        set_process(poster_proc)
        poster_started = time.monotonic()
        while poster_proc.poll() is None:
            stop_if_cancelled(poster_proc)
            if time.monotonic() - poster_started > 60:
                poster_proc.kill()
                poster_proc.wait()
                raise RuntimeError("Creating the clip preview image timed out.")
            time.sleep(0.15)
        set_process(None)
        stop_if_cancelled()
        if poster_proc.returncode:
            detail = poster_proc.stderr.read().decode("utf-8", "replace")[-600:]
            raise RuntimeError(detail or "Could not refresh the clip preview image.")

        os.replace(temp_video, clip_path)
        audio_mix.forget_speech(clip_path)
        if temp_poster.exists():
            os.replace(temp_poster, poster)
            clip["poster"] = str(poster)
        if progress_cb:
            progress_cb(1.0)
        return clip
    finally:
        set_process(None)
        for temporary in (temp_video, temp_poster):
            try:
                temporary.unlink(missing_ok=True)
            except OSError:
                pass


# The clip runs on after its last word, so the speaker finishes saying it
# (Whisper often times a word's end early). The user asked for 3 s
# (2026-11-25). Measured on the 10 saved talks, the speaker starts the next
# sentence 0.5-1.1 s (median) after a clean ending, and only 6 of about 550
# endings have 3 s of silence. So the buffer stops just before speech resumes,
# found from the audio silence after the last word: the last word always
# finishes and no word of the next sentence plays.
END_BUFFER_SECONDS = 3.0
# Speech is taken as resuming this long before a silence ends.
END_BUFFER_MARGIN = 0.05
# The silence after a last word starts this close to Whisper's end time.
END_SILENCE_BEFORE = 0.3
END_SILENCE_AFTER = 1.5


def end_buffer_seconds(speech_end, pauses, next_speech_start=None, max_buffer=END_BUFFER_SECONDS):
    """Seconds the clip may run on after ``speech_end``, at most ``max_buffer``.

    ``pauses`` are the audio silences ``(start, end)`` from
    ``detect_audio_pauses``. The first silence that starts within
    ``END_SILENCE_BEFORE`` before to ``END_SILENCE_AFTER`` after the last word
    marks where the speaker resumes. Without one, the next word's Whisper start
    is used; at the end of the talk the full buffer applies.
    """
    speech_end = float(speech_end)
    silence = next(
        (
            (float(start), float(end))
            for start, end in sorted(pauses or [])
            if speech_end - END_SILENCE_BEFORE <= float(start) <= speech_end + END_SILENCE_AFTER
            and float(end) > speech_end
        ),
        None,
    )
    if silence:
        resume = silence[1]
    elif next_speech_start is not None:
        resume = float(next_speech_start)
    else:
        resume = speech_end + max_buffer + END_BUFFER_MARGIN
    padded = min(speech_end + max_buffer, resume - END_BUFFER_MARGIN)
    return round(max(0.0, padded - speech_end), 3)


def add_end_buffer(window, entries, pauses):
    """Lengthen a chosen clip by its end buffer; ``speech_end`` keeps the last word's end."""
    speech_end = float(window["end"])
    # The unit after the clip; its Whisper start is the fallback when the
    # audio shows no silence after the last word.
    next_start = next(
        (float(entry["start"]) for entry in entries if float(entry["start"]) >= speech_end - 0.002),
        None,
    )
    buffer = end_buffer_seconds(speech_end, pauses, next_start)
    window["speech_end"] = speech_end
    window["end_buffer"] = buffer
    window["end"] = round(speech_end + buffer, 3)
    window["duration"] = window["end"] - float(window["start"])
    if window.get("segments"):
        # A stitched clip: each part but the last runs on briefly so its last
        # word finishes, stopping before the speaker resumes; the last part
        # gets the full end buffer (2.9.0).
        parts = [dict(part) for part in window["segments"]]
        for part in parts[:-1]:
            part_end = float(part["end"])
            following = next(
                (float(e["start"]) for e in entries if float(e["start"]) >= part_end - 0.002),
                None,
            )
            part["speech_end"] = part_end
            part["end"] = round(
                part_end + end_buffer_seconds(part_end, pauses, following, JOIN_BUFFER_SECONDS),
                3,
            )
        parts[-1]["speech_end"] = speech_end
        parts[-1]["end"] = window["end"]
        window["segments"] = parts
        window["duration"] = timeline_duration(clip_timeline(window))
    return window


def set_edges(window, entries, pauses, max_seconds, next_clip=None):
    """Start a chosen clip on a strong line and finish it on the point (2.13.0).

    ``clip_edges`` decides; the clip stays as it was chosen when nothing there
    fits, or when anything goes wrong. ``next_clip`` is where the clip after
    it begins, in source seconds.
    """
    from . import clip_edges

    try:
        parts = [dict(part) for part in window.get("segments") or []] or [
            {"start": float(window["start"]), "end": float(window["end"])}
        ]

        def unit_at(field, moment):
            number = min(range(len(entries)), key=lambda n: abs(float(entries[n][field]) - moment))
            return number if abs(float(entries[number][field]) - moment) < 0.05 else None

        first, first_end = unit_at("start", parts[0]["start"]), unit_at("end", parts[0]["end"])
        last_start, last = unit_at("start", parts[-1]["start"]), unit_at("end", parts[-1]["end"])
        if None in (first, first_end, last_start, last):
            return window
        others = timeline_duration(parts) - (parts[-1]["end"] - parts[-1]["start"])
        new_last = clip_edges.finish_on_point(
            entries,
            last_start,
            last,
            pauses,
            max_seconds - timeline_duration(parts),
            float("inf") if next_clip is None else next_clip,
            others,
        )
        if len(parts) == 1:
            first_end = new_last
        new_first = first
        # The name put in the captions belongs to the "he" the clip opens with.
        if not window.get("context_label"):
            others = timeline_duration(parts) - (parts[0]["end"] - parts[0]["start"])
            new_first = clip_edges.start_on_strong_line(entries, first, first_end, pauses, others)
        if (new_first, new_last) == (first, last):
            return window
        parts[-1]["end"] = float(entries[new_last]["end"])
        parts[0]["start"] = float(entries[new_first]["start"])
        text = " ".join(
            str(entry["text"])
            for part in parts
            for entry in entries
            if part["start"] - 0.01 <= float(entry["start"]) and float(entry["end"]) <= part["end"] + 0.01
        )
        checked = {
            **window.get("boundary_validation", {}),
            "start_unit_id": entries[new_first].get("unit_id", new_first),
            "end_unit_id": entries[new_last].get("unit_id", new_last),
            "start_confidence": entries[new_first].get("start_confidence"),
            "end_confidence": entries[new_last].get("end_confidence"),
        }
    except Exception as exc:
        print(f"[clip_engine] The clip keeps its first and last line: {exc}")
        return window
    if window.get("segments"):
        window["segments"][0]["start"] = parts[0]["start"]
        window["segments"][-1]["end"] = parts[-1]["end"]
    window.update(
        start=parts[0]["start"],
        end=parts[-1]["end"],
        duration=timeline_duration(parts),
        text=text,
        boundary_validation=checked,
    )
    return window


def cut_repeats(window, entries, words, pauses, segments=()):
    """Leave out a line the speaker said twice in a row (2.15.0, ``pacing.repeated_lines``).

    The clip becomes one with several parts, like a stitched clip, so its
    captions and zooms follow by themselves. Anything unexpected keeps the
    clip whole.
    """
    from . import clip_edges

    try:
        parts = clip_timeline(window)
        said, units = words_in_parts(words, parts), units_in_parts(entries, parts)
        cuts = pacing.repeated_lines(parts, said, units, pauses)
        saved = sum(cut["end"] - cut["start"] for cut in cuts)
        if not cuts or timeline_duration(parts) - saved < clip_edges.LEAST_SECONDS:
            return window
        kept = pacing.without_pauses(parts, [(cut["start"], cut["end"]) for cut in cuts])
        text = window["text"]
        for cut in cuts:
            text = text.replace(f"{cut['text']} {cut['again']}", cut["again"], 1)
        pacing.move_words_to_sound(segments, cuts)
    except Exception as exc:
        print(f"[clip_engine] The clip keeps its repeated lines: {exc}")
        return window
    window.update(
        segments=kept,
        duration=timeline_duration(kept),
        text=text,
        repeats_cut=[cut["text"] for cut in cuts],
    )
    return window


def set_pace(window, entries, words, pauses):
    """End a chosen clip on a finished sentence and add its end buffer; choose
    its opening line and the pauses to shorten (2.11.0).

    Always done where the clip allows it, and never a reason to leave a clip
    out: one without a strong line, a long pause or a clean ending is made as
    it is, and so is one where something here goes wrong. The parts are
    changed by ``apply_pace``, after the captions are made from the speech as
    it was said.
    """
    chosen = {**window, "segments": [dict(part) for part in window.get("segments") or []]}
    try:
        return _set_pace(window, entries, words, pauses)
    except Exception:
        window.clear()
        window.update(chosen)
        if not chosen["segments"]:
            window.pop("segments")
        return add_end_buffer(window, entries, pauses)


def _set_pace(window, entries, words, pauses):
    parts = clip_timeline(window)
    speech_end = pacing.clean_speech_end(parts[-1]["start"], parts[-1]["end"], words, pauses)
    window["end"] = speech_end
    if window.get("segments"):
        window["segments"] = [*window["segments"][:-1], {**window["segments"][-1], "end": speech_end}]
    add_end_buffer(window, entries, pauses)
    end = pacing.shorter_tail(window["speech_end"], window["end"], pauses)
    window["end_buffer"] = round(end - window["speech_end"], 3)
    window["end"] = end
    if window.get("segments"):
        window["segments"][-1]["end"] = end
    parts = clip_timeline(window)
    window["duration"] = timeline_duration(parts)
    said, units = words_in_parts(words, parts), units_in_parts(entries, parts)
    lines = pacing.opening_lines(parts, units, said, pauses, str(window.get("hook") or ""))
    cuts = pacing.long_pauses(parts, pauses, said, units)
    window["opening_line"] = lines[0] if lines else None
    window["pauses_cut"] = cuts
    return window


def without_pace(window):
    """The same clip without its opening line and with its pauses as they were.

    ``None`` when it has neither. Used when such a clip could not be rendered.
    """
    if "plain" not in window:
        return None
    cues = window["caption_entries"]
    front = sum(bool(cue.get("opening")) for cue in cues)
    dropped = ("plain", "segments", "opening_line", "pauses_cut", "zooms")
    return {
        **{key: value for key, value in window.items() if key not in dropped},
        **window["plain"],
        "zooms": {"on": has_zooms(window)},
        "caption_entries": cues[front:],
        "caption_review": [n - front for n in window["caption_review"] if n > front],
    }


def apply_pace(window, fps):
    """Put the opening line in front and leave out the long pauses."""
    line, cuts = window.get("opening_line"), window.get("pauses_cut") or []
    if not line and not cuts:
        return window
    window["plain"] = {
        key: window[key] for key in ("start", "end", "duration", "segments") if key in window
    }
    parts = pacing.without_pauses(clip_timeline(window), cuts)
    if line:
        front = [{"start": line["start"], "end": line["end"]}]
        parts = pacing.without_pauses(front, cuts) + parts
    parts = pacing.on_frames(parts, fps)
    body = pacing.split_opening(parts)[1]
    window["segments"] = parts
    window["start"], window["end"] = body[0]["start"], body[-1]["end"]
    window["duration"] = timeline_duration(parts)
    return window


def hold_last_caption(cues, clip_end):
    """Keep the last caption on screen until the clip ends (over the end buffer)."""
    if not cues:
        return cues
    held = [dict(cue) for cue in cues]
    if float(held[-1]["end"]) < clip_end:
        held[-1]["end"] = clip_end
    return held


# A pause is audio this many dB below the recording's average loudness. A
# fixed level does not work: the saved talks average between -21 and -32 dB.
PAUSE_BELOW_MEAN_DB = 12.0
PAUSE_MIN_SECONDS = 0.25
_SILENCE_START = re.compile(r"silence_start: (-?[0-9.]+)")
_SILENCE_END = re.compile(r"silence_end: (-?[0-9.]+)")
_MEAN_VOLUME = re.compile(r"mean_volume: (-?[0-9.]+) dB")


def detect_audio_pauses(media_path, timeout=180):
    """Silences in the recording as ``[(start, end), ...]`` seconds.

    Whisper often times words back to back, hiding the speaker's pauses (one
    talk had 40 pauses in its word timings but 267 in the audio). Two quick
    FFmpeg passes (about a second each for a 10-minute talk): the average
    loudness, then silence detection relative to it. Any failure returns an
    empty list, and thought units then use the word timings alone.
    """
    try:
        from imageio_ffmpeg import get_ffmpeg_exe

        source = Path(media_path)
        if not source.is_file():
            return []
        ffmpeg = get_ffmpeg_exe()
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        common = [ffmpeg, "-hide_banner", "-nostats", "-i", str(source), "-vn"]
        loudness = subprocess.run(
            common + ["-af", "volumedetect", "-f", "null", "-"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            creationflags=flags,
        )
        mean = _MEAN_VOLUME.search(loudness.stderr or "")
        if not mean:
            return []
        threshold = max(-70.0, min(-15.0, float(mean.group(1)) - PAUSE_BELOW_MEAN_DB))
        detected = subprocess.run(
            common
            + [
                "-af",
                f"silencedetect=noise={threshold:.1f}dB:d={PAUSE_MIN_SECONDS}",
                "-f",
                "null",
                "-",
            ],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            creationflags=flags,
        )
        pauses, started = [], None
        for line in (detected.stderr or "").splitlines():
            start_match = _SILENCE_START.search(line)
            if start_match:
                started = max(0.0, float(start_match.group(1)))
                continue
            end_match = _SILENCE_END.search(line)
            if end_match and started is not None:
                pauses.append((started, float(end_match.group(1))))
                started = None
        return pauses
    except (OSError, ValueError, subprocess.SubprocessError):
        return []


def create_instagram_clips(
    video_path,
    srt_path,
    output_dir,
    title,
    video_id,
    allow_longer=False,
    language="en",
    progress_cb=None,
    transcript_json_path=None,
    clips_ready_cb=None,
    existing_clips=None,
    covers_dir=None,
):
    """Rank semantic transcript excerpts and render 9:16 MP4 clips locally.

    New projects pass Whisper's structured transcript JSON. The SRT fallback is
    retained only so older saved projects remain renderable.

    ``existing_clips`` (2.9.5) are the project's clips, which are all kept:
    ChatGPT is told about them, a new clip that mostly repeats one is not
    rendered, and new clips get the next free "Instagram Reel NN" numbers.
    Only the new clips are returned.

    ``clips_ready_cb`` is no longer called (2.9.6): it opened the gallery
    while post copy was still being written, and no post copy is written here
    any more, so the clips are ready when this returns.
    """
    existing_clips = [clip for clip in existing_clips or [] if isinstance(clip, dict)]
    existing_spans = [span for clip in existing_clips for span in _clip_spans(clip)]
    from imageio_ffmpeg import get_ffmpeg_exe

    entries = []
    caption_segments = []
    story_map_path = None
    audio_pauses = []
    if transcript_json_path and Path(transcript_json_path).is_file():
        payload = json.loads(Path(transcript_json_path).read_text(encoding="utf-8"))
        caption_segments = payload.get("segments", [])
        if progress_cb:
            progress_cb("analysis", 18, "Finding pauses in the audio")
        audio_pauses = detect_audio_pauses(video_path)
        units = build_thought_units(payload, audio_pauses=audio_pauses)
        entries = units_as_entries(units)
        thought_path = Path(transcript_json_path).with_name("thought_units.json")
        thought_path.write_text(
            json.dumps(
                {
                    "schema_version": 1,
                    "boundary_engine_version": BOUNDARY_ENGINE_VERSION,
                    "units": entries,
                },
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )
        # The stories ChatGPT found, next to the units their IDs refer to.
        story_map_path = thought_path.with_name("story_map.json")
        if progress_cb:
            progress_cb("analysis", 20, "Splitting the talk into complete thoughts")
    else:
        entries = read_srt(Path(srt_path), progress_cb)
        caption_segments = entries
    if not entries:
        raise RuntimeError("The source transcript has no timed speech units to analyze.")
    timings = {}
    analysis_started = time.monotonic()
    cache_path = Path(srt_path).with_suffix(".highlights.json")
    windows = _choose_windows(
        entries, allow_longer, progress_cb, cache_path, story_map_path, existing_spans
    )
    timings["semantic_analysis"] = round(time.monotonic() - analysis_started, 1)
    if existing_spans:
        found = len(windows)
        windows = [window for window in windows if not repeats_existing_clip(window, existing_spans)]
        if not windows:
            raise RuntimeError(
                f"No new clips: the {found} clip{'s' if found != 1 else ''} found this time "
                f"repeat moments this project already has. All {len(existing_clips)} existing "
                "clips were kept."
                if found
                else "No new clip passed the content checks this time. All "
                f"{len(existing_clips)} existing clips were kept."
            )
    if not windows:
        total_duration = entries[-1]["end"] - entries[0]["start"]
        if total_duration < 30:
            raise RuntimeError(
                "The transcript is shorter than 30 seconds, so it cannot make a clip."
            )
        max_seconds = clip_length_limit(allow_longer)
        raise RuntimeError(
            f"No complete 25-{max_seconds} second story or story beat passed the content checks "
            "and scored 60% or higher. The reasons for each candidate are in the project's "
            "highlights file. Try the longer-clip option or another video."
        )
    folder = Path(output_dir) / _clean_name(title) / _clean_name(video_id)
    folder.mkdir(parents=True, exist_ok=True)
    # New clips are numbered after every clip, file and cover already there.
    first_number = next_clip_number(folder, existing_clips, covers_dir)
    spoken_words = _caption_words(caption_segments)
    starts = sorted(float(window["start"]) for window in windows)
    for window in windows:
        following = next((s for s in starts if s >= float(window["end"]) - 0.3), None)
        set_edges(window, entries, audio_pauses, clip_length_limit(allow_longer), following)
        cut_repeats(window, entries, spoken_words, audio_pauses, caption_segments)
        set_pace(window, entries, spoken_words, audio_pauses)
    all_caption_entries = []
    window_caption_indices = []
    for window in windows:
        indexes = []
        # Captions cover the speech only (up to the last word), so no word of
        # the next sentence is captioned; the last cue is then held over the
        # end buffer.
        # A stitched clip is captioned part by part, so no word that was cut
        # out is captioned.
        ranges = [
            (float(part["start"]), float(part.get("speech_end", part["end"])))
            for part in window.get("segments") or []
        ] or [(window["start"], window["speech_end"])]
        for range_start, range_end in ranges:
            for cue in caption_cues_for_range(
                caption_segments, range_start, range_end, max_words=7
            ):
                indexes.append(len(all_caption_entries))
                all_caption_entries.append(cue)
        line = window.get("opening_line")
        if line:
            # The opening line has its own captions, before the others.
            cues = caption_cues_for_range(caption_segments, *line["said"], max_words=7)
            indexes = [*range(len(all_caption_entries), len(all_caption_entries) + len(cues)), *indexes]
            all_caption_entries += [{**cue, "opening": True} for cue in cues]
        window_caption_indices.append(indexes)
    # Captions keep Whisper's text; Arabic and religious wording is flagged.
    optimized_captions, review_indexes = _optimize_caption_entries(all_caption_entries)
    review_indexes = set(review_indexes)
    for window, indexes in zip(windows, window_caption_indices):
        window["caption_entries"] = [optimized_captions[item] for item in indexes]
        window["caption_review"] = [
            position + 1 for position, item in enumerate(indexes) if item in review_indexes
        ]
        if window.get("context_label"):
            # "He left his house hungry" -> "He [the Prophet ﷺ] left …", so a
            # viewer who missed the earlier talk knows who the clip is about.
            # The added name is flagged for review like other uncertain cues.
            before = [cue.get("text") for cue in window["caption_entries"]]
            window["caption_entries"] = annotate_caption_entries(
                window["caption_entries"], window["context_pronoun"], window["context_label"]
            )
            for position, cue in enumerate(window["caption_entries"], 1):
                if cue.get("text") != before[position - 1]:
                    window["caption_review"] = sorted({*window["caption_review"], position})
        window["caption_entries"] = hold_last_caption(window["caption_entries"], window["end"])
    fps = _source_picture(get_ffmpeg_exe(), video_path)[1]
    for window in windows:
        try:
            apply_pace(window, fps)
        except Exception:
            # The clip is made with its pauses instead.
            plain = without_pace(window)
            window.clear()
            window.update(plain)
    if progress_cb:
        progress_cb("analysis", 100, f"Prepared captions for {len(windows)} clips")

    ffmpeg = get_ffmpeg_exe()
    created, errors = [], []
    render_seconds = [max(1, timeline_duration(clip_timeline(window))) for window in windows]
    total_render_seconds = sum(render_seconds) or 1
    completed_seconds = 0.0
    render_elapsed = 0.0

    def labelled_text(window):
        """Clip transcript with its opening pronoun named, as in the captions."""
        return annotate_pronoun(
            window["text"], window.get("context_pronoun"), window.get("context_label")
        )[0]

    recent_style_seeds = [
        str(clip["caption_style_seed"])
        for clip in existing_clips
        if clip.get("caption_style_seed")
        and str(clip["caption_style_seed"]) != caption_styles.CLASSIC_SEED
    ]

    used_nasheeds = [
        clip["sound"]["nasheed"]
        for clip in existing_clips
        if isinstance(clip.get("sound"), dict) and clip["sound"].get("nasheed")
    ]

    # No post copy and no cover is made here (2.9.6, user decision 2026-12-03):
    # ChatGPT writes them only when the user presses "Post text" or "Cover" on
    # a clip they have decided to publish.

    for index, window in enumerate(windows, 1):
        number = first_number + index - 1
        clip_path = folder / f"Instagram Reel {number:02}.mp4"
        poster_path = folder / f"Instagram Reel {number:02} poster.png"
        srt_out = folder / f"Instagram Reel {number:02}.srt"

        render_started = time.monotonic()
        window["zooms"] = {"on": zoom_effect_enabled()}
        try:
            if progress_cb:
                progress_cb(
                    "render",
                    (index - 1) / len(windows) * 90,
                    f"Making clip {index} of {len(windows)}",
                )

            def clip_render_progress(fraction):
                total_fraction = (
                    completed_seconds + render_seconds[index - 1] * fraction
                ) / total_render_seconds
                if progress_cb:
                    progress_cb(
                        "render",
                        total_fraction * 90,
                        f"Making clip {index} of {len(windows)} ({fraction:.0%})",
                    )

            def render(window):
                window["units"] = units_in_parts(entries, _said_in(window))
                window["words"] = words_in_parts(spoken_words, clip_timeline(window))
                return _render_one(
                    ffmpeg,
                    video_path,
                    window,
                    window["caption_entries"],
                    clip_path,
                    poster_path,
                    srt_out,
                    language,
                    clip_render_progress,
                    # Each new clip looks different from the clips just before it
                    # (this run's and the project's newest), 2.9.8.
                    avoid_style_seeds=recent_style_seeds[-RUN_STYLE_SPREAD:],
                )

            # Never lose a clip to its opening line, shortened pauses or zooms:
            # it is made again without the first two, then without the zooms.
            while True:
                try:
                    poster = render(window)
                    break
                except Exception:
                    simpler = without_pace(window)
                    if simpler is None and has_zooms(window):
                        simpler = {**window, "zooms": {"on": False}}
                    if simpler is None:
                        raise
                    window = simpler
            if window.get("caption_style_seed"):
                recent_style_seeds.append(window["caption_style_seed"])
        except Exception as exc:
            errors.append(f"Clip {index}: {exc}")
        else:
            hook = _post_hook(labelled_text(window))
            clip_record = {
                "path": str(clip_path),
                "poster": str(poster) if poster else "",
                "srt": str(srt_out),
                "title": hook[:90],
                "hook": hook,
                "post_text": "",
                "post_text_error": "",
                "start": window["start"],
                "end": window["end"],
                "duration": window["duration"],
                # The last word ends at speech_end; the clip runs end_buffer
                # seconds longer so the speaker finishes saying it.
                "speech_end": window.get("speech_end", window["end"]),
                "end_buffer": window.get("end_buffer", 0.0),
                "score": window["score"],
                "speaker_center_x": window["speaker_center_x"],
                # Bottom of the speaker's face (share of the clip height):
                # captions stay below it, also on re-render (2.8.19).
                "speaker_face_bottom": window.get("speaker_face_bottom"),
                "caption_style_seed": window.get("caption_style_seed", ""),
                "caption_style_history": (
                    [window["caption_style_seed"]] if window.get("caption_style_seed") else []
                ),
                "caption_style": window.get("caption_style", {}),
                **{field: window[field] for field in ZOOM_FIELDS if field in window},
                "score_reason": window.get("reason", ""),
                "line_scores": window.get("lines", {}),
                "semantic_summary": window.get("summary", ""),
                "semantic_hook": window.get("hook", ""),
                "context_label": window.get("context_label", ""),
                "context_pronoun": window.get("context_pronoun", ""),
                # Borderline score or an uncertain G3/G4/G7 judgement: the
                # clip card shows "NEEDS REVIEW" with these reasons.
                "needs_review": bool(window.get("needs_review")),
                "review_reasons": window.get("review_reasons", []),
                "story": window.get("story", ""),
                "opening_line": (window.get("opening_line") or {}).get("text", ""),
                # A stitched clip's kept parts in source seconds, and what was
                # cut out between them (2.9.0); absent for a continuous clip.
                **(
                    {
                        "segments": [
                            {"start": float(part["start"]), "end": float(part["end"])}
                            for part in window["segments"]
                        ],
                        "cut_out": window.get("cut_out", ""),
                    }
                    if window.get("segments")
                    else {}
                ),
                "boundary_validation": window.get("boundary_validation", {}),
                "caption_review": window["caption_review"],
            }
            if auto_nasheed_enabled():
                try:
                    audio_mix.auto_nasheed(clip_record, used_nasheeds)
                    if clip_record.get("sound"):
                        used_nasheeds.append(clip_record["sound"]["nasheed"])
                except Exception as exc:
                    # The clip itself is fine: keep it, without a nasheed.
                    errors.append(f"Clip {index} was made without a nasheed: {exc}")
            created.append(clip_record)
        render_elapsed += time.monotonic() - render_started
        completed_seconds += render_seconds[index - 1]
        if progress_cb:
            progress_cb(
                "render",
                index / len(windows) * 90,
                f"Finished clip {index} of {len(windows)} ({len(created)} ready)",
            )
    timings["rendering"] = round(render_elapsed, 1)
    if not created:
        raise RuntimeError("No clips could be rendered. " + "\n".join(errors[:2]))
    return {
        "clips": created,
        "errors": errors,
        "post_text_errors": [],
        "folder": str(folder),
        "timings": timings,
        "post_copy_pending": False,
    }
