import unittest
from pathlib import Path

from mwn_app.ui import cover_export_path


class CoverExportTests(unittest.TestCase):
    def test_cover_is_saved_next_to_the_clip_named_after_it(self):
        clip = Path("C:/projects/Talk/clips/Instagram Reel 01.mp4")
        self.assertEqual(
            cover_export_path(clip), Path("C:/projects/Talk/clips/Instagram Reel 01 - cover.png")
        )


if __name__ == "__main__":
    unittest.main()
