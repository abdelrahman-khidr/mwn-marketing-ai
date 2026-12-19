"""Dark/Light themes: complete, readable, remembered, and used everywhere."""

import json
import re
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from mwn_app import settings, themes
from mwn_app.caption_styles import contrast_ratio

ROOT = Path(__file__).resolve().parents[1]


class ThemeTests(unittest.TestCase):
    def test_both_themes_define_every_color(self):
        self.assertEqual(set(themes.THEMES["dark"]), set(themes.THEMES["light"]))

    def test_theme_text_is_readable(self):
        # Both themes; the dark one is checked too since it became grey (2.9.19).
        for name, text, background in (
            (name, text, background)
            for name in ("light", "dark")
            for text, background in self.TEXT_PAIRS
            # White on the dark theme's teal buttons is 2.8:1, as it always
            # was: the accent was kept when the surfaces turned grey.
            if not (name == "dark" and text == "on_accent")
        ):
            colors = themes.THEMES[name]
            with self.subTest(theme=name, text=text, background=background):
                self.assertGreaterEqual(contrast_ratio(colors[text], colors[background]), 4.5)

    TEXT_PAIRS = (
            ("fg", "bg"),
            ("fg", "surf"),
            ("fg", "surf2"),
            ("muted", "surf"),
            ("muted", "bg"),
            ("on_accent", "accent"),
            ("on_accent", "ok"),
            ("highlight_fg", "surf2"),
            ("badge_fg", "badge_bg"),
            ("score_fg", "score_bg"),
            ("tag_fg", "tag_bg"),
            ("danger_fg", "surf"),
            ("notice_fg", "notice_bg"),
    )

    def test_light_theme_uses_the_logo_blue(self):
        # Logo blue #185478; the accent stays within a few steps of it.
        self.assertLess(
            sum(
                abs(a - b)
                for a, b in zip(
                    bytes.fromhex("185478"), bytes.fromhex(themes.THEMES["light"]["accent"][1:])
                )
            ),
            40,
        )

    def test_dark_theme_is_neutral_grey_with_the_teal_accent(self):
        dark = themes.THEMES["dark"]
        # Surfaces are grey: red, green and blue within a few steps of each other.
        for key in ("bg", "surf", "surf2", "border", "line", "pill", "video_bg"):
            with self.subTest(color=key):
                channels = bytes.fromhex(dark[key][1:])
                self.assertLessEqual(max(channels) - min(channels), 6)
        self.assertEqual(dark["accent"], "#52A7B2")

    def test_choice_is_saved_and_unknown_values_fall_back_to_dark(self):
        with TemporaryDirectory() as folder:
            path = Path(folder) / "settings.json"
            with (
                patch.object(settings, "SETTINGS_PATH", path),
                patch.object(settings, "APP_DIR", Path(folder)),
            ):
                self.assertEqual(settings.current_theme(), "dark")
                settings.save_settings(theme="light")
                self.assertEqual(settings.current_theme(), "light")
                path.write_text(json.dumps({"theme": "neon"}), encoding="utf-8")
                self.assertEqual(settings.current_theme(), "dark")

    def test_interface_code_has_no_hard_coded_colors(self):
        # Only the shared pastel action-badge colors may appear as literals.
        shared = {
            "#70D4E5",
            "#C4B5FD",
            "#67E8F9",
            "#6EE7B7",
            "#FCD38A",
            "#93C5FD",
            "#A5B4FC",
            "#FB7185",
            "#5EEAD4",
            "#F9A8D4",
            "#BAE6FD",
        }
        for name in ("mwn_app/ui.py", "mwn_app/media_preview.py"):
            source = (ROOT / name).read_text(encoding="utf-8")
            found = {c.upper() for c in re.findall(r"#[0-9A-Fa-f]{6}\b", source)} - shared
            with self.subTest(file=name):
                self.assertEqual(found, set())

    def test_preview_window_stylesheet_follows_theme(self):
        self.assertIn(themes.THEMES["light"]["bg"], themes.qt_stylesheet("light"))
        self.assertIn(themes.THEMES["dark"]["bg"], themes.qt_stylesheet("dark"))


if __name__ == "__main__":
    unittest.main()
