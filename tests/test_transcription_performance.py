import unittest
from types import SimpleNamespace
from unittest.mock import patch

from mwn_app.transcription import transcribe_job


class _Model:
    def __init__(self):
        self.calls = []

    def transcribe(self, source, **kwargs):
        self.calls.append((source, kwargs))
        segments = iter(
            [
                SimpleNamespace(
                    start=0.0,
                    end=2.0,
                    text=" A complete sentence.",
                    words=[SimpleNamespace(start=0.0, end=0.5, word=" A")],
                )
            ]
        )
        return segments, SimpleNamespace(language="en", language_probability=0.99)


class _FallbackModel(_Model):
    def transcribe(self, source, **kwargs):
        self.calls.append((source, kwargs))
        if len(self.calls) == 1:
            raise TypeError("open() got an unexpected keyword argument 'metadata_errors'")
        return super().transcribe(source, **kwargs)


class TranscriptionPerformanceTests(unittest.TestCase):
    def test_full_job_uses_one_native_file_transcription_with_word_timestamps(self):
        model = _Model()
        with patch("mwn_app.transcription.emit"):
            segments, info = transcribe_job(
                model,
                "source.mkv",
                "en",
                "transcribe",
                {"beam": 2},
                120,
            )

        self.assertEqual(info.language, "en")
        self.assertEqual(len(model.calls), 1)
        source, options = model.calls[0]
        self.assertEqual(source, "source.mkv")
        self.assertEqual(options["beam_size"], 2)
        self.assertTrue(options["word_timestamps"])
        self.assertTrue(options["vad_filter"])
        self.assertEqual(segments[0]["words"][0]["start"], 0.0)

    def test_old_pyav_falls_back_to_one_decoded_audio_model_call(self):
        model = _FallbackModel()
        decoded_audio = object()
        with (
            patch("mwn_app.transcription.emit"),
            patch("mwn_app.transcription.decode_audio", return_value=decoded_audio),
        ):
            segments, _info = transcribe_job(
                model,
                "source.mkv",
                "en",
                "transcribe",
                {"beam": 2},
                120,
            )

        self.assertEqual(len(model.calls), 3)
        self.assertIs(model.calls[1][0], decoded_audio)
        self.assertEqual(len(segments), 1)


if __name__ == "__main__":
    unittest.main()
