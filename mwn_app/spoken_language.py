"""Keep transcript text in the language that was actually spoken.

Whisper picks one language per 30-second window. In talks that alternate
between Arabic recitation and English explanation, short Arabic sentences
inside English windows are often written as Latin transliteration ("Qala fa
waqaftu...") or replaced by invented English. This module finds those
sentences cheaply and re-transcribes only them in Arabic script.

Detection is deliberately one-directional. Measured on real talks, Whisper's
language identification misreads short, correctly written Arabic quotations
in an English speaker's voice as English, so Arabic-script text is never
rewritten here. Long stretches in either language are handled upstream by
per-window language detection (``multilingual``).
"""

from __future__ import annotations

import re
from collections.abc import Callable
from typing import Any

SAMPLE_RATE = 16_000
ARABIC_SCRIPT_LANGUAGES = ("ar", "ur", "fa")
# A Latin sentence with at most this share of common English words is a
# transliteration candidate; ordinary English sentences measure 0.3-0.7.
MAX_ENGLISH_WORD_SHARE = 0.2
MIN_CANDIDATE_WORDS = 3
# Language-identification confidence at which the Arabic decode is accepted
# outright; otherwise the Arabic decode must beat the original Latin decode's
# average log-probability by this margin.
CONFIDENT_ARABIC = 0.5
LOGPROB_MARGIN = 0.05
MIN_WORDS_WHEN_UNSURE = 3
# Whisper's own failure threshold: recitation rendered as invented English
# measured -2.05, normal speech -0.05 to -0.33.
FAILED_DECODE_LOGPROB = -1.0
MIN_ARABIC_LOGPROB = -0.5

_ARABIC_LETTER = re.compile(r"[؀-ۿ]")
_LATIN_WORD = re.compile(r"[a-z']+")
# "an" is left out on purpose: it is also the Arabic أن in transliteration
# ("Qal faqarihtu an uqidhahuma").
_COMMON_ENGLISH = frozenset(
    """a about after all also am and any are as at be because been before being but by can
    could did do does don't down even every for from get go going good got had has have he he's
    her here him his how i i'm if in into is it it's its just know let like make many may me more
    most much my no not now of oh okay on one only or other our out over people really right said
    say see she so some something than that that's the their them then there there's they
    they're thing think this those through time to too up us very want was way we we're well
    were what when where which who why will with would yeah you you're your""".split()
)

SliceAudio = Callable[[float, float], Any]


def has_arabic_script(text: str) -> bool:
    return bool(_ARABIC_LETTER.search(text))


def english_word_share(text: str) -> tuple[float, int]:
    """Share of common English words among the Latin words, and the word count."""
    words = _LATIN_WORD.findall(str(text).casefold())
    if not words:
        return 1.0, 0
    return sum(word in _COMMON_ENGLISH for word in words) / len(words), len(words)


def is_transliteration_candidate(text: str) -> bool:
    """Latin text that reads like transliterated Arabic rather than English."""
    if has_arabic_script(text):
        return False
    share, count = english_word_share(text)
    # Two-word lines are skipped: they are mostly short English phrases in
    # finely split transcripts ("last week", "number two"), and checking them
    # cost 34 s on a 30-minute talk while none could be safely rewritten.
    return count >= MIN_CANDIDATE_WORDS and share <= MAX_ENGLISH_WORD_SHARE


def needs_language_check(segment: dict[str, Any]) -> bool:
    """Latin text that may hide Arabic speech: transliteration-like, or a decode
    Whisper itself rated as failed (recitation rendered as invented English)."""
    text = str(segment.get("text", ""))
    if is_transliteration_candidate(text):
        return True
    if has_arabic_script(text) or english_word_share(text)[1] < MIN_CANDIDATE_WORDS:
        return False
    logprob = segment.get("avg_logprob")
    return logprob is not None and float(logprob) < FAILED_DECODE_LOGPROB


def _segment_logprob(segments: list[Any]) -> float:
    weights = [max(0.01, float(s.end) - float(s.start)) for s in segments]
    return sum(float(s.avg_logprob) * w for s, w in zip(segments, weights)) / sum(weights)


def repair_transliterated_segments(
    model: Any,
    segments: list[dict[str, Any]],
    slice_audio: SliceAudio,
    beam_size: int,
    progress_cb: Callable[[int, int], None] | None = None,
) -> int:
    """Re-transcribe Arabic sentences that came out in Latin letters, in place.

    ``segments`` are transcript dicts with absolute ``start``/``end``, ``text``,
    ``words`` and optionally ``avg_logprob``. ``slice_audio(start, end)`` returns
    16 kHz mono float32 samples. Returns the number of segments rewritten.
    Unsupported models (no ``detect_language``) are left untouched.
    """
    if not hasattr(model, "detect_language"):
        return 0
    candidates = [s for s in segments if needs_language_check(s)]
    repaired = 0
    for index, segment in enumerate(candidates, 1):
        if progress_cb:
            progress_cb(index, len(candidates))
        start, end = float(segment["start"]), float(segment["end"])
        audio = slice_audio(start, end + 0.1)
        if audio is None or len(audio) < SAMPLE_RATE // 2:
            continue
        _language, _probability, all_probabilities = model.detect_language(audio)
        probabilities = dict(all_probabilities)
        language = max(ARABIC_SCRIPT_LANGUAGES, key=lambda code: probabilities.get(code, 0.0))
        arabic = probabilities.get(language, 0.0)
        decoded, _info = model.transcribe(
            audio,
            language=language,
            task="transcribe",
            beam_size=beam_size,
            word_timestamps=True,
            vad_filter=False,
            condition_on_previous_text=False,
        )
        decoded = [item for item in decoded if str(item.text).strip()]
        if not decoded:
            continue
        text = " ".join(str(item.text).strip() for item in decoded)
        if not has_arabic_script(text):
            continue
        # Real Arabic decodes measured -0.04 to -0.33; Whisper's stock
        # hallucinations on English audio ("اشتركوا في القناة") -0.41 to -1.4.
        if _segment_logprob(decoded) < MIN_ARABIC_LOGPROB:
            continue
        confident = arabic >= CONFIDENT_ARABIC and arabic > probabilities.get("en", 0.0)
        if not confident:
            # Language identification is unreliable on short recitations in
            # an English speaker's voice (measured: 0.90 "English" for a recited
            # hadith), so Whisper's own decoding confidence decides instead.
            # A two-word phrase such as "Hajj once." is too little evidence.
            original = segment.get("avg_logprob")
            if english_word_share(segment.get("text", ""))[1] < MIN_WORDS_WHEN_UNSURE:
                continue
            if original is None or _segment_logprob(decoded) <= float(original) + LOGPROB_MARGIN:
                continue
        segment["text"] = text
        segment["words"] = [
            {
                "start": round(start + float(word.start), 3),
                "end": round(start + float(word.end), 3),
                "text": word.word,
            }
            for item in decoded
            for word in (getattr(item, "words", None) or [])
        ]
        segment["avg_logprob"] = _segment_logprob(decoded)
        repaired += 1
    return repaired
