"""The pace of a new clip (2.11.0): shorter pauses, a clean ending, a strong opening line.

A clip is a list of parts of the talk (``clip_engine.clip_timeline``), so all
three only change that list: a long pause is left out between two parts, and
the opening line is one more part in front, which is heard again in its place.
No word is ever removed from the middle of a clip. Everything is decided on
this PC from the transcript and the silences heard in the sound.
"""

from __future__ import annotations

import re
from typing import Any

from .effects import _tokens, arabic_passages
from .spoken_language import has_arabic_script, is_transliteration_candidate

# ---------------------------------------------------------------------------
# Long pauses
# ---------------------------------------------------------------------------
LONG_PAUSE_SECONDS = 0.6
# What stays of a long pause: after the last word and before the next one.
KEPT_AFTER, KEPT_BEFORE = 0.2, 0.15
# Sound between two words that is not in the transcript: perhaps a recitation
# Whisper left out, so the pauses around it stay.
UNKNOWN_SOUND_SECONDS = 1.0


def _blocked(start: float, end: float, passages) -> bool:
    return any(a < end and start < b for a, b in passages)


def long_pauses(parts, pauses, words, units) -> list[tuple[float, float]]:
    """The stretches of silence to leave out, in source seconds.

    ``pauses`` are the silences heard in the sound. Kept whole: a pause beside
    Arabic, one with a word in it (soft speech, not silence), and one beside
    sound that is missing from the transcript.
    """
    passages = arabic_passages(words, units)
    found = []
    for a, b in sorted((float(a), float(b)) for a, b in pauses or []):
        if b - a < LONG_PAUSE_SECONDS or _blocked(a, b, passages):
            continue
        if not any(part["start"] + 0.5 < a and b < part["end"] - 0.3 for part in parts):
            continue
        middle = (a + b) / 2
        if any(
            word["start"] > a + 0.1 and word["end"] < b - 0.1 and word["end"] - word["start"] > 0.05
            for word in words
        ):
            continue
        before = max((word["end"] for word in words if word["start"] < middle), default=a)
        after = min((word["start"] for word in words if word["start"] >= middle), default=b)
        silent = sum(max(0.0, min(d, after) - max(c, before)) for c, d in pauses)
        if after - before - silent > UNKNOWN_SOUND_SECONDS:
            continue
        found.append((round(a + KEPT_AFTER, 3), round(b - KEPT_BEFORE, 3)))
    return found


def without_pauses(parts, cuts) -> list[dict[str, float]]:
    """``parts`` with the silences in ``cuts`` left out."""
    kept = []
    for part in parts:
        start = part["start"]
        for a, b in cuts:
            if start < a and b < part["end"]:
                kept.append({"start": start, "end": a})
                start = b
        kept.append({"start": start, "end": part["end"]})
    return kept


def on_frames(parts, fps: float) -> list[dict[str, float]]:
    """``parts`` that begin and end between two pictures of the video.

    Each part then lasts a whole number of pictures. Otherwise sound and
    picture of every part differ by a few milliseconds, and after many joins
    the captions would be late.
    """

    def between(moment):
        return max(0.0, round(round(moment * fps) / fps - 0.002, 3))

    return [{"start": between(part["start"]), "end": between(part["end"])} for part in parts]


def is_shortened_pause(before, after, cuts) -> bool:
    """True when the join between two parts is one of the shortened pauses."""
    return any(
        abs(before["end"] - a) < 0.03 and abs(after["start"] - b) < 0.03 for a, b in cuts or []
    )


# ---------------------------------------------------------------------------
# A line said twice
# ---------------------------------------------------------------------------
# Only the very same words twice in a row, each time after a real pause: the
# speaker started again. A line said three times, a changed word ("lose hope,
# lose momentum") or a short sentence is said that way on purpose.
REPEAT_WORDS = (2, 14)
SHORT_SENTENCE_WORDS = 3
REPEAT_SECONDS = (1.0, 6.0)  # what one cut may save
REPEAT_PAUSE_SECONDS = 0.25
REPEATS_AT_MOST = 3
REPEAT_PART_SECONDS = 3.0  # what stays on both sides of a cut


def _plain(text) -> str:
    return re.sub(r"[^\w']", "", str(text).lower().replace("’", "'"))


