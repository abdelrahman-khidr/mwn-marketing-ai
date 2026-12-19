"""Opening "he/she/they" in a clip is named on screen or the clip is demoted.

The real case: a reel from a hadith talk opened on "He left his house
hungry." The Prophet ﷺ was named about 45 seconds earlier, inside Arabic
narration, so the clip never said who "he" was.
"""

import unittest

from mwn_app.clip_context import (
    GENERIC_CHOICE,
    NOT_A_PERSON_CHOICE,
    UNKNOWN_CHOICE,
    annotate_caption_entries,
    annotate_pronoun,
    clean_label,
    context_before,
    echo_lines,
    opening_pronoun,
    person_mentions,
    referent_is_grounded,
    resolve_referent,
)
from mwn_app.clip_engine import (
    NEGATIVE_REASON_CAP,
    adjusted_highlight_score,
    resolve_opening_referents,
)

CLIP_TEXT = (
    "He left his house hungry. He walked out of his door, in the middle of the day. "
    "He was hungry. You understand? He was hungry. There was no food in the house."
)
EARLIER = (
    "So the Prophet ﷺ came to Abu Hurayla. Then he went over to the stable. "
    "فَقَالَ صَلَىٰهِ لَا تَذْبَحْ ذَا تَدَرْ Don't slaughter one that has milk. "
    "He knows what he's going to do."
)


def model_answer(answer):
    calls = []

    def ask(messages, schema):
        calls.append((messages, schema))
        return {"answer": answer}

    return ask, calls


class OpeningPronounTests(unittest.TestCase):
    def test_real_clip_opening_is_flagged(self):
        self.assertEqual(opening_pronoun(CLIP_TEXT), "he")

    def test_named_person_before_pronoun_is_not_flagged(self):
        for text in (
            "A man came to the Prophet ﷺ and he said, teach me.",
            "Abu Bakr walked in and he was crying.",
            "So the wife opens the door and she says he is not here.",
            "When Umar heard this, he stood up.",
            "رسول الله said to him, sit down.",
        ):
            with self.subTest(text=text):
                self.assertIsNone(opening_pronoun(text))

    def test_speaker_only_opening_is_not_flagged(self):
        self.assertIsNone(opening_pronoun("I want you to think about this. You know it."))

    def test_possessive_and_plural_openings_are_flagged(self):
        self.assertEqual(opening_pronoun("His face changed color."), "his")
        self.assertEqual(opening_pronoun("So they go and knock on the door."), "they")

    def test_pronoun_after_the_opening_words_is_ignored(self):
        text = " ".join(["word"] * 40) + " he said"
        self.assertIsNone(opening_pronoun(text))


class ResolveReferentTests(unittest.TestCase):
    def test_people_before_the_clip_are_the_choices(self):
        self.assertEqual(person_mentions(EARLIER), ["the Prophet", "Abu Hurayla"])
        mentions = person_mentions(
            "The Prophet ﷺ and Abu Bakr and Umar and Huraira are all standing there. "
            "So the wife opens that door. He lived in Medina a long time. Then Abu Haylam is coming."
        )
        self.assertEqual(
            mentions, ["the Prophet", "Abu Bakr", "Umar", "Huraira", "the wife", "Abu Haylam"]
        )

    def test_earlier_name_found_in_transcript_is_shown(self):
        ask, calls = model_answer("the Prophet")
        result = resolve_referent("he", EARLIER, CLIP_TEXT, ask)
        self.assertEqual(result, {"status": "named", "label": "the Prophet ﷺ"})
        self.assertEqual(len(calls), 2)
        first = calls[0][1]["properties"]["answer"]["enum"]
        second = calls[1][1]["properties"]["answer"]["enum"]
        fixed = [GENERIC_CHOICE, NOT_A_PERSON_CHOICE, UNKNOWN_CHOICE]
        self.assertEqual(first, ["the Prophet", "Abu Hurayla", *fixed])
        self.assertEqual(second, ["Abu Hurayla", "the Prophet", *fixed])

    def test_answers_that_disagree_name_nobody(self):
        # qwen3.5:4b answered by list position on the real clip.
        answers = iter(["Abu Hurayla", "the Prophet"])
        result = resolve_referent("he", EARLIER, CLIP_TEXT, lambda m, s: {"answer": next(answers)})
        self.assertEqual(result["status"], "unresolved")

    def test_echoed_line_supplies_the_name(self):
        entries = [
            {"start": 63.0, "text": "And the example of this hadith,"},
            {"start": 66.0, "text": "is where Abu Hurayla said the Prophet left his house"},
            {"start": 70.0, "text": "So you know where I'm going."},
            {"start": 288.0, "text": "He left his house hungry."},
        ]
        echoes = echo_lines(entries, 3, "He left his house hungry. He walked out.")
        self.assertEqual(
            echoes,
            [
                "And the example of this hadith, is where Abu Hurayla said the Prophet "
                "left his house"
            ],
        )
        ask, calls = model_answer("the Prophet")
        result = resolve_referent(
            "he", "Don't slaughter one that has milk.", CLIP_TEXT, ask, echoes
        )
        self.assertEqual(result["label"], "the Prophet ﷺ")
        self.assertIn("RETELLS THIS EARLIER LINE", calls[0][0][1]["content"])

    def test_invented_name_is_rejected(self):
        ask, _ = model_answer("Uthman ibn Affan")
        self.assertEqual(resolve_referent("he", EARLIER, CLIP_TEXT, ask)["status"], "unresolved")

    def test_unknown_or_failed_model_is_unresolved(self):
        ask, _ = model_answer(UNKNOWN_CHOICE)
        self.assertEqual(resolve_referent("he", EARLIER, CLIP_TEXT, ask)["status"], "unresolved")

        def broken(messages, schema):
            raise RuntimeError("Ollama is not running")

        self.assertEqual(resolve_referent("he", EARLIER, CLIP_TEXT, broken)["status"], "unresolved")

    def test_generic_they_needs_no_label(self):
        ask, _ = model_answer(GENERIC_CHOICE)
        result = resolve_referent("they", "", "They say patience is bitter.", ask)
        self.assertEqual(result, {"status": "clear", "label": ""})

    def test_they_meaning_things_needs_no_label(self):
        # "Humanity #2", 2026-11-25: "they" are the hadiths. With only people
        # to choose from this clip was rejected under gate G5.
        ask, calls = model_answer(NOT_A_PERSON_CHOICE)
        result = resolve_referent(
            "they",
            "And I find these hadith that talk about that human side of the Prophet are very "
            "dear to me.",
            "At least when I was growing up, they really meant something to me.",
            ask,
        )
        self.assertEqual(result, {"status": "clear", "label": ""})
        self.assertIn(NOT_A_PERSON_CHOICE, calls[0][0][1]["content"])

    def test_other_names_must_appear_word_for_word(self):
        self.assertTrue(referent_is_grounded("Abu Hurayla", EARLIER))
        self.assertFalse(referent_is_grounded("Abu Bakr", EARLIER))
        self.assertTrue(referent_is_grounded("Rasulullah", "I have Rasulullah at my door"))

    def test_labels(self):
        self.assertEqual(clean_label("Rasulullah"), "the Prophet ﷺ")
        self.assertEqual(clean_label("the Messenger of Allah"), "the Prophet ﷺ")
        self.assertEqual(clean_label("Abu Bakr."), "Abu Bakr")
        self.assertEqual(clean_label("a very long description of some person here"), "")


