"""Local clip analysis uses installed Qwen3 models only; settings persistence."""

import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from mwn_app import clip_engine, settings

TAGS = [
    {"name": "qwen3:4b", "details": {"parameter_size": "4.0B", "quantization_level": "Q4_K_M"}},
    {
        "name": "gemma3:4b",
        "details": {"parameter_size": "4.3B", "quantization_level": "Q4_K_M"},
    },
    {"name": "mistral:7b", "details": {"parameter_size": "7B", "quantization_level": "Q4_0"}},
]


class _Tags:
    def __init__(self, records):
        self.payload = json.dumps({"models": records}).encode("utf-8")

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return None

    def read(self):
        return self.payload


def _candidates(records, free_vram=3500):
    def urlopen(request, timeout=0):
        if str(getattr(request, "full_url", request)).endswith("/api/tags"):
            return _Tags(records)
        raise OSError("show unavailable")

    with (
        patch.object(clip_engine.urllib.request, "urlopen", side_effect=urlopen),
        patch.object(clip_engine, "_memory_snapshot", return_value=(12000, 4096, free_vram)),
    ):
        return [item["name"] for item in clip_engine._ollama_model_candidates()]


class QwenOnlyTests(unittest.TestCase):
    def test_only_qwen3_models_are_used_even_when_others_are_installed(self):
        self.assertEqual(_candidates(TAGS), ["qwen3:4b"])
        # Also when graphics memory is short and a smaller model of another family fits better.
        self.assertEqual(_candidates(TAGS, free_vram=1600), ["qwen3:4b"])

    def test_newer_qwen_generation_is_preferred_with_older_as_fallback(self):
        tags = [
            TAGS[0],
            {
                "name": "qwen3.5:4b",
                "details": {"parameter_size": "4.2B", "quantization_level": "Q4_K_M"},
            },
        ]
        # Same fit on a 4 GB GPU: qwen3.5 first although it is slightly larger.
        self.assertEqual(_candidates(tags), ["qwen3.5:4b", "qwen3:4b"])
        self.assertEqual(_candidates(list(reversed(tags))), ["qwen3.5:4b", "qwen3:4b"])

    def test_no_qwen3_model_is_a_clear_error(self):
        with self.assertRaisesRegex(RuntimeError, "No compatible Qwen3 model"):
            _candidates(TAGS[1:])

    def test_thinking_is_switched_off_for_qwen3(self):
        payloads = []

        def fake_request(payload, *_args):
            payloads.append(payload)
            return {"message": {"content": '{"ok": true}'}}

        # Keep the usage log out of the real runtime/analysis_tokens.log.
        with (
            TemporaryDirectory() as folder,
            patch.object(clip_engine, "APP_DIR", Path(folder)),
            patch.object(clip_engine, "_ollama_chat_request", side_effect=fake_request),
        ):
            clip_engine._ollama_chat_json(
                [{"role": "user", "content": "x"}], {"type": "object"}, [{"name": "qwen3:4b"}]
            )
        self.assertIs(payloads[0]["think"], False)


class AnalysisInputTests(unittest.TestCase):
    def test_pass_one_units_are_plain_lines_without_timestamps(self):
        chunk = [
            (7, {"start": 120.25, "end": 126.75, "text": "  First   unit\nwith a break "}),
            (8, {"start": 126.75, "end": 131.0, "text": "الوحدة الثانية"}),
        ]
        text = clip_engine._analysis_units_text(chunk, 90)
        self.assertEqual(
            text.splitlines(),
            [
                "Maximum highlight length: 90 seconds.",
                "Thought units, one per line: ID | length in seconds | text",
                "7 | 6.5s | First unit with a break",
                "8 | 4.2s | الوحدة الثانية",
            ],
        )
        self.assertNotIn("120.25", text)

    def test_token_usage_is_logged_without_transcript_text(self):
        payload = {
            "model": "qwen3:4b",
            "messages": [{"role": "user", "content": "secret transcript words"}],
            "options": {"num_ctx": 4096, "num_predict": 768},
        }
        result = {"prompt_eval_count": 3500, "eval_count": 300, "total_duration": 12_500_000_000}
        with TemporaryDirectory() as folder, patch.object(clip_engine, "APP_DIR", Path(folder)):
            clip_engine._log_ollama_usage("pass1 chunk 1/3", payload, result)
            line = (Path(folder) / clip_engine.OLLAMA_USAGE_LOG).read_text(encoding="utf-8")
        record = json.loads(line)
        self.assertEqual(record["prompt_tokens"], 3500)
        self.assertEqual(record["headroom_tokens"], 4096 - 3500 - 768)
        self.assertTrue(record["near_limit"])
        self.assertEqual(record["seconds"], 12.5)
        self.assertFalse(record["likely_truncated"])
        self.assertNotIn("secret", line)

    def test_prompt_cut_by_ollama_is_flagged(self):
        # Measured on a saved project: a 10,705-character prompt came back as
        # 2,050 tokens because Ollama cut it to about half of num_ctx 4096.
        payload = {
            "model": "qwen3:4b",
            "messages": [{"role": "user", "content": "x" * 10705}],
            "options": {"num_ctx": 4096, "num_predict": 768},
        }
        with TemporaryDirectory() as folder, patch.object(clip_engine, "APP_DIR", Path(folder)):
            clip_engine._log_ollama_usage("pass1", payload, {"prompt_eval_count": 2050})
            clip_engine._log_ollama_usage(
                "pass1",
                dict(payload, messages=[{"content": "x" * 6400}]),
                {"prompt_eval_count": 2046},
            )
            lines = (Path(folder) / clip_engine.OLLAMA_USAGE_LOG).read_text(encoding="utf-8")
        cut, whole = (json.loads(line) for line in lines.splitlines())
        self.assertTrue(cut["likely_truncated"])
        self.assertFalse(whole["likely_truncated"])


