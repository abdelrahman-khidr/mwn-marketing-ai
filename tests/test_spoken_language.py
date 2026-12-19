"""Spoken-language repair: Arabic sentences written in Latin letters are re-transcribed."""

import types
import unittest
import wave
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np

from mwn_app.spoken_language import (
    english_word_share,
    is_transliteration_candidate,
    repair_transliterated_segments,
)
from mwn_app.transcription import read_wav_slice


def _decoded(text, avg_logprob=-0.1):
    word = types.SimpleNamespace(start=0.0, end=1.0, word=" " + text.split()[0])
    return types.SimpleNamespace(
        start=0.0, end=2.0, text=text, avg_logprob=avg_logprob, words=[word]
    )


class FakeModel:
    """Language probabilities and the Arabic decode are chosen per test."""

    def __init__(self, probabilities, arabic_text="قال فوقفت حتى بزغ الفجر", logprob=-0.1):
        self.probabilities = probabilities
        self.arabic_text = arabic_text
        self.logprob = logprob
        self.transcribe_calls = []

    def detect_language(self, _audio):
        best = max(self.probabilities, key=self.probabilities.get)
        return best, self.probabilities[best], list(self.probabilities.items())

    def transcribe(self, _audio, **options):
        self.transcribe_calls.append(options)
        return [_decoded(self.arabic_text, self.logprob)], None


def _segment(text, avg_logprob=-0.6):
    return {"start": 10.0, "end": 14.0, "text": text, "words": [], "avg_logprob": avg_logprob}


def _slice(_start, _end):
    return np.zeros(16_000 * 4, dtype=np.float32)


class CandidateTests(unittest.TestCase):
    def test_transliteration_is_a_candidate_but_english_is_not(self):
        self.assertTrue(
            is_transliteration_candidate("Qala fa waqaftu an tadiruhuma hatta bazaga al-fajr.")
        )
        self.assertFalse(
            is_transliteration_candidate("And I hated to knock on the door and wake them up.")
        )
        self.assertFalse(is_transliteration_candidate("قال فوقفت"))
        self.assertFalse(is_transliteration_candidate("Amen."))
        # Short English phrases in finely split transcripts are not checked.
        self.assertFalse(is_transliteration_candidate("number two"))
        self.assertTrue(is_transliteration_candidate("Qal faqarihtu an uqidhahuma."))

    def test_english_word_share_counts_latin_words(self):
        share, count = english_word_share("So I stood there waiting")
        self.assertEqual(count, 5)
        self.assertGreater(share, 0.3)


