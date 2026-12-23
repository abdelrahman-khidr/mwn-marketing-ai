"""Every transcription is a project; Create/Redo clips run without Whisper."""

import json
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from mwn_app import transcription
from mwn_app.utilities import clip_transcript_text, project_transcript_files

ROOT = Path(__file__).resolve().parents[1]


def _transcript_outputs(folder):
    folder = Path(folder)
    files = {
        "txt": folder / "Talk.txt",
        "timestamps": folder / "Talk (timestamps).txt",
        "srt": folder / "Talk.srt",
        "json": folder / "Talk.transcript.json",
    }
    files["txt"].write_text("Talk\n\nHello world.\n", encoding="utf-8")
    files["timestamps"].write_text("[00:00:00] Hello world.\n", encoding="utf-8")
    files["srt"].write_text("1\n00:00:00,000 --> 00:00:02,000\nHello world.\n", encoding="utf-8")
    files["json"].write_text(
        json.dumps({"segments": [{"start": 0.0, "end": 2.0, "text": "Hello world."}]}),
        encoding="utf-8",
    )
    return files


class ProjectTestCase(unittest.TestCase):
    def setUp(self):
        self._temporary = tempfile.TemporaryDirectory()
        self.root = Path(self._temporary.name)
        self.projects = self.root / "projects"
        self.outputs = self.root / "outputs"
        self.outputs.mkdir()
        self.events = []
        for target, value in (
            ("PROJECTS_DIR", self.projects),
            ("APP_DIR", self.root / "runtime"),
            ("emit", lambda kind, value=None: self.events.append((kind, value))),
            ("ensure_local_ollama", lambda: None),
        ):
            patcher = patch.object(transcription, target, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def tearDown(self):
        self._temporary.cleanup()

    def make_project(self, source_kind=transcription.VIDEO_SOURCE, suffix=".mkv"):
        media = self.outputs / f"download{suffix}"
        media.write_bytes(b"media")
        return transcription.create_project(
            title="Talk",
            vid="abc123",
            url="https://youtu.be/abc123",
            language="en",
            language_confidence=0.9,
            media_path=media,
            source_kind=source_kind,
            transcript_files=_transcript_outputs(self.outputs),
        )

    def manifest(self, project):
        return json.loads((Path(project) / "project.json").read_text(encoding="utf-8"))

    def kinds(self):
        return [kind for kind, _value in self.events]


class CreateProjectTests(ProjectTestCase):
    def test_transcription_only_run_becomes_a_project(self):
        project = self.make_project(transcription.AUDIO_SOURCE, ".webm")
        manifest = self.manifest(project)
        self.assertEqual(manifest["clips"], [])
        self.assertEqual(manifest["source_kind"], "audio")
        self.assertEqual(manifest["url"], "https://youtu.be/abc123")
        # The media is moved into the project, transcripts are copied.
        self.assertFalse((self.outputs / "download.webm").exists())
        self.assertTrue((project / "source.webm").is_file())
        for name in transcription.PROJECT_TRANSCRIPT_NAMES.values():
            self.assertTrue((project / name).is_file(), name)
        self.assertTrue((self.outputs / "Talk.txt").is_file())
        self.assertEqual(
            [label for label, _path in project_transcript_files(project)],
            ["Transcript", "With timestamps", "Subtitles (.srt)"],
        )

    def test_projects_saved_before_source_kind_count_as_video(self):
        self.assertEqual(transcription.project_source_kind({}), "video")
        self.assertEqual(transcription.project_source_kind({"source_kind": "audio"}), "audio")


class RunProjectClipsTests(ProjectTestCase):
    def test_failed_clip_creation_keeps_the_project(self):
        project = self.make_project()
        with patch(
            "mwn_app.clip_engine.create_instagram_clips",
            side_effect=RuntimeError("Ollama is not responding"),
        ):
            data = transcription.run_project_clips(project, False, 0.0, {})
        self.assertTrue((project / "project.json").is_file())
        self.assertTrue((project / "source.mkv").is_file())
        self.assertEqual(data["project_dir"], str(project))
        self.assertEqual(data["clips"], [])
        self.assertIn("Ollama is not responding", data["errors"][0])
        self.assertEqual(self.manifest(project)["last_clip_error"], "Ollama is not responding")
        self.assertEqual(self.kinds()[-1], "clips_ready")

    def test_successful_run_saves_clips_and_clears_the_last_error(self):
        project = self.make_project()
        manifest = self.manifest(project)
        manifest["last_clip_error"] = "old failure"
        (project / "project.json").write_text(json.dumps(manifest), encoding="utf-8")
        clip = {"path": str(project / "clips" / "Reel 01.mp4"), "start": 0.0, "end": 30.0}

        def fake_clips(source, srt, output_dir, title, vid, **kwargs):
            self.assertEqual(Path(source), project / "source.mkv")
            self.assertEqual(Path(kwargs["transcript_json_path"]), project / "transcript.json")
            return {"clips": [dict(clip)], "errors": [], "timings": {"rendering": 1.0}}

        with patch("mwn_app.clip_engine.create_instagram_clips", side_effect=fake_clips):
            data = transcription.run_project_clips(project, False, 0.0, {})
        saved = self.manifest(project)
        self.assertEqual(len(saved["clips"]), 1)
        self.assertEqual(saved["clips"][0]["project_dir"], str(project))
        self.assertNotIn("last_clip_error", saved)
        self.assertEqual(saved["title"], "Talk")
        self.assertEqual(len(data["clips"]), 1)


class RunStepsTests(ProjectTestCase):
    """The steps on the Create page: "Save files" is last, after the clips (2.9.76)."""

    def run_job(self, make_clips, create=None):
        temp = self.root / "temp"
        temp.mkdir()

        def download(*args, **kwargs):
            # Made here: a run first clears what earlier ones left in this folder.
            media = temp / "download.mkv"
            media.write_bytes(b"media")
            return media, "Talk", "abc123", 2.0

        segments = [{"start": 0.0, "end": 2.0, "text": "Hello world."}]
        info = SimpleNamespace(language="en", language_probability=0.9)
        engine = MagicMock()
        engine.configs.return_value = [{"label": "CPU", "device": "cpu", "beam": 1}]
        with (
            patch.multiple(
                transcription,
                TEMP_DIR=temp,
                OUT_DIR=self.outputs,
                LAST_CFG=self.root / "last_cfg.txt",
                GPU_PROBE_MARKER=self.root / "probe",
                model_ready=lambda: True,
                download_audio=download,
                extract_speech_wav=MagicMock(side_effect=RuntimeError("no sound")),
                Engine=lambda: engine,
                transcribe_job=lambda *args: (segments, info),
            ),
            patch("mwn_app.clip_engine.release_local_model"),
            patch("mwn_app.clip_engine.create_instagram_clips", side_effect=create),
        ):
            transcription.run_job("https://youtu.be/abc123", None, "transcribe", make_clips)
        self.assertNotIn("error", self.kinds(), self.events)
        return [value for kind, value in self.events if kind == "phase"]

    def test_files_are_saved_last_when_clips_are_made(self):
        def create(source, srt, folder, *args, **kwargs):
            # While the clips are being made, that is the step on screen.
            phases = [value for kind, value in self.events if kind == "phase"]
            self.assertEqual(phases, [1, 2, 3])
            return {"clips": [{"path": str(Path(folder) / "Reel 01.mp4")}], "errors": []}

        self.assertEqual(self.run_job(True, create), [1, 2, 3, 4])
        self.assertEqual(self.kinds()[-1], "done")
        self.assertEqual(self.events[-1][1]["new_clips"], 1)

    def test_a_run_without_clips_has_no_clip_step(self):
        self.assertEqual(self.run_job(False), [1, 2, 4])
        self.assertFalse(self.events[-1][1]["has_clips"])

    def test_failed_clips_are_reported_with_the_saved_transcript(self):
        self.assertEqual(self.run_job(True, RuntimeError("no model")), [1, 2, 3, 4])
        done = self.events[-1][1]
        self.assertEqual((done["has_clips"], done["new_clips"]), (True, 0))


class RunClipJobTests(ProjectTestCase):
    def test_redo_keeps_old_clips_and_adds_the_new_ones(self):
        project = self.make_project()
        (project / "clips").mkdir()
        old_path = project / "clips" / "old.mp4"
        old_path.write_bytes(b"old")
        old_clip = {"path": str(old_path), "start": 10.0, "end": 50.0, "post_text": "edited"}
        manifest = self.manifest(project)
        manifest["clips"] = [old_clip]
        (project / "project.json").write_text(json.dumps(manifest), encoding="utf-8")
        seen = {}

        def fake_clips(source, srt, output_dir, title, vid, **kwargs):
            seen["old_clip_still_there"] = old_path.is_file()
            seen["existing"] = [clip["path"] for clip in kwargs["existing_clips"]]
            return {"clips": [{"path": str(project / "clips" / "new.mp4")}], "errors": []}

        with patch("mwn_app.clip_engine.create_instagram_clips", side_effect=fake_clips):
            transcription.run_clip_job(project, allow_longer=True, redo=True)
        self.assertEqual(seen, {"old_clip_still_there": True, "existing": [str(old_path)]})
        self.assertNotIn("clips_cleared", self.kinds())
        saved = self.manifest(project)["clips"]
        self.assertEqual([c["path"] for c in saved], [str(old_path), str(project / "clips" / "new.mp4")])
        self.assertEqual(saved[0]["post_text"], "edited")
        self.assertEqual(self.kinds()[-1], "clip_job_done")
        self.assertEqual(self.events[-1][1]["clips"], 1)
        self.assertEqual(self.events[-1][1]["total_clips"], 2)
        record = json.loads(
            (self.root / "runtime" / "performance.log").read_text(encoding="utf-8").splitlines()[-1]
        )
        self.assertEqual(record["job"], "redo_clips")

    def test_audio_only_project_downloads_the_video_first(self):
        project = self.make_project(transcription.AUDIO_SOURCE, ".webm")
        downloaded = self.outputs / "abc123.mkv"

        def fake_download(url, progress, cancel, include_video=False, status_cb=None):
            self.assertTrue(include_video)
            downloaded.write_bytes(b"video")
            return str(downloaded), "Talk", "abc123", 10

        def fake_clips(source, *args, **kwargs):
            self.assertEqual(Path(source), project / "source.mkv")
            return {"clips": [], "errors": ["No excerpts scored 60% or higher."]}

        with (
            patch.object(transcription, "download_audio", side_effect=fake_download),
            patch("mwn_app.clip_engine.create_instagram_clips", side_effect=fake_clips),
        ):
            transcription.run_clip_job(project)
        manifest = self.manifest(project)
        self.assertEqual(manifest["source_kind"], "video")
        self.assertEqual(Path(manifest["source_video"]), project / "source.mkv")
        self.assertFalse((project / "source.webm").exists())
        self.assertEqual(self.kinds()[-1], "clip_job_done")

    def test_missing_project_reports_an_error(self):
        transcription.run_clip_job(self.root / "gone")
        self.assertEqual(self.kinds()[-1], "clip_job_error")


class ClipWorkerImportTests(unittest.TestCase):
    def test_clip_worker_never_imports_whisper(self):
        script = textwrap.dedent(
            """
            import json, sys, tempfile
            from pathlib import Path
            from unittest.mock import patch
            import mwn_app.transcription as t
            from mwn_app import cli

            folder = Path(tempfile.mkdtemp())
            project = folder / "project"
            project.mkdir()
            (project / "source.mkv").write_bytes(b"video")
            (project / "transcript.srt").write_text("", encoding="utf-8")
            (project / "project.json").write_text(json.dumps(
                {"title": "Talk", "video_id": "v", "source_video": str(project / "source.mkv"),
                 "source_kind": "video", "clips": []}), encoding="utf-8")
            t.APP_DIR = folder / "runtime"
            t.ensure_local_ollama = lambda: None
            with patch("mwn_app.clip_engine.create_instagram_clips",
                       return_value={"clips": [], "errors": []}):
                cli.main(["--extract-clips", json.dumps({"project_dir": str(project)})])
            loaded = sorted(name for name in sys.modules
                            if name.split(".")[0] in ("faster_whisper", "ctranslate2", "tkinter"))
            print("LOADED=" + json.dumps(loaded))
            """
        )
        result = subprocess.run(
            [sys.executable, "-c", script],
            cwd=str(ROOT),
            capture_output=True,
            text=True,
            timeout=120,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('"clip_job_done"', result.stdout)
        loaded_line = next(
            line for line in result.stdout.splitlines() if line.startswith("LOADED=")
        )
        self.assertEqual(json.loads(loaded_line[len("LOADED=") :]), [])


class ClipTranscriptTextTests(unittest.TestCase):
    def test_only_segments_inside_the_clip_are_included(self):
        segments = [
            {"start": 0.0, "end": 9.0, "text": "Before the clip."},
            {"start": 9.8, "end": 14.0, "text": "Barely overlapping start."},
            {"start": 15.0, "end": 20.0, "text": "Inside the clip."},
            {"start": 44.0, "end": 50.0, "text": "Mostly after."},
            {"start": 60.0, "end": 62.0, "text": "After the clip."},
        ]
        text = clip_transcript_text(segments, 10.0, 45.0, "Reel 01")
        self.assertIn("Reel 01", text)
        self.assertIn("[00:00:09] Barely overlapping start.", text)
        self.assertIn("[00:00:15] Inside the clip.", text)
        self.assertIn("Mostly after.", text)
        self.assertNotIn("Before the clip.", text)
        self.assertNotIn("After the clip.", text)

    def test_empty_range_says_so(self):
        self.assertIn("No transcript text", clip_transcript_text([], 0, 30))


if __name__ == "__main__":
    unittest.main()
