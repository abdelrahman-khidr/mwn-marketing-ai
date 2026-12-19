"""Regression tests for the 2026-11-07 audit fixes (F1-F6).

FFmpeg, Ollama, OpenAI, and YouTube are mocked; nothing is rendered or sent.
"""

import json
import subprocess
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest.mock import patch

from mwn_app import clip_engine
from mwn_app.utilities import kill_process_tree, merge_post_copy, write_json_atomic

FAKE_FFMPEG = types.SimpleNamespace(get_ffmpeg_exe=lambda: r"C:\ffmpeg\ffmpeg.exe")


class FailingProcess:
    """Stand-in for an FFmpeg Popen that writes an error and exits with code 1."""

    def __init__(self, args, stdout=None, stderr=None, **_kwargs):
        stderr.write("moov atom not found")
        stderr.flush()
        self.stdout = iter(())
        self.returncode = None
        self._polls = 0

    def poll(self):
        self._polls += 1
        if self._polls > 2:
            self.returncode = 1
        return self.returncode

    def wait(self, timeout=None):
        self.returncode = 1
        return 1

    def kill(self):
        self.returncode = 1


class TrimErrorTests(unittest.TestCase):
    def _trim(self, progress_cb):
        with tempfile.TemporaryDirectory() as folder:
            clip = {"path": str(Path(folder) / "clip.mp4")}
            with (
                patch.dict(sys.modules, {"imageio_ffmpeg": FAKE_FFMPEG}),
                patch.object(clip_engine.subprocess, "Popen", FailingProcess),
                patch.object(clip_engine.time, "sleep", lambda _s: None),
            ):
                with self.assertRaises(RuntimeError) as raised:
                    clip_engine.trim_rendered_clip(clip, 0, 5, progress_cb=progress_cb)
        return str(raised.exception)

    def test_trim_failure_reports_ffmpeg_error(self):
        self.assertIn("moov atom not found", self._trim(lambda _fraction: None))

    def test_trim_waits_and_checks_errors_without_progress_callback(self):
        self.assertIn("moov atom not found", self._trim(None))


