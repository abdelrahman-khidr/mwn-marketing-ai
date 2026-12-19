import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image

from mwn_app import cover_generator


class CoverCustomTextTests(unittest.TestCase):
    """Custom cover text is used as-is; ChatGPT writes a title only when it is empty."""

    def _run(self, custom_text, brief=None):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            source = project / "source.mp4"
            source.write_bytes(b"")
            clip = {
                "source_video": str(source),
                "path": str(project / "Instagram Reel 01.mp4"),
                "start": 0,
                "end": 30,
                "post_text": "A long enough clip transcript for the cover title.",
            }
            frame = Image.new("RGB", (1080, 1920))
            captured = {}

            def fake_compose(frame, focus, headline, *args, **kwargs):
                captured["headline"] = headline
                return Image.new("RGB", (8, 8))

            with patch.object(
                cover_generator,
                "_extract_best_frame",
                return_value=(frame, (0.5, 0.4), True, {}, 1.0),
            ), patch.object(
                cover_generator, "_make_cover_brief", side_effect=brief
            ) as make_brief, patch.object(
                cover_generator, "_compose", side_effect=fake_compose
            ), patch.object(
                cover_generator, "_logo", return_value=Image.new("RGBA", (4, 4))
            ), patch.dict(os.environ, {"OPENAI_API_KEY": ""}):
                result = cover_generator.generate_reel_cover(
                    clip, project_dir=project, custom_text=custom_text
                )
                saved = json.loads(
                    (Path(result["output_dir"]) / "cover.json").read_text(encoding="utf-8")
                )
            return captured["headline"], make_brief, saved

    def test_custom_text_is_used_exactly_without_chatgpt(self):
        headline, make_brief, saved = self._run("  Trust   In Allah  ")
        self.assertEqual(headline, "Trust In Allah")
        make_brief.assert_not_called()
        self.assertEqual(saved["custom_text"], "Trust In Allah")

    def test_empty_text_lets_chatgpt_write_the_title(self):
        def brief(*args, **kwargs):
            return "AI Title Here", "reflective", "model", "a theme"

        with patch.object(cover_generator, "_openai_api_key", return_value="test-placeholder"):
            headline, make_brief, saved = self._run("   ", brief=brief)
        self.assertEqual(headline, "AI Title Here")
        make_brief.assert_called_once()
        self.assertEqual(saved["custom_text"], "")


if __name__ == "__main__":
    unittest.main()
