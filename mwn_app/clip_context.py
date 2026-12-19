"""Name the person a clip's opening "he/she/they" refers to.

A clip often starts mid-story: "He left his house hungry…" is clear in the
talk, where the Prophet ﷺ was named a minute earlier, but a stranger watching
the reel has no idea who "he" is. Asking the model not to pick such passages
was not enough, and rejecting them all loses good narration (about 30 strong
starts in the saved talks begin with a pronoun).

So every candidate clip goes through three steps:

1. ``opening_pronoun`` (deterministic) finds a third-person pronoun near the
   start that comes before any named person or person noun.
2. ``resolve_referent`` asks the local model who it refers to, given what
   was said before the clip. The answer is accepted only when its words
   actually appear in that earlier transcript, so a name is never invented.
3. ``annotate_pronoun`` writes the name into the first caption that uses the
   pronoun, as an editor's bracket: "He [the Prophet ﷺ] left his house…".

A clip whose referent cannot be confirmed is capped below the score cut-off.
"""

import re

# Words before the first third-person pronoun that this check reads.
OPENING_WORDS = 30
# Transcript before the clip the model may use to find the referent.
CONTEXT_SECONDS = 150.0
CONTEXT_CHARS = 1800
MAX_LABEL_WORDS = 6

SUBJECT_OBJECT = {
    "he",
    "him",
    "himself",
    "she",
    "her",
    "herself",
    "they",
    "them",
    "themselves",
}
POSSESSIVE = {"his", "hers", "their", "theirs"}
PRONOUNS = SUBJECT_OBJECT | POSSESSIVE

# Nouns that name who the story is about, so a later "he" has a referent.
PERSON_NOUNS = {
    "prophet",
    "messenger",
    "rasulullah",
    "rasool",
    "rasul",
    "nabi",
    "allah",
    "god",
    "lord",
    "man",
    "men",
    "woman",
    "women",
    "boy",
    "girl",
    "child",
    "children",
    "son",
    "daughter",
    "father",
    "mother",
    "husband",
    "wife",
    "brother",
    "sister",
    "friend",
    "companion",
    "companions",
    "sahabi",
    "sahaba",
    "sahabah",
    "king",
    "queen",
    "people",
    "person",
    "family",
    "imam",
    "sheikh",
    "shaykh",
    "scholar",
    "teacher",
    "student",
    "servant",
    "slave",
    "bedouin",
    "neighbor",
    "neighbour",
    "guest",
    "guests",
    "ansar",
    "muhajirun",
}
NAME_PREFIXES = ("abu", "umm", "ibn", "bint", "al-")
# Capitalised words that are never a person's name.
NOT_NAMES = {"i", "i'm", "i've", "i'll", "i'd", "ok", "okay"}
PROPHET_LABEL = re.compile(
    r"^(?:the )?(?:prophet(?: muhammad)?|messenger(?: of allah)?|rasul ?ullah|rasulullah)$",
    re.IGNORECASE,
)

_TOKEN = re.compile(r"[A-Za-zÀ-ɏ'’-]+|[؀-ۿ]+|[.!?؟]")
_ARABIC = re.compile(r"[؀-ۿ]")


def _tokens(text):
    return _TOKEN.findall(str(text))


def opening_pronoun(text):
    """The first third-person pronoun with no named person before it, or None.

    Only the first ``OPENING_WORDS`` words are read. A capitalised word in the
    middle of a sentence, an Abu/Umm/Ibn name, Arabic script (often a name or
    title such as رسول الله) or a person noun before the pronoun counts as a
    referent, so "A man came to the Prophet ﷺ and he said" is not flagged.
    """
    sentence_start = True
    words = 0
    for token in _tokens(text):
        if token in ".!?؟":
            sentence_start = True
            continue
        words += 1
        if words > OPENING_WORDS:
            return None
        low = token.lower().replace("’", "'")
        if low in PRONOUNS:
            return low
        if _ARABIC.search(token) or low in PERSON_NOUNS or low.startswith(NAME_PREFIXES):
            return None
        if token[0].isupper() and not sentence_start and low not in NOT_NAMES:
            return None
        sentence_start = False
    return None


