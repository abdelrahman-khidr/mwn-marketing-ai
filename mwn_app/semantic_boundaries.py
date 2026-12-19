"""Build semantic clip boundaries from Whisper word timestamps.

Caption cues are deliberately excluded here: they are presentation units, not
speech units.  The resulting thought units are the only boundaries the clip
selector may use for newly created projects.
"""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass
from typing import Any

# v3 (2.8.3): pauses detected in the audio count as well as gaps in Whisper's
# word timings, which are often contiguous (97% zero gaps in one talk).
# v4 (2.8.4): "حتى" ("until") and "I mean" continue the previous thought.
# v5 (2.8.7): contractions and dangling verbs/adverbs, short opening clauses,
# question chains, repeats, verb-first statements, until/meaning/of/than, and
# punctuation-only units (see MODELS_AND_MEDIA.md, "Where a clip may start").
# v6 (2.9.1): unpunctuated stretches. A silence goes to the Whisper segment
# edge it touches; a segment edge with a pause ends a thought; an ending on an
# honorific ("عليه الصلاة والسلام") needs no translation after it.
# v7 (2.9.1): an opening "And"/"So" is split off when the rest can start a clip.
BOUNDARY_ENGINE_VERSION = "semantic-boundaries-v7"
HARD_PAUSE_SECONDS = 0.70
SOFT_PAUSE_SECONDS = 0.28
# Whisper often writes long stretches without any punctuation ("he walked out
# of his door in the middle of the day he was hungry you understand…",
# Humanity #2, 229-445 s: not one clean edge in 216 s). Its segments still
# follow the speaker's phrases there. A segment edge with an audio pause at
# least this long is taken as the end of a thought; the word checks in
# ``_ends_cleanly`` still reject hanging endings and continuations.
SEGMENT_PAUSE_SECONDS = 0.45
SEGMENT_PAUSE_CONFIDENCE = 0.75
# Some speakers barely pause in a stream of thought: Humanity #2, 339-385 s,
# has four silences of 0.25 s in 46 s and no punctuation ("they don't keep
# food in their home | they don't really keep anything | in plan of the
# future | they just give…"). Only where Whisper wrote no sentence
# punctuation for this many seconds either side, a segment edge before a
# clause opener (``PHRASE_OPENERS``) is a boundary without a pause. Elsewhere
# Whisper's punctuation is the better signal and this rule does not apply.
# A unit that follows this much silence (or untranscribed audio) may start a
# clip whatever the unit before it ended on, if its own words open a thought:
# "you left the house in hunger and Allah made sure that you had food…"
# after 16 s Whisper did not transcribe (Humanity #2, 427 s).
SPEECH_BREAK_SECONDS = 3.0
UNPUNCTUATED_WINDOW_SECONDS = 20.0
UNPUNCTUATED_PHRASE_CONFIDENCE = 0.72
# Without a pause the next phrase must open on a subject pronoun or an
# interjection. "the", "who", "where", "when"… also open relative and object
# clauses: "you could see" ◀ "the whiteness of his armpit", "I envy Tariq and
# Abdullah" ◀ "who saw the Prophet", "he spoke publicly" ◀ "where we could
# hear him" (all-talk check, 2.9.1).
STREAM_OPENERS = {
    "i",
    "he",
    "she",
    "we",
    "they",
    "i'm",
    "i've",
    "i'll",
    "he's",
    "she's",
    "we're",
    "we've",
    "we'll",
    "they're",
    "they've",
    "they'll",
    "it's",
    "there's",
    "let's",
    "alhamdulillah",
    "subhanallah",
    "inshallah",
    "mashallah",
    "ya",
}
# ...but only when the next phrase opens like a new clause. Whisper also
# breaks segments inside a sentence: "so that it will be a pleasant" ◀
# "experience on the day of judgment", "are you able to have that same" ◀
# "ability…", "So when his Lord" ◀ "offered the mountain…" (all-talk check,
# 2.9.1). Those open on a noun or verb, never on one of these.
PHRASE_OPENERS = {
    "i",
    "you",
    "he",
    "she",
    "we",
    "they",
    "it",
    "i'm",
    "i've",
    "i'll",
    "i'd",
    "you're",
    "you've",
    "you'll",
    "he's",
    "she's",
    "we're",
    "we've",
    "we'll",
    "they're",
    "they've",
    "they'll",
    "it's",
    "that's",
    "there's",
    "here's",
    "what's",
    "let's",
    "don't",
    "there",
    "here",
    "this",
    "these",
    "those",
    "the",
    "nothing",
    "everything",
    "everyone",
    "everybody",
    "nobody",
    "no",
    "yes",
    "now",
    "today",
    "sometimes",
    "maybe",
    "imagine",
    "look",
    "remember",
    "think",
    "right",
    "okay",
    "ok",
    "why",
    "what",
    "how",
    "who",
    "where",
    "when",
    "if",
    "as",
    "even",
    "allah",
    "alhamdulillah",
    "subhanallah",
    "inshallah",
    "mashallah",
    "ya",
}
MIN_THOUGHT_SECONDS = 1.0
# Confidence that a boundary ends a sentence. Sentence punctuation plus a
# pause is certain. A long pause without punctuation is likely but not
# certain: speakers pause mid-sentence, especially before translating an
# Arabic quote. Whisper often omits punctuation entirely (23 sentence marks in
# a 14-minute talk), so pause-only boundaries must still be usable when the
# words around them agree (see ``_ends_cleanly`` / ``_starts_cleanly``).
CLEAN_CONFIDENCE = 0.70
PAUSE_ONLY_CONFIDENCE = 0.80
MIN_CLIP_SECONDS = 30.0
SENTENCE_END = re.compile(r"[.!?؟؛。！？]$")
CONTINUATIONS = {
    "and",
    "but",
    "so",
    "because",
    "which",
    "that",
    "then",
    "or",
    "also",
    "و",
    "ف",
    "لكن",
    "لأن",
    "ثم",
    # "or": "هل ينظرون إلا أن تأتيهم الملائكة" ◀ "أو يأتي ربك" is one verse (2.9.1).
    "أو",
    "او",
    "الذي",
    "التي",
    # "until": the middle of a clause, as in the hadith "حَتَّى مَا يَكُونُ
    # بَيْنَهُ وَبَيْنَهَا إِلَّا ذِرَاعٌ" (both spellings of the final letter).
    "حتى",
    "حتي",
    # English twin of "حتى": "Until I paid attention that he was pointing…"
    # (Prophet #8). "Meaning you would ask him…", "Meaning each camel,"
    # (Sheikh Adnan, Prophet #8), "meaning I would like to but" (Jummah).
    "until",
    "meaning",
    # "of." after "…take care" (Prophet #8); "than" always continues.
    "of",
    "than",
    # Honorifics continue the sentence that named the Prophet or a companion.
    "صلى",
    "عليه",
    "رضي",
    "رحمه",
    "سبحانه",
    "تعالى",
    "جل",
    "عز",
}
# An ending on one of these words leaves the sentence hanging ("he would be
# very", "the different aspects of the").
DANGLING_ENDINGS = {
    "a",
    "an",
    "the",
    "to",
    "of",
    "in",
    "on",
    "at",
    "for",
    "with",
    "from",
    "by",
    "about",
    "into",
    "and",
    "but",
    "so",
    "or",
    "because",
    "that",
    "which",
    "who",
    "whose",
    "is",
    "are",
    "was",
    "were",
    "be",
    "been",
    "being",
    "am",
    "very",
    "really",
    "my",
    "his",
    "her",
    "their",
    "our",
    "your",
    "its",
    "this",
    "these",
    "those",
    "than",
    "as",
    "if",
    "when",
    "then",
    "not",
    "will",
    "would",
    "can",
    "could",
    "should",
    "i",
    "we",
    "you",
    "he",
    "she",
    "they",
    "it",
    "going",
    "like",
    "just",
    "even",
    "also",
    # A filler leaves the sentence unfinished: "they put the uh" ◀ "uh the news
    # on" (2.9.1).
    "uh",
    "um",
    "و",
    "ف",
    "في",
    "من",
    "إلى",
    "على",
    "عن",
    "أن",
    "إن",
    "لا",
    "ما",
}
# Arabic narration is a chain of clauses joined by attached و / ف ("فقلت",
# "وإني"), so a clip may only start inside Arabic speech at a quote opener.
ARABIC_OPENERS = {
    "قال",
    "قالت",
    "فقال",
    "فقالت",
    "وقال",
    "يقول",
    "عن",
    "حدثنا",
    "أخبرنا",
    "بسم",
    "الحمد",
    "يا",
    "إن",
    "إنما",
    "قل",
    "أشهد",
}
_ARABIC = re.compile(r"[؀-ۿ]")


