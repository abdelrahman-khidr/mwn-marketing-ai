"""Re-rendering a clip keeps the portrait framing saved with it."""

import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest.mock import patch

from mwn_app import clip_engine


class RerenderFramingTests(unittest.TestCase):
    def test_rerender_reuses_saved_speaker_center(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            clip = {
                "path": str(root / "clip.mp4"),
                "start": 10,
                "end": 40,
                "srt": str(root / "clip.srt"),
                "speaker_center_x": 0.31,
            }
            fake_ffmpeg = types.SimpleNamespace(get_ffmpeg_exe=lambda: "ffmpeg")
            captured = {}

            def render(
                _ffmpeg,
                _video,
                window,
                *_args,
                speaker_x=None,
                caption_style_seed=None,
                cues_on_clip_time=False,
                avoid_style_seeds=(),
            ):
                captured["speaker_x"] = speaker_x
                # The clip's current look is avoided by the re-render (2.9.8).
                captured["avoid_style_seeds"] = list(avoid_style_seeds)
                captured["caption_style_seed"] = caption_style_seed
                # Edited cues are already on the clip's own timeline (2.9.0).
                captured["cues_on_clip_time"] = cues_on_clip_time
                # Like the real renderer, record the framing actually used.
                window["speaker_center_x"] = speaker_x
                return None

            with (
                patch.dict(sys.modules, {"imageio_ffmpeg": fake_ffmpeg}),
                patch.object(clip_engine, "read_srt", return_value=[]),
                patch.object(clip_engine, "_render_one", side_effect=render),
            ):
                clip_engine.rerender_clip("source.mp4", clip, "", progress_cb=None)

            self.assertEqual(captured["speaker_x"], 0.31)
            self.assertEqual(clip["speaker_center_x"], 0.31)
            # Re-rendering asks for a fresh caption style (None = draw a new one).
            self.assertIsNone(captured["caption_style_seed"])
            self.assertTrue(captured["cues_on_clip_time"])


class RerenderStyleChoiceTests(unittest.TestCase):
    """The Edit clip "New random caption style" checkbox (2.9.15)."""

    def _rerender(self, clip, new_style):
        fake_ffmpeg = types.SimpleNamespace(get_ffmpeg_exe=lambda: "ffmpeg")
        seeds = []

        def render(_ffmpeg, _video, window, *_args, caption_style_seed=None, **_kwargs):
            seeds.append(caption_style_seed)
            window["speaker_center_x"] = 0.5
            window["caption_style_seed"] = caption_style_seed or "drawn-by-setting"
            return None

        with (
            patch.dict(sys.modules, {"imageio_ffmpeg": fake_ffmpeg}),
            patch.object(clip_engine, "read_srt", return_value=[]),
            patch.object(clip_engine, "_render_one", side_effect=render),
        ):
            clip_engine.rerender_clip("source.mp4", clip, "", new_style=new_style)
        return seeds[0]

    def _clip(self, root, **extra):
        return {
            "path": str(root / "clip.mp4"),
            "start": 10,
            "end": 40,
            "srt": str(root / "clip.srt"),
            **extra,
        }

    def test_unchecked_keeps_the_current_look(self):
        with tempfile.TemporaryDirectory() as folder:
            clip = self._clip(
                Path(folder), caption_style_seed="p2-abc", caption_style_history=["p2-old", "p2-abc"]
            )
            self.assertEqual(self._rerender(clip, False), "p2-abc")
            self.assertEqual(clip["caption_style_seed"], "p2-abc")
            # The kept look is not added to the history a second time.
            self.assertEqual(clip["caption_style_history"], ["p2-old", "p2-abc"])

    def test_unchecked_on_an_old_clip_keeps_the_classic_look(self):
        with tempfile.TemporaryDirectory() as folder:
            seed = self._rerender(self._clip(Path(folder)), False)
            self.assertEqual(seed, clip_engine.caption_styles.CLASSIC_SEED)

    def test_checked_draws_a_new_look_whatever_the_setting(self):
        with tempfile.TemporaryDirectory() as folder:
            clip = self._clip(Path(folder), caption_style_seed="p2-abc")
            with patch.object(clip_engine, "random_caption_styles_enabled", return_value=False):
                seed = self._rerender(clip, True)
            self.assertTrue(seed and seed != "p2-abc")
            self.assertEqual(clip["caption_style_history"][-2:], ["p2-abc", seed])


if __name__ == "__main__":
    unittest.main()