def context_before(entries, first, seconds=CONTEXT_SECONDS, max_chars=CONTEXT_CHARS):
    """Transcript text spoken in the ``seconds`` before entry ``first``."""
    if first <= 0:
        return ""
    clip_start = float(entries[first]["start"])
    parts, size = [], 0
    for index in range(first - 1, -1, -1):
        entry = entries[index]
        if clip_start - float(entry["start"]) > seconds:
            break
        text = " ".join(str(entry["text"]).split())
        if size + len(text) > max_chars:
            break
        parts.append(text)
        size += len(text) + 1
    return " ".join(reversed(parts))


_ECHO_STOP = {
    "the",
    "a",
    "an",
    "and",
    "of",
    "to",
    "in",
    "on",
    "at",
    "it",
    "is",
    "was",
    "he",
    "she",
    "they",
    "his",
    "her",
    "their",
    "him",
    "them",
    "that",
    "this",
    "so",
    "you",
    "i",
    "we",
    "for",
    "with",
    "be",
    "are",
    "not",
    "no",
    "there",
}


def _echo_words(text):
    return {
        w for w in re.findall(r"[a-z']+", str(text).lower()) if w not in _ECHO_STOP and len(w) > 2
    }


def echo_lines(entries, first, clip_text, limit=2):
    """Earlier lines of the talk that the clip opening repeats.

    Speakers often retell a scene they narrated minutes before: the clip "He
    left his house hungry" echoes "the Prophet left his house at a time where
    he never left his house" at 01:06. Lines sharing at least two content
    words with the clip's first sentence are returned, best match first,
    with the line before each so the named person is included.
    """
    opening = re.split(r"(?<=[.!?])\s+", str(clip_text).strip(), maxsplit=1)[0]
    wanted = _echo_words(opening)
    if len(wanted) < 2:
        return []
    scored = []
    for index in range(first):
        overlap = len(wanted & _echo_words(entries[index]["text"]))
        if overlap >= 2:
            scored.append((overlap, index))
    lines = []
    for _overlap, index in sorted(scored, key=lambda item: (-item[0], -item[1]))[:limit]:
        start = max(0, index - 1)
        lines.append(" ".join(" ".join(str(e["text"]).split()) for e in entries[start : index + 1]))
    return lines


def _content_words(text):
    words = re.findall(r"[a-zÀ-ɏ]+|[؀-ۿ]+", str(text).lower())
    return [w for w in words if w not in {"the", "a", "an", "of", "and"}]


def _normalized(text):
    text = str(text).lower().replace("ﷺ", " ")
    text = re.sub(r"\(.*?\)", " ", text)
    return " ".join(_content_words(text))


def clean_label(referent):
    """A short display label; any title of the Prophet becomes "the Prophet ﷺ"."""
    label = " ".join(str(referent or "").replace("ﷺ", " ").split()).strip(" .,:;\"'[]()")
    if not label or len(label.split()) > MAX_LABEL_WORDS:
        return ""
    if PROPHET_LABEL.match(label):
        # "Rasulullah", "the Messenger of Allah" and "Prophet" all read as
        # one consistent label for an English audience.
        return "the Prophet ﷺ"
    return label


def referent_is_grounded(referent, earlier_text):
    """True when every content word of the referent was said before the clip."""
    wanted = _content_words(_normalized(referent))
    if not wanted:
        return False
    available = set(_content_words(_normalized(earlier_text)))
    # Whisper spells transliterated names inconsistently; "rasulullah" and
    # "messenger of allah" both mean the Prophet ﷺ.
    if PROPHET_LABEL.match(" ".join(wanted)) or wanted == ["prophet"]:
        available_text = " ".join(available)
        return any(
            word in available_text
            for word in ("prophet", "rasulullah", "messenger", "rasul", "nabi")
        )
    return all(word in available for word in wanted)