@dataclass(frozen=True)
class ThoughtUnit:
    id: int
    start: float
    end: float
    text: str
    start_confidence: float
    end_confidence: float
    starts_cleanly: bool
    ends_cleanly: bool
    preceding_context: str = ""
    following_context: str = ""
    # A lone opening "And"/"So" split off the unit after it (2.9.1).
    opener: bool = False

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


def transcript_payload(segments, language: str | None, language_confidence: float | None):
    """Return the portable source transcript format saved beside each project."""
    normalized: list[dict[str, Any]] = []
    for segment_index, segment in enumerate(segments):
        words = [
            {
                "start": float(word["start"]),
                "end": float(word["end"]),
                "text": str(word["text"]),
                "segment_index": segment_index,
            }
            for word in segment.get("words") or []
            if str(word.get("text", "")).strip()
        ]
        normalized.append(
            {
                "start": float(segment["start"]),
                "end": float(segment["end"]),
                "text": str(segment.get("text", "")).strip(),
                "words": words,
            }
        )
    return {
        "schema_version": 1,
        "language": language or "und",
        "language_confidence": float(language_confidence or 0),
        "segments": normalized,
        "raw_transcript": " ".join(str(item["text"]) for item in normalized).strip(),
    }


def _words(payload: dict[str, Any]) -> list[dict[str, Any]]:
    words = [
        word if "segment_index" in word else {**word, "segment_index": index}
        for index, segment in enumerate(payload.get("segments", []))
        for word in segment.get("words", [])
    ]
    return sorted(words, key=lambda item: (float(item["start"]), float(item["end"])))


