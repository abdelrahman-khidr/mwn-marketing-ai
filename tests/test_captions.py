"""Caption grouping and libass rendering."""

import types
import unittest
from pathlib import Path
from unittest.mock import patch

from mwn_app import clip_engine
from mwn_app.utilities import caption_cues, caption_cues_for_range, limit_cue_words


class CueLimitTests(unittest.TestCase):
    def test_short_cues_are_kept_exactly_and_not_regrouped(self):
        # Previously regrouping produced "فوقفت أنتظرهما حتى بزغ الفجر the Prophet".
        cues = [
            {"start": 0.0, "end": 2.4, "text": "So I stood there waiting until"},
            {"start": 2.5, "end": 4.9, "text": "قال فوقفت أنتظرهما حتى بزغ الفجر"},
            {"start": 5.0, "end": 7.4, "text": "the Prophet ﷺ said in his hadith"},
        ]
        self.assertEqual([c["text"] for c in limit_cue_words(cues)], [c["text"] for c in cues])

    def test_only_an_overlong_cue_is_split_within_itself(self):
        cues = [
            {"start": 0.0, "end": 9.0, "text": "one two three four five six seven eight nine"},
            {"start": 9.0, "end": 10.0, "text": "next cue"},
        ]
        result = limit_cue_words(cues)
        self.assertEqual(" ".join(c["text"] for c in result[:-1]), cues[0]["text"])
        self.assertTrue(all(len(c["text"].split()) <= 7 for c in result))
        self.assertEqual(result[-1]["text"], "next cue")
        self.assertLessEqual(result[-2]["end"], 9.0 + 1e-6)


class ScriptSplitTests(unittest.TestCase):
    def test_new_captions_never_mix_arabic_and_latin_writing(self):
        segments = [
            {
                "start": 0.0,
                "end": 4.0,
                "text": "",
                "words": [
                    {"start": 0.0, "end": 0.5, "text": " يا"},
                    {"start": 0.5, "end": 1.0, "text": " رب"},
                    {"start": 1.0, "end": 1.5, "text": " اسألك"},
                    {"start": 1.5, "end": 2.0, "text": " it's"},
                    {"start": 2.0, "end": 2.5, "text": " permissible"},
                    {"start": 2.5, "end": 3.0, "text": " ﷺ"},
                ],
            }
        ]
        texts = [cue["text"] for cue in caption_cues(segments)]
        self.assertEqual(texts, ["يا رب اسألك", "it's permissible ﷺ"])


class CaptionReviewFlagTests(unittest.TestCase):
    """No AI caption cleanup (removed in 2.8.20): Whisper's text is kept."""

    cues = [
        {"start": 0.0, "end": 1.0, "text": "and i want to share"},
        {"start": 1.0, "end": 2.0, "text": "قال رسول الله"},
        {"start": 2.0, "end": 3.0, "text": "as the Prophet said in the hadith"},
    ]

    def test_text_is_kept_and_no_model_is_called(self):
        with (
            patch.object(clip_engine, "_ollama_chat_json") as local,
            patch.object(clip_engine, "_request_openai_post") as openai,
        ):
            optimized, review = clip_engine._optimize_caption_entries(self.cues)
        local.assert_not_called()
        openai.assert_not_called()
        self.assertEqual([c["text"] for c in optimized], [c["text"] for c in self.cues])
        # Arabic and religious wording is still flagged for a person to check.
        self.assertEqual(review, [2, 3])

    def test_editor_re_transcribe_splits_and_flags_without_a_model(self):
        srt = (
            "1\n00:00:00,000 --> 00:00:04,000\none two three four five six seven eight nine\n\n"
            "2\n00:00:04,000 --> 00:00:05,000\nقال رسول الله\n"
        )
        with patch.object(clip_engine, "_ollama_chat_json") as local:
            text, review = clip_engine.optimize_caption_srt(srt)
        local.assert_not_called()
        self.assertIn("one two three", text)
        self.assertEqual(review, [len([b for b in text.strip().split("\n\n")])])

    def test_the_option_is_gone(self):
        from mwn_app import settings

        self.assertFalse(hasattr(settings, "caption_cleanup_enabled"))
        self.assertNotIn("caption_cleanup", settings.DEFAULTS)
        source = (Path(clip_engine.__file__).parent / "ui.py").read_text(encoding="utf-8")
        self.assertNotIn("AI caption cleanup", source)
        self.assertNotIn("Re-transcribe & optimize", source)