MAX_CHOICES = 8
GENERIC_CHOICE = "people in general, not one person"
UNKNOWN_CHOICE = "someone not in this list"
# "they" often means things, not people. A real clip opened "At least when I
# was growing up, they really meant something to me" (they = these hadiths);
# with only people to choose from, the check found nobody and the clip was
# rejected (2.8.16).
NOT_A_PERSON_CHOICE = "not a person (things, ideas or events)"
PROPHET_WORDS = {"prophet", "rasulullah", "rasool", "rasul", "messenger", "nabi"}
# Capitalised words that are places, books or events, not people.
NOT_PEOPLE = {
    "arabia",
    "medina",
    "madinah",
    "mecca",
    "makkah",
    "islam",
    "quran",
    "qur'an",
    "ramadan",
    "jannah",
    "jahannam",
    "hajj",
    "friday",
    "sunday",
    "english",
    "arabic",
}
_DETERMINED_NOUN = re.compile(
    r"\b(?:the|his|her|their|a|an|this|that)\s+(" + "|".join(sorted(PERSON_NOUNS)) + r")\b",
    re.IGNORECASE,
)


def person_mentions(earlier_text):
    """People named or described before the clip, most recent last.

    Picks up any title of the Prophet (shown as "the Prophet"), Allah, names
    written with capitals ("Abu Bakr", "Umar") and described people ("his
    wife", "a man"). The model then chooses among these, so whatever it picks
    was really said.
    """
    found = []  # (position, mention)
    text = str(earlier_text)
    for match in re.finditer(r"\b[\w']+\b", text):
        low = match.group(0).lower()
        if low in PROPHET_WORDS:
            found.append((match.start(), "the Prophet"))
        elif low == "allah":
            found.append((match.start(), "Allah"))
    for match in _DETERMINED_NOUN.finditer(text):
        noun = match.group(1).lower()
        if noun not in PROPHET_WORDS | {"allah", "god", "lord"}:
            found.append((match.start(), match.group(0).lower()))
    # Runs of capitalised words; a run at a sentence start counts only when it
    # has two words or an Abu/Umm/Ibn prefix ("So" or "Then" is not a name).
    for match in re.finditer(
        r"(?:[A-Z][a-z'\-]+)(?:\s+(?:al-|Al-|ibn |bin )?[A-Z][a-z'\-]+)*", text
    ):
        name = match.group(0)
        words = name.split()
        if name.lower() in NOT_PEOPLE or name.lower() in NOT_NAMES:
            continue
        if words[0].lower() in PROPHET_WORDS | {"allah", "the"}:
            continue
        if re.search(r"n't$|'(?:s|re|ll|ve|d|m)$", name.lower()):
            continue
        before = text[: match.start()].rstrip()
        # English after Arabic recitation starts a new sentence too.
        sentence_start = not before or before[-1] in ".!?؟،" or bool(_ARABIC.match(before[-1]))
        if sentence_start and len(words) < 2 and not name.lower().startswith(NAME_PREFIXES):
            continue
        if sentence_start and len(words) >= 2 and not name.lower().startswith(NAME_PREFIXES):
            # "So Abu Bakr" -> "Abu Bakr"; "Then Umar" -> "Umar".
            words = words[1:]
            name = " ".join(words)
        if name.lower() in PERSON_NOUNS or name.lower() in NOT_PEOPLE:
            continue
        found.append((match.start(), name))
    latest = {}
    for position, mention in sorted(found):
        key = _normalized(mention)
        latest.pop(key, None)
        latest[key] = mention
    return list(latest.values())[-MAX_CHOICES:]


def referent_schema(choices):
    return {
        "type": "object",
        "properties": {
            "answer": {
                "type": "string",
                "enum": [*choices, GENERIC_CHOICE, NOT_A_PERSON_CHOICE, UNKNOWN_CHOICE],
            }
        },
        "required": ["answer"],
        "additionalProperties": False,
    }


