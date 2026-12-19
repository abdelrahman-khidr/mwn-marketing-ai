import unittest

from mwn_app.semantic_boundaries import (
    audio_pauses_between_words,
    build_thought_units,
    clean_ranges_within,
    extend_to_minimum,
    validate_candidate,
)


def ten_second_units(count):
    return [
        {
            "start": index * 10.0,
            "end": index * 10.0 + 9.5,
            "starts_cleanly": True,
            "ends_cleanly": True,
        }
        for index in range(count)
    ]


def payload(words):
    return {
        "language": "en",
        "segments": [
            {
                "start": words[0][0],
                "end": words[-1][1],
                "text": "",
                "words": [{"start": start, "end": end, "text": text} for start, end, text in words],
            }
        ],
    }


# Whisper often times words back to back: no gap anywhere, so the word timings
# alone show no pause. The speaker really paused at about 2.0 s.
BACK_TO_BACK = [
    (0.0, 0.4, "Death "),
    (0.4, 0.8, "comes "),
    (0.8, 1.2, "to "),
    (1.2, 2.0, "everyone "),
    (2.0, 2.5, "Remember "),
    (2.5, 3.0, "it "),
    (3.0, 3.6, "daily "),
]


class AudioPauseTests(unittest.TestCase):
    def test_contiguous_word_timings_hide_the_pause(self):
        units = build_thought_units(payload(BACK_TO_BACK))
        self.assertEqual(len(units), 1)

    def test_audio_silence_splits_the_thought(self):
        units = build_thought_units(payload(BACK_TO_BACK), audio_pauses=[(1.7, 2.6)])
        self.assertEqual(
            [unit.text for unit in units], ["Death comes to everyone", "Remember it daily"]
        )
        # A 0.9 s pause without punctuation is a likely (not certain) ending.
        self.assertEqual(units[0].end_confidence, 0.80)
        self.assertTrue(units[0].ends_cleanly)
        self.assertTrue(units[1].starts_cleanly)

    def test_each_silence_counts_once_at_the_nearest_word_boundary(self):
        words = [{"start": s, "end": e, "text": t} for s, e, t in BACK_TO_BACK]
        gaps = audio_pauses_between_words(words, [(1.7, 2.6)])
        self.assertAlmostEqual(gaps[3], 0.9)
        self.assertEqual(sum(1 for gap in gaps if gap), 1)

    def test_silence_far_from_any_word_boundary_is_ignored(self):
        words = [{"start": s, "end": e, "text": t} for s, e, t in BACK_TO_BACK]
        # Inside "everyone" (1.2-2.0), more than the tolerance from its edges.
        self.assertEqual(sum(audio_pauses_between_words(words, [(1.45, 1.55)])), 0)
        # Before the first word and after the last.
        self.assertEqual(sum(audio_pauses_between_words(words, [(-2, -1), (5, 6)])), 0)


class ContinuationOpeningTests(unittest.TestCase):
    """Openings found mid-thought in "Mortality #5" reels (2026-11-14)."""

    def units_for(self, second_unit_words):
        # One clean English sentence, a 1-second pause, then the second unit.
        # (Ends on "down": "it" is a dangling ending and never ends cleanly.)
        first = [(0.0, 0.5, "We "), (0.5, 1.0, "all "), (1.0, 1.5, "wrote "), (1.5, 2.0, "down.")]
        second = [(3.0 + 0.5 * i, 3.5 + 0.5 * i, word) for i, word in enumerate(second_unit_words)]
        return build_thought_units(payload(first + second))

    def test_i_mean_does_not_start_a_clip(self):
        units = self.units_for(["I ", "mean ", "basically ", "we ", "need ", "them."])
        self.assertEqual(len(units), 2)
        self.assertFalse(units[1].starts_cleanly)
        # Nor does the sentence it explains end cleanly.
        self.assertFalse(units[0].ends_cleanly)

    def test_hatta_until_does_not_start_a_clip(self):
        units = self.units_for(["حَتَّى ", "مَا ", "يَكُونُ ", "بَيْنَهَا ", "إِلَّا ", "ذِرَاعٌ"])
        self.assertEqual(len(units), 2)
        self.assertFalse(units[1].starts_cleanly)
        self.assertFalse(units[0].ends_cleanly)

    def test_other_openings_are_unchanged(self):
        # (Not "Meaning …": since v5 that opening continues the previous
        # sentence, as in all three real cases; the rarer noun use is lost.)
        units = self.units_for(["Patience ", "is ", "found ", "in ", "deeds."])
        self.assertTrue(units[1].starts_cleanly)
        self.assertTrue(units[0].ends_cleanly)
        # "I" alone, without "mean", is an ordinary opening.
        units = self.units_for(["I ", "remember ", "that ", "night."])
        self.assertTrue(units[1].starts_cleanly)


