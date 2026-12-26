"""Zooms on key lines (2.10.0): hard cuts between the normal framing and a closer one.

Everything here is decided on this PC from the thought units
(``semantic_boundaries``), the sound and the picture; nothing is sent anywhere.
The framing changes only in a silence and never next to Arabic. A stitched clip
changes framing at its joins in the same plan, so its own join zoom
(``clip_engine.JOIN_PUNCH_IN``) is not used and the two never stack.

Times are clip seconds; a plan is made again when the clip's parts change.
"""

from __future__ import annotations

import re
import subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

from .spoken_language import has_arabic_script, is_transliteration_candidate

VIDEO_HEIGHT = 1920
# Saved with a clip's zooms. 2 (2.12.0): the speaker is centred at every change.
PLAN = 2
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def _tokens(text: str) -> list[str]:
    return re.findall(r"[^\W_]+(?:['’][^\W_]+)*", str(text).replace("’", "'"))


# ---------------------------------------------------------------------------
# How strong a line is
# ---------------------------------------------------------------------------
_STRONG = re.compile(
    r"\b(?:why|how (?:can|could|do|does|did|many|much)|what if|truth|remember|important|imagine|never|always|nobody|no one|"
    r"nothing|everything|everyone|must|need|stop|only|lesson|secret|problem|afraid|death|die|"
    r"love|heart|forgive|mercy|hope|regret|worst|best|greatest|change|life|jannah|paradise|"
    r"dreams?|sacred|defend(?:ing)?|unit(?:e|ed|y)|rights?|justice|injustice|oppress(?:ed|ion)?|"
    r"sacrifice|struggle|fear|trust|responsib(?:le|ility)|duty|future|generations?|dignity|"
    r"blessings?|grateful|gratitude|patience|sincer(?:e|ity)|promise|warning|danger(?:ous)?|"
    r"mistake|reality|real|matters?|purpose|legacy|courage|honor|reward|grave|judgment)\b",
    re.IGNORECASE,
)
# People and things a listener can picture, instead of an idea (2.12.1).
_CONCRETE = re.compile(
    r"\b(?:child(?:ren)?|kids?|sons?|daughters?|parents?|mothers?|fathers?|mom|dad|wife|husband|"
    r"famil(?:y|ies)|brothers?|sisters?|students?|teachers?|schools?|curriculums?|curricula|youth|"
    r"neighbou?rs?|friends?|orphans?|homes?|house|money|jobs?|hospitals?|masjids?|mosques?)\b",
    re.IGNORECASE,
)
_FILLER = re.compile(
    r"\b(?:uh|um|you know|i mean|sort of|kind of|okay|ok|yani|like i said|et cetera)\b",
    re.IGNORECASE,
)


def line_strength(text: str) -> float:
    """How much a spoken line asks for attention, from its words alone."""
    words = _tokens(text)
    if not words or has_arabic_script(text):
        return 0.0
    score = 2.0 if "?" in text else 0.6 if "!" in text else 0.0
    score += min(3.0, 1.0 * len(set(m.group(0).lower() for m in _STRONG.finditer(text))))
    score += min(2.0, 1.0 * len(set(m.group(0).lower() for m in _CONCRETE.finditer(text))))
    if len(words) < 3:
        score -= 1.0
    return max(0.0, score - 0.8 * len(_FILLER.findall(text)))


# Strong in a sentence, but nothing to look at as one coloured word.
_ONLY_IN_A_LINE = frozenset(
    "why always never must need stop only everything everyone nothing nobody matter matters change "
    "real imagine remember reality".split()
)


def word_strength(word: str) -> float:
    """How well one word in lower case carries a caption by itself: 0, 1 or 2."""
    if word in _ONLY_IN_A_LINE:
        return 0.0
    if _CONCRETE.fullmatch(word):
        return 1.0
    return 2.0 if _STRONG.fullmatch(word) else 0.0


