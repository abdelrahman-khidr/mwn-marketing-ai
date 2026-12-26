"""Clips that capture the speaker's whole story, scored strictly for Islamic content.

Until 2.8.9 the analysis model saw the talk in 300 s windows, so a story that
crossed a window edge was never seen whole. In "Humanity of the Prophet ﷺ #2"
every clip started mid-story ("He had like multiple orchards…") or stopped
before the speaker's point.

With ChatGPT the whole talk fits in one request, and since 2.8.11 that is
the only request the route makes (plus the "who is he" check for a final clip
that opens on a pronoun). The talk is sent once, as compact ``ID text`` lines
with a time marker every 15 s, and one answer returns:

1. **the story map**: each story's set-up, events and payoff/lesson as unit-ID
   ranges and the people involved, validated by ``validate_story_map`` (real
   IDs, in order, without overlaps) and saved as ``story_map.json``;
2. **the clips**: a whole story when it fits the 60/120 s limit (90 s until
   2.8.15), otherwise its self-contained beats (the user chose "beats only" on
   2026-11-25), each with what a first-time viewer would still miss at its
   start or end (a clip missing something is rejected: the completeness check);
3. **strict scoring** for each clip: the hard gates it fails or is unsure
   about, and points for five weighted criteria that the code adds up.

The first design (2.8.10) used three requests and sent the talk's text up to
three times; for a 10-minute talk that was an estimated 15,000-20,000
tokens. The model never judges a hadith's authenticity, issues a ruling or
"corrects" the speaker; it judges whether the clip faithfully shows what the
speaker said.

Everything here is model-free except the message builder; the model is
called by ``clip_engine._story_highlight_scores``.
"""

from __future__ import annotations

import re
from typing import Any

from .semantic_boundaries import clean_segment, skip_opener, validate_candidate

# v3 (2.8.12): the same request also writes each clip's post copy.
# v4 (2.8.16): a clip for every story that fits; only "cannot_follow" rejects.
# v5 (2.8.16): every complete beat of a long story, not only the best one.
# v6 (2.8.17): opening_refers_to; mid-story starts move back to the set-up.
# v7 (2.9.0): stitched clips; the kept parts of a story, joined in spoken order.
# v8 (2.9.0): every story over the limit gets a stitched whole-story clip first.
# v9 (2.9.1): stitched clips keep the set-up and every event a later part refers to.
# v10 (2.9.1): stitched clips aim 10 s under the length limit.
# v11 (2.9.5): up to 15 clips, all that pass are kept; clips already made are
# listed so a later run finds other moments.
# v12 (2.9.6): no post copy in this request; it is written only when the user
# presses "Post text" on a clip they want to publish.
# v13 (2.11.1): a clip without a clean start or end is kept and flagged.
# v14 (2.15.0): the first and last line judged apart, for the score only.
STORY_MAP_VERSION = "story-map-v14"
# Stitched clips (2.9.0). The team's editors cut tangents, repetition and
# asides out of a story and join what is left; until 2.9.0 a clip was one
# continuous range. Parts stay in spoken order and inside one story (user
# decision, 2026-11-30): reordering could change what the speaker meant.
MAX_CLIP_SEGMENTS = 4
# A shorter part is a fragment, not a thought a viewer can follow.
MIN_SEGMENT_SECONDS = 3.0
# A cut that leaves out at least this much is worth a join; a smaller gap is
# kept, so the clip plays continuously there.
MIN_CUT_SECONDS = 2.0
# ChatGPT adds up the parts' lengths loosely: in the fourth "Humanity #2" run
# its stitched clips were 64 and 67 s at the 60 s limit. It is asked to aim
# this far under the limit (2.9.1).
STITCH_MARGIN_SECONDS = 10
STITCHED_REVIEW_NOTE = "stitched from {count} parts; check the cuts"
# The unit right after a part that is cut out must not open with one of
# these: leaving out a "but" or a condition changes what the speaker meant (G3).
QUALIFIER_OPENERS = (
    "but",
    "except",
    "unless",
    "however",
    "only if",
    "provided",
    "as long as",
    "although",
    "though",
    "yet",
    "otherwise",
    "إلا",
    "لكن",
)
# Story clips may follow each other directly (2.8.16). The 10 s gap between
# reels (MIN_REEL_GAP_SECONDS) kept window picks from splitting one scene;
# story clips are separate stories or complete beats, each checked for
# completeness. In a real run it dropped 3 of Jummah's 5 passing clips
# (93, 69, 67) because neighbouring stories end and start back to back.
STORY_CLIP_GAP_SECONDS = 0.0
# A 45-minute talk is about 50,000 characters; a longer transcript falls back
# to the window-based analysis instead of sending one huge request.
STORY_MAP_MAX_CHARS = 120_000
# The answer lists at most this many clips, best first. Every one that passes
# the checks is rendered (2.9.5, user decision 2026-12-03: as many good clips
# as possible from one request, instead of 5 of 6 and repeated Redos).
MAX_STORY_CLIPS = 15
# A time marker line every this many seconds lets the model judge clip length
# without a "| 4.3s |" on every line (about 12% of the request's tokens).
TIME_MARKER_SECONDS = 15
# Cheaper than "medium". The criteria are scored one by one, which keeps
# scores steadier than the single 0-100 number that needed "medium" in 2.8.9.
# "medium" since 2.9.1 (user decision, 2026-11-30): at "low" ChatGPT stitched
# clips in only some runs; at "medium" it stitched 3 of 5 (about 9,700 tokens
# per Redo instead of 6,500).
STORY_REASONING_EFFORT = "medium"
# The same cap as ``clip_engine.POST_MAX_CHARACTERS`` (a test checks they match).
POST_MAX_CHARACTERS = 700
# How well a first-time viewer can follow a clip. Only "cannot_follow" rejects
# it (2.8.16). Until then any text in missing_at_start/end rejected the clip,
# but ChatGPT always writes something there: real rejected notes were "does
# not identify who offered Musa the extra years" (Allah, obvious to viewers)
# and "explains this only indirectly", which left 1 clip per talk.
COMPLETENESS_LEVELS = ("complete", "minor_gap", "cannot_follow")