def repeated_lines(parts, words, units, pauses) -> list[dict[str, Any]]:
    """The first of two identical lines, ``[{"start", "end", "text", "again"}]``.

    ``start``-``end`` is what to leave out, from silence to silence. Never
    beside Arabic, in a question or a prayer, or with a sacred name in it.
    """
    passages = arabic_passages(words, units)
    found = []
    for part in parts:
        said = [
            word
            for word in words
            if word["start"] >= part["start"] - 0.05
            and word["end"] <= part["end"] + 0.05
            and _plain(word["text"])
        ]
        plain = [_plain(word["text"]) for word in said]
        number = 1
        while number < len(said):
            for count in range(REPEAT_WORDS[1], REPEAT_WORDS[0] - 1, -1):
                again, after = number + count, number + 2 * count
                line = plain[number:again]
                if after > len(said) or plain[again:after] != line:
                    continue
                cut = _repeat_cut(part, said, plain, number, count, pauses, passages)
                if cut:
                    found.append(cut)
                number = after - 1
                break
            number += 1
    # The longest ones when there are many: every cut can be seen.
    found = sorted(found, key=lambda cut: cut["start"] - cut["end"])[:REPEATS_AT_MOST]
    kept, last = [], None
    for cut in sorted(found, key=lambda cut: cut["start"]):
        if last is None or cut["start"] - last >= REPEAT_PART_SECONDS:
            kept.append(cut)
            last = cut["end"]
    return kept


def _repeat_cut(part, said, plain, number, count, pauses, passages):
    again, after = number + count, number + 2 * count
    line = plain[number:again]
    text = " ".join(str(word["text"]).strip() for word in said[number:again])
    if len(set(line)) == 1 or plain[after : after + count] == line or plain[max(0, number - count) : number] == line:
        return None  # said three times
    if (_ENDS_SENTENCE.search(text) and count <= SHORT_SENTENCE_WORDS) or "?" in text:
        return None
    if has_arabic_script(text) or is_transliteration_candidate(text) or _SACRED_NAME.search(text):
        return None
    if re.search(r"\b(?:allah|lord|amen|ameen|amin)\b", text, re.IGNORECASE):
        return None

    def pause(place):
        """The longest silence between the word at ``place`` and the one before it.

        Whisper stretches words into the silence beside them, so a word is
        where the sound is: the left one is heard before the silence and the
        right one after it. Otherwise the cut could take a "but" with it.
        """
        left, right = said[place - 1], said[place]
        heard_until = max(right["end"], said[place + 1]["start"])
        near = [
            (a, b)
            for a, b in pauses or []
            if left["start"] < a - 0.05
            and a < right["start"] + 0.15
            and b > left["end"] - 0.3
            and heard_until > b + 0.05
        ]
        a, b = max(near, key=lambda item: item[1] - item[0], default=(0.0, 0.0))
        return (a, b) if b - a >= REPEAT_PAUSE_SECONDS else None

    before, between = pause(number), pause(again)
    if not before or not between or before == between:
        return None
    start = min(before[0] + KEPT_AFTER, (before[0] + before[1]) / 2)
    end = max(between[1] - KEPT_BEFORE, (between[0] + between[1]) / 2)
    if not REPEAT_SECONDS[0] <= end - start <= REPEAT_SECONDS[1]:
        return None
    if start - part["start"] < REPEAT_PART_SECONDS or part["end"] - end < REPEAT_PART_SECONDS:
        return None
    if _blocked(start - 0.5, end + 0.5, passages):
        return None
    return {
        "start": round(start, 3),
        "end": round(end, 3),
        "text": text,
        "again": " ".join(str(word["text"]).strip() for word in said[again:after]),
        # When the first word of each is said: for the captions.
        "first_words": [said[number]["start"], said[again]["start"]],
    }


def move_words_to_sound(segments, cuts) -> None:
    """Time the first word of both lines after the silence before it.

    Whisper often starts it in the silence, on the other side of the cut, and
    its caption would then be shown with the wrong words.
    """
    for cut in cuts:
        for moment, start in zip(cut["first_words"], (cut["start"], cut["end"])):
            for segment in segments:
                for word in segment.get("words") or []:
                    if abs(float(word["start"]) - moment) < 0.001 and float(word["start"]) < start:
                        word["start"] = start
                        word["end"] = max(float(word["end"]), start + 0.15)


# ---------------------------------------------------------------------------
# A clean ending
# ---------------------------------------------------------------------------
END_HOLD_SECONDS = 1.0  # the picture stays this long after the last word
FRAGMENT_WORDS = 3
_ENDS_SENTENCE = re.compile(r"(?<!\.)[.?!][\"'”’)]*$")


def clean_speech_end(start: float, end: float, words, pauses) -> float:
    """Where the last complete sentence of ``start``-``end`` ends.

    Only a few words that begin a new sentence after a pause are left out
    ("… short term memory. We"). Anything longer is the end that was chosen.
    """
    said = [word for word in words if word["start"] >= start - 0.05 and word["end"] <= end + 0.05]
    if len(said) < 20 or _ENDS_SENTENCE.search(str(said[-1]["text"]).strip()):
        return end
    for count in range(1, FRAGMENT_WORDS + 1):
        last, first = said[-count - 1], said[-count]
        if has_arabic_script(str(first["text"])) or has_arabic_script(str(last["text"])):
            return end
        silence = max(
            (
                min(b, first["start"] + 0.3) - max(a, last["end"] - 0.3)
                for a, b in pauses or []
                if a < first["start"] + 0.3 and b > last["end"] - 0.3
            ),
            default=0.0,
        )
        finished = bool(_ENDS_SENTENCE.search(str(last["text"]).strip()))
        if silence >= (0.25 if finished else 1.0):
            return round(float(last["end"]), 3)
    return end


