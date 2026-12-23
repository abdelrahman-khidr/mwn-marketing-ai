"""Random caption styles: deterministic, readable, and safe for Arabic."""

import re
import tempfile
import unittest
from pathlib import Path

from mwn_app import caption_styles as cs
from mwn_app import clip_engine

SEEDS = [f"{n:012x}" for n in range(600)]
THOUSAND = [cs.generate_style(f"rule-check-{n}") for n in range(1000)]
# Seeds made from 2.9.8 on draw from every palette.
NEW_SEED_STYLES = [cs.generate_style(f"{cs.PALETTE_SEED_PREFIX}rule-{n}") for n in range(2000)]


class ColorScienceTests(unittest.TestCase):
    def test_delta_e_2000_matches_known_values(self):
        self.assertAlmostEqual(cs.delta_e_2000("#FFFFFF", "#FFFFFF"), 0.0, places=6)
        self.assertAlmostEqual(cs.delta_e_2000("#000000", "#FFFFFF"), 100.0, delta=0.01)
        # Symmetric, and red/blue are far apart while near-identical greys are not.
        self.assertAlmostEqual(
            cs.delta_e_2000("#FF0000", "#0000FF"), cs.delta_e_2000("#0000FF", "#FF0000"), places=6
        )
        self.assertGreater(cs.delta_e_2000("#FF0000", "#0000FF"), 50)
        self.assertLess(cs.delta_e_2000("#808080", "#828282"), 1.5)

    def test_colorblind_simulation_merges_red_and_green(self):
        normal = cs.delta_e_2000("#D62839", "#2E9E44")
        for kind in ("protanopia", "deuteranopia"):
            seen = cs.delta_e_2000(
                cs.simulate_colorblind("#D62839", kind), cs.simulate_colorblind("#2E9E44", kind)
            )
            self.assertLess(seen, normal / 2, kind)
        self.assertEqual(cs.simulate_colorblind("#FFFFFF", "deuteranopia"), "#FFFFFF")

    def test_rule_checker_rejects_disliked_colors(self):
        base = cs.generate_style("rule-base")
        cases = {
            "banned text color": {"look": "outline", "text_color": "#FF0000"},
            "muddy text color": {"look": "outline", "text_color": "#A08C3C"},
            "dark text without a box": {"look": "outline", "text_color": "#1B2A6B"},
            "red + green": {"text_color": "#FF5A5A", "accent_color": "#3CCB5A"},
            "accent too similar to text": {"text_color": "#FFFFFF", "accent_color": "#F2F2F2"},
            "outline is not a neutral dark color": {"look": "outline", "outline_color": "#39FF14"},
        }
        for expected, changes in cases.items():
            style = cs.CaptionStyle(**{**base.summary(), **changes})
            if style.look != "box":
                style.box_color = ""
            with self.subTest(expected):
                self.assertIn(expected, " | ".join(cs.style_problems(style)))


