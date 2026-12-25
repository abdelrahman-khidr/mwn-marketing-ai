"""The pace of new clips (2.11.0): pauses, endings and the opening line."""

import unittest
from unittest.mock import patch

from mwn_app import clip_engine, pacing, settings


def words(text, start=0.0, step=0.5):
    return [
        {"start": round(start + n * step, 2), "end": round(start + n * step + step - 0.05, 2), "text": word}
        for n, word in enumerate(text.split())
    ]


def unit(start, end, text):
    return {"start": start, "end": end, "text": text, "starts_cleanly": True, "ends_cleanly": True}


class PauseTests(unittest.TestCase):
    PARTS = [{"start": 0.0, "end": 30.0}]
    SAID = words("one two three four five six") + words("seven eight nine ten", 6.0)

    def test_a_long_pause_keeps_a_third_of_a_second(self):
        cuts = pacing.long_pauses(self.PARTS, [(3.0, 6.0)], self.SAID, [])
        self.assertEqual(cuts, [(3.2, 5.85)])
        parts = pacing.without_pauses(self.PARTS, cuts)
        self.assertEqual(parts, [{"start": 0.0, "end": 3.2}, {"start": 5.85, "end": 30.0}])
        self.assertTrue(pacing.is_shortened_pause(*parts, cuts))

    def test_short_pauses_stay(self):
        self.assertEqual(pacing.long_pauses(self.PARTS, [(3.0, 3.5)], self.SAID, []), [])

    def test_pauses_beside_arabic_soft_speech_and_unknown_sound_stay(self):
        arabic = [dict(word) for word in self.SAID]
        arabic[5]["text"] = "الرحمن"
        self.assertEqual(pacing.long_pauses(self.PARTS, [(3.0, 6.0)], arabic, []), [])
        soft = sorted([*self.SAID, *words("ameen", 4.0)], key=lambda word: word["start"])
        self.assertEqual(pacing.long_pauses(self.PARTS, [(3.0, 6.0)], soft, []), [])
        # Two seconds of sound without words: perhaps a recitation Whisper missed.
        self.assertEqual(pacing.long_pauses(self.PARTS, [(3.0, 3.9), (5.9, 6.0)], self.SAID, []), [])

    def test_every_part_lasts_whole_pictures(self):
        parts = pacing.on_frames([{"start": 1.234, "end": 4.321}, {"start": 7.77, "end": 9.01}], 30.0)
        for part in parts:
            pictures = (part["end"] - part["start"]) * 30
            self.assertAlmostEqual(pictures, round(pictures), delta=0.05)


class EndingTests(unittest.TestCase):
    SAID = words("we have a very short term memory and we need to be reminded of it all the time my friends")

    def test_a_stray_word_after_a_pause_is_left_out(self):
        said = [*self.SAID, *words("We", 12.0)]
        self.assertEqual(pacing.clean_speech_end(0, 12.45, said, [(10.0, 12.0)]), self.SAID[-1]["end"])

    def test_a_finished_or_unbroken_ending_stays(self):
        done = [*self.SAID, *words("Remember.", 12.0)]
        self.assertEqual(pacing.clean_speech_end(0, 12.45, done, [(10.0, 12.0)]), 12.45)
        self.assertEqual(pacing.clean_speech_end(0, self.SAID[-1]["end"], self.SAID, []), self.SAID[-1]["end"])

    def test_the_silent_tail_is_at_most_a_second(self):
        self.assertEqual(pacing.shorter_tail(10.0, 13.0, [(10.2, 13.05)]), 11.2)
        self.assertEqual(pacing.shorter_tail(10.0, 10.5, [(10.2, 13.05)]), 10.5)
        self.assertEqual(pacing.shorter_tail(10.0, 13.0, []), 13.0)


class OpeningTests(unittest.TestCase):
    STRONG = "Once you put a barrier between one generation and the other, you ruin the identity."

    def lines(self, text, after="We have to build it together.", before="We talked about schools."):
        units = [
            unit(0, 6, "This is how the talk begins."), unit(6.5, 12, before),
            unit(12.5, 17, text), unit(17.5, 22, after),
        ]  # fmt: skip
        pauses = [(6, 6.5), (12, 12.5), (17, 17.5)]
        return pacing.opening_lines([{"start": 0, "end": 25}], units, [], pauses)

    def test_a_strong_line_that_stands_alone_is_chosen(self):
        lines = self.lines(self.STRONG)
        self.assertEqual(lines[0]["text"], self.STRONG)
        self.assertEqual(lines[0]["said"], [12.5, 17])
        self.assertTrue(12 <= lines[0]["start"] <= 12.5 and 17 <= lines[0]["end"] <= 17.5)

    def test_unclear_quoted_or_answered_lines_are_not(self):
        for text in (
            "And once you put a barrier up, you ruin the identity of everyone.",
            "Once you do that, you ruin the best identity of the whole family.",
            "The moment you allow for that to happen, the family loses its best identity.",
            "He told you to never lose hope in the mercy of the most merciful.",
            "The Prophet ﷺ never told you to lose hope in the mercy.",
            "You never lose hope قال رسول الله in the best mercy.",
            "We went to the store in the afternoon with the family.",
        ):
            self.assertEqual(self.lines(text), [], text)
        self.assertEqual(self.lines(self.STRONG, after="No, that is wrong."), [])
        self.assertEqual(self.lines(self.STRONG, before="Some people think like this."), [])

    def test_the_opening_is_recognized_from_the_times(self):
        line, body = {"start": 12, "end": 17}, {"start": 0, "end": 25}
        self.assertEqual(pacing.split_opening([line, body]), ([line], [body]))
        # Stitched stories and pauses are not openings.
        parts = [{"start": 0, "end": 5}, {"start": 6, "end": 9}, {"start": 2, "end": 2.5}]
        self.assertEqual(pacing.split_opening(parts), ([], parts))