def _opens_phrase(word: str, openers: set[str] | None = None) -> bool:
    """True when a word can open a new clause (``openers``, by default
    ``PHRASE_OPENERS``, or an Arabic quote opener)."""
    token = _words_of(word)
    if not token:
        return False
    return token[0] in (openers if openers is not None else PHRASE_OPENERS) or (
        _strip_diacritics(token[0]) in ARABIC_OPENERS
    )


def _unpunctuated_words(words: list[dict[str, Any]]) -> list[bool]:
    """True for each word with no sentence punctuation within ``UNPUNCTUATED_WINDOW_SECONDS``."""
    import bisect

    marks = [
        float(word["end"]) for word in words if SENTENCE_END.search(str(word["text"]).rstrip())
    ]
    flags = []
    for word in words:
        time = float(word["end"])
        position = bisect.bisect_left(marks, time - UNPUNCTUATED_WINDOW_SECONDS)
        flags.append(position >= len(marks) or marks[position] > time + UNPUNCTUATED_WINDOW_SECONDS)
    return flags


def _segment_edges(words: list[dict[str, Any]]) -> list[bool]:
    """True at each word boundary (index i = after word i) where a Whisper segment ends."""
    return [
        words[i].get("segment_index") != words[i + 1].get("segment_index")
        for i in range(len(words) - 1)
    ]


def _join(words: list[dict[str, Any]]) -> str:
    return "".join(str(word["text"]) for word in words).strip()


def _first_token(text: str) -> str:
    found = re.search(r"[\w\u0600-\u06ff]+", text.casefold())
    return found.group(0) if found else ""


def _last_token(text: str) -> str:
    # Whisper sometimes writes the curly apostrophe ("it\u2019s"); treat it as "'".
    found = re.findall(r"[\w\u0600-\u06ff']+", text.casefold().replace("\u2019", "'"))
    return found[-1] if found else ""


def _words_of(text: str) -> list[str]:
    return re.findall(r"[\w\u0600-\u06ff']+", text.casefold().replace("\u2019", "'"))


