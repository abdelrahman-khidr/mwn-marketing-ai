"""10 Takeaways carousel: key points from a Jumu'ah talk as Instagram slides.

The format follows MWN's own "10 Takeaway Points" posts: slide 1 names the
talk, slides 2–11 each carry one takeaway (a short title and one sentence),
and the caption lists the same points.

Token use (CHANGELOG 2.9.20): one
ChatGPT request reads the transcript once and returns the cover title, two
alternative cover titles, the 10 points and 4 alternate points. The look of the
slides is designed by the app itself (``takeaway_styles.shuffle_style``, 2.9.23;
illustrated layouts from ``takeaway_designs``, 2.9.29, drawn by headless Edge),
within a fixed frame and the logo's colours: "Shuffle style" makes a new one
and "Previous style" goes back, with no request. "Refine with ChatGPT"
(2.9.42) is optional: after the user confirms, one request (~2,000 tokens) to
the cheapest model looks at the cover and adds its own Islamic ornament layer. "Regenerate"
on a slide swaps in a saved alternative without any request. Only when the
alternates run out does a slide regeneration ask ChatGPT for 4 more, and the
studio asks before it does. Slides are drawn locally with Pillow, so editing
text never costs tokens.

Files live in ``<project>/takeaways/``: ``takeaways.json`` and
``slide_01.png`` … ``slide_11.png`` (1080 × 1080).
"""

from __future__ import annotations

import json
import os
import random
import shutil
import re
import time
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw

from . import openai_usage
from . import takeaway_designs as TD
from . import takeaway_styles as S
from .config import (
    OPENAI_CHEAP_MODEL,
    OPENAI_RESPONSE_MODEL,
    PROJECT_DIR,
    TAKEAWAYS_EFFORT,
    TAKEAWAYS_MODEL,
    TAKEAWAYS_PRICE_PER_M,
)
from .utilities import write_json_atomic

FOLDER = "takeaways"
DATA_FILE = "takeaways.json"
POINT_COUNT = 10
ALTERNATE_COUNT = 4
TITLE_OPTION_COUNT = 3
SLIDE_COUNT = POINT_COUNT + 1
SIZE = S.SIZE
# Whole-talk cap. A 45-minute khutbah is about 25,000–35,000 characters.
TRANSCRIPT_CHAR_LIMIT = 60_000

DEFAULT_SUBTITLE = "10 Key Takeaways"
CAPTION_HASHTAGS = "#fridaykhutbah #jummah #islamicreminders #muslimwellness"
NUMBER_EMOJI = ["1️⃣", "2️⃣", "3️⃣", "4️⃣", "5️⃣", "6️⃣", "7️⃣", "8️⃣", "9️⃣", "🔟"]


# ---------------------------------------------------------------- files


def folder(project_dir) -> Path:
    return Path(project_dir) / FOLDER


def slide_path(project_dir, index) -> Path:
    """Slide ``index`` (0 = title slide) as a file path."""
    return folder(project_dir) / f"slide_{index + 1:02d}.png"


def load(project_dir) -> dict | None:
    path = folder(project_dir) / DATA_FILE
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict) or len(data.get("points") or []) != POINT_COUNT:
        return None
    return data


def save(project_dir, data) -> None:
    folder(project_dir).mkdir(parents=True, exist_ok=True)
    write_json_atomic(folder(project_dir) / DATA_FILE, data)