class StyleRuleTests(unittest.TestCase):
    def test_every_rule_holds_for_1000_random_styles(self):
        for style in [*THOUSAND, *NEW_SEED_STYLES]:
            with self.subTest(seed=style.seed, preset=style.preset, look=style.look):
                self.assertEqual(cs.style_problems(style), [])

    def test_all_presets_and_looks_are_used(self):
        self.assertEqual({s.preset for s in NEW_SEED_STYLES}, set(cs.CONFIG["palettes"]))
        self.assertEqual(
            {s.look for s in NEW_SEED_STYLES}, {"outline", "box", "glow", "heavy_shadow"}
        )

    def test_old_seeds_keep_the_original_palettes(self):
        # A clip saved before 2.9.8 must not change its look on a trim.
        self.assertEqual({s.preset for s in THOUSAND}, set(cs.ORIGINAL_PALETTES))

    def test_many_more_colors_for_new_seeds(self):
        self.assertGreaterEqual(len(cs.CONFIG["palettes"]), 40)
        mains = {cs.caption_main_color(s).upper() for s in NEW_SEED_STYLES}
        self.assertGreater(len(mains), 60)  # jitter adds shades on top of 43 palettes

    def test_classic_white_yellow_is_most_common(self):
        counts = {name: 0 for name in cs.CONFIG["palettes"]}
        for style in THOUSAND:
            counts[style.preset] += 1
        self.assertEqual(max(counts, key=counts.get), "white_yellow")

    def test_every_preset_color_passes_the_rules_without_jitter(self):
        for name, preset in cs.CONFIG["palettes"].items():
            for accent in preset["accents"] or [""]:
                for look in preset["looks"]:
                    font = cs.CONFIG["look_fonts"][look][0]
                    style = cs.CaptionStyle(
                        seed="x",
                        preset=name,
                        look=look,
                        fontname=font,
                        fontsize=72,
                        text_color=preset["text"],
                        accent_color=accent,
                        outline=0 if look == "box" else 5.4,
                        outline_color="" if look == "box" else preset["behind"],
                        box_color=preset["behind"] if look == "box" else "",
                        box_alpha=preset.get("box_alpha", 0),
                    )
                    with self.subTest(preset=name, accent=accent, look=look):
                        self.assertEqual(cs.style_problems(style), [])


class NoRepeatedColorTests(unittest.TestCase):
    """2.9.8: a re-render never reuses the clip's caption palette or color."""

    def assert_differs(self, new, old):
        self.assertNotEqual(new.preset, old.preset)
        self.assertGreaterEqual(
            cs.delta_e_2000(cs.signature_color(new), cs.signature_color(old)),
            cs.MIN_REPEAT_DELTA_E,
        )

    def test_new_seed_never_repeats_the_previous_style(self):
        previous = cs.new_seed()
        for _ in range(150):
            seed = cs.new_seed(avoid=[previous])
            self.assertTrue(seed.startswith(cs.PRO2_SEED_PREFIX))
            self.assert_differs(cs.generate_style(seed), cs.generate_style(previous))
            previous = seed

    def test_old_and_classic_seeds_can_be_avoided(self):
        old = "000000000abc"
        for _ in range(50):
            self.assert_differs(cs.generate_style(cs.new_seed(avoid=[old])), cs.generate_style(old))
        self.assertTrue(cs.new_seed(avoid=[cs.CLASSIC_SEED, ""]))

    def test_several_recent_styles_are_all_avoided(self):
        history = []
        for _ in range(4):
            history.append(cs.new_seed(avoid=history))
        for _ in range(40):
            new = cs.generate_style(cs.new_seed(avoid=history))
            for seed in history:
                self.assert_differs(new, cs.generate_style(seed))

    def test_rerender_avoids_the_clips_recent_looks(self):
        clip = {"caption_style_seed": "p2-c", "caption_style_history": ["p2-a", "p2-b"]}
        self.assertEqual(clip_engine._style_history(clip), ["p2-a", "p2-b", "p2-c"])
        clip = {"caption_style_seed": "p2-b", "caption_style_history": ["p2-a", "p2-b"]}
        self.assertEqual(clip_engine._style_history(clip), ["p2-a", "p2-b"])
        self.assertEqual(clip_engine._style_history({"caption_style_seed": "classic"}), [])


PRO_STYLES = [cs.generate_style(f"{cs.PRO_SEED_PREFIX}rule-{n}") for n in range(2000)]


