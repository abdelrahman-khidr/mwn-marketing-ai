"""Stitched clips (2.9.0): the kept parts of one story, joined in spoken order.

No test calls OpenAI, Ollama or FFmpeg: the story answer is mocked at
``clip_engine._analysis_chat_json`` and rendering is checked through the
filter text it builds.
"""

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from mwn_app import clip_engine
from mwn_app import story_clips as sc
from mwn_app.utilities import clip_transcript_text


def talk(count=20):
    """``count`` clean 4 s units, 0.2 s apart: unit i runs i*4.2 to i*4.2+4."""
    return [
        {
            "unit_id": index,
            "start": round(index * 4.2, 3),
            "end": round(index * 4.2 + 4.0, 3),
            "text": f"Sentence {index} reminds us to be patient with each other.",
            "starts_cleanly": True,
            "ends_cleanly": True,
        }
        for index in range(count)
    ]


def whole_story(first=0, last=19):
    return {
        "title": "Patience story",
        "people": [],
        "stands_alone": True,
        "setup_start_id": first,
        "setup_end_id": first + 1,
        "events_start_id": first + 2,
        "events_end_id": last - 2,
        "payoff_start_id": last - 1,
        "payoff_end_id": last,
    }


def stitched(parts, story_no=1, **fields):
    scores = {
        name: {"points": points, "reason": "fine"}
        for name, points in zip(sc.CRITERIA, (30, 20, 15, 10, 5))
    }
    return {
        "story": story_no,
        "start_unit_id": parts[0][0],
        "end_unit_id": parts[-1][1],
        "segments": [{"start_unit_id": a, "end_unit_id": b} for a, b in parts],
        "cut_out": "a side story about the speaker's teacher",
        "lesson": "be patient",
        "caption": "",
        "hashtags": [],
        "missing_at_start": "",
        "missing_at_end": "",
        "completeness": "complete",
        "opening_refers_to": "",
        "gate_problems": [],
        "scores": scores,
        **fields,
    }


THREE_PARTS = [(0, 3), (8, 12), (16, 19)]


def choose(entries, clips, max_seconds=60, story=None):
    stories, problems = sc.validate_story_map({"stories": [story or whole_story()]}, entries)
    assert not problems, problems
    return sc.clips_from_answer({"clips": clips}, stories, entries, max_seconds)