# Endings that leave the sentence hanging only when the unit has no sentence
# punctuation ("What is it that I want?" is a complete question). Each comes
# from a real clip edge in the saved talks (2026-11-14):
SOFT_DANGLING_ENDINGS = {
    # "It's" \u25c0 "for you to worship and serve Allah" (Sheikh Adnan);
    # "\u2026it's" \u25c0 "nonsense it's nonsense" (Mortality #5, a rendered reel).
    "it's",
    "that's",
    "there's",
    "here's",
    "what's",
    "who's",
    "he's",
    "she's",
    "let's",
    "we're",
    "they're",
    "you're",
    "i'm",
    "i'll",
    "we'll",
    "it'll",
    "i've",
    "we've",
    "i'd",
    # "Because your body doesn't have" \u25c0 "You just held food\u2026" (Jummah);
    # "go and fix it you have" \u25c0 "to work\u2026" (Mortality #5).
    "have",
    "has",
    "had",
    # "So you don't need" \u25c0 "ka'annaka tara" (Sheikh Adnan).
    "need",
    "needs",
    "want",
    "wants",
    "get",
    # "I was not able to figure" \u25c0 "out." (Prophet #1).
    "figure",
    # "this hadith is probably" \u25c0 "one of the contenders for" (Mortality #5).
    "probably",
    "basically",
    "actually",
    "literally",
    # "The hadith where" \u25c0 "," (Prophet #8).
    "where",
    # "this is why" \u25c0 "he needed something" (2.9.1).
    "why",
    "how",
}
# A short unit opening with one of these, with no sentence punctuation, is a
# clause waiting for its main clause: "When the decisive signs of your Lord
# present themselves" \u25c0 "the Iman of a soul will not benefit it", "As much as
# we love our children" \u25c0 "I can't imagine\u2026" (Jummah), "when his Lord" \u25c0
# "offered the mountain tajalli" (Sheikh Adnan).
SUBORDINATE_OPENERS = {
    "when",
    "whenever",
    "if",
    "because",
    "as",
    "although",
    "though",
    "unless",
    "while",
    "since",
    "once",
}
SUBORDINATE_CLAUSE_MAX_WORDS = 10
# Openings of a question: ending on a question when the next unit is another
# question breaks a chain ("why do they flip?" \u25c0 "why is it that suddenly
# something snaps\u2026", Mortality #5, a rendered reel).
QUESTION_OPENERS = {
    "why",
    "what",
    "how",
    "where",
    "who",
    "which",
    "is",
    "are",
    "do",
    "does",
    "did",
    "can",
    "could",
    "would",
    "will",
    "should",
}
# A statement that opens on a verb carries on the previous sentence's subject:
# "Is that you feel hungry" (Jummah), "is that you don't know where people are
# going" (Mortality #5), "will change you from the inside out", "was no way."
# "have" and "do" are left out: they open imperatives ("Have a session with
# yourself", "Do more of that").
AUXILIARY_OPENERS = {
    "is",
    "are",
    "was",
    "were",
    "will",
    "would",
    "can",
    "could",
    "should",
    "must",
    "does",
    "did",
    "has",
    "had",
}
# A verb followed by a subject is a question even when Whisper wrote no "?":
# "are you going to give me my right" (Prophet #1), "Are they waiting for the
# decisive signs of their Lord" (Jummah).
QUESTION_SUBJECTS = {"i", "you", "he", "she", "it", "we", "they", "there"}
REPEAT_WORDS = 3


def _has_letters(text: str) -> bool:
    """False for units Whisper left as bare punctuation ("," or ".")."""
    return bool(re.search(r"[^\W\d_]", text))


def _repeats(text: str, other: str | None) -> bool:
    """True when one unit repeats the other in full at its start (an emphatic
    repeat: "they always do" \u25c0 "they always do", "He sees me." \u25c0 "He sees me
    and He expects\u2026", "Can you give it a month out of 12?" twice).

    Parallel phrasing that only shares an opening ("I'm going to provoke
    him\u2026" \u25c0 "I'm going to come up\u2026") is a list, not a repeat.
    """
    words, other_words = _words_of(text), _words_of(other or "")
    shorter, longer = sorted((words, other_words), key=len)
    return len(shorter) >= REPEAT_WORDS and longer[: len(shorter)] == shorter


def _strip_diacritics(token: str) -> str:
    return re.sub(r"[\u064b-\u0652\u0670]", "", token)


# Multi-word openings that carry on the previous sentence ("I mean, basically
# we don't need the malaika…" right after the point it explains).
CONTINUATION_PHRASES = (("i", "mean"),)


def _opens_with_continuation(text: str) -> bool:
    """True when the text starts with a continuation word or phrase, or is a
    statement that opens on a verb (its subject is in the previous unit)."""
    tokens = re.findall(r"[\w؀-ۿ]+", text.casefold())[:3]
    if not tokens:
        return False
    if tokens[:2] == ["of", "course"]:
        return False  # "Of course, some humor." (Prophet #8) opens a remark
    if _is_continuation(tokens[0]):
        return True
    if (
        tokens[0] in AUXILIARY_OPENERS
        and "?" not in text
        and not (len(tokens) > 1 and tokens[1] in QUESTION_SUBJECTS)
    ):
        return True
    return any(tuple(tokens[: len(phrase)]) == phrase for phrase in CONTINUATION_PHRASES)


def _is_continuation(token: str) -> bool:
    token = _strip_diacritics(token)
    if token in CONTINUATIONS:
        return True
    # Attached Arabic conjunctions: "\u0641\u0642\u0644\u062a", "\u0648\u0625\u0646\u064a". Quote openers such as
    # "\u0641\u0642\u0627\u0644" are allowed by ``_starts_cleanly``.
    return bool(_ARABIC.match(token)) and len(token) > 2 and token[0] in "\u0648\u0641"