class PhraseStartTests(unittest.TestCase):
    @staticmethod
    def _segment(start, text):
        words = text.split()
        return {
            "start": start,
            "end": start + len(words) * 0.3,
            "text": text,
            "words": [
                {"start": start + i * 0.3, "end": start + (i + 1) * 0.3, "text": " " + word}
                for i, word in enumerate(words)
            ],
        }

    def test_each_whisper_phrase_starts_a_new_caption(self):
        # Real clip: captions read "They're more alive than most Than I".
        segments = [
            self._segment(0.0, "They're more alive than most"),
            self._segment(1.5, "Than I will ever be"),
            self._segment(3.0, "You carry their names"),
        ]
        texts = [cue["text"] for cue in caption_cues(segments)]
        self.assertEqual(
            texts, ["They're more alive than most", "Than I will ever be", "You carry their names"]
        )

    def test_long_phrase_is_split_evenly(self):
        # Nine words: two balanced captions (4 + 5 or 5 + 4), never 7 + 2.
        segments = [self._segment(0.0, "They're more alive now than I will ever be")]
        texts = [cue["text"] for cue in caption_cues(segments, max_seconds=99)]
        self.assertEqual(len(texts), 2)
        self.assertEqual(sorted(len(text.split()) for text in texts), [4, 5])
        self.assertEqual(" ".join(texts), "They're more alive now than I will ever be")

    def test_long_phrase_breaks_after_a_comma(self):
        segments = [
            self._segment(0.0, "It's a long hadith, so I'll tell the story, and I won't repeat it")
        ]
        texts = [cue["text"] for cue in caption_cues(segments, max_seconds=99)]
        self.assertTrue(all(len(text.split()) <= 7 for text in texts))
        self.assertTrue(texts[0].endswith(","), texts)

    def test_whisper_fragments_of_one_phrase_join_into_one_caption(self):
        # Real clip: "and unless I can break" | "them down into little pieces,"
        # were separate Whisper segments shown for about a second each.
        segments = [
            self._segment(0.0, "there's a lot"),
            self._segment(0.9, "to learn from them,"),
        ]
        texts = [cue["text"] for cue in caption_cues(segments)]
        self.assertEqual(texts, ["there's a lot to learn from them,"])

    def test_short_captions_stay_on_screen_for_a_second_when_possible(self):
        segments = [
            self._segment(0.0, "Yes."),
            self._segment(3.0, "Then we walked home together that night."),
        ]
        cues = caption_cues(segments)
        self.assertGreaterEqual(cues[0]["end"] - cues[0]["start"], 1.0)
        self.assertLessEqual(cues[0]["end"], cues[1]["start"])

    def test_clip_captions_never_run_past_the_clip_end(self):
        segments = [self._segment(0.0, "Yes.")]
        cues = caption_cues_for_range(segments, 0.0, 0.5)
        self.assertLessEqual(cues[-1]["end"], 0.5)


class LibassRenderTests(unittest.TestCase):
    def test_libass_renders_all_cues_from_one_ass_file(self):
        captured = {}

        class SucceedingProcess:
            def __init__(self, args, cwd=None, **_kwargs):
                captured["args"] = args
                captured["ass"] = (Path(cwd) / clip_engine.CAPTION_ASS_NAME).read_text(
                    encoding="utf-8"
                )
                self.stdout = iter(())
                self.returncode = 0

            def poll(self):
                return 0

        entries = [
            {"start": 10.0, "end": 12.0, "text": "the Prophet ﷺ said"},
            {"start": 12.0, "end": 14.0, "text": "قال فوقفت {tag} حتى"},
        ]
        with (
            # Classic style: this test checks plain cue text and timing.
            patch.object(clip_engine, "random_caption_styles_enabled", lambda: False),
            patch.object(clip_engine, "_ffmpeg_has_libass", lambda _ffmpeg: True),
            patch.object(clip_engine, "_has_working_nvenc", lambda _ffmpeg: False),
            patch.object(clip_engine, "_write_clip_srt", lambda *_a: None),
            patch.object(clip_engine.subprocess, "Popen", SucceedingProcess),
            patch.object(
                clip_engine.subprocess, "run", lambda *_a, **_k: types.SimpleNamespace(returncode=1)
            ),
        ):
            clip_engine._render_one(
                "ffmpeg",
                Path("source.mkv"),
                {"start": 10.0, "end": 20.0},
                entries,
                Path("out.mp4"),
                Path("poster.png"),
                Path("out.srt"),
                "en",
                speaker_x=0.5,
            )

        args = captured["args"]
        self.assertEqual(args.count("-i"), 1)  # no per-cue image inputs
        graph = args[args.index("-filter_complex") + 1]
        self.assertIn("subtitles=captions.ass", graph)
        ass = captured["ass"]
        self.assertIn("PlayResY: 1920", ass)
        self.assertIn("0:00:00.00,0:00:02.00", ass)  # clip-relative timing
        # Line breaks are fixed in the event text (\N) since 2.9.3.
        flat = ass.replace("\\N", " ")
        self.assertIn("the Prophet ﷺ said", flat)
        self.assertIn("قال فوقفت (tag) حتى", flat)  # braces cannot become ASS tags


if __name__ == "__main__":
    unittest.main()
