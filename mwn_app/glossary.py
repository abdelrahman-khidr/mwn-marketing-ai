"""Corrections for known Whisper mishearings of Islamic and hadith terms.

``apply_corrections(segments)`` fixes mishearings ("synod" -> "sanad") in
segment text **and** word timings after transcription, so the transcript
files and the captions built from words both get the fix.

Built-in corrections can be extended in ``runtime/glossary.txt`` (created on
first use) with lines of the form ``wrong words => right words``. Lines
starting with ``#`` are comments.

Why not tell Whisper the terms up front? Faster-Whisper's ``hotwords`` option
was measured on 2.5 minutes of a real talk (2026-11-14). It spelled a few
names right, but it put Whisper into repetition loops ("when Allah" eight
times), turned Arabic recitation into Latin transliteration, produced
garbage characters, merged 57 phrase-sized segments into 11, and appended the
term list itself as invented speech. Corrections after transcription carry
none of that risk.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from .config import APP_DIR

GLOSSARY_PATH = APP_DIR / "glossary.txt"

# Mishearings seen in real transcripts (2026-11-14 review). Matched as whole
# words, case-insensitively, also across Whisper's word pieces.
DEFAULT_CORRECTIONS = {
    "synod": "sanad",
    "Ibn Hibbani": "Ibn Hibban",
    "Ibn Hibbana": "Ibn Hibban",
    "Bayhaqin": "al-Bayhaqi",
    "Dalai'l ibn Nubuwa": "Dala'il an-Nubuwwah",
    "Dalai'l ibn Nubuwah": "Dala'il an-Nubuwwah",
    "badwin": "Bedouin",
}

TEMPLATE = """# MWN Marketing AI: transcription corrections
#
# Whisper mishears some names and terms. Add a line per correction:
#   wrong words => right words
# Examples:
#   synod => sanad
#   ibn tamiya => Ibn Taymiyyah
#
# Matching ignores capital letters and only replaces whole words. Corrections
# are applied after each transcription to the transcript files and captions,
# and to clips re-transcribed in the caption editor. Built-in corrections for
# common hadith terms are already included.
"""


def _read_user_corrections(path: Path) -> dict[str, str]:
    corrections: dict[str, str] = {}
    try:
        if not path.exists():
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(TEMPLATE, encoding="utf-8")
            return corrections
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return corrections
    for line in lines:
        line = line.strip()
        if not line or line.startswith("#") or "=>" not in line:
            continue
        wrong, right = (part.strip() for part in line.split("=>", 1))
        if wrong and right:
            corrections[wrong] = right
    return corrections


def load_corrections(path: Path | None = None) -> dict[str, str]:
    """Built-in corrections plus the user's ``glossary.txt`` (which wins)."""
    return {**DEFAULT_CORRECTIONS, **_read_user_corrections(Path(path or GLOSSARY_PATH))}


def _pattern(wrong: str) -> re.Pattern[str]:
    """Whole-word, case-insensitive match; apostrophes may be ' or ’."""
    parts = [re.escape(part).replace("'", "['’]") for part in wrong.split()]
    return re.compile(r"(?<![\w'’])" + r"\s+".join(parts) + r"(?![\w'’])", re.IGNORECASE)


def _correct_words(words: list[dict[str, Any]], corrections: dict[str, str]) -> int:
    """Replace mishearings in timed words in place; return how many were fixed.

    Matches on the joined text, because Whisper splits some words into
    pieces (" Dalai" + "'l"). The matched words become one word spanning
    their combined time.
    """
    fixed = 0
    for wrong, right in sorted(corrections.items(), key=lambda item: -len(item[0])):
        pattern = _pattern(wrong)
        position = 0
        while True:
            text = "".join(str(word["text"]) for word in words)
            match = pattern.search(text, position)
            if not match:
                break
            offsets, cursor = [], 0
            for word in words:
                offsets.append((cursor, cursor + len(str(word["text"]))))
                cursor += len(str(word["text"]))
            first = next(i for i, (a, b) in enumerate(offsets) if a <= match.start() < b)
            last = next(i for i, (a, b) in enumerate(offsets) if a < match.end() <= b)
            prefix = text[offsets[first][0] : match.start()]
            suffix = text[match.end() : offsets[last][1]]
            words[first : last + 1] = [
                {**words[first], "end": words[last]["end"], "text": prefix + right + suffix}
            ]
            fixed += 1
            position = offsets[first][0] + len(prefix) + len(right)
    return fixed


def _correct_text(text: str, corrections: dict[str, str]) -> tuple[str, int]:
    count = 0
    for wrong, right in sorted(corrections.items(), key=lambda item: -len(item[0])):
        text, made = _pattern(wrong).subn(right, text)
        count += made
    return text, count


def apply_corrections(segments: list[dict[str, Any]], path: Path | None = None) -> int:
    """Fix known mishearings in transcript segments (text and words), in place.

    Returns the number of corrections made.
    """
    corrections = load_corrections(path)
    if not corrections:
        return 0
    fixed = 0
    for segment in segments:
        words = segment.get("words")
        if words:
            count = _correct_words(words, corrections)
            if count:
                segment["text"] = "".join(str(word["text"]) for word in words)
        else:
            segment["text"], count = _correct_text(str(segment.get("text", "")), corrections)
        fixed += count
    return fixed
