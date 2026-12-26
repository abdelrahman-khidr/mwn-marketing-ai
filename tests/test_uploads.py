"""The Uploads tab's queue and marks (2.15.0)."""

import json
import tempfile
import unittest
from pathlib import Path

from mwn_app import uploads, uploads_page
from mwn_app.utilities import update_saved_clip


class UploadsTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.project("a", ("01", 70, {}), ("02", 90, {}), ("03", 80, {"instagram_media_id": "9"}))
        self.project("b", ("01", 60, {}))

    def project(self, name, *clips):
        folder = self.root / name
        folder.mkdir()
        made = [
            {"path": str(folder / f"Instagram Reel {n}.mp4"), "score": score, "title": f"T{n}", **more}
            for n, score, more in clips
        ]
        (folder / "project.json").write_text(json.dumps({"title": f"Talk {name}", "clips": made}), "utf-8")

    def read(self):
        found = []
        for name in "ab":
            manifest = json.loads((self.root / name / "project.json").read_text("utf-8"))
            found.append({**manifest, "_dir": str(self.root / name)})
        return uploads.entries(found)

    @staticmethod
    def names(items):
        return [f"{Path(item.project_dir).name}{item.name[-2:]}" for item in items]

    def test_published_clips_are_uploaded_and_the_rest_is_offered_best_first(self):
        found = self.read()
        self.assertEqual(self.names(uploads.to_choose(found)), ["a02", "a01", "b01"])
        self.assertEqual(self.names(uploads.uploaded(found)), ["a03"])
        self.assertEqual(self.names(uploads.to_choose(found, "talk B")), ["b01"])

    def test_the_queue_keeps_its_order(self):
        found = self.read()
        for item in uploads.to_choose(found):
            uploads.add_to_queue(found, item)
        self.assertEqual(self.names(uploads.queue(self.read())), ["a02", "a01", "b01"])
        found = self.read()
        uploads.move(found, uploads.queue(found)[2], 0)
        self.assertEqual(self.names(uploads.queue(self.read())), ["b01", "a02", "a01"])
        found = self.read()
        uploads.move(found, uploads.queue(found)[0], 1)
        self.assertEqual(self.names(uploads.queue(self.read())), ["a02", "b01", "a01"])

    def test_marks_can_be_taken_back(self):
        found = self.read()
        first, posted = uploads.to_choose(found)[0], uploads.uploaded(found)[0]
        uploads.mark_uploaded(first)
        self.assertEqual(self.names(uploads.uploaded(self.read())), ["a02", "a03"])
        uploads.unmark(first)
        uploads.unmark(posted)  # also one the app published itself
        self.assertEqual(self.names(uploads.uploaded(self.read())), [])
        self.assertEqual(len(uploads.to_choose(self.read())), 4)

    def test_the_toggles_on_a_clip_in_the_studio(self):
        def press(name, mark, on):
            found = self.read()
            item = uploads.find(found, self.root / "a", f"elsewhere/Instagram Reel {name}.mp4")
            uploads.set_mark(found, item, mark, on)
            return uploads.find(self.read(), self.root / "a", item.saved_path).state

        self.assertEqual(press("01", "queued", True), "queued")
        self.assertEqual(press("01", "uploaded", True), "uploaded")  # one mark at a time
        self.assertEqual(press("01", "queued", True), "queued")  # to post it again
        self.assertEqual(press("01", "queued", False), "uploaded")  # still posted once
        self.assertEqual(press("01", "uploaded", False), "none")
        self.assertEqual(press("02", "queued", True), "queued")
        self.assertEqual(press("02", "queued", False), "none")
        self.assertIsNone(uploads.find(self.read(), self.root / "b", "Instagram Reel 02.mp4"))

    def test_a_project_name_takes_three_lines_at_most(self):
        name = "Jummah Prayer: From Populations to Communities: Political Centralization"
        self.assertEqual(
            uploads_page.lines(name, len, 28).split("\n"),
            ["Jummah Prayer: From", "Populations to Communities:", "Political Centralization"],
        )
        cut = uploads_page.lines(name + " and more of it", len, 28).split("\n")
        self.assertEqual((len(cut), cut[-1][-1]), (3, "…"))
        self.assertLessEqual(max(map(len, uploads_page.lines("x" * 90, len, 28).split("\n"))), 28)

    def test_saving_an_edited_clip_keeps_the_marks(self):
        found = self.read()
        older = dict(uploads.to_choose(found)[0].clip)
        uploads.add_to_queue(found, uploads.to_choose(found)[0])
        update_saved_clip(self.root / "a", older["path"], {**older, "duration": 9, "upload": "none"})
        waiting = uploads.queue(self.read())
        self.assertEqual((self.names(waiting), waiting[0].clip["duration"]), (["a02"], 9))

    def test_publishing_takes_a_clip_out_of_the_queue(self):
        found = self.read()
        item = uploads.to_choose(found)[0]
        uploads.add_to_queue(found, item)
        uploads.published({**item.clip, "project_dir": item.project_dir})
        self.assertEqual(self.names(uploads.queue(self.read())), [])
        self.assertIn("a02", self.names(uploads.uploaded(self.read())))

    def test_a_moved_project_and_a_deleted_clip(self):
        (self.root / "a").rename(self.root / "moved")
        manifest = json.loads((self.root / "moved/project.json").read_text("utf-8"))
        manifest["clips"][0]["project_dir"] = str(self.root / "a")
        (self.root / "moved/project.json").write_text(json.dumps(manifest), "utf-8")
        found = uploads.entries([{**manifest, "_dir": str(self.root / "moved")}])
        self.assertTrue(found[0].clip["path"].startswith(str(self.root / "moved")))
        uploads.add_to_queue(found, found[0])
        manifest = json.loads((self.root / "moved/project.json").read_text("utf-8"))
        self.assertEqual(manifest["clips"][0]["upload"], "queued")
        (self.root / "moved/project.json").write_text(json.dumps({"clips": []}), "utf-8")
        with self.assertRaises(ValueError):
            uploads.mark_uploaded(found[0])


if __name__ == "__main__":
    unittest.main()