# Last words of honorifics said after a name ("عليه الصلاة والسلام", "صلى الله
# عليه وسلم", "رضي الله عنه", "سبحانه وتعالى"). They are not a quote, so an
# English sentence after them is not their translation: "he left his house
# hungry عليه الصلاة والسلام" ◀ "he walked out of his door" (Humanity #2).
HONORIFIC_ENDINGS = {
    "والسلام",
    "السلام",
    "وسلم",
    "عنه",
    "عنها",
    "عنهما",
    "عنهم",
    "تعالى",
    "وتعالى",
    "وجل",
}
HONORIFIC_MAX_WORDS = 4


def _ends_on_honorific(text: str) -> bool:
    """True when the text's closing Arabic run is a short honorific."""
    arabic_tail = []
    for token in reversed(_words_of(text)):
        if not _ARABIC.search(token):
            break
        arabic_tail.append(_strip_diacritics(token))
    return (
        bool(arabic_tail)
        and len(arabic_tail) <= HONORIFIC_MAX_WORDS
        and arabic_tail[0] in HONORIFIC_ENDINGS
    )


def _ends_cleanly(text: str, confidence: float, next_text: str) -> bool:
    """A unit ends a complete thought only when its words agree with the pause."""
    if confidence < CLEAN_CONFIDENCE:
        return False
    if not _has_letters(text):
        return False
    stripped = text.rstrip()
    if stripped.endswith((",", "\u060c", "...", "\u2026", "-", "\u2014", ":")):
        return False
    last = _last_token(stripped)
    if last in DANGLING_ENDINGS:
        return False
    punctuated = bool(SENTENCE_END.search(stripped))
    if not punctuated and last in SOFT_DANGLING_ENDINGS:
        return False
    words = _words_of(stripped)
    # "and if he asks me" ◀ "I will give him" (2.9.1): a joining word does not
    # stop the clause after it from waiting for its main clause.
    clause = words[1:] if words and words[0] in {"and", "but", "so", "or"} else words
    if (
        not punctuated
        and clause
        and clause[0] in SUBORDINATE_OPENERS
        and len(clause) <= SUBORDINATE_CLAUSE_MAX_WORDS
    ):
        return False
    next_words = _words_of(next_text)
    if (
        stripped.endswith(("?", "\u061f"))
        and next_words
        and (next_words[0] in QUESTION_OPENERS or next_text.rstrip().endswith(("?", "\u061f")))
    ):
        return False
    if next_text and _repeats(next_text, text):
        return False
    following = _strip_diacritics(_first_token(next_text))
    if following in ARABIC_OPENERS:
        return True  # "فقال …" opens a new quote
    # Speakers quote in Arabic, then translate. Ending on the Arabic line
    # leaves out the translation English viewers need ("اذهب يا عمر فقضه حقه"
    # followed by "go give him what he wants").
    if (
        _ARABIC.search(_last_token(stripped))
        and re.match(r"[a-z]", following or "")
        and not _ends_on_honorific(stripped)
    ):
        return False
    return not (following and _opens_with_continuation(next_text))


def _starts_cleanly(text: str, confidence: float, previous_text: str | None) -> bool:
    if not _has_letters(text):
        return False
    if _repeats(text, previous_text):
        return False
    first = _strip_diacritics(_first_token(text))
    if first in ARABIC_OPENERS:
        return previous_text is None or confidence >= CLEAN_CONFIDENCE
    if _opens_with_continuation(text):
        return False
    if previous_text is None:
        return True  # the start of the recording
    if confidence < CLEAN_CONFIDENCE:
        return False
    if _ARABIC.match(first):
        # Switching from English into Arabic starts a new quote; continuing
        # inside Arabic speech after a pause is usually mid-sentence.
        return not _ARABIC.search(previous_text)
    return True


# A detected silence is matched to the word boundary nearest its middle when
# that boundary lies inside the silence or this close to it; Whisper's word
# edges are often placed slightly into a pause.
AUDIO_PAUSE_TOLERANCE = 0.20


