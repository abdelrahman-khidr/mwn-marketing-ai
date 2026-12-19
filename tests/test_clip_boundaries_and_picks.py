"""Boundary and pick rules learned from reviewing real reels (2026-11-14).

Each case is a cut point or pick from "Post Isha Khaterah Stories of the
Prophet #1", where all five reels started or ended badly or were intros.
"""

import unittest

from mwn_app.clip_engine import adjusted_highlight_score, select_separated
from mwn_app.semantic_boundaries import build_thought_units


def units_for(*phrases):
    """Build thought units from (text, pause_after_seconds) phrases."""
    words, clock = [], 0.0
    for text, pause in phrases:
        tokens = text.split()
        for index, token in enumerate(tokens):
            words.append({"start": clock, "end": clock + 0.3, "text": " " + token})
            clock += 0.3
        clock += pause
    return build_thought_units(
        {
            "language": "en",
            "segments": [
                {"start": 0.0, "end": clock, "text": "", "words": words},
            ],
        }
    )


def unit_starting(units, text):
    return next(unit for unit in units if unit.text.startswith(text))


class BoundaryTests(unittest.TestCase):
    def test_ending_before_and_is_not_clean(self):
        # Reel 05 ended on "…guidance," and the speaker went on "and he was…".
        units = units_for(
            ("When Allah wanted to grant Zayd guidance,", 0.36),
            ("and he was one of the scholars of the tribes as well.", 1.0),
        )
        self.assertFalse(units[0].ends_cleanly)
        self.assertFalse(units[1].starts_cleanly)

    def test_ending_on_a_comma_is_not_clean_even_after_a_long_pause(self):
        units = units_for(("and he said,", 3.8), ("our scholars always use this hadith.", 1.0))
        self.assertFalse(units[0].ends_cleanly)

    def test_pause_after_a_dangling_word_is_not_a_sentence_end(self):
        # Reel 01 started at "he would be righteous…" after "he would be very" + 0.75 s.
        units = units_for(
            ("we agreed on this day he would be very", 0.75),
            ("he would be righteous to get upset with him.", 1.0),
        )
        self.assertFalse(units[0].ends_cleanly)
        self.assertFalse(unit_starting(units, "he would be righteous").starts_cleanly)

    def test_short_pause_without_punctuation_is_a_breath_not_an_ending(self):
        # Reel 03 ended on "I'm going to push his button" + 0.62 s.
        units = units_for(
            ("I'm going to push his button", 0.62),
            ("I'm going to come up and be rude to him.", 1.0),
        )
        self.assertFalse(units[0].ends_cleanly)

    def test_long_pause_with_complete_words_is_still_a_usable_ending(self):
        # Whisper often leaves out punctuation; a long pause must still count.
        units = units_for(
            ("and this man was carrying it around in a pouch", 0.8),
            ("I'm just saying this is how rich he was.", 1.0),
        )
        self.assertTrue(units[0].ends_cleanly)
        self.assertTrue(units[1].starts_cleanly)

    def test_arabic_mid_quote_after_a_pause_is_not_a_clean_start(self):
        # Reel 02 started on "تمرا" after "أتبيعني" + 1.2 s: mid-sentence.
        units = units_for(("قال يا محمد أتبيعني", 1.2), ("تمرا من حائط بني فلان", 1.0))
        self.assertFalse(unit_starting(units, "تمرا").starts_cleanly)

    def test_arabic_quote_opener_after_english_is_a_clean_start(self):
        units = units_for(
            ("listen to what he has to say", 0.9),
            ("فقال بأبي أنت وأمي", 1.0),
        )
        self.assertTrue(units[0].ends_cleanly)
        self.assertTrue(unit_starting(units, "فقال").starts_cleanly)

    def test_arabic_line_about_to_be_translated_is_not_an_ending(self):
        # A re-analysed reel ended on "اذهب يا عمر فقضه حقه" just before
        # "go give him what he wants".
        units = units_for(
            ("اذهب يا عمر فقضه حقه", 0.7),
            ("go give him what he wants and add twenty.", 1.0),
        )
        self.assertFalse(units[0].ends_cleanly)

    def test_attached_arabic_conjunction_is_a_continuation(self):
        units = units_for(("قال فخرج يوما من داره", 1.0), ("فمشوا فمشيت معهم", 1.0))
        self.assertFalse(unit_starting(units, "فمشوا").starts_cleanly)


class PickTests(unittest.TestCase):
    def test_reason_that_names_a_weakness_caps_the_score(self):
        for reason in (
            "Unclear hadith theme",
            "Good source intro",
            "Narrative but cuts off mid-story",
        ):
            self.assertLess(adjusted_highlight_score(78, reason, {}), 60, reason)
        self.assertEqual(adjusted_highlight_score(92, "Strong conversion narrative", {}), 92)

    def test_minor_weakness_does_not_cap_the_score(self):
        # qwen3.5:4b reasons from real talks (2026-11-14) that were wrongly capped.
        self.assertEqual(
            adjusted_highlight_score(82, "Minor weakness: lacks explicit hook", {}), 82
        )
        self.assertEqual(
            adjusted_highlight_score(62, "Self-contained but lacks narrative arc", {}), 62
        )
        # A missing context or payoff is still serious.
        for reason in ("Lacks context for the story", "Lacking a clear payoff", "Lacks ending"):
            self.assertLess(adjusted_highlight_score(78, reason, {}), 60, reason)

    def test_lack_of_payoff_is_capped_with_words_in_between(self):
        # qwen3.5:4b reason that scored 62 and passed before v5 (Prophet #1).
        self.assertLess(
            adjusted_highlight_score(62, "Good but lacks the specific narrative payoff.", {}), 60
        )
        # A clause that names a different lack is not capped.
        self.assertEqual(adjusted_highlight_score(80, "Lacks hook but payoff is clear", {}), 80)

    def test_english_share_of_a_clip(self):
        from mwn_app.clip_engine import MIN_CLIP_ENGLISH_SHARE, _english_share

        arabic_only = "فإن الرجل منكم ليعمل بعمل أهل الجنة حتى ما يكون بينها وبينه إلا ذراع"
        mixed = "قال فكلمهم بدوي راكب And there was a man, a Bedouin man on a horse, so he spoke to them."
        self.assertLess(_english_share(arabic_only), MIN_CLIP_ENGLISH_SHARE)
        self.assertGreater(_english_share(mixed), MIN_CLIP_ENGLISH_SHARE)
        self.assertEqual(_english_share("12 30"), 0.0)

    def test_long_untranscribed_gap_is_penalized(self):
        self.assertEqual(adjusted_highlight_score(80, "Clear lesson", {"longest": 7.2}), 65)
        self.assertEqual(adjusted_highlight_score(80, "Clear lesson", {"total": 8.4}), 65)
        self.assertEqual(adjusted_highlight_score(80, "Clear lesson", {"longest": 2.0}), 80)

    def test_reels_may_not_touch(self):
        # Reels 01 and 03 were 0.8 s apart and split one scene.
        ranked = [
            {"start": 675.5, "end": 718.5, "score": 92},
            {"start": 719.3, "end": 777.1, "score": 85},
            {"start": 800.0, "end": 860.0, "score": 80},
        ]
        chosen = select_separated(ranked)
        self.assertEqual([item["start"] for item in chosen], [675.5, 800.0])


if __name__ == "__main__":
    unittest.main()
