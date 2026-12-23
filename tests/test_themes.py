"""Dark/Light themes: complete, readable, remembered, and used everywhere."""

import json
import re
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from mwn_app import controls, settings, shapes, themes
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
        for name in (
            "ui", "controls", "shapes", "setup_page", "setup_jobs", "setup_nasheeds",
            "media_preview",
        ):  # fmt: skip
            source = (ROOT / "mwn_app" / f"{name}.py").read_text(encoding="utf-8")
            with self.subTest(file=name):
                self.assertEqual(re.findall(r"#[0-9A-Fa-f]{6}\b", source), [])

    def test_preview_window_stylesheet_follows_theme(self):
        self.assertIn(themes.THEMES["light"]["bg"], themes.qt_stylesheet("light"))
        self.assertIn(themes.THEMES["dark"]["bg"], themes.qt_stylesheet("dark"))


class OneLineTests(unittest.TestCase):
    """Clip cards keep their size because long text is cut to one line (2.9.72)."""

    def test_text_that_fits_is_left_alone(self):
        self.assertEqual(controls.shorten("Nasheed", len, 7), "Nasheed")

    def test_long_text_is_cut_to_the_width(self):
        self.assertEqual(controls.shorten("Check before posting", len, 9), "Check be…")
        self.assertEqual(controls.shorten("Check before", len, 7), "Check…")

    def test_no_room_shows_nothing(self):
        self.assertEqual(controls.shorten("Nasheed", len, 0), "")


class ShapeTests(unittest.TestCase):
    """The drawn shapes of the main window (2.9.70); no window is opened."""

    COLOR, LINE = themes.THEMES["dark"]["accent"], themes.THEMES["dark"]["border"]

    def test_a_box_has_clean_round_corners(self):
        made = shapes.box_image((60, 40), 12, self.COLOR)
        alpha = made.getchannel("A")
        self.assertEqual((made.size, alpha.getpixel((0, 0))), ((60, 40), 0))
        self.assertEqual(made.getpixel((30, 20)), (*bytes.fromhex(self.COLOR[1:]), 255))
        # A smooth edge has in-between steps, a jagged one only 0 and 255.
        self.assertGreater(len(set(alpha.tobytes())), 6)

    def test_an_outline_alone_leaves_the_middle_clear(self):
        made = shapes.box_image((60, 40), 12, "", self.LINE)
        self.assertEqual(made.getpixel((30, 20))[3], 0)
        self.assertEqual(made.getpixel((30, 0)), (*bytes.fromhex(self.LINE[1:]), 255))

    def test_the_moon_and_the_sun_are_outlines(self):
        for name in ("moon", "sun"):
            with self.subTest(name=name):
                made = shapes.sky_image(name, 96, self.COLOR)
                alpha = made.getchannel("A")
                middle = alpha.getpixel((28, 60) if name == "moon" else (48, 48))
                self.assertEqual((made.size, middle, alpha.getpixel((0, 0))), ((96, 96), 0, 0))
                self.assertGreater(max(alpha.tobytes()), 200)

    def test_very_small_boxes_do_not_fail(self):
        for size in ((1, 1), (3, 2), (4, 40)):
            with self.subTest(size=size):
                self.assertEqual(shapes.box_image(size, 12, self.COLOR, self.LINE).size, size)


if __name__ == "__main__":
    unittest.main()