class RepairTests(unittest.TestCase):
    def test_confident_arabic_is_rewritten_with_absolute_word_times(self):
        segments = [_segment("Qala fa waqaftu an tadiruhuma hatta bazaga al-fajr.")]
        model = FakeModel({"ar": 0.99, "en": 0.0})
        repaired = repair_transliterated_segments(model, segments, _slice, beam_size=3)
        self.assertEqual(repaired, 1)
        self.assertEqual(segments[0]["text"], "قال فوقفت حتى بزغ الفجر")
        self.assertEqual(segments[0]["words"][0]["start"], 10.0)
        self.assertEqual(model.transcribe_calls[0]["language"], "ar")

    def test_english_sentence_is_never_touched(self):
        segments = [_segment("And I hated for them to wake up and not find the milk.")]
        model = FakeModel({"ar": 0.9, "en": 0.1})
        self.assertEqual(repair_transliterated_segments(model, segments, _slice, 3), 0)
        self.assertEqual(model.transcribe_calls, [])

    def test_arabic_script_text_is_never_rewritten(self):
        # Correct Arabic quotations are often misidentified as English.
        segments = [_segment("فَقَالَ أَحَدُهُمْ")]
        model = FakeModel({"ar": 0.0, "en": 0.98})
        self.assertEqual(repair_transliterated_segments(model, segments, _slice, 3), 0)
        self.assertEqual(segments[0]["text"], "فَقَالَ أَحَدُهُمْ")

    def test_unsure_identification_needs_a_better_arabic_decode(self):
        text = "Wa karihtu an yashraba aahadun minna qablahuma."
        worse = [_segment(text, avg_logprob=-0.05)]
        model = FakeModel({"ar": 0.27, "en": 0.37}, logprob=-0.4)
        self.assertEqual(repair_transliterated_segments(model, worse, _slice, 3), 0)
        better = [_segment(text, avg_logprob=-0.9)]
        model = FakeModel({"ar": 0.27, "en": 0.37}, logprob=-0.2)
        self.assertEqual(repair_transliterated_segments(model, better, _slice, 3), 1)

    def test_misidentified_recitation_is_repaired_by_decoding_confidence(self):
        # Measured: a recited hadith scored 0.90 "English" by language ID, yet the
        # Arabic decode was far more confident (-0.04 vs -0.29).
        segments = [_segment("Wa kuntu ahlibu ghabuqahuma, thumma aatihima", avg_logprob=-0.29)]
        model = FakeModel({"ar": 0.02, "en": 0.90}, arabic_text="وكنت أحلب غبوقهما", logprob=-0.04)
        self.assertEqual(repair_transliterated_segments(model, segments, _slice, 3), 1)
        self.assertEqual(segments[0]["text"], "وكنت أحلب غبوقهما")

    def test_recitation_rendered_as_invented_english_is_repaired(self):
        # Measured: a recited hadith came out as English at -2.05 confidence.
        segments = [
            _segment("that three people from them of them were", avg_logprob=-2.05),
            _segment("And that's the beauty of this topic.", avg_logprob=-0.08),
        ]
        model = FakeModel({"ar": 0.1, "en": 0.8}, arabic_text="بينما ثلاثة نفر", logprob=-0.2)
        self.assertEqual(repair_transliterated_segments(model, segments, _slice, 3), 1)
        self.assertEqual(segments[0]["text"], "بينما ثلاثة نفر")
        self.assertEqual(segments[1]["text"], "And that's the beauty of this topic.")

    def test_low_confidence_english_is_not_replaced_by_arabic_junk(self):
        segments = [_segment("we went over there and you know", avg_logprob=-1.3)]
        model = FakeModel({"ar": 0.0, "en": 0.99}, arabic_text="اشتركوا في القناة", logprob=-0.7)
        self.assertEqual(repair_transliterated_segments(model, segments, _slice, 3), 0)

    def test_unsure_identification_ignores_two_word_phrases(self):
        segments = [_segment("Hajj once.", avg_logprob=-2.0)]
        model = FakeModel({"ar": 0.42, "en": 0.38}, arabic_text="حج مرة", logprob=-0.1)
        self.assertEqual(repair_transliterated_segments(model, segments, _slice, 3), 0)

    def test_decode_without_arabic_script_is_rejected(self):
        segments = [_segment("Tawbathan minhu subhanahu wa ta'ala.")]
        model = FakeModel({"ar": 0.9, "en": 0.05}, arabic_text="Tawbatan minhu")
        self.assertEqual(repair_transliterated_segments(model, segments, _slice, 3), 0)

    def test_models_without_language_detection_are_left_alone(self):
        segments = [_segment("Qala fa waqaftu an tadiruhuma.")]
        self.assertEqual(repair_transliterated_segments(object(), segments, _slice, 3), 0)


class WavSliceTests(unittest.TestCase):
    def test_reads_only_the_requested_seconds(self):
        with TemporaryDirectory() as folder:
            path = Path(folder) / "speech.wav"
            samples = (np.arange(16_000 * 5) % 1000).astype(np.int16)
            with wave.open(str(path), "wb") as writer:
                writer.setnchannels(1)
                writer.setsampwidth(2)
                writer.setframerate(16_000)
                writer.writeframes(samples.tobytes())
            chunk = read_wav_slice(path, 2.0, 3.5)
            self.assertEqual(len(chunk), 24_000)
            self.assertAlmostEqual(float(chunk[0]), samples[32_000] / 32768.0)
            self.assertEqual(len(read_wav_slice(path, 9.0, 10.0)), 0)


if __name__ == "__main__":
    unittest.main()
