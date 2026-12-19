"""10 Takeaways carousel: parsing, slides, edits and regeneration (ChatGPT mocked)."""

import json
import random
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from PIL import Image

from mwn_app import takeaway_styles as S
from mwn_app import takeaways


def answer(points=10, alternates=4):
    return {
        "titles": [
            {"title": "Listening to the Divine", "subtitle": "Aal-Imran 137-145"},
            {"title": "Hearing Allah's Words", "subtitle": ""},
            {"title": "Lessons from Uhud", "subtitle": "Aal-Imran 137-145"},
        ],
        "points": [
            {"title": f"Point {n}", "body": f"Body of takeaway number {n}"}
            for n in range(1, points + 1)
        ],
        "alternates": [
            {"title": f"Spare {n}", "body": f"Spare body {n}."} for n in range(1, alternates + 1)
        ],
    }


class TakeawaysTests(unittest.TestCase):
    def setUp(self):
        # These tests cover the carousel's flow; the browser-drawn designs are
        # tested in test_takeaway_designs.py. Without a browser the app falls
        # back to the quick classic slides.
        no_browser = mock.patch.object(takeaways.TD, "find_browser", return_value=None)
        no_browser.start()
        self.addCleanup(no_browser.stop)
        self.tmp = tempfile.TemporaryDirectory()
        self.project = Path(self.tmp.name)
        # design reports go to the test folder, never the app's own
        feedback = mock.patch.object(takeaways, "FEEDBACK_DIR", self.project / "feedback")
        feedback.start()
        self.addCleanup(feedback.stop)
        (self.project / "project.json").write_text(
            json.dumps({"title": "Jummah Prayer: Listening to the Divine: Aal-Imran 137-145"}),
            encoding="utf-8",
        )
        (self.project / "transcript.txt").write_text("Brothers and sisters,\n" * 50, "utf-8")

    def tearDown(self):
        self.tmp.cleanup()

    def generate(self):
        with mock.patch.object(takeaways, "_request", return_value=answer()) as request:
            data = takeaways.generate(self.project)
        return data, request

    def test_one_request_makes_eleven_square_slides(self):
        data, request = self.generate()
        self.assertEqual(request.call_count, 1)
        system, user = request.call_args.args[:2]
        self.assertIn("VIDEO TITLE: Jummah Prayer: Listening to the Divine", user)
        self.assertIn("Brothers and sisters", user)
        self.assertEqual(data["cover"]["title"], "Listening to the Divine")
        self.assertEqual(len(data["title_options"]), 2)
        self.assertEqual(len(data["alternates"]), 4)
        # A body without an ending gets a full stop.
        self.assertEqual(data["points"][0]["body"], "Body of takeaway number 1.")
        for index in range(takeaways.SLIDE_COUNT):
            with Image.open(takeaways.slide_path(self.project, index)) as image:
                self.assertEqual(image.size, (1080, 1080))
        self.assertEqual(takeaways.load(self.project)["points"], data["points"])

    def test_report_design_saves_the_look_and_shuffles_avoid_it(self):
        data, _ = self.generate()
        entry = takeaways.report_design(self.project, data, 3, ["shape"], "  Looks like a cloud. ")
        self.assertEqual(entry["note"], "Looks like a cloud.")
        self.assertEqual(entry["slide"], 4)
        self.assertEqual(entry["design"], takeaways.current_style(data)["design"])
        for name in entry["images"]:
            self.assertTrue((takeaways.FEEDBACK_DIR / name).is_file())
        self.assertEqual(len(entry["images"]), 2)  # the slide and the cover
        reports = takeaways.feedback_reports()
        self.assertEqual(reports[-1]["parts"], ["shape"])
        design = entry["design"]
        rules = takeaways.disliked_rules()
        self.assertEqual(rules, [{"layout": design["layout"], "form": design["form"]}])
        # no part ticked counts as the whole look
        entry = takeaways.report_design(self.project, data, 0)
        self.assertEqual(entry["parts"], ["overall"])
        # shuffles skip everything a report rules out
        avoid = [{"layout": "caravan"}, {"layout": "skyline", "mood": "deep"}]
        rng = random.Random(4)
        for _ in range(40):
            look = takeaways.new_style(rng, disliked=avoid)["design"]
            self.assertFalse(takeaways.matches_dislike(look, avoid), look)

    def test_refine_adds_a_checked_chatgpt_ornament_to_the_same_look(self):
        data, _ = self.generate()
        before = takeaways.current_style(data)["design"]
        answer = {
            "svg": (
                '<g fill="teal"><polygon points="60,980 70,1000 90,1010 70,1020 60,1040 '
                '50,1020 30,1010 50,1000"/></g>'
                '<circle cx="1020" cy="1010" r="30" fill="#FFFFFF" stroke="deep_navy" stroke-width="6"/>'
                '<text x="10" y="10">Hello</text>'  # not allowed: dropped
                '<path d="M0 0 L50 50" fill="#FF0000"/>'  # off-palette: dropped
                '<rect x="0" y="0" width="1080" height="1080" fill="#0E3A50"/>'  # repaint: dropped
                '<image href="http://x/y.png"/>'  # not allowed: dropped
                '<path d="M110 1000 L150 1040" stroke="navy" onclick="alert(1)"/>'  # event dropped
            ),
            "idea": "Eight-point stars framing the arch like a mosque gate",
        }
        with mock.patch.object(takeaways, "_request", return_value=answer) as request:
            data = takeaways.refine_style(self.project, data, "star border")
        self.assertEqual(request.call_count, 1)
        system, content, schema, label, cap = request.call_args.args
        self.assertEqual(request.call_args.kwargs["model"], takeaways.OPENAI_CHEAP_MODEL)
        # ChatGPT sees the cover (small, low detail) and the user's direction
        image = next(part for part in content if part["type"] == "input_image")
        self.assertEqual(image["detail"], "low")
        self.assertTrue(image["image_url"].startswith("data:image/png;base64,"))
        text = next(part for part in content if part["type"] == "input_text")["text"]
        self.assertIn("star border", text)
        self.assertIn("Protected boxes", text)
        # the talk topic and a random creative brief go with it
        self.assertIn("Talk topic: Listening to the Divine", text)
        for line in ("Style: ", "Motif: ", "Placement: ", "Feel: ", "Colours: lead "):
            self.assertIn(line, text)
        self.assertNotIn("Amiri", system)  # no Arabic fonts or script
        typical, most = takeaways.refine_estimate(data)
        self.assertLess(typical, 2500)
        self.assertLessEqual(most, 4500)
        design = takeaways.current_style(data)["design"]
        # the same look, plus the cleaned ornament
        for key in ("layout", "form", "accent", "region", "mood", "seed"):
            self.assertEqual(design[key], before[key])
        layer = design["overlay"]
        self.assertIn("<polygon", layer)
        self.assertIn('fill="#52A7B2"', layer)  # colour names become logo hex
        self.assertIn("<circle", layer)
        for banned in ("text", "Hello", "#FF0000", "image", "onclick", 'height="1080"'):
            self.assertNotIn(banned, layer)
        self.assertIn('fill="none"', layer)  # no default black fill
        self.assertIn("Eight-point", data["last_refine"]["idea"])
        brief = data["last_refine"]["brief"]
        self.assertIn(brief["motif"], takeaways.REFINE_MOTIFS)
        # the next brief never repeats the last style, motif or placement,
        # and its colours are logo colours that differ from the field
        field = takeaways.TD.flat_colors(takeaways.current_style(data)["design"]["mood"])[0]
        for seed in range(30):
            nxt = takeaways.refine_brief(data, random.Random(seed))
            for key in ("style", "motif", "placement"):
                self.assertNotEqual(nxt[key], brief[key])
            self.assertNotEqual(nxt["lead"], nxt["support"])
            for key in ("lead", "support"):
                self.assertNotEqual(takeaways.TD.PALETTE[nxt[key]], field)
        self.assertEqual(takeaways.load(self.project)["style"]["design"]["overlay"], layer)
        self.assertTrue(takeaways.can_go_back(data))
        data = takeaways.previous_style(self.project, data)
        self.assertNotIn("overlay", takeaways.current_style(data)["design"])
        # nothing usable: reported, the design unchanged, not re-sent
        with mock.patch.object(takeaways, "_request", return_value={"svg": "<text/>", "idea": ""}) as request:
            with self.assertRaises(RuntimeError):
                takeaways.refine_style(self.project, data)
        self.assertEqual(request.call_count, 1)

    def test_the_ornament_layer_is_cut_out_of_the_frame(self):
        design = takeaways.TD.clean_design(
            {**takeaways.TD.DEFAULT_DESIGN, "layout": "rise", "overlay": '<circle cx="60" cy="1010" r="40" fill="white"/>'}
        )
        art = takeaways.TD.flat_art(design)
        self.assertIn('clip-path="url(#aiclip)"', art)
        x, y, w, h = takeaways.TD.flat_geometry(design)[2]
        self.assertIn(f"M{x - 24} {y - 24}h{w + 48}", art)
        # a shape touching the text box, number, logo or footer is dropped whole
        zones = takeaways.TD.overlay_zones(design)
        kept = takeaways.TD.sanitize_overlay(
            '<circle cx="60" cy="900" r="30" fill="white"/>'  # free corner: kept
            '<g transform="translate(540 540)"><circle r="40" fill="white"/></g>'  # in the text
            '<path d="M500 1000 l80 0" stroke="white"/>'  # on the footer
            '<polygon points="2000,10 2100,10 2050,60" fill="teal"/>',  # off the slide
            zones,
        )
        self.assertEqual(kept.count("<"), 1, kept)
        self.assertIn('cx="60"', kept)
        # a new shuffle never carries ChatGPT's layer
        self.assertNotIn("overlay", takeaways.TD.shuffle_design(random.Random(1)))

    def test_wrong_number_of_points_is_rejected(self):
        with self.assertRaises(RuntimeError):
            takeaways.parse_full(answer(points=9))

    def test_editing_a_slide_redraws_it_without_a_request(self):
        data, _ = self.generate()
        before = takeaways.slide_path(self.project, 3).read_bytes()
        with mock.patch.object(takeaways, "_request") as request:
            data = takeaways.edit_slide(self.project, data, 3, "  Be Patient ", "Hold on.\n")
        request.assert_not_called()
        self.assertEqual(data["points"][2], {"title": "Be Patient", "body": "Hold on."})
        self.assertNotEqual(takeaways.slide_path(self.project, 3).read_bytes(), before)
        data = takeaways.edit_slide(self.project, data, 0, "My Talk", "")
        self.assertEqual(data["cover"], {"title": "My Talk", "subtitle": ""})
        with self.assertRaises(ValueError):
            takeaways.edit_slide(self.project, data, 2, "Title", " ")

    def test_title_slide_regenerate_cycles_saved_options(self):
        data, _ = self.generate()
        with mock.patch.object(takeaways, "_request") as request:
            data = takeaways.regenerate_slide(self.project, data, 0)
            self.assertEqual(data["cover"]["title"], "Hearing Allah's Words")
            data = takeaways.regenerate_slide(self.project, data, 0)
            data = takeaways.regenerate_slide(self.project, data, 0)
        request.assert_not_called()
        self.assertEqual(data["cover"]["title"], "Listening to the Divine")

    def test_point_regenerate_uses_alternates_then_asks_for_more(self):
        data, _ = self.generate()
        with mock.patch.object(takeaways, "_request") as request:
            for _ in range(4):
                self.assertFalse(takeaways.needs_request_to_regenerate(data, 5))
                data = takeaways.regenerate_slide(self.project, data, 5)
            request.assert_not_called()
        self.assertEqual(data["points"][4]["title"], "Spare 4")
        self.assertTrue(takeaways.needs_request_to_regenerate(data, 5))
        more = {"alternates": [{"title": f"New {n}", "body": "New body."} for n in range(4)]}
        with mock.patch.object(takeaways, "_request", return_value=more) as request:
            data = takeaways.regenerate_slide(self.project, data, 5)
        self.assertEqual(request.call_count, 1)
        user = request.call_args.args[1]
        # Already-used and discarded takeaways are listed so they aren't repeated.
        self.assertIn("Point 1", user)
        self.assertIn("Spare 1", user)
        self.assertEqual(data["points"][4]["title"], "New 0")
        self.assertEqual(len(data["alternates"]), 3)
        self.assertEqual(request.call_args.kwargs["model"], takeaways.TAKEAWAYS_MODEL)

    def test_takeaways_use_the_flagship_model(self):
        # 2.9.44: the takeaways text uses OpenAI's flagship, not the clip model.
        from mwn_app import config

        self.assertEqual(config.TAKEAWAYS_MODEL, "gpt-6.3-astra")
        self.assertNotEqual(config.TAKEAWAYS_MODEL, config.OPENAI_RESPONSE_MODEL)
        data, request = self.generate()
        kwargs = request.call_args.kwargs
        self.assertEqual(kwargs["model"], "gpt-6.3-astra")
        self.assertEqual(kwargs["effort"], config.TAKEAWAYS_EFFORT)
        # Reasoning counts against the cap, so it must leave room for it.
        self.assertGreaterEqual(kwargs["max_output_tokens"], 12000)
        self.assertEqual(data["model"], "gpt-6.3-astra")
        self.assertIn("gpt-6.3-astra", takeaways.cost_note("x" * 25000))

    def test_caption_lists_every_point_and_keeps_custom_text(self):
        data, _ = self.generate()
        caption = takeaways.caption(data)
        self.assertTrue(caption.startswith("✨ Listening to the Divine ✨"))
        self.assertIn("🔟 Point 10: Body of takeaway number 10.", caption)
        self.assertIn("#fridaykhutbah", caption)
        data["caption_custom"] = "My own caption"
        self.assertEqual(takeaways.caption(data), "My own caption")

    def test_long_transcripts_are_bounded(self):
        text = "word " * 40_000
        bounded = takeaways.bounded_transcript(text)
        self.assertLessEqual(len(bounded), takeaways.TRANSCRIPT_CHAR_LIMIT + 10)
        self.assertEqual(takeaways.bounded_transcript("short"), "short")

    def test_missing_key_fails_without_a_request(self):
        with mock.patch.dict("os.environ", {"OPENAI_API_KEY": ""}):
            with mock.patch("urllib.request.urlopen") as urlopen:
                with self.assertRaises(RuntimeError):
                    takeaways.generate(self.project)
        urlopen.assert_not_called()

    def test_chatgpt_is_not_asked_for_styles(self):
        data, request = self.generate()
        schema, system = request.call_args.args[2], request.call_args.args[0]
        self.assertNotIn("styles", schema["properties"])
        self.assertNotIn("style", system.lower())
        # The new post gets a look the app designed.
        self.assertEqual(data["style"], S.clean_style(data["style"]))

    def test_shuffle_and_previous_style_need_no_request(self):
        data, _ = self.generate()
        first = data["style"]
        before = takeaways.slide_path(self.project, 4).read_bytes()
        self.assertFalse(takeaways.can_go_back(data))
        with mock.patch.object(takeaways, "_request") as request:
            data = takeaways.shuffle_style(self.project, data, rng=random.Random(5))
            second = data["style"]
            data = takeaways.shuffle_style(self.project, data, rng=random.Random(6))
        request.assert_not_called()
        self.assertNotEqual(takeaways.slide_path(self.project, 4).read_bytes(), before)
        data = takeaways.previous_style(self.project, data)
        self.assertEqual(data["style"], second)
        data = takeaways.previous_style(self.project, data)
        self.assertEqual(data["style"], first)
        self.assertEqual(takeaways.load(self.project)["style"], first)
        with self.assertRaises(RuntimeError):
            takeaways.previous_style(self.project, data)

    def test_regenerate_all_keeps_the_look(self):
        data, _ = self.generate()
        data = takeaways.shuffle_style(self.project, data, rng=random.Random(9))
        look = data["style"]
        again, _ = self.generate()
        self.assertEqual(again["style"], look)
        self.assertTrue(takeaways.can_go_back(again))

    def test_shuffled_styles_follow_the_design_rules(self):
        rng = random.Random(1)
        previous = None
        for _ in range(300):
            style = S.shuffle_style(rng, previous=previous)
            self.assertEqual(style, S.clean_style(style))
            self.assertIn((style["heading_font"], style["body_font"]), S.FONT_PAIRS)
            if style["card"] == "none":
                self.assertIn(style["pattern"], ("none", "dots"))
                self.assertNotIn(style["number_style"], ("big_faded_number", "outline_number"))
            else:
                scheme = S.Scheme(style)
                card = S.contrast(S.PALETTE[style["card"]], scheme.background_mid)
                self.assertGreaterEqual(card, S.CARD_SEPARATION, style)
            if style["number_style"] == "arabic_digit_badge":
                self.assertIn(style["heading_font"], S.SERIF_HEADINGS)
            if previous:
                shared = sum(style[k] == previous[k] for k in S.OPTIONS)
                self.assertLessEqual(shared, S.MAX_SHARED_CHOICES)
            previous = style

    def test_shuffles_vary(self):
        rng = random.Random(2)
        looks = {tuple(sorted(S.shuffle_style(rng).items())) for _ in range(50)}
        self.assertGreater(len(looks), 45)

    def test_old_posts_keep_their_style(self):
        data, _ = self.generate()
        del data["style"]
        self.assertEqual(takeaways.current_style(data)["name"], S.DEFAULT_STYLE["name"])
        # A 2.9.21 post's ChatGPT styles are dropped on the first shuffle.
        data["style_options"] = [dict(S.DEFAULT_STYLE)]
        data = takeaways.shuffle_style(self.project, data)
        self.assertNotIn("style_options", data)

    def test_every_style_choice_keeps_text_readable(self):
        # A navy accent on a navy card would vanish: the scheme swaps in a visible one.
        for card in S.OPTIONS["card"]:
            for background in S.OPTIONS["background"]:
                for accent in S.OPTIONS["accent"]:
                    style = {
                        **S.DEFAULT_STYLE,
                        "card": card,
                        "background": background,
                        "accent": accent,
                    }
                    scheme = S.Scheme(style)
                    self.assertGreaterEqual(S.contrast(scheme.heading, scheme.surface), 3.0, style)
                    self.assertGreaterEqual(S.contrast(scheme.accent, scheme.surface), 2.0, style)

    def test_logo_is_visible_on_every_background(self):
        for background in S.OPTIONS["background"]:
            for pattern in S.OPTIONS["pattern"]:
                style = S.clean_style(
                    {**S.DEFAULT_STYLE, "background": background, "pattern": pattern}
                )
                image = S.draw_background(S.Scheme(style))
                behind = S.header_background(image)
                strokes, crescent = S.logo_colors(behind)
                label = f"{background} / {pattern}"
                self.assertGreaterEqual(S.contrast(strokes, behind), S.STROKE_CONTRAST, label)
                self.assertGreaterEqual(S.contrast(crescent, behind), S.CRESCENT_CONTRAST, label)
                # No pattern behind the logo: only the plain background colour.
                left, top, right, bottom = S.HEADER_BOX
                inner = image.crop((left + 30, top + 20, right - 30, bottom - 20)).convert("L")
                low, high = inner.getextrema()
                self.assertLessEqual(high - low, 12, label)

    def test_logo_keeps_brand_colours_where_they_show(self):
        self.assertEqual(S.logo_colors(S.PALETTE["white"]), (S.PALETTE["navy"], S.PALETTE["teal"]))
        # On teal the brand teal crescent would vanish.
        strokes, crescent = S.logo_colors(S.PALETTE["teal"])
        self.assertNotEqual(crescent, S.PALETTE["teal"])

    def test_badge_numbers_are_centred(self):
        from PIL import ImageChops, ImageDraw

        box = (110, 230, 970, 960)
        cx, cy = box[2] - 40, box[1] + 10  # the circle badge's centre
        for kind in ("circle_badge", "arabic_digit_badge"):
            for heading in S.OPTIONS["heading_font"]:
                for number in range(1, 11):
                    style = {**S.DEFAULT_STYLE, "number_style": kind, "heading_font": heading}
                    scheme = S.Scheme(S.clean_style(style))
                    image = Image.new("RGB", (1080, 1080), (255, 0, 255))
                    S.draw_number(image, ImageDraw.Draw(image), scheme, box, number)
                    crop = image.crop((cx - 70, cy - 70, cx + 70, cy + 70))
                    ink = ImageChops.difference(crop, Image.new("RGB", crop.size, scheme.on_accent))
                    left, top, right, bottom = (
                        ink.convert("L").point(lambda v: 255 if v < 40 else 0).getbbox()
                    )
                    label = f"{kind} {heading} {number}"
                    self.assertLessEqual(abs((left + right) / 2 - 70), 1.5, label)
                    self.assertLessEqual(abs((top + bottom) / 2 - 70), 1.5, label)

    def test_every_option_draws(self):
        for key, values in S.OPTIONS.items():
            for value in values:
                style = {**S.DEFAULT_STYLE, key: value}
                image = takeaways.draw_point_slide(10, {"title": "T", "body": "B."}, style=style)
                self.assertEqual(image.size, (1080, 1080))

    def test_long_text_fits_on_the_slide(self):
        point = {"title": "Guard Against Harmful Influences In Society", "body": "word " * 45}
        image = takeaways.draw_point_slide(8, point)
        # The bottom strip of the card above the footer stays white (no overflow).
        strip = image.crop((180, 860, 800, 870)).convert("L")
        self.assertGreater(min(strip.tobytes()), 240)

    def test_every_slide_shares_one_frame(self):
        """Swipe cue, counter row and text sizes and top match on every slide (2.9.28)."""
        points = [
            {"title": "Do Your Part", "body": "Short."},
            {"title": "Listen Beyond Your Circle", "body": "word " * 30},
        ]
        style = {**S.DEFAULT_STYLE, "swipe_cue": "arrow_circle"}
        layout = takeaways.point_layout(points, style)
        # One point's longer text sets the sizes for both.
        self.assertEqual(layout, takeaways.point_layout(list(reversed(points)), style))
        slides = [takeaways.draw_title_slide({"title": "A Talk", "subtitle": ""}, style)] + [
            takeaways.draw_point_slide(i + 1, p, style=style, layout=layout)
            for i, p in enumerate(points)
        ]
        x, y = takeaways.SWIPE_CENTER
        cues = [s.crop((x - 45, y - 45, x + 45, y + 45)).tobytes() for s in slides]
        self.assertEqual(len(set(cues)), 1)

    def test_number_badge_is_one_size(self):
        style = {**S.DEFAULT_STYLE, "number_style": "corner_tab"}
        images = [takeaways.draw_point_slide(n, {"title": "T", "body": "B."}, style=style) for n in (1, 10)]
        # The tab's right edge sits in the same column for "01" and "10".
        row = [im.crop((150, 250, 600, 251)).convert("L").tobytes() for im in images]
        edges = [max(i for i, (a, b) in enumerate(zip(r, r[1:])) if abs(a - b) > 40) for r in row]
        self.assertEqual(edges[0], edges[1])


if __name__ == "__main__":
    unittest.main()
