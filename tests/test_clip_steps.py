"""Repeated lines, first and last line scores, coloured words (2.15.0)."""

import unittest

from mwn_app import caption_styles, clip_engine, pacing
from mwn_app import story_clips as sc


def speech(*lines, pause=0.6, word=0.4):
    """Words and silences of ``lines``, each followed by a pause."""
    words, pauses, moment = [], [], 0.0
    for line in lines:
        for text in line.split():
            words.append({"start": moment, "end": moment + word, "text": text})
            moment += word
        pauses.append((moment, moment + pause))
        moment += pause
    return words, pauses, [{"start": 0.0, "end": moment}]


BEFORE = "People ask me about this all the time and I tell them"
AFTER = "what we have in our hands today and in our own homes"


class RepeatTests(unittest.TestCase):
    def cuts(self, *lines, **more):
        words, pauses, parts = speech(*lines, **more)
        return [cut["text"] for cut in pacing.repeated_lines(parts, words, [], pauses)]

    def test_a_line_said_twice_is_left_out_once(self):
        line = "we can't take care of"
        self.assertEqual(self.cuts(BEFORE, line, f"{line} {AFTER}"), [line])

    def test_repetition_on_purpose_stays(self):
        for lines in (
            ("you will lose your hope", "you will lose your home", AFTER),  # a changed word
            ("we defend our own", "we defend our own", f"we defend our own {AFTER}"),  # three times
            ("He died.", f"He died. {AFTER}"),
            ("where are you going now?", f"where are you going now? {AFTER}"),
            ("the Prophet told them so", f"the Prophet told them so {AFTER}"),
            ("forgive us ya Allah please", f"forgive us ya Allah please {AFTER}"),
            ("إنما الأعمال بالنيات يا إخوة", f"إنما الأعمال بالنيات يا إخوة {AFTER}"),
        ):
            self.assertEqual(self.cuts(BEFORE, *lines), [], lines)

    def test_a_word_in_front_is_never_taken_along(self):
        # Whisper starts "but" in the silence before it: the pause is not after it.
        line = "we can't take care of"
        words, pauses, parts = speech(BEFORE, f"but {line}", f"{line} {AFTER}")
        first = len(BEFORE.split())
        words[first]["start"] = pauses[0][0]
        self.assertEqual(pacing.repeated_lines(parts, words, [], pauses), [])

    def test_captions_follow_the_sound(self):
        line = "we can't take care of"
        words, pauses, parts = speech(BEFORE, line, f"{line} {AFTER}")
        first = len(BEFORE.split())
        words[first]["start"] = pauses[0][0] + 0.05  # both stretched into the silence
        words[first + 5]["start"] = pauses[1][0] + 0.05
        cuts = pacing.repeated_lines(parts, words, [], pauses)
        pacing.move_words_to_sound([{"words": words}], cuts)
        shown = [w["text"] for w in words if w["end"] <= cuts[0]["start"] or w["start"] >= cuts[0]["end"]]
        self.assertEqual(" ".join(shown), f"{BEFORE} {line} {AFTER}")

    def test_only_at_a_pause(self):
        line = "we can't take care of"
        self.assertEqual(self.cuts(f"{BEFORE} {line} {line} {AFTER}"), [])
        self.assertEqual(self.cuts(BEFORE, line, f"{line} {AFTER}", pause=0.1), [])

    def test_the_clip_gets_two_parts_and_no_word_is_lost(self):
        line = "we can't take care of"
        words, pauses, parts = speech(BEFORE, BEFORE + " more", BEFORE + " still", BEFORE + " too",
                                      line, f"{line} {AFTER}", BEFORE + " again")  # fmt: skip
        text = " ".join(word["text"] for word in words)
        window = {"start": 0.0, "end": parts[0]["end"], "duration": parts[0]["end"], "text": text}
        clip_engine.cut_repeats(window, [], words, pauses)
        self.assertEqual(len(window["segments"]), 2)
        heard = [
            word["text"]
            for word in words
            if any(p["start"] <= word["start"] and word["end"] <= p["end"] for p in window["segments"])
        ]
        self.assertEqual(" ".join(heard), window["text"])
        self.assertEqual(len(heard), len(words) - 5)
        short = {"start": 0.0, "end": 26.0, "duration": 26.0, "text": text}
        self.assertNotIn("segments", clip_engine.cut_repeats(short, [], words, pauses))


class LineScoreTests(unittest.TestCase):
    def test_weak_lines_lower_the_shown_score_only(self):
        lines = sc.judged_lines(
            {"first_line": {"points": 4, "reason": "warm-up"}, "last_line": {"points": 12, "reason": ""}}
        )
        self.assertEqual([line["points"] for line in lines.values()], [4, 10])
        self.assertEqual(sc.shown_score(95, lines, 60), 86)
        self.assertEqual(sc.shown_score(64, {"first_line": {"points": 0}}, 60), 60)  # still kept
        self.assertEqual(sc.shown_score(95, sc.judged_lines({}), 60), 95)  # not judged
        self.assertEqual(sc.judged_lines(None), {})

    def test_the_request_asks_for_both_lines(self):
        clip = sc.STORY_CLIPS_SCHEMA["properties"]["clips"]["items"]
        self.assertLessEqual(set(sc.LINES), set(clip["required"]))
        self.assertEqual(set(clip["required"]), set(clip["properties"]))
        self.assertIn("never a reason to leave a clip out", sc.STORY_CLIPS_SYSTEM)


class KeyWordTests(unittest.TestCase):
    def coloured(self, text, **changes):
        style = next(
            s
            for s in (caption_styles.generate_style(f"{caption_styles.PRO_SEED_PREFIX}k{n}") for n in range(400))
            if s.keyword_color and s.max_keywords == 1
        )
        for name, value in changes.items():
            setattr(style, name, value)
        words = text.split()
        made = caption_styles._colored_words(words, style, None).split(" ")
        return [word for word, piece in zip(words, made) if "{" in piece]

    def test_the_word_that_carries_the_line(self):
        for text, word in (
            ("speak regarding the rights of", ["rights"]),
            ("something your parents need", ["parents"]),
            ("because of something like that", []),
            ("we need 50 volunteers", ["50"]),
            ("centralize whatever exists", ["centralize"]),
        ):
            self.assertEqual(self.coloured(text), word, text)

    def test_a_clip_that_keeps_its_look_keeps_its_words(self):
        self.assertEqual(self.coloured("because of something like that", key_words=1), ["something"])


if __name__ == "__main__":
    unittest.main()