# The speaker turns to the point: "but the problem with this topic is ...".
_TURN = re.compile(
    r"(?:^|[.?!,;]\s*|\b(?:and|so)\s+)(?:but|however|instead)\b"
    r"|\b(?:the (?:problem|question|point|truth|reality|key|issue) (?:is|with|here)|that's why|"
    r"this is why|what (?:matters|this means))\b",
    re.IGNORECASE,
)
_SMALL = frozenset(
    "a an and are as at be been but by can could did do does for from get go going gonna got had has "
    "have he her him his how i i'm if in into is it it's its just know like me mean my no not now of "
    "on one or our out say said see she so some than that that's the their them then there these "
    "they they're think this those to too up us very want was we we're were what when where which "
    "who will with would yes yeah you you're your".split()
)


# A phrase can begin with these, so the framing may change just before them.
_PHRASE_START = frozenset(
    "a an all and as at because but even every for from he her his how i i'm if in into is it it's "
    "like my no not now on or our she so some that that's the their then there these they they're "
    "this those to until we we're what when where which while who why with without you you're "
    "your".split()
)
# Never after these: the phrase goes on ("the rights of / students").
_PHRASE_GOES_ON = frozenset(
    "a an and are as at be because been but by can could did do does every for from had has have "
    "her his i if in into is my no not of on or our she so some than that the their these they "
    "this those to very was we were what when where which who will with would you your".split()
)
LINE_SECONDS_LEAST = 2.5


def between_phrases(before: str, after: str, strict: bool = True) -> bool:
    """True when a change of framing between these two words splits no phrase (2.12.1).

    Without ``strict`` only small words are kept with what follows them.
    """
    if str(before).rstrip().endswith((".", ",", "?", "!", ";", ":")):
        return True
    last, first = _tokens(before), _tokens(after)
    if not last or not first:
        return True
    if last[-1].lower() in _PHRASE_GOES_ON:
        return False
    return not strict or first[0].lower() in _PHRASE_START


def spoken_lines(units, words) -> list[dict[str, Any]]:
    """The units as short lines, so a long sentence has its strength where it is said."""
    lines = []
    for unit in units:
        start, end = float(unit["start"]), float(unit["end"])
        said = [word for word in words if start - 0.05 <= (word["start"] + word["end"]) / 2 <= end + 0.05]
        cuts = [0]
        for number in range(1, len(said)):
            long_enough = (
                said[number]["start"] - said[cuts[-1]]["start"] >= LINE_SECONDS_LEAST
                and end - said[number]["start"] >= LINE_SECONDS_LEAST
            )
            if long_enough and between_phrases(said[number - 1]["text"], said[number]["text"]):
                cuts.append(number)
        if len(cuts) == 1:
            lines.append({"start": start, "end": end, "text": str(unit["text"])})
            continue
        for first, last in zip(cuts, [*cuts[1:], len(said)]):
            lines.append(
                {
                    "start": start if first == 0 else said[first]["start"],
                    "end": end if last == len(said) else said[last]["start"],
                    "text": " ".join(str(word["text"]).strip() for word in said[first:last]),
                }
            )
    return lines


def line_strengths(texts: list[str]) -> list[float]:
    """The strength of each line, knowing the lines around it (2.12.0).

    Added to ``line_strength``: a turn ("but the problem ..."), and a phrase
    said three times or more close together ("we defend ... we defend ...").
    """
    spoken = [[word.lower() for word in _tokens(text)] for text in texts]
    phrases = [
        [pair for pair in zip(words, words[1:]) if any(word not in _SMALL for word in pair)]
        for words in spoken
    ]
    result = []
    for number, text in enumerate(texts):
        score = line_strength(text)
        if spoken[number] and not has_arabic_script(text):
            score += 1.0 * bool(_TURN.search(text))
            near = [pair for line in phrases[max(0, number - 2) : number + 3] for pair in line]
            score += 1.5 * any(near.count(pair) >= 3 for pair in set(phrases[number]))
        result.append(score)
    return result


# ---------------------------------------------------------------------------
# Where the speaker's face is
# ---------------------------------------------------------------------------
FACE_SAMPLE_SECONDS = 0.5
HEAD_BEHIND = 0.4  # face widths, seen fully from the side


def head_top(face: dict[str, float]) -> float:
    """The detector's box starts at the forehead: hair, a kufi or a turban is above it."""
    return face["top"] - 0.6 * (face["bottom"] - face["top"])


