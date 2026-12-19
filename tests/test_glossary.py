"""Glossary: Whisper hotwords and corrections of known mishearings."""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from mwn_app import glossary, transcription


def words(*pieces, start=0.0, step=0.3):
    return [
        {"start": start + index * step, "end": start + (index + 1) * step, "text": piece}
        for index, piece in enumerate(pieces)
    ]


class GlossaryTestCase(unittest.TestCase):
    def setUp(self):
        self._folder = tempfile.TemporaryDirectory()
        self.path = Path(self._folder.name) / "glossary.txt"

    def tearDown(self):
        self._folder.cleanup()


class CorrectionTests(GlossaryTestCase):
    def test_mishearings_from_a_real_talk_are_corrected_in_words_and_text(self):
        segments = [
            {
                "start": 0.0,
                "end": 3.0,
                "text": " and Imam Bayhaqin, the Dalai'l ibn Nubuwa.",
                # Whisper split "Dalai'l" into two word pieces.
                "words": words(
                    " and", " Imam", " Bayhaqin,", " the", " Dalai", "'l", " ibn", " Nubuwa."
                ),
            },
            {
                "start": 3.0,
                "end": 5.0,
                "text": " aspects of the synod.",
                "words": words(" aspects", " of", " the", " synod.", start=3.0),
            },
        ]
        fixed = glossary.apply_corrections(segments, self.path)
        self.assertEqual(fixed, 3)
        self.assertEqual(segments[0]["text"], " and Imam al-Bayhaqi, the Dala'il an-Nubuwwah.")
        self.assertEqual(segments[1]["text"], " aspects of the sanad.")
        # The corrected phrase is one word spanning the original pieces' time.
        phrase = segments[0]["words"][-1]
        self.assertEqual(phrase["text"], " Dala'il an-Nubuwwah.")
        self.assertAlmostEqual(phrase["start"], 1.2)
        self.assertAlmostEqual(phrase["end"], 2.4)

    def test_only_whole_words_are_corrected(self):
        segments = [{"start": 0, "end": 1, "text": " synods and synodal", "words": []}]
        glossary.apply_corrections(segments, self.path)
        self.assertEqual(segments[0]["text"], " synods and synodal")

    def test_user_corrections_are_read_from_the_file(self):
        self.path.write_text(
            "# comment\nignored plain line\nibn tamiya => Ibn Taymiyyah\n", encoding="utf-8"
        )
        corrections = glossary.load_corrections(self.path)
        self.assertEqual(corrections["ibn tamiya"], "Ibn Taymiyyah")
        self.assertIn("synod", corrections)  # built-ins stay
        self.assertNotIn("ignored plain line", corrections)
        segments = [{"start": 0, "end": 1, "text": " as Ibn Tamiya said", "words": []}]
        self.assertEqual(glossary.apply_corrections(segments, self.path), 1)
        self.assertEqual(segments[0]["text"], " as Ibn Taymiyyah said")

    def test_template_is_created_on_first_use(self):
        glossary.load_corrections(self.path)
        self.assertIn("wrong words => right words", self.path.read_text(encoding="utf-8"))


class TranscriptionUseTests(GlossaryTestCase):
    def test_whisper_is_not_given_hotwords(self):
        # Measured on a real talk: hotwords caused repetition loops and lost
        # the Arabic script. Only corrections after transcription are used.
        source = Path(transcription.__file__).read_text(encoding="utf-8")
        self.assertNotIn('"hotwords"', source)
        self.assertNotIn("initial_prompt", source)

    def test_a_broken_glossary_never_fails_a_transcription(self):
        with patch("mwn_app.glossary.apply_corrections", side_effect=OSError("locked")):
            self.assertEqual(transcription.correct_transcript([{"text": "x"}]), 0)


if __name__ == "__main__":
    unittest.main()
