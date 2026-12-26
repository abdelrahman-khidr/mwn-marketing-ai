import unittest
from unittest.mock import patch

from PIL import Image

from mwn_app import cover_generator, face_look
from mwn_app.cover_generator import choose_speaker_frame, rank_speaker_frames


def frame(timestamp, score, face=True, eyes=0):
    # (score, path, focus, has_face, details, timestamp)
    return (score, f"frame-{timestamp}.png", (0.5, 0.4), face, {"eyes_visible": eyes}, timestamp)


class SpeakerFrameRankingTests(unittest.TestCase):
    def test_anchor_with_face_comes_first_then_eyes_then_faces(self):
        anchor = frame(1.0, 10)
        eyes_low = frame(8.0, 20, eyes=2)
        eyes_high = frame(14.0, 50, eyes=2)
        face_only = frame(20.0, 90)
        no_face = frame(26.0, 200, face=False)
        options = rank_speaker_frames([anchor, eyes_low, eyes_high, face_only, no_face], anchor)
        self.assertEqual([o[5] for o in options], [1.0, 14.0, 8.0, 20.0])

    def test_anchor_without_face_is_not_a_speaker_option(self):
        anchor = frame(1.0, 10, face=False)
        a, b = frame(8.0, 30), frame(14.0, 40, eyes=1)
        options = rank_speaker_frames([anchor, a, b], anchor)
        self.assertEqual([o[5] for o in options], [14.0, 8.0])

    def test_a_clear_view_goes_before_a_side_view_at_the_poster_moment(self):
        anchor, front = frame(1.0, 90, eyes=1), frame(8.0, 10, eyes=1)
        front[4]["clear_view"] = True
        options = rank_speaker_frames([anchor, front], anchor)
        self.assertEqual([o[5] for o in options], [8.0, 1.0])

    def test_no_faces_falls_back_to_anchor_then_sharpest(self):
        anchor = frame(1.0, 10, face=False)
        a, b, c = (
            frame(8.0, 30, face=False),
            frame(14.0, 50, face=False),
            frame(20.0, 5, face=False),
        )
        options = rank_speaker_frames([anchor, a, b, c], anchor)
        self.assertEqual([o[5] for o in options], [1.0, 14.0, 8.0, 20.0])


def judged(timestamp, look_score, problem=""):
    result = frame(timestamp, 10)
    result[4].update(look_score=look_score, look_problem=problem)
    return result


def look(**changes):
    mood = dict.fromkeys(face_look.EXPRESSIONS, 0.0) | {"neutral": 1.0}
    return {
        "expression": mood, "turned": 0.1, "down": 0.6, "sure": 0.93, "whole": True,
        "sharp": 300.0, "eye_shade": 0.5, "center": (0.5, 0.4), **changes,
    }  # fmt: skip


def mood(**chances):
    return dict.fromkeys(face_look.EXPRESSIONS, 0.0) | chances