class AudioPauseDetectionTests(unittest.TestCase):
    def test_silences_are_parsed_with_a_threshold_relative_to_loudness(self):
        calls = []

        class Done:
            def __init__(self, stderr):
                self.stderr = stderr

        def fake_run(command, **_kwargs):
            calls.append(command)
            if "volumedetect" in command:
                return Done("[Parsed_volumedetect_0] mean_volume: -28.4 dB\nmax_volume: -5.6 dB")
            return Done(
                "[silencedetect] silence_start: 12.5\n"
                "[silencedetect] silence_end: 13.3 | silence_duration: 0.8\n"
                "[silencedetect] silence_start: 40\n"
                "[silencedetect] silence_end: 40.3 | silence_duration: 0.3\n"
            )

        with TemporaryDirectory() as folder:
            media = Path(folder) / "source.mkv"
            media.write_bytes(b"x")
            with patch.object(clip_engine.subprocess, "run", side_effect=fake_run):
                pauses = clip_engine.detect_audio_pauses(media)
        self.assertEqual(pauses, [(12.5, 13.3), (40.0, 40.3)])
        # 12 dB below the -28.4 dB average.
        self.assertIn("silencedetect=noise=-40.4dB:d=0.25", calls[1])

    def test_failures_fall_back_to_word_timings(self):
        with TemporaryDirectory() as folder:
            media = Path(folder) / "source.mkv"
            media.write_bytes(b"x")
            with patch.object(clip_engine.subprocess, "run", side_effect=OSError("no ffmpeg")):
                self.assertEqual(clip_engine.detect_audio_pauses(media), [])
        self.assertEqual(clip_engine.detect_audio_pauses(Path(folder) / "missing.mkv"), [])


class SettingsTests(unittest.TestCase):
    def test_settings_are_saved_and_removed_keys_are_ignored(self):
        with TemporaryDirectory() as folder:
            path = Path(folder) / "settings.json"
            with (
                patch.object(settings, "SETTINGS_PATH", path),
                patch.object(settings, "APP_DIR", Path(folder)),
            ):
                # Every transcription-page option starts checked.
                self.assertTrue(settings.random_caption_styles_enabled())
                # Files from the removed model picker and the removed caption
                # cleanup option (2.8.20) are still read safely.
                path.write_text(
                    '{"local_model": "old-model", "caption_cleanup": true}', encoding="utf-8"
                )
                self.assertTrue(settings.random_caption_styles_enabled())
                # Unchecking is remembered; removed keys are not written back.
                settings.save_settings(
                    random_caption_styles=False, caption_cleanup=True, local_model="old-model"
                )
                self.assertEqual(
                    json.loads(path.read_text(encoding="utf-8")),
                    {
                        "random_caption_styles": False,
                        "key_line_zooms": True,
                        "shorter_pauses": True,
                        "clean_endings": True,
                        "strong_openings": True,
                        "slow_zooms": True,
                        "auto_nasheed": True,
                        "nasheed_volume": 50,
                        "theme": "dark",
                        "connection_checks": {},
                        "job_levels": {},
                        "job_backups": {},
                        "spend_limit_usd": 0.0,
                    },
                )
                self.assertFalse(settings.random_caption_styles_enabled())
                path.write_text("{broken", encoding="utf-8")
                self.assertTrue(settings.random_caption_styles_enabled())


if __name__ == "__main__":
    unittest.main()
