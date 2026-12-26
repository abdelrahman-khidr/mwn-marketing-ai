"""Split, cut, nasheed library, matching and mixing (2.9.57). No AI, no network."""

import subprocess
import sys
import tempfile
import threading
import unittest
import wave
import zipfile
from pathlib import Path
from unittest.mock import patch

import numpy as np

from mwn_app import audio_mix, clip_engine, cuts, nasheeds, settings, setup_nasheeds, srt_edit
from mwn_app.clip_engine import cut_caption_srt, cut_clip, trim_rendered_clip

RATE = 44_100


def sung(notes, seconds_each, repeats, brightness=0.6):
    """A stand-in for a voice: notes with overtones and a light vibrato."""
    pieces = []
    for note in notes * repeats:
        t = np.arange(int(RATE * seconds_each)) / RATE
        pitch = 440 * 2 ** ((note - 69) / 12) * (1 + 0.005 * np.sin(2 * np.pi * 5.5 * t))
        phase = 2 * np.pi * np.cumsum(pitch) / RATE
        tone = sum(np.sin(phase * k) * brightness ** (k - 1) for k in range(1, 7))
        pieces.append(tone * np.minimum(1, t / 0.04) * np.minimum(1, (seconds_each - t) / 0.06))
    sound = np.concatenate(pieces)
    return sound / np.abs(sound).max() * 0.5