def audio_pauses_between_words(
    words: list[dict[str, Any]],
    pauses: list[tuple[float, float]] | None,
    tolerance: float = AUDIO_PAUSE_TOLERANCE,
) -> list[float]:
    """Length of the audio silence at each word boundary (index i = after word i).

    Whisper often times words back to back, so a real pause between two words
    shows up only in the audio. Each silence is credited to one boundary at
    most; silences before the first or after the last word are ignored.

    Whisper also stretches the first word of a segment over the pause before
    it: "day | he" 294.17 s, then "he" 294.17-294.85 s over the silence
    294.24-294.83 s (Humanity #2). The boundary nearest the silence's middle
    is then "he | was", one word late, which leaves every unit ending on "he"
    or "you". So when both boundaries next to a silence are close enough to
    it, the one where a Whisper segment ends wins (2.9.1).
    """
    import bisect

    extra = [0.0] * max(0, len(words) - 1)
    if not pauses or len(words) < 2:
        return extra
    boundaries = [
        (float(words[i]["end"]) + float(words[i + 1]["start"])) / 2 for i in range(len(words) - 1)
    ]
    segment_edge = _segment_edges(words)
    for silence_start, silence_end in pauses:
        silence_start, silence_end = float(silence_start), float(silence_end)
        if silence_end <= silence_start:
            continue
        middle = (silence_start + silence_end) / 2
        position = bisect.bisect_left(boundaries, middle)
        nearby = [
            i
            for i in (position - 1, position)
            if 0 <= i < len(boundaries)
            and silence_start - tolerance <= boundaries[i] <= silence_end + tolerance
        ]
        if not nearby:
            continue
        index = min(nearby, key=lambda i: (not segment_edge[i], abs(boundaries[i] - middle)))
        extra[index] = max(extra[index], silence_end - silence_start)
    return extra


def build_thought_units(
    payload: dict[str, Any], audio_pauses: list[tuple[float, float]] | None = None
) -> list[ThoughtUnit]:
    """Split timed words at punctuation-plus-pause or substantial pauses.

    Whisper punctuation is useful but fallible, so a pause can form a boundary
    without punctuation.  Short caption display timing is never inspected.
    ``audio_pauses`` are silences detected in the recording, as
    ``(start, end)`` seconds; a pause counts when either the word timings or
    the audio show it.
    """
    words = _words(payload)
    if not words:
        return []
    audio_gap = audio_pauses_between_words(words, audio_pauses)
    segment_edge = _segment_edges(words)
    unpunctuated = _unpunctuated_words(words)
    groups: list[tuple[list[dict[str, Any]], float, float]] = []
    current: list[dict[str, Any]] = []
    for index, word in enumerate(words):
        current.append(word)
        next_word = words[index + 1] if index + 1 < len(words) else None
        pause = (
            max(0.0, float(next_word["start"]) - float(word["end"]), audio_gap[index])
            if next_word
            else HARD_PAUSE_SECONDS
        )
        punctuation = bool(SENTENCE_END.search(str(word["text"]).rstrip()))
        phrase_end = (
            next_word is not None
            and segment_edge[index]
            and pause >= SEGMENT_PAUSE_SECONDS
            and not punctuation
            and _opens_phrase(str(next_word["text"]))
        )
        stream_phrase_end = (
            next_word is not None
            and not phrase_end
            and segment_edge[index]
            and unpunctuated[index]
            and _opens_phrase(str(next_word["text"]), STREAM_OPENERS)
        )
        hard = (
            (punctuation and pause >= SOFT_PAUSE_SECONDS)
            or pause >= HARD_PAUSE_SECONDS
            or phrase_end
            or stream_phrase_end
        )
        soft = punctuation or pause >= SOFT_PAUSE_SECONDS
        if (
            next_word is None
            or hard
            or (soft and float(word["end"]) - float(current[0]["start"]) >= MIN_THOUGHT_SECONDS)
        ):
            start_confidence = 1.0 if not groups else groups[-1][2]
            if punctuation and pause >= SOFT_PAUSE_SECONDS or next_word is None:
                end_confidence = 1.0
            elif pause >= HARD_PAUSE_SECONDS:
                end_confidence = PAUSE_ONLY_CONFIDENCE
            elif phrase_end:
                end_confidence = SEGMENT_PAUSE_CONFIDENCE
            elif stream_phrase_end:
                end_confidence = UNPUNCTUATED_PHRASE_CONFIDENCE
            elif punctuation:
                end_confidence = 0.70
            else:
                # A short pause without punctuation is a breath, not an ending.
                end_confidence = 0.35
            groups.append((current, start_confidence, end_confidence))
            current = []
    groups, after_opener = _split_openers(groups)
    units: list[ThoughtUnit] = []
    texts = [_join(group[0]) for group in groups]
    for index, (group, start_confidence, end_confidence) in enumerate(groups):
        text = texts[index]
        # Before a split-off "And"/"So", the end is judged against the words
        # after it, as when the opener was split off.
        following = index + 2 if index + 2 in after_opener else index + 1
        next_text = texts[following] if following < len(texts) else ""
        if index in after_opener:
            # The rest of a unit after its opening "And"/"So": judged against
            # the unit before that word, as if the word were not there.
            starts_cleanly = True
            ends_cleanly = _ends_cleanly(text, end_confidence, next_text) or not next_text
        elif index + 1 in after_opener:
            # The lone opening word itself: never a clip edge.
            starts_cleanly = ends_cleanly = False
        else:
            previous_text = texts[index - 1] if index else None
            # A start is only as clean as the end of the unit before it,
            # unless that unit is long past: after a silence or an
            # untranscribed stretch of SPEECH_BREAK_SECONDS the speaker
            # starts afresh (2.9.1).
            gap_before = (
                float(group[0]["start"]) - float(groups[index - 1][0][-1]["end"]) if index else 0
            )
            starts_cleanly = _starts_cleanly(text, start_confidence, previous_text) and (
                index == 0
                or gap_before >= SPEECH_BREAK_SECONDS
                or _ends_cleanly(previous_text or "", start_confidence, text)
            )
            ends_cleanly = _ends_cleanly(text, end_confidence, next_text) or not next_text
        units.append(
            ThoughtUnit(
                id=index,
                start=float(group[0]["start"]),
                end=float(group[-1]["end"]),
                text=text,
                start_confidence=start_confidence,
                end_confidence=end_confidence,
                starts_cleanly=starts_cleanly,
                ends_cleanly=ends_cleanly,
                preceding_context=texts[index - 1][-240:] if index else "",
                following_context=texts[index + 1][:240] if index + 1 < len(texts) else "",
                opener=index + 1 in after_opener,
            )
        )
    return units


