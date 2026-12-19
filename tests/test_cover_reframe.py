import unittest

from PIL import Image

from mwn_app import cover_generator as cg


class ChinBadgeReframeTests(unittest.TestCase):
    def test_gap_at_or_under_ten_percent_is_left_alone(self):
        self.assertEqual(cg._reframe_zoom(1000, 1000 + 192), 1.0)
        self.assertEqual(cg._reframe_zoom(1000, 1100), 1.0)

    def test_larger_gap_zooms_chin_to_ten_percent(self):
        # 1920 px cover: allowed gap is 192 px; chin 900 -> target 1108.
        zoom = cg._reframe_zoom(900, 1300)
        self.assertAlmostEqual(900 * zoom, 1300 - 192, places=6)

    def test_zoom_has_no_cap(self):
        # No cap: a very high face still zooms all the way to the 10% gap.
        zoom = cg._reframe_zoom(500, 1500)
        self.assertAlmostEqual(500 * zoom, 1500 - 192, places=6)
        self.assertGreater(zoom, 2.0)

    def test_no_face_means_no_zoom(self):
        self.assertEqual(cg._reframe_zoom(None, 1300), 1.0)

    def test_zoom_keeps_top_edge_and_full_size(self):
        frame = Image.new("RGB", (608, 1080), (10, 10, 10))
        for y in range(0, 1080, 2):
            frame.paste((250, 250, 250), (0, y, 608, y + 1))
        frame.paste((200, 0, 0), (0, 0, 608, 20))  # marker at the top edge
        zoomed = cg._zoom_speaker(frame, (0.5, 0.4), 1.3, cg.WIDTH / 2)
        self.assertEqual(zoomed.size, (cg.WIDTH, cg.HEIGHT))
        self.assertGreater(zoomed.getpixel((cg.WIDTH // 2, 5))[0], 150)

    def test_no_top_gradient_on_the_cover(self):
        frame = Image.new("RGB", (608, 1080), (230, 230, 230))
        cover = cg._compose(frame, (0.5, 0.4), "Find What Humbles You", "", None, {})
        # The top edge shows the photo as it is: no navy tint.
        self.assertEqual(cover.getpixel((cg.WIDTH // 2, 2)), (230, 230, 230))

    def test_title_fits_on_at_most_two_lines(self):
        from PIL import ImageDraw

        draw = ImageDraw.Draw(Image.new("RGB", (10, 10)))
        for headline in ("Find What Humbles You", "Stay Vigilant Until the End", "Patience"):
            fitted = cg._fit_title(headline, draw, 341)
            self.assertIsNotNone(fitted)
            lines = fitted[0]
            self.assertLessEqual(len(lines), 2)
            self.assertEqual(" ".join(lines), headline)  # every word kept, in order
            self.assertLessEqual(fitted[5], 341)
            # One fixed font size and one panel height on every cover.
            self.assertTrue(all(font.size == cg.TITLE_FONT_SIZE for font in fitted[2]))
            self.assertEqual(len(set(fitted[4])), 1)

    def test_title_is_never_shrunk_to_fit(self):
        from PIL import ImageDraw

        draw = ImageDraw.Draw(Image.new("RGB", (10, 10)))
        self.assertIsNone(
            cg._fit_title("Extraordinarily Uncompromising Responsibilities", draw, 341)
        )

    def test_logo_badge_is_always_at_the_same_place(self):
        logo = Image.new("RGBA", (400, 400), (20, 60, 90, 255))
        samples = []
        # Very different title lengths must not move the badge.
        for headline in ("Patience Pays", "Stay Vigilant Until the End"):
            frame = Image.new("RGB", (608, 1080), (120, 120, 120))
            cover = cg._compose(frame, (0.5, 0.4), headline, "", logo, {})
            above = cover.getpixel((cg.WIDTH // 2, cg.LOGO_BADGE_TOP - 3))
            inside = cover.getpixel((cg.WIDTH // 2, cg.LOGO_BADGE_TOP + 4))
            self.assertNotEqual(above, inside)  # the badge starts at LOGO_BADGE_TOP
            samples.append(inside)
        self.assertEqual(samples[0], samples[1])

    def test_sharpening_only_when_detail_was_lost(self):
        sharp = Image.new("RGB", (200, 200), (0, 0, 0))
        for x in range(0, 200, 4):
            sharp.paste((255, 255, 255), (x, 0, x + 2, 200))
        _, used = cg._restore_detail(sharp, (sharp, None))
        self.assertEqual(used, 0)
        soft = sharp.resize((100, 100)).resize((200, 200), Image.Resampling.BILINEAR)
        _, used = cg._restore_detail(soft, (sharp, None))
        self.assertGreater(used, 0)


if __name__ == "__main__":
    unittest.main()