def write_wav(path, sound):
    with wave.open(str(path), "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(RATE)
        out.writeframes((sound * 32767).astype("<i2").tobytes())


MAJOR = [60, 64, 67, 72, 67, 64, 62, 65, 69, 67]
MINOR = [57, 60, 64, 69, 64, 60, 59, 62, 65, 64]


class CutListTests(unittest.TestCase):
    def test_split_cut_and_put_back(self):
        parts = cuts.CutList(20)
        self.assertTrue(parts.split(5))
        self.assertTrue(parts.split(9))
        self.assertTrue(parts.toggle(1))
        self.assertEqual(parts.keep_ranges(), [(0.0, 5.0), (9.0, 20.0)])
        self.assertEqual(parts.kept_seconds(), 16)
        self.assertTrue(parts.toggle(1))
        # Splits alone change nothing in the saved clip.
        self.assertEqual(parts.keep_ranges(), [(0.0, 20.0)])

    def test_undo_and_redo(self):
        parts = cuts.CutList(20)
        parts.split(5)
        parts.toggle(0)
        parts.undo()
        self.assertEqual(parts.removed, [False, False])
        parts.redo()
        self.assertEqual(parts.keep_ranges(), [(5.0, 20.0)])
        parts.undo()
        parts.undo()
        self.assertEqual(parts.edges, [0.0, 20.0])
        self.assertFalse(parts.can_undo)

    def test_refuses_tiny_parts_and_an_empty_clip(self):
        parts = cuts.CutList(4)
        self.assertFalse(parts.split(0.1))
        self.assertTrue(parts.split(3.5))
        self.assertFalse(parts.toggle(0))  # would leave half a second
        parts.set_trim(start=9)
        self.assertGreaterEqual(parts.end - parts.start, 1)

    def test_playing_jumps_over_what_is_cut(self):
        parts = cuts.CutList(20)
        parts.split(5)
        parts.split(9)
        parts.toggle(1)
        parts.set_trim(end=18)
        self.assertEqual(parts.next_kept(3), 3)
        self.assertEqual(parts.next_kept(6), 9)
        self.assertIsNone(parts.next_kept(18))
        self.assertEqual(parts.to_output(10), 6)

    def test_ranges_from_the_window_are_checked(self):
        self.assertEqual(cuts.clean_ranges([[0, 4], [6, 99]], 10), [(0.0, 4.0), (6.0, 10.0)])
        with self.assertRaises(ValueError):
            cuts.clean_ranges([[0, 4], [3, 9]], 10)
        with self.assertRaises(ValueError):
            cuts.clean_ranges([[0, 0.5]], 10)


class CutCaptionsAndClipTests(unittest.TestCase):
    SRT = (
        "1\n00:00:00,000 --> 00:00:03,000\nbefore the cut\n\n"
        "2\n00:00:04,000 --> 00:00:06,000\ninside the cut\n\n"
        "3\n00:00:07,000 --> 00:00:09,000\nafter the cut\n"
    )

    def test_captions_move_onto_the_shorter_timeline(self):
        cues = srt_edit.parse_cues(cut_caption_srt(self.SRT, [(0, 3.5), (6.5, 10)]))
        self.assertEqual([cue["text"] for cue in cues], ["before the cut", "after the cut"])
        self.assertAlmostEqual(cues[1]["start"], 4.0)
        self.assertAlmostEqual(cues[1]["end"], 6.0)

    def test_a_caption_with_a_cut_inside_stays_one(self):
        cues = srt_edit.parse_cues(cut_caption_srt(self.SRT, [(0, 1), (2, 3.5)]))
        self.assertEqual(len(cues), 1)
        self.assertAlmostEqual(cues[0]["end"], 2.0)

    def test_a_caption_loses_the_words_that_were_cut(self):
        srt = "1\n00:00:00,000 --> 00:00:03,000\nso if we do want to\n"
        words = [
            {"start": a, "end": b, "text": text}
            for a, b, text in (
                (0, 0.4, "so"), (0.4, 0.6, "if"), (0.6, 0.8, "we"),
                (0.8, 1.2, "do"), (1.2, 2, "want"), (2, 3, "to"),
            )
        ]  # fmt: skip
        self.assertEqual(srt_edit.parse_cues(cut_caption_srt(srt, [(1.2, 9)], words))[0]["text"], "want to")
        # A cut inside: one caption with the words on both sides.
        cues = srt_edit.parse_cues(cut_caption_srt(srt, [(0, 0.6), (1.2, 9)], words))
        self.assertEqual([cue["text"] for cue in cues], ["so if want to"])
        # A rewritten caption shares its time by the length of its words.
        self.assertEqual(
            srt_edit.parse_cues(cut_caption_srt(srt, [(1.5, 9)]))[0]["text"], "do want to"
        )

    def test_a_trim_never_leaves_half_a_word(self):
        clip = {"start": 100.0, "end": 110.0, "duration": 10.0}
        words = [{"start": 2.0, "end": 2.6, "text": "want"}, {"start": 8.0, "end": 8.6, "text": "this"}]
        with patch.object(clip_engine.effects, "_levels", return_value=None):
            moved = clip_engine.whole_word_ranges({**clip, "source_video": "x"}, [(2.1, 8.5)], words)
            self.assertEqual(moved, [(2.0, 8.6)])
            moved = clip_engine.whole_word_ranges({**clip, "source_video": "x"}, [(2.5, 8.1)], words)
            self.assertEqual(moved, [(2.6, 8.0)])
        # Between words, and without word times, the trim stays as chosen.
        self.assertEqual(clip_engine.whole_word_ranges(clip, [(1.0, 7.0)], words), [(1.0, 7.0)])
        self.assertEqual(clip_engine.whole_word_ranges(clip, [(2.1, 8.5)], []), [(2.1, 8.5)])

    def test_a_cut_clip_becomes_a_stitched_clip(self):
        clip = {"start": 100.0, "end": 120.0, "duration": 20.0}
        updated = cut_clip(clip, [(0.0, 5.0), (9.0, 18.0)])
        self.assertEqual(
            updated["segments"], [{"start": 100.0, "end": 105.0}, {"start": 109.0, "end": 118.0}]
        )
        self.assertEqual(updated["duration"], 14.0)
        # Trimming back to one part clears the saved list.
        self.assertEqual(cut_clip(updated, [(0.0, 4.0)])["segments"], [])


class SavePlanTests(unittest.TestCase):
    def test_only_the_sound_never_changes_the_look(self):
        plan = srt_edit.plan_clip_edit("a", "a", 10, 0, 10, True, True)
        self.assertEqual(plan["action"], "sound")

    def test_a_cut_inside_the_clip_counts_as_a_trim(self):
        plan = srt_edit.plan_clip_edit("a", "a", 10, 0, 10, False, False, True)
        self.assertEqual((plan["action"], plan["trimmed"]), ("trim", True))


class ToneTests(unittest.TestCase):
    def tone(self, notes, seconds, repeats, title=""):
        sound = sung(notes, seconds, repeats)[::4]
        return nasheeds.tone_from(nasheeds.measure(sound), title)

    def test_the_sound_decides_when_the_title_says_nothing(self):
        self.assertEqual(self.tone(MAJOR, 0.22, 10), "cheerful")
        self.assertEqual(self.tone(MINOR, 0.22, 10), "motivating")
        self.assertEqual(self.tone(MAJOR, 1.4, 2), "calm")
        self.assertEqual(self.tone(MINOR, 1.6, 2), "reflective")

    def test_a_clear_title_decides(self):
        real = {"onsets": 1.84, "brightness": 338.0, "major": -0.037}  # measured from a real one
        self.assertEqual(nasheeds.tone_from(real, "Happy Days"), "cheerful")
        self.assertEqual(self.tone(MINOR, 1.6, 2, "Victory March"), "motivating")
        self.assertEqual(self.tone(MAJOR, 0.22, 10, "Peaceful Contemplation"), "calm")

    def test_silence_is_refused(self):
        with self.assertRaises(ValueError):
            nasheeds.measure(np.zeros(40_000))


class MatchTests(unittest.TestCase):
    def test_what_is_said_decides_the_tone(self):
        for words, tone in (
            ("we laughed and smiled, such joy and good humor", "cheerful"),
            ("build strong institutions and unite with courage", "motivating"),
            ("be patient, find peace and tranquility in dhikr", "calm"),
            ("death and the grave, repent before the judgment", "reflective"),
        ):
            match = nasheeds.clip_tone(words)
            self.assertEqual(match["tone"], tone, words)
            self.assertTrue(match["words"])

    def test_common_lecture_words_do_not_outweigh_the_subject(self):
        match = nasheeds.clip_tone("the community leader spoke of his death and our grief")
        self.assertEqual(match["tone"], "reflective")

    def test_no_known_words_means_calm(self):
        self.assertEqual(nasheeds.clip_tone("xyz " * 50, seconds=10)["tone"], "calm")

    def test_pick_prefers_unused_then_the_nearest_tone(self):
        items = [{"id": name, "tone": tone} for name, tone in (("a", "calm"), ("b", "calm"))]
        first = lambda found: found[0]  # noqa: E731
        self.assertEqual(nasheeds.pick(items, "calm", ["a"], choose=first)["id"], "b")
        self.assertEqual(nasheeds.pick(items, "calm", [], "a", first)["id"], "b")
        self.assertEqual(nasheeds.pick(items, "reflective", choose=first)["id"], "a")
        self.assertEqual(nasheeds.pick(items[:1], "calm", ["a"], "a", first)["id"], "a")
        self.assertIsNone(nasheeds.pick([], "calm"))


class VolumeTests(unittest.TestCase):
    def test_recommended_level_is_well_below_the_speaker(self):
        sound = {**audio_mix.DEFAULT_SOUND, "nasheed": "a.mp3"}
        self.assertAlmostEqual(audio_mix.below_speaker_db(sound), 18.0)
        self.assertAlmostEqual(audio_mix.below_speaker_db({**sound, "volume": 100}), 6.0)
        self.assertEqual(audio_mix.nasheed_gain(0), 0.0)
        self.assertEqual(audio_mix.speaker_gain(150), 1.5)

    def test_saved_values_are_kept_in_range(self):
        sound = audio_mix.normalized({"speaker": 900, "nasheed": "../../x.mp3", "volume": "bad"})
        self.assertEqual(sound["speaker"], 200)
        self.assertEqual(sound["nasheed"], "x.mp3")
        self.assertEqual(sound["volume"], audio_mix.RECOMMENDED)
        self.assertEqual(audio_mix.normalized(None), audio_mix.DEFAULT_SOUND)
        self.assertEqual(audio_mix.normalized({"nasheed": "x.mp3", "start": 41.6})["start"], 42)
        self.assertEqual(audio_mix.normalized({"nasheed": "x.mp3", "start": -3})["start"], 0)
        self.assertEqual(audio_mix.normalized({"start": 30})["start"], 0)  # no nasheed
        # Clips saved before 2.9.65 may still carry the removed Arabic setting.
        self.assertNotIn("pause_arabic", audio_mix.normalized({"pause_arabic": False}))

    def test_the_nasheed_starts_where_it_was_asked_to(self):
        rate = audio_mix.STEM_RATE
        # Ten seconds whose value says which moment is heard, after 1 s of silence.
        moment = np.linspace(0.1, 1.0, 10 * rate, dtype=np.float32)
        sound = np.repeat(np.concatenate([np.zeros(rate, np.float32), moment])[:, None], 2, 1)
        heard = audio_mix._looped(sound, 3 * rate, 5 * rate)
        np.testing.assert_allclose(heard[:, 0], moment[4 * rate : 7 * rate])
        # Near the end it goes on from the top, without a gap.
        long = audio_mix._looped(sound, 12 * rate, 8 * rate)
        self.assertEqual(len(long), 12 * rate)
        np.testing.assert_allclose(long[: 2 * rate, 0], moment[7 * rate : 9 * rate])
        self.assertGreater(float(long[:, 0].min()), 0.05)
        # Past the end still leaves two seconds.
        self.assertAlmostEqual(float(audio_mix._looped(sound, rate, 99 * rate)[0, 0]), 0.82, 2)
        # From the top nothing is different.
        np.testing.assert_array_equal(
            audio_mix._looped(sound, 12 * rate), audio_mix._looped(sound, 12 * rate, rate // 2)
        )

    def test_one_level_all_through_and_eased_at_both_ends(self):
        curve = audio_mix._eased(12 * audio_mix.STEM_RATE)
        middle = curve[2 * audio_mix.STEM_RATE : 10 * audio_mix.STEM_RATE]
        self.assertEqual((middle.min(), middle.max()), (1.0, 1.0))  # no rise in pauses
        self.assertLess(max(curve[0], curve[-1]), 0.1)


class DefaultVolumeTests(unittest.TestCase):
    def test_the_saved_default_is_kept_in_range(self):
        for saved, used in ((35, 35), (0, 5), (900, 100), ("loud", 50), (None, 50)):
            with patch.object(settings, "load_settings", return_value={"nasheed_volume": saved}):
                self.assertEqual(settings.default_nasheed_volume(), used, saved)


class EditorPipeTests(unittest.TestCase):
    def test_loading_and_ffmpeg_work_while_the_editor_waits_for_the_app(self):
        """The editor froze when numpy loaded while it waited on its pipe (2.9.58)."""
        code = (
            "import time\n"
            "from PySide6.QtCore import QCoreApplication, Qt\n"
            "from mwn_app import media_preview, nasheeds\n"
            "app = QCoreApplication([])\n"
            "reader = media_preview._StdinReader(); got = []\n"
            "reader.message.connect(got.append, Qt.ConnectionType.DirectConnection)\n"
            "reader.start(); time.sleep(0.5)\n"
            "import numpy\n"
            "nasheeds.run_ffmpeg(['-version'], timeout=10)\n"
            "print('ready', flush=True)\n"
            "end = time.time() + 10\n"
            "while not got and time.time() < end: time.sleep(0.05)\n"
            "print(got[0]['srt'], flush=True)\n"
        )
        process = subprocess.Popen(
            [sys.executable, "-B", "-X", "utf8", "-c", code],
            cwd=Path(__file__).resolve().parents[1],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        self.addCleanup(process.stdout.close)
        self.addCleanup(process.stdin.close)
        self.addCleanup(process.wait)
        self.addCleanup(process.kill)
        lines = []
        reading = threading.Thread(
            target=lambda: lines.append(process.stdout.readline().strip()), daemon=True
        )
        reading.start()
        reading.join(25)
        self.assertEqual(lines, [b"ready"], "the editor froze")
        message = srt_edit.encode_message({"type": "captions", "srt": "سلام"})
        process.stdin.write(message.encode("utf-8"))
        process.stdin.flush()
        self.assertEqual(process.stdout.readline().decode("utf-8").strip(), "سلام")


class LibraryAndMixTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        library = patch.object(nasheeds, "NASHEED_DIR", self.root / "nasheeds")
        library.start()
        self.addCleanup(library.stop)
        write_wav(self.root / "01 Morning Track.wav", sung(MAJOR, 1.2, 1))

    def make_clip(self, seconds=8):
        """A small video whose speaker is a steady stand-in voice."""
        speech, path = self.root / "speech.wav", self.root / "Reel.mp4"
        write_wav(speech, sung(MINOR, seconds / 10, 1))
        audio_mix._ffmpeg(
            ["-f", "lavfi", "-i", f"testsrc=size=108x192:rate=30:duration={seconds}",
             "-i", str(speech), "-shortest", "-c:v", "libx264", "-pix_fmt", "yuv420p",
             "-c:a", "aac", str(path)],
            "test clip",
        )  # fmt: skip
        return {"path": str(path), "duration": seconds, "start": 0.0, "end": float(seconds)}

    def test_zip_import_skips_other_files_and_repeats(self):
        pack = self.root / "pack.zip"
        with zipfile.ZipFile(pack, "w") as archive:
            archive.write(self.root / "01 Morning Track.wav", "pack/01 Morning Track.wav")
            archive.writestr("../../outside.wav", b"not sound")
            archive.writestr("licence.txt", "terms")
        result = nasheeds.add([pack])
        self.assertEqual(result["added"], ["01 Morning Track.wav"])
        self.assertEqual(result["failed"], ["outside.wav: no sound could be read from this file"])
        self.assertFalse((self.root.parent / "outside.wav").exists())
        self.assertIn("already in the library", nasheeds.add([pack])["failed"][0])
        item = nasheeds.library()[0]
        self.assertEqual((item["title"], item["tone"]), ("Morning Track", "calm"))

    def test_listening_makes_a_short_sound_file(self):
        listen = setup_nasheeds.Listen()
        self.addCleanup(listen.folder.cleanup)
        wav = listen.prepare(self.root / "01 Morning Track.wav")
        self.assertGreater(len(nasheeds.decode(wav, 8000)), 8000 * 10)

    def test_the_users_tone_is_kept(self):
        nasheeds.add([self.root / "01 Morning Track.wav"])
        nasheeds.set_tone("01 Morning Track.wav", "reflective")
        with patch.object(nasheeds, "ANALYSIS_VERSION", 99):
            self.assertEqual(nasheeds.library()[0]["tone"], "reflective")
        nasheeds.remove("01 Morning Track.wav")
        self.assertEqual(nasheeds.library(), [])

    def test_mix_change_and_remove_without_mixing_twice(self):
        nasheeds.add([self.root / "01 Morning Track.wav"])
        clip = self.make_clip()
        path = Path(clip["path"])
        before = nasheeds.decode(path, 16_000)
        clip["sound"] = {"nasheed": "01 Morning Track.wav"}
        audio_mix.apply_sound(clip)
        kept = audio_mix.speech_path(path).read_bytes()
        self.assertEqual(clip["sound"]["title"], "Morning Track")
        self.assertFalse(np.allclose(nasheeds.decode(path, 16_000)[: len(before)], before))
        clip["sound"]["speaker"] = 50
        audio_mix.apply_sound(clip)
        self.assertEqual(audio_mix.speech_path(path).read_bytes(), kept)
        clip["sound"] = {}
        audio_mix.apply_sound(clip)
        self.assertFalse(audio_mix.speech_path(path).exists())
        np.testing.assert_allclose(nasheeds.decode(path, 16_000)[: len(before)], before, atol=1e-4)

    def test_speaker_volume_alone(self):
        clip = self.make_clip(4)
        before = nasheeds.loudness(clip["path"])
        clip["sound"] = {"speaker": 50}
        audio_mix.apply_sound(clip)
        self.assertAlmostEqual(nasheeds.loudness(clip["path"]), before - 6, delta=0.8)

    def test_the_nasheed_is_mixed_at_the_promised_distance(self):
        nasheeds.add([self.root / "01 Morning Track.wav"])
        clip = self.make_clip()
        stem = audio_mix.build_stem(
            clip["path"], nasheeds.library()[0], self.root / "stem.wav"
        )
        speaker = nasheeds.loudness(clip["path"])
        self.assertAlmostEqual(nasheeds.loudness(stem), speaker - 6, delta=0.5)

    def test_a_new_clip_gets_the_volume_from_setup(self):
        """From the saved setting to the sound in the finished file (2.15.2)."""
        nasheeds.add([self.root / "01 Morning Track.wav"])
        for percent in (20, 40, 80):
            clip = self.make_clip()
            clip.update({"path": str(Path(clip["path"])), "duration": 6})
            Path(clip["path"]).with_suffix(".srt").write_text(
                "1\n00:00:00,000 --> 00:00:02,000\nwords\n", "utf-8"
            )
            clip["srt"] = str(Path(clip["path"]).with_suffix(".srt"))
            with patch.object(settings, "SETTINGS_PATH", self.root / "settings.json"):
                settings.save_settings(nasheed_volume=percent)
                audio_mix.auto_nasheed(clip)
            self.assertEqual(clip["sound"]["volume"], percent)
            speaker = audio_mix.speech_path(clip["path"])
            # The nasheed at the slider's top, and how much of it is in the file.
            stem = audio_mix.build_stem(speaker, nasheeds.library()[0], self.root / "stem.wav")
            mixed, alone, full = (
                nasheeds.decode(path, 48_000)[:, 0] for path in (clip["path"], speaker, stem)
            )
            left = mixed - np.roll(alone, self.lag(mixed, alone))[: len(mixed)]
            full = np.roll(np.pad(full, (0, len(left)))[: len(left)], self.lag(left, full))
            part = float(np.dot(left, full) / np.dot(full, full))
            self.assertAlmostEqual(
                20 * np.log10(part), (percent - 100) * audio_mix.STEP_DB, delta=0.7, msg=percent
            )
            speaker.unlink()

    @staticmethod
    def lag(a, b):
        """How many samples the encoder put in front of ``a``."""
        size = 2 ** int(np.ceil(np.log2(2 * len(a))))
        found = np.fft.irfft(np.fft.rfft(a, size) * np.conj(np.fft.rfft(b, size)))
        place = int(np.argmax(found))
        return place - size if place > size // 2 else place

    def test_a_missing_nasheed_leaves_the_clip_alone(self):
        clip = self.make_clip(3)
        before = Path(clip["path"]).read_bytes()
        clip["sound"] = {"nasheed": "gone.mp3"}
        with self.assertRaises(RuntimeError):
            audio_mix.apply_sound(clip)
        self.assertEqual(Path(clip["path"]).read_bytes(), before)
        self.assertFalse(audio_mix.speech_path(clip["path"]).exists())

    def test_cutting_a_mixed_clip_uses_the_clean_speaker(self):
        nasheeds.add([self.root / "01 Morning Track.wav"])
        clip = self.make_clip()
        clean = nasheeds.decode(clip["path"], 16_000)[:, 0]
        clip["sound"] = {"nasheed": "01 Morning Track.wav", "volume": 100}
        audio_mix.apply_sound(clip)
        trim_rendered_clip(clip, 1, 7, ranges=[(1.0, 3.0), (5.0, 7.0)])
        self.assertFalse(audio_mix.speech_path(clip["path"]).exists())
        after = nasheeds.decode(clip["path"], 16_000)[:, 0]
        self.assertAlmostEqual(len(after) / 16_000, 4.0, delta=0.15)
        wanted = np.concatenate([clean[16_000:48_000], clean[80_000:112_000]])
        size = min(len(after), len(wanted))
        self.assertGreater(np.corrcoef(after[:size], wanted[:size])[0, 1], 0.95)

    def test_new_clips_get_one_only_when_the_library_has_any(self):
        clip = {**self.make_clip(4), "srt": str(self.root / "Reel.srt")}
        Path(clip["srt"]).write_text(
            "1\n00:00:00,000 --> 00:00:03,000\npeace and tranquility\n", encoding="utf-8"
        )
        self.assertNotIn("sound", audio_mix.auto_nasheed(clip))
        nasheeds.add([self.root / "01 Morning Track.wav"])
        with patch.object(audio_mix, "default_nasheed_volume", return_value=35):
            audio_mix.auto_nasheed(clip)
        self.assertEqual(clip["sound"]["volume"], 35)  # the level chosen in Setup
        self.assertEqual(audio_mix.recognised_title(clip["sound"]), "Morning Track · Calm")


if __name__ == "__main__":
    unittest.main()