# Hard gates (prompts/story-completeness.md). Failing any one rejects a clip.
GATES = {
    "G1": "Complete quote",
    "G2": "Translation present",
    "G3": "Faithful to the speaker",
    "G4": "Rulings in context",
    "G5": "Right person",
    "G6": "Respect",
    "G7": "Sensitive topics",
}
GATE_QUESTIONS = {
    "G1": "starts or ends inside a Qur'an verse, a hadith's Arabic text, or its English "
    "translation",
    "G2": "Arabic recitation has no English meaning given within the clip",
    "G3": "the cut changes what the speaker meant: a condition, exception or 'but' left out, a "
    "question shown as a statement, or the speaker's own opinion shown as part of the hadith",
    "G4": "it states what is halal, haram, obligatory or forbidden without conditions or "
    "exceptions the speaker gave",
    "G5": "words or actions are attributed to the wrong person (the Prophet ﷺ, a companion, the "
    "speaker)",
    "G6": "it makes a sacred figure, verse or practice look trivial or mocked, or ends on a joke "
    "that undercuts the teaching",
    "G7": "takfir, sectarian disputes, politics, or criticism of a named living person without the "
    "speaker's full framing",
}
# An uncertain judgement on these gates keeps the clip but flags it for review
# (user decision, 2026-11-25).
REVIEW_GATES = ("G3", "G4", "G7")

# Weighted criteria, scored separately by the model and added up by the code.
CRITERIA = {
    "story_complete": 35,
    "clear_teaching": 25,
    "stands_alone": 20,
    "engagement": 15,
    "clean_audio": 5,
}
CRITERIA_QUESTIONS = {
    "story_complete": "set-up, events and payoff/lesson are all inside the clip",
    "clear_teaching": "one clear lesson, reminder or call to action a viewer can name",
    "stands_alone": "a viewer who has not seen the talk knows who, where and what",
    "engagement": "opens with a vivid scene, a question or an emotional beat",
    "clean_audio": "no long untranscribed stretch, no cut mid-word",
}
# The first and last line, judged apart (2.15.0). Points missing here lower the
# score that is shown, so the clips to post first stand out. They never decide
# whether a clip is made: that is done with the criteria above.
LINE_POINTS = 10
LINE_COST = 1.5  # what each missing point takes off the shown score
LINES = {
    "first_line": "the clip's first sentence, heard alone by someone scrolling past: 9-10 only if "
    "it is a claim, question, scene or warning that makes them stay; 5-6 clear but plain; 0-3 a "
    "warm-up ('I want to talk about'), a reference to earlier talk, or half a sentence",
    "last_line": "the clip's last sentence: 9-10 only if it lands the point and could be quoted; "
    "5-6 finished but flat; 0-3 it trails off, promises something not in the clip, or moves on",
}
# The user chose 60 (2026-11-25); scores below 60 + 5 are kept but flagged.
SCORE_CUTOFF = 60
BORDERLINE_POINTS = 5
# A criterion below this share of its weight is listed as "low" in considered.
LOW_CRITERION_SHARE = 0.5

_ARABIC = re.compile(r"[؀-ۿ]")
_LATIN = re.compile(r"[A-Za-z]")
_LETTER = re.compile(r"[A-Za-z؀-ۿ]")
_TOKEN = re.compile(r"\S+")
# An Arabic run this long is a quote or recitation, not an honorific such as
# "عليه الصلاة والسلام" or "إن شاء الله", which needs no translation.
QUOTE_MIN_WORDS = 5
# English words needed after a recitation for it to count as translated.
TRANSLATION_MIN_WORDS = 3
TRANSLATION_WINDOW_WORDS = 45
QUOTE_GAP_SECONDS = 1.5


def _clock(seconds: float) -> str:
    seconds = int(seconds)
    return f"{seconds // 60}:{seconds % 60:02d}"


