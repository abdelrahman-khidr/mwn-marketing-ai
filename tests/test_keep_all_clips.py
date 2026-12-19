import tempfile
import unittest
from pathlib import Path

from mwn_app import clip_engine, story_clips


def _entries():
    # Ten 5-second units: 0-5, 5-10, ... 45-50.
    return [
        {"unit_id": i, "start": i * 5.0, "end": i * 5.0 + 5.0, "text": f"line {i}"}
        for i in range(10)
    ]


class KeepAllClipsTests(unittest.TestCase):
    """2.9.5: every passing clip is kept and later runs only add new clips."""

    def test_up_to_fifteen_clips_are_asked_for_and_kept(self):
        self.assertEqual(story_clips.MAX_STORY_CLIPS, 15)
        self.assertEqual(clip_engine.MAX_CLIPS_PER_RUN, 15)
        self.assertIn("up to 15", story_clips.STORY_CLIPS_SYSTEM)
        self.assertIn("keeps every one that passes", story_clips.STORY_CLIPS_SYSTEM)
        self.assertNotIn("best 5", story_clips.STORY_CLIPS_SYSTEM)

    def test_existing_clips_become_unit_ranges(self):
        ranges = story_clips.existing_unit_ranges(_entries(), [(10.0, 20.0), (19.0, 30.0), (40.0, 50.0)])
        self.assertEqual(ranges, [(2, 5), (8, 9)])

    def test_request_lists_clips_already_made_in_the_user_message_only(self):
        messages = story_clips.story_clips_messages(_entries(), 60, [(2, 5)])
        self.assertEqual(messages[0]["content"], story_clips.STORY_CLIPS_SYSTEM)
        self.assertIn("Clips already made (unit IDs): 2-5", messages[1]["content"])
        plain = story_clips.story_clips_messages(_entries(), 60)
        self.assertNotIn("already made", plain[1]["content"])

    def test_a_clip_mostly_inside_an_existing_one_is_a_repeat(self):
        existing = [(10.0, 50.0)]
        self.assertTrue(clip_engine.repeats_existing_clip({"start": 15.0, "end": 45.0}, existing))
        self.assertTrue(clip_engine.repeats_existing_clip({"start": 30.0, "end": 60.0}, existing))
        self.assertFalse(clip_engine.repeats_existing_clip({"start": 45.0, "end": 90.0}, existing))
        self.assertFalse(clip_engine.repeats_existing_clip({"start": 15.0, "end": 45.0}, []))

    def test_stitched_clip_counts_only_its_kept_parts(self):
        window = {
            "start": 0.0,
            "end": 100.0,
            "segments": [{"start": 0.0, "end": 10.0}, {"start": 80.0, "end": 100.0}],
        }
        # 40-70 is cut out of the stitched clip, so it does not count.
        self.assertFalse(clip_engine.repeats_existing_clip(window, [(30.0, 75.0)]))
        self.assertTrue(clip_engine.repeats_existing_clip(window, [(75.0, 100.0)]))

    def test_new_clips_are_numbered_after_existing_files_clips_and_covers(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / "clips"
            covers = Path(tmp) / "covers"
            folder.mkdir()
            covers.mkdir()
            self.assertEqual(clip_engine.next_clip_number(folder, [], covers), 1)
            (folder / "Instagram Reel 03.mp4").write_bytes(b"")
            (covers / "Instagram_Reel_07").mkdir()
            existing = [{"path": str(folder / "Instagram Reel 05.mp4")}]
            self.assertEqual(clip_engine.next_clip_number(folder, existing, covers), 8)


if __name__ == "__main__":
    unittest.main()