class StitchedChoiceTests(unittest.TestCase):
    def test_kept_parts_are_joined_in_order(self):
        chosen, rejected = choose(talk(), [stitched(THREE_PARTS)])
        self.assertEqual(rejected, [])
        self.assertEqual(chosen[0]["segments"], [list(p) for p in THREE_PARTS])
        self.assertEqual((chosen[0]["first"], chosen[0]["last"]), (0, 19))
        self.assertIn("side story", chosen[0]["cut_out"])
        # 16.6 + 20.8 + 16.6 s of speech, under the 60 s limit although the
        # parts span 83.8 s of the talk.
        self.assertAlmostEqual(sc.parts_seconds(talk(), THREE_PARTS), 54.0)

    def test_a_clip_without_parts_is_one_continuous_range(self):
        item = stitched([(0, 9)])
        del item["segments"]
        chosen, _ = choose(talk(), [item])
        self.assertEqual(chosen[0]["segments"], [[0, 9]])
        self.assertEqual(chosen[0]["cut_out"], "")

    def test_touching_parts_become_one(self):
        chosen, _ = choose(talk(), [stitched([(0, 3), (4, 9)])])
        self.assertEqual(chosen[0]["segments"], [[0, 9]])
        self.assertEqual(chosen[0]["cut_out"], "")

    def test_a_tiny_cut_is_not_worth_a_join(self):
        entries = talk()
        # Unit 4 lasts 1 s: cutting only it leaves out under MIN_CUT_SECONDS.
        entries[4]["end"] = entries[4]["start"] + 1.0
        for later in entries[5:]:
            later["start"] = round(later["start"] - 3.0, 3)
            later["end"] = round(later["end"] - 3.0, 3)
        chosen, _ = choose(entries, [stitched([(0, 3), (5, 9)])])
        self.assertEqual(chosen[0]["segments"], [[0, 9]])

    def test_parts_out_of_order_are_rejected(self):
        item = stitched([(8, 12), (0, 3)], start_unit_id=0, end_unit_id=12)
        chosen, rejected = choose(talk(), [item])
        self.assertEqual(chosen, [])
        self.assertIn("overlapping unit IDs", rejected[0]["reason"])

    def test_a_part_outside_the_story_is_rejected(self):
        story = whole_story(0, 12)
        chosen, rejected = choose(talk(), [stitched(THREE_PARTS)], story=story)
        self.assertEqual(chosen, [])
        self.assertEqual(rejected[0]["reason"], "outside its story")
        # The model's overall range fits, but a part does not.
        item = stitched(THREE_PARTS, end_unit_id=12)
        chosen, rejected = choose(talk(), [item], story=story)
        self.assertEqual(rejected[0]["reason"], "a part lies outside its story")

    def test_parts_over_the_limit_are_rejected_not_cut(self):
        chosen, rejected = choose(talk(), [stitched(THREE_PARTS)], max_seconds=45)
        self.assertEqual(chosen, [])
        self.assertIn("add up to 54 s", rejected[0]["reason"])

    def test_a_fragment_part_is_rejected(self):
        entries = talk()
        entries[10]["end"] = entries[10]["start"] + 2.0
        chosen, rejected = choose(entries, [stitched([(0, 3), (10, 10), (14, 19)])])
        self.assertEqual(chosen, [])
        self.assertIn("part 2 is shorter than 3 s", rejected[0]["reason"])

    def test_part_edges_move_outward_to_clean_edges(self):
        entries = talk()
        entries[12]["ends_cleanly"] = False
        chosen, _ = choose(entries, [stitched(THREE_PARTS)])
        self.assertEqual(chosen[0]["segments"][1], [8, 13])

    def test_a_join_edge_moves_inward_when_outward_finds_nothing(self):
        # Humanity #2, third run: part 3 followed units that never end a
        # thought; at a join, its start may move in to the next clean unit.
        entries = talk()
        for unit in entries[13:17]:
            unit["starts_cleanly"] = False
        story = {"start_unit_id": 13, "end_unit_id": 19}
        self.assertEqual(sc.part_edges(entries, story, 14, 19), (17, 19))
        self.assertIsNone(sc.part_edges(entries, story, 14, 19, inward_start=False))
        # Outward still wins when it stays inside the story.
        whole = {"start_unit_id": 0, "end_unit_id": 19}
        entries[8]["starts_cleanly"] = False
        self.assertEqual(sc.part_edges(entries, whole, 8, 12), (7, 12))

    def test_the_clip_opening_never_moves_inward(self):
        # The rendered Humanity #2 clip lost who was speaking to the Prophet ﷺ
        # when its first start moved in past the set-up.
        entries = talk()
        entries[7]["starts_cleanly"] = False
        entries[8]["starts_cleanly"] = False
        chosen, rejected = choose(
            entries, [stitched([(8, 12), (16, 19)])], story=whole_story(7, 19)
        )
        # Kept where it was asked to start, and flagged (2.11.1).
        self.assertEqual(rejected, [])
        self.assertEqual(chosen[0]["segments"][0][0], 8)
        self.assertIn("no clean break was found for its start", chosen[0]["edge_note"])

    def test_a_clip_is_never_lost_for_its_edges(self):
        entries = talk()
        for unit in entries:
            unit["starts_cleanly"] = unit["ends_cleanly"] = False
        chosen, rejected = choose(entries, [stitched(THREE_PARTS)])
        self.assertEqual(rejected, [])
        self.assertEqual([tuple(part) for part in chosen[0]["segments"]], THREE_PARTS)
        self.assertIn("start and end", chosen[0]["edge_note"])

    def test_a_rough_end_goes_on_to_the_but(self):
        entries = talk()
        for unit in entries:
            unit["ends_cleanly"] = False
        entries[13]["text"] = "But only if you are sincere about it."
        story = {"start_unit_id": 0, "end_unit_id": 19}
        parts, _note = sc.kept_edges(entries, story, [(0, 12)], 120)
        self.assertEqual(parts, [(0, 13)])

    def test_prompt_aims_under_the_limit(self):
        self.assertIn(f"aim {sc.STITCH_MARGIN_SECONDS} s under it", sc.STORY_CLIPS_SYSTEM)

    def test_prompt_keeps_set_up_and_what_a_payoff_refers_to(self):
        self.assertIn("The first part must say who is there", sc.STORY_CLIPS_SYSTEM)
        self.assertIn("Never cut an event that a later part points back to", sc.STORY_CLIPS_SYSTEM)

    def test_a_part_with_no_clean_edge_anywhere_is_rejected(self):
        entries = talk()
        for unit in entries[14:20]:
            unit["starts_cleanly"] = False
        self.assertIsNone(sc.part_edges(entries, {"start_unit_id": 14, "end_unit_id": 19}, 16, 19))
        parts, problem = sc.stitched_parts(
            entries, {"start_unit_id": 14, "end_unit_id": 19}, [(14, 15), (17, 19)], 60
        )
        self.assertEqual(parts, [])
        self.assertEqual(problem, "part 1 has no clean start or end inside its story")

    def test_prompt_and_schema_ask_for_parts(self):
        self.assertIn("EDIT like a human video editor", sc.STORY_CLIPS_SYSTEM)
        self.assertIn("in spoken order", sc.STORY_CLIPS_SYSTEM)
        clip_schema = sc.STORY_CLIPS_SCHEMA["properties"]["clips"]["items"]
        self.assertIn("segments", clip_schema["required"])
        self.assertEqual(clip_schema["properties"]["segments"]["maxItems"], sc.MAX_CLIP_SEGMENTS)


