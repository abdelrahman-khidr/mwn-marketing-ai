"""What runs what, backups, the shared ChatGPT request and spending. No network."""

import io
import json
import os
import tempfile
import threading
import time
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

from mwn_app import (
    chatgpt,
    clip_engine,
    config,
    cover_generator,
    jobs,
    openai_usage,
    settings,
    spending,
)

SCHEMA = {"type": "object"}


class Case(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.web = mock.Mock(side_effect=AssertionError("network used"))
        for patch in (
            mock.patch.dict(os.environ, {"OPENAI_API_KEY": "sk-test-secret"}),
            mock.patch.object(settings, "SETTINGS_PATH", self.folder / "settings.json"),
            mock.patch.object(openai_usage, "APP_DIR", self.folder),
            mock.patch("urllib.request.urlopen", self.web),
        ):
            patch.start()
            self.addCleanup(patch.stop)

    def answers(self, *items):
        """Each request takes the next item: a dict is the API's answer."""

        def reply(item):
            if isinstance(item, Exception):
                return item
            response = mock.MagicMock()
            response.__enter__.return_value.read.return_value = json.dumps(item).encode()
            return response

        self.web.side_effect = [reply(item) for item in items]

    def sent(self, index=-1):
        return json.loads(self.web.call_args_list[index].args[0].data)

    @staticmethod
    def done(answer, **more):
        return {
            "status": "completed",
            "output_text": json.dumps(answer),
            "usage": {"input_tokens": 1000, "output_tokens": 100, "total_tokens": 1100},
            **more,
        }

    @staticmethod
    def http(status, **error):
        body = io.BytesIO(json.dumps({"error": error}).encode())
        return urllib.error.HTTPError("https://x", status, "no", {}, body)


class ChoiceTests(Case):
    def test_defaults_are_what_the_app_used_before(self):
        expected = {
            "transcribe": "",
            "clips": config.OPENAI_RESPONSE_MODEL,
            "posts": config.OPENAI_RESPONSE_MODEL,
            "covers": config.OPENAI_RESPONSE_MODEL,
        }
        self.assertEqual({item.id: jobs.model(item.id) for item in jobs.JOBS}, expected)
        for item in jobs.JOBS:
            self.assertIn(item.default, item.levels)
            for name in item.levels:
                self.assertTrue(jobs.level_label(item.id, name))
                if name in jobs.MODELS:
                    self.assertIsNotNone(jobs.price(jobs.MODELS[name]))
                    self.assertGreater(jobs.usual_usd(item.id, name), 0)

    def test_every_model_can_be_chosen_with_its_price(self):
        for item in jobs.JOBS[1:]:
            names = [jobs.MODELS[level] for level in item.levels if level != "pc"]
            self.assertEqual(sorted(names), sorted(jobs.PRICES), item.id)  # each once
            labels = [jobs.level_label(item.id, level) for level in item.levels]
            self.assertEqual(len(set(labels)), len(labels))
        self.assertEqual(jobs.level_label("clips", "gpt-5.4-mini"), "GPT-5.4 Mini · $0.04 a talk")
        self.assertIn("GPT-6.2 Sol (balanced) · 0.34¢", jobs.level_label("posts", "balanced"))
        jobs.set_level("posts", "gpt-5.6-luna")
        self.assertEqual(jobs.model("posts"), "gpt-5.6-luna")
        self.assertEqual(jobs.other_level("posts"), "balanced")
        self.assertEqual(jobs.model("covers"), config.OPENAI_RESPONSE_MODEL)

    def test_small_amounts(self):
        self.assertEqual([jobs.amount(x) for x in (0.0834, 0.0034, 0.00001)], ["$0.08", "0.34¢", "under 0.01¢"])
        self.assertEqual([jobs.money(x) for x in (0.0834, 0.00001)], ["about $0.08", "under 0.01¢"])

    def test_no_paid_backup_runs_by_itself(self):
        for item in jobs.JOBS:
            if item.backups:
                self.assertIn(jobs.backup(item.id), ("ask", "pc"), item.id)
        self.assertEqual(jobs.backup("clips"), "pc")  # free

    def test_choices_are_saved_and_wrong_ones_ignored(self):
        jobs.set_level("posts", "low")
        jobs.set_backup("posts", "off")
        jobs.set_level("clips", "pc")
        self.assertEqual(jobs.model("posts"), config.OPENAI_LOW_MODEL)
        self.assertEqual(jobs.backup("posts"), "off")
        self.assertEqual(jobs.model("covers"), config.OPENAI_RESPONSE_MODEL)
        self.assertFalse(jobs.uses_chatgpt("clips"))
        with self.assertRaises(ValueError):
            jobs.set_level("posts", "pc")
        settings.save_settings(job_levels={"posts": "gone"}, job_backups=["broken"])
        self.assertEqual(jobs.level("posts"), "balanced")
        self.assertEqual(jobs.backup("posts"), "ask")

    def test_a_backup_is_tried_in_its_own_thread_only(self):
        self.assertEqual(jobs.other_level("posts"), "low")
        with jobs.trying("posts", "low"):  # the cheapest failed
            self.assertEqual(jobs.other_level("posts"), "balanced")
        self.assertEqual(jobs.other_level("transcribe"), "")
        seen = []
        with jobs.trying("posts", "low"):
            other = threading.Thread(target=lambda: seen.append(jobs.level("posts")))
            other.start()
            other.join()
            self.assertEqual((jobs.level("posts"), jobs.level("covers")), ("low", "balanced"))
        self.assertEqual((seen, jobs.level("posts")), (["balanced"], "balanced"))


class RequestTests(Case):
    def ask(self, job="posts"):
        return chatgpt.request(job, "hello", SCHEMA, "clip_social_post", 100)

    def test_every_job_asks_the_chosen_model_once(self):
        jobs.set_level("covers", "low")
        self.answers(
            self.done({"theme": "Trust in God", "headline": "Trust Him"}),
            self.done({"a": 1}),
        )
        *_rest, model, _theme = cover_generator._make_cover_brief("Trust in God. " * 5)
        self.assertEqual((model, self.sent()["model"]), (config.OPENAI_LOW_MODEL,) * 2)
        clip_engine._request_openai_post([], SCHEMA)
        self.assertEqual(self.sent()["model"], config.OPENAI_RESPONSE_MODEL)
        self.assertEqual(self.web.call_count, 2)
        for index in range(2):
            self.assertIs(self.sent(index)["store"], False)

    def test_failures_are_plain_never_repeated_and_say_whether_a_backup_helps(self):
        for failure, text, helps in (
            (self.http(401, message="Incorrect key sk-test-secret"), "Change it under", False),
            (self.http(429, code="insufficient_quota"), "no credit left", False),
            (self.http(429, message="slow down"), "busy", True),
            (self.http(500), "HTTP 500", True),
            (self.http(404, message="model not found"), "model not found", True),
            (urllib.error.URLError("no route"), "internet connection", False),
            (TimeoutError("timed out"), "may already have been charged", True),
            (self.done({}, status="incomplete"), "did not finish", True),
            (self.done({}, output_text="[1]"), "could not be read", True),
        ):
            with self.subTest(text=text):
                self.web.reset_mock()
                self.answers(failure)
                with self.assertRaises(chatgpt.ChatGPTError) as caught:
                    self.ask()
                self.assertIn(text, str(caught.exception))
                self.assertNotIn("sk-test-secret", str(caught.exception))
                self.assertEqual(caught.exception.another_model_may_help, helps)
                self.assertEqual(self.web.call_count, 1)

    def test_an_answer_with_words_around_it_is_read(self):
        self.answers(self.done({}, output_text='Here: {"a": 1}.'))
        self.assertEqual(self.ask(), {"a": 1})

    def test_without_a_key_nothing_is_sent(self):
        with mock.patch.dict(os.environ, {"OPENAI_API_KEY": ""}):
            with self.assertRaisesRegex(chatgpt.ChatGPTError, "under Setup"):
                self.ask()
        self.web.assert_not_called()


class ClipBackupTests(Case):
    ENTRIES = [{"unit_id": 0, "start": 0.0, "end": 30.0, "text": "A short talk about patience."}]

    def test_backup_off_stops_instead_of_using_this_pc(self):
        jobs.set_backup("clips", "off")
        self.answers(self.http(500))
        with mock.patch.object(clip_engine, "_ollama_chat_json") as local:
            with self.assertRaisesRegex(RuntimeError, "backup for choosing clips is off"):
                clip_engine._two_pass_highlight_scores(self.ENTRIES, 60)
            with mock.patch.dict(os.environ, {"OPENAI_API_KEY": ""}):
                with self.assertRaisesRegex(RuntimeError, "under Setup"):
                    clip_engine._two_pass_highlight_scores(self.ENTRIES, 60)
        local.assert_not_called()
        self.assertEqual(self.web.call_count, 1)

    def test_this_pc_never_asks_chatgpt(self):
        jobs.set_level("clips", "pc")
        with mock.patch.object(clip_engine, "_ollama_chat_json", return_value=({}, "qwen")):
            self.assertEqual(
                clip_engine._analysis_chat_json([], SCHEMA, ["qwen"], None, 1), ({}, "qwen")
            )
        self.web.assert_not_called()


class SpendingTests(Case):
    def log(self, *entries):
        with (self.folder / openai_usage.USAGE_LOG).open("a", encoding="utf-8") as log:
            for month, label, model, sent, cached, answered in entries:
                line = {
                    "time": f"{month}-05 10:00:00",
                    "label": label,
                    "model": model,
                    "input_tokens": sent,
                    "cached_input_tokens": cached,
                    "output_tokens": answered,
                }
                log.write(json.dumps(line) + "\n")
            log.write("broken line\n")

    def test_a_month_is_added_up_per_job(self):
        self.log(
            ("2026-12", "story_clips", config.OPENAI_RESPONSE_MODEL, 1_000_000, 500_000, 100_000),
            ("2026-12", "referent_check", config.OPENAI_RESPONSE_MODEL, 0, 0, 100_000),
            ("2026-12", "a_removed_feature", config.OPENAI_BEST_MODEL, 100_000, 0, 0),
            ("2026-12", "clip_social_post", "a-model-from-before", 10, 0, 10),
            ("2026-12", "clip_social_post", config.OPENAI_RESPONSE_MODEL, 0, 0, 0),
            ("2026-11", "story_clips", config.OPENAI_RESPONSE_MODEL, 1_000_000, 0, 0),
        )
        month = spending.month("2026-12")
        self.assertEqual(
            [(row.title, row.requests, round(row.usd, 4)) for row in month.rows],
            [("Choose clips", 2, 3.05), (spending.OTHER, 1, 0.8)],
        )
        self.assertAlmostEqual(month.usd, 3.85)
        self.assertEqual(month.unpriced, 1)
        self.assertEqual(spending.month("2026-10").rows, ())

    def test_the_limit(self):
        self.assertIsNone(spending.over_limit())
        for typed, saved in (("5", 5), ("$7.50", 7.5), ("2,5", 2.5), ("", 0)):
            self.assertEqual(spending.set_limit(typed), saved)
        for typed in ("five", "-1", "nan", "inf"):
            with self.subTest(typed), self.assertRaisesRegex(ValueError, "in dollars"):
                spending.set_limit(typed)
        spending.set_limit("0.05")
        self.assertIsNone(spending.over_limit())
        now = time.strftime("%Y-%m")
        self.log((now, "clip_social_post", config.OPENAI_RESPONSE_MODEL, 30_000, 0, 0))
        spent, limit = spending.over_limit()
        self.assertAlmostEqual(spent, 0.06)
        self.assertEqual(limit, 0.05)


if __name__ == "__main__":
    unittest.main()
