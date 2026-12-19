"""Saving re-rendered clips without losing post text; deleting projects fully."""

import json
import os
import stat
import sys
import tempfile
import time
import unittest
from pathlib import Path

from mwn_app.utilities import (
    DELETED_MARKER,
    delete_project_folder,
    merge_post_copy,
    sweep_deleted_projects,
    update_saved_clip,
)


def _manifest(folder, posts):
    clips = [
        {"path": str(folder / f"Reel {n}.mp4"), "post_text": text, "poster": "old.png"}
        for n, text in enumerate(posts, 1)
    ]
    (folder / "project.json").write_text(json.dumps({"clips": clips}), encoding="utf-8")
    return clips


class UpdateSavedClipTests(unittest.TestCase):
    def test_stale_clip_copy_cannot_erase_post_text_saved_meanwhile(self):
        # Real sequence: the gallery's clip had no post text yet, the background
        # job saved post copy while the clip re-rendered, then the re-render saved.
        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder)
            clips = _manifest(folder, ["", ""])
            stale = dict(clips[0], poster="new.png", caption_style_seed="abc")
            merge_post_copy(
                folder / "project.json",
                [dict(clip, post_text=f"Fresh copy {n}.") for n, clip in enumerate(clips, 1)],
            )
            manifest = update_saved_clip(folder, stale["path"], stale)
            saved = json.loads((folder / "project.json").read_text(encoding="utf-8"))
        self.assertEqual(
            [c["post_text"] for c in saved["clips"]], ["Fresh copy 1.", "Fresh copy 2."]
        )
        self.assertEqual(saved["clips"][0]["poster"], "new.png")  # render fields saved
        self.assertEqual(saved["clips"][0]["caption_style_seed"], "abc")
        self.assertEqual(saved["clips"][1]["poster"], "old.png")  # other clip untouched
        self.assertEqual(manifest, saved)


class DeleteProjectTests(unittest.TestCase):
    def test_delete_removes_folder_including_read_only_files(self):
        with tempfile.TemporaryDirectory() as root:
            project = Path(root) / "Project"
            (project / "clips" / "covers").mkdir(parents=True)
            locked = project / "clips" / "Reel 1.mp4"
            locked.write_bytes(b"x")
            os.chmod(locked, stat.S_IREAD)
            (project / "project.json").write_text("{}", encoding="utf-8")
            self.assertEqual(delete_project_folder(project, wait=0.01), [])
            self.assertFalse(project.exists())

    @unittest.skipUnless(sys.platform == "win32", "open files block deletion only on Windows")
    def test_locked_files_are_reported_marked_and_swept_later(self):
        with tempfile.TemporaryDirectory() as root:
            project = Path(root) / "Project"
            project.mkdir()
            (project / "project.json").write_text("{}", encoding="utf-8")
            video = project / "Reel 1.mp4"
            video.write_bytes(b"x")
            handle = open(video, "rb")  # noqa: SIM115 - like a video player holding it
            try:
                leftovers = delete_project_folder(project, attempts=2, wait=0.01)
                self.assertEqual(leftovers, ["Reel 1.mp4"])
                self.assertTrue((project / DELETED_MARKER).exists())
            finally:
                handle.close()
            self.assertEqual(sweep_deleted_projects(root), 1)
            self.assertFalse(project.exists())

    def test_sweep_removes_old_empty_leftovers_only(self):
        with tempfile.TemporaryDirectory() as root:
            root = Path(root)
            old_empty = root / "Deleted earlier"
            (old_empty / "clips").mkdir(parents=True)
            past = time.time() - 3600
            os.utime(old_empty, (past, past))
            new_empty = root / "Job just starting"
            new_empty.mkdir()
            real = root / "Real project"
            real.mkdir()
            (real / "project.json").write_text("{}", encoding="utf-8")
            self.assertEqual(sweep_deleted_projects(root), 1)
            self.assertFalse(old_empty.exists())
            self.assertTrue(new_empty.exists())
            self.assertTrue((real / "project.json").exists())


if __name__ == "__main__":
    unittest.main()
