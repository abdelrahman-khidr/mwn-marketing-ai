"""Zooms on key lines (2.10.0): hard cuts between the normal framing and a closer one.

Everything here is decided on this PC from the thought units
(``semantic_boundaries``), the sound and the picture; nothing is sent anywhere.
The framing changes only in a silence and never next to Arabic. A stitched clip
changes framing at its joins in the same plan, so its own join zoom
(``clip_engine.JOIN_PUNCH_IN``) is not used and the two never stack.

Slow zooms (2.11.0) move the picture a little between those cuts. They stand
still during Arabic.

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
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def _tokens(text: str) -> list[str]:
    return re.findall(r"[^\W_]+(?:['’][^\W_]+)*", str(text).replace("’", "'"))


# ---------------------------------------------------------------------------
# How strong a line is
# ---------------------------------------------------------------------------
_STRONG = re.compile(
    r"\b(?:why|how|what if|truth|remember|important|imagine|never|always|nobody|no one|"
    r"nothing|everything|everyone|must|need|stop|only|lesson|secret|problem|afraid|death|die|"
    r"love|heart|forgive|mercy|hope|regret|worst|best|greatest|change|life|jannah|paradise)\b",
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
    if len(words) < 3:
        score -= 1.0
    return max(0.0, score - 0.8 * len(_FILLER.findall(text)))


# ---------------------------------------------------------------------------
# Where the speaker's face is
# ---------------------------------------------------------------------------
FACE_SAMPLE_SECONDS = 2.0


def head_top(face: dict[str, float]) -> float:
    """The detector's box starts at the forehead: hair, a kufi or a turban is above it."""
    return face["top"] - 0.6 * (face["bottom"] - face["top"])


def chin(face: dict[str, float]) -> float:
    """A beard reaches a little below the box."""
    return face["bottom"] + 0.12 * (face["bottom"] - face["top"])


def track_faces(ffmpeg, video, parts, progress_cb=None) -> list[dict[str, float]]:
    """The speaker's face every two seconds, as shares of the source picture.

    ``[{"t", "x", "top", "bottom", "width"}]`` with ``t`` in source seconds. A
    box far from where the face usually is (a listener, a cushion) is left out.
    """
    try:
        import cv2
        import numpy as np

        from .cover_generator import _agreed_face, _tilted_face_boxes

        cascade = str(Path(cv2.data.haarcascades) / "haarcascade_frontalface_default.xml")
    except Exception:
        return []

    def look(moment_and_picture):
        """``(moment, sure box, possible boxes, picture size)``"""
        moment, picture = moment_and_picture
        gray = cv2.imdecode(np.frombuffer(picture, dtype=np.uint8), cv2.IMREAD_GRAYSCALE)
        if gray is None:
            return moment, None, [], (1, 1)
        # One detector per picture: they cannot be shared between threads.
        boxes = cv2.CascadeClassifier(cascade).detectMultiScale(gray, 1.1, 6, minSize=(36, 36))
        if len(boxes) == 1:
            return moment, tuple(boxes[0]), [], gray.shape
        others = _tilted_face_boxes(gray)
        return moment, _agreed_face(others), [box[1:] for box in others], gray.shape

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
        x, y, w, h = (float(value) for value in box)
        high, wide = shape
        return {
            "t": moment,
            "x": round((x + w / 2) / wide, 4),
            "top": round(y / high, 4),
            "bottom": round((y + h) / high, 4),
            "width": round(w / wide, 4),
        }

    pictures = [picture for part in parts for picture in read(part)]
    faces, unsure = [], []
    with ThreadPoolExecutor(3) as pool:
        for number, (moment, box, others, shape) in enumerate(pool.map(look, pictures), 1):
            if box is not None:
                faces.append(as_face(moment, box, shape))
            elif others:
                unsure.append([as_face(moment, other, shape) for other in others])
            if progress_cb:
                progress_cb(number / len(pictures))
    faces = without_strays(faces)
    if len(faces) >= 3:
        # A face turned aside is often seen by one detector only. That is
        # enough where it has the size and height the face has all the time.
        for choices in unsure:
            likely = without_strays([*faces, *choices], usual=faces)[len(faces) :]
            if likely:
                faces.append(min(likely, key=lambda face: abs(face["x"] - faces[0]["x"])))
    return sorted(faces, key=lambda face: face["t"])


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
HOLD_SECONDS = (4.0, 7.0)  # each framing is held this long where pauses allow
SHORTENED_HOLD_SECONDS = 3.0
QUIET_BELOW_MEAN_DB = 12.0
QUIET_SECONDS = 0.12  # between two sentences
PAUSE_SECONDS = 0.2  # inside a sentence
# In an echoing hall the sound between two words never gets that quiet. This is
# used only where nothing better was found for longer than HOLD_SECONDS.
FAINT_BELOW_MEAN_DB, FAINT_SECONDS = 8.0, 0.1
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
            or (text.endswith((".", "?", "!")) and not text.endswith(".."))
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