def compact_talk_text(entries: list[dict[str, Any]]) -> str:
    """The talk as ``ID text`` lines with a ``[m:ss]`` line every 15 s.

    Units of bare punctuation are left out: they can never be a clip edge.
    """
    lines = []
    next_marker = None
    for index, item in enumerate(entries):
        text = " ".join(str(item["text"]).split())
        if not _LETTER.search(text):
            continue
        start = float(item["start"])
        if next_marker is None or start >= next_marker:
            lines.append(f"[{_clock(start)}]")
            next_marker = (int(start) // TIME_MARKER_SECONDS + 1) * TIME_MARKER_SECONDS
        lines.append(f"{index} {text}")
    lines.append(f"[{_clock(float(entries[-1]['end']))}] end" if entries else "")
    return "\n".join(lines)


# ---------------------------------------------------------------- the request

_RANGE_KEYS = (
    ("setup", "setup_start_id", "setup_end_id"),
    ("events", "events_start_id", "events_end_id"),
    ("payoff", "payoff_start_id", "payoff_end_id"),
)


def _criterion_item(weight: int) -> dict[str, Any]:
    return {
        "type": "object",
        "properties": {
            "points": {"type": "integer", "minimum": 0, "maximum": weight},
            "reason": {"type": "string"},
        },
        "required": ["points", "reason"],
        "additionalProperties": False,
    }


STORY_CLIPS_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "stories": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "title": {"type": "string"},
                    "people": {"type": "array", "items": {"type": "string"}},
                    "stands_alone": {"type": "boolean"},
                    **{key: {"type": "integer"} for _, a, b in _RANGE_KEYS for key in (a, b)},
                },
                "required": [
                    "title",
                    "people",
                    "stands_alone",
                    *[key for _, a, b in _RANGE_KEYS for key in (a, b)],
                ],
                "additionalProperties": False,
            },
        },
        "clips": {
            "type": "array",
            "maxItems": MAX_STORY_CLIPS,
            "items": {
                "type": "object",
                "properties": {
                    "story": {"type": "integer"},
                    "start_unit_id": {"type": "integer"},
                    "end_unit_id": {"type": "integer"},
                    "segments": {
                        "type": "array",
                        "minItems": 1,
                        "maxItems": MAX_CLIP_SEGMENTS,
                        "items": {
                            "type": "object",
                            "properties": {
                                "start_unit_id": {"type": "integer"},
                                "end_unit_id": {"type": "integer"},
                            },
                            "required": ["start_unit_id", "end_unit_id"],
                            "additionalProperties": False,
                        },
                    },
                    "cut_out": {"type": "string"},
                    "lesson": {"type": "string"},
                    "missing_at_start": {"type": "string"},
                    "missing_at_end": {"type": "string"},
                    "completeness": {"type": "string", "enum": list(COMPLETENESS_LEVELS)},
                    "opening_refers_to": {"type": "string"},
                    "gate_problems": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "properties": {
                                "gate": {"type": "string", "enum": list(GATES)},
                                "fails": {"type": "boolean"},
                                "reason": {"type": "string"},
                            },
                            "required": ["gate", "fails", "reason"],
                            "additionalProperties": False,
                        },
                    },
                    "scores": {
                        "type": "object",
                        "properties": {
                            name: _criterion_item(weight) for name, weight in CRITERIA.items()
                        },
                        "required": list(CRITERIA),
                        "additionalProperties": False,
                    },
                    **{name: _criterion_item(LINE_POINTS) for name in LINES},
                },
                "required": [
                    "story",
                    "start_unit_id",
                    "end_unit_id",
                    "segments",
                    "cut_out",
                    "lesson",
                    "missing_at_start",
                    "missing_at_end",
                    "completeness",
                    "opening_refers_to",
                    "gate_problems",
                    "scores",
                    *LINES,
                ],
                "additionalProperties": False,
            },
        },
    },
    "required": ["stories", "clips"],
    "additionalProperties": False,
}

# The system text is the same for every talk and length, so OpenAI can reuse
# it from its prompt cache; the length limit goes in the user message.
_GATE_LINES = "; ".join(f"{gate} fails if {GATE_QUESTIONS[gate]}" for gate in GATES)
_CRITERIA_LINES = "; ".join(
    f"{name} 0-{weight}: {CRITERIA_QUESTIONS[name]}" for name, weight in CRITERIA.items()
)
_LINE_LINES = "; ".join(f"{name} 0-{LINE_POINTS}: {text}" for name, text in LINES.items())
STORY_CLIPS_SYSTEM = (
    "You get a whole Islamic talk (English, Arabic or mixed) as lines 'ID text'; a line [m:ss] "
    "marks the time at that point. Work in three steps and answer in the JSON schema.\n"
    "1 STORIES: list the speaker's stories and teaching segments in order, without overlaps. "
    "For each: set-up (who, where, why), events and payoff/lesson as consecutive unit-ID ranges "
    "(setup_start_id <= setup_end_id < events_start_id <= events_end_id < payoff_start_id <= "
    "payoff_end_id; for a reflection use its middle as events); people as spelled in the "
    "transcript (never correct names); stands_alone. Skip the introduction, housekeeping, "
    "which books or scholars record a hadith, its grading or chain, and closing duas.\n"
    "2 CLIPS: Instagram Reels, each 25 s to the length limit (use the time markers). Give one "
    "clip for EVERY story that fits the limit (the whole story), and for each longer story EACH "
    "of its complete beats that has its own set-up and payoff (a long story usually has 2-4); "
    f"up to {MAX_STORY_CLIPS}, best first. Clips may follow each other but must not overlap. "
    "Do not leave a story or beat out because another one is better: the app checks them all "
    "and keeps every one that passes. A clip lets "
    "a viewer who has not seen the talk follow it from the first line to the last; never start "
    "mid-scene or stop before the point, and never start or end while the speaker is still "
    "describing a person or scene. story is the 1-based story number. completeness: "
    "'complete'; 'minor_gap' when a detail is missing that a viewer can still infer (that a "
    "hadith or Allah is meant, who 'they' are from the clip itself); 'cannot_follow' only when "
    "a viewer would be lost without the earlier talk. missing_at_start / missing_at_end name "
    "what is missing (empty if nothing). Opening with he/she/they is fine when the talk just "
    "named who that is; the app writes the name on screen. opening_refers_to: if the clip's "
    "first sentences use he/she/they/his/her/their before naming anyone, who that is, spelled "
    "exactly as the transcript spells it before the clip (never corrected); 'people in "
    "general' or 'not a person' when it is not one person; empty when there is no such "
    "pronoun.\n"
    "EDIT like a human video editor: a clip may keep only the strongest parts of its story and "
    "cut tangents, repetition, asides and filler between them. For EVERY story longer than the "
    "limit, first give one stitched clip of the whole story (its set-up, key events and "
    "payoff, cutting the rest), then its beats; also stitch a story that fits when it has a "
    "tangent or repetition a viewer would not miss. segments are the parts kept "
    f"(1-{MAX_CLIP_SEGMENTS}), in spoken order, all inside the clip's story, never overlapping; "
    "start_unit_id/end_unit_id are the first unit of the first part and the last unit of the "
    "last. Each part starts and ends on a complete sentence and lasts at least "
    f"{MIN_SEGMENT_SECONDS:.0f} s. The length limit applies to the parts added up; aim "
    f"{STITCH_MARGIN_SECONDS} s under it, since a clip over the limit is rejected. Never cut "
    "out a condition, exception or 'but', a Qur'an verse, a hadith or its translation, or "
    "anything the rest depends on; the joined parts must play as one story a first-time "
    "viewer can follow. The first part must say who is there and what is happening (the "
    "set-up with the people named). Never cut an event that a later part points back to: a "
    "payoff such as 'Allah made sure you had food' needs the meal itself in an earlier kept "
    "part. When the speaker addresses someone as 'you' (the Prophet, the audience), a kept "
    "part must make clear who. Judge completeness and the gates on the joined parts only, as "
    "a viewer who never heard what was cut. Use one part (start to end) when nothing is worth "
    "cutting. cut_out "
    "says in at most 12 words what was left out and why; empty for one part.\n"
    "3 CHECK each clip (the joined parts). gate_problems lists only gates that fail or that you are unsure about "
    f"(fails=false when unsure): {_GATE_LINES}. Then score each criterion with a reason of at "
    f"most 6 words: {_CRITERIA_LINES}. Then judge two lines strictly and apart from those "
    f"scores, with a reason of at most 8 words: {_LINE_LINES}. Most lines earn 4-7; use the whole "
    "scale so that clips differ. A weak line is never a reason to leave a clip out.\n"
    "Never judge whether a hadith is authentic, issue a ruling or correct the speaker: judge "
    "only whether the clip faithfully shows what the speaker said, in context. Keep titles and "
    "lessons to at most 12 words and gate reasons to at most 10."
)


