"""The Setup tab's logic: saved keys, free tests and the health check (2.9.53).

Services are faked and the network is blocked. Keys are saved under a name of
their own in Windows Credential Manager and removed again.
"""

import json
import os
import sys
import tempfile
import unittest
import uuid
from datetime import date, datetime, timedelta
from pathlib import Path
from unittest import mock

from mwn_app import cli, config, connections, health, instagram, keys, settings

EMPTY = {name: "" for name in keys.NAMES}
OPENAI = "sk-made-up-openai-key"
ACCOUNT = "0123456789abcdef0123456789abcdef"


class Isolated(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.windows: dict[str, str] = {}
        for patch in (
            mock.patch.dict(os.environ, EMPTY),
            mock.patch.object(keys, "PREFIX", f"MWN Marketing AI test {uuid.uuid4().hex}/"),
            mock.patch.object(keys, "windows_value", lambda name: self.windows.get(name, "")),
            mock.patch.object(settings, "SETTINGS_PATH", self.folder / "settings.json"),
            mock.patch("urllib.request.OpenerDirector.open", side_effect=OSError("blocked")),
        ):
            patch.start()
            self.addCleanup(patch.stop)
        # runs before the patches above are undone
        self.addCleanup(lambda: [keys._delete(name) for name in keys.NAMES])


@unittest.skipUnless(sys.platform == "win32", "Windows Credential Manager")
class KeyTests(Isolated):
    def test_a_saved_key_is_used_at_once_and_after_a_restart(self):
        keys.save({"OPENAI_API_KEY": OPENAI})
        self.assertEqual(keys.value("OPENAI_API_KEY"), OPENAI)
        self.assertEqual(keys.source("OPENAI_API_KEY"), "app")
        self.assertLess(
            abs((datetime.now().astimezone() - keys.saved_at("OPENAI_API_KEY")).total_seconds()), 60
        )
        os.environ["OPENAI_API_KEY"] = ""  # a new process
        keys.load()
        self.assertEqual(keys.value("OPENAI_API_KEY"), OPENAI)

    def test_a_key_from_windows_keeps_working_and_comes_back(self):
        self.windows["OPENAI_API_KEY"] = "sk-from-windows"
        os.environ["OPENAI_API_KEY"] = "sk-from-windows"
        keys.load()
        self.assertEqual(keys.source("OPENAI_API_KEY"), "windows")
        self.assertEqual(keys.value("OPENAI_API_KEY"), "sk-from-windows")
        keys.save({"OPENAI_API_KEY": OPENAI})
        keys.refresh()  # the app's own key stays first
        self.assertEqual(keys.value("OPENAI_API_KEY"), OPENAI)
        keys.remove(["OPENAI_API_KEY"])
        self.assertEqual(keys.value("OPENAI_API_KEY"), "sk-from-windows")

    def test_removing_the_only_key_leaves_none(self):
        keys.save({"INSTAGRAM_ACCESS_TOKEN": "made-up-token-1"})
        keys.remove(["INSTAGRAM_ACCESS_TOKEN"])
        keys.remove(["INSTAGRAM_ACCESS_TOKEN"])  # twice is fine
        self.assertEqual(keys.source("INSTAGRAM_ACCESS_TOKEN"), "")
        self.assertNotIn("INSTAGRAM_ACCESS_TOKEN", os.environ)

    def test_a_key_added_in_windows_is_found_without_a_restart(self):
        self.windows["INSTAGRAM_ACCESS_TOKEN"] = "added-just-now"
        keys.refresh()
        self.assertEqual(keys.value("INSTAGRAM_ACCESS_TOKEN"), "added-just-now")

    def test_the_app_and_its_workers_load_saved_keys_first(self):
        keys.save({"OPENAI_API_KEY": OPENAI})
        os.environ["OPENAI_API_KEY"] = ""
        seen = []
        with mock.patch(
            "mwn_app.transcription.run_clip_job",
            side_effect=lambda *_a: seen.append(keys.value("OPENAI_API_KEY")),
        ):
            cli.main(["--extract-clips", json.dumps({"project_dir": "x"})])
        self.assertEqual(seen, [OPENAI])


class PastedKeyTests(unittest.TestCase):
    def test_common_ways_of_pasting(self):
        for pasted in (
            f"  {OPENAI}\n",
            f'"{OPENAI}"',
            f"OPENAI_API_KEY={OPENAI}",
            f"Bearer {OPENAI}",
        ):
            self.assertEqual(keys.cleaned("OPENAI_API_KEY", pasted), OPENAI)

    def test_what_cannot_be_a_key_is_explained(self):
        for name, pasted, reason in (
            ("OPENAI_API_KEY", "  ", "Paste the key"),
            ("OPENAI_API_KEY", "https and some words", "spaces"),
            ("OPENAI_API_KEY", "sk-pr...x8Qz-shortened", "shortened"),
            ("OPENAI_API_KEY", "sk-****************", "shortened"),
            ("OPENAI_API_KEY", "sk-12", "too short"),
            ("OPENAI_API_KEY", "x" * 3000, "too long"),
        ):
            with self.subTest(pasted[:20]), self.assertRaisesRegex(keys.KeyProblem, reason):
                keys.cleaned(name, pasted)


class ConnectionTests(Isolated):
    def answer(self, status, payload=None):
        return mock.patch.object(connections, "_get", return_value=(status, payload or {}))

    def test_openai(self):
        needed = [{"id": config.OPENAI_RESPONSE_MODEL}]
        values = {"OPENAI_API_KEY": OPENAI}
        for status, payload, state in (
            (200, {"data": needed}, "ok"),
            (200, {"data": [{"id": "another-model"}]}, "warn"),
            (401, None, "bad"),
            (403, None, "warn"),
            (429, None, "warn"),
            (500, None, "warn"),
        ):
            with self.subTest(status=status, state=state), self.answer(status, payload) as get:
                result = connections.test("openai", values)
                self.assertEqual(result.state, state)
                self.assertNotIn(OPENAI, result.text)
                self.assertEqual(get.call_args.args, ("https://api.openai.com/v1/models", OPENAI))

    def test_the_request_is_a_get_and_never_follows_a_redirect(self):
        with mock.patch("urllib.request.build_opener") as build:
            response = build.return_value.open.return_value.__enter__.return_value
            response.status, response.read.return_value = 200, b"not json"
            self.assertEqual(connections._get("https://example.com/v1", "k"), (200, {}))
        build.assert_called_once_with(connections._NoRedirect)
        request = build.return_value.open.call_args.args[0]
        self.assertEqual((request.get_method(), request.data), ("GET", None))

    def test_instagram(self):
        values = {"INSTAGRAM_ACCESS_TOKEN": "made-up-token"}
        for effect, state, text in (
            ([{"user_id": "1", "username": "mwn"}], "ok", "@mwn"),
            (instagram._friendly_error(400, {"error": {"code": 190}}, "x"), "bad", "expired"),
            (instagram._friendly_error(400, {"error": {"code": 4}}, "x"), "warn", "later"),
            (instagram.InstagramUnreachable("offline"), "warn", "internet"),
        ):
            with self.subTest(text), mock.patch.object(instagram, "account", side_effect=effect):
                result = connections.test("instagram", values)
                self.assertEqual(result.state, state)
                self.assertIn(text, result.text)

    def test_no_internet_is_not_blamed_on_the_key(self):
        for item in connections.SERVICES:
            values = {name: ACCOUNT for name in item.names}
            result = connections.test(item.id, values)
            self.assertEqual(result.state, "warn", item.id)
            self.assertIn("internet", result.text)

    def test_the_card_follows_the_key(self):
        self.assertEqual(connections.status("openai").state, "off")
        os.environ["OPENAI_API_KEY"] = OPENAI
        self.assertEqual(connections.status("openai").state, "new")
        connections.remember("openai", connections.Result("ok", "The key works."))
        self.assertEqual(connections.status("openai").label, "Connected")
        saved = (self.folder / "settings.json").read_text(encoding="utf-8")
        self.assertNotIn(OPENAI, saved)
        os.environ["OPENAI_API_KEY"] = OPENAI + "-changed"
        self.assertEqual(connections.status("openai").state, "new")
        connections.remember("openai", connections.Result("bad", "Refused."))
        self.assertEqual(connections.status("openai").label, "Problem")
        connections.forget("openai")
        self.assertEqual(connections.status("openai").state, "new")

    def test_an_instagram_token_is_renewed_in_time(self):
        os.environ["INSTAGRAM_ACCESS_TOKEN"] = "made-up-token"
        connections.remember("instagram", connections.Result("ok", "Connected to @mwn."))
        for age, label in ((5, "Connected"), (55, "Renew soon"), (70, "Expired")):
            saved = datetime.now().astimezone() - timedelta(days=age)
            with self.subTest(label), mock.patch.object(keys, "saved_at", return_value=saved):
                self.assertEqual(connections.status("instagram").label, label)

    def test_every_key_belongs_to_one_service(self):
        named = [name for item in connections.SERVICES for name in item.names]
        self.assertEqual(sorted(named), sorted(keys.NAMES))


class HealthTests(unittest.TestCase):
    def test_a_complete_local_model_is_told_from_a_broken_one(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            manifest = root / "models/manifests/registry.ollama.ai/library/qwen3.5/4b"
            manifest.parent.mkdir(parents=True)
            (root / "models/blobs").mkdir()
            (root / "ollama").mkdir()
            (root / "ollama/ollama.exe").write_bytes(b"x")
            part = {"digest": "sha256:aa", "size": 4}
            manifest.write_text(json.dumps({"config": part, "layers": [part]}), "utf-8")
            with (
                mock.patch.object(health, "APP_DIR", root),
                mock.patch.object(health, "OLLAMA_MODELS_DIR", root / "models"),
            ):
                self.assertEqual(health._local_ai().fix, "repair")
                (root / "models/blobs/sha256-aa").write_bytes(b"12")
                self.assertEqual(health._local_ai().state, "warn")
                (root / "models/blobs/sha256-aa").write_bytes(b"1234")
                self.assertEqual(health._local_ai().state, "ok")

    def test_an_old_downloader_is_reported(self):
        with mock.patch.object(health.metadata, "version", return_value="2026.12.12"):
            self.assertEqual(health._downloader(date(2026, 12, 22)).state, "ok")
            old = health._downloader(date(2027, 3, 1))
        self.assertEqual((old.state, old.fix), ("warn", "update"))

    def test_the_downloader_update_says_what_it_found(self):
        def update(versions, site=None, pip=None):
            with (
                mock.patch.object(health.metadata, "version", side_effect=versions),
                mock.patch.object(health.subprocess, "run", side_effect=pip),
                mock.patch.object(health.urllib.request, "urlopen", site or mock.MagicMock()),
                mock.patch("builtins.print"),
            ):
                return health.update_downloader()

        newest = update(["2026.12.12", "2026.12.12"])
        self.assertIn("newest version", newest.text)
        self.assertEqual((newest.state, newest.fix), ("ok", ""))  # nothing left to press
        self.assertIn("Restart", update(["2026.12.12", "2027.1.2"]).text)
        # pip reports success offline too: that is not "newest".
        offline = update(["2026.12.12"] * 2, site=mock.Mock(side_effect=OSError("offline")))
        failed = update(["2026.12.12"], pip=OSError("no pip"))
        for result in (offline, failed):
            self.assertEqual((result.state, result.fix), ("warn", "update"))

    def test_disk_space(self):
        with mock.patch.object(health, "_folder_size", return_value=0):
            for free, state in ((100, "ok"), (10, "warn"), (2, "bad")):
                usage = mock.Mock(free=free * 1e9)
                with mock.patch.object(health.shutil, "disk_usage", return_value=usage):
                    self.assertEqual(health._disk().state, state)

    def test_no_graphics_card_is_not_a_problem(self):
        with mock.patch.object(health, "_graphics_card", return_value=""):
            self.assertEqual(health._graphics().state, "ok")

    def test_one_failing_check_does_not_stop_the_others(self):
        def broken():
            raise OSError("private path")

        with mock.patch.object(
            health, "CHECKS", (("One", broken), ("Two", lambda: health.Check("t", "Two", "ok", "")))
        ):
            first, second = health.run()
        self.assertEqual((first.state, second.state), ("warn", "ok"))
        self.assertNotIn("private", first.text)


if __name__ == "__main__":
    unittest.main()