def two_units(first_words, second_words):
    """Two units with half-second words and a 1-second pause between them."""
    first = [(0.5 * i, 0.5 * i + 0.5, word + " ") for i, word in enumerate(first_words)]
    start = 0.5 * len(first_words) + 1.0
    second = [
        (start + 0.5 * i, start + 0.5 * i + 0.5, word + " ") for i, word in enumerate(second_words)
    ]
    units = build_thought_units(payload(first + second))
    assert len(units) == 2, [unit.text for unit in units]
    return units


class BoundaryRulesV5Tests(unittest.TestCase):
    """Clip edges read in the saved talks on 2026-11-14 (semantic-boundaries-v5)."""

    def assert_end(self, first, second, clean):
        self.assertEqual(two_units(first, second)[0].ends_cleanly, clean, first)

    def assert_start(self, first, second, clean):
        self.assertEqual(two_units(first, second)[1].starts_cleanly, clean, second)

    def test_contraction_without_punctuation_does_not_end(self):
        self.assert_end(["Ihsan", "is", "simple", "it's"], ["for", "you", "to", "worship"], False)
        self.assert_end(["Ihsan", "is", "simple", "it’s"], ["for", "you", "to", "worship"], False)

    def test_dangling_verb_or_adverb_does_not_end(self):
        self.assert_end(
            ["go", "and", "fix", "it", "you", "have"], ["to", "work", "on", "it."], False
        )
        self.assert_end(["this", "hadith", "is", "probably"], ["one", "of", "the", "best."], False)
        self.assert_end(["The", "hadith", "where"], ["Jabir", "was", "strict."], False)

    def test_sentence_punctuation_keeps_soft_endings_clean(self):
        self.assert_end(
            ["What", "is", "it", "that", "I", "want?"], ["Focus", "on", "yourself."], True
        )

    def test_short_opening_clause_does_not_end(self):
        self.assert_end(
            ["As", "much", "as", "we", "love", "our", "children"],
            ["I", "cannot", "imagine", "them", "punished."],
            False,
        )
        # Whisper's sentence punctuation means the clause is complete.
        self.assert_end(
            ["Even", "though", "you", "don't", "see", "Him."],
            ["Yes", "you", "will", "not", "see", "Him."],
            True,
        )

    def test_question_followed_by_another_question_does_not_end(self):
        self.assert_end(
            ["why", "do", "they", "flip?"], ["why", "is", "it", "that", "something", "snaps"], False
        )
        self.assert_end(
            ["Can", "you", "give", "it", "a", "month?"],
            ["Ramadan", "is", "a", "miracle", "worker."],
            True,
        )

    def test_statement_opening_on_a_verb_does_not_start(self):
        sentence = ["We", "all", "wrote", "down."]
        self.assert_start(sentence, ["is", "that", "you", "feel", "hungry"], False)
        self.assert_start(sentence, ["will", "change", "you", "from", "inside"], False)
        # Unpunctuated questions and imperatives still start cleanly.
        self.assert_start(sentence, ["are", "you", "going", "to", "pay", "me"], True)
        self.assert_start(sentence, ["Have", "a", "session", "with", "yourself"], True)

    def test_repeat_neither_starts_nor_is_cut_before(self):
        units = two_units(["they", "always", "do"], ["they", "always", "do"])
        self.assertFalse(units[0].ends_cleanly)
        self.assertFalse(units[1].starts_cleanly)
        # Parallel phrasing is a list, not a repeat.
        units = two_units(
            ["I'm", "going", "to", "provoke", "him."], ["I'm", "going", "to", "come", "up."]
        )
        self.assertTrue(units[0].ends_cleanly)
        self.assertTrue(units[1].starts_cleanly)

    def test_new_continuation_openings(self):
        sentence = ["We", "all", "wrote", "down."]
        self.assert_start(sentence, ["Meaning", "each", "camel", "walked."], False)
        self.assert_start(sentence, ["of", "greed", "just", "like", "them."], False)
        self.assert_start(sentence, ["Until", "I", "paid", "attention."], False)
        self.assert_start(sentence, ["Of", "course,", "some", "humor."], True)

    def test_unit_without_letters_is_never_an_edge(self):
        # Prophet #8: a bare "." unit between two sentences (1-second pauses).
        words = [
            (0.0, 0.5, "Jabir "),
            (0.5, 1.0, "was "),
            (1.0, 1.5, "strict."),
            (2.5, 2.6, "."),
            (3.6, 4.0, "He "),
            (4.0, 4.5, "tapped "),
            (4.5, 5.0, "me."),
        ]
        units = build_thought_units(payload(words))
        self.assertEqual([unit.text for unit in units], ["Jabir was strict.", ".", "He tapped me."])
        self.assertFalse(units[1].starts_cleanly)
        self.assertFalse(units[1].ends_cleanly)