class StitchedGateTests(unittest.TestCase):
    def test_cutting_a_but_fails_g3(self):
        entries = talk()
        entries[4]["text"] = "But only if you are sincere about it."
        self.assertEqual(
            sc.cut_gate(entries, THREE_PARTS), "the cut after part 1 leaves out a 'but'"
        )
        entries[4]["text"] = "Unless you have a good reason."
        self.assertIn("'unless'", sc.cut_gate(entries, THREE_PARTS))

    def test_ordinary_cut_passes(self):
        self.assertEqual(sc.cut_gate(talk(), THREE_PARTS), "")

    def test_every_join_is_checked_for_quotes(self):
        entries = talk()
        # Part 2 would start on the English meaning of the Arabic before it.
        entries[7]["text"] = "فَقَالَ فَهَمُّوا بِالْرُّجُوعِ فَإِذَا بِأَبِ الْهَيْثَمِ مُقْبِلِ"
        entries[8]["start"] = entries[7]["end"] + 0.1
        reason = sc.joins_quote_gate(entries, THREE_PARTS)
        self.assertTrue(reason.startswith("part 2 starts on the translation"), reason)


class StitchedRouteTests(unittest.TestCase):
    def run_route(self, entries, answer, cache_dir):
        calls = []

        def model(messages, schema, *args, **kwargs):
            calls.append(kwargs.get("label"))
            return answer, "gpt-test"

        cache = Path(cache_dir) / "t.highlights.json"
        with (
            patch.dict(os.environ, {"OPENAI_API_KEY": "sk-test"}),
            patch.object(clip_engine.jobs, "model", return_value="gpt-test"),
            patch.object(clip_engine, "_analysis_chat_json", side_effect=model),
        ):
            clips = clip_engine._two_pass_highlight_scores(entries, 60, cache)
        return clips, json.loads(cache.read_text(encoding="utf-8")), calls

    def test_stitched_clip_is_selected_and_flagged_for_review(self):
        entries = talk()
        answer = {"stories": [whole_story()], "clips": [stitched(THREE_PARTS)]}
        with tempfile.TemporaryDirectory() as folder:
            clips, saved, calls = self.run_route(entries, answer, folder)
            # The same talk again reuses the cached stitched clip.
            again, _, calls_again = self.run_route(entries, answer, folder)
        self.assertEqual(len(clips), 1)
        clip = clips[0]
        self.assertEqual(
            clip["segments"],
            [
                {"start": 0.0, "end": 16.6},
                {"start": 33.6, "end": 54.4},
                {"start": 67.2, "end": 83.8},
            ],
        )
        self.assertAlmostEqual(clip["duration"], 54.0)
        self.assertNotIn("Sentence 5 ", clip["text"])
        self.assertTrue(clip["needs_review"])
        self.assertTrue(clip["review_reasons"][-1].startswith("stitched from 3 parts"))
        self.assertIn("side story", clip["review_reasons"][-1])
        self.assertEqual(saved["considered"][0]["cut_out"], clip["cut_out"])
        self.assertEqual(calls, ["story clips"])
        self.assertEqual(calls_again, [])
        self.assertEqual(again[0]["segments"], clip["segments"])

    def test_a_cut_that_drops_a_but_is_rejected(self):
        entries = talk()
        entries[4]["text"] = "But only if you are sincere about it."
        answer = {"stories": [whole_story()], "clips": [stitched(THREE_PARTS)]}
        with tempfile.TemporaryDirectory() as folder:
            clips, saved, _ = self.run_route(entries, answer, folder)
        self.assertEqual(clips, [])
        self.assertEqual(saved["considered"][0]["rejected_at"], "gates")
        self.assertTrue(saved["considered"][0]["gates_failed"][0].startswith("G3"))
        self.assertEqual(saved["gate_rejections"]["G3"], 1)


