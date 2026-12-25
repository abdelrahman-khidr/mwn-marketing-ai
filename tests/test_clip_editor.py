"""Combined clip editor (2.9.9): SRT helpers, save plan, protocol and trimming."""

import unittest

from mwn_app import srt_edit
from mwn_app.clip_engine import trimmed_clip

SRT = (
    "1\n00:00:00,000 --> 00:00:02,500\nFirst caption\n\n"
    "2\n00:00:02,500 --> 00:00:05,000\nSecond caption\nsecond line\n\n"
    "3\n00:00:05,000 --> 00:00:07,250\nThird caption\n"
)


class ParseCuesTests(unittest.TestCase):
    def test_reads_times_text_and_positions(self):
        cues = srt_edit.parse_cues(SRT)
        self.assertEqual(len(cues), 3)
        self.assertEqual(cues[1]["start"], 2.5)
        self.assertEqual(cues[2]["end"], 7.25)
        self.assertEqual(cues[1]["text"], "Second caption second line")
        timing = SRT[cues[0]["time_start"] : cues[0]["time_end"]]
        self.assertEqual(timing, "00:00:00,000 --> 00:00:02,500")
        self.assertTrue(SRT[cues[2]["block_start"] :].startswith("3\n"))

    def test_skips_blocks_without_timing(self):
        cues = srt_edit.parse_cues("just a note\n\n" + SRT)
        self.assertEqual(len(cues), 3)

    def test_cue_at_time_and_position(self):
        cues = srt_edit.parse_cues(SRT)
        self.assertEqual(srt_edit.cue_at(cues, 0.0), 0)
        self.assertEqual(srt_edit.cue_at(cues, 2.5), 1)
        self.assertIsNone(srt_edit.cue_at(cues, 9.0))
        self.assertEqual(srt_edit.cue_at_position(cues, SRT.index("Third")), 2)
        # The blank line after cue 1 still belongs to cue 1.
        self.assertEqual(srt_edit.cue_at_position(cues, SRT.index("\n\n2") + 1), 0)


class TimingProblemsTests(unittest.TestCase):
    def test_timing_problems(self):
        bad = SRT.replace("00:00:05,000 --> 00:00:07,250", "00:00:07,000 --> 00:00:06,000")
        problems = srt_edit.timing_problems(srt_edit.parse_cues(bad), 7.25)
        self.assertEqual(problems, ["caption 3 ends before it starts"])
        self.assertEqual(srt_edit.timing_problems(srt_edit.parse_cues(SRT), 7.25), [])


class CaptionSearchTests(unittest.TestCase):
    def test_finds_text_in_caption_lines_ignoring_case(self):
        matches = srt_edit.find_in_captions(SRT, "CAPTION")
        self.assertEqual([m["cue"] for m in matches], [0, 1, 2])
        first = matches[0]
        self.assertEqual(SRT[first["start"] : first["end"]], "caption")

    def test_never_matches_numbers_or_times(self):
        self.assertEqual(srt_edit.find_in_captions(SRT, "00"), [])
        self.assertEqual(srt_edit.find_in_captions(SRT, "2"), [])
        self.assertEqual(srt_edit.find_in_captions(SRT, "-->"), [])

    def test_words_match_across_a_line_break(self):
        matches = srt_edit.find_in_captions(SRT, "caption second")
        self.assertEqual(len(matches), 1)
        self.assertEqual(SRT[matches[0]["start"] : matches[0]["end"]], "caption\nsecond")

    def test_empty_query_and_special_characters(self):
        self.assertEqual(srt_edit.find_in_captions(SRT, "   "), [])
        text = "1\n00:00:00,000 --> 00:00:01,000\nIs it (really) 50% ﷺ?\n"
        self.assertEqual(len(srt_edit.find_in_captions(text, "(really) 50%")), 1)
        self.assertEqual(len(srt_edit.find_in_captions(text, "ﷺ?")), 1)