class TooLongPickTests(unittest.TestCase):
    def test_too_long_pick_keeps_its_best_reel_length_parts(self):
        # A 150 s pick of 10 s units (each 9.5 s of speech); every edge is clean.
        entries = ten_second_units(15)
        self.assertIsNone(validate_candidate(entries, 0, 14, 60))
        self.assertEqual(clean_ranges_within(entries, 0, 14, 60), [(0, 5), (6, 11)])
        self.assertEqual(clean_ranges_within(entries, 0, 14, 60, limit=1), [(0, 5)])

    def test_only_clean_edges_inside_the_pick_are_used(self):
        entries = ten_second_units(15)
        for index in (0, 1):
            entries[index]["starts_cleanly"] = False
        for index in (6, 7):
            entries[index]["ends_cleanly"] = False
        ranges = clean_ranges_within(entries, 0, 14, 60)
        self.assertEqual(ranges[0], (2, 5))
        for first, last in ranges:
            self.assertTrue(entries[first]["starts_cleanly"])
            self.assertTrue(entries[last]["ends_cleanly"])
            self.assertTrue(0 <= first <= last <= 14)

    def test_no_clean_part_returns_nothing(self):
        entries = ten_second_units(15)
        for entry in entries:
            entry["ends_cleanly"] = False
        self.assertEqual(clean_ranges_within(entries, 0, 14, 60), [])


class SemanticBoundaryTests(unittest.TestCase):
    def test_sentence_spanning_caption_sized_groups_stays_one_thought_unit(self):
        units = build_thought_units(
            payload(
                [
                    (0, 0.2, "This "),
                    (0.2, 0.4, "sentence "),
                    (0.4, 0.6, "continues "),
                    (0.6, 0.8, "past "),
                    (0.8, 1.0, "eight "),
                    (1.0, 1.2, "words "),
                    (1.2, 1.4, "before "),
                    (1.4, 1.6, "it "),
                    (1.6, 1.8, "ends."),
                ]
            )
        )
        self.assertEqual(len(units), 1)
        self.assertTrue(units[0].ends_cleanly)

    def test_continuation_opening_expands_to_prior_clean_boundary(self):
        entries = [
            {"start": 0, "end": 30, "starts_cleanly": True, "ends_cleanly": True},
            {"start": 30, "end": 55, "starts_cleanly": False, "ends_cleanly": True},
        ]
        self.assertEqual(validate_candidate(entries, 1, 1, 60), (0, 1))

    def test_incomplete_ending_expands_forward(self):
        entries = [
            {"start": 0, "end": 30, "starts_cleanly": True, "ends_cleanly": False},
            {"start": 30, "end": 48, "starts_cleanly": True, "ends_cleanly": True},
        ]
        self.assertEqual(validate_candidate(entries, 0, 0, 60), (0, 1))

    def test_candidate_is_rejected_when_completion_exceeds_limit(self):
        entries = [
            {"start": 0, "end": 50, "starts_cleanly": True, "ends_cleanly": False},
            {"start": 50, "end": 95, "starts_cleanly": True, "ends_cleanly": True},
        ]
        self.assertIsNone(validate_candidate(entries, 0, 0, 90))

    def test_single_unit_pick_is_extended_forward_to_thirty_seconds(self):
        # Small Qwen models often return one unit (a few seconds) as a highlight.
        entries = ten_second_units(10)
        first, last = extend_to_minimum(entries, 3, 3)
        self.assertEqual((first, last), (3, 6))
        self.assertEqual(validate_candidate(entries, first, last, 90), (3, 6))

    def test_short_pick_at_the_end_is_extended_backward(self):
        entries = ten_second_units(5)
        self.assertEqual(extend_to_minimum(entries, 4, 4), (1, 4))

    def test_long_enough_and_out_of_range_picks_are_unchanged(self):
        entries = ten_second_units(10)
        self.assertEqual(extend_to_minimum(entries, 2, 6), (2, 6))
        self.assertEqual(extend_to_minimum(entries, 4, 99), (4, 99))

    def test_arabic_continuation_is_not_a_clean_opening(self):
        units = build_thought_units(
            payload(
                [
                    (0, 0.2, "و"),
                    (0.2, 0.5, "نواصل "),
                    (0.5, 1.0, "الفكرة."),
                ]
            )
        )
        self.assertFalse(units[0].starts_cleanly)

    def test_mixed_language_sentence_uses_the_spoken_end_not_caption_length(self):
        units = build_thought_units(
            payload(
                [
                    (0, 0.2, "This "),
                    (0.2, 0.4, "is "),
                    (0.4, 0.6, "a "),
                    (0.6, 0.9, "mixed "),
                    (0.9, 1.2, "language "),
                    (1.2, 1.5, "الفكرة."),
                ]
            )
        )
        self.assertEqual(len(units), 1)
        self.assertTrue(units[0].ends_cleanly)


if __name__ == "__main__":
    unittest.main()