class SpeakerLookTests(unittest.TestCase):
    def test_only_a_calm_or_happy_face_to_the_camera_is_fine(self):
        self.assertEqual(face_look.problem(look()), "")
        self.assertEqual(face_look.problem(look(expression=mood(happy=0.9, neutral=0.1))), "")
        for expected, seen in (
            ("sad", look(expression=mood(sad=0.6, neutral=0.4))),
            ("angry", look(expression=mood(angry=0.5, neutral=0.5))),
            ("disgust", look(expression=mood(disgust=0.5, neutral=0.5))),
            # A wide-open mouth reads as happy, with some surprise.
            ("surprised", look(expression=mood(happy=0.83, surprised=0.15))),
            ("sad", look(expression=mood(sad=0.8, neutral=0.2), turned=0.9)),
            ("turned away", look(turned=0.7)),
            ("looking down", look(down=0.75)),
            ("face unclear", look(sure=0.7)),
            ("face cut off", look(whole=False)),
            ("not their best", look(turned=0.38, down=0.69)),
            ("no clear face", None),
        ):
            self.assertEqual(face_look.problem(seen), expected)

    def test_a_smile_is_better_than_a_plain_look(self):
        smile = look(expression=mood(happy=0.9, neutral=0.1))
        self.assertGreater(face_look.score(smile), face_look.score(look()))
        self.assertGreater(face_look.score(look()), face_look.score(look(turned=0.8)))

    def test_open_eyes_beat_a_smile_with_lowered_eyes(self):
        smile = look(expression=mood(happy=1.0), eye_shade=0.6)
        plain, open_eyes = look(eye_shade=0.5), look(eye_shade=0.4)
        scores = face_look.compare([smile, plain, open_eyes])
        self.assertGreater(scores[2], scores[0])
        self.assertEqual(face_look.compare([]), [])

    def test_every_good_moment_is_an_option_and_no_other(self):
        good = [judged(float(n), n / 10) for n in range(1, 9)]
        bad = [judged(20.0, 0.9, "sad"), judged(22.0, 0.9, "turned away")]
        options = rank_speaker_frames(good + bad, bad[0])
        self.assertEqual([o[5] for o in options], [8.0, 7.0, 6.0, 5.0, 4.0, 3.0, 2.0, 1.0])

    def test_without_a_good_moment_a_sad_look_is_still_never_offered(self):
        side, down = judged(4.0, 0.1, "turned away"), judged(6.0, 0.3, "looking down")
        options = rank_speaker_frames([judged(1.0, 0.5, "sad"), side, down])
        self.assertEqual([o[5] for o in options], [6.0, 4.0])

    def test_there_is_always_one_picture(self):
        options = rank_speaker_frames([judged(1.0, -0.9, "sad"), judged(3.0, -0.2, "angry")])
        self.assertEqual([o[5] for o in options], [3.0])

    def test_the_whole_clip_is_searched(self):
        times = cover_generator._frame_times(100, 160)
        self.assertEqual((len(times), times[0]), (41, 101.0))
        self.assertTrue(all(100 <= time <= 160 for time in times))
        self.assertGreaterEqual(len(cover_generator._frame_times(0, 8)), 12)

    def test_the_models_load_and_a_picture_without_a_face_is_none(self):
        self.assertIsNone(face_look.read(Image.new("RGB", (360, 640), "gray")))

    def test_a_failing_check_does_not_stop_the_cover(self):
        with patch.object(face_look, "read", side_effect=OSError("missing file")):
            self.assertIsNone(cover_generator._look(Image.new("RGB", (9, 16))))


class SpeakerFrameRotationTests(unittest.TestCase):
    def setUp(self):
        self.options = [frame(1.0, 10), frame(14.0, 50, eyes=2), frame(8.0, 20, eyes=2)]

    def test_new_cover_uses_best_option(self):
        chosen, rank = choose_speaker_frame(self.options, None)
        self.assertEqual((chosen[5], rank), (1.0, 0))

    def test_regenerate_moves_through_every_option_and_wraps(self):
        seen = []
        previous = None
        for _ in range(4):
            chosen, _rank = choose_speaker_frame(self.options, previous)
            seen.append(chosen[5])
            previous = chosen[5]
        self.assertEqual(seen, [1.0, 14.0, 8.0, 1.0])

    def test_previous_frame_matched_within_rounding(self):
        chosen, rank = choose_speaker_frame(self.options, 14.0004)
        self.assertEqual((chosen[5], rank), (8.0, 2))

    def test_unknown_previous_frame_starts_at_best(self):
        chosen, rank = choose_speaker_frame(self.options, 537.29)
        self.assertEqual((chosen[5], rank), (1.0, 0))

    def test_single_option_is_reused(self):
        chosen, rank = choose_speaker_frame(self.options[:1], 1.0)
        self.assertEqual((chosen[5], rank), (1.0, 0))


if __name__ == "__main__":
    unittest.main()