def spoken_pauses(words: list[dict[str, Any]], units, parts) -> list[tuple[float, float]]:
    """``(end of a word, start of the next)`` everywhere away from Arabic."""
    arabic = arabic_passages(words, units)
    pauses = []
    for before, after in zip(words, words[1:]):
        end = float(before["end"])
        start = max(end, float(after["start"]))
        inside = any(part["start"] + 1 < end and start < part["end"] - 1 for part in parts)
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
    for part in parts:
        try:
            levels = _levels(ffmpeg, video, part)
        except (OSError, subprocess.SubprocessError):
            levels = None
        length = part["end"] - part["start"]
        for places, reach, shortest, below, apart in (
            (breaks, 0.3, QUIET_SECONDS, QUIET_BELOW_MEAN_DB, 0.0),
            (pauses, 0.12, PAUSE_SECONDS, QUIET_BELOW_MEAN_DB, 0.5),
            (pauses, 0.06, FAINT_SECONDS, FAINT_BELOW_MEAN_DB, 1.0),
        ):
            known = sorted({offset, offset + length, *moments})
            for end, start in places:
                if levels is None or not part["start"] + 1 < end or not start < part["end"] - 1:
                    continue
                moment = quiet_moment(
                    levels, end - part["start"], start - part["start"], reach, shortest, below
                )
                if moment is None:
                    continue
                moment = round(offset + moment, 3)
                if places is breaks:
                    moments.add(moment)
                    continue
                if apart == 1.0:  # the faint ones: only in a long stretch without others
                    before = max((k for k in known if k <= moment), default=offset)
                    after = min((k for k in known if k > moment), default=offset + length)
                    if after - before <= HOLD_SECONDS[1]:
                        continue
                if all(abs(moment - other) > apart for other in moments):
                    moments.add(moment)
                    inside.add(moment)
        offset += length
    return sorted(moments), inside


# How close, and how much room beside the face (in face widths from its middle).
# The first that fits is used: a smaller zoom is better than none (2.10.0).
LOWEST_CHIN = 0.74  # one line of captions still fits below it
ZOOM_STEPS = ((1.15, 0.72), (1.12, 0.72), (1.10, 0.66), (1.08, 0.62), (1.08, 0.54))
# The larger steps need the face seen this often: a speaker who turns or leans
# away while no detector sees it could leave the closer picture.
FACE_UNSEEN_SECONDS = 4.1


def seen_throughout(faces: list[dict[str, float]], start: float, end: float) -> bool:
    """True when the face was found all through ``start``-``end`` (by ``"start"``)."""
    times = [start, *(face["start"] for face in faces if start <= face["start"] <= end), end]
    return all(b - a <= FACE_UNSEEN_SECONDS for a, b in zip(times, times[1:]))


def closer_framing(
    faces: list[dict[str, float]], level: float, room: float = 0.72
) -> dict[str, float] | None:
    """Centre and top of the closer crop that keeps these faces whole.

    The chin stays at the height it has in the normal framing, so the captions
    below it have the same room. ``None`` when a face would not fit.
    """
    if not faces:
        return None
    half = 1080 / 1920 * 9 / 16 / 2 / level  # half the crop, share of a 16:9 width
    left = min(face["x"] - room * face["width"] for face in faces)
    right = max(face["x"] + room * face["width"] for face in faces)
    x = min(1 - half, max(half, (left + right) / 2))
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