class ProfessionalStyleTests(unittest.TestCase):
    """2.9.25: every new clip gets a professional caption style."""

    def test_new_clips_only_get_professional_styles(self):
        for _ in range(100):
            self.assertTrue(cs.is_pro(cs.generate_style(cs.new_seed())))

    def test_every_professional_style_passes_every_rule(self):
        for style in PRO_STYLES:
            with self.subTest(seed=style.seed, preset=style.preset, look=style.look):
                self.assertEqual(cs.style_problems(style), [])

    def test_professional_look(self):
        self.assertEqual({s.preset for s in PRO_STYLES}, set(cs.CONFIG["pro_palettes"]))
        self.assertEqual({s.look for s in PRO_STYLES}, {"outline", "soft_shadow", "box"})
        for style in PRO_STYLES:
            # Clean bold sans-serif; no condensed meme fonts, glow or neon.
            self.assertIn(style.fontname, ("Segoe UI", "Segoe UI Black"))
            self.assertIn(style.text_color, ("#FFFFFF", "#111111"))
            self.assertEqual(style.highlight_scale, 100)
            self.assertFalse(style.word_highlight and style.keyword_color)
            if style.look != "box":
                self.assertLessEqual(style.outline / style.fontsize, 0.0606)

    def test_keyword_colour_marks_one_word_per_caption(self):
        style = next(s for s in PRO_STYLES if s.keyword_color and s.look != "box")
        events = cs.cue_events(style, "Patience and gratitude in 2026 are everything", 0, 3000)
        text = events[-1][3]
        accent = cs.ass_color(style.accent_color)
        self.assertEqual(text.count(f"\\c{accent}"), 1)
        # A number is the strongest key word.
        self.assertIn(f"\\c{accent}}}2026", text)

    def test_saved_older_seeds_keep_their_look(self):
        self.assertFalse(cs.is_pro(cs.generate_style("p2-abc")))
        self.assertFalse(cs.is_pro(cs.generate_style("000000000abc")))
        # 2.9.25 seeds keep the first professional palette.
        self.assertIn(cs.generate_style("p3-abc").preset, cs.CONFIG["pro_palettes"])


PRO2_STYLES = [cs.generate_style(f"{cs.PRO2_SEED_PREFIX}rule-{n}") for n in range(3000)]


class WiderProfessionalPaletteTests(unittest.TestCase):
    """2.9.26: much more colour variety, still visible and professional."""

    def test_every_style_passes_every_rule(self):
        for style in PRO2_STYLES:
            with self.subTest(seed=style.seed, preset=style.preset):
                self.assertEqual(cs.style_problems(style), [])

    def test_much_more_variety(self):
        self.assertEqual({s.preset for s in PRO2_STYLES}, set(cs.CONFIG["pro2"]["bases"]))
        self.assertGreaterEqual(len({s.text_color for s in PRO2_STYLES}), 6)
        self.assertGreaterEqual(len({s.box_color for s in PRO2_STYLES if s.box_color}), 13)
        self.assertGreaterEqual(len({s.accent_color for s in PRO2_STYLES if s.accent_color}), 15)
        combos = {(s.text_color, s.box_color, s.accent_color) for s in PRO2_STYLES}
        self.assertGreater(len(combos), 100)

    def test_every_base_has_visible_accents(self):
        for base in cs.CONFIG["pro2"]["bases"]:
            with self.subTest(base=base):
                self.assertGreaterEqual(len(cs.pro2_accents(base)), 2)

    def test_still_professional(self):
        for style in PRO2_STYLES:
            self.assertIn(style.fontname, ("Segoe UI", "Segoe UI Black"))
            self.assertIn(style.text_color, cs.PRO_TEXT_COLORS)
            self.assertEqual(style.highlight_scale, 100)
            self.assertFalse(style.word_highlight and style.keyword_color)
            self.assertNotIn(style.look, ("glow", "heavy_shadow"))


