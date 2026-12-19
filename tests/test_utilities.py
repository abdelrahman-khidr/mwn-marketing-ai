import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from mwn_app.utilities import (
    _rebase_project_path,
    caption_cues,
    clean_post_text,
    post_text_preview,
    safe_name,
    save_clip_post_text,
)


class UtilityTests(unittest.TestCase):
    def test_safe_name_removes_windows_path_characters(self):
        self.assertEqual(safe_name('Talk: "Faith" / Hope?'), "Talk Faith  Hope")

    def test_rebase_project_path_relocates_absolute_saved_path(self):
        old = Path(r"C:\Old\MWN AI Project\projects\talk")
        new = Path(r"D:\Portable\MWN AI Project\projects\talk")
        saved = old / "clips" / "reel.mp4"
        self.assertEqual(_rebase_project_path(saved, old, new), str(new / "clips" / "reel.mp4"))

    def test_clean_post_text_removes_internal_hook_markers(self):
        self.assertEqual(clean_post_text("Hook: One useful idea\n\n#hook"), "One useful idea")

    def test_clean_post_text_keeps_the_ordinary_word_hook(self):
        # Audit F10: only the label and #hook are internal markers.
        self.assertEqual(
            clean_post_text("Don't let yourself off the hook.\n\n#Hook #hooked #Faith"),
            "Don't let yourself off the hook.\n\n#hooked #Faith",
        )
        self.assertEqual(clean_post_text("Hook: Fish take the hook"), "Fish take the hook")
        self.assertEqual(clean_post_text("الخطاف: فكرة مفيدة"), "فكرة مفيدة")

    def test_post_preview_keeps_hashtags_visible_with_caption(self):
        preview = post_text_preview(
            "A useful caption explains the idea in a little more detail.\n\n"
            "#Patience #Community #Learning #Faith #Mercy"
        )
        self.assertTrue(preview.startswith("A useful caption"))
        self.assertIn("#Patience", preview)
        self.assertIn("#Community", preview)

    def test_post_preview_keeps_every_edited_paragraph(self):
        preview = post_text_preview(
            "First paragraph.\n\nSecond paragraph the user added.\n\nThird one.\n\n#Faith #Mercy"
        )
        self.assertEqual(
            preview,
            "First paragraph.\n\nSecond paragraph the user added.\n\nThird one.\n#Faith #Mercy",
        )
        # Without a hashtag-only last paragraph, nothing is dropped.
        self.assertEqual(post_text_preview("One.\n\nTwo #inline tag."), "One.\n\nTwo #inline tag.")

    def test_save_clip_post_text_persists_caption_and_hashtags(self):
        with TemporaryDirectory() as temporary:
            project_dir = Path(temporary)
            clip_path = project_dir / "clips" / "reel.mp4"
            manifest_path = project_dir / "project.json"
            manifest_path.write_text(
                json.dumps(
                    {
                        "clips": [
                            {
                                "path": str(clip_path),
                                "post_text": "old copy",
                                "post_text_error": "old generation failure",
                            }
                        ]
                    }
                ),
                encoding="utf-8",
            )

            saved = save_clip_post_text(
                project_dir,
                clip_path,
                "A useful caption with context.\n\n#Patience #Community #Learning #Faith #Mercy",
            )

            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            self.assertEqual(manifest["clips"][0]["post_text"], saved)
            self.assertNotIn("post_text_error", manifest["clips"][0])
            self.assertIn("#Patience", saved)
            self.assertIn("A useful caption", saved)

    def test_regrouping_existing_cues_keeps_spaces_between_cues(self):
        # Clip renders, re-renders, trims, and cleanup regroup saved cues; the
        # last word of one cue used to fuse with the next ("peoplewho").
        cues = [
            {"start": 0.0, "end": 2.0, "text": "kafa'ah is understood most people"},
            {"start": 2.0, "end": 4.0, "text": "who speak Arabic they hear the word"},
            {"start": 4.0, "end": 6.0, "text": "kafa'ah they understand exactly what it"},
            {"start": 6.0, "end": 7.0, "text": "means in English"},
        ]
        regrouped = caption_cues(cues)
        words = " ".join(cue["text"] for cue in regrouped).split()
        self.assertEqual(words, " ".join(cue["text"] for cue in cues).split())
        self.assertTrue(all(cue["text"] == cue["text"].strip() for cue in regrouped))
        self.assertTrue(all(len(cue["text"].split()) <= 7 for cue in regrouped))

    def test_regrouping_is_stable_when_applied_twice(self):
        cues = [
            {"start": 0.0, "end": 2.0, "text": "establishing what kafa'ah is now in"},
            {"start": 2.0, "end": 3.0, "text": "Arabic kafa'ah"},
        ]
        once = caption_cues(cues)
        self.assertEqual([cue["text"] for cue in caption_cues(once)], [c["text"] for c in once])
        self.assertIn("in Arabic", " ".join(cue["text"] for cue in once))

    def test_save_clip_post_text_rejects_the_word_speaker(self):
        with TemporaryDirectory() as temporary:
            project_dir = Path(temporary)
            clip_path = project_dir / "clips" / "reel.mp4"
            manifest_path = project_dir / "project.json"
            original_manifest = {"clips": [{"path": str(clip_path), "post_text": "existing copy"}]}
            manifest_path.write_text(json.dumps(original_manifest), encoding="utf-8")

            with self.assertRaisesRegex(ValueError, "word 'speaker'"):
                save_clip_post_text(
                    project_dir,
                    clip_path,
                    "Community, let's reflect on what the speaker shared today.",
                )

            saved_manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            self.assertEqual(saved_manifest, original_manifest)


if __name__ == "__main__":
    unittest.main()
