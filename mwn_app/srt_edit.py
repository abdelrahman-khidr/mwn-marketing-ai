"""SRT helpers for the combined clip editor (2.9.9).

Pure functions (no Qt, no Tk) so they are easy to test:
* ``parse_cues`` reads the editor's SRT text and remembers where each cue
  sits in it, so the editor can highlight the cue under the playhead and
  seek when a cue is double-clicked.
* ``find_in_captions`` finds text in caption lines only (the search box).
* ``plan_clip_edit`` decides what "Save" must do: nothing, a fast trim of the
  rendered clip (captions unchanged), or a re-render with the edited captions.
* ``encode_message`` / ``decode_message``: the one-line JSON protocol between
  the main window and the editor window.
"""

from __future__ import annotations

import json
import re
from typing import Any

TIME_RE = re.compile(
    r"(?P<sh>\d{1,2}):(?P<sm>\d{2}):(?P<ss>\d{2})[,.](?P<sms>\d{3})\s*-->\s*"
    r"(?P<eh>\d{1,2}):(?P<em>\d{2}):(?P<es>\d{2})[,.](?P<ems>\d{3})"
)
# Lines starting with this prefix carry protocol messages; anything else on
# the pipe (a library warning) is ignored.
MESSAGE_PREFIX = "MWN-EDITOR "
# Trim edges closer than this to the clip's ends count as "not trimmed".
TRIM_TOLERANCE = 0.05


def _seconds(h: str, m: str, s: str, ms: str) -> float:
    return int(h) * 3600 + int(m) * 60 + int(s) + int(ms) / 1000


def parse_cues(text: str) -> list[dict[str, Any]]:
    """Every cue with its times, caption text and character positions.

    ``block_start``/``block_end`` span the whole cue block in ``text``;
    ``time_start``/``time_end`` span its timing line. Blocks without a valid
    timing line are skipped.
    """
    cues = []
    # A block starts on a non-blank character and runs until a blank line.
    for match in re.finditer(r"[^\n](?:[^\n]|\n(?!\s*\n))*", text):
        block = match.group(0)
        if not block.strip():
            continue
        timing = TIME_RE.search(block)
        if not timing:
            continue
        caption = " ".join(
            line.strip() for line in block[timing.end():].splitlines() if line.strip()
        )
        cues.append(
            {
                "start": _seconds(timing["sh"], timing["sm"], timing["ss"], timing["sms"]),
                "end": _seconds(timing["eh"], timing["em"], timing["es"], timing["ems"]),
                "text": caption,
                "block_start": match.start(),
                "block_end": match.end(),
                "time_start": match.start() + timing.start(),
                "time_end": match.start() + timing.end(),
            }
        )
    return cues


def cue_at(cues: list[dict[str, Any]], seconds: float) -> int | None:
    """Index of the cue showing at ``seconds``, or ``None``."""
    for index, cue in enumerate(cues):
        if cue["start"] <= seconds < cue["end"]:
            return index
    return None


def cue_at_position(cues: list[dict[str, Any]], position: int) -> int | None:
    """Index of the cue whose block contains text position ``position``.

    A position in the blank lines between two cues belongs to the cue before.
    """
    found = None
    for index, cue in enumerate(cues):
        if cue["block_start"] <= position:
            found = index
        else:
            break
    return found


def find_in_captions(
    text: str, query: str, cues: list[dict[str, Any]] | None = None
) -> list[dict[str, int]]:
    """Every place ``query`` occurs in the caption text, ignoring case (2.9.11).

    Only caption lines are searched, not cue numbers or timing lines, so
    searching "00" or "2" finds words, not times. Each match is
    ``{"start", "end", "cue"}``: character positions in ``text`` and the index
    of its cue. Spaces in the query match any run of spaces or a line break.
    """
    words = query.split()
    if not words:
        return []
    pattern = re.compile(r"\s+".join(re.escape(word) for word in words), re.IGNORECASE)
    matches = []
    for index, cue in enumerate(parse_cues(text) if cues is None else cues):
        for found in pattern.finditer(text, cue["time_end"], cue["block_end"]):
            matches.append({"start": found.start(), "end": found.end(), "cue": index})
    return matches


def timing_problems(cues: list[dict[str, Any]], duration: float) -> list[str]:
    """Readable problems with cue timing (empty when fine)."""
    problems = []
    for number, cue in enumerate(cues, 1):
        if cue["end"] <= cue["start"]:
            problems.append(f"caption {number} ends before it starts")
        elif cue["start"] > duration + TRIM_TOLERANCE:
            problems.append(f"caption {number} starts after the clip ends")
    return problems


def plan_clip_edit(
    original_srt: str,
    edited_srt: str,
    duration: float,
    trim_start: float,
    trim_end: float,
    new_style: bool = False,
    sound_changed: bool = False,
    cut: bool = False,
    has_zooms: bool = False,
    zooms_changed: bool = False,
    zooms_chosen: bool = False,
) -> dict[str, Any]:
    """What saving the editor must do.

    Returns ``{"action": "none" | "sound" | "trim" | "render", "trimmed": bool,
    "captions_changed": bool, "new_style": bool, "sound_changed": bool,
    "zooms_changed": bool}``.
    ``cut`` says that parts inside the clip were cut out; that is saved like a
    trim. Changing only the sound never renders the clip again, also when
    ``new_style`` is on: a volume change must not change the look (2.9.57).
    Edited captions need a re-render from the source, which also applies any
    trim in the same pass.
    A trim alone is the fast trim of the rendered clip (same look), unless
    ``new_style`` asks for a new caption look, which needs a re-render (2.9.15).
    With nothing edited, ``new_style`` alone re-renders the clip in a new look
    (2.9.16); without it there is nothing to save.
    A trim of a clip with the zooms on key lines (``has_zooms``) needs a
    re-render too, so their rhythm fits the shorter clip (2.10.0). So does
    adding or removing them (``zooms_changed``). The zoom box is also ticked for
    an older clip without zooms, so when only the sound was edited they are
    added only if the user set the box (``zooms_chosen``).
    """
    trimmed = cut or trim_start > TRIM_TOLERANCE or trim_end < duration - TRIM_TOLERANCE
    captions_changed = edited_srt.strip() != original_srt.strip()
    if sound_changed and not (captions_changed or trimmed or (zooms_changed and zooms_chosen)):
        action = "sound"
    elif captions_changed or new_style or zooms_changed or (trimmed and has_zooms):
        action = "render"
    elif trimmed:
        action = "trim"
    else:
        action = "none"
    return {
        "action": action,
        "trimmed": trimmed,
        "captions_changed": captions_changed,
        "new_style": bool(new_style),
        "sound_changed": bool(sound_changed),
        "zooms_changed": bool(zooms_changed),
    }


def encode_message(payload: dict[str, Any]) -> str:
    return MESSAGE_PREFIX + json.dumps(payload, ensure_ascii=False) + "\n"


def decode_message(line: str) -> dict[str, Any] | None:
    line = line.strip()
    if not line.startswith(MESSAGE_PREFIX):
        return None
    try:
        payload = json.loads(line[len(MESSAGE_PREFIX) :])
    except json.JSONDecodeError:
        return None
    return payload if isinstance(payload, dict) else None
