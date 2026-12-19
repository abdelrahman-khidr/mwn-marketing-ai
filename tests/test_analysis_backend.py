"""Clip analysis uses ChatGPT when OPENAI_API_KEY is set, else local Qwen."""

import json
import os
import unittest
from unittest.mock import patch

from mwn_app import clip_engine

SCHEMA = {"type": "object"}
MESSAGES = [{"role": "user", "content": "units"}]


class AnalysisBackendTests(unittest.TestCase):
    def test_key_set_uses_chatgpt(self):
        with (
            patch.dict(os.environ, {"OPENAI_API_KEY": "sk-test"}),
            patch.object(clip_engine, "_request_openai_post", return_value={"ok": 1}) as openai,
            patch.object(clip_engine, "_ollama_chat_json") as local,
        ):
            result, model = clip_engine._analysis_chat_json(
                MESSAGES, SCHEMA, None, None, 20, num_predict=768, label="pass1 chunk 1/3"
            )
        self.assertEqual(result, {"ok": 1})
        self.assertEqual(model, clip_engine.OPENAI_RESPONSE_MODEL)
        local.assert_not_called()
        kwargs = openai.call_args.kwargs
        self.assertEqual(kwargs["schema_name"], "pass1_chunk_1_3")
        self.assertGreaterEqual(kwargs["max_output_tokens"], 2000)

    def test_no_key_uses_local_model(self):
        with (
            patch.dict(os.environ, {"OPENAI_API_KEY": ""}),
            patch.object(clip_engine, "_request_openai_post") as openai,
            patch.object(clip_engine, "_ollama_chat_json", return_value=({"ok": 2}, "qwen")),
        ):
            result = clip_engine._analysis_chat_json(MESSAGES, SCHEMA, None, None, 20)
        self.assertEqual(result, ({"ok": 2}, "qwen"))
        openai.assert_not_called()

    def test_chatgpt_failure_falls_back_and_says_so(self):
        progress = []
        with (
            patch.dict(os.environ, {"OPENAI_API_KEY": "sk-test"}),
            patch.object(clip_engine, "_request_openai_post", side_effect=RuntimeError("HTTP 500")),
            patch.object(clip_engine, "_ollama_chat_json", return_value=({"ok": 3}, "qwen")),
        ):
            result = clip_engine._analysis_chat_json(
                MESSAGES, SCHEMA, None, lambda *args: progress.append(args), 72
            )
        self.assertEqual(result, ({"ok": 3}, "qwen"))
        self.assertIn("using the local model", progress[-1][2])

    def test_reason_cap_only_applies_to_local_scores(self):
        # Real ChatGPT reason for a clip it scored 81; the cap made it 55.
        reason = "Unclear servant setup; strong spousal influence payoff"
        self.assertEqual(clip_engine.adjusted_highlight_score(81, reason, {}), 55)
        self.assertEqual(clip_engine.adjusted_highlight_score(81, reason, {}, reason_cap=False), 81)
        # The unnamed-pronoun cap still applies to ChatGPT scores.
        self.assertEqual(
            clip_engine.adjusted_highlight_score(81, "", {}, "unresolved", reason_cap=False), 55
        )

    def test_ranking_asks_for_more_reasoning(self):
        with (
            patch.dict(os.environ, {"OPENAI_API_KEY": "sk-test"}),
            patch.object(clip_engine, "_request_openai_post", return_value={}) as openai,
        ):
            clip_engine._analysis_chat_json(
                MESSAGES, SCHEMA, None, None, 72, num_predict=512, reasoning_effort="medium"
            )
        self.assertEqual(openai.call_args.kwargs["reasoning_effort"], "medium")
        self.assertEqual(openai.call_args.kwargs["max_output_tokens"], 6000)

    def test_empty_cached_result_is_not_replayed(self):
        import tempfile
        from pathlib import Path

        entries = [
            {"start": i * 4.0, "end": i * 4.0 + 4.0, "text": f"Patience brings reward number {i}."}
            for i in range(10)
        ]
        calls = []

        def model(messages, schema, *args, **kwargs):
            calls.append(kwargs.get("label"))
            if str(kwargs.get("label")).startswith("pass1"):
                return {
                    "summary": "s",
                    "topics": [],
                    "candidates": [
                        {
                            "start_unit_id": 0,
                            "end_unit_id": 9,
                            "reason": "r",
                            "hook": "h",
                            "summary": "s",
                            "starts_cleanly": True,
                            "ends_cleanly": True,
                        }
                    ],
                }, "m"
            return {"ranked": [{"candidate_id": 1, "score": 10, "reason": "weak"}]}, "m"

        with tempfile.TemporaryDirectory() as folder:
            cache = Path(folder) / "t.highlights.json"
            with (
                patch.dict(os.environ, {"OPENAI_API_KEY": "sk-test"}),
                patch.object(clip_engine, "_analysis_chat_json", side_effect=model),
            ):
                self.assertEqual(clip_engine._two_pass_highlight_scores(entries, 60, cache), [])
                saved = json.loads(cache.read_text(encoding="utf-8"))
                self.assertEqual(saved["clips"], [])
                self.assertEqual(saved["considered"][0]["model_score"], 10)
                first_run = len(calls)
                clip_engine._two_pass_highlight_scores(entries, 60, cache)
        # The second run asked the model again instead of replaying "no clips".
        self.assertEqual(len(calls), first_run * 2)

    def test_referent_check_uses_the_same_switch(self):
        with (
            patch.dict(os.environ, {"OPENAI_API_KEY": "sk-test"}),
            patch.object(
                clip_engine, "_request_openai_post", return_value={"answer": "x"}
            ) as openai,
        ):
            ask = clip_engine._referent_model()
            self.assertEqual(ask(MESSAGES, SCHEMA), {"answer": "x"})
        openai.assert_called_once()


if __name__ == "__main__":
    unittest.main()