def project_title(project_dir) -> str:
    try:
        manifest = json.loads((Path(project_dir) / "project.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return ""
    return str(manifest.get("title") or "").strip()


def read_transcript(project_dir) -> str:
    """The project's plain Whisper transcript, whitespace collapsed."""
    project_dir = Path(project_dir)
    candidates = [project_dir / "transcript.txt"]
    try:
        manifest = json.loads((project_dir / "project.json").read_text(encoding="utf-8"))
        saved = manifest.get("transcript_txt")
        if saved:
            candidates.insert(0, project_dir / Path(saved).name)
    except (OSError, ValueError):
        pass
    for path in candidates:
        if path.is_file():
            text = path.read_text(encoding="utf-8-sig", errors="replace")
            return re.sub(r"\s+", " ", text).strip()
    return ""


def bounded_transcript(text: str, limit: int = TRANSCRIPT_CHAR_LIMIT) -> str:
    """Keep the request bounded: beginning, middle and end of a very long talk."""
    if len(text) <= limit:
        return text
    span = limit // 3
    starts = (0, (len(text) - span) // 2, len(text) - span)
    return " … ".join(text[start : start + span].strip() for start in starts)


def estimated_tokens(transcript: str) -> int:
    """Rough request size for the studio's cost note (input + output + reasoning)."""
    # Mixed English/Arabic transcripts run at about 3 characters per token.
    # The fixed part covers instructions, the answer and medium-effort reasoning
    # (2.9.44: was 3,000 at low effort).
    return len(bounded_transcript(transcript)) // 3 + _FIXED_TOKENS


# Instructions (~800) plus answer and medium-effort reasoning (~5,200).
_FIXED_TOKENS = 6000
_OUTPUT_TOKENS = 5200


def estimated_cost_usd(transcript: str) -> float:
    """Rough dollar cost of one takeaways request on TAKEAWAYS_MODEL."""
    input_tokens = estimated_tokens(transcript) - _OUTPUT_TOKENS
    price_in, price_out = TAKEAWAYS_PRICE_PER_M
    return (input_tokens * price_in + _OUTPUT_TOKENS * price_out) / 1_000_000


def cost_note(transcript: str) -> str:
    """'about 14,300 tokens (~$0.27 on gpt-6.3-astra)' for the studio's dialogs."""
    return (
        f"about {estimated_tokens(transcript):,} tokens "
        f"(~${estimated_cost_usd(transcript):.2f} on {TAKEAWAYS_MODEL})"
    )


# ---------------------------------------------------------------- ChatGPT

SYSTEM_PROMPT = (
    "You turn a Friday khutbah (Jumu'ah talk) transcript into an Instagram carousel for the "
    "Muslim Wellness Network: a title slide naming the talk, then one slide per key takeaway. "
    "The transcript is automatic speech recognition: it may mix English and Arabic and "
    "contain mis-heard words. Write everything in clear, warm English for a general Muslim "
    "audience. Use no Arabic script; write Islamic terms as commonly spelled in English "
    "(Quran, taqwa, du'a). Write (SAW) after the Prophet's name and (RA) after a companion's. "
    "Stay strictly faithful to what the talk says: never invent hadith, verses, rulings, "
    "names, numbers or claims, and do not name the speaker. "
    "titles: 3 options for the title slide, best first. title: the talk's name in 2-6 simple, "
    "readable words, drawn from the video title when it has a clear name (drop 'Jummah "
    "Prayer', channel names, dates and brackets); subtitle: 0-6 words, such as the surah and "
    "ayah range or series part when the video title has one, else ''. "
    "Each takeaway has a title of 2-5 words (an imperative or short phrase, e.g. 'Seek "
    "Balance') and a body of one sentence, 12-24 words, that states the lesson so a reader "
    "who missed the talk can apply it. "
    "points: exactly 10 distinct takeaways, the talk's most important lessons, in the order "
    "the talk makes them. alternates: 4 more distinct takeaways from the talk that do not "
    "repeat any point. Return only the JSON object."
)

MORE_PROMPT = (
    "You write extra Instagram carousel takeaways from a Friday khutbah (Jumu'ah talk) "
    "transcript. The transcript is automatic speech recognition and may mix English and "
    "Arabic. Write clear, warm English with no Arabic script; write (SAW) after the "
    "Prophet's name and (RA) after a companion's. Stay strictly faithful to the talk: never "
    "invent hadith, verses, rulings, names, numbers or claims, and do not name the speaker. "
    "Each takeaway has a title of 2-5 words and a body of one sentence, 12-24 words. "
    "alternates: exactly 4 new takeaways from the talk that do not repeat any already-used "
    "takeaway listed. Return only the JSON object."
)

_POINT_SCHEMA = {
    "type": "object",
    "properties": {"title": {"type": "string"}, "body": {"type": "string"}},
    "required": ["title", "body"],
    "additionalProperties": False,
}
_TITLE_SCHEMA = {
    "type": "object",
    "properties": {"title": {"type": "string"}, "subtitle": {"type": "string"}},
    "required": ["title", "subtitle"],
    "additionalProperties": False,
}
FULL_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "titles": {
            "type": "array",
            "items": _TITLE_SCHEMA,
            "minItems": TITLE_OPTION_COUNT,
            "maxItems": TITLE_OPTION_COUNT,
        },
        "points": {
            "type": "array",
            "items": _POINT_SCHEMA,
            "minItems": POINT_COUNT,
            "maxItems": POINT_COUNT,
        },
        "alternates": {
            "type": "array",
            "items": _POINT_SCHEMA,
            "minItems": ALTERNATE_COUNT,
            "maxItems": ALTERNATE_COUNT,
        },
    },
    "required": ["titles", "points", "alternates"],
    "additionalProperties": False,
}
MORE_SCHEMA = {
    "type": "object",
    "properties": {"alternates": FULL_SCHEMA["properties"]["alternates"]},
    "required": ["alternates"],
    "additionalProperties": False,
}


def _response_text(payload: dict) -> str:
    text = payload.get("output_text")
    if isinstance(text, str) and text.strip():
        return text.strip()
    parts, refusals = [], []
    for item in payload.get("output") or []:
        if item.get("type") != "message":
            continue
        for part in item.get("content") or []:
            if part.get("type") == "output_text" and isinstance(part.get("text"), str):
                parts.append(part["text"])
            elif part.get("type") == "refusal":
                refusals.append(str(part.get("refusal", "")))
    if refusals and not parts:
        raise RuntimeError("ChatGPT refused the takeaways request: " + refusals[0][:200])
    return "\n".join(parts).strip()


def _request(
    system: str,
    user: str | list,  # a list holds input_text / input_image parts (2.9.42)
    schema: dict,
    label: str,
    max_output_tokens: int,
    model: str = OPENAI_RESPONSE_MODEL,
    effort: str = "low",
) -> dict:
    """One Responses API call. Never retried: a failed request is reported, not re-sent."""
    api_key = os.environ.get("OPENAI_API_KEY", "").strip()
    if not api_key:
        raise RuntimeError(
            "10 Takeaways needs ChatGPT. Set the OPENAI_API_KEY Windows user environment "
            "variable and restart the app."
        )
    body = {
        "model": model,
        "input": [{"role": "system", "content": system}, {"role": "user", "content": user}],
        "reasoning": {"effort": effort},
        "max_output_tokens": max_output_tokens,
        "store": False,
        "text": {
            "format": {"type": "json_schema", "name": label, "strict": True, "schema": schema}
        },
    }
    request = urllib.request.Request(
        "https://api.openai.com/v1/responses",
        data=json.dumps(body).encode("utf-8"),
        headers={"Authorization": "Bearer " + api_key, "Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=180) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        try:
            detail = json.loads(exc.read().decode("utf-8", errors="replace"))["error"]["message"]
        except Exception:
            detail = "Request rejected"
        raise RuntimeError(f"ChatGPT takeaways request failed (HTTP {exc.code}): {detail[:220]}")
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise RuntimeError(f"Could not reach ChatGPT for the takeaways: {exc}") from exc
    except (ValueError, UnicodeDecodeError) as exc:
        raise RuntimeError("ChatGPT returned an unreadable takeaways response.") from exc
    if not isinstance(payload, dict):
        raise RuntimeError("ChatGPT returned an invalid takeaways response.")
    # Logged first: an unfinished answer still costs tokens.
    openai_usage.record(label, model, payload)
    if payload.get("error"):
        error = payload["error"]
        message = error.get("message", "API error") if isinstance(error, dict) else str(error)
        raise RuntimeError("ChatGPT takeaways request failed: " + str(message)[:220])
    if payload.get("status") not in (None, "completed"):
        reason = (payload.get("incomplete_details") or {}).get("reason") or payload.get("status")
        raise RuntimeError(f"ChatGPT did not finish the takeaways ({reason}).")
    try:
        result = json.loads(_response_text(payload))
    except ValueError as exc:
        raise RuntimeError("ChatGPT's takeaways were not valid JSON.") from exc
    if not isinstance(result, dict):
        raise RuntimeError("ChatGPT returned an invalid takeaways response.")
    return result


def _clean(text) -> str:
    text = re.sub(r"\s+", " ", str(text or "")).strip()
    return text.strip('`*_"“”#•').strip()


def _clean_point(item) -> dict:
    if not isinstance(item, dict):
        raise RuntimeError("ChatGPT returned a takeaway without a title and text.")
    title = _clean(item.get("title")).rstrip(".:;,")
    body = _clean(item.get("body"))
    if not title or not body:
        raise RuntimeError("ChatGPT returned an empty takeaway.")
    if body[-1] not in ".!?":
        body += "."
    return {"title": title, "body": body}


def _clean_title(item) -> dict:
    if not isinstance(item, dict):
        raise RuntimeError("ChatGPT returned an invalid title option.")
    title = _clean(item.get("title")).rstrip(".:;,")
    if not title:
        raise RuntimeError("ChatGPT returned an empty title for the talk.")
    return {"title": title, "subtitle": _clean(item.get("subtitle")).rstrip(".:;,")}


def parse_full(result: dict) -> dict:
    """Validate ChatGPT's whole-talk answer into cover, title options, points, alternates."""
    titles = [_clean_title(item) for item in result.get("titles") or []]
    points = [_clean_point(item) for item in result.get("points") or []]
    alternates = [_clean_point(item) for item in result.get("alternates") or []]
    if not titles:
        raise RuntimeError("ChatGPT returned no title for the talk.")
    if len(points) != POINT_COUNT:
        raise RuntimeError(f"ChatGPT returned {len(points)} takeaways instead of {POINT_COUNT}.")
    return {
        "cover": titles[0],
        "title_options": titles[1:],
        "points": points,
        "alternates": alternates,
    }


def _user_text(video_title: str, transcript: str, used=()) -> str:
    lines = [f"VIDEO TITLE: {video_title or '(none)'}"]
    if used:
        lines.append("ALREADY-USED TAKEAWAYS: " + "; ".join(used))
    lines.append("TRANSCRIPT:\n" + bounded_transcript(transcript))
    return "\n".join(lines)


def request_takeaways(video_title: str, transcript: str) -> dict:
    result = _request(
        SYSTEM_PROMPT,
        _user_text(video_title, transcript),
        FULL_SCHEMA,
        "takeaways_carousel",
        # Reasoning counts against this limit; medium effort needs the room.
        max_output_tokens=16000,
        model=TAKEAWAYS_MODEL,
        effort=TAKEAWAYS_EFFORT,
    )
    return parse_full(result)


def request_more_alternates(video_title: str, transcript: str, used_titles) -> list[dict]:
    result = _request(
        MORE_PROMPT,
        _user_text(video_title, transcript, used=list(used_titles)),
        MORE_SCHEMA,
        "takeaways_more",
        max_output_tokens=8000,
        model=TAKEAWAYS_MODEL,
        effort=TAKEAWAYS_EFFORT,
    )
    alternates = [_clean_point(item) for item in result.get("alternates") or []]
    if not alternates:
        raise RuntimeError("ChatGPT returned no new takeaways.")
    return alternates


# ---------------------------------------------------------------- workflow


def build_caption(data: dict) -> str:
    """Instagram caption in MWN's format, made locally from the slides."""
    cover = data.get("cover") or {}
    name = cover.get("title") or "Key Takeaways"
    subtitle = cover.get("subtitle") or ""
    lines = [
        f"✨ {name} ✨",
        "",
        "A recap of the key takeaways from this week's khutbah"
        + (f" ({subtitle})" if subtitle and subtitle != DEFAULT_SUBTITLE else "")
        + ":",
        "",
    ]
    for number, point in enumerate(data.get("points") or []):
        emoji = NUMBER_EMOJI[number] if number < len(NUMBER_EMOJI) else f"{number + 1}."
        lines.append(f"{emoji} {point['title']}: {point['body']}")
    lines += ["", "Which point resonates most with you? 💭", "", CAPTION_HASHTAGS]
    return "\n".join(lines)


def caption(data: dict) -> str:
    return data.get("caption_custom") or build_caption(data)


def generate(project_dir, progress_cb=None) -> dict:
    """One ChatGPT request for the whole post, then all 11 slides drawn locally."""
    transcript = read_transcript(project_dir)
    if not transcript:
        raise RuntimeError("This project has no transcript to take the points from.")
    if progress_cb:
        progress_cb("Reading the transcript with ChatGPT (one request)…")
    parsed = request_takeaways(project_title(project_dir), transcript)
    # The look is the app's own: "Regenerate all" keeps the current one, a new
    # post gets a fresh shuffle.
    previous = load(project_dir)
    data = {
        "version": 1,
        "created": datetime.now().isoformat(timespec="seconds"),
        "model": TAKEAWAYS_MODEL,
        "video_title": project_title(project_dir),
        **parsed,
        "style": current_style(previous) if previous else new_style(),
        "style_history": (previous or {}).get("style_history") or [],
        "caption_custom": "",
    }
    if progress_cb:
        progress_cb("Drawing the 11 slides…")
    render_all(project_dir, data)
    save(project_dir, data)
    return data


def edit_slide(project_dir, data: dict, index: int, title: str, body: str) -> dict:
    """Replace a slide's text as typed and redraw it. No ChatGPT request."""
    title, body = _clean(title), _clean(body)
    if not title:
        raise ValueError("The slide needs a title.")
    before = point_layout(data["points"], current_style(data))
    if index == 0:
        data["cover"] = {"title": title, "subtitle": body}
    else:
        if not body:
            raise ValueError("The slide needs some text under the title.")
        data["points"][index - 1] = {"title": title, "body": body}
    render_changed(project_dir, data, index, before)
    save(project_dir, data)
    return data


def render_changed(project_dir, data: dict, index: int, layout_before: dict) -> None:
    """Redraw slide ``index``, or every point slide when its new text changed
    the sizes or position the ten point slides share (``point_layout``).

    A designed style sizes the text of all ten points together inside the
    browser, so a point edit there redraws every point slide (one run).
    """
    if index and current_style(data).get("design"):
        render_slides(project_dir, data, range(1, SLIDE_COUNT))
    elif index and point_layout(data["points"], current_style(data)) != layout_before:
        render_slides(project_dir, data, range(1, SLIDE_COUNT))
    else:
        render_slide(project_dir, data, index)


# Earlier looks kept for "Previous style".
STYLE_HISTORY_LIMIT = 30


def shuffle_style(project_dir, data: dict, rng=None) -> dict:
    """Give every slide a new look designed by the app. No ChatGPT request."""
    current = current_style(data)
    data["style_history"] = ((data.get("style_history") or []) + [current])[-STYLE_HISTORY_LIMIT:]
    data["style"] = new_style(rng, previous=current, history=data["style_history"])
    data.pop("style_options", None)  # ChatGPT's styles from 2.9.21-2.9.22
    render_all(project_dir, data)
    save(project_dir, data)
    return data


def can_go_back(data: dict) -> bool:
    return bool(data.get("style_history"))


def previous_style(project_dir, data: dict) -> dict:
    """Go back to the look before the last shuffle."""
    history = list(data.get("style_history") or [])
    if not history:
        raise RuntimeError("There is no earlier style to go back to.")
    data["style"] = S.clean_style(history.pop())
    data["style_history"] = history
    render_all(project_dir, data)
    save(project_dir, data)
    return data


# ---------------------------------------------------------------- refine with ChatGPT (2.9.42)
#
# Optional, and only when the user presses "Refine with ChatGPT" and then
# "Send": one request to the cheapest model (OPENAI_CHEAP_MODEL) that SEES the
# current cover (a low-detail image, ~300 tokens) and draws its own flat Islamic
# ornament for that design (an SVG layer). The look itself is kept. The layer is
# rebuilt from a whitelist and clipped out of the logo, number, text and footer
# by takeaway_designs (sanitize_overlay / overlay_svg), so the palette and the
# fixed frame stay the app's. A failure is reported, never re-sent.
# (2.9.41 asked ChatGPT only to pick another kit combination: just a shuffle.)

REFINE_LABEL = "takeaway_design_ornament"
# Reasoning tokens count towards this cap; a typical layer is 600-1,500 tokens.
REFINE_MAX_OUTPUT = 3000
REFINE_TYPICAL_OUTPUT = 1200
REFINE_IMAGE_TOKENS = 310  # one 512 px image at detail "low"
REFINE_IMAGE_SIZE = 512
REFINE_SCHEMA = {
    "type": "object",
    "properties": {"svg": {"type": "string"}, "idea": {"type": "string"}},
    "required": ["svg", "idea"],
    "additionalProperties": False,
}
# 2.9.43: structure from the user's art-director template. The app picks a
# random creative brief for every request (drawing style, motif, placement,
# feel and two lead colours), so each refine differs, at ~50 extra tokens.
# The template's photo-model parts (image/negative prompts, lighting, camera,
# textures), random palettes, Arabic fonts and calligraphy textures are left
# out: the slides are flat SVG in the logo colours, with no script.
REFINE_STYLES = {
    "silhouette": "bold solid silhouettes, no outlines",
    "line": "fine single-weight line art (stroke 3-6), no fills",
    "cutpaper": "cut-paper: 2-3 stacked flat tones with hard edges",
    "strapwork": "interlaced strapwork ribbons (over-under breaks)",
    "stencil": "stencil: solid shapes with cut-out negative lines",
}
REFINE_MOTIFS = {
    "khatam": "eight-point star rosette (khatam) with its construction lines",
    "rosette12": "12-fold rosette / shamsa medallion",
    "girih": "girih strapwork band",
    "muqarnas": "muqarnas step band",
    "crescent": "crescent with a few small stars",
    "lanterns": "hanging fanous lanterns on fine chains",
    "lamp": "hanging mosque lamps",
    "mashrabiya": "one mashrabiya lattice panel (not wallpaper)",
    "arabesque": "geometric arabesque vine scroll (no lettering)",
    "palm": "date palm fronds",
    "olive": "olive branch",
    "domes": "small domes and minaret tips along the foot",
}
REFINE_PLACEMENTS = {
    "corners": "the two bottom corners, mirrored",
    "sides": "tall bands down the left and right edges",
    "diagonal": "top-left and bottom-right, balanced on the diagonal",
    "foot": "a border along the foot, around the counter",
    "hero": "following the hero shape's outline and edges",
    "top": "hanging from the top edge, either side of the logo",
}
REFINE_FEELS = {
    "spacious": "calm and spacious: 2-4 large pieces",
    "rich": "rich: the motif in two sizes, nested",
    "minimal": "minimal and precise: 1-2 pieces",
    "graphic": "bold and graphic: 2-3 big pieces cropped by the slide edge",
}
REFINE_SYSTEM = (
    "You are an expert Islamic graphic designer and art director improving one flat "
    "Instagram carousel slide for a masjid (SVG coordinates 0-1080). Study the image and "
    "the talk topic. Add ornament that makes THIS design more striking and unique while "
    "keeping its idea and hero shape, following the creative brief (a user direction wins "
    "over the brief).\n"
    "RULES\n"
    "1. Text separation: the protected boxes hold the logo, number, text and footer. Any "
    "shape whose box touches one is removed whole: keep them clean and uncluttered.\n"
    "2. Respect: dignified Islamic tradition only (geometry, architecture, nature, lamps). "
    "No people, faces, prophets, animals or orientalist cliches; no text, letters, "
    "numbers or Arabic script, real or fake.\n"
    "3. Flat and bold: solid fills or clean strokes; no gradients, filters, opacity, "
    "images, glow or textures; never tile a motif as wallpaper. Exact geometry: true "
    "symmetry, clean intersections.\n"
    "4. Colours only: navy #1A5C7A, deep_navy #0E3A50, teal #52A7B2, light_teal #A8D3D9, "
    "mist #E2F0F2, white #FFFFFF; lead with the brief's colours and contrast with what "
    "is underneath.\n"
    "5. Tags only: path, circle, ellipse, rect, polygon, polyline, line, g; at most 40.\n"
    "OUTPUT JSON: svg = the elements only, no <svg> wrapper; idea = max 12 words."
)


def refine_brief(data: dict, rng=None) -> dict:
    """A random creative brief for one refine, not repeating the last one's
    style, motif or placement."""
    rng = rng or random.Random()
    last = (data.get("last_refine") or {}).get("brief") or {}

    def pick(options, key):
        fresh = [k for k in options if k != last.get(key)] or list(options)
        return rng.choice(fresh)

    design = current_style(data).get("design") or {}
    field = TD.flat_colors(design.get("mood", "deep"))[0]
    dark = field in (TD.D, TD.N, TD.T)
    light_names = ["white", "mist", "light_teal"]
    dark_names = ["deep_navy", "navy", "teal"]
    lead = rng.choice(light_names if dark else dark_names)
    support = rng.choice([c for c in (dark_names if dark else light_names) + ["teal"]
                          if c != lead and TD.PALETTE[c] != field])
    return {
        "style": pick(REFINE_STYLES, "style"),
        "motif": pick(REFINE_MOTIFS, "motif"),
        "placement": pick(REFINE_PLACEMENTS, "placement"),
        "feel": pick(REFINE_FEELS, "feel"),
        "lead": lead,
        "support": support,
    }


def _refine_text(data: dict, direction: str = "", brief: dict | None = None) -> str:
    design = current_style(data).get("design") or {}
    zones = "; ".join(",".join(str(v) for v in z) for z in TD.overlay_zones(design))
    field, shape, line = TD.flat_colors(design.get("mood", "deep"))
    cover = data.get("cover") or {}
    topic = " - ".join(t for t in (_clean(cover.get("title")), _clean(cover.get("subtitle"))) if t)
    brief = brief or refine_brief(data, random.Random(0))
    return (
        (f"Talk topic: {topic[:120]}\n" if topic else "")
        + f"Design: {TD.design_name(design)}. Field {field}, shape {shape}, line {line}.\n"
        f"Protected boxes x,y,w,h: {zones}\n"
        "BRIEF\n"
        f"Style: {REFINE_STYLES[brief['style']]}\n"
        f"Motif: {REFINE_MOTIFS[brief['motif']]}\n"
        f"Placement: {REFINE_PLACEMENTS[brief['placement']]}\n"
        f"Feel: {REFINE_FEELS[brief['feel']]}\n"
        f"Colours: lead {brief['lead']}, support {brief['support']}\n"
        + (
            "It already has an earlier ornament layer: yours replaces it.\n"
            if design.get("overlay")
            else ""
        )
        + (f"User direction: {_clean(direction)[:160]}\n" if _clean(direction) else "")
    )


def _slide_image_url(project_dir) -> str | None:
    """The cover as a small PNG data URL, or None if it is not drawn yet."""
    import base64
    import io

    path = slide_path(project_dir, 0)
    if not path.is_file():
        return None
    with Image.open(path) as image:
        small = image.convert("RGB").resize((REFINE_IMAGE_SIZE, REFINE_IMAGE_SIZE))
    buffer = io.BytesIO()
    small.save(buffer, "PNG", optimize=True)
    return "data:image/png;base64," + base64.b64encode(buffer.getvalue()).decode("ascii")


def can_refine(data: dict) -> bool:
    design = current_style(data).get("design") or {}
    return design.get("layout") in TD.COMPOSITIONS


def refine_estimate(data: dict, direction: str = "") -> tuple[int, int]:
    """(typical, most) tokens for one refine request."""
    schema = json.dumps(REFINE_SCHEMA)
    sent = (len(REFINE_SYSTEM) + len(_refine_text(data, direction)) + len(schema)) // 4
    sent += REFINE_IMAGE_TOKENS
    return sent + REFINE_TYPICAL_OUTPUT, sent + REFINE_MAX_OUTPUT


def refine_style(project_dir, data: dict, direction: str = "") -> dict:
    """One ChatGPT request adds an ornament layer to the current look, then redraw."""
    if not can_refine(data):
        raise RuntimeError("This older look can't be refined. Shuffle to a new style first.")
    image = _slide_image_url(project_dir)
    if not image:
        raise RuntimeError("Draw the slides first: ChatGPT needs to see the cover.")
    brief = refine_brief(data)
    content = [
        {"type": "input_text", "text": _refine_text(data, direction, brief)},
        {"type": "input_image", "image_url": image, "detail": "low"},
    ]
    answer = _request(
        REFINE_SYSTEM,
        content,
        REFINE_SCHEMA,
        REFINE_LABEL,
        REFINE_MAX_OUTPUT,
        model=OPENAI_CHEAP_MODEL,
        effort="low",
    )
    current = current_style(data)
    layer = TD.sanitize_overlay(answer.get("svg"), TD.overlay_zones(current.get("design") or {}))
    if not layer:
        raise RuntimeError(
            "ChatGPT's ornament could not be used (nothing passed the colour, shape and "
            "placement checks). The design is unchanged; try again or add a direction."
        )
    design = TD.clean_design({**(current.get("design") or {}), "overlay": layer})
    data["style_history"] = ((data.get("style_history") or []) + [current])[-STYLE_HISTORY_LIMIT:]
    data["style"] = S.clean_style({**current, "design": design})
    data["last_refine"] = {
        "idea": _clean(answer.get("idea"))[:120],
        "model": OPENAI_CHEAP_MODEL,
        "elements": layer.count("<") - layer.count("</"),
        "brief": brief,
    }
    render_all(project_dir, data)
    save(project_dir, data)
    return data


def needs_request_to_regenerate(data: dict, index: int) -> bool:
    if index == 0:
        return False
    return not data.get("alternates")


def regenerate_slide(project_dir, data: dict, index: int, progress_cb=None) -> dict:
    """New content for one slide.

    The title slide cycles through ChatGPT's saved title options. A point slide
    takes the next saved alternate; when none are left it asks ChatGPT for 4 more
    (one request, the caller confirms first).
    """
    before = point_layout(data["points"], current_style(data))
    if index == 0:
        options = list(data.get("title_options") or [])
        if not options:
            raise RuntimeError("There are no other saved titles. Type your own on the slide.")
        current = data.get("cover") or {}
        data["cover"] = options.pop(0)
        data["title_options"] = options + [current]
    else:
        alternates = list(data.get("alternates") or [])
        if not alternates:
            if progress_cb:
                progress_cb("Asking ChatGPT for 4 more takeaways (one request)…")
            used = [point["title"] for point in data["points"]]
            used += [point["title"] for point in data.get("discarded") or []]
            alternates = request_more_alternates(
                data.get("video_title") or project_title(project_dir),
                read_transcript(project_dir),
                used,
            )
        replaced = data["points"][index - 1]
        data["points"][index - 1] = alternates.pop(0)
        data["alternates"] = alternates
        data["discarded"] = (data.get("discarded") or []) + [replaced]
    render_changed(project_dir, data, index, before)
    save(project_dir, data)
    return data


# ---------------------------------------------------------------- drawing


def current_style(data: dict | None) -> dict:
    return S.clean_style((data or {}).get("style") or S.DEFAULT_STYLE)


def _base(style: dict, card_box):
    scheme = S.Scheme(style)
    image = S.draw_background(scheme)
    S.draw_card(image, scheme, card_box)
    draw = ImageDraw.Draw(image)
    S.draw_header(image, draw, scheme)
    return image, draw, scheme


# One fixed frame for every slide (2.9.28): the card, the footer row, the
# swipe cue and the slide counter sit in exactly the same place on all 11
# slides. Until then the cover's card started 20 px higher, so its swipe cue
# sat 8 px above the point slides'.
CARD_BOX = (110, 230, 970, 960)
FOOTER_Y = CARD_BOX[3] - 62
SWIPE_CENTER = (CARD_BOX[2] - 80, FOOTER_Y)
COUNTER_LEFT = CARD_BOX[0] + 60
TITLE_SIZES = list(range(96, 46, -6))
BODY_SIZES = list(range(48, 26, -2))
# Gaps inside a point's text block: title → divider, title → body.
DIVIDER_GAP = 30
BODY_GAP = 70


def point_layout(points: list[dict], style: dict | None = None) -> dict:
    """Text sizes and position shared by every point slide of one carousel.

    All ten points use the same title size, body size and text top, so the
    title, divider and body start at the same height on every slide and only
    the number of lines differs (2.9.28; each slide used to shrink and centre
    its own text). The sizes are the largest at which every point fits.
    """
    style = S.clean_style(style or S.DEFAULT_STYLE)
    heading, body = style["heading_font"], style["body_font"]
    draw = ImageDraw.Draw(Image.new("RGB", (8, 8)))
    offset = S.text_top_offset(CARD_BOX, style["card_shape"]) + S.number_reserve(style)
    inner_width = CARD_BOX[2] - CARD_BOX[0] - 150
    # Text must stay between the number and the footer row.
    available = CARD_BOX[3] - CARD_BOX[1] - 230 - offset

    def title_of(point):
        title = point.get("title", "")
        return title.upper() if style["title_case"] == "upper" else title

    points = [point for point in points if point] or [{"title": "", "body": ""}]
    for shrink in range(len(BODY_SIZES)):
        title_size = min(
            S.fit(draw, title_of(p), heading, True, TITLE_SIZES[shrink // 2 :], inner_width, 3)[
                0
            ].size
            for p in points
        )
        body_size = min(
            S.fit(draw, p.get("body", ""), body, False, BODY_SIZES[shrink:], inner_width, 6)[0].size
            for p in points
        )
        title_face = S.font(heading, title_size)
        body_face = S.font(body, body_size, heading=False)
        tallest = max(
            S.line_height(title_face) * len(S.wrap(draw, title_of(p), title_face, inner_width))
            + BODY_GAP
            + S.line_height(body_face)
            * len(S.wrap(draw, p.get("body", ""), body_face, inner_width))
            for p in points
        )
        if tallest <= available:
            break
    top = (CARD_BOX[1] + offset + CARD_BOX[3]) // 2 - tallest // 2 - 10
    return {"title_size": title_size, "body_size": body_size, "top": top}


def draw_title_slide(cover: dict, style: dict | None = None) -> Image.Image:
    style = S.clean_style(style or S.DEFAULT_STYLE)
    card_box = CARD_BOX
    image, draw, scheme = _base(style, card_box)
    heading, body = style["heading_font"], style["body_font"]
    offset = S.text_top_offset(card_box, style["card_shape"])
    inner_width = card_box[2] - card_box[0] - 130
    label_font = S.font(heading, 38)
    subtitle = cover.get("subtitle") or ""
    subtitle_font, subtitle_lines = S.fit(
        draw, subtitle, body, False, list(range(50, 30, -4)), inner_width, 2
    )
    # The text must stay inside the card, clear of its top and of the footer
    # row with the swipe cue (2.9.28: with the card in the shared frame a long
    # four-line title pushed the label up into the logo).
    available = card_box[3] - card_box[1] - offset - 170
    title_sizes = list(range(110, 46, -6))
    for start in range(len(title_sizes)):
        title_font, title_lines = S.fit(
            draw, cover.get("title", ""), heading, True, title_sizes[start:], inner_width, 4
        )
        block = (
            S.line_height(label_font)
            + 44
            + S.line_height(title_font) * len(title_lines)
            + ((36 + S.line_height(subtitle_font) * len(subtitle_lines)) if subtitle else 0)
        )
        if block <= available:
            break
    top = max(
        card_box[1] + offset + 50,
        (card_box[1] + offset + card_box[3]) // 2 - block // 2 - 30,
    )
    top = S.draw_lines(draw, [DEFAULT_SUBTITLE.upper()], label_font, top, scheme.accent)
    S.draw_divider(draw, scheme, top + 14)
    top = S.draw_lines(draw, title_lines, title_font, top + 44, scheme.heading)
    if subtitle:
        S.draw_lines(draw, subtitle_lines, subtitle_font, top + 36, scheme.body)
    S.draw_swipe(draw, scheme, SWIPE_CENTER)
    return image


def draw_point_slide(
    number: int,
    point: dict,
    last: bool = False,
    style: dict | None = None,
    layout: dict | None = None,
) -> Image.Image:
    """One takeaway slide. Pass ``layout`` from ``point_layout`` of all ten
    points so every slide shares the same text sizes and position."""
    style = S.clean_style(style or S.DEFAULT_STYLE)
    layout = layout or point_layout([point], style)
    card_box = CARD_BOX
    image, draw, scheme = _base(style, card_box)
    S.draw_number(image, draw, scheme, card_box, number)
    heading, body = style["heading_font"], style["body_font"]
    inner_width = card_box[2] - card_box[0] - 150
    title = point.get("title", "")
    title = title.upper() if style["title_case"] == "upper" else title
    title_font = S.font(heading, layout["title_size"])
    body_font = S.font(body, layout["body_size"], heading=False)
    title_lines = S.wrap(draw, title, title_font, inner_width)
    body_lines = S.wrap(draw, point.get("body", ""), body_font, inner_width)
    top = S.draw_lines(draw, title_lines, title_font, layout["top"], scheme.heading)
    S.draw_divider(draw, scheme, top + DIVIDER_GAP)
    S.draw_lines(draw, body_lines, body_font, top + BODY_GAP, scheme.body)
    draw.text(
        (COUNTER_LEFT, FOOTER_Y),
        f"{number} / {POINT_COUNT}",
        font=S.font(heading, 30),
        fill=scheme.accent,
        anchor="lm",
    )
    if not last:
        S.draw_swipe(draw, scheme, SWIPE_CENTER)
    return image


def new_style(rng=None, previous=None, history=(), disliked=None) -> dict:
    """A new look: an illustrated design (2.9.29) on top of a classic style,
    which is used only if no browser can draw the design. Looks like the ones
    reported with "Report design" are skipped (2.9.38)."""
    rng = rng or random.Random()
    style = S.shuffle_style(rng, previous=previous)
    rules = disliked_rules() if disliked is None else disliked
    recent = [h.get("design") for h in history if isinstance(h, dict)][-20:]
    for _ in range(40):
        design = TD.shuffle_design(rng, (previous or {}).get("design"), recent)
        if not matches_dislike(design, rules):
            break
    style["design"] = design
    style["name"] = TD.design_name(design)
    return S.clean_style(style)


# ---------------------------------------------------------------- design feedback (2.9.38)
#
# "Report design" saves what the user disliked about a look: the design's
# dials, which parts were wrong, a note and a copy of the slide. The reports
# are kept in one folder for every project (design_feedback/feedback.jsonl),
# so they can be analysed to improve the designs, and shuffles skip looks
# that match a report.

FEEDBACK_DIR = PROJECT_DIR / "design_feedback"
FEEDBACK_FILE = "feedback.jsonl"
# What can be reported, and which dials a report then avoids in shuffles.
FEEDBACK_PARTS = {
    "shape": ("Background shape or art", ("layout", "form")),
    "colours": ("Colours", ("layout", "mood")),
    "text": ("Text, number or font", ("layout", "fonts", "number")),
    "overall": ("The whole look", ("layout", "form", "accent", "mood")),
}


def report_design(project_dir, data: dict, index: int, parts=(), note: str = "") -> dict:
    """Save a report about the current look and return it."""
    parts = [part for part in parts if part in FEEDBACK_PARTS] or ["overall"]
    style = current_style(data)
    FEEDBACK_DIR.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    images = []
    for slide in dict.fromkeys((index, 0)):
        source = slide_path(project_dir, slide)
        if source.is_file():
            target = FEEDBACK_DIR / f"{stamp}_slide{slide + 1:02d}.png"
            shutil.copyfile(source, target)
            images.append(target.name)
    entry = {
        "time": datetime.now().isoformat(timespec="seconds"),
        "name": style.get("name", ""),
        "design": style.get("design") or {},
        "slide": index + 1,
        "parts": parts,
        "note": _clean(note),
        "project": project_title(project_dir),
        "images": images,
    }
    with open(FEEDBACK_DIR / FEEDBACK_FILE, "a", encoding="utf-8") as handle:
        handle.write(json.dumps(entry, ensure_ascii=False) + "\n")
    return entry


def feedback_reports() -> list[dict]:
    """Every saved report, oldest first (unreadable lines are skipped)."""
    try:
        lines = (FEEDBACK_DIR / FEEDBACK_FILE).read_text(encoding="utf-8").splitlines()
    except OSError:
        return []
    reports = []
    for line in lines:
        try:
            entry = json.loads(line)
        except ValueError:
            continue
        if isinstance(entry, dict) and isinstance(entry.get("design"), dict):
            reports.append(entry)
    return reports


def disliked_rules(reports=None) -> list[dict]:
    """The dial values each report rules out, e.g. {layout: nest, form: multifoil}."""
    rules = []
    for entry in feedback_reports() if reports is None else reports:
        design = entry.get("design") or {}
        for part in entry.get("parts") or ["overall"]:
            keys = FEEDBACK_PARTS.get(part, FEEDBACK_PARTS["overall"])[1]
            rule = {key: design.get(key) for key in keys if design.get(key) is not None}
            if len(rule) == len(keys) and rule not in rules:
                rules.append(rule)
    return rules


def matches_dislike(design: dict, rules) -> bool:
    return any(all(design.get(key) == value for key, value in rule.items()) for rule in rules)


# Why the last designed render fell back to the classic slides, if it did.
last_render_problem: str | None = None


def render_slides(project_dir, data: dict, indices) -> list[Path]:
    """Draw the slides ``indices`` (0 = cover) and save them as PNGs.

    A designed style is drawn by the browser in one run; if that fails the
    classic Pillow slides are drawn instead, so a carousel always comes out.
    """
    global last_render_problem
    indices = sorted(set(indices))
    style = current_style(data)
    design = style.get("design")
    paths = {index: slide_path(project_dir, index) for index in indices}
    if design and indices:
        try:
            TD.render_slides(data, design, paths)
            last_render_problem = None
            return [paths[i] for i in indices]
        except TD.RenderError as exc:
            last_render_problem = str(exc)
    for index in indices:
        _render_classic(project_dir, data, index)
    return [paths[i] for i in indices]


def render_slide(project_dir, data: dict, index: int) -> Path:
    return render_slides(project_dir, data, [index])[0]


def _render_classic(project_dir, data: dict, index: int) -> Path:
    path = slide_path(project_dir, index)
    path.parent.mkdir(parents=True, exist_ok=True)
    style = current_style(data)
    if index == 0:
        image = draw_title_slide(data["cover"], style)
    else:
        image = draw_point_slide(
            index,
            data["points"][index - 1],
            last=index == POINT_COUNT,
            style=style,
            layout=point_layout(data["points"], style),
        )
    tmp = path.with_name(f"{path.stem}.{time.time_ns()}.tmp.png")
    image.save(tmp, "PNG", optimize=True)
    os.replace(tmp, path)
    return path


def render_all(project_dir, data: dict) -> list[Path]:
    return render_slides(project_dir, data, range(SLIDE_COUNT))


def render_missing(project_dir, data: dict) -> None:
    """Draw any slide whose PNG is missing, all in one run."""
    missing = [i for i in range(SLIDE_COUNT) if not slide_path(project_dir, i).is_file()]
    if missing:
        render_slides(project_dir, data, missing)
