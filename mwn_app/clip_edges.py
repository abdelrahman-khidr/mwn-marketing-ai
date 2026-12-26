"""Start a clip on a strong line and finish it on the point (2.13.0).

Decided on this PC from the thought units and the silences in the sound, after
the clips are chosen. Only a line that says nothing by itself is left out: a
warm-up in front ("I talked about four methods of doing it"), or a promise at
the end that the clip does not keep ("I'm gonna explain to you what I mean").
A sentence that stops halfway is finished instead. When in doubt the clip stays
as it was chosen, and no clip is ever left out because of this.

Every new edge is in a real silence, never beside Arabic that belongs to it,
and never leaves out a "but" or a condition.
"""

from __future__ import annotations

import re

from .spoken_language import has_arabic_script, is_transliteration_candidate
from .story_clips import _opens_with_qualifier, quote_gate, translation_gate

LEAST_SECONDS = 25.0  # a clip never gets shorter than this
MOST_SKIPPED_SECONDS = 12.0  # in front
MOST_TRIMMED_SECONDS = 15.0  # at the end
MOST_ADDED_SECONDS = 8.0  # to finish a sentence
EDGE_SILENCE_SECONDS = 0.25
NEW_THOUGHT_SECONDS = 0.5  # a silence that ends a thought without a full stop

_FULL_STOP = re.compile(r"(?<!\.)[.?!][\"'”’)]*$")
_LEAD = r"^\W*(?:(?:so|and|okay|ok|now|well|yes|yeah|alright|right|um|uh)\b\W*)*"

# In front: the speaker talks about the talk, not about the subject.
_WARM_UP = re.compile(
    _LEAD + r"(?:"
    r"i (?:already |just )?(?:talked|spoke) about|"
    r"i(?:'ve| have) (?:already |just )?(?:said|mentioned|talked|spoken) (?:this|that|about)|"
    r"(?:as|like) i (?:said|mentioned)|"
    r"i (?:really )?don't think (?:that )?there(?:'s| is) (?:much|anything) (?:else|more)|"
    r"i (?:want|wanted|would like) to (?:talk|speak|share)|"
    r"i(?:'m| am) (?:gonna|going to) (?:talk|speak|share|explain|tell|give)|"
    r"let me (?:talk|share|explain|tell|give)|"
    r"let's (?:start|begin|move on|talk)|"
    r"the (?:first|second|third|fourth|fifth|next|last) (?:piece|point|thing|one|part) "
    r"(?:that )?i(?:'m| am| want)"
    r")\b"
    # Points at something said before the clip: "We have a lot of that."
    r"|^\W*(?:i (?:know|understand|agree)|(?:we|you|they|i)(?:'ve| have) (?:got )?(?:a lot|plenty|enough) of "
    r"(?:that|this|those|these))\W*$",
    re.IGNORECASE,
)
# "Finally, marriage.": a heading, left out only when the next line names it.
_HEADING = re.compile(
    _LEAD + r"(?:finally|first(?:ly)?|second(?:ly)?|third(?:ly)?|lastly|next|number \w+)\b", re.IGNORECASE
)
_HEADING_WORDS = 4
# Never left out: a condition, a source or a name the clip may need.
_NEEDED = re.compile(
    r"\b(?:if|unless|except|only|not saying|but|allah|prophet|messenger|hadith|ayah|verse|surah|"
    r"quran|qur'an|companions?|sahaba|narrated)\b|ﷺ",
    re.IGNORECASE,
)
# A first line with one of these in front needs the line before it.
_LEANS_BACK = re.compile(
    r"^\W*(?:and|but|so|because|or|then|also|which|that|that's|this|these|those|it|it's|he|he's|"
    r"she|she's|they|they're|him|her|his|their|them|like|as|than|such|even|not|to|of|in|with|for|"
    r"from|by|though|although|when|where|who|while|until|here|here's|another|both|either|neither|"
    r"(?:the )?(?:first|second|third|next|last|other) one)\b",
    re.IGNORECASE,
)