class StyleGenerationTests(unittest.TestCase):
    def test_same_seed_gives_same_style(self):
        self.assertEqual(cs.generate_style("abc123"), cs.generate_style("abc123"))

    def test_classic_seed_is_the_original_look(self):
        style = cs.generate_style(cs.CLASSIC_SEED)
        # The original look at the readable size (2.8.14; it was 72).
        self.assertEqual(
            (style.fontname, style.fontsize, style.text_color),
            ("Segoe UI", cs.CAPTION_FONT_SIZE, "#FFFFFF"),
        )
        self.assertEqual(style.look, "outline")

    def test_styles_vary_across_clips(self):
        styles = [cs.generate_style(seed) for seed in SEEDS]
        self.assertGreater(len({s.preset for s in styles}), 8)
        self.assertGreater(len({s.fontname for s in styles}), 4)
        self.assertTrue(any(s.word_highlight for s in styles))

    def test_only_animation_is_the_spoken_word_highlight(self):
        # No pop-in (\t transforms), fades (\fad/\fade) or moves (\move) anywhere.
        for style in [cs.generate_style(seed) for seed in SEEDS]:
            for _layer, _start, _end, text in cs.cue_events(style, "one two three", 0, 3000):
                with self.subTest(seed=style.seed):
                    self.assertNotRegex(text, r"\\(t\(|fad|move)")

    def test_text_always_contrasts_with_what_is_behind_it(self):
        for seed in SEEDS:
            style = cs.generate_style(seed)
            behind = cs.backdrop_color(style)
            with self.subTest(seed=seed, look=style.look):
                self.assertGreaterEqual(cs.contrast_ratio(style.text_color, behind), 4.5)
                if style.accent_color:
                    self.assertGreaterEqual(cs.contrast_ratio(style.accent_color, behind), 4.5)
                    self.assertNotEqual(style.accent_color, style.text_color)

    def test_every_caption_ends_20_percent_from_the_bottom(self):
        # 2.8.19: one fixed line for every style (was 1448-1488 by seed).
        self.assertEqual(cs.CAPTION_BOTTOM_Y, 1536)
        for seed in [*SEEDS, cs.CLASSIC_SEED]:
            self.assertEqual(cs.generate_style(seed).bottom_y, 1536)
        events = cs.cue_events(cs.generate_style("abc"), "hello", 0, 1000)
        self.assertIn("\\an2\\pos(540,1536)", events[-1][3])
        # Still below 1580, where Instagram's open-Reel overlay was measured.
        self.assertLess(cs.CAPTION_BOTTOM_Y, 1580)

    def test_saved_seeds_keep_their_look(self):
        # The old position range is still drawn, so colors and extras of a
        # saved seed do not change with the fixed position.
        style = cs.generate_style("000000000abc")
        self.assertEqual(style, cs.generate_style("000000000abc"))
        self.assertIn("bottom_y", cs.CONFIG)

    def test_ass_colors_are_bgr(self):
        self.assertEqual(cs.ass_color("#FF8000"), "&H0080FF&")


