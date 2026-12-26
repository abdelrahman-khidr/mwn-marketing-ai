"""The zooms on key lines (2.10.0), and clips made before them."""

import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest.mock import patch

from mwn_app import caption_styles, clip_engine, effects


def unit(start, end, text, **fields):
    return {
        "start": start, "end": end, "text": text,
        "starts_cleanly": True, "ends_cleanly": True, **fields,
    }  # fmt: skip


def face(start, x=0.5, top=0.25, bottom=0.45, width=0.1):
    return {"t": start, "start": start, "x": x, "top": top, "bottom": bottom, "width": width}


class ZoomTimingTests(unittest.TestCase):
    FRAME = {"x": 0.5, "y": 0.05, "chin": 0.6}

    def plan(self, duration, moments, joins=(), strength=None, framing=None):
        return effects.plan_zooms(
            duration, list(moments), list(joins),
            strength or (lambda a, b: 1.0), framing or (lambda a, b: dict(self.FRAME)),
        )  # fmt: skip

    def test_changes_only_at_sentence_breaks_and_every_few_seconds(self):
        moments = [2, 6, 9, 12.5, 15, 19, 21, 26, 28, 33, 37, 39]
        stretches = self.plan(40, moments)
        edges = [0.0, *(t for item in stretches for t in (item["start"], item["end"])), 40]
        self.assertTrue(set(edges) <= {0, 40, *moments})
        for a, b in zip(edges, edges[1:]):
            self.assertTrue(b == a or 3 <= b - a <= 7, (a, b))
        self.assertGreater(stretches[0]["start"], 0)  # opens in the normal framing

    def test_the_strongest_line_gets_the_closer_framing(self):
        strong = self.plan(24, [6, 12, 18], strength=lambda a, b: 3.0 if (a, b) == (12, 18) else 0.0)
        self.assertIn((12, 18), [(item["start"], item["end"]) for item in strong])

    def test_without_sentence_breaks_or_room_for_the_face_nothing_changes(self):
        self.assertEqual(self.plan(40, []), [])
        self.assertEqual(self.plan(40, [6, 12, 18, 24], framing=lambda a, b: None), [])

    def test_a_join_always_changes_the_framing_and_never_twice(self):
        stretches = self.plan(40, [6, 12, 18, 26, 33], joins=[20])
        near = lambda t: any(s["start"] <= t < s["end"] for s in stretches)  # noqa: E731
        self.assertNotEqual(near(19.9), near(20.1))
        self.assertFalse(any(s["start"] < 20 < s["end"] for s in stretches))

    def test_no_cut_beside_arabic(self):
        parts = [{"start": 0, "end": 30}]
        units = [
            unit(0, 5, "This is a sentence."), unit(5.4, 10, "This is another one."),
            unit(10.4, 15, "قال رسول الله إنما الأعمال بالنيات."), unit(15.4, 20, "So purify it."),
        ]  # fmt: skip
        self.assertEqual(effects.sentence_breaks(units, parts), [(5, 5.4)])

    def test_a_soft_source_gets_less_zoom_or_none(self):
        self.assertEqual(effects.zoom_level(2160), 1.15)
        self.assertEqual(effects.zoom_level(1080), 1.15)
        self.assertTrue(1.05 <= effects.zoom_level(1020) < 1.15)
        self.assertEqual(effects.zoom_level(720), 1.0)
        self.assertEqual(effects.zoom_level(None), 1.0)

    def test_the_whole_face_stays_in_the_closer_picture(self):
        faces = [face(0, x=0.48), face(2, x=0.52)]
        crop = effects.closer_framing(faces, 1.15)
        half = 9 / 16 * 9 / 16 / 2 / 1.15
        for item in faces:
            self.assertGreater(item["x"] - item["width"] / 2, crop["x"] - half)
            self.assertLess(item["x"] + item["width"] / 2, crop["x"] + half)
            self.assertGreater(effects.head_top(item), crop["y"])
        self.assertIsNone(effects.closer_framing([face(0, x=0.35), face(2, x=0.65)], 1.15))
        self.assertIsNone(effects.closer_framing([], 1.15))

    def test_a_face_that_was_lost_for_seconds_is_not_zoomed_on(self):
        self.assertTrue(effects.seen_throughout([face(t) for t in (0, 2, 4, 6)], 0, 7))
        self.assertFalse(effects.seen_throughout([face(0), face(6)], 0, 7))

    def test_a_smaller_zoom_is_used_where_the_full_one_does_not_fit(self):
        full = effects.best_framing([face(t) for t in (0, 2, 4, 6)], 0, 6, 1.15, 0.5)
        self.assertEqual(full["level"], 1.15)
        moving = [face(0, x=0.42), face(2, x=0.56), face(4, x=0.49), face(6, x=0.49)]
        small = effects.best_framing(moving, 0, 6, 1.15, 0.5)
        self.assertTrue(effects.ZOOM_LEAST <= small["level"] < 1.15)
        # A face that is not seen all the time, or never, gets the smallest one.
        self.assertEqual(effects.best_framing([face(0)], 0, 8, 1.15, 0.5)["level"], 1.08)
        self.assertEqual(effects.best_framing([], 0, 8, 1.15, 0.4)["x"], 0.4)
        self.assertIsNone(effects.best_framing([face(0)], 0, 8, 1.0, 0.5))

    def test_a_head_at_the_top_edge_loses_nothing_more(self):
        crop = effects.closer_framing([face(0, top=0.02, bottom=0.25)], 1.15)
        self.assertEqual(crop["y"], 0.0)

    def cut_moments(self, words, silences, units=(), deep=-60.0):
        """The cut moments of 30 s of speech at -20 dB with these quiet places."""
        import numpy as np

        levels = np.full(1500, -20.0)
        for start, end in silences:
            levels[round(start / 0.02) : round(end / 0.02)] = deep
        with patch.object(effects, "_levels", return_value=levels):
            return effects.cut_moments("f", "v", list(units), words, [{"start": 0.0, "end": 30.0}])

    WORDS = [{"start": t * 0.5, "end": t * 0.5 + 0.45, "text": "word"} for t in range(60)]

    def test_a_pause_inside_a_sentence_counts_when_it_is_really_quiet(self):
        moments, inside = self.cut_moments(self.WORDS, [(9.9, 10.15), (15.2, 15.38)])
        self.assertEqual(len(moments), 1)  # the second quiet place is inside a word
        self.assertTrue(9.9 < moments[0] < 10.15)
        self.assertEqual(inside, set(moments))
        self.assertEqual(self.cut_moments(self.WORDS, []), ([], set()))

    def test_no_pause_near_arabic_is_used(self):
        words = [dict(word) for word in self.WORDS]
        words[20]["text"] = "الرحمن"
        self.assertEqual(self.cut_moments(words, [(9.9, 10.15)])[0], [])
        # A long silence in the middle of a recitation is part of it.
        words = [dict(word) for word in self.WORDS[:18] + self.WORDS[28:]]
        for number in (16, 17, 18, 19):
            words[number]["text"] = "الرحمن"
        self.assertEqual(self.cut_moments(words, [(9.0, 13.9)])[0], [])
        # English words around a few Arabic ones can still have a cut.
        self.assertEqual(len(self.cut_moments(words, [(19.9, 20.15)])[0]), 1)
        latin = [unit(8, 12, "inna lillahi wa inna ilayhi rajiun")]
        self.assertEqual(self.cut_moments(self.WORDS, [(9.9, 10.15)], latin)[0], [])

    def test_a_short_dip_between_words_counts_only_in_a_long_stretch(self):
        silences = [(9.9, 10.15), (13.42, 13.52), (19.9, 20.15), (24.92, 25.02)]
        moments, _inside = self.cut_moments(self.WORDS, silences)
        self.assertEqual(len(moments), 4)
        # With other pauses close by, it is left alone.
        silences = [(9.9, 10.15), (11.42, 11.52), (13.9, 14.15)]
        moments, _inside = self.cut_moments(self.WORDS, silences)
        self.assertFalse([moment for moment in moments if 11 < moment < 12])

    def test_no_cut_inside_a_short_phrase(self):
        for before, after, strict, fits in (
            ("rights of", "students", False, False), ("the", "rights", False, False),
            ("political", "representation", True, False), ("political", "representation", False, True),
            ("parents", "and", True, True), ("agree upon,", "topics", True, True),
        ):  # fmt: skip
            self.assertIs(effects.between_phrases(before, after, strict), fits, (before, after))

    def test_people_and_places_are_stronger_than_ideas(self):
        concrete = "the schools and the rights of parents and students"
        idea = "how we are seen and the laws that exist in terms of"
        self.assertGreater(effects.line_strength(concrete), effects.line_strength(idea))
        self.assertEqual(effects.line_strength(idea), 0)

    def test_a_long_sentence_is_strong_only_where_the_strong_words_are(self):
        said = "it is something that we would like and then the rights of parents and students in schools"
        words = [
            {"start": n * 0.5, "end": n * 0.5 + 0.45, "text": word} for n, word in enumerate(said.split())
        ]
        lines = effects.spoken_lines([unit(0, 8.5, said)], words)
        self.assertGreater(len(lines), 1)
        self.assertEqual(" ".join(line["text"] for line in lines), said)
        self.assertEqual((lines[0]["start"], lines[-1]["end"]), (0, 8.5))
        values = effects.line_strengths([line["text"] for line in lines])
        self.assertGreater(values[-1], values[0])
        # Without word times the sentence stays whole.
        self.assertEqual([s["text"] for s in effects.spoken_lines([unit(0, 8.5, said)], [])], [said])

    def test_repeated_phrases_and_turns_are_strong(self):
        said = [
            "and we defend our own", "and we defend the lands", "and we defend what is sacred",
            "I'm gonna explain to you what I mean", "but the problem with this topic", "of the and of the",
        ]  # fmt: skip
        repeated = effects.line_strengths(said)
        alone = [effects.line_strength(text) for text in said]
        self.assertTrue(all(now >= was + 1.5 for now, was in zip(repeated[:3], alone[:3])))
        self.assertEqual(repeated[3], 0)
        self.assertGreater(repeated[4], alone[4])
        self.assertEqual(repeated[5], 0)  # small words said again are not a phrase
        self.assertEqual(effects.line_strengths([]), [])

    def test_a_strong_first_line_can_open_closer(self):
        near = self.plan(24, [6, 12, 18], strength=lambda a, b: 3.0 if (a, b) == (0, 6) else 0.0)
        self.assertEqual(near[0]["start"], 0)

    def test_the_normal_framing_follows_the_speaker_at_every_change(self):
        faces = [face(t / 2, x=0.40 if t < 20 else 0.50) for t in range(60)]
        closer = [{"start": 5, "end": 10}, {"start": 20, "end": 25}]
        wide = effects.normal_stretches(closer, [15], 30, faces, 0.45)
        self.assertEqual([(s["start"], s["end"]) for s in wide], [(0, 5), (10, 15), (15, 20), (25, 30)])
        self.assertEqual([s["x"] for s in wide], [0.4, 0.5, 0.5, 0.5])
        # Without a face there it stays where it was.
        self.assertEqual(effects.normal_centre([], 0, 5, 0.45), 0.45)

    def test_the_middle_of_each_normal_stretch_is_in_the_filter(self):
        near = [{"start": 5, "end": 10, "x": 0.5, "y": 0.05, "level": 1.15}]
        wide = [{"start": 0, "end": 5, "x": 0.41}, {"start": 10, "end": 15, "x": 0.52}]
        lines = " ".join(effects.zoom_filters("in", "out", 0.45, 1.15, near, centres=wide))
        self.assertIn("0.41", lines)
        self.assertIn("0.52", lines)
        # Zooms saved before 2.12.0 keep the one place they had.
        self.assertIn("0.45000*iw", " ".join(effects.zoom_filters("in", "out", 0.45, 1.15, near)))

    def test_a_sentence_over_a_shortened_pause_still_counts(self):
        parts = [{"start": 0.0, "end": 5.0}, {"start": 6.0, "end": 12.0}]
        clip = {"start": 0.0, "end": 12.0, "segments": parts, "pauses_cut": [{"start": 5.0, "end": 6.0}]}
        with patch.object(clip_engine, "talk_parts", return_value=[{"start": 0.0, "end": 12.0}]):
            said = clip_engine._said_in(clip)
        self.assertEqual(len(clip_engine.units_in_parts([unit(3, 9, "one sentence")], parts)), 0)
        self.assertEqual(len(clip_engine.units_in_parts([unit(3, 9, "one sentence")], said)), 1)

    def test_two_steps_of_zoom_in_one_clip(self):
        near = [
            {"start": 5, "end": 10, "x": 0.5, "y": 0.05, "level": 1.15},
            {"start": 15, "end": 20, "x": 0.5, "y": 0.05, "level": 1.08},
        ]
        lines = " ".join(effects.zoom_filters("in", "out", 0.5, 1.15, near))
        self.assertEqual(lines.count("overlay="), 2)
        self.assertIn("ih/1.1500", lines)
        self.assertIn("ih/1.0800", lines)
        self.assertEqual(lines.count("[out]"), 1)

    def test_zooms_and_the_older_join_zoom_never_stack(self):
        parts = [{"start": 0.0, "end": 10.0}, {"start": 50.0, "end": 60.0}]
        near = {"start": 10.0, "end": 20.0, "x": 0.5, "y": 0.05}
        zooms = {"level": 1.15, "shown": [near]}
        with_zooms = " ".join(clip_engine.stitch_filters(parts, 0.5, True, 0.0, zooms)[0])
        without = " ".join(clip_engine.stitch_filters(parts, 0.5, True, 0.0)[0])
        join_zoom = clip_engine._vertical_crop(0.5, clip_engine.JOIN_PUNCH_IN)
        self.assertIn(join_zoom, without)
        self.assertNotIn(join_zoom, with_zooms)
        # With the Zoom effect box unticked there is no zoom at the joins either.
        off = " ".join(clip_engine.stitch_filters(parts, 0.5, True, 0.0, join_zoom=False)[0])
        self.assertNotIn(join_zoom, off)
        self.assertEqual(off.count(clip_engine._vertical_crop(0.5)), 2)
        # Only the second part has the closer picture, up to its last frame.
        self.assertEqual(with_zooms.count("overlay="), 1)
        self.assertIn("[part1]split=2", with_zooms)
        self.assertIn("lt(t,99999.996)", with_zooms)

    def test_a_plan_saved_by_2_10_is_used_again(self):
        parts = [{"start": 100.0, "end": 110.0}, {"start": 200.0, "end": 210.0}]
        closer = [{"start": 104, "end": 110, "x": 0.5, "y": 0, "level": 1.15, "chin": 0.6}]
        window = {"zooms": {"on": True, "parts": parts, "level": 1.15, "closer": closer}}
        plan = clip_engine._plan_zooms("ffmpeg", "source.mp4", window, parts)
        self.assertEqual([(s["start"], s["end"]) for s in plan["shown"]], [(4, 10)])

    def test_a_plan_with_the_former_slow_zooms_is_made_again_without_them(self):
        parts = [{"start": 100.0, "end": 130.0}]
        moving = {"start": 4, "end": 10, "x": 0.5, "y": 0, "level": 1.14, "chin": 0.6, "legs": [[4, 10, 0, 1]]}
        saved = {"on": True, "slow": True, "parts": parts, "level": 1.15, "shown": [moving], "wide": [moving]}
        window = {"zooms": saved, "speaker_center_x": 0.5}
        with (
            patch.object(clip_engine, "_source_picture", return_value=(1080, 30.0)),
            patch.object(clip_engine, "_faces_on_clip", return_value=[]),
            patch.object(effects, "cut_moments", return_value=([], set())),
        ):
            clip_engine._plan_zooms("ffmpeg", "source.mp4", window, parts)
        self.assertTrue(window["zooms"]["on"])
        self.assertFalse({"slow", "wide"} & set(window["zooms"]))

    def test_plain_english_is_not_taken_for_recitation(self):
        for text in ("They've studied these things.", "unprotected integration and generations"):
            self.assertFalse(effects.arabic_in_latin(text), text)
        for text in ("inna lillahi wa inna ilayhi rajiun", "Qala fa-akhadha Walam yastanqisna"):
            self.assertTrue(effects.arabic_in_latin(text), text)

    def test_a_change_hides_a_shortened_pause_without_rapid_cutting(self):
        near = effects.plan_zooms(
            30, [6, 12, 18, 24], [], lambda a, b: 1.0, lambda a, b: dict(self.FRAME),
            shortened=[5.0, 5.8, 13.5, 21.0],
        )  # fmt: skip
        edges = [0, *(t for item in near for t in (item["start"], item["end"])), 30]
        self.assertIn(13.5, edges)
        self.assertIn(21.0, edges)
        self.assertTrue(all(b == a or b - a >= 3.0 for a, b in zip(edges, edges[1:])), edges)


