import unittest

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
        self.assertEqual([o[5] for o in options], [1.0, 14.0, 8.0])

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
        self.assertEqual([o[5] for o in options], [1.0, 14.0, 8.0])


class SpeakerFrameRotationTests(unittest.TestCase):
    def setUp(self):
        self.options = [frame(1.0, 10), frame(14.0, 50, eyes=2), frame(8.0, 20, eyes=2)]

    def test_new_cover_uses_best_option(self):
        chosen, rank = choose_speaker_frame(self.options, None)
        self.assertEqual((chosen[5], rank), (1.0, 0))

    def test_regenerate_moves_through_top_three_and_wraps(self):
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