class PacedClipTests(unittest.TestCase):
    """A clip with an opening line and shortened pauses, in the clip engine."""

    CUTS = [[3.2, 5.85]]
    PARTS = [{"start": 12.0, "end": 17.0}, {"start": 0.0, "end": 3.2}, {"start": 5.85, "end": 25.0}]
    CLIP = {"start": 0.0, "end": 25.0, "segments": PARTS, "pauses_cut": CUTS}

    def test_each_part_shows_its_own_captions_once(self):
        cues = [
            {"start": 12.0, "end": 17.0, "text": "opening", "opening": True},
            {"start": 2.0, "end": 6.5, "text": "over the pause"},
            {"start": 11.0, "end": 14.0, "text": "again"},
        ]
        moved = clip_engine.captions_on_timeline(cues, self.PARTS)
        self.assertEqual(
            [(c["text"], c["start"], c["end"]) for c in moved],
            [("opening", 0.0, 5.0), ("over the pause", 7.0, 8.85), ("again", 13.35, 16.35)],
        )
        self.assertTrue(all("opening" not in cue for cue in moved))

    def test_the_talk_itself_is_one_range(self):
        self.assertEqual(clip_engine.talk_parts(self.CLIP), [{"start": 0.0, "end": 25.0}])
        self.assertEqual(clip_engine._clip_spans(self.CLIP), [(0.0, 25.0)])

    def test_trimming_the_opening_away_leaves_the_clip(self):
        trimmed = clip_engine.trimmed_clip(self.CLIP, 5.0, 20.0)
        self.assertEqual(trimmed["segments"][0], {"start": 0.0, "end": 3.2})
        self.assertEqual(trimmed["start"], 0.0)
        shorter = clip_engine.trimmed_clip(self.CLIP, 0.0, 25.0)
        self.assertEqual((shorter["start"], len(shorter["segments"])), (0.0, 3))

    def test_the_opening_is_read_from_its_own_input(self):
        lines = " ".join(
            clip_engine.stitch_filters(self.PARTS, 0.5, True, 0.0, opening=1, cuts=self.CUTS)[0]
        )
        self.assertIn("[1:v]trim=start=0.000:end=5.000", lines)
        self.assertIn("[1:a]atrim=start=0.000:end=5.000", lines)
        self.assertIn("[0:v]trim=start=0.000:end=3.200", lines)

    def test_without_zooms_a_shortened_pause_does_not_flicker(self):
        parts = [{"start": float(n), "end": n + 0.9} for n in range(12)]
        cuts = [[n + 0.9, n + 1.0] for n in range(12)]
        closer = clip_engine._closer_parts(parts, cuts)
        self.assertLessEqual(sum(a != b for a, b in zip(closer, closer[1:])), 2)
        # Stories joined by hand or by ChatGPT change at every join, as before.
        self.assertEqual(clip_engine._closer_parts(parts, None), [n % 2 == 1 for n in range(12)])

    def paced(self, broken=None):
        window = {"start": 0.0, "end": 24.0, "duration": 24.0}
        said = [*words("one two three four five six"), *words("seven " * 34, 6.0)]
        entries = [unit(0, 24, "x")]
        quiet = [(3.0, 6.0), (24.0, 30.0)]
        if broken:
            with patch.object(clip_engine.pacing, broken, side_effect=ValueError("broken")):
                clip_engine.set_pace(window, entries, said, quiet)
        else:
            clip_engine.set_pace(window, entries, said, quiet)
        return clip_engine.apply_pace(window, 30.0)

    def test_the_pause_and_the_tail_are_shorter_without_any_switch(self):
        window = self.paced()
        self.assertEqual(len(window["segments"]), 2)
        self.assertAlmostEqual(window["end"], 25.0, delta=0.05)
        self.assertAlmostEqual(window["duration"], 22.35, delta=0.1)
        for name in ("shorter_pauses", "clean_endings", "strong_openings", "slow_zooms"):
            self.assertNotIn(name, settings.DEFAULTS)

    def test_a_problem_here_never_costs_the_clip(self):
        for step in ("clean_speech_end", "shorter_tail", "opening_lines", "long_pauses"):
            window = self.paced(broken=step)
            self.assertNotIn("segments", window, step)
            self.assertEqual(window["end"], 27.0, step)  # the full end buffer

    def test_a_clip_that_cannot_be_rendered_is_tried_as_it_was(self):
        window = {
            "start": 10.0, "end": 40.0, "duration": 30.0, "zooms": {"on": True, "shown": []},
            "opening_line": {"start": 30.0, "end": 33.0}, "pauses_cut": [[15.0, 17.0]],
            "caption_entries": [
                {"start": 30.0, "end": 33.0, "text": "a", "opening": True},
                {"start": 10.0, "end": 12.0, "text": "b"},
                {"start": 30.0, "end": 33.0, "text": "a"},
            ],
            "caption_review": [1, 3],
        }  # fmt: skip
        plain = clip_engine.without_pace(clip_engine.apply_pace(window, 30.0))
        self.assertEqual(clip_engine.clip_timeline(plain), [{"start": 10.0, "end": 40.0}])
        self.assertEqual([cue["text"] for cue in plain["caption_entries"]], ["b", "a"])
        self.assertEqual((plain["duration"], plain["caption_review"]), (30.0, [2]))
        self.assertIsNone(clip_engine.without_pace(plain))


if __name__ == "__main__":
    unittest.main()
