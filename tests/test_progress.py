import contextlib
import io
import unittest
from pathlib import Path
from unittest.mock import patch

from mwn_app import health, transcription
from mwn_app.progress import Progress


class ProgressTests(unittest.TestCase):
    def setUp(self):
        self.now = 0.0
        self.progress = Progress(10, clock=lambda: self.now)

    def test_an_estimate_grows_but_never_claims_to_be_finished(self):
        seen = []
        for self.now in (0, 2, 5, 10, 30, 10_000):
            seen.append(self.progress.value())
        self.assertEqual(seen[0], 0)
        self.assertEqual(seen, sorted(seen))
        self.assertGreater(seen[3], 60)
        self.assertLess(seen[-1], 100)

    def test_counted_steps_set_the_percentage(self):
        self.progress.report(1, 4)
        self.assertEqual(self.progress.value(), 25)
        self.now = 1000
        self.assertLess(self.progress.value(), 50)
        self.progress.report(4, 4)
        self.assertEqual(self.progress.value(), 100)

    def test_the_percentage_never_goes_back(self):
        self.now = 20
        before = self.progress.value()
        self.progress.report(0, 8)
        self.assertEqual(self.progress.value(), before)


class EveryJobShowsAPercentageTests(unittest.TestCase):
    def test_no_bar_slides_back_and_forth(self):
        app = Path(__file__).resolve().parent.parent / "mwn_app"
        for source in app.glob("*.py"):
            self.assertNotIn("indeterminate", source.read_text(encoding="utf-8"), source.name)

    def test_health_check_counts_its_checks(self):
        ok = health.Check("a", "A", "ok", "")
        seen = []
        with patch.object(health, "CHECKS", (("A", lambda: ok), ("B", lambda: 1 / 0))):
            health.run(lambda done, total: seen.append((done, total)))
        self.assertEqual(seen, [(0, 2), (1, 2)])

    def test_the_bar_moves_while_the_speech_model_loads(self):
        sent = []
        with patch.object(transcription, "emit", lambda *item: sent.append(item)):
            with contextlib.redirect_stdout(io.StringIO()):
                with transcription.estimated_bar(0.5):
                    transcription.time.sleep(0.8)
            count = len(sent)
            transcription.time.sleep(0.6)
        self.assertTrue(sent and sent[0][0] == "bar" and 0 < sent[0][1] < 100)
        self.assertEqual(len(sent), count, "nothing is sent once the work is over")


if __name__ == "__main__":
    unittest.main()