class AnnotationTests(unittest.TestCase):
    def test_subject_pronoun_keeps_spoken_word(self):
        text, changed = annotate_pronoun("He left his house hungry.", "he", "the Prophet ﷺ")
        self.assertTrue(changed)
        self.assertEqual(text, "He [the Prophet ﷺ] left his house hungry.")

    def test_possessive_pronoun_is_replaced(self):
        text, _ = annotate_pronoun("His face changed.", "his", "the Prophet ﷺ")
        self.assertEqual(text, "[The Prophet's ﷺ] face changed.")
        text, _ = annotate_pronoun("His face changed.", "his", "Abu Bakr")
        self.assertEqual(text, "[Abu Bakr's] face changed.")

    def test_only_first_caption_cue_is_changed(self):
        cues = [
            {"start": 0.0, "end": 1.26, "text": "He left his house hungry."},
            {"start": 2.7, "end": 4.04, "text": "He walked out of his door,"},
        ]
        result = annotate_caption_entries(cues, "he", "the Prophet ﷺ")
        self.assertEqual(result[0]["text"], "He [the Prophet ﷺ] left his house hungry.")
        self.assertEqual(result[1]["text"], "He walked out of his door,")
        self.assertEqual(result[0]["start"], 0.0)
        self.assertEqual(cues[0]["text"], "He left his house hungry.")

    def test_srt_timestamps_are_untouched(self):
        srt = "1\n00:00:00,000 --> 00:00:01,260\nHe left his house hungry.\n"
        text, _ = annotate_pronoun(srt, "he", "the Prophet ﷺ")
        self.assertIn("00:00:00,000 --> 00:00:01,260\nHe [the Prophet ﷺ] left", text)


class BracketSplitTests(unittest.TestCase):
    def test_word_cap_never_splits_a_bracket(self):
        from mwn_app.utilities import limit_cue_words

        # Rendered as "He [the" (0.22 s) + "Prophet ﷺ] left his house hungry."
        cue = {"start": 0.0, "end": 1.26, "text": "He [the Prophet ﷺ] left his house hungry."}
        self.assertEqual([c["text"] for c in limit_cue_words([cue])], [cue["text"]])
        long_cue = {
            "start": 0.0,
            "end": 4.0,
            "text": "So one day He [the Prophet ﷺ] left his house hungry and walked out.",
        }
        parts = [c["text"] for c in limit_cue_words([long_cue])]
        self.assertGreater(len(parts), 1)
        self.assertTrue(any("[the Prophet ﷺ]" in part for part in parts))
        self.assertEqual(" ".join(parts), long_cue["text"])


class PipelineTests(unittest.TestCase):
    def test_context_before_reads_back_in_time(self):
        entries = [
            {"start": 0.0, "end": 5.0, "text": "Too early."},
            {"start": 200.0, "end": 205.0, "text": "the Prophet ﷺ came"},
            {"start": 280.0, "end": 288.0, "text": "He left his house hungry."},
        ]
        self.assertEqual(context_before(entries, 2), "the Prophet ﷺ came")
        self.assertEqual(context_before(entries, 0), "")

    def test_candidates_get_labels_or_status(self):
        candidates = [
            {"text": CLIP_TEXT, "context_before": EARLIER},
            {"text": "A man came to the Prophet ﷺ and he asked.", "context_before": ""},
        ]
        ask, calls = model_answer("the Prophet")
        resolve_opening_referents(candidates, ask_model=ask)
        self.assertEqual(candidates[0]["context_label"], "the Prophet ﷺ")
        self.assertEqual(candidates[0]["context_status"], "named")
        self.assertNotIn("context_status", candidates[1])
        self.assertEqual(len(calls), 2)

    def test_unresolved_opening_is_capped_below_cut_off(self):
        self.assertEqual(
            adjusted_highlight_score(90, "Strong story", {}, "unresolved"), NEGATIVE_REASON_CAP
        )
        self.assertEqual(adjusted_highlight_score(90, "Strong story", {}, "named"), 90)


if __name__ == "__main__":
    unittest.main()