# At the end: something is announced, and the clip stops.
_NUMBER = r"(?:two|three|four|five|six|seven|eight|nine|ten|\d+|several|a few|many)"
_PROMISE = re.compile(
    r"\b(?:i'm|i am|we're|we are) (?:gonna|going to) (?:explain|tell|show|share|give you|talk|mention)\b"
    r"|\bi(?:'ll| will) (?:explain|tell you|show you|give you|share)\b"
    r"|\blet me (?:explain|tell|show|give|share)\b"
    r"|\b(?:takes|brings|leads) (?:me|us) to\b"
    r"|\b(?:points?|things?|pieces?|ideas?) (?:that )?i(?:'m| am)? (?:want|wanted|going|gonna)(?: to)? "
    r"(?:talk|share|mention|speak)\b"
    r"|\bi want(?:ed)? to (?:talk|speak) (?:about|to you)\b"
    rf"|\bthere(?:'s| are| is) {_NUMBER} (?:\w+ )?(?:types?|kinds?|ways?|things|reasons|points|steps|"
    r"methods|pieces|levels|categories|groups)\b"
    r"|\b(?:and )?then what happened\b",
    re.IGNORECASE,
)
# At the end: the sentence is not finished.
_BROKEN_OFF = re.compile(
    r"\b(?:one of the (?:\w+ )?(?:reasons|things|ways|examples|problems|points)|"
    r"(?:the|another|a) (?:\w+ )?(?:reason|example)|for example|because|such as|in order to|"
    r"it (?:requires|needs|means)|the|a|an|and|or|of|to|with|for|from)[^\w.?!]*$|\w,$",
    re.IGNORECASE,
)
# At the end: the khutbah is closed, not the thought.
_CLOSING = re.compile(
    r"أقول قولي هذا|واستغفر الله لي ولكم|\bi hope (?:that )?(?:this|that|it) was (?:a |of )?benefit|"
    r"^\W*wallahu? a['’]?lam\W*$|\bi say (?:it|this) (?:and i|allah)\b",
    re.IGNORECASE,
)


def _text(units, first: int, last: int) -> str:
    return " ".join(str(unit["text"]).strip() for unit in units[first : last + 1])


def _silent(pauses, left: float, right: float, least: float) -> bool:
    """A silence of ``least`` seconds touches ``left``-``right``."""
    return any(b - a >= least and a <= right and b >= left for a, b in pauses or [])


def _ends(units, number: int, pauses) -> bool:
    """A thought ends with this unit, and the sound is quiet after it."""
    unit = units[number]
    end = float(unit["end"])
    # Whisper often ends a word early: the silence may begin a little later.
    until = end + 0.15
    if number + 1 < len(units):
        until = max(until, min(end + 0.3, float(units[number + 1]["start"]) + 0.1))
    if not _silent(pauses, end - 0.3, until, EDGE_SILENCE_SECONDS):
        return False
    text = str(unit["text"]).strip()
    return bool(
        unit.get("ends_cleanly")
        or _FULL_STOP.search(text)
        or _silent(pauses, end - 0.3, until, NEW_THOUGHT_SECONDS)
    )


def _starts(units, number: int, pauses) -> bool:
    """A thought starts with this unit, and the sound is quiet before it."""
    start = float(units[number]["start"])
    if not _silent(pauses, start - 0.15, start + 0.3, EDGE_SILENCE_SECONDS):
        return False
    return bool(
        units[number].get("starts_cleanly")
        or (number and _FULL_STOP.search(str(units[number - 1]["text"]).strip()))
        or _silent(pauses, start - 0.15, start + 0.3, NEW_THOUGHT_SECONDS)
    )


def _arabic(text: str) -> bool:
    return has_arabic_script(text) or is_transliteration_candidate(text)


def _seconds(units, first: int, last: int) -> float:
    return float(units[last]["end"]) - float(units[first]["start"])


# ---------------------------------------------------------------------------
# The end
# ---------------------------------------------------------------------------
def weak_ending(units, first: int, last: int) -> tuple[str, int]:
    """``(why, unit)``: why the last line is no ending and where it begins, or ``("", last)``."""
    for back in range(3):
        begin = last - back
        if begin <= first:
            break
        text = str(units[begin]["text"])
        # Announced here and carried out in the same breath is no promise.
        for kind, pattern in (("closing", _CLOSING), ("promise", _PROMISE)):
            match = pattern.search(_text(units, begin, last))
            if match and match.start() <= len(text.strip()):
                rest = _text(units, begin, last)[match.end() :]
                if kind == "closing" or len(rest.split()) <= 12:
                    return kind, begin
        if back == 0 and _BROKEN_OFF.search(text.strip()):
            return "broken off", begin
    return "", last