class CueEventTests(unittest.TestCase):
    @staticmethod
    def _style(**changes):
        style = cs.generate_style("feedface0001")
        style.look = "outline"
        for key, value in changes.items():
            setattr(style, key, value)
        return style

    def test_word_highlight_makes_one_event_per_word_covering_the_cue(self):
        style = self._style(word_highlight=True, accent_color="#FFE600", uppercase=False)
        events = cs.cue_events(style, "one two three", 1000, 3000)
        self.assertEqual(len(events), 3)
        self.assertEqual((events[0][1], events[-1][2]), (1000, 3000))
        for (_l, _s, end, _t), (_l2, start, _e, _t2) in zip(events, events[1:]):
            self.assertEqual(end, start)
        self.assertIn(cs.ass_color("#FFE600"), events[1][3])

    def test_arabic_cues_get_no_per_word_tags_and_an_arabic_font(self):
        style = self._style(
            word_highlight=True, accent_color="#FFE600", uppercase=True, fontname="Impact"
        )
        events = cs.cue_events(style, "قال رسول الله", 0, 2000)
        self.assertEqual(len(events), 1)
        text = events[0][3]
        # Arial's vowel marks are slanted; Segoe UI draws them as flat dashes.
        self.assertIn("\\fnArial", text)
        self.assertTrue(text.endswith("}قال رسول الله"))  # one tag block, then plain text

    def test_every_style_draws_arabic_words_in_the_same_bold_font(self):
        for seed in range(60):
            style = cs.generate_style(seed)
            text = cs.cue_events(style, "بِسْمِ اللَّهِ", 0, 1000)[-1][3]
            self.assertIn("\\fnArial", text)
            self.assertTrue(style.bold or "\\b1" in text)

    def test_arabic_punctuation_is_kept_on_the_left(self):
        def shown(text):
            return cs.cue_events(self._style(), text, 0, 1000)[-1][3].split("}")[-1]

        self.assertEqual(shown("بالنيات،"), "\u200fبالنيات،\u200f")
        self.assertEqual(shown("الله أحد"), "الله أحد")
        self.assertEqual(shown("said الله أحد,"), "said الله أحد,")

    def test_lines_with_vowel_marks_get_more_space(self):
        style = self._style()
        marked = "إِنَّمَا الأَعْمَالُ بِالنِّيَّاتِ وَإِنَّمَا لِكُلِّ امْرِئٍ مَا نَوَى"
        plain = cs.ARABIC_MARK_RE.sub("", marked)
        gap = round(cs.CAPTION_FONT_SIZE * 0.2)
        self.assertIn(f"\\N{{\\fs{2 * gap}}}\\N", cs.cue_events(style, marked, 0, 1000)[-1][3])
        self.assertNotIn(f"\\fs{2 * gap}}}", cs.cue_events(style, plain, 0, 1000)[-1][3])

    def test_uppercase_applies_to_latin_text(self):
        style = self._style(uppercase=True, word_highlight=False, keyword_color=False)
        self.assertTrue(
            cs.cue_events(style, "the Prophet said", 0, 1000)[0][3].endswith("THE PROPHET SAID")
        )
        # ﷺ is an Arabic glyph: that cue is left as written, in an Arabic-capable font.
        honorific = cs.cue_events(style, "the Prophet ﷺ said", 0, 1000)[0][3]
        # (Line breaks are fixed in the event text since 2.9.3.)
        self.assertTrue(honorific.replace("\\N", " ").endswith("the Prophet ﷺ said"))
        if style.fontname != "Segoe UI":
            self.assertIn("\\fnSegoe UI", honorific)

    def test_glow_adds_a_blurred_layer_under_the_text(self):
        style = self._style(
            look="glow", glow_color="#00E5FF", word_highlight=False, keyword_color=False
        )
        layers = [event[0] for event in cs.cue_events(style, "hello there", 0, 1000)]
        self.assertEqual(layers, [0, 1])


class NoTiltTests(unittest.TestCase):
    def test_captions_are_never_tilted(self):
        for seed in SEEDS:
            style = cs.generate_style(seed)
            self.assertFalse(hasattr(style, "tilt"))
            for _layer, _s, _e, text in cs.cue_events(style, "one two three", 0, 3000):
                with self.subTest(seed=seed):
                    self.assertNotRegex(text, r"\\fr[xyz]?-?\d")


