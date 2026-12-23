import os
import tempfile
import unittest
from pathlib import Path

from mwn_app.ui import cover_export_path, save_cover_beside_clip


class CoverExportTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.clip = Path(temporary.name) / "clips" / "Instagram Reel 01.mp4"
        self.clip.parent.mkdir()
        self.clip.write_bytes(b"video")
        self.cover = Path(temporary.name) / "covers" / "instagram-cover.png"
        self.cover.parent.mkdir()
        self.make_cover(b"first", 1_000_000)
        self.saved = self.clip.with_name("Instagram Reel 01 - cover.png")

    def make_cover(self, content, when):
        self.cover.write_bytes(content)
        os.utime(self.cover, (when, when))

    def test_cover_is_saved_next_to_the_clip_named_after_it(self):
        self.assertEqual(cover_export_path(self.clip), self.saved)
        self.assertEqual(save_cover_beside_clip(self.cover, self.clip), self.saved)
        self.assertEqual(self.saved.read_bytes(), b"first")
        # Nothing half-written stays behind.
        self.assertEqual(len(list(self.clip.parent.iterdir())), 2)

    def test_a_new_cover_replaces_the_saved_one(self):
        save_cover_beside_clip(self.cover, self.clip)
        self.make_cover(b"second", 1_000_060)
        save_cover_beside_clip(self.cover, self.clip)
        self.assertEqual(self.saved.read_bytes(), b"second")

    def test_an_image_the_user_edited_is_kept(self):
        save_cover_beside_clip(self.cover, self.clip)
        self.saved.write_bytes(b"edited by hand")
        save_cover_beside_clip(self.cover, self.clip)
        self.assertEqual(self.saved.read_bytes(), b"edited by hand")

    def test_nothing_is_saved_without_a_cover_or_a_clip(self):
        self.assertIsNone(save_cover_beside_clip(self.cover.with_name("none.png"), self.clip))
        self.clip.unlink()
        self.assertIsNone(save_cover_beside_clip(self.cover, self.clip))
        self.assertFalse(self.saved.exists())


if __name__ == "__main__":
    unittest.main()
