"""Clean edges in stretches Whisper wrote without punctuation (2.9.1).

Examples come from "Humanity of the Prophet ﷺ #2", where 229-445 s had no
clean start or end at all before 2.9.1.
"""

import unittest

from mwn_app import semantic_boundaries as sb


def payload(*segments):
    """Segments given as lists of ``(word, start, end)``."""
    return {
        "segments": [
            {
                "start": words[0][1],
                "end": words[-1][2],
                "text": " ".join(w for w, _, _ in words),
                "words": [
                    {"text": f" {w}", "start": s, "end": e, "segment_index": index}
                    for w, s, e in words
                ],
            }
            for index, words in enumerate(segments)
        ]
    }


def timed(text, start, step=0.2):
    words = text.split()
    return [
        (w, round(start + i * step, 3), round(start + (i + 1) * step, 3))
        for i, w in enumerate(words)
    ]


def texts(units):
    return [(u.text, u.starts_cleanly, u.ends_cleanly) for u in units]


class SilenceGoesToTheSegmentEdgeTests(unittest.TestCase):
    def test_whisper_stretching_the_next_word_over_the_pause(self):
        # Real timings: "day" ends 294.17, "he" 294.17-294.85 covers the
        # silence 294.24-294.83, then "was hungry".
        words = [
            {"text": " day", "start": 293.99, "end": 294.17, "segment_index": 0},
            {"text": " he", "start": 294.17, "end": 294.85, "segment_index": 1},
            {"text": " was", "start": 294.85, "end": 294.97, "segment_index": 1},
        ]
        gaps = sb.audio_pauses_between_words(words, [(294.24, 294.83)])
        self.assertAlmostEqual(gaps[0], 0.59)
        self.assertEqual(gaps[1], 0.0)

    def test_without_a_segment_edge_the_nearest_boundary_still_wins(self):
        words = [
            {"text": " day", "start": 293.99, "end": 294.17, "segment_index": 0},
            {"text": " he", "start": 294.17, "end": 294.85, "segment_index": 0},
            {"text": " was", "start": 294.85, "end": 294.97, "segment_index": 0},
        ]
        gaps = sb.audio_pauses_between_words(words, [(294.24, 294.83)])
        self.assertEqual(gaps[0], 0.0)
        self.assertAlmostEqual(gaps[1], 0.59)

    def test_old_payloads_without_segment_index_get_one(self):
        data = payload(timed("he was hungry", 0), timed("you understand", 1))
        for segment in data["segments"]:
            for word in segment["words"]:
                del word["segment_index"]
        self.assertEqual([w["segment_index"] for w in sb._words(data)], [0, 0, 0, 1, 1])


class PhraseEdgeTests(unittest.TestCase):
    def test_segment_edge_with_a_pause_ends_a_thought(self):
        units = sb.build_thought_units(
            payload(
                timed("in the middle of the day", 0),
                timed("he was hungry for a long time", 1.7),
                timed("they did not have any food", 3.3),
            ),
            audio_pauses=[(1.25, 1.7), (2.95, 3.3)],
        )
        self.assertEqual(
            texts(units),
            [
                ("in the middle of the day", True, True),
                ("he was hungry for a long time", True, True),
                ("they did not have any food", True, True),
            ],
        )
        self.assertEqual(units[0].end_confidence, sb.SEGMENT_PAUSE_CONFIDENCE)

    def test_a_segment_edge_before_a_noun_is_not_a_boundary(self):
        # "so that it will be a pleasant" ◀ "experience on the day of judgment"
        units = sb.build_thought_units(
            payload(
                timed("so that it will be a pleasant", 0),
                timed("experience on the day of judgment", 1.9),
            ),
            audio_pauses=[(1.4, 1.9)],
        )
        self.assertFalse(units[0].ends_cleanly)

    def test_stream_without_pauses_breaks_before_a_pronoun(self):
        # Humanity #2, 343.96-349.4 s: no pause and no punctuation.
        units = sb.build_thought_units(
            payload(
                timed("they don't keep food in their home", 0),
                timed("they don't really keep anything", 1.4),
                timed("in plan of the future", 2.4),
            )
        )
        self.assertEqual(
            [u.text for u in units],
            [
                "they don't keep food in their home",
                "they don't really keep anything in plan of the future",
            ],
        )
        self.assertTrue(units[0].ends_cleanly)
        self.assertEqual(units[0].end_confidence, sb.UNPUNCTUATED_PHRASE_CONFIDENCE)

    def test_stream_rule_never_breaks_before_the_or_who(self):
        units = sb.build_thought_units(
            payload(timed("you could see", 0), timed("the whiteness of his armpit", 0.6))
        )
        self.assertEqual(len(units), 1)
        units = sb.build_thought_units(
            payload(timed("I envy Tariq and Abdullah", 0), timed("who saw the Prophet", 1.0))
        )
        self.assertEqual(len(units), 1)

    def test_stream_rule_is_off_near_punctuation(self):
        units = sb.build_thought_units(
            payload(
                timed("We went home.", 0),
                timed("they don't keep food in their home", 2.0),
                timed("they don't really keep anything", 3.4),
            )
        )
        self.assertNotIn("they don't keep food in their home", [u.text for u in units])