class BoxCaptionTests(unittest.TestCase):
    @staticmethod
    def _box(**changes):
        style = cs.generate_style("box-test")
        style.look, style.fontname, style.fontsize = "box", "Impact", 80
        style.box_color, style.box_alpha, style.outline = "#D62839", 0, 14
        style.word_highlight = style.keyword_color = False
        for key, value in changes.items():
            setattr(style, key, value)
        return style

    def test_box_is_one_drawn_rectangle_not_libass_glyph_boxes(self):
        style = self._box()
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "captions.ass"
            clip_engine._write_caption_ass(
                [{"start": 5.0, "end": 6.0, "text": "a {b}"}], 5.0, path, style
            )
            ass = path.read_text(encoding="utf-8")
        style_line = next(line for line in ass.splitlines() if line.startswith("Style: Default"))
        fields = style_line.split(",")
        self.assertEqual(fields[15], "1")  # BorderStyle 1, never the ragged BorderStyle 3
        self.assertEqual(fields[16], "0")  # no outline on box text
        drawings = [line for line in ass.splitlines() if "\\p1" in line]
        self.assertEqual(len(drawings), 1)
        self.assertTrue(drawings[0].startswith("Dialogue: 0,"))  # under the text
        self.assertIn(cs.ass_color("#D62839"), drawings[0])
        self.assertIn("(b)", ass.lower())  # braces cannot become ASS tags

    def test_box_fits_the_measured_text_and_stays_in_the_caption_area(self):
        for text in ("and take this side and throw", "وَكُنَّا نَخْتَطِفُ بِقِسِيِّنَا فَنَأْكُلُ"):
            events = cs.cue_events(self._box(), text, 0, 1000)
            drawing = events[0][3]
            numbers = [int(n) for n in re.findall(r"-?\d+", drawing.split("}", 1)[1])]
            width, height = max(numbers), max(numbers[1::2])
            left = int(re.search(r"\\pos\((\d+),", drawing).group(1))
            with self.subTest(text=text):
                self.assertGreaterEqual(left, 164 - 1)
                self.assertLessEqual(left + width, 1080 - 164 + 1)
                self.assertGreater(height, 80)

    def test_wrapped_lines_are_balanced(self):
        lines = cs.wrap_words("and take this side and throw".split(), "Impact", 88, 560)
        self.assertEqual(len(lines), 2)
        self.assertGreaterEqual(min(len(line) for line in lines), 2)  # no word left alone
        text = cs.cue_events(self._box(fontsize=88), "and take this side and throw", 0, 1000)[1][3]
        self.assertIn("\\N", text)
        self.assertIn("\\q2", text)  # libass must not re-wrap our lines


class EndDotTests(unittest.TestCase):
    """No dots at the end of a burned-in caption (2.8.21)."""

    def test_end_dots_are_removed(self):
        for text, expected in (
            ("So he walked out.", "So he walked out"),
            ("and how to make sure that they...", "and how to make sure that they"),
            ("He was hungry…", "He was hungry"),
            ("Mark my words. ", "Mark my words"),
            ("who has better guests than I do today.”", "who has better guests than I do today”"),
            ("(at my door.)", "(at my door)"),
            ("صلى الله عليه وسلم.", "صلى الله عليه وسلم"),
        ):
            self.assertEqual(cs.without_end_dots(text), expected)

    def test_other_punctuation_and_inner_dots_stay(self):
        for text in (
            "Why are you not in your home?",
            "Mark my words!",
            "He has a wife, he has a good wife,",
            "It's 12 o'clock noon. It's Arabia",
            "He [the Prophet ﷺ] left his house",
        ):
            self.assertEqual(cs.without_end_dots(text), text)

    def test_only_dots_becomes_empty(self):
        self.assertEqual(cs.without_end_dots("..."), "")
        self.assertEqual(cs.without_end_dots(" . "), "")


class StableLineBreakTests(unittest.TestCase):
    """2026-12-01: "AND BECAUSE / WE'RE NOT THERE" became three lines when the
    larger highlighted word moved; the breaks must stay put for the whole cue."""

    TEXT = "and because we're not there"

    def _break_layouts(self, style):
        layouts = set()
        for layer, _start, _end, body in cs.cue_events(style, self.TEXT, 0, 3000):
            if body.startswith("{\\an7\\pos("):  # box drawing
                continue
            plain = re.sub(r"\{[^}]*\}", "", body)
            layouts.add(tuple(line.strip() for line in plain.split("\\N")))
            self.assertIn("\\q2", body)
        return layouts

    def test_same_lines_for_every_highlight_step(self):
        checked = 0
        for n in range(300):
            style = cs.generate_style(f"break-check-{n}")
            if not (style.word_highlight and style.accent_color):
                continue
            self.assertEqual(len(self._break_layouts(style)), 1, style.seed)
            checked += 1
        self.assertGreater(checked, 10)

    def test_glow_layer_wraps_like_the_text(self):
        for n in range(300):
            style = cs.generate_style(f"break-check-{n}")
            if style.look == "glow":
                self.assertEqual(len(self._break_layouts(style)), 1, style.seed)