def existing_unit_ranges(
    entries: list[dict[str, Any]], existing_spans: list[tuple[float, float]] | None
) -> list[tuple[int, int]]:
    """Unit-ID ranges covered by clips the project already has (2.9.5).

    ``existing_spans`` are ``(start, end)`` seconds. A unit counts when at
    least half of it lies inside a span. Ranges are merged and sorted.
    """
    ranges: list[tuple[int, int]] = []
    for span_start, span_end in existing_spans or []:
        ids = [
            index
            for index, entry in enumerate(entries)
            if min(float(entry["end"]), span_end) - max(float(entry["start"]), span_start)
            >= 0.5 * max(0.01, float(entry["end"]) - float(entry["start"]))
        ]
        if ids:
            ranges.append((ids[0], ids[-1]))
    merged: list[tuple[int, int]] = []
    for first, last in sorted(ranges):
        if merged and first <= merged[-1][1] + 1:
            merged[-1] = (merged[-1][0], max(merged[-1][1], last))
        else:
            merged.append((first, last))
    return merged


def story_clips_messages(
    entries: list[dict[str, Any]],
    max_seconds: int,
    existing_ranges: list[tuple[int, int]] | None = None,
) -> list[dict[str, str]]:
    """The story request. ``existing_ranges`` (unit IDs) are clips already made.

    They go in the user message only, so the system text stays cacheable; a
    few dozen tokens ask for other moments instead of the same clips again.
    """
    note = ""
    if existing_ranges:
        listed = ", ".join(f"{first}-{last}" for first, last in existing_ranges)
        note = (
            f"Clips already made (unit IDs): {listed}. Do not repeat them: give other "
            "stories, beats or stitched versions that are not mostly inside these ranges.\n"
        )
    return [
        {"role": "system", "content": STORY_CLIPS_SYSTEM},
        {
            "role": "user",
            "content": f"Clip length limit: {max_seconds} s.\n" + note + compact_talk_text(entries),
        },
    ]


# ---------------------------------------------------------------- the story map


def _as_id(value: Any, count: int) -> int | None:
    """``value`` if it is a real unit ID, else ``None`` (bools are not IDs)."""
    return value if type(value) is int and 0 <= value < count else None


def validate_story_map(
    raw: Any, entries: list[dict[str, Any]]
) -> tuple[list[dict[str, Any]], list[str]]:
    """Keep only stories with real unit IDs, in order, without overlaps.

    Returns ``(stories, problems)``. Each kept story has ``number``, the
    model's own 1-based number, which its clips refer to. Each problem says
    what was dropped and why, so ``story_map.json`` shows how much survived.
    """
    count = len(entries)
    stories: list[dict[str, Any]] = []
    problems: list[str] = []
    raw_stories = raw.get("stories") if isinstance(raw, dict) else None
    if not isinstance(raw_stories, list):
        return [], ["the answer has no story list"]
    for number, item in enumerate(raw_stories, 1):
        if not isinstance(item, dict):
            problems.append(f"story {number}: not an object")
            continue
        title = str(item.get("title", ""))[:120]
        label = f"story {number} ({title[:40]})"
        checked = {key: _as_id(item.get(key), count) for _, a, b in _RANGE_KEYS for key in (a, b)}
        bad = [key for key, value in checked.items() if value is None]
        if bad:
            problems.append(f"{label}: unknown unit IDs in {', '.join(bad)}")
            continue
        ids: dict[str, int] = {key: value for key, value in checked.items() if value is not None}
        parts_ok = all(ids[a] <= ids[b] for _, a, b in _RANGE_KEYS)
        between_ok = (
            ids["setup_end_id"] < ids["events_start_id"]
            and ids["events_end_id"] < ids["payoff_start_id"]
        )
        if not (parts_ok and between_ok):
            problems.append(f"{label}: set-up, events and payoff out of order or overlapping")
            continue
        first, last = ids["setup_start_id"], ids["payoff_end_id"]
        if stories and first <= stories[-1]["end_unit_id"]:
            problems.append(f"{label}: overlaps or precedes the story before it")
            continue
        stories.append(
            {
                "number": number,
                "title": title,
                "people": [str(p)[:60] for p in item.get("people") or [] if str(p).strip()][:8],
                "stands_alone": bool(item.get("stands_alone")),
                "start_unit_id": first,
                "end_unit_id": last,
                **{
                    name: {"start_unit_id": ids[a], "end_unit_id": ids[b]}
                    for name, a, b in _RANGE_KEYS
                },
            }
        )
    return stories, problems


def _short(text: str, size: int, tail: bool = False) -> str:
    text = " ".join(str(text).split())
    if len(text) <= size:
        return text
    return "…" + text[-size:] if tail else text[:size] + "…"