def shorter_tail(speech_end: float, end: float, pauses) -> float:
    """The clip's end, at most ``END_HOLD_SECONDS`` after the voice stops."""
    quiet = next((a for a, b in sorted(pauses or []) if b >= end - 0.1 and a >= speech_end - 0.3), None)
    if quiet is None:
        return end
    return round(min(end, max(quiet, speech_end) + END_HOLD_SECONDS), 3)


# ---------------------------------------------------------------------------
# The opening line
# ---------------------------------------------------------------------------
OPENING_SECONDS = (1.8, 6.5)
OPENING_WORDS = 6
# A line this close to the start is heard in time anyway.
OPENING_AFTER_SECONDS = 10.0
# Words that lean on what was said before: alone, the line would be unclear.
_LEANS_BACK = re.compile(
    r"^(?:and|but|so|because|or|nor|then|also|which|that|that's|this|these|those|it|it's|its|"
    r"he|he's|she|she's|they|they're|they've|him|her|his|their|them|there|there's|here|"
    r"just|let's|not|i|i'm|i'll|im|"
    r"no|yes|yeah|well|now|like|as|than|too|otherwise|anyway|anyways|again|even|such|"
    r"to|of|in|with|for|from|by|at|on|when|where|who|while|until|unless|though|although)$",
    re.IGNORECASE,
)
_UNCLEAR = re.compile(
    r"\b(?:he|she|him|her|his|hers|they|them|their|theirs|they're|they've|he's|she's|"
    r"said|says|say|saying|told|asked|narrated|hadith|ayah|verse|quran|qur'an|"
    r"these things|this thing|that one|this one|do that|doing that|does that|did that|do this|"
    r"doing this|with that|is that|that's what|that point|that generation|knowing that|that to|(?:for|of|about|like|after|before) that|either|here|"
    r"look it up|show me|for example|the examples?|fika|qala|faqala|qul)\b|\bit\W*$|"
    r"\bthis\b(?! (?:ramadan|year|world|life|dunya|city|country|community|ummah|masjid|month))|"
    # A sentence that stops at "is not" or "you do" was finished by the one before it.
    r"\b(?:is|isn't|was|wasn't|are|aren't|not|do|don't|does|doesn't|can|can't)[.!?]|^\W*\w+\?",
    re.IGNORECASE,
)
# The speaker quotes a view, or answers one: alone it could say the opposite.
_NOT_THE_VIEW = re.compile(
    r"\b(?:some people|people think|you think|you might|you may|i know you|they think|"
    r"i'm not saying|im not saying|misquote|supposedly|as if|kidding|joking|joke)\b",
    re.IGNORECASE,
)
_ANSWERED = re.compile(
    r"^\W*(?:no\b|not\b|but\b|wrong|false|of course not|that's not|that is not|astagh)", re.IGNORECASE
)
_SACRED_NAME = re.compile(r"ﷺ|\bprophet|\brasul|\bmessenger|\bsahab|\bcompanion", re.IGNORECASE)


# What makes a line stop somebody: each kind counts once.
_POINTS = (
    r"\b(?:you|your|you're|you'll|you've|yourself)\b",
    r"\b(?:don't|never|nothing|nobody|no one|isn't|aren't|not|instead|only|stop)\b",
    r"\b(?:if you|once you|the moment|when you|every time|imagine|what if|the day)\b",
    r"\d|%|\b(?:half|thousands?|millions?|hundreds?|number (?:one|two))\b",
    r"\b(?:truth|secret|problem|afraid|death|die|dies|dying|love|heart|hearts|forgive|mercy|hope|"
    r"regret|worst|best|greatest|most|biggest|ruin|lose|lost|doomed|save|saved|too late|impossible|"
    r"important|jannah|paradise|punishment|lesson|mistake)\b",
)
# Fewer points than this and the clip opens as it does now. A transcript without
# full stops shows less surely where a sentence begins and ends.
OPENING_POINTS, OPENING_POINTS_UNSURE = 2.0, 3.0


def line_points(text: str) -> float:
    """How likely a line is to stop somebody who is scrolling."""
    return float(sum(bool(re.search(kind, text, re.IGNORECASE)) for kind in _POINTS))