def best_framing(faces, start: float, end: float, most: float, speaker_x: float, sizes=ZOOM_STEPS):
    """The closest framing for ``start``-``end`` that keeps the face whole, or ``None``.

    ``most`` is what the source allows. Where the face was not seen all the
    time only the smallest step is used, with room for every place the face
    has around that time. It takes under 4% off each side.
    """
    steps = [(min(level, most), room) for level, room in sizes if min(level, most) >= ZOOM_LEAST]
    if not steps:
        return None
    if not faces:
        level = steps[-1][0]
        return {"x": round(speaker_x, 5), "y": 0.02, "chin": 0.0, "level": level}
    near = [face for face in faces if start - 1 <= face["start"] <= end + 1]
    if not seen_throughout(faces, start, end):
        around = [face for face in faces if start - 6 <= face["start"] <= end + 6]
        steps, near = steps[-2:], around or faces
    return next((crop for step in steps if (crop := closer_framing(near, *step))), None)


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

    The clip opens in the normal framing and changes at every chosen moment.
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
    best[0] = {True: (0.0, -1)}  # as if a closer stretch ended here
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
                cost += 0.4 * (b in inside) + 0.7 * jumps
                if closer:
                    crops[first, last] = framing(a, b)
                    if crops[first, last] is None:
                        cost += 3.0
                    cost -= 1.0 * (strength(a, b) - average)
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


# ---------------------------------------------------------------------------
# Slow zooms
# ---------------------------------------------------------------------------
# With slow zooms a closer stretch ends at most this close: 2.14 times the
# pixels of a 1080p source, 5% more than a zoom that stands still.
SLOW_MAX_ENLARGEMENT = 2.14
SLOW_STEPS = ((1.20, 0.72), (1.17, 0.72), *ZOOM_STEPS)
SLOW_AMOUNT = 1.05  # how much closer a closer stretch gets
SLOW_AMOUNTS_WIDE = ((1.06, 0.6), (1.05, 0.56), (1.04, 0.54), (1.03, 0.52))
LEG_SECONDS = 8.0  # one movement, in or out; a longer stretch has more
LEG_LEAST_SECONDS = 2.0
FULL_LEG_SECONDS = 5.0  # a shorter movement goes less far, never faster


def slow_level(source_height: int | None) -> float:
    """How close a slow zoom may end, or 1.0 when the source allows no zoom."""
    if zoom_level(source_height) <= 1.0:
        return 1.0
    return round(min(SLOW_STEPS[0][0], int(source_height) * SLOW_MAX_ENLARGEMENT / VIDEO_HEIGHT), 3)


def movements(start: float, end: float, still, inwards: bool) -> list[list[float]]:
    """``[[from, to, place before, place after]]``: 0 is the wide end, 1 the close one.

    Nothing moves in the ``still`` stretches (Arabic); the picture waits where
    it is and goes on afterwards.
    """
    free, begin = [], start
    for a, b in sorted(still):
        if b <= begin or a >= end:
            continue
        if a > begin:
            free.append((begin, a))
        begin = max(begin, b)
    if begin < end:
        free.append((begin, end))
    spans = []
    for a, b in free:
        count = max(1, round((b - a) / LEG_SECONDS))
        if b - a >= LEG_LEAST_SECONDS:
            spans += [(a + (b - a) * n / count, a + (b - a) * (n + 1) / count) for n in range(count)]
    legs: list[list[float]] = []
    place = 0.0 if inwards or not spans else min(1.0, (spans[0][1] - spans[0][0]) / FULL_LEG_SECONDS)
    for a, b in spans:
        step = min(1.0, (b - a) / FULL_LEG_SECONDS)
        after = min(1.0, place + step) if inwards else max(0.0, place - step)
        legs.append([round(a, 3), round(b, 3), round(place, 4), round(after, 4)])
        place, inwards = after, after < 0.5
    return legs