def referent_messages(pronoun, earlier_text, clip_text, choices, echoes=()):
    opening = " ".join(str(clip_text).split()[:60])
    listed = "\n".join(
        f"- {choice}" for choice in [*choices, GENERIC_CHOICE, NOT_A_PERSON_CHOICE, UNKNOWN_CHOICE]
    )
    echo_block = (
        "THE CLIP OPENING RETELLS THIS EARLIER LINE OF THE TALK:\n" + "\n".join(echoes) + "\n\n"
        if echoes
        else ""
    )
    return [
        {
            "role": "system",
            "content": (
                "A short video clip is cut from a longer talk. The clip opening uses "
                f"'{pronoun}' but never says who that is. Read what was said just before the "
                f"clip and choose who '{pronoun}' refers to, from the list only. Follow the "
                "story: it is usually the person the story is about, who acts in the clip "
                "opening, not merely the last name mentioned. Choose "
                f"'{GENERIC_CHOICE}' only when it means anyone, '{NOT_A_PERSON_CHOICE}' when "
                f"it refers to things such as hadiths, stories or events, and "
                f"'{UNKNOWN_CHOICE}' when you cannot tell."
            ),
        },
        {
            "role": "user",
            "content": (
                f"{echo_block}"
                f"SAID JUST BEFORE THE CLIP:\n{earlier_text or '(nothing)'}\n\n"
                f"CLIP OPENING:\n{opening}\n\n"
                f"Who does '{pronoun}' refer to? Choose one:\n{listed}"
            ),
        },
    ]


def resolve_referent(pronoun, earlier_text, clip_text, ask_model, echoes=()):
    """Return ``{"status", "label"}`` for a flagged clip opening.

    ``ask_model(messages, schema)`` returns the parsed JSON answer. Status is
    ``named`` (show ``label`` on screen), ``clear`` (nothing to add) or
    ``unresolved`` (the clip should not be published as is).

    A wrong name on screen is worse than none, so the model is asked twice,
    with the choices in opposite orders, and a name is shown only when both
    answers agree. Small local models otherwise tend to pick by position.
    """
    echoes = [line for line in echoes if line]
    source = " ".join([*echoes, str(earlier_text)])
    choices = person_mentions(source)
    answers = []
    for ordered in (choices, list(reversed(choices))):
        try:
            answer = ask_model(
                referent_messages(pronoun, earlier_text, clip_text, ordered, echoes),
                referent_schema(ordered),
            )
        except Exception:
            return {"status": "unresolved", "label": ""}
        answers.append(str((answer or {}).get("answer", "")))
        if answers[0] == UNKNOWN_CHOICE:
            break
    if len(answers) < 2 or answers[0] != answers[1]:
        return {"status": "unresolved", "label": ""}
    picked = answers[0]
    if picked in (GENERIC_CHOICE, NOT_A_PERSON_CHOICE):
        return {"status": "clear", "label": ""}
    # The schema restricts the answer to the list; the grounding check is a
    # second guard in case a model ignores the schema.
    if picked in choices and referent_is_grounded(picked, source):
        label = clean_label(picked)
        if label:
            return {"status": "named", "label": label}
    return {"status": "unresolved", "label": ""}


def _possessive(label):
    if label.endswith(" ﷺ"):
        return label[:-2] + "'s ﷺ"
    return label + "'s"


def annotate_pronoun(text, pronoun, label):
    """Insert ``label`` at the first use of ``pronoun`` in ``text``.

    "He left" becomes "He [the Prophet ﷺ] left"; "his house" becomes
    "[the Prophet's ﷺ] house". Returns ``(new_text, changed)``.
    """
    if not label or not pronoun:
        return text, False
    pattern = re.compile(rf"\b{re.escape(pronoun)}\b", re.IGNORECASE)
    match = pattern.search(str(text))
    if not match:
        return text, False
    word = match.group(0)
    if pronoun in POSSESSIVE:
        replacement = f"[{_possessive(label)}]"
        if word[0].isupper():
            replacement = "[" + replacement[1].upper() + replacement[2:]
    else:
        replacement = f"{word} [{label}]"
    return str(text)[: match.start()] + replacement + str(text)[match.end() :], True


def annotate_caption_entries(entries, pronoun, label):
    """Annotate the first caption cue that uses the pronoun; return new cues."""
    result, done = [], False
    for cue in entries:
        if not done:
            text, done = annotate_pronoun(cue.get("text", ""), pronoun, label)
            if done:
                cue = {**cue, "text": text}
        result.append(cue)
    return result