class AtomicManifestTests(unittest.TestCase):
    def test_write_json_atomic_replaces_file_and_leaves_no_temporary(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "project.json"
            path.write_text("{}", encoding="utf-8")
            write_json_atomic(path, {"title": "تجربة", "clips": []})
            self.assertEqual(json.loads(path.read_text(encoding="utf-8"))["title"], "تجربة")
            self.assertEqual([item.name for item in Path(folder).iterdir()], ["project.json"])


class MergePostCopyTests(unittest.TestCase):
    def test_background_post_copy_keeps_gallery_edits(self):
        with tempfile.TemporaryDirectory() as folder:
            manifest_path = Path(folder) / "project.json"
            saved = {
                "title": "Talk",
                "clips": [
                    # Trimmed in the gallery while copy was generating.
                    {"path": "a.mp4", "start": 12.0, "end": 40.0, "post_text": ""},
                    # User edited this post text meanwhile.
                    {"path": "b.mp4", "start": 50.0, "end": 90.0, "post_text": "Mine"},
                ],
            }
            manifest_path.write_text(json.dumps(saved), encoding="utf-8")
            generated = [
                {
                    "path": "a.mp4",
                    "start": 10.0,
                    "end": 45.0,
                    "post_text": "Fresh A",
                    "post_text_error": "",
                    "title": "Hook A",
                    "hook": "Hook A",
                },
                {
                    "path": "b.mp4",
                    "start": 50.0,
                    "end": 90.0,
                    "post_text": "Fresh B",
                    "post_text_error": "",
                    "title": "Hook B",
                    "hook": "Hook B",
                },
                # Deleted in the gallery meanwhile; must not come back.
                {"path": "c.mp4", "start": 100.0, "end": 140.0, "post_text": "Fresh C"},
            ]

            merge_post_copy(manifest_path, generated)

            result = json.loads(manifest_path.read_text(encoding="utf-8"))
            clips = {item["path"]: item for item in result["clips"]}
            self.assertEqual(set(clips), {"a.mp4", "b.mp4"})
            self.assertEqual((clips["a.mp4"]["start"], clips["a.mp4"]["end"]), (12.0, 40.0))
            self.assertEqual(clips["a.mp4"]["post_text"], "Fresh A")
            self.assertEqual(clips["b.mp4"]["post_text"], "Mine")
            # The event sent to the open gallery reflects the user's copy too.
            self.assertEqual(generated[1]["post_text"], "Mine")


class SafeRerenderTests(unittest.TestCase):
    def _clip(self, root):
        clip_path = root / "Instagram Reel 01.mp4"
        srt_path = root / "Instagram Reel 01.srt"
        clip_path.write_bytes(b"ORIGINAL VIDEO")
        srt_path.write_text("1\n00:00:00,000 --> 00:00:02,000\nOld\n", encoding="utf-8")
        clip = {
            "path": str(clip_path),
            "srt": str(srt_path),
            "start": 10,
            "end": 40,
            "speaker_center_x": 0.4,
        }
        return clip, clip_path, srt_path

    def test_failed_rerender_keeps_original_clip_and_captions(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            clip, clip_path, srt_path = self._clip(root)
            original_srt = srt_path.read_text(encoding="utf-8")

            def failing_render(_ffmpeg, _video, _window, _entries, output, *_args, **_kw):
                Path(output).write_bytes(b"PARTIAL")
                raise RuntimeError("FFmpeg failed")

            with (
                patch.dict(sys.modules, {"imageio_ffmpeg": FAKE_FFMPEG}),
                patch.object(clip_engine, "_render_one", side_effect=failing_render),
            ):
                with self.assertRaises(RuntimeError):
                    clip_engine.rerender_clip(
                        "source.mp4", clip, "1\n00:00:00,000 --> 00:00:02,000\nNew\n"
                    )

            self.assertEqual(clip_path.read_bytes(), b"ORIGINAL VIDEO")
            self.assertEqual(srt_path.read_text(encoding="utf-8"), original_srt)
            self.assertEqual(
                sorted(item.name for item in root.iterdir()),
                ["Instagram Reel 01.mp4", "Instagram Reel 01.srt"],
            )

    def test_successful_rerender_replaces_clip_and_captions(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            clip, clip_path, srt_path = self._clip(root)

            def render(_ffmpeg, _video, window, _entries, output, poster, sidecar, *_a, **_kw):
                Path(output).write_bytes(b"NEW VIDEO")
                Path(sidecar).write_text("new captions\n", encoding="utf-8")
                Path(poster).write_bytes(b"POSTER")
                window["speaker_center_x"] = 0.4
                return poster

            with (
                patch.dict(sys.modules, {"imageio_ffmpeg": FAKE_FFMPEG}),
                patch.object(clip_engine, "_render_one", side_effect=render),
            ):
                clip_engine.rerender_clip(
                    "source.mp4", clip, "1\n00:00:00,000 --> 00:00:02,000\nNew\n"
                )

            self.assertEqual(clip_path.read_bytes(), b"NEW VIDEO")
            self.assertEqual(srt_path.read_text(encoding="utf-8"), "new captions\n")
            self.assertEqual(Path(clip["poster"]).name, "Instagram Reel 01 poster.png")
            self.assertTrue(Path(clip["poster"]).is_file())
            self.assertFalse(any("rerender-working" in item.name for item in root.iterdir()))


class RenderCommandLengthTests(unittest.TestCase):
    def test_many_caption_cues_stay_under_windows_command_limit(self):
        captured = {}

        class SucceedingProcess:
            def __init__(self, args, cwd=None, **_kwargs):
                captured["args"], captured["cwd"] = args, cwd
                self.stdout = iter(())
                self.returncode = 0

            def poll(self):
                return 0

        with tempfile.TemporaryDirectory() as folder:
            # Mirror a real project: clip folders deeper than Windows' 260-character
            # MAX_PATH, which a process working directory may not exceed.
            deep = Path(folder) / ("Very long project title " * 4).strip() / ("x" * 75)
            while len(str(deep)) < 280:
                deep = deep / ("y" * 40)
            deep.mkdir(parents=True)
            entries = [
                {"start": 10 + index * 0.7, "end": 10 + index * 0.7 + 0.6, "text": f"cue {index}."}
                for index in range(120)
            ]
            with (
                patch.object(clip_engine, "_caption_png", lambda _text, _path: None),
                patch.object(clip_engine, "_has_working_nvenc", lambda _ffmpeg: False),
                patch.object(clip_engine.subprocess, "Popen", SucceedingProcess),
                patch.object(
                    clip_engine.subprocess,
                    "run",
                    lambda *_a, **_k: types.SimpleNamespace(returncode=1),
                ),
            ):
                clip_engine._render_one(
                    r"C:\ffmpeg\ffmpeg.exe",
                    deep / "source.mkv",
                    {"start": 10.0, "end": 94.0},
                    entries,
                    deep / "Instagram Reel 01.mp4",
                    deep / "Instagram Reel 01 poster.png",
                    deep / "Instagram Reel 01.srt",
                    "en",
                    speaker_x=0.5,
                )

        args = captured["args"]
        working_folder = Path(captured["cwd"])
        self.assertLess(len(str(working_folder)), 240)
        self.assertTrue(working_folder.name.startswith("mwn-captions-"))
        self.assertFalse(working_folder.exists(), "temporary caption folder was not removed")
        caption_inputs = [args[i + 1] for i, value in enumerate(args) if value == "-i"][1:]
        self.assertGreater(len(caption_inputs), 100)
        self.assertTrue(all(name.startswith("caption_") for name in caption_inputs))
        self.assertTrue(Path(args[args.index("-i") + 1]).is_absolute())
        self.assertLess(len(subprocess.list2cmdline(args)), 32_000)


class BurnedCaptionDotTests(unittest.TestCase):
    """End dots are never burned into a clip; the clip's .srt keeps them (2.8.21)."""

    def render(self, use_libass):
        burned = []

        class SucceedingProcess:
            def __init__(self, args, cwd=None, **_kwargs):
                self.stdout = iter(())
                self.returncode = 0

            def poll(self):
                return 0

        def write_ass(cues, _start, _path, _style=None):
            burned.extend(cue["text"] for cue in cues)

        entries = [
            {"start": 10.0, "end": 11.5, "text": "So he walked out."},
            {"start": 11.5, "end": 13.0, "text": "Why are you not in your home?"},
            {"start": 13.0, "end": 14.0, "text": "..."},
            {"start": 14.0, "end": 16.0, "text": "and how to make sure that they..."},
        ]
        with tempfile.TemporaryDirectory() as folder:
            srt = Path(folder) / "clip.srt"
            with (
                patch.object(clip_engine, "_ffmpeg_has_libass", lambda _ffmpeg: use_libass),
                patch.object(clip_engine, "_write_caption_ass", write_ass),
                patch.object(clip_engine, "_caption_png", lambda text, _path: burned.append(text)),
                patch.object(clip_engine, "_has_working_nvenc", lambda _ffmpeg: False),
                patch.object(clip_engine.subprocess, "Popen", SucceedingProcess),
                patch.object(
                    clip_engine.subprocess,
                    "run",
                    lambda *_a, **_k: types.SimpleNamespace(returncode=1),
                ),
            ):
                clip_engine._render_one(
                    "ffmpeg",
                    Path(folder) / "source.mkv",
                    {"start": 10.0, "end": 16.0},
                    entries,
                    Path(folder) / "clip.mp4",
                    Path(folder) / "poster.png",
                    srt,
                    "en",
                    speaker_x=0.5,
                )
            sidecar = srt.read_text(encoding="utf-8")
        return burned, sidecar

    # Classic style: a random style's wide font may split a cue into two
    # captions (two-line cap, 2.9.2), which this test is not about.
    @patch.object(clip_engine, "random_caption_styles_enabled", lambda: False)
    def test_libass_and_fallback_captions_have_no_end_dots(self):
        for use_libass in (True, False):
            with self.subTest(libass=use_libass):
                burned, sidecar = self.render(use_libass)
                self.assertEqual(
                    burned,
                    [
                        "So he walked out",
                        "Why are you not in your home?",
                        "and how to make sure that they",
                    ],
                )
                self.assertIn("So he walked out.", sidecar)


class KillProcessTreeTests(unittest.TestCase):
    def test_running_worker_is_killed_with_its_children(self):
        process = types.SimpleNamespace(pid=4321, poll=lambda: None, terminate=lambda: None)
        with patch("mwn_app.utilities.subprocess.run") as run:
            kill_process_tree(process)
        command = run.call_args.args[0]
        self.assertEqual(command[:3], ["taskkill", "/PID", "4321"])
        self.assertIn("/T", command)

    def test_finished_process_is_left_alone(self):
        process = types.SimpleNamespace(pid=1, poll=lambda: 0)
        with patch("mwn_app.utilities.subprocess.run") as run:
            kill_process_tree(process)
        run.assert_not_called()


if __name__ == "__main__":
    unittest.main()
