"""Clips that start on a strong line and finish on the point (2.13.0)."""

import unittest
from unittest.mock import patch

from mwn_app import clip_edges, clip_engine

BODY = [
    "Every child needs one person who shows up.",
    "That person can be a parent or a teacher.",
    "Children remember who was there for them.",
    "They forget most of the things we bought.",
    "Our community grows when we keep showing up.",
]


def talk(*texts, seconds=6.0):
    """Units of ``seconds`` with half a second of silence between them, and the silences."""
    units = [
        {
            "unit_id": number, "start": number * (seconds + 0.5), "end": number * (seconds + 0.5) + seconds,
            "text": text, "starts_cleanly": True, "ends_cleanly": text.endswith((".", "?")),
        }
        for number, text in enumerate(texts)
    ]  # fmt: skip
    return units, [(unit["end"], unit["end"] + 0.5) for unit in units]


class EndingTests(unittest.TestCase):
    def end(self, *texts, first=0, last=None, room=60.0, before=float("inf"), **more):
        units, pauses = talk(*texts, **more)
        last = len(units) - 1 if last is None else last
        return clip_edges.finish_on_point(units, first, last, pauses, room, before)

    def test_a_promise_the_clip_does_not_keep_is_left_out(self):
        for line in (
            "I'm gonna explain to you what I mean.",
            "Which takes me to the points that I want to share with you today.",
            "There are three types of wealth that exist in a Muslim society.",
            "And then what happened five years ago",
            "I hope that was a benefit to you.",
        ):
            self.assertEqual(self.end(*BODY, line), len(BODY) - 1, line)

    def test_a_good_ending_stays(self):
        for line in (
            "We built a civilization on awqaf.",
            "It is beautiful in the nature of what it means.",
            "Let me tell you, nobody grows alone when a community keeps showing up for its children.",
            "What do we do if we are stuck in a situation like this?",
        ):
            self.assertEqual(self.end(*BODY, line), len(BODY), line)

    def test_a_sentence_that_breaks_off_is_finished(self):
        texts = [*BODY, "He is telling this young man,", "this is what we went through."]
        self.assertEqual(self.end(*texts, last=5), 6)
        # Not into the next clip, and not past the length limit: then it is left out.
        self.assertEqual(self.end(*texts, last=5, before=33.0), 4)
        self.assertEqual(self.end(*texts, last=5, room=2.0), 4)

    def test_a_but_and_arabic_are_never_left_out(self):
        self.assertEqual(self.end(*BODY, "But I'm going to explain why that is wrong."), 5)
        self.assertEqual(self.end(*BODY, "I'm going to tell you إنما الأعمال بالنيات"), 5)

    def test_no_new_end_without_a_silence_or_below_the_shortest_length(self):
        units, _pauses = talk(*BODY, "I'm gonna explain to you what I mean.")
        self.assertEqual(clip_edges.finish_on_point(units, 0, 5, [], 60, 1e9), 5)
        self.assertEqual(self.end(*BODY[:4], "I'm gonna explain what I mean.", seconds=5.5), 4)


class StartTests(unittest.TestCase):
    def start(self, *texts, **more):
        units, pauses = talk(*texts, **more)
        return clip_edges.start_on_strong_line(units, 0, len(units) - 1, pauses)

    def test_a_warm_up_is_left_out(self):
        for line in (
            "I really don't think that there's much else for us to talk about.",
            "So I talked about four methods of doing it.",
            "We have a lot of that.",
        ):
            self.assertEqual(self.start(line, *BODY), 1, line)

    def test_a_heading_goes_only_when_the_next_line_names_it(self):
        self.assertEqual(self.start("Finally, marriage.", *BODY), 0)
        self.assertEqual(self.start("Finally, marriage.", "A community that does not marry is not one.", *BODY), 1)

    def test_what_the_clip_needs_stays(self):
        for line in (
            "Sometimes you don't realize how finite time is.",
            "I want to share a hadith of the Prophet with you.",
            "I'm going to talk about this only if you listen.",
        ):
            self.assertEqual(self.start(line, *BODY), 0, line)
        # The next line leans on the one before it.
        self.assertEqual(self.start("I talked about four methods.", "They are not easy to follow.", *BODY), 0)

    def test_a_long_warm_up_stays(self):
        self.assertEqual(self.start("I talked about four methods of doing it.", *BODY, seconds=13), 0)


class ClipTests(unittest.TestCase):
    def window(self, units, **fields):
        return {"start": units[0]["start"], "end": units[-1]["end"], "text": "x", **fields}

    def test_the_clip_gets_the_new_first_and_last_line(self):
        units, pauses = talk("We have a lot of that.", *BODY, "I'm gonna explain to you what I mean.")
        window = clip_engine.set_edges(self.window(units), units, pauses, 150)
        self.assertEqual((window["start"], window["end"]), (units[1]["start"], units[5]["end"]))
        self.assertEqual(window["text"], " ".join(BODY))
        self.assertEqual(window["boundary_validation"]["end_unit_id"], 5)
        self.assertAlmostEqual(window["duration"], window["end"] - window["start"])

    def test_a_stitched_clip_keeps_its_other_parts(self):
        units, pauses = talk(*BODY, *BODY, "I'm gonna explain to you what I mean.")
        parts = [{"start": units[0]["start"], "end": units[2]["end"]}, {"start": units[6]["start"], "end": units[10]["end"]}]
        window = clip_engine.set_edges(self.window(units, segments=parts), units, pauses, 150)
        self.assertEqual(window["segments"][0], {"start": units[0]["start"], "end": units[2]["end"]})
        self.assertEqual(window["segments"][1], {"start": units[6]["start"], "end": units[9]["end"]})

    def test_a_clip_is_never_lost_or_renamed(self):
        units, pauses = talk("We have a lot of that.", *BODY)
        # The captions name the "he" of the first line.
        named = clip_engine.set_edges(self.window(units, context_label="Bilal"), units, pauses, 150)
        self.assertEqual(named["start"], units[0]["start"])
        with patch.object(clip_edges, "finish_on_point", side_effect=ValueError("x")), patch("builtins.print"):
            kept = clip_engine.set_edges(self.window(units), units, pauses, 150)
        self.assertEqual((kept["start"], kept["end"]), (units[0]["start"], units[-1]["end"]))


if __name__ == "__main__":
    unittest.main()