def _span(entries: list[dict[str, Any]], first: int, last: int) -> dict[str, Any]:
    text = " ".join(str(e["text"]) for e in entries[first : last + 1])
    return {
        "start_unit_id": first,
        "end_unit_id": last,
        "start": round(float(entries[first]["start"]), 2),
        "end": round(float(entries[last]["end"]), 2),
        "first_words": _short(text, 100),
        "last_words": _short(text, 100, tail=True),
    }


def readable_story_map(stories: list[dict[str, Any]], entries: list[dict[str, Any]]):
    """Stories with times and first/last words added, for ``story_map.json``."""
    return [
        {
            **{key: story[key] for key in ("number", "title", "people", "stands_alone")},
            **_span(entries, story["start_unit_id"], story["end_unit_id"]),
            **{
                name: _span(entries, story[name]["start_unit_id"], story[name]["end_unit_id"])
                for name, _, _ in _RANGE_KEYS
            },
        }
        for story in stories
    ]


# ---------------------------------------------------------------- clip choice


def clips_from_answer(
    raw: Any, stories: list[dict[str, Any]], entries: list[dict[str, Any]], max_seconds: int
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """The model's clips that survive the checks, and the ones that did not.

    A clip must lie inside a valid story, be one a first-time viewer can
    follow (``completeness`` is not ``cannot_follow``), and last 25 s to
    ``max_seconds``. Its edges move outward to clean unit edges
    (``validate_candidate``) where there are any; where not, the clip is kept
    with the edges it was given and flagged (``kept_edges``, 2.11.1). A clip
    is never padded with neighbouring units.
    Kept clips carry ``first`` / ``last`` and the model's own evaluation.
    """
    count = len(entries)
    by_number = {story["number"]: story for story in stories}
    chosen: list[dict[str, Any]] = []
    rejected: list[dict[str, Any]] = []
    seen: set[tuple[int, int]] = set()
    raw_clips = raw.get("clips") if isinstance(raw, dict) else None
    for item in raw_clips if isinstance(raw_clips, list) else []:
        if not isinstance(item, dict):
            continue
        first = _as_id(item.get("start_unit_id"), count)
        last = _as_id(item.get("end_unit_id"), count)
        lesson = str(item.get("lesson", ""))[:200]
        story = by_number.get(item.get("story"))

        def reject(step, reason, first=first, last=last, lesson=lesson, story=story):
            record = {
                "summary": lesson,
                "story": story["title"] if story else "",
                "rejected_at": step,
                "reason": reason,
                "final_score": None,
                "selected": False,
            }
            if first is not None and last is not None:
                record["start"] = round(float(entries[first]["start"]), 2)
                record["end"] = round(float(entries[last]["end"]), 2)
            raw_parts = item.get("segments")
            if isinstance(raw_parts, list) and len(raw_parts) > 1:
                # The parts the model proposed, so a rejected stitched clip
                # can be checked against the thought units (2.9.0).
                record["proposed_segments"] = [
                    [part.get("start_unit_id"), part.get("end_unit_id")]
                    for part in raw_parts
                    if isinstance(part, dict)
                ]
            rejected.append(record)

        if first is None or last is None or first > last:
            reject("story map", "unknown or reversed unit IDs")
            continue
        if story is None:
            reject("story map", "its story is missing or was invalid")
            continue
        if not story["start_unit_id"] <= first <= last <= story["end_unit_id"]:
            reject("story map", "outside its story")
            continue
        missing = "; ".join(
            f"{side}: {str(item.get(key) or '').strip()[:120]}"
            for side, key in (("start", "missing_at_start"), ("end", "missing_at_end"))
            if str(item.get(key) or "").strip()
        )
        level = item.get("completeness")
        if level not in COMPLETENESS_LEVELS:
            level = "minor_gap" if missing else "complete"
        if level == "cannot_follow":
            reject("completeness", "a first-time viewer cannot follow it: " + (missing or "-"))
            continue
        parts = _parts_from_item(item, first, last, count)
        if parts is None:
            reject("story map", "unknown, reversed or overlapping unit IDs in its parts")
            continue
        if not all(story["start_unit_id"] <= a <= b <= story["end_unit_id"] for a, b in parts):
            reject("story map", "a part lies outside its story")
            continue
        asked, edge_note = parts, ""
        if len(parts) > 1:
            parts, problem = stitched_parts(entries, story, asked, max_seconds)
        elif validate_candidate(entries, *asked[0], max_seconds) is None:
            problem = f"no complete 25-{max_seconds} s range with clean edges"
        else:
            problem = ""
        if problem:
            # A clean start and end are wanted, but never a reason to lose the clip.
            parts, edge_note = kept_edges(entries, story, asked, max_seconds)
            if not parts:
                reject("story map", problem)
                continue
        start_note = ""
        if len(parts) == 1:
            repaired = parts[0] if edge_note else validate_candidate(entries, *parts[0], max_seconds)
            repaired, start_note = reach_back_to_setup(entries, story, repaired, max_seconds)
            parts = [repaired]
        else:
            parts, start_note = reach_back_parts(entries, story, parts, max_seconds)
        key = tuple(parts)
        if key in seen:
            continue
        seen.add(key)
        repaired = (parts[0][0], parts[-1][1])
        whole = repaired[0] <= story["start_unit_id"] and repaired[1] >= story["end_unit_id"]
        chosen.append(
            {
                "first": repaired[0],
                "last": repaired[1],
                # The kept parts as (first, last) unit IDs; one part when
                # nothing is cut out (2.9.0).
                "segments": [list(part) for part in parts],
                "cut_out": str(item.get("cut_out", "")).strip()[:200] if len(parts) > 1 else "",
                "kind": "story" if whole else "beat",
                "story": story["title"],
                "summary": lesson,
                # A minor gap keeps the clip; the note is recorded in considered.
                "completeness": level,
                "missing": missing,
                # "extended back to the story's set-up" or "starts mid-story".
                "start_note": start_note,
                # Which edge is not a clean one, for the person who checks it.
                "edge_note": edge_note,
                # Who an opening he/she/they is, from the same answer (2.8.17).
                "opening_refers_to": str(item.get("opening_refers_to", "")).strip()[:80],
                "evaluation": {
                    "gate_problems": item.get("gate_problems"),
                    "scores": item.get("scores"),
                    **{name: item.get(name) for name in LINES},
                },
            }
        )
    return chosen, rejected


def _parts_from_item(item, first, last, count):
    """The clip's parts as ``[(first, last), ...]`` in order, or ``None`` when invalid.

    Without a ``segments`` list (answers before 2.9.0) the clip is one part.
    """
    raw = item.get("segments")
    if not isinstance(raw, list) or not raw:
        return [(first, last)]
    parts = []
    for segment in raw[:MAX_CLIP_SEGMENTS]:
        if not isinstance(segment, dict):
            return None
        a = _as_id(segment.get("start_unit_id"), count)
        b = _as_id(segment.get("end_unit_id"), count)
        if a is None or b is None or a > b:
            return None
        if parts and a <= parts[-1][1]:
            return None
        parts.append((a, b))
    return parts


def parts_seconds(entries: list[dict[str, Any]], parts) -> float:
    """Speech length of the kept parts added up."""
    return sum(float(entries[b]["end"]) - float(entries[a]["start"]) for a, b in parts)


def part_edges(entries, story, a, b, inward_start=True, inward_end=True):
    """Clean edges for one part of a stitched clip, or ``None``.

    Outward first, as for a whole clip, but never past the story. If that
    finds nothing, an edge at a join (``inward_start`` / ``inward_end``) may
    move inward instead: the speech on the other side of a join is cut
    anyway. The clip's own first start and last end never move inward. In the
    rendered "Humanity #2" clip, the first start moved in from "the Prophet
    tells him, what are you doing outside?" to "It's 12 o'clock noon.", and
    the user could not tell who was speaking to the Prophet ﷺ (2.9.1).
    """
    start, end = _clean_sides(entries, story, a, b, inward_start, inward_end)
    if start is None or end is None or start > end:
        return None
    return start, end


def _clean_sides(entries, story, a, b, inward_start, inward_end):
    """``part_edges`` one side at a time: ``None`` for a side with no clean edge."""
    low, high = story["start_unit_id"], story["end_unit_id"]
    a = min(skip_opener(entries, a), b)

    def find(index, step, limit, flag):
        while entries[index].get(flag, False) is False:
            if index == limit:
                return None
            index += step
        return index

    start = find(a, -1, low, "starts_cleanly")
    if start is None and inward_start:
        start = find(a, 1, b, "starts_cleanly")
    end = find(b, 1, high, "ends_cleanly")
    if end is None and inward_end:
        end = find(b, -1, a, "ends_cleanly")
    return start, end


def kept_edges(entries, story, parts, max_seconds):
    """Parts for a clip that has no clean edges within its length, and a note.

    A clip used to be left out then: 60 of 229 suggestions in 39 talks
    (2.11.1). Each edge is the clean one where there is one that fits, and
    otherwise the one that was asked for, which lies between two words. The
    end moves on when the speaker continues with a "but", and either end moves
    out of an Arabic quote. ``([], "")`` when the length itself does not fit.
    """
    count = len(parts)
    options = []
    for number, (a, b) in enumerate(parts):
        start, end = _clean_sides(entries, story, a, b, number > 0, number < count - 1)
        asked = (min(skip_opener(entries, a), b), b)
        clean = (asked[0] if start is None else start, b if end is None else end)
        options.append((clean, asked) if clean[0] <= clean[1] else (asked, asked))

    def fits(tried):
        return 25 <= parts_seconds(entries, tried) <= max_seconds and all(
            parts_seconds(entries, [part]) >= MIN_SEGMENT_SECONDS for part in tried
        )

    # A clean end matters more than a clean start.
    for start_from, end_from in ((0, 0), (1, 0), (0, 1), (1, 1)):
        tried = [(option[start_from][0], option[end_from][1]) for option in options]
        if any(a > b for a, b in tried):
            continue
        tried = _merged_parts(entries, tried)
        if fits(tried):
            break
    else:
        return [], ""
    for _step in range(3):
        first, last = tried[0][0], tried[-1][1]
        moved = list(tried)
        if quote_gate(entries, *tried[0]).startswith("starts") and first > story["start_unit_id"]:
            moved[0] = (first - 1, moved[0][1])
        follows = str(entries[last + 1]["text"]) if last + 1 < len(entries) else ""
        if follows and (
            _opens_with_qualifier(follows)
            or quote_gate(entries, *tried[-1]).startswith("ends")
        ):
            moved[-1] = (moved[-1][0], last + 1)
        if moved == tried or not fits(moved):
            break
        tried = moved
    rough = []
    if not entries[tried[0][0]].get("starts_cleanly", False):
        rough.append("start")
    if not entries[tried[-1][1]].get("ends_cleanly", False):
        rough.append("end")
    where = " and ".join(rough) or "cuts"
    return tried, f"no clean break was found for its {where}; check the first and last words"


def _merged_parts(entries, parts):
    """The parts, joined into one where they touch or leave out too little."""
    merged: list[tuple[int, int]] = []
    for a, b in parts:
        if merged:
            gap = float(entries[a]["start"]) - float(entries[merged[-1][1]]["end"])
            if a <= merged[-1][1] + 1 or gap < MIN_CUT_SECONDS:
                merged[-1] = (merged[-1][0], max(merged[-1][1], b))
                continue
        merged.append((a, b))
    return merged


def stitched_parts(
    entries: list[dict[str, Any]],
    story: dict[str, Any],
    parts: list[tuple[int, int]],
    max_seconds: int,
) -> tuple[list[tuple[int, int]], str]:
    """Clean, merged parts of a stitched clip and ``""``, or ``([], reason)``.

    Each edge of each part moves outward to the nearest clean unit edge
    inside the story; when there is none, an edge at a join moves inward to
    the nearest one inside the part (``part_edges``). Parts that then touch, or leave less than
    ``MIN_CUT_SECONDS`` out between them, are joined into one. The parts added
    up must last 25 s to ``max_seconds``, and each at least
    ``MIN_SEGMENT_SECONDS``.
    """
    cleaned = []
    for number, (a, b) in enumerate(parts, 1):
        repaired = part_edges(
            entries, story, a, b, inward_start=number > 1, inward_end=number < len(parts)
        )
        if repaired is None:
            return [], f"part {number} has no clean start or end inside its story"
        cleaned.append(repaired)
    merged = _merged_parts(entries, cleaned)
    for number, (a, b) in enumerate(merged, 1):
        if float(entries[b]["end"]) - float(entries[a]["start"]) < MIN_SEGMENT_SECONDS:
            return [], f"part {number} is shorter than {MIN_SEGMENT_SECONDS:.0f} s"
    total = parts_seconds(entries, merged)
    if not 25 <= total <= max_seconds:
        return [], f"the parts add up to {total:.0f} s, outside 25-{max_seconds} s"
    return merged, ""


def reach_back_parts(entries, story, parts, max_seconds):
    """``reach_back_to_setup`` for a stitched clip: its first part moves back to the set-up."""
    from .clip_context import opening_pronoun

    first, last = parts[0]
    if first <= story["start_unit_id"]:
        return parts, ""
    if not opening_pronoun(" ".join(str(e["text"]) for e in entries[first : last + 1])):
        return parts, ""
    extended = clean_segment(entries, story["start_unit_id"], last)
    if extended and extended[0] < first:
        moved = [extended, *parts[1:]]
        if parts_seconds(entries, moved) <= max_seconds:
            return moved, EXTENDED_NOTE
    return parts, MID_STORY_NOTE


def _opens_with_qualifier(text: str) -> str:
    words = [w.strip(".,;:!?\"'“”‘’").lower() for w in _words(text)[:3]]
    for opener in QUALIFIER_OPENERS:
        size = len(opener.split())
        if " ".join(words[:size]) == opener:
            return opener
    return ""


def cut_gate(entries: list[dict[str, Any]], parts) -> str:
    """G3 without a model for a stitched clip: the reason a cut drops a qualifier, or ``""``.

    The first unit left out after each kept part (except the last) must not
    open with "but", "unless", "except"…: cutting it would show the speaker's
    point without the condition they attached to it.
    """
    for number, (_a, b) in enumerate(parts[:-1], 1):
        if b + 1 < len(entries):
            opener = _opens_with_qualifier(str(entries[b + 1]["text"]))
            if opener:
                return f"the cut after part {number} leaves out a '{opener}'"
    return ""


def joins_quote_gate(entries: list[dict[str, Any]], parts) -> str:
    """G1 (``quote_gate``) at every edge of every kept part."""
    for number, (a, b) in enumerate(parts, 1):
        reason = quote_gate(entries, a, b)
        if reason:
            return reason if len(parts) == 1 else f"part {number} {reason}"
    return ""


MID_STORY_NOTE = "starts mid-story on an unnamed 'he/she/they'"
EXTENDED_NOTE = "start moved back to the story's set-up"


def reach_back_to_setup(
    entries: list[dict[str, Any]],
    story: dict[str, Any],
    clip: tuple[int, int],
    max_seconds: int,
) -> tuple[tuple[int, int], str]:
    """Move a clip that starts mid-story back to its story's set-up, if it still fits.

    The signal is an opening he/she/they that names nobody in a clip starting
    after the story's first unit. Real cases (2.8.16 check run): "He lived in
    a Medina a long time, he built wealth" (Humanity #2, 151 s, the story's
    set-up begins earlier with "So the Prophet said, let's go…") and "he goes
    back to Allah and he says…" (Mortality #1, 68 s). ChatGPT rated both
    complete. Returns the range and a note: ``EXTENDED_NOTE`` when moved,
    ``MID_STORY_NOTE`` when it does not fit (the clip is then flagged for
    review), or ``""``.
    """
    from .clip_context import opening_pronoun

    first, last = clip
    if first <= story["start_unit_id"]:
        return clip, ""
    text = " ".join(str(entry["text"]) for entry in entries[first : last + 1])
    if not opening_pronoun(text):
        return clip, ""
    extended = validate_candidate(entries, story["start_unit_id"], last, max_seconds)
    if extended and extended[0] < first:
        return extended, EXTENDED_NOTE
    return clip, MID_STORY_NOTE


# ---------------------------------------------------------------- deterministic gates


def _words(text: str) -> list[str]:
    return _TOKEN.findall(str(text))


def _is_arabic_word(word: str) -> bool:
    return bool(_ARABIC.search(word)) and not _LATIN.search(word)


def _arabic_tail(text: str) -> int:
    """Number of Arabic-script words at the end of ``text``."""
    count = 0
    for word in reversed(_words(text)):
        if _is_arabic_word(word):
            count += 1
        elif re.search(r"\w", word):
            break
    return count


def _arabic_head(text: str) -> int:
    count = 0
    for word in _words(text):
        if _is_arabic_word(word):
            count += 1
        elif re.search(r"\w", word):
            break
    return count


def _starts_latin(text: str) -> bool:
    for word in _words(text):
        if _LATIN.search(word):
            return True
        if _ARABIC.search(word):
            return False
    return False


def quote_gate(entries: list[dict[str, Any]], first: int, last: int) -> str:
    """G1 without a model: the reason a clip starts or ends inside a quote, or ``""``.

    Real example ("Humanity #2", units 63-64): "فَقَالَ فَهَمُّوا بِالْرُّجُوعِ فَإِذَا
    بِأَبِ الْهَيْثَمِ مُقْبِلِ" ◀ "They want to turn back. Abu Haylam is coming." A
    clip starting at the English line would cut the translation off its Arabic.
    """
    if first > 0:
        before = entries[first - 1]
        close = float(entries[first]["start"]) - float(before["end"]) < QUOTE_GAP_SECONDS
        tail = _arabic_tail(before["text"])
        if close and tail >= QUOTE_MIN_WORDS and _starts_latin(entries[first]["text"]):
            return "starts on the translation of the Arabic quote before it"
        if close and tail >= 1 and _arabic_head(entries[first]["text"]) >= QUOTE_MIN_WORDS - 2:
            return "starts inside an Arabic recitation"
    if last + 1 < len(entries):
        after = entries[last + 1]
        close = float(after["start"]) - float(entries[last]["end"]) < QUOTE_GAP_SECONDS
        tail = _arabic_tail(entries[last]["text"])
        if close and tail >= QUOTE_MIN_WORDS and _starts_latin(after["text"]):
            return "ends before the translation of its Arabic quote"
        if close and tail >= QUOTE_MIN_WORDS - 2 and _arabic_head(after["text"]) >= 1:
            return "ends inside an Arabic recitation"
    return ""


def translation_gate(text: str) -> str:
    """G2 without a model: the reason Arabic recitation lacks a translation, or ``""``.

    Extends ``MIN_CLIP_ENGLISH_SHARE``: a recitation of at least
    ``QUOTE_MIN_WORDS`` Arabic words needs ``TRANSLATION_MIN_WORDS`` English
    words soon after it, inside the clip. Honorifics ("عليه السلام") are shorter
    and need no translation. Only applied in mostly English talks.
    """
    words = _words(text)
    index = 0
    while index < len(words):
        if not _is_arabic_word(words[index]):
            index += 1
            continue
        end = index
        while end < len(words) and (
            _is_arabic_word(words[end]) or not re.search(r"\w", words[end])
        ):
            end += 1
        arabic_words = sum(1 for w in words[index:end] if _ARABIC.search(w))
        if arabic_words >= QUOTE_MIN_WORDS:
            following = words[end : end + TRANSLATION_WINDOW_WORDS]
            english = sum(1 for w in following if _LATIN.search(w))
            if english < TRANSLATION_MIN_WORDS:
                return f"{arabic_words} Arabic words with no English meaning after them in the clip"
        index = end
    return ""


# ---------------------------------------------------------------- scoring


def strict_score(
    evaluation: dict[str, Any] | None,
    deterministic_failures: dict[str, str],
    audio_problem: bool = False,
) -> dict[str, Any]:
    """Gates first, then the weighted criteria, added up by the code.

    ``evaluation`` is the model's ``{"gate_problems": [...], "scores": {...}}``
    for one clip. A gate it does not list passes. Returns ``score`` (0-100),
    ``passed``, ``gates_failed`` (names with reasons), ``review_reasons``,
    ``criteria`` and ``low_criteria``.
    """
    evaluation = evaluation if isinstance(evaluation, dict) else {}
    problems = evaluation.get("gate_problems")
    scores = evaluation.get("scores")
    problems = problems if isinstance(problems, list) else []
    scores = scores if isinstance(scores, dict) else {}
    failed = [f"{gate} {GATES[gate]}: {reason}" for gate, reason in deterministic_failures.items()]
    review = []
    for problem in problems:
        if not isinstance(problem, dict) or problem.get("gate") not in GATES:
            continue
        gate = problem["gate"]
        reason = str(problem.get("reason", ""))[:140]
        if gate in deterministic_failures:
            continue
        if problem.get("fails") is not False:
            failed.append(f"{gate} {GATES[gate]}: {reason}")
        elif gate in REVIEW_GATES:
            review.append(f"{gate} {GATES[gate]} uncertain: {reason}")
    points: dict[str, dict[str, Any]] = {}
    low = []
    score = 0
    for name, weight in CRITERIA.items():
        answer = scores.get(name)
        raw_points = answer.get("points") if isinstance(answer, dict) else None
        value = max(0, min(weight, int(raw_points))) if type(raw_points) is int else 0
        reason = str(answer.get("reason", ""))[:120] if isinstance(answer, dict) else "no answer"
        if name == "clean_audio" and audio_problem:
            value, reason = 0, "long untranscribed stretch"
        points[name] = {"points": value, "max": weight, "reason": reason}
        score += value
        if value < weight * LOW_CRITERION_SHARE:
            low.append(f"{name} {value}/{weight}: {reason}")
    if not scores:
        failed.append("scores: no answer")
    return {
        "score": score,
        "passed": not failed,
        "gates_failed": failed,
        "review_reasons": review,
        "criteria": points,
        "low_criteria": low,
    }


def judged_lines(evaluation: dict[str, Any] | None) -> dict[str, dict[str, Any]]:
    """``{"first_line": {"points", "reason"}, ...}``, only the lines that were judged."""
    judged = {}
    for name in LINES:
        answer = evaluation.get(name) if isinstance(evaluation, dict) else None
        points = answer.get("points") if isinstance(answer, dict) else None
        if type(points) is int:
            judged[name] = {
                "points": max(0, min(LINE_POINTS, points)),
                "reason": str(answer.get("reason", ""))[:120],
            }
    return judged


def shown_score(score: int, lines: dict[str, dict[str, Any]], cutoff: int) -> int:
    """``score`` less what weak first and last lines cost, for a clip that passed.

    Never below the cut-off, so a clip that is kept doesn't look refused.
    """
    lost = sum(LINE_POINTS - line["points"] for line in lines.values())
    return max(min(score, cutoff), round(score - LINE_COST * lost))


def short_reason(result: dict[str, Any]) -> str:
    """One line for the clip card: the first failed gate, else best and weakest criteria."""
    if result["gates_failed"]:
        return result["gates_failed"][0][:240]
    ranked = sorted(result["criteria"].items(), key=lambda item: item[1]["points"] / item[1]["max"])
    weakest, best = ranked[0], ranked[-1]
    return f"{best[1]['reason']}; weakest: {weakest[0]} {weakest[1]['reason']}"[:240]
