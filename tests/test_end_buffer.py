"""The end buffer: a clip runs on after its last word, up to 3 s, until speech resumes.

Examples are real endings from "Post Isha Khatera Humanity of the Prophet
PBUH #2" with the silences FFmpeg found in its audio.
"""

import unittest

from mwn_app import clip_engine
from mwn_app.clip_engine import add_end_buffer, end_buffer_seconds, hold_last_caption


class EndBufferTests(unittest.TestCase):
    def test_stops_where_the_speaker_resumes(self):
        # "…Abu Bakr and Umar and Abu Huraira at my door." ends at 218.4 s
        # (Whisper); the audio is silent from 218.60 to 219.09 s.
        pauses = [(218.604958, 219.093187)]
        self.assertEqual(end_buffer_seconds(218.4, pauses, 218.9), 0.643)

    def test_silence_starting_just_before_whisper_end_counts(self):
        # "…the same reason that I'm out of mine. Not in my home." at 108.9 s;
        # the silence starts 1 ms earlier.
        self.assertEqual(end_buffer_seconds(108.9, [(108.899396, 109.323042)], 109.1), 0.373)

    def test_audio_wins_over_whisper_timing(self):
        # Whisper's next word starts at 561.0 s, but sound resumes at 559.32 s
        # ("…looking out for his best interest." ends at 558.5 s).
        self.assertEqual(end_buffer_seconds(558.5, [(558.980458, 559.318083)], 561.0), 0.768)

    def test_never_more_than_three_seconds(self):
        self.assertEqual(clip_engine.END_BUFFER_SECONDS, 3.0)
        self.assertEqual(end_buffer_seconds(100.0, [(100.1, 106.0)], 106.2), 3.0)

    def test_without_a_silence_the_next_word_decides(self):
        self.assertEqual(end_buffer_seconds(100.0, [], 100.4), 0.35)
        # Back-to-back Whisper timing and no silence in the audio: no buffer.
        self.assertEqual(end_buffer_seconds(100.0, [], 100.0), 0.0)

    def test_a_later_silence_is_not_mistaken_for_this_one(self):
        # A pause 2 s later belongs to the next sentence.
        self.assertEqual(end_buffer_seconds(100.0, [(102.0, 103.0)], 100.5), 0.45)

    def test_end_of_the_talk_gets_the_full_buffer(self):
        self.assertEqual(end_buffer_seconds(565.5, [], None), 3.0)

    def test_add_end_buffer_keeps_the_speech_end(self):
        entries = [
            {"start": 214.0, "end": 218.4, "text": "I have Rasulullah … at my door."},
            {"start": 218.9, "end": 222.1, "text": "فَقَالَ فَانْطَلِقْ بِنَا Let's go, come with me."},
        ]
        window = {"start": 174.4, "end": 218.4, "duration": 44.0}
        add_end_buffer(window, entries, [(218.604958, 219.093187)])
        self.assertEqual(window["speech_end"], 218.4)
        self.assertEqual(window["end_buffer"], 0.643)
        self.assertEqual(window["end"], 219.043)
        self.assertAlmostEqual(window["duration"], 44.643, places=3)

    def test_last_caption_is_held_over_the_buffer(self):
        cues = [
            {"start": 210.0, "end": 214.0, "text": "Who has ever had in history"},
            {"start": 214.0, "end": 218.4, "text": "at my door."},
        ]
        held = hold_last_caption(cues, 219.043)
        self.assertEqual([cue["end"] for cue in held], [214.0, 219.043])
        self.assertEqual(cues[-1]["end"], 218.4)
        # A cue already longer than the clip is never shortened.
        self.assertEqual(hold_last_caption(cues, 217.0)[-1]["end"], 218.4)
        self.assertEqual(hold_last_caption([], 219.0), [])


if __name__ == "__main__":
    unittest.main()