PARTS = [{"start": 10.0, "end": 20.0}, {"start": 50.0, "end": 65.0}]


class TimelineTests(unittest.TestCase):
    def test_a_continuous_clip_is_one_part(self):
        self.assertEqual(
            clip_engine.clip_timeline({"start": 3, "end": 9}), [{"start": 3.0, "end": 9.0}]
        )
        self.assertEqual(clip_engine.clip_output_duration({"start": 3, "end": 9}), 6.0)

    def test_stitched_duration_is_the_parts_added_up(self):
        clip = {"start": 10.0, "end": 65.0, "segments": PARTS}
        self.assertEqual(clip_engine.clip_output_duration(clip), 25.0)

    def test_captions_follow_the_joined_timeline(self):
        cues = [
            {"start": 12.0, "end": 14.0, "text": "first"},
            {"start": 18.0, "end": 22.0, "text": "runs into the cut"},
            {"start": 30.0, "end": 32.0, "text": "cut out"},
            {"start": 51.0, "end": 53.0, "text": "second part"},
        ]
        moved = clip_engine.cues_on_timeline(cues, PARTS)
        self.assertEqual(
            [(c["text"], c["start"], c["end"]) for c in moved],
            [("first", 2.0, 4.0), ("runs into the cut", 8.0, 10.0), ("second part", 11.0, 13.0)],
        )

    def test_trimming_the_joined_clip_keeps_source_times(self):
        # Trim 5-15 s of the 25 s clip: 15-20 s of part 1, 50-55 s of part 2.
        self.assertEqual(
            clip_engine.trim_timeline(PARTS, 5.0, 15.0),
            [{"start": 15.0, "end": 20.0}, {"start": 50.0, "end": 55.0}],
        )
        self.assertEqual(
            clip_engine.trim_timeline(PARTS, 12.0, 20.0), [{"start": 52.0, "end": 60.0}]
        )

    def test_filters_cut_each_part_and_join_them(self):
        lines, video, audio = clip_engine.stitch_filters(PARTS, 0.5, True, origin=10.0)
        text = ";".join(lines)
        self.assertIn("[0:v]trim=start=0.000:end=10.000,setpts=PTS-STARTPTS", text)
        self.assertIn("[0:a]atrim=start=40.000:end=55.000", text)
        self.assertIn("afade=t=out:st=14.960:d=0.040", text)
        self.assertIn("[v0][a0][v1][a1]concat=n=2:v=1:a=1[joined_v][joined_a]", text)
        # The second part is framed closer, hiding the jump cut.
        self.assertIn("ih*9/16/1.0800", lines[2])
        self.assertNotIn("/1.0800", lines[0])
        self.assertEqual((video, audio), ("joined_v", "joined_a"))

    def test_filters_without_audio(self):
        lines, _, audio = clip_engine.stitch_filters(PARTS, 0.5, False, origin=10.0)
        self.assertIsNone(audio)
        self.assertTrue(lines[-1].endswith("concat=n=2:v=1:a=0[joined_v]"))

    def test_each_join_runs_on_briefly_and_the_end_gets_the_full_buffer(self):
        entries = talk()
        window = {
            "start": 0.0,
            "end": 54.4,
            "segments": [{"start": 0.0, "end": 16.6}, {"start": 33.6, "end": 54.4}],
        }
        clip_engine.add_end_buffer(window, entries, [])
        first, last = window["segments"]
        # Unit 4 starts at 16.8 s: stop 0.05 s before it.
        self.assertEqual(first["end"], 16.75)
        self.assertEqual(first["speech_end"], 16.6)
        # Unit 13 starts at 54.6 s, so the end buffer stops before it too.
        self.assertEqual(last["end"], window["end"])
        self.assertLessEqual(window["end"], 54.55)
        self.assertAlmostEqual(window["duration"], 16.75 + window["end"] - 33.6)

    def test_transcript_marks_the_cuts(self):
        segments = [
            {"start": 11, "end": 13, "text": "kept one"},
            {"start": 30, "end": 33, "text": "left out"},
            {"start": 52, "end": 55, "text": "kept two"},
        ]
        text = clip_transcript_text(segments, 10, 65, "Title", parts=PARTS)
        self.assertIn("2 parts joined", text)
        self.assertIn("kept one", text)
        self.assertIn("kept two", text)
        self.assertNotIn("left out\n", text.split("cut:")[0])
        self.assertIn("[cut:", text)
        self.assertNotIn("] left out", text)


if __name__ == "__main__":
    unittest.main()