class CaptionsAreUntouchedTests(unittest.TestCase):
    def test_size_position_and_lines_follow_the_apps_rules(self):
        self.assertEqual(caption_styles.CAPTION_FONT_SIZE, 72)
        self.assertEqual(caption_styles.CAPTION_BOTTOM_Y, 1536)
        self.assertEqual(caption_styles.MAX_CAPTION_LINES, 2)
        for seed in ("classic", caption_styles.new_seed()):
            style = caption_styles.generate_style(seed)
            self.assertEqual((style.fontsize, style.bottom_y), (72, 1536), seed)


class SavedClipTests(unittest.TestCase):
    """A clip made before 2.10.0 gets the zooms when it is made again."""

    def rerender(self, folder, broken=False, **fields):
        clip = {
            "path": str(Path(folder) / "c.mp4"), "srt": str(Path(folder) / "c.srt"),
            "start": 1, "end": 30, "caption_style_seed": "p2-abc", **fields,
        }  # fmt: skip
        seen = {}

        def render(_ffmpeg, _video, window, *_args, caption_style_seed=None, **_kwargs):
            if broken and window["zooms"]["on"]:
                raise ValueError("no zooms")
            seen.update(window=dict(window), seed=caption_style_seed)
            window["speaker_center_x"] = 0.5

        ffmpeg = types.SimpleNamespace(get_ffmpeg_exe=lambda: "ffmpeg")
        with (
            patch.dict(sys.modules, {"imageio_ffmpeg": ffmpeg}),
            patch.object(clip_engine, "read_srt", return_value=[]),
            patch.object(clip_engine, "_render_one", side_effect=render),
        ):
            clip_engine.rerender_clip("source.mp4", clip, "", new_style=False)
        return seen, clip

    def test_making_an_older_clip_again_adds_the_zooms(self):
        # Unless the box in the Clip editor is unticked.
        for fields, zooms in (({}, True), ({"zooms": {"on": False}}, False)):
            with tempfile.TemporaryDirectory() as folder:
                seen, clip = self.rerender(folder, **fields)
            self.assertEqual(seen["seed"], "p2-abc")  # the caption look stays
            self.assertIs(seen["window"]["zooms"]["on"], zooms)
            self.assertIs(clip_engine.has_zooms(clip), zooms)

    def test_an_edit_is_saved_without_zooms_that_fail(self):
        with tempfile.TemporaryDirectory() as folder:
            seen, clip = self.rerender(folder, broken=True)
        self.assertFalse(seen["window"]["zooms"]["on"])
        self.assertFalse(clip_engine.has_zooms(clip))

    def test_saved_zooms_survive_saving_again(self):
        saved = {"on": True, "parts": [], "level": 1.15, "closer": []}
        with tempfile.TemporaryDirectory() as folder:
            seen, clip = self.rerender(folder, zooms=saved, face_track=[face(2)])
        self.assertEqual(seen["window"]["zooms"], saved)
        self.assertEqual(clip["zooms"], saved)
        self.assertEqual(len(clip["face_track"]), 1)

    def test_a_filter_without_zooms_is_the_plain_crop(self):
        lines = effects.zoom_filters("in", "out", 0.5, 1.15, [])
        self.assertEqual(len(lines), 1)
        self.assertNotRegex(lines[0], "overlay|split")


if __name__ == "__main__":
    unittest.main()