def finish_on_point(units, first: int, last: int, pauses, room: float, before: float, others: float = 0.0):
    """The unit a clip from ``first`` to ``last`` should end on.

    ``room`` is how many seconds may be added, and nothing at or after
    ``before`` (source seconds: the next clip) is used. ``others`` is how long
    the other parts of a stitched clip are.
    """
    chosen = last
    for _step in range(3):
        why, begin = weak_ending(units, first, last)
        if not why:
            return last
        if why == "broken off" and last == chosen:
            for further in range(last + 1, len(units)):
                added = float(units[further]["end"]) - float(units[last]["end"])
                if added > min(MOST_ADDED_SECONDS, room) or float(units[further]["end"]) > before:
                    break
                if _arabic(str(units[further]["text"])):
                    break
                if (
                    units[further].get("ends_cleanly")
                    and _ends(units, further, pauses)
                    and not weak_ending(units, first, further)[0]
                    and not quote_gate(units, first, further).startswith("ends")
                    and not (
                        further + 1 < len(units)
                        and _opens_with_qualifier(str(units[further + 1]["text"]))
                    )
                ):
                    return further
        found = None
        for earlier in range(begin - 1, first, -1):
            if (
                float(units[chosen]["end"]) - float(units[earlier]["end"]) > MOST_TRIMMED_SECONDS
                or _seconds(units, first, earlier) + others < LEAST_SECONDS
            ):
                break
            left_out = _text(units, earlier + 1, chosen)
            if _opens_with_qualifier(left_out) or (why != "closing" and _arabic(left_out)):
                break
            if _ends(units, earlier, pauses) and not _BROKEN_OFF.search(str(units[earlier]["text"]).strip()):
                found = earlier
                break
        if found is None or quote_gate(units, first, found).startswith("ends"):
            return chosen
        if translation_gate(_text(units, first, found)) and not translation_gate(
            _text(units, first, chosen)
        ):
            return chosen
        last = found
    return last if not weak_ending(units, first, last)[0] else chosen


# ---------------------------------------------------------------------------
# The start
# ---------------------------------------------------------------------------
def _sentence_end(units, first: int, last: int) -> int:
    """The unit that ends the sentence starting with ``first``."""
    for number in range(first, last):
        text = str(units[number]["text"]).strip()
        if _FULL_STOP.search(text) or (
            units[number].get("ends_cleanly") and units[number + 1].get("starts_cleanly")
        ):
            return number
    return last


def _stems(text: str) -> set[str]:
    return {word[:4].lower() for word in re.findall(r"[^\W\d_]+", text) if len(word) >= 5}


def start_on_strong_line(units, first: int, last: int, pauses, others: float = 0.0) -> int:
    """The unit a clip from ``first`` to ``last`` should start on."""
    chosen = first
    for _step in range(2):
        end = _sentence_end(units, first, last)
        line = _text(units, first, end)
        following = end + 1
        if following >= last or _NEEDED.search(line) or _arabic(line) or "?" in line:
            break
        after = _text(units, following, _sentence_end(units, following, last))
        heading = _HEADING.match(line) and len(line.split()) <= _HEADING_WORDS
        if heading:
            if not _stems(_HEADING.sub("", line)) & _stems(after):
                break
        elif not _WARM_UP.match(line):
            break
        first = following
    if first == chosen:
        return chosen
    start = float(units[first]["start"])
    line = _text(units, first, _sentence_end(units, first, last))
    fits = (
        start - float(units[chosen]["start"]) <= MOST_SKIPPED_SECONDS
        and _seconds(units, first, last) + others >= LEAST_SECONDS
        and _starts(units, first, pauses)
        and len(line.split()) >= 5
        and not _LEANS_BACK.match(line)
        and not _opens_with_qualifier(line)
        and not _arabic(str(units[first]["text"]))
        and not quote_gate(units, first, last).startswith("starts")
    )
    return first if fits else chosen