def chin(face: dict[str, float]) -> float:
    """A beard reaches a little below the box."""
    return face["bottom"] + 0.12 * (face["bottom"] - face["top"])


def track_faces(ffmpeg, video, parts, progress_cb=None) -> list[dict[str, float]]:
    """The speaker's face twice a second, as shares of the source picture.

    ``[{"t", "x", "top", "bottom", "width"}]`` with ``t`` in source seconds and
    ``x`` the middle of the whole head: from the side, the back of the head and
    the turban are behind the face. A box far from where the face usually is (a
    listener, a cushion) is left out.
    """
    try:
        import cv2
        import numpy as np

        from . import face_look
    except Exception:
        return []

    def read(part):
        length = part["end"] - part["start"]
        try:
            result = subprocess.run(
                [ffmpeg, "-hide_banner", "-loglevel", "error", "-ss", f"{part['start']:.3f}",
                 "-t", f"{length:.3f}", "-i", str(video), "-an",
                 "-vf", f"fps=1/{FACE_SAMPLE_SECONDS:g}:round=up:start_time=0,scale=640:-2",
                 "-f", "image2pipe", "-c:v", "mjpeg", "-q:v", "3", "pipe:1"],
                stdin=subprocess.DEVNULL, capture_output=True, timeout=max(60, length * 4),
                creationflags=NO_WINDOW,
            )  # fmt: skip
        except (OSError, subprocess.SubprocessError):
            return []
        return [
            (round(part["start"] + number * FACE_SAMPLE_SECONDS, 2), b"\xff\xd8\xff" + data)
            for number, data in enumerate(result.stdout.split(b"\xff\xd8\xff")[1:])
        ]

    def as_face(moment, box, shape):
        high, wide = shape[:2]
        x, y, w, h = (float(value) for value in box[:4])
        left, right, nose = float(box[4]), float(box[6]), float(box[8])
        turned = (nose - (left + right) / 2) / max(1.0, abs(right - left))
        # The box in the measures of the finder used before 2.12.0, which the
        # rules for the head, the chin and the captions were made with.
        width = 0.93 * h
        middle = x + w / 2 - HEAD_BEHIND * width * max(-1.0, min(1.0, turned))
        return {
            "t": moment,
            "x": round(middle / wide, 4),
            "top": round((y + 0.05 * h) / high, 4),
            "bottom": round((y + 0.98 * h) / high, 4),
            "width": round(width / wide, 4),
        }

    faces = []
    for done, part in enumerate(parts, 1):
        for moment, data in read(part):
            picture = cv2.imdecode(np.frombuffer(data, dtype=np.uint8), cv2.IMREAD_COLOR)
            if picture is None:
                continue
            try:
                found = face_look.find(picture)
            except Exception as exc:
                print(f"[effects] The speaker's face could not be looked for: {exc}")
                return []
            faces.append([as_face(moment, box, picture.shape) for box in found])
        if progress_cb:
            progress_cb(done / len(parts))
    # The biggest face says where the speaker usually is; then the one there.
    usual = without_strays([max(some, key=lambda f: f["width"]) for some in faces if some])
    if not usual:
        return []
    x = sorted(face["x"] for face in usual)[len(usual) // 2]
    near = [without_strays(some, usual=usual) for some in faces if some]
    return [min(some, key=lambda face: abs(face["x"] - x)) for some in near if some]


def without_strays(faces: list[dict[str, float]], usual=None) -> list[dict[str, float]]:
    """Only the boxes near the usual place and size of the face."""
    usual = usual or faces
    if not usual:
        return []

    def middle(key):
        values = sorted(face[key] for face in usual)
        return values[len(values) // 2]

    x, top, width = middle("x"), middle("top"), middle("width")
    return [
        face
        for face in faces
        if abs(face["x"] - x) <= 0.12
        and abs(face["top"] - top) <= 0.18
        and 0.6 * width <= face["width"] <= 1.6 * width
    ]


# ---------------------------------------------------------------------------
# Zooms on key lines
# ---------------------------------------------------------------------------
ZOOM_LEVEL = 1.15
ZOOM_LEAST = 1.08  # a smaller step is hardly seen
# The closer framing enlarges the source at most this much. A 1080p video is
# already enlarged 1.78 times for a 9:16 clip and 2.04 times when zoomed.
MAX_ENLARGEMENT = 2.05
HOLD_SECONDS = (3.0, 5.5)  # each framing is held this long where pauses allow
SHORTENED_HOLD_SECONDS = 2.5
QUIET_BELOW_MEAN_DB = 12.0
QUIET_SECONDS = 0.12  # between two sentences
PAUSE_SECONDS = 0.2  # inside a sentence
# In an echoing hall the sound between two words never gets that quiet. This is
# used only where nothing better was found for longer than FAINT_AFTER_SECONDS.
# Only the picture changes there, so no sound can be cut off.
FAINT_BELOW_MEAN_DB, FAINT_SECONDS = 8.0, 0.1
# At the end of a sentence a short dip is enough, and between two words where
# the framing would otherwise be held longer than LONGEST_SECONDS.
DIP_BELOW_MEAN_DB, DIP_SECONDS = 5.0, 0.06
FAINT_AFTER_SECONDS = 5.0
LONGEST_SECONDS = 7.0
ARABIC_MARGIN = 1.0


def zoom_level(source_height: int | None) -> float:
    """1.15, less for a low-resolution source, 1.0 (none) when it would be soft."""
    if not source_height:
        return 1.0
    level = min(ZOOM_LEVEL, int(source_height) * MAX_ENLARGEMENT / VIDEO_HEIGHT)
    return round(level, 3) if level >= ZOOM_LEAST else 1.0


# ``is_transliteration_candidate`` only decides what Whisper hears twice, so it
# also takes short English lines without common words ("They've studied these").
_CLEARLY_ENGLISH = re.compile(
    r"\b(?:the|is|are|was|were|these|those|who|within|two|three|each|else|someone|everyone|"
    r"[a-z]+'(?:ve|ll|re|t|d)|[a-z]{3,}(?:ing|tions?|ments?|ness|ies|isms?|able|ous|ly|ful|days?|ed))\b",
    re.IGNORECASE,
)


def arabic_in_latin(text: str) -> bool:
    """A line of Arabic written in English letters."""
    return is_transliteration_candidate(text) and not _CLEARLY_ENGLISH.search(text)


def _arabic(text: str) -> bool:
    return has_arabic_script(text) or arabic_in_latin(text)


def sentence_breaks(units: list[dict[str, Any]], parts) -> list[tuple[float, float]]:
    """``(end of a sentence, start of the next)`` in source seconds.

    Never beside Arabic, so a recitation keeps one framing from its first word
    to its last.
    """
    breaks = []
    for before, after in zip(units, units[1:]):
        text = str(before["text"]).rstrip()
        complete = (
            before.get("ends_cleanly")
            or after.get("starts_cleanly")
            or text.endswith((".", "?", "!", "…"))  # also where the speaker trails off
        )
        if not complete or _arabic(text) or _arabic(str(after["text"])):
            continue
        end, start = float(before["end"]), float(after["start"])
        if any(part["start"] + 1 < end and start < part["end"] - 1 for part in parts):
            breaks.append((end, max(end, start)))
    return breaks


def _levels(ffmpeg, video, part):
    """Loudness of the part's sound in dB, one value per 20 ms."""
    import numpy as np

    result = subprocess.run(
        [ffmpeg, "-hide_banner", "-loglevel", "error", "-ss", f"{part['start']:.3f}",
         "-t", f"{part['end'] - part['start']:.3f}", "-i", str(video), "-vn", "-ac", "1",
         "-ar", "16000", "-f", "s16le", "pipe:1"],
        stdin=subprocess.DEVNULL, capture_output=True, timeout=120, creationflags=NO_WINDOW,
    )  # fmt: skip
    sound = np.frombuffer(result.stdout, dtype=np.int16).astype(np.float32) / 32768
    sound = sound[: len(sound) // 320 * 320].reshape(-1, 320)
    return 10 * np.log10((sound**2).mean(axis=1) + 1e-10) if len(sound) else None


def quiet_moment(
    levels,
    end: float,
    start: float,
    reach: float = 0.3,
    shortest: float = QUIET_SECONDS,
    below: float = QUIET_BELOW_MEAN_DB,
) -> float | None:
    """The middle of the silence between two words, or ``None`` without one.

    ``levels`` and times are from the start of the part. Whisper's word times
    can be a little off, so the sound decides: a cut is never put in a word.
    """
    import numpy as np

    limit = 10 * np.log10((10 ** (levels / 10)).mean()) - below
    first, last = max(0, int((end - reach) / 0.02)), int((start + reach) / 0.02) + 1
    runs, run = [], []
    for index in range(first, min(last, len(levels))):
        if levels[index] < limit:
            run.append(index)
        elif run:
            runs.append(run)
            run = []
    if run:
        runs.append(run)
    middle = (end + start) / 2
    runs = [run for run in runs if len(run) * 0.02 >= shortest]
    if not runs:
        return None
    run = max(runs, key=lambda run: len(run) * 0.02 - 0.5 * abs(sum(run) / len(run) * 0.02 - middle))
    return round((run[0] + run[-1] + 1) / 2 * 0.02, 3)


def arabic_passages(words: list[dict[str, Any]], units) -> list[tuple[float, float]]:
    """Where Arabic is heard, with ``ARABIC_MARGIN`` on both sides, in source seconds.

    Arabic words in a row are one passage, silences included. A sentence in
    transliterated Arabic counts as a whole; one with a few Arabic words does not.
    """
    passages: list[list[float]] = []
    before = False
    for word in words:
        now = has_arabic_script(str(word["text"]))
        if now and before:
            passages[-1][1] = float(word["end"])
        elif now:
            passages.append([float(word["start"]), float(word["end"])])
        before = now
    for unit in units:
        if arabic_in_latin(str(unit["text"])):
            passages.append([float(unit["start"]), float(unit["end"])])
    return [(a - ARABIC_MARGIN, b + ARABIC_MARGIN) for a, b in passages]


def spoken_pauses(words, units, parts, strict: bool = True) -> list[tuple[float, float]]:
    """``(end of a word, start of the next)`` between phrases, away from Arabic."""
    arabic = arabic_passages(words, units)
    pauses = []
    for before, after in zip(words, words[1:]):
        end = float(before["end"])
        start = max(end, float(after["start"]))
        inside = any(part["start"] + 1 < end and start < part["end"] - 1 for part in parts)
        inside = inside and between_phrases(before["text"], after["text"], strict)
        if inside and not any(a < start and end < b for a, b in arabic):
            pauses.append((end, start))
    return pauses


def cut_moments(ffmpeg, video, units, words, parts) -> tuple[list[float], set[float]]:
    """Moments in the clip (clip seconds) where the framing may change.

    ``(all of them, the ones inside a sentence)``. The end of a sentence is
    better; a pause inside one counts too (2.10.0), where the sound is quiet
    for longer, so it cannot be the short closing before a "t" or "k".
    """
    moments, inside, offset = set(), set(), 0.0
    breaks, pauses = sentence_breaks(units, parts), spoken_pauses(words, units, parts)
    others = spoken_pauses(words, units, parts, strict=False)
    for part in parts:
        try:
            levels = _levels(ffmpeg, video, part)
        except (OSError, subprocess.SubprocessError):
            levels = None
        length = part["end"] - part["start"]
        # The last number: only in a stretch longer than this without others.
        for places, reach, shortest, below, apart, longer in (
            (breaks, 0.3, QUIET_SECONDS, QUIET_BELOW_MEAN_DB, 0.0, 0.0),
            (pauses, 0.12, PAUSE_SECONDS, QUIET_BELOW_MEAN_DB, 0.5, 0.0),
            (breaks, 0.2, FAINT_SECONDS, FAINT_BELOW_MEAN_DB, 1.0, FAINT_AFTER_SECONDS),
            (breaks, 0.12, DIP_SECONDS, DIP_BELOW_MEAN_DB, 1.0, FAINT_AFTER_SECONDS),
            (pauses, 0.06, FAINT_SECONDS, FAINT_BELOW_MEAN_DB, 1.0, FAINT_AFTER_SECONDS),
            (pauses, 0.06, DIP_SECONDS, FAINT_BELOW_MEAN_DB, 2.0, LONGEST_SECONDS),
            (others, 0.12, PAUSE_SECONDS, QUIET_BELOW_MEAN_DB, 2.0, LONGEST_SECONDS),
            (others, 0.06, DIP_SECONDS, FAINT_BELOW_MEAN_DB, 2.0, LONGEST_SECONDS),
        ):
            for end, start in places:
                if levels is None or not part["start"] + 1 < end or not start < part["end"] - 1:
                    continue
                moment = quiet_moment(
                    levels, end - part["start"], start - part["start"], reach, shortest, below
                )
                if moment is None:
                    continue
                moment = round(offset + moment, 3)
                if places is breaks and not apart:
                    moments.add(moment)
                    continue
                if longer:
                    known = sorted({offset, offset + length, *moments})
                    before = max((k for k in known if k <= moment), default=offset)
                    after = min((k for k in known if k > moment), default=offset + length)
                    if after - before <= longer:
                        continue
                if all(abs(moment - other) > apart for other in moments):
                    moments.add(moment)
                    if places is not breaks:
                        inside.add(moment)
        offset += length
    return sorted(moments), inside


# How close, and how much room beside the face (in face widths from its middle).
# The first that fits is used: a smaller zoom is better than none (2.10.0).
LOWEST_CHIN = 0.74  # one line of captions still fits below it
ZOOM_STEPS = ((1.15, 0.72), (1.12, 0.72), (1.10, 0.66), (1.08, 0.62), (1.08, 0.54))
# The larger steps need the face seen this often: a speaker who turns or leans
# away while no detector sees it could leave the closer picture.
FACE_UNSEEN_SECONDS = 2.1


def seen_throughout(faces: list[dict[str, float]], start: float, end: float) -> bool:
    """True when the face was found all through ``start``-``end`` (by ``"start"``)."""
    times = [start, *(face["start"] for face in faces if start <= face["start"] <= end), end]
    return all(b - a <= FACE_UNSEEN_SECONDS for a, b in zip(times, times[1:]))


HALF_CROP = 1080 / 1920 * 9 / 16 / 2  # half the normal 9:16 crop, share of a 16:9 width


def middle_of(faces) -> float:
    places = sorted(face["x"] for face in faces)
    return places[len(places) // 2]


def normal_centre(faces, start: float, end: float, speaker_x: float) -> float:
    """The middle of the normal 9:16 crop for ``start``-``end`` (2.12.0)."""
    near = [face for face in faces if start - 0.3 <= face["start"] <= end + 0.3]
    if len(near) < 2:
        return speaker_x
    x = middle_of(near)
    left = min(face["x"] - 0.72 * face["width"] for face in near)
    right = max(face["x"] + 0.72 * face["width"] for face in near)
    if right - left <= 2 * HALF_CROP:
        x = max(right - HALF_CROP, min(left + HALF_CROP, x))
    return round(min(1 - HALF_CROP, max(HALF_CROP, x)), 5)


def normal_stretches(closer, joins, duration: float, faces, speaker_x: float):
    """``[{"start", "end", "x"}]``: the normal framing between the closer ones.

    Its middle changes only where the framing changes anyway, or at a join.
    """
    found, place = [], 0.0
    for item in [*closer, {"start": duration, "end": duration}]:
        edges = [place, *(join for join in joins if place < join < item["start"]), item["start"]]
        for a, b in zip(edges, edges[1:]):
            if b - a > 0.002:
                found.append({"start": a, "end": b, "x": normal_centre(faces, a, b, speaker_x)})
        place = item["end"]
    return found


def closer_framing(
    faces: list[dict[str, float]], level: float, room: float = 0.72
) -> dict[str, float] | None:
    """Centre and top of the closer crop that keeps these faces whole.

    The chin stays at the height it has in the normal framing, so the captions
    below it have the same room. ``None`` when a face would not fit.
    """
    if not faces:
        return None
    half = HALF_CROP / level
    left = min(face["x"] - room * face["width"] for face in faces)
    right = max(face["x"] + room * face["width"] for face in faces)
    # Centred on where the head is most of the time, with every place in it.
    x = max(right - half, min(left + half, middle_of(faces)))
    x = min(1 - half, max(half, x))
    if left < x - half or right > x + half:
        return None
    lowest = max(chin(face) for face in faces)
    # At 0 nothing is cut off above that the normal framing shows.
    top = max(0.0, min(lowest * (1 - 1 / level), min(head_top(face) for face in faces) - 0.01))
    if (lowest - top) * level > max(LOWEST_CHIN, lowest):
        return None
    return {
        "x": round(x, 5),
        "y": round(top, 5),
        "chin": round((lowest - top) * level, 4),
        "level": level,
    }


def best_framing(faces, start: float, end: float, most: float, speaker_x: float):
    """The closest framing for ``start``-``end`` that keeps the face whole, or ``None``.

    ``most`` is what the source allows. Where the face was not seen all the
    time only the smallest step is used, with room for every place the face
    has around that time. It takes under 4% off each side.
    """
    steps = [(min(level, most), room) for level, room in ZOOM_STEPS if min(level, most) >= ZOOM_LEAST]
    if not steps:
        return None
    if not faces:
        level = steps[-1][0]
        return {"x": round(speaker_x, 5), "y": 0.02, "chin": 0.0, "level": level}
    near = [face for face in faces if start - 0.3 <= face["start"] <= end + 0.3]
    if not seen_throughout(faces, start, end):
        around = [face for face in faces if start - 6 <= face["start"] <= end + 6]
        steps, near = steps[-2:], around or faces
    return next((crop for step in steps if (crop := closer_framing(near, *step))), None)


# How much the meaning counts against the rhythm (2.12.0; it was 1.0).
STRENGTH_WEIGHT = 2.0
OPENS_CLOSER_COST = 0.5
VISIBLE_JUMP_COST = 2.5  # a shortened pause that no change hides
OVERLONG_COST = 2.0  # each second longer than LONGEST_SECONDS
LINE_SECONDS = 4.0  # a line this long counts fully, a shorter one for less
MOST_SHARE = 1.5


def plan_zooms(
    duration: float,
    moments: list[float],
    joins: list[float],
    strength,
    framing,
    inside: set[float] = frozenset(),
    shortened: list[float] = (),
) -> list[dict[str, float]]:
    """The closer stretches of a clip: ``[{"start", "end", "x", "y", "chin"}]``.

    The framing changes at every chosen moment. The clip opens in the normal
    one, unless the closer one suits its first line clearly better.
    ``joins`` are always changes, which hides the jump. ``strength(a, b)`` is
    how strong the words between two moments are and ``framing(a, b)`` the crop
    for them (``None``: no closer framing there). ``inside`` are the moments
    inside a sentence, used only where they keep the rhythm. ``shortened`` are
    the joins where a pause was shortened: a change there hides the small jump,
    so it is preferred, and the framing may be held a little shorter.
    """
    shortest, longest = HOLD_SECONDS
    joins = [join for join in joins if 0 < join < duration]
    points = sorted({0.0, duration, *joins, *(m for m in (*moments, *shortened) if 0 < m < duration)})
    # A cut right beside a shortened pause would be two changes in a row.
    points = [
        p
        for p in points
        if p in joins
        or p in shortened
        or p in (0.0, duration)
        or all(abs(p - q) > 0.5 for q in shortened)
    ]
    fixed = {0.0, duration, *joins}
    average = strength(0.0, duration)
    # best[point][closer] = (cost, earlier point): the stretch before the point.
    best: list[dict[bool, tuple[float, int]]] = [{} for _ in points]
    # As if the other framing ended here.
    best[0] = {True: (0.0, -1), False: (OPENS_CLOSER_COST, -1)}
    crops: dict[tuple[int, int], dict[str, float] | None] = {}
    for last in range(1, len(points)):
        for first in range(last - 1, -1, -1):
            a, b = points[first], points[last]
            length = b - a
            least = SHORTENED_HOLD_SECONDS if a in shortened or b in shortened else shortest
            if length < least and not (a in fixed and b in fixed):
                continue
            jumps = sum(a < moment < b for moment in shortened)
            for closer in (False, True):
                if (not closer) not in best[first]:
                    continue
                cost = best[first][not closer][0] + 0.6 * max(0.0, length - longest)
                cost += OVERLONG_COST * max(0.0, length - LONGEST_SECONDS)
                cost += 0.4 * (b in inside) + VISIBLE_JUMP_COST * jumps
                if closer:
                    crops[first, last] = framing(a, b)
                    if crops[first, last] is None:
                        cost += 3.0
                    share = min(MOST_SHARE, length / LINE_SECONDS)
                    cost -= STRENGTH_WEIGHT * share * (strength(a, b) - average)
                if closer not in best[last] or cost < best[last][closer][0]:
                    best[last][closer] = (cost, first)
            if a in fixed:
                break  # a join is never skipped
    if not best[-1]:
        return []
    closer = min(best[-1], key=lambda state: best[-1][state][0])
    last, stretches = len(points) - 1, []
    while last > 0:
        first = best[last][closer][1]
        crop = crops.get((first, last)) if closer else None
        if crop:
            stretches.append({"start": points[first], "end": points[last], **crop})
        last, closer = first, not closer
    return stretches[::-1]


def stretches_in_part(stretches, offset: float, length: float) -> list[dict[str, Any]]:
    """One part's stretches in its own seconds.

    One that reaches the part's end has no end here: a part lasts whole frames,
    so its last frame can lie a little after the end that was asked for and
    would flash in the other framing.
    """
    found = []
    for item in stretches:
        if item["end"] <= offset + 0.002 or item["start"] >= offset + length - 0.002:
            continue
        found.append({
            **item,
            "start": round(max(0.0, item["start"] - offset), 3),
            "end": 1e5 if item["end"] >= offset + length - 0.05 else round(item["end"] - offset, 3),
        })  # fmt: skip
    return found


def zoom_filters(
    source: str,
    output: str,
    speaker_x: float,
    level: float,
    stretches,
    part: int = 0,
    centres=(),
) -> list[str]:
    """``filter_complex`` lines: the normal 9:16 crop, and the closer ones over it.

    ``stretches`` are in the seconds of ``source``: a whole clip, or one
    ``part`` of a stitched clip. Nothing is cut or joined here, so sound and
    picture cannot drift apart. ``centres`` (``normal_stretches``) move the
    normal crop to the speaker; without them it stays at ``speaker_x``.
    """

    def by_time(key, stretches):
        text = f"{stretches[-1][key]:.5f}"
        for item in stretches[-2::-1]:
            text = f"if(lt(t,{item['end'] - 0.004:.3f}),{item[key]:.5f},{text})"
        return text

    middle = f"({by_time('x', centres)})" if centres else f"{speaker_x:.5f}"
    normal = (
        "crop=w='trunc(ih*9/16/2)*2':h='trunc(ih/2)*2':"
        f"x='max(0,min(iw-ow,{middle}*iw-ow/2))':y=0,scale=1080:1920,setsar=1"
    )
    if not stretches or level <= 1.0:
        return [f"[{source}]{normal}[{output}]"]

    # FFmpeg fixes the size of a crop, so every step of zoom has its own.
    steps: dict[float, list] = {}
    for item in stretches:
        steps.setdefault(float(item.get("level", level)), []).append(item)
    names = [f"{part}_{number}" for number in range(len(steps))]
    lines = [
        f"[{source}]split={len(steps) + 1}[wide{part}]" + "".join(f"[near{name}]" for name in names),
        f"[wide{part}]{normal}[base{names[0]}]",
    ]
    for number, (name, (size, group)) in enumerate(zip(names, steps.items())):
        # Half a frame early, so rounding never leaves one frame in the old framing.
        shown = "+".join(
            f"gte(t,{item['start'] - 0.004:.3f})*lt(t,{item['end'] - 0.004:.3f})" for item in group
        )
        done = output if number == len(names) - 1 else f"base{names[number + 1]}"
        lines += [
            f"[near{name}]crop=w='trunc(ih*9/16/{size:.4f}/2)*2':h='trunc(ih/{size:.4f}/2)*2':"
            f"x='max(0,min(iw-ow,({by_time('x', group)})*iw-ow/2))':"
            f"y='max(0,min(ih-oh,({by_time('y', group)})*ih))',"
            f"scale=1080:1920:flags=lanczos,setsar=1[near_v{name}]",
            f"[base{name}][near_v{name}]overlay=enable='{shown}'[{done}]",
        ]
    return lines