class FaceClearanceTests(unittest.TestCase):
    """Captions grow upward from the 20% line and never reach the speaker's face."""

    # 2.9.27: long enough to need three lines at the fixed size 72.
    TEXT = "Remember every single blessing you will surely be asked about tomorrow"

    def test_low_speaker_limits_lines_and_splits_the_caption(self):
        # Jummah "The Quran's Outcomes" (644-728 s): chin detected at 1168 px.
        style = cs.classic_style()
        self.assertEqual(cs.max_caption_lines(style, 1168), 2)
        parts = cs.split_cues_to_fit([{"start": 10.0, "end": 13.0, "text": self.TEXT}], style, 2)
        self.assertEqual(
            [p["text"] for p in parts],
            ["Remember every single blessing you", "will surely be asked about tomorrow"],
        )
        # Same words in order, back to back over the original time.
        self.assertEqual(" ".join(p["text"] for p in parts), self.TEXT)
        self.assertEqual((parts[0]["start"], parts[-1]["end"]), (10.0, 13.0))
        self.assertEqual(parts[0]["end"], parts[1]["start"])
        for part in parts:
            lines = cs.caption_line_count(style, part["text"].split())
            # The caption's top is below the chin (larger y), with clearance.
            top = cs.CAPTION_BOTTOM_Y - cs.caption_block_height(style, lines)
            self.assertGreaterEqual(top, 1168 + cs.FACE_CLEARANCE_PX)

    def test_split_is_balanced_not_a_lone_word(self):
        style = cs.classic_style()
        style.fontname, style.uppercase = "Arial Black", True
        style.fontsize = cs.readable_fontsize("Arial Black", True)
        text = "Why are you not in your home?"
        parts = cs.split_cues_to_fit([{"start": 0.0, "end": 2.0, "text": text}], style, 1)
        self.assertEqual(" ".join(p["text"] for p in parts), text)
        words = [len(p["text"].split()) for p in parts]
        self.assertLessEqual(max(words) - min(words), 2, parts)

    def test_high_speaker_keeps_two_line_captions_whole(self):
        # Humanity #2 (61-147 s): chin at 640 px. Room for many lines, but the
        # cap is two: a two-line caption stays whole, a three-line one splits.
        style = cs.classic_style()
        max_lines = cs.max_caption_lines(style, 640)
        self.assertEqual(max_lines, cs.MAX_CAPTION_LINES)
        cue = {"start": 0.0, "end": 2.0, "text": "Remember the blessing you will be asked about"}
        self.assertEqual(cs.split_cues_to_fit([cue], style, max_lines), [cue])
        long_cue = {"start": 0.0, "end": 2.0, "text": self.TEXT}
        self.assertEqual(len(cs.split_cues_to_fit([long_cue], style, max_lines)), 2)

    def test_no_face_still_caps_lines(self):
        style = cs.classic_style()
        self.assertEqual(cs.max_caption_lines(style, None), cs.MAX_CAPTION_LINES)
        cue = {"start": 0.0, "end": 2.0, "text": self.TEXT}
        self.assertEqual(cs.split_cues_to_fit([cue], style, None), [cue])
        self.assertFalse(cs.caption_covers_face(style, None))

    def test_never_more_than_two_lines(self):
        # 2026-12-01: an ALL CAPS box caption "YOU UNDERSTAND OTHERS NUMBER THREE"
        # took five lines and rose far up the frame.
        style = cs.classic_style()
        style.uppercase = True
        self.assertEqual(cs.max_caption_lines(style, 300), 2)
        text = "you understand others number three and four"
        parts = cs.split_cues_to_fit([{"start": 0.0, "end": 3.0, "text": text}], style, 2)
        self.assertEqual(" ".join(p["text"] for p in parts), text)
        for part in parts:
            self.assertLessEqual(cs.caption_line_count(style, part["text"].split()), 2)

    def test_speaker_framed_very_low_is_reported(self):
        style = cs.classic_style()
        self.assertEqual(cs.max_caption_lines(style, 1450), 1)
        self.assertTrue(cs.caption_covers_face(style, 1450))
        self.assertFalse(cs.caption_covers_face(style, 1168))