class PlanClipEditTests(unittest.TestCase):
    def test_nothing_changed(self):
        plan = srt_edit.plan_clip_edit(SRT, SRT + "\n", 7.25, 0.0, 7.25)
        self.assertEqual(plan["action"], "none")

    def test_trim_only_keeps_the_rendered_look(self):
        plan = srt_edit.plan_clip_edit(SRT, SRT, 7.25, 1.0, 7.25)
        self.assertEqual(
            plan,
            {
                "action": "trim",
                "trimmed": True,
                "captions_changed": False,
                "new_style": False,
                "sound_changed": False,
                "zooms_changed": False,
            },
        )

    def test_new_style_checkbox(self):
        edited = SRT.replace("First", "1st")
        # A trim alone with a new style needs a re-render.
        self.assertEqual(srt_edit.plan_clip_edit(SRT, SRT, 7.25, 1.0, 7.25, True)["action"], "render")
        # Edited captions re-render either way; the style choice travels along.
        kept = srt_edit.plan_clip_edit(SRT, edited, 7.25, 0.0, 7.25, False)
        self.assertEqual((kept["action"], kept["new_style"]), ("render", False))
        # Nothing edited but the box ticked: Save re-renders in a new style (2.9.16).
        restyle = srt_edit.plan_clip_edit(SRT, SRT, 7.25, 0.0, 7.25, True)
        self.assertEqual(restyle["action"], "render")
        self.assertFalse(restyle["trimmed"] or restyle["captions_changed"])
        # Nothing edited and the box unticked: nothing to save.
        self.assertEqual(srt_edit.plan_clip_edit(SRT, SRT, 7.25, 0.0, 7.25, False)["action"], "none")

    def test_zooms_are_made_again_from_the_source(self):
        plan = srt_edit.plan_clip_edit
        self.assertEqual(plan(SRT, SRT, 7.25, 1.0, 7.25, has_zooms=True)["action"], "render")
        # Having them is no edit, and the sound alone still leaves the picture.
        self.assertEqual(plan(SRT, SRT, 7.25, 0.0, 7.25, has_zooms=True)["action"], "none")
        sound = plan(SRT, SRT, 7.25, 0.0, 7.25, sound_changed=True, has_zooms=True)
        self.assertEqual(sound["action"], "sound")

    def test_the_zoom_box(self):
        def action(**changes):
            return srt_edit.plan_clip_edit(SRT, SRT, 7.25, 0.0, 7.25, **changes)["action"]

        # Ticked for an older clip without zooms: they can be added right away.
        self.assertEqual(action(zooms_changed=True), "render")
        # A volume change alone does not add them, unless the user set the box.
        self.assertEqual(action(sound_changed=True, zooms_changed=True), "sound")
        self.assertEqual(
            action(sound_changed=True, zooms_changed=True, zooms_chosen=True), "render"
        )

    def test_edited_captions_render_with_any_trim(self):
        edited = SRT.replace("First", "1st")
        self.assertEqual(srt_edit.plan_clip_edit(SRT, edited, 7.25, 0.0, 7.25)["action"], "render")
        plan = srt_edit.plan_clip_edit(SRT, edited, 7.25, 0.0, 6.0)
        self.assertEqual(plan["action"], "render")
        self.assertTrue(plan["trimmed"])

    def test_tiny_trim_counts_as_none(self):
        plan = srt_edit.plan_clip_edit(SRT, SRT, 7.25, 0.02, 7.22)
        self.assertEqual(plan["action"], "none")


class ProtocolTests(unittest.TestCase):
    def test_round_trip_keeps_unicode(self):
        payload = {"type": "captions", "srt": "He [the Prophet ﷺ] said\n"}
        line = srt_edit.encode_message(payload)
        self.assertTrue(line.endswith("\n"))
        self.assertEqual(line.count("\n"), 1)
        self.assertEqual(srt_edit.decode_message(line), payload)

    def test_ignores_other_lines(self):
        self.assertIsNone(srt_edit.decode_message("qt.multimedia: some warning"))
        self.assertIsNone(srt_edit.decode_message(srt_edit.MESSAGE_PREFIX + "{broken"))
        self.assertIsNone(srt_edit.decode_message(srt_edit.MESSAGE_PREFIX + "[1, 2]"))


class TrimmedClipTests(unittest.TestCase):
    def test_plain_clip_moves_its_source_span(self):
        clip = {"start": 10.0, "end": 40.0, "caption_review": ["x"]}
        updated = trimmed_clip(clip, 2.0, 20.0)
        self.assertEqual((updated["start"], updated["end"]), (12.0, 30.0))
        self.assertEqual(updated["duration"], 18.0)
        self.assertEqual(updated["caption_review"], [])
        self.assertEqual(clip["start"], 10.0)  # the original is not changed

    def test_stitched_clip_keeps_the_parts_that_remain(self):
        clip = {
            "start": 10.0,
            "end": 60.0,
            "segments": [{"start": 10.0, "end": 20.0}, {"start": 50.0, "end": 60.0}],
        }
        both = trimmed_clip(clip, 5.0, 15.0)
        self.assertEqual(both["segments"], [{"start": 15.0, "end": 20.0}, {"start": 50.0, "end": 55.0}])
        self.assertEqual((both["start"], both["end"]), (15.0, 55.0))
        one = trimmed_clip(clip, 12.0, 18.0)
        self.assertNotIn("segments", one)
        self.assertEqual((one["start"], one["end"]), (52.0, 58.0))


if __name__ == "__main__":
    unittest.main()