def slow_wide(faces, start: float, end: float, speaker_x: float) -> dict[str, float] | None:
    """Where a slow zoom of the normal framing ends, with the face whole, or ``None``."""
    half = 1080 / 1920 * 9 / 16 / 2
    middle = min(1 - half, max(half, speaker_x))
    near = [face for face in faces if start - 1 <= face["start"] <= end + 1]
    if not seen_throughout(faces, start, end):
        near = [face for face in faces if start - 6 <= face["start"] <= end + 6] or faces
    for level, room in SLOW_AMOUNTS_WIDE:
        spare = half - half / level
        if not near:
            return {"x": round(middle, 5), "y": 0.0, "chin": 0.0, "level": 1.03}
        crop = closer_framing(near, level, room)
        if crop is None:
            continue
        # It stays inside the normal framing.
        x = min(middle + spare, max(middle - spare, crop["x"]))
        if all(abs(face["x"] - x) + room * face["width"] <= half / level for face in near):
            return {**crop, "x": round(x, 5)}
    return None


def add_slow_zooms(closer, duration: float, faces, speaker_x: float, still):
    """``(closer, wide)``: the closer stretches and the ones between them, moving.

    A moving stretch has ``legs`` (``movements``) and ``to``, the crop at their
    close end; its own ``x``, ``y`` and ``level`` are the wide end. Closer
    stretches move in as the point builds; the normal framing moves out again,
    except at the start of the clip. The last stretch always moves out.
    """
    moving, wide, passed = [], [], 0.0
    for item in [*closer, None]:
        until = item["start"] if item else duration
        if until - passed >= LEG_LEAST_SECONDS:
            legs = movements(passed, until, still, passed == 0.0 and until < duration)
            target = slow_wide(faces, passed, until, speaker_x) if legs else None
            if target:
                wide.append(
                    {"start": passed, "end": until, "x": speaker_x, "y": 0.0, "level": 1.0,
                     "chin": target["chin"], "legs": legs, "to": target}
                )  # fmt: skip
        if item is None:
            break
        passed = item["end"]
        close = {key: item[key] for key in ("x", "y", "level")}
        # A small zoom that also moved would hardly differ from the normal framing.
        legs = (
            movements(item["start"], item["end"], still, item["end"] < duration - 0.01)
            if item["level"] >= 1.13
            else []
        )
        if not legs:
            moving.append(item)
            continue
        level = round(item["level"] / SLOW_AMOUNT, 4)
        y = item["y"] * (1 - 1 / level) / (1 - 1 / item["level"])
        half = 1080 / 1920 * 9 / 16 / 2 / level
        x = min(1 - half, max(half, item["x"]))
        moving.append(
            {**item, "x": round(x, 5), "y": round(y, 5), "level": level, "legs": legs, "to": close}
        )
    return moving, wide


def _slow_filter(stretches, fps: float) -> str:
    """The FFmpeg filter that moves the picture inside one framing.

    ``perspective`` places the corners between pixels, so a slow movement does
    not tremble as it does with ``zoompan`` or ``crop``.
    """
    pieces: list[tuple[Any, ...]] = []
    corners = {"left": [], "right": [], "top": [], "bottom": []}
    for item in stretches:
        close, base = item["to"], item["level"]
        size = base / close["level"]
        width = 1080 / 1920 * 9 / 16  # of a 16:9 source
        left = ((close["x"] - width / 2 / close["level"]) - (item["x"] - width / 2 / base)) * base / width
        top = (close["y"] - item["y"]) * base
        left, top = min(1 - size, max(0.0, left)), min(1 - size, max(0.0, top))
        spots = {"left": left, "right": left + size - 1, "top": top, "bottom": top + size - 1}
        for number, (a, b, before, after) in enumerate(item["legs"]):
            pieces.append((a, b, before, spots, after, number))
    clock = f"on/{fps:.5f}"
    for name, full in (("left", "W"), ("right", "W"), ("top", "H"), ("bottom", "H")):
        text = ""
        for index in range(len(pieces) - 1, -1, -1):
            a, b, before, spots, after, _number = pieces[index]
            share = f"(1-cos(PI*clip(({clock}-({a:.3f}))/{b - a:.3f},0,1)))/2"
            place = f"{full}*{spots[name]:.6f}*({before:.4f}+{after - before:.4f}*{share})"
            if not text:
                text = place
                continue
            following = pieces[index + 1]
            # Between two stretches the other framing is shown: changed there, unseen.
            limit = following[0] if following[5] else (b + following[0]) / 2
            text = f"if(lt({clock},{limit:.3f}),{place},{text})"
        corners[name] = text if name in ("left", "top") else f"{full}+{text}"
    left, right, top, bottom = (corners[name] for name in ("left", "right", "top", "bottom"))
    return (
        f"perspective=x0='{left}':y0='{top}':x1='{right}':y1='{top}':"
        f"x2='{left}':y2='{bottom}':x3='{right}':y3='{bottom}':"
        "interpolation=cubic:sense=source:eval=frame"
    )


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
        own = {
            **item,
            "start": round(max(0.0, item["start"] - offset), 3),
            "end": 1e5 if item["end"] >= offset + length - 0.05 else round(item["end"] - offset, 3),
        }
        if item.get("legs"):
            own["legs"] = [[a - offset, b - offset, before, after] for a, b, before, after in item["legs"]]
        found.append(own)
    return found