def letter_height(fontname, fontsize, letter):
    """Rendered height in pixels of ``letter`` at this ASS size on the 1080x1920 video."""
    _left, top, _right, bottom = cs._measuring_font(fontname, fontsize).getbbox(letter)
    return bottom - top


class ReadableSizeTests(unittest.TestCase):
    """2.9.27: one fixed caption size on every render (was sized per font to
    40 px lowercase letters, which made Segoe UI 107 - too big on a phone)."""

    def test_every_style_uses_the_one_fixed_size(self):
        self.assertEqual(cs.CAPTION_FONT_SIZE, 72)
        for style in [*THOUSAND, *NEW_SEED_STYLES, *PRO_STYLES, *PRO2_STYLES, cs.classic_style()]:
            self.assertEqual(style.fontsize, cs.CAPTION_FONT_SIZE, style.seed)
        for _ in range(50):
            self.assertEqual(cs.generate_style(cs.new_seed()).fontsize, cs.CAPTION_FONT_SIZE)

    def test_size_is_mobile_friendly(self):
        # Segoe UI Bold at the fixed size: lowercase letters about 27 px on
        # the 1080x1920 video (they were 40 px).
        height = letter_height("Segoe UI", cs.CAPTION_FONT_SIZE, "x")
        self.assertTrue(25 <= height <= 30, height)

    def test_classic_style_keeps_its_outline_share(self):
        style = cs.classic_style()
        self.assertAlmostEqual(style.outline / style.fontsize, 5 / 72, places=2)

    def test_new_clips_have_no_all_caps(self):
        self.assertFalse(any(s.uppercase for s in PRO2_STYLES))

    def test_arabic_lines_use_the_same_size(self):
        style = next(s for s in THOUSAND if s.fontname == "Impact" and s.look != "box")
        text = cs.cue_events(style, "مَرْحَبًا بِرَسُولِ اللَّهِ", 0, 1000)[-1][3]
        self.assertEqual(cs.arabic_fontsize(), cs.CAPTION_FONT_SIZE)
        self.assertIsNone(re.search(r"\\fs\d", text))
        latin = cs.cue_events(style, "They don't keep food", 0, 1000)[-1][3]
        self.assertIsNone(re.search(r"\\fs\d", latin))

    def test_long_cue_is_not_shrunk_without_libass(self):
        # The Pillow fallback used to drop to 30 px type for long cues; it now
        # wraps onto more lines at the same size.
        with tempfile.TemporaryDirectory() as folder:
            short, long = Path(folder) / "short.png", Path(folder) / "long.png"
            clip_engine._caption_png("He was hungry", short)
            # 7 long words: at the old 30 px fallback this fit in the 360 px image.
            clip_engine._caption_png(
                "Remember gratitude, responsibility, accountability, generosity, hospitality, "
                "brotherhood, steadfastness, righteousness, forgiveness",
                long,
            )
            from PIL import Image

            with Image.open(short) as first, Image.open(long) as second:
                self.assertGreater(second.height, first.height)


if __name__ == "__main__":
    unittest.main()