def _split_openers(groups):
    """Split an opening "And"/"So" off a unit whose rest can start a clip.

    Editors cut a leading "And" ("And the example of this hadith, this very
    famous hadith, is where Abu Hurayla said…", Humanity #2, 63.5 s). Such a
    unit could never start a clip because "and" continues the sentence before
    it. Here the word becomes its own unit (``opener``, never an edge) when
    the rest, without it, starts cleanly: its own words open a thought and
    the unit before ended one (or lies ``SPEECH_BREAK_SECONDS`` back). The
    clip then starts at the second word, so the "And" is neither heard nor
    captioned. Returns the new groups and the indexes of the units that
    follow a split-off opener (2.9.1).
    """
    split: list[tuple[list[dict[str, Any]], float, float]] = []
    after_opener: set[int] = set()

    def rest_starts(previous, opener_word, rest_text, start_confidence):
        previous_text = _join(previous[0])
        gap = float(opener_word["start"]) - float(previous[0][-1]["end"])
        return _starts_cleanly(rest_text, start_confidence, previous_text) and (
            gap >= SPEECH_BREAK_SECONDS or _ends_cleanly(previous_text, start_confidence, rest_text)
        )

    for index, (words, start_confidence, end_confidence) in enumerate(groups):
        first = _words_of(str(words[0]["text"]))
        rest = words[1:]
        previous = groups[index - 1] if index else None
        if first in (["and"], ["so"]) and previous is not None:
            if rest and rest_starts(previous, words[0], _join(rest), start_confidence):
                split.append(([words[0]], start_confidence, 0.0))
                after_opener.add(len(split))
                split.append((rest, start_confidence, end_confidence))
                continue
            # Whisper already made the word its own unit: "So" ◀ "the
            # Prophet ﷺ come to Abu Hurayla…" (Humanity #2, 86.7 s).
            following = groups[index + 1] if index + 1 < len(groups) else None
            if (
                not rest
                and following
                and rest_starts(previous, words[0], _join(following[0]), following[1])
            ):
                split.append((words, start_confidence, 0.0))
                after_opener.add(len(split))
                continue
        split.append((words, start_confidence, end_confidence))
    return split, after_opener


def thought_units_payload(payload: dict[str, Any], units: list[ThoughtUnit]) -> dict[str, Any]:
    return {
        "schema_version": 1,
        "boundary_engine_version": BOUNDARY_ENGINE_VERSION,
        "language": payload.get("language", "und"),
        "units": [unit.as_dict() for unit in units],
    }