def zoom_filters(
    source: str,
    output: str,
    speaker_x: float,
    level: float,
    stretches,
    part: int = 0,
    wide=(),
    fps: float = 30.0,
) -> list[str]:
    """``filter_complex`` lines: the normal 9:16 crop, and the closer ones over it.

    ``stretches`` (closer) and ``wide`` (slow zooms of the normal framing) are
    in the seconds of ``source``: a whole clip, or one ``part`` of a stitched
    clip. Nothing is cut or joined here, so sound and picture cannot drift apart.
    """
    normal = (
        "crop=w='trunc(ih*9/16/2)*2':h='trunc(ih/2)*2':"
        f"x='max(0,min(iw-ow,{speaker_x:.5f}*iw-ow/2))':y=0,scale=1080:1920,setsar=1"
    )
    if wide:
        normal += "," + _slow_filter(wide, fps)
    if not stretches or level <= 1.0:
        return [f"[{source}]{normal}[{output}]"]

    def by_time(key, stretches):
        text = f"{stretches[-1][key]:.5f}"
        for item in stretches[-2::-1]:
            text = f"if(lt(t,{item['end']:.3f}),{item[key]:.5f},{text})"
        return text

    # FFmpeg fixes the size of a crop, so every step of zoom has its own.
    steps: dict[tuple[float, bool], list] = {}
    for item in stretches:
        key = (float(item.get("level", level)), bool(item.get("legs")))
        steps.setdefault(key, []).append(item)
    names = [f"{part}_{number}" for number in range(len(steps))]
    lines = [
        f"[{source}]split={len(steps) + 1}[wide{part}]" + "".join(f"[near{name}]" for name in names),
        f"[wide{part}]{normal}[base{names[0]}]",
    ]
    for number, (name, ((size, _moves), group)) in enumerate(zip(names, steps.items())):
        # Half a frame early, so rounding never leaves one frame in the old framing.
        shown = "+".join(
            f"gte(t,{item['start'] - 0.004:.3f})*lt(t,{item['end'] - 0.004:.3f})" for item in group
        )
        moving = [item for item in group if item.get("legs")]
        moves = f",{_slow_filter(moving, fps)}:enable='{shown}'" if moving else ""
        done = output if number == len(names) - 1 else f"base{names[number + 1]}"
        lines += [
            f"[near{name}]crop=w='trunc(ih*9/16/{size:.4f}/2)*2':h='trunc(ih/{size:.4f}/2)*2':"
            f"x='max(0,min(iw-ow,({by_time('x', group)})*iw-ow/2))':"
            f"y='max(0,min(ih-oh,({by_time('y', group)})*ih))',"
            f"scale=1080:1920:flags=lanczos,setsar=1{moves}[near_v{name}]",
            f"[base{name}][near_v{name}]overlay=enable='{shown}'[{done}]",
        ]
    return lines
