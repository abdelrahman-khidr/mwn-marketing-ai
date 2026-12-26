import json
import os
import re
import tempfile
import unittest
from unittest.mock import patch

from mwn_app.clip_engine import (
    _normalize_post_hashtags,
    _post_hook,
    _post_text,
    _request_openai_post,
    create_instagram_clips,
)
from mwn_app.config import OPENAI_RESPONSE_MODEL
from mwn_app.utilities import clean_post_text, post_error_message


class PostHookTests(unittest.TestCase):
    def test_hook_keeps_the_spoken_word_hook(self):
        # The clip title/hook is the speaker's own sentence; "hook" stays.
        hook = _post_hook("Don't let yourself off the hook.")
        self.assertIn("off the hook", hook)


class _FakeResponse:
    def __init__(self, payload):
        self.payload = json.dumps(payload).encode("utf-8")

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return None

    def read(self):
        return self.payload


class PostTextTests(unittest.TestCase):
    def test_each_clip_gets_its_own_caption_and_copy_includes_hashtags(self):
        transcripts = [
            (
                "Patience can change how we respond to disagreement. A steady character helps "
                "a community listen before it answers. Thoughtful words make room for mercy "
                "and understanding."
            ),
            (
                "Shared goals bring neighbors together even when they begin from different places. "
                "Cooperation grows through service, honest discussion, and a willingness to listen. "
                "Unity grows when people keep working toward what they share."
            ),
        ]
        responses = [
            {
                "caption": (
                    "Community, let's meet disagreement with patience. When we listen before "
                    "answering, we make room for mercy and understanding in our shared life."
                ),
                "hashtags": [
                    "Patience",
                    "Disagreement",
                    "Community",
                    "Mercy",
                    "Understanding",
                    "viral",
                    "patience",
                    "speaker",
                ],
            },
            {
                "caption": (
                    "Neighbors, let's keep our shared goals in view. Through service and honest "
                    "discussion, we can strengthen cooperation and keep building unity together."
                ),
                "hashtags": ["Unity", "Neighbors", "SharedGoals", "Service", "Cooperation"],
            },
        ]
        contexts = [
            "The clip focuses on disagreement and patience.",
            "The clip focuses on shared goals.",
        ]
        with (
            patch("mwn_app.clip_engine._request_openai_post", side_effect=responses) as request,
            patch.dict(os.environ, {"OPENAI_API_KEY": "sk-test"}),
        ):
            generated = [
                _post_text(
                    transcript,
                    "en",
                    video_title="Community talk",
                    clip_context=contexts[index],
                )[1]
                for index, transcript in enumerate(transcripts)
            ]

        self.assertEqual(request.call_count, 2)
        for index, call in enumerate(request.call_args_list):
            user_context = json.loads(call.args[0][1]["content"])
            self.assertEqual(user_context["transcript"], transcripts[index])
            self.assertEqual(user_context["clip_context"], contexts[index])
        self.assertNotEqual(generated[0], generated[1])
        instructions = request.call_args_list[0].args[0][0]["content"]
        # Written like a person (2.11.5): these asked for the AI-sounding pattern.
        for wanted in (
            "everyday words",
            "Make one point",
            "End on a statement",
            "never more than one",
            "Write two sentences",
            "never its topic",
            "naming the people in a story is fine",
            "Only when the transcript itself urges people to act",
            "Do not add a lesson or advice that the transcript does not give",
        ):
            self.assertIn(wanted, instructions)
        for gone in ("polished", "engaging opening", "apply together"):
            self.assertNotIn(gone, instructions)
        for kept in ("Never invent facts", "at most 700 characters", "Return 5-10 relevant"):
            self.assertIn(kept, instructions)
        self.assertIn(
            "Never use the exact word speaker", request.call_args_list[0].args[0][0]["content"]
        )
        for post in generated:
            copied_text = clean_post_text(post)
            caption, hashtags = copied_text.split("\n\n", 1)
            tags = re.findall(r"#[\w\u0600-\u06ff]+", hashtags)
            self.assertGreaterEqual(len(caption.split()), 10)
            self.assertGreaterEqual(len(tags), 5)
            self.assertLessEqual(len(tags), 10)
            self.assertEqual(len(tags), len({tag.casefold() for tag in tags}))
            self.assertNotIn("#viral", hashtags)
            self.assertNotRegex(copied_text, r"\bspeaker\b")
            self.assertEqual(copied_text, post)
        self.assertTrue(generated[0].startswith("Community,"))
        self.assertTrue(generated[1].startswith("Neighbors,"))

    def test_responses_api_request_uses_configured_model_and_structured_output(self):
        payload = {"status": "completed", "output_text": '{"caption":"ok","hashtags":[]}'}
        schema = {"type": "object", "properties": {"caption": {"type": "string"}}}
        with (
            patch.dict(os.environ, {"OPENAI_API_KEY": "sk-test"}),
            patch(
                "mwn_app.clip_engine.urllib.request.urlopen",
                return_value=_FakeResponse(payload),
            ) as urlopen,
        ):
            result = _request_openai_post([{"role": "user", "content": "transcript"}], schema)

        self.assertEqual(result, {"caption": "ok", "hashtags": []})
        request = urlopen.call_args.args[0]
        request_data = json.loads(request.data.decode("utf-8"))
        self.assertEqual(request_data["model"], OPENAI_RESPONSE_MODEL)
        self.assertEqual(request_data["text"]["format"]["type"], "json_schema")
        self.assertFalse(request_data["store"])
        self.assertEqual(request.get_header("Authorization"), "Bearer sk-test")

    def test_missing_key_and_api_failure_are_clear_errors_without_fallback(self):
        transcript = (
            "Patience matters when communities face difficult choices. Listening carefully helps "
            "neighbors understand each other. Shared goals can turn disagreement into cooperation."
        )
        with patch.dict(os.environ, {}, clear=True):
            with self.assertRaisesRegex(RuntimeError, "Connect it under Setup"):
                _post_text(transcript, "en")
        with patch(
            "mwn_app.clip_engine._request_openai_post",
            side_effect=RuntimeError("service unavailable"),
        ):
            with self.assertRaisesRegex(RuntimeError, "service unavailable"):
                _post_text(transcript, "en")

    def test_summary_that_mentions_speaker_is_rejected(self):
        response = {
            "caption": (
                "The speaker reminds the community to consider patience when disagreements arise. "
                "Listening together can build understanding and make room for mercy."
            ),
            "hashtags": ["Patience", "Community", "Disagreement", "Listening", "Mercy"],
        }
        with patch("mwn_app.clip_engine._request_openai_post", return_value=response):
            with self.assertRaisesRegex(RuntimeError, "checks twice"):
                _post_text(
                    "Patience helps a community listen through disagreement and show mercy.", "en"
                )

    def test_rejected_copy_is_retried_once_with_the_reason(self):
        transcript = (
            "Patience matters when communities face difficult choices. Listening carefully helps "
            "neighbors understand each other and show mercy."
        )
        tags = ["Patience", "Community", "Listening", "Neighbors", "Mercy"]
        single_sentence = {
            "caption": "Community, let's choose patience and careful listening with our neighbors",
            "hashtags": tags,
        }
        good = {
            "caption": (
                "Community, let's choose patience in difficult moments. Careful listening helps "
                "our neighbors feel understood and makes room for mercy."
            ),
            "hashtags": tags,
        }
        with patch(
            "mwn_app.clip_engine._request_openai_post", side_effect=[single_sentence, good]
        ) as request:
            _hook, post = _post_text(transcript, "en")

        self.assertEqual(request.call_count, 2)
        retry_messages = request.call_args_list[1].args[0]
        self.assertIn("single sentence", retry_messages[-1]["content"])
        self.assertTrue(post.startswith("Community, let's choose patience"))

    def test_generated_post_is_capped_at_700_characters(self):
        transcript = (
            "Patience matters when communities face difficult choices. Listening carefully helps "
            "neighbors understand each other and show mercy, choose kindness and gentle words."
        )
        tags = [
            "Patience",
            "Community",
            "Listening",
            "Neighbors",
            "Mercy",
            "Kindness",
            "GentleWords",
            "DifficultChoices",
        ]
        sentence = "Community, let's choose patience and careful listening with our neighbors. "
        # A caption that only fits once some hashtags are dropped.
        caption = (sentence * 9)[: 700 - 2 - len(" ".join("#" + t for t in tags[:5])) - 5]
        caption = caption.rsplit(".", 1)[0] + "."
        with patch(
            "mwn_app.clip_engine._request_openai_post",
            return_value={"caption": caption, "hashtags": tags},
        ):
            _hook, post = _post_text(transcript, "en")
        self.assertLessEqual(len(post), 700)
        self.assertGreaterEqual(len(re.findall(r"#\w+", post)), 5)

        too_long = {"caption": sentence * 12, "hashtags": tags}
        good = {"caption": sentence * 2, "hashtags": tags}
        with patch(
            "mwn_app.clip_engine._request_openai_post", side_effect=[too_long, good]
        ) as request:
            _hook, post = _post_text(transcript, "en")
        self.assertEqual(request.call_count, 2)
        self.assertIn("700", request.call_args_list[1].args[0][-1]["content"])
        self.assertLessEqual(len(post), 700)

    def test_copy_failing_twice_reports_the_specific_check(self):
        response = {
            "caption": "Short note. Too short.",
            "hashtags": ["Patience", "Community", "Listening", "Neighbors", "Mercy"],
        }
        with patch("mwn_app.clip_engine._request_openai_post", return_value=response) as request:
            with self.assertRaisesRegex(RuntimeError, r"checks twice.*characters long"):
                _post_text("Patience helps neighbors listen and show mercy.", "en")
        self.assertEqual(request.call_count, 2)

    def test_unvoweled_arabic_hashtags_match_a_voweled_transcript(self):
        # Whisper writes recited Arabic with full vowel marks; hashtags don't use them.
        transcript = (
            "قَدَّمُ عَبْدَ الرَّحْمَانِ بْنَ عَوْفٍ يصلي لهم في غزوة تابوك "
            "the Sahabi described how the companions prayed together in the army"
        )
        tags = _normalize_post_hashtags(
            ["#عبدالرحمن_بن_عوف", "#غزوة_تبوك", "#Sahaba", "#Prayer", "#Companions"],
            transcript,
        )
        self.assertIn("#عبدالرحمن_بن_عوف", tags)
        self.assertIn("#غزوة_تبوك", tags)
        self.assertIn("#Sahaba", tags)
        self.assertIn("#Prayer", tags)

    def test_post_error_card_text_has_one_hint_and_whole_words(self):
        # An error that already says how to try again gets no second hint.
        own_hint = post_error_message(
            "ChatGPT's post text did not pass the checks twice: the caption was "
            "a single sentence. To try again: More, then Write post text."
        )
        self.assertEqual(own_hint.lower().count("try again"), 1)
        self.assertTrue(own_hint.endswith("Write post text."))
        # A long error is shortened at a word boundary, then gets exactly one hint.
        long_error = post_error_message("network detail " * 40)
        body = long_error.removesuffix(" To try again: More, then Write post text.")
        self.assertNotEqual(body, long_error)
        self.assertTrue(body.endswith("detail…"))
        self.assertEqual(long_error.lower().count("try again"), 1)

    def test_rendering_clips_writes_no_post_text(self):
        """2.9.6: post text is made only when the user presses "Post text"."""
        transcripts = [
            "Patience changes difficult conversations. Listening creates space for mercy.",
            "Shared goals help neighbors cooperate. Service strengthens community unity.",
        ]
        entries = [{"start": 0, "end": 100, "text": "Full transcript for both clips."}]
        windows = [
            {
                "start": index * 40,
                "end": index * 40 + 30,
                "duration": 30,
                "score": 90,
                "speaker_center_x": 0.5,
                "text": transcript,
                "reason": "clip context",
                "caption_review": [],
            }
            for index, transcript in enumerate(transcripts)
        ]
        events = []

        def render(*args, **_kwargs):
            events.append("render")
            return None

        def generate(text, *_args, **_kwargs):
            events.append("post")
            return text, "should never be requested"

        with tempfile.TemporaryDirectory() as temporary:
            with (
                patch("imageio_ffmpeg.get_ffmpeg_exe", return_value="ffmpeg"),
                patch("mwn_app.clip_engine.read_srt", return_value=entries),
                patch("mwn_app.clip_engine._choose_windows", return_value=windows),
                patch(
                    "mwn_app.clip_engine._optimize_caption_entries",
                    side_effect=lambda cues, _progress=None: (cues, []),
                ),
                patch("mwn_app.clip_engine._render_one", side_effect=render),
                patch("mwn_app.clip_engine._post_text", side_effect=generate),
            ):
                result = create_instagram_clips(
                    "source.mp4", "transcript.srt", temporary, "Talk", "video-id"
                )

        self.assertEqual(events, ["render", "render"])
        self.assertEqual(len(result["clips"]), 2)
        for clip in result["clips"]:
            self.assertEqual(clip["post_text"], "")
            self.assertEqual(clip["post_text_error"], "")
        self.assertEqual(result["post_text_errors"], [])


if __name__ == "__main__":
    unittest.main()
