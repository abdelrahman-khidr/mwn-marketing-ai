"""Instagram Reel publishing against a fake Instagram API (no network)."""

import io
import json
import os
import tempfile
import unittest
import urllib.error
import urllib.parse
from pathlib import Path
from unittest.mock import patch

from mwn_app import instagram

TOKEN = "test-token-not-real"


class FakeResponse(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *_exc):
        self.close()


class FakeInstagram:
    """Answers like graph.instagram.com / rupload.facebook.com and records calls."""

    def __init__(self, statuses=("IN_PROGRESS", "FINISHED"), account_id="17841400000000001"):
        self.calls = []
        self.statuses = list(statuses)
        self.account_id = account_id

    def __call__(self, request, timeout=None):
        url = request.full_url
        parsed = urllib.parse.urlparse(url)
        query = dict(urllib.parse.parse_qsl(parsed.query))
        form = {}
        if (
            request.data
            and request.get_header("Content-type") == "application/x-www-form-urlencoded"
        ):
            form = dict(urllib.parse.parse_qsl(request.data.decode()))
        self.calls.append((request.get_method(), parsed, query, form, request))
        path = parsed.path
        if path.endswith("/me"):
            return self._json({"user_id": self.account_id, "username": "mwn_test"})
        if path.endswith("/media") and request.get_method() == "POST":
            return self._json(
                {"id": "C123", "uri": "https://rupload.facebook.com/ig-api-upload/v23.0/C123"}
            )
        if parsed.netloc == "rupload.facebook.com":
            return self._json({"success": True, "message": "Upload successful."})
        if path.endswith("/C123"):
            return self._json({"status_code": self.statuses.pop(0), "status": "details"})
        if path.endswith("/media_publish"):
            return self._json({"id": "M999"})
        if path.endswith("/M999"):
            return self._json({"permalink": "https://www.instagram.com/reel/abc/"})
        raise AssertionError(f"unexpected call {request.get_method()} {url}")

    @staticmethod
    def _json(payload):
        return FakeResponse(json.dumps(payload).encode())


class PublishReelTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.video = Path(self.folder.name) / "Instagram Reel 01.mp4"
        self.video.write_bytes(b"\x00\x00\x00\x18ftypmp42" + b"x" * 2000)
        env = {"INSTAGRAM_ACCESS_TOKEN": TOKEN}
        self.env = patch.dict(os.environ, env)
        self.env.start()
        os.environ.pop("INSTAGRAM_USER_ID", None)
        self.no_sleep = patch.object(instagram, "_sleep", lambda _s: None)
        self.no_sleep.start()

    def tearDown(self):
        self.no_sleep.stop()
        self.env.stop()
        self.folder.cleanup()

    def test_publishes_reel_with_resumable_upload(self):
        fake = FakeInstagram()
        progress = []
        with patch.object(instagram, "_urlopen", fake):
            result = instagram.publish_reel(
                self.video, "Great clip.\n\n#one #two", lambda p, d: progress.append(p)
            )
        self.assertEqual(
            result,
            {
                "media_id": "M999",
                "permalink": "https://www.instagram.com/reel/abc/",
                "username": "mwn_test",
            },
        )
        steps = [(method, parsed.path.rsplit("/", 1)[-1]) for method, parsed, *_ in fake.calls]
        self.assertEqual(
            steps,
            [
                ("GET", "me"),
                ("POST", "media"),
                ("POST", "C123"),
                ("GET", "C123"),
                ("GET", "C123"),
                ("POST", "media_publish"),
                ("GET", "M999"),
            ],
        )
        _m, _p, _q, create, _r = fake.calls[1]
        self.assertEqual(create["media_type"], "REELS")
        self.assertEqual(create["upload_type"], "resumable")
        self.assertEqual(create["caption"], "Great clip.\n\n#one #two")
        self.assertEqual(create["share_to_feed"], "true")
        upload = fake.calls[2][4]
        self.assertEqual(upload.get_header("Authorization"), f"OAuth {TOKEN}")
        self.assertEqual(upload.get_header("Offset"), "0")
        self.assertEqual(upload.get_header("File_size"), str(self.video.stat().st_size))
        self.assertEqual(upload.data, self.video.read_bytes())
        # The token is sent in POST bodies, never in a POST URL.
        for method, parsed, *_ in fake.calls:
            if method == "POST":
                self.assertNotIn(TOKEN, parsed.query)
        self.assertEqual(progress[-1], 100)
        self.assertEqual(progress, sorted(progress))

    def test_missing_token_explains_setup(self):
        os.environ.pop("INSTAGRAM_ACCESS_TOKEN")
        with self.assertRaisesRegex(instagram.InstagramError, "INSTAGRAM_ACCESS_TOKEN"):
            instagram.publish_reel(self.video, "x")
        self.assertFalse(instagram.is_configured())

    def test_expired_token_gets_a_clear_message(self):
        def expired(request, timeout=None):
            body = json.dumps({"error": {"message": "Session has expired", "code": 190}}).encode()
            raise urllib.error.HTTPError(request.full_url, 400, "Bad", {}, io.BytesIO(body))

        with patch.object(instagram, "_urlopen", expired):
            with self.assertRaisesRegex(instagram.InstagramError, "expired.*60 days"):
                instagram.publish_reel(self.video, "x")

    def test_processing_error_stops_before_publishing(self):
        fake = FakeInstagram(statuses=("IN_PROGRESS", "ERROR"))
        with patch.object(instagram, "_urlopen", fake):
            with self.assertRaisesRegex(instagram.InstagramError, "could not process"):
                instagram.publish_reel(self.video, "x")
        self.assertNotIn(
            "media_publish", [parsed.path.rsplit("/", 1)[-1] for _m, parsed, *_ in fake.calls]
        )

    def test_caption_limits_are_checked_before_any_upload(self):
        fake = FakeInstagram()
        with patch.object(instagram, "_urlopen", fake):
            with self.assertRaisesRegex(instagram.InstagramError, "2200"):
                instagram.publish_reel(self.video, "x" * 2201)
            with self.assertRaisesRegex(instagram.InstagramError, "30"):
                instagram.publish_reel(self.video, " ".join(f"#t{n}" for n in range(31)))
        self.assertEqual(fake.calls, [])

    def test_wrong_user_id_is_reported(self):
        os.environ["INSTAGRAM_USER_ID"] = "123"
        with patch.object(instagram, "_urlopen", FakeInstagram()):
            with self.assertRaisesRegex(instagram.InstagramError, "INSTAGRAM_USER_ID"):
                instagram.publish_reel(self.video, "x")


if __name__ == "__main__":
    unittest.main()
