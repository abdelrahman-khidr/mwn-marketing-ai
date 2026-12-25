"""'Allow longer clips' means up to 120 seconds everywhere (90 until 2.8.15)."""

import unittest
from pathlib import Path
from unittest.mock import patch

from mwn_app import clip_engine, config


class ClipLengthTests(unittest.TestCase):
    def test_limits(self):
        self.assertEqual((config.CLIP_SECONDS, config.LONG_CLIP_SECONDS), (60, 120))
        self.assertEqual(clip_engine.clip_length_limit(False), 60)
        self.assertEqual(clip_engine.clip_length_limit(True), 120)

    def test_analysis_gets_the_longer_limit(self):
        entries = [{"start": 0.0, "end": 4.0, "text": "Patience."}]
        with patch.object(clip_engine, "_two_pass_highlight_scores", return_value=[]) as analyse:
            clip_engine._choose_windows(entries, True)
            clip_engine._choose_windows(entries, False)
        self.assertEqual([call.args[1] for call in analyse.call_args_list], [120, 60])

    def test_no_screen_or_dialog_still_says_90_seconds(self):
        # The Create page option and the Create/Redo clips dialog read the
        # limit from config.LONG_CLIP_SECONDS.
        source = (Path(clip_engine.__file__).parent / "ui.py").read_text(encoding="utf-8")
        self.assertNotIn("90 sec", source)
        self.assertIn("Longer clips (up to {LONG_CLIP_SECONDS} sec)", source)
        self.assertIn("Longer clips (up to {LONG_CLIP_SECONDS} sec)", source)


if __name__ == "__main__":
    unittest.main()