class SpeechBreakTests(unittest.TestCase):
    def test_a_unit_after_a_long_untranscribed_stretch_may_start_a_clip(self):
        # Humanity #2: "…choose so", 16 s Whisper did not transcribe, then
        # "you left the house in hunger…".
        units = sb.build_thought_units(
            payload(
                timed("don't do that choose so", 0),
                timed("you left the house in hunger", 17.0),
            )
        )
        self.assertFalse(units[0].ends_cleanly)
        self.assertTrue(units[1].starts_cleanly)

    def test_a_short_pause_keeps_the_old_rule(self):
        units = sb.build_thought_units(
            payload(timed("don't do that choose so", 0), timed("you left the house", 2.0))
        )
        self.assertFalse(units[1].starts_cleanly)

    def test_a_continuation_after_a_long_break_still_does_not_start(self):
        units = sb.build_thought_units(
            payload(timed("he went to the market", 0), timed("and then he came back", 9.0))
        )
        self.assertFalse(units[1].starts_cleanly)


class OpeningAndTests(unittest.TestCase):
    def build(self, second):
        return sb.build_thought_units(
            payload(
                timed("they really meant something to me.", 0),
                timed(second, 2.5),
            )
        )

    def test_and_is_split_off_when_the_rest_opens_a_thought(self):
        # Humanity #2, 63.5 s: "And the example of this hadith, this very
        # famous hadith, is where Abu Hurayla said…"
        units = self.build("And the example of this hadith is where Abu Hurayla said")
        self.assertEqual(
            [u.text for u in units[1:]],
            ["And", "the example of this hadith is where Abu Hurayla said"],
        )
        self.assertTrue(units[1].opener)
        self.assertEqual((units[1].starts_cleanly, units[1].ends_cleanly), (False, False))
        self.assertTrue(units[2].starts_cleanly)
        self.assertEqual(units[2].start, 2.7)

    def test_the_unit_before_a_split_and_may_end_a_clip(self):
        units = self.build("And the example of this hadith is where Abu Hurayla said")
        self.assertTrue(units[0].ends_cleanly)

    def test_a_lone_so_unit_works_the_same(self):
        units = sb.build_thought_units(
            payload(
                timed("they really meant something to me.", 0),
                [("So", 2.5, 2.8)],
                timed("the Prophet came to Abu Hurayla", 4.0),
            )
        )
        self.assertEqual([u.text for u in units[1:]], ["So", "the Prophet came to Abu Hurayla"])
        self.assertTrue(units[1].opener)
        self.assertTrue(units[2].starts_cleanly)
        self.assertTrue(units[0].ends_cleanly)

    def test_and_then_stays_together(self):
        units = self.build("and then he came back")
        self.assertEqual(len(units), 2)
        self.assertFalse(units[1].starts_cleanly)

    def test_and_after_an_unfinished_sentence_stays_together(self):
        units = sb.build_thought_units(
            payload(timed("he went to the", 0), timed("And the market was closed", 2.5))
        )
        self.assertEqual(len(units), 2)

    def test_a_pick_on_the_lone_and_starts_after_it(self):
        units = sb.units_as_entries(
            self.build("And the example of this hadith is where Abu Hurayla said it")
        )
        self.assertEqual(sb.skip_opener(units, 1), 2)
        self.assertEqual(sb.clean_segment(units, 1, 2), (2, 2))
        self.assertEqual(sb.skip_opener(units, 0), 0)


class WordCheckTests(unittest.TestCase):
    def test_an_honorific_needs_no_translation_after_it(self):
        self.assertTrue(
            sb._ends_cleanly(
                "he left his house hungry عليه الصلاة والسلام", 0.8, "he walked out of his door"
            )
        )
        self.assertTrue(sb._ends_cleanly("Abu Hurayra رضي الله عنه", 0.8, "he was there"))

    def test_an_arabic_quote_still_needs_its_translation(self):
        self.assertFalse(
            sb._ends_cleanly("فقال أين أبو الهيثم فقال خرج", 0.8, "he said he's not here")
        )

    def test_and_if_clause_waits_for_its_main_clause(self):
        self.assertFalse(sb._ends_cleanly("and if he asks me", 0.8, "I will give him"))

    def test_filler_and_why_endings_hang(self):
        self.assertFalse(sb._ends_cleanly("they put the uh", 0.8, "the news on"))
        self.assertFalse(sb._ends_cleanly("this is why", 0.8, "he needed something"))

    def test_or_continues_an_arabic_verse(self):
        self.assertFalse(sb._ends_cleanly("هل ينظرون إلا أن تأتيهم الملائكة", 0.8, "أو يأتي ربك"))


if __name__ == "__main__":
    unittest.main()