def units_as_entries(units: list[ThoughtUnit]) -> list[dict[str, Any]]:
    return [
        {
            "unit_id": unit.id,
            "start": unit.start,
            "end": unit.end,
            "text": unit.text,
            "start_confidence": unit.start_confidence,
            "end_confidence": unit.end_confidence,
            "starts_cleanly": unit.starts_cleanly,
            "ends_cleanly": unit.ends_cleanly,
            "preceding_context": unit.preceding_context,
            "following_context": unit.following_context,
            "opener": unit.opener,
        }
        for unit in units
    ]


def skip_opener(entries: list[dict[str, Any]], first: int) -> int:
    """``first + 1`` when ``first`` is a lone opening "And"/"So" before a clean start.

    A model pick that starts on the split-off word starts at the clean unit
    right after it instead of moving back into the previous thought.
    """
    if (
        0 <= first < len(entries) - 1
        and entries[first].get("opener")
        and entries[first + 1].get("starts_cleanly")
    ):
        return first + 1
    return first


def extend_to_minimum(
    entries: list[dict[str, Any]], first: int, last: int, min_seconds: float = MIN_CLIP_SECONDS
) -> tuple[int, int]:
    """Lengthen a too-short model pick with neighbouring units. Never shortens speech.

    Small local models often return one or two units (a few seconds) for a
    highlight. The pick still marks a promising moment, so grow it forward
    (letting the speaker continue), then backward, until it reaches the minimum.
    Out-of-range picks are returned unchanged for the validator to reject.
    """
    if not (0 <= first <= last < len(entries)):
        return first, last
    while (
        last < len(entries) - 1
        and float(entries[last]["end"]) - float(entries[first]["start"]) < min_seconds
    ):
        last += 1
    while first > 0 and float(entries[last]["end"]) - float(entries[first]["start"]) < min_seconds:
        first -= 1
    return first, last


def clean_ranges_within(
    entries: list[dict[str, Any]],
    first: int,
    last: int,
    max_seconds: float,
    min_seconds: float = MIN_CLIP_SECONDS,
    limit: int = 2,
) -> list[tuple[int, int]]:
    """Complete, non-overlapping ranges inside a pick that is too long.

    Some models mark a whole 80-180 s passage instead of a reel-length part of
    it. Rather than discard it, keep up to ``limit`` ranges that lie entirely
    inside the pick, start and end cleanly, and last ``min_seconds`` to
    ``max_seconds``. Working from the start of the pick, each range is the
    longest that fits; the next one begins after it. Nothing outside the
    model's own pick is used, and speech is never cut mid-thought.
    """
    found: list[tuple[int, int]] = []
    if not (0 <= first <= last < len(entries)):
        return found
    start_index = first
    while start_index <= last and len(found) < limit:
        if not entries[start_index].get("starts_cleanly", False):
            start_index += 1
            continue
        best = None
        for end_index in range(start_index, last + 1):
            duration = float(entries[end_index]["end"]) - float(entries[start_index]["start"])
            if duration > max_seconds:
                break
            if duration >= min_seconds and entries[end_index].get("ends_cleanly", False):
                best = end_index
        if best is None:
            start_index += 1
            continue
        found.append((start_index, best))
        start_index = best + 1
    return found


def clean_segment(entries: list[dict[str, Any]], first: int, last: int):
    """One part of a stitched clip with clean edges, or ``None``. Never shortens speech.

    Like ``validate_candidate`` without the length limits: the edges move only
    outward, to the nearest unit that starts (ends) a complete thought.
    """
    if not (0 <= first <= last < len(entries)):
        return None
    first = min(skip_opener(entries, first), last)
    while first > 0 and not entries[first].get("starts_cleanly", False):
        first -= 1
    while last < len(entries) - 1 and not entries[last].get("ends_cleanly", False):
        last += 1
    if not entries[first].get("starts_cleanly", False) or not entries[last].get(
        "ends_cleanly", False
    ):
        return None
    return first, last


def validate_candidate(entries: list[dict[str, Any]], first: int, last: int, max_seconds: int):
    """Return a complete candidate range or ``None``. Never shorten speech
    (except a split-off opening "And"/"So", see ``skip_opener``)."""
    if not (0 <= first <= last < len(entries)):
        return None
    first = min(skip_opener(entries, first), last)
    while first > 0 and not entries[first].get("starts_cleanly", False):
        first -= 1
    while last < len(entries) - 1 and not entries[last].get("ends_cleanly", False):
        last += 1
    start, end = float(entries[first]["start"]), float(entries[last]["end"])
    duration = end - start
    if not (25 <= duration <= max_seconds):
        return None
    if not entries[first].get("starts_cleanly", False) or not entries[last].get(
        "ends_cleanly", False
    ):
        return None
    return first, last