def opening_lines(parts, units, words, pauses, hook: str = "") -> list[dict[str, Any]]:
    """The clip's strong lines that can stand alone, the strongest first.

    ``[{"start", "end", "text", "said", "score"}]`` in source seconds. Each is a
    complete sentence between two real silences, without Arabic, a quotation,
    a pronoun for somebody named earlier, or an answer right after it that
    turns it around. ``hook`` is the summary the clip already has.
    """
    offset, found = 0.0, []
    wanted = {word.lower() for word in _tokens(hook) if len(word) > 3}
    units = sorted(units, key=lambda unit: unit["start"])
    places = {}
    for part in parts:
        for number, unit in enumerate(units):
            if part["start"] - 0.1 <= unit["start"] and unit["end"] <= part["end"] + 0.1:
                places[number] = offset + unit["start"] - part["start"]
        offset += part["end"] - part["start"]
    for first in places:
        if places[first] < OPENING_AFTER_SECONDS:
            continue
        for last in range(first, min(first + 3, len(units))):
            if last not in places:
                break
            if abs(places[last] - places[first] - units[last]["start"] + units[first]["start"]) > 0.01:
                break  # another part of the talk
            line = _checked_line(units, first, last, words, pauses)
            if line is None:
                continue
            said = {word.lower() for word in _tokens(line["text"]) if len(word) > 3}
            score = line_points(line["text"])
            score += 2.0 * len(said & wanted) / max(3, len(wanted)) if wanted else 0.0
            score += 0.5 * (3.0 <= line["end"] - line["start"] <= 5.5)
            sure = _ENDS_SENTENCE.search(line["text"])
            if score >= (OPENING_POINTS if sure else OPENING_POINTS_UNSURE):
                found.append({**line, "score": round(score, 2)})
    return sorted(found, key=lambda line: -line["score"])


def _long_silence(pauses, moment: float) -> bool:
    """A silence that ends a sentence, for a transcript without full stops."""
    return any(b - a >= 0.7 and a - 0.3 <= moment <= b + 0.3 for a, b in pauses or [])


def _checked_line(units, first, last, words, pauses):
    start, end = float(units[first]["start"]), float(units[last]["end"])
    if end - start > OPENING_SECONDS[1] + 1:
        return None
    text = " ".join(str(unit["text"]).strip() for unit in units[first : last + 1])
    said = _tokens(text)
    if len(said) < OPENING_WORDS or _LEANS_BACK.match(said[0]):
        return None
    if has_arabic_script(text) or is_transliteration_candidate(text) or _SACRED_NAME.search(text):
        return None
    if _UNCLEAR.search(text) or _NOT_THE_VIEW.search(text) or "..." in text or "…" in text:
        return None
    before = units[first - 1] if first else None
    after = units[last + 1] if last + 1 < len(units) else None
    if not _ENDS_SENTENCE.search(text) and not _long_silence(pauses, end):
        return None
    if not (
        (before and _ENDS_SENTENCE.search(str(before["text"]).strip())) or _long_silence(pauses, start)
    ):
        return None
    if after is None or _ANSWERED.match(str(after["text"])) or _NOT_THE_VIEW.search(str(after["text"])):
        return None
    if before and _NOT_THE_VIEW.search(str(before["text"])):
        return None
    # Real silence on both sides, so no word is cut and nothing else is heard.
    into = [(a, b) for a, b in pauses or [] if a - 0.1 <= start <= b + 0.35]
    out = [(a, b) for a, b in pauses or [] if a - 0.35 <= end <= b + 0.1]
    if not into or not out:
        return None
    left, right = max(into[0][0], into[-1][1] - 0.12), min(out[0][1], out[0][0] + 0.3)
    if not OPENING_SECONDS[0] <= right - left <= OPENING_SECONDS[1]:
        return None
    inside = [word for word in words if word["start"] < right - 0.1 and word["end"] > left + 0.1]
    if any(has_arabic_script(str(word["text"])) for word in inside):
        return None
    return {
        "start": round(left, 3),
        "end": round(right, 3),
        "text": text,
        # Its captions: the silence around it can hold the edge of another word.
        "said": [round(start, 3), round(min(end, right), 3)],
    }


def split_opening(parts) -> tuple[list[dict[str, float]], list[dict[str, float]]]:
    """``(opening, body)``: the parts in front that are heard again later.

    Found from the times alone, so it stays right after trims and cuts. When
    only one of the two is left, it is simply part of the clip.
    """
    count = 0
    for number, part in enumerate(parts[:-1]):
        length = part["end"] - part["start"]
        again = sum(
            max(0.0, min(part["end"], other["end"]) - max(part["start"], other["start"]))
            for other in parts[number + 1 :]
        )
        if again < 0.5 * length:
            break
        count = number + 1
    return parts[:count], parts[count:]
