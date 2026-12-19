"""Clip re-transcription must not force the whole video's detected language."""

import sys
import types
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np

from mwn_app import transcription


class _FakeExtraction:
    """Stands in for the FFmpeg audio extraction; writes a WAV-sized file."""

    def __init__(self, args, **_kwargs):
        Path(args[-1]).write_bytes(b"\0" * 4000)
        self.stdout = iter(())

    def wait(self):
        return 0


class ClipRetranscriptionTests(unittest.TestCase):
    def test_saved_project_language_is_not_forced_on_the_clip(self):
        calls = []

        class FakeModel:
            def transcribe(self, _audio, **options):
                calls.append(options)
                word = types.SimpleNamespace(start=0.0, end=0.5, word=" Justice")
                segment = types.SimpleNamespace(
                    start=0.0, end=0.5, text=" Justice matters.", words=[word]
                )
                return [segment], None

        class FakeEngine:
            def configs(self):
                return [{"device": "cpu", "label": "CPU", "beam": 2}]

            def load(self, _cfg, _status):
                return FakeModel()

            def release(self):
                pass

        with (
            patch.dict(
                sys.modules,
                {"imageio_ffmpeg": types.SimpleNamespace(get_ffmpeg_exe=lambda: "ffmpeg")},
            ),
            patch.object(transcription.subprocess, "Popen", _FakeExtraction),
            patch.object(transcription, "decode_audio", lambda _p: np.zeros(16000, "float32")),
            patch.object(transcription, "Engine", FakeEngine),
        ):
            # The project was saved as Arabic because the talk opened with a khutbah.
            srt = transcription.transcribe_clip_window("source.mkv", 10.0, 20.0, "ar")

        self.assertIn("Justice", srt)
        self.assertIsNone(calls[0]["language"])
        import inspect

        from faster_whisper import WhisperModel

        if "multilingual" in inspect.signature(WhisperModel.transcribe).parameters:
            self.assertTrue(calls[0]["multilingual"])


if __name__ == "__main__":
    unittest.main()
