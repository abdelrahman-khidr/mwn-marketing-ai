"""Illustrated 10 Takeaways designs (2.9.29; families and dials 2.9.31):
art direction, variety, palette, frame, fit, rendering."""

import random
import re
import subprocess
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest import mock

from PIL import Image, ImageChops

from mwn_app import takeaway_designs as TD
from mwn_app import takeaway_styles as S
from mwn_app import takeaways

POINTS = [
    {
        "title": "Do Your Part",
        "body": "A welcoming masjid is one side of the covenant; do your part.",
    },
    {
        "title": "Listen Beyond Your Circle",
        "body": "Spend time with people outside your usual circle " * 3,
    },
] + [
    {"title": f"Point {n}", "body": f"Body of takeaway number {n} & more <text>."}
    for n in range(3, 11)
]
DATA = {
    "cover": {"title": "Our Communal Covenant", "subtitle": "Part 1: Presence"},
    "points": POINTS,
}

ALLOWED_RGB = {tuple(int(h[i : i + 2], 16) for i in (1, 3, 5)) for h in TD.PALETTE.values()} | {
    (0, 0, 0)
}  # black only inside crescent masks


def colours(page: str) -> set:
    found = set()
    for h in re.findall(r"#([0-9A-Fa-f]{6})\b", page):
        found.add(tuple(int(h[i : i + 2], 16) for i in (0, 2, 4)))
    for r, g, b in re.findall(r"rgba?\((\d+),\s*(\d+),\s*(\d+)", page):
        found.add((int(r), int(g), int(b)))
    return found


class DesignChoiceTests(unittest.TestCase):
    def test_shuffle_never_repeats_the_last_layout(self):
        rng = random.Random(3)
        previous = None
        for _ in range(40):
            design = TD.shuffle_design(rng, previous)
            self.assertIn(design["mood"], TD.LAYOUT_MOODS[design["layout"]])
            if previous:
                self.assertNotEqual(design["layout"], previous["layout"])
            previous = design

    def test_style_keeps_its_design_and_name(self):
        style = takeaways.new_style(random.Random(1))
        self.assertIn("design", style)
        self.assertEqual(style["name"], TD.design_name(style["design"]))
        self.assertEqual(S.clean_style(style)["design"], style["design"])
        # A broken saved design is repaired, not dropped silently into errors.
        broken = S.clean_style({**style, "design": {"layout": "nope", "mood": 5}})
        self.assertEqual(broken["design"]["layout"], TD.DEFAULT_DESIGN["layout"])


class DesignPageTests(unittest.TestCase):
    def test_every_layout_and_mood_uses_only_the_masjid_palette(self):
        for layout, moods in TD.LAYOUT_MOODS.items():
            for mood in moods:
                design = {**TD.DEFAULT_DESIGN, "layout": layout, "mood": mood}
                page = TD.build_page(DATA, design, "logo.png")
                extra = colours(page) - ALLOWED_RGB
                self.assertFalse(extra, f"{layout}/{mood} uses {sorted(extra)}")

    def test_text_is_exact_and_escaped(self):
        page = TD.build_page(DATA, TD.DEFAULT_DESIGN, "logo.png")
        self.assertIn("Body of takeaway number 3 &amp; more &lt;text&gt;.", page)
        self.assertIn("A welcoming masjid is one side of the covenant; do your part.", page)
        self.assertIn("Our Communal Covenant", page)
        self.assertEqual(page.count('class="slide '), 11)
        # A counter on each point slide, a swipe cue on all but the last.
        self.assertEqual(page.count('class="foot"'), 10)


LONG_POINTS = [
    {
        "title": "Listen Beyond Your Usual Circle at the Masjid",
        "body": (
            "Spend real time with people outside your usual circle at the masjid so that you can better "
            "understand the struggles they face and the quiet ways you might help them carry it."
        )[:182],
    }
] + POINTS[1:]
LONG_DATA = {
    "cover": {
        "title": "Our Communal Covenant: Your End of the Bargain",
        "subtitle": "Part 1: Presence",
    },
    "points": LONG_POINTS,
}


def look(**dials) -> dict:
    return TD.clean_design({**TD.DEFAULT_DESIGN, **dials})


class LookChoiceTests(unittest.TestCase):
    """2.9.31: families, dials, compatibility rules and the variety rule."""

    def test_enough_families_and_dials(self):
        self.assertGreaterEqual(len(TD.FAMILIES), 14)
        for key in (
            "mood",
            "panel",
            "treatment",
            "ornament",
            "density",
            "light",
            "depth",
            "texture",
            "number",
            "label",
            "logo",
            "swipe",
            "fonts",
        ):
            self.assertGreaterEqual(len(TD.DESIGN_KEYS[key]), 3, key)
        for family, rules in TD.FAMILY_RULES.items():
            drawn = (TD.FAMILY_ART, TD.FLAT_GEOMETRY, TD.COMPOSITIONS)
            self.assertTrue(any(family in table for table in drawn), family)
            self.assertTrue(set(rules["shapes"]) <= set(TD.PANEL_SHAPES), family)

    def test_twenty_shuffles_stay_apart(self):
        for seed in range(5):
            rng = random.Random(seed)
            history = []
            for _ in range(20):
                design = TD.shuffle_design(rng, history[-1] if history else None, history[-20:])
                self.assertEqual(TD.clean_design(design), design)  # obeys every rule
                for old in history[-6:]:
                    self.assertNotEqual(design["layout"], old["layout"])
                    self.assertNotEqual(design["mood"], old["mood"])
                last = history[-1] if history else {}
                for key in ("panel", "ornament", "light"):
                    if key in last and len(TD.allowed_values(design, key)) > 1:
                        self.assertNotEqual(design[key], last[key], key)
                pair = (design["layout"], design["mood"])
                self.assertNotIn(pair, [(d["layout"], d["mood"]) for d in history[-12:]])
                history.append(design)

    def test_shuffles_are_flat_and_every_composition_comes_round(self):
        # 2.9.34: shuffles use the flat kit: flat colour, no ornament, light,
        # depth or texture; every composition comes round and forms vary.
        self.assertEqual(TD.SHUFFLE_FAMILIES, list(TD.COMPOSITIONS))
        rng = random.Random(9)
        history = []
        for _ in range(30):
            design = TD.shuffle_design(rng, history[-1] if history else None, history[-20:])
            self.assertIn(design["layout"], TD.COMPOSITIONS)
            self.assertIn(design["mood"], TD.FLAT_MOODS)
            self.assertIn(design["form"], TD.COMPOSITION_FORMS[design["layout"]])
            if history and len(TD.COMPOSITION_FORMS[design["layout"]]) > 1:
                self.assertNotEqual(design["form"], history[-1]["form"])
            for key, value in (
                ("ornament", "none"),
                ("light", "flat"),
                ("depth", "flat"),
                ("texture", "none"),
            ):
                self.assertEqual(design[key], value)
            history.append(design)
        self.assertEqual({d["layout"] for d in history}, set(TD.COMPOSITIONS))
        for key, least in (
            ("number", 3),
            ("logo", 2),
            ("fonts", 3),
            ("label", 2),
            ("form", 8),
            ("accent", 4),
        ):
            self.assertGreaterEqual(len({d[key] for d in history}), least, key)
        # flat pages carry no gradients, blur, shadows or patterns
        for design in history:
            page = TD.build_page(DATA, design, "logo.png")
            for banned in ("Gradient", "filter=", "<pattern", "box-shadow:0 6", "opacity="):
                self.assertNotIn(banned, page.split("<script>")[0], (design["layout"], banned))

    def test_kit_has_over_a_thousand_looks_that_all_work(self):
        self.assertGreaterEqual(TD.kit_combinations(), 2500)
        # 2.9.35 scenes: every seed draws its own skyline; caravans have camels
        self.assertTrue(set(TD.SCENES) <= set(TD.SHUFFLE_FAMILIES))
        sky = [TD.compose(look(layout="skyline", form="city", seed=n))[0] for n in (1, 2)]
        self.assertNotEqual(sky[0], sky[1])
        self.assertIn(TD.CAMEL, TD.compose(look(layout="caravan", form="minaret"))[0])
        names = set()
        for comp in TD.COMPOSITIONS:
            for region in TD.allowed_values({"layout": comp}, "region"):
                forms = TD.allowed_values({"layout": comp, "region": region}, "form")
                for form, accent in [(f, a) for f in forms for a in TD.COMPOSITION_ACCENTS[comp]]:
                    design = look(
                        layout=comp, form=form, accent=accent, mood="paper", region=region
                    )
                    self.assertEqual(
                        (design["form"], design["accent"], design["region"]), (form, accent, region)
                    )
                    self.assertEqual(design["recipe"], TD.recipe(design))
                    page = TD.build_page(DATA, design, "logo.png")
                    extra = colours(page) - ALLOWED_RGB
                    self.assertFalse(extra, (comp, form, accent, sorted(extra)))
                    x, y, w, h = TD.layout_frame(design)["text"]
                    self.assertEqual(x + w / 2, 540)
                    self.assertTrue(w >= 450 and h >= 340 and y + h <= 1000, (comp, form))
                names.add(TD.design_name(design))
        self.assertTrue(all(len(n) <= 48 for n in names), max(names, key=len))
        # 2.9.33 flat looks saved before the kit keep their family
        saved = TD.clean_design({"layout": "flatarch", "mood": "deep"})
        self.assertEqual(
            (saved["layout"], saved["form"], saved["accent"]), ("flatarch", "none", "none")
        )

    def test_scene_elements_keep_apart(self):
        # 2.9.38: nothing is built where the palms stand, and buildings in a
        # skyline layer never touch, so every element reads on its own.
        for seed in range(12):
            rng = random.Random(seed)
            region = list(TD.REGION_NAMES)[seed % 5]
            layer = TD._skyline(rng, TD.N, 975, 850, 620, region, 150, 0.3, ((0, 190), (890, 1080)))
            spans = sorted(
                (float(a), float(b)) for a, b in re.findall(r'data-x="([\d.-]+) ([\d.-]+)"', layer)
            )
            self.assertTrue(spans)
            for a, b in spans:
                self.assertTrue(b <= 190 + 1e-6 or a >= 190, (seed, a, b))
                self.assertTrue(b <= 890 or a >= 890, (seed, a, b))
            for (a0, b0), (a1, b1) in zip(spans, spans[1:]):
                self.assertLess(b0, a1, (seed, spans))
        # with palms, the masjid scene drops its side minarets
        page = TD.compose(look(layout="skyline", form="masjid", accent="palms"))[0]
        self.assertEqual(page.count('stroke-width="13"'), 2)  # two palm trunks
        self.assertEqual(page.count(TD.CAMEL), 0)
        caravan = TD.compose(look(layout="caravan", form="minaret", accent="palms"))[0]
        self.assertEqual(caravan.count('stroke-width="13"'), 1)

    def test_templates_have_a_hero_and_keep_their_elements_apart(self):
        # 2.9.39: one hero at least 3x any solid supporting element or accent,
        # 2-3 supporting elements, at most 3 accents and 8 elements, no two
        # elements of one colour overlapping, nothing in the text box, and
        # corner ornaments on two corners at most.
        def area(box):
            x0, y0, x1, y1 = box
            return max(0, min(x1, 1080) - max(x0, 0)) * max(0, min(y1, 1080) - max(y0, 0))

        def meet(a, b):
            return a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]

        for comp in TD.TEMPLATES:
            for region in TD.allowed_values({"layout": comp}, "region"):
                for form in TD.allowed_values({"layout": comp, "region": region}, "form"):
                    for accent in TD.COMPOSITION_ACCENTS[comp]:
                        for mood in TD.FLAT_MOODS:
                            for seed in (1, 2):
                                design = look(
                                    layout=comp,
                                    form=form,
                                    accent=accent,
                                    mood=mood,
                                    region=region,
                                    seed=seed,
                                )
                                key = (comp, form, accent, mood, seed)
                                items, geometry = TD.template_parts(design)
                                parts = [i for i in items if i["role"] != "field"]
                                heroes = [i for i in parts if i["role"] == "hero"]
                                support = [i for i in parts if i["role"] == "supporting"]
                                accents = [i for i in parts if i["role"] == "accent"]
                                self.assertEqual(len(heroes), 1, key)
                                self.assertTrue(2 <= len(support) <= 3, key)
                                self.assertLessEqual(len(accents), 3, key)
                                self.assertLessEqual(len(parts), 8, key)
                                hero = heroes[0]
                                for other in support + accents:
                                    if not other["line"]:
                                        self.assertGreaterEqual(
                                            area(hero["bbox"]),
                                            3 * area(other["bbox"]),
                                            (key, other["name"]),
                                        )
                                for a, b in [
                                    (a, b) for i, a in enumerate(parts) for b in parts[i + 1 :]
                                ]:
                                    if a["color"] == b["color"]:
                                        self.assertFalse(
                                            meet(a["bbox"], b["bbox"]), (key, a["name"], b["name"])
                                        )
                                x, y, w, h = geometry[2]
                                for item in parts:
                                    if item["role"] in ("hero", "supporting") and not item["line"]:
                                        self.assertFalse(
                                            meet(item["bbox"], (x, y, x + w, y + h)),
                                            (key, item["name"]),
                                        )
                                corners = [i for i in parts if i["name"] == "corner"]
                                self.assertLessEqual(len(corners), 2, key)
                                page = TD.build_page(DATA, design, "logo.png")
                                self.assertFalse(colours(page) - ALLOWED_RGB, key)

    def test_regions_draw_their_own_architecture(self):
        layers = {
            region: TD._skyline(random.Random(3), TD.N, 975, 850, 620, region, 150, 0.4)
            for region in TD.REGION_NAMES
        }
        self.assertEqual(len(set(layers.values())), 5)
        for region in TD.REGION_NAMES:
            design = look(layout="window", region=region)
            self.assertIn(design["form"], TD.REGION_ARCHES[region])
            self.assertIn(TD.REGION_NAMES[region], TD.design_name(design))
            self.assertEqual(design["recipe"]["region"], TD.REGION_NAMES[region])
        # compositions without architecture have no region
        self.assertEqual(look(layout="specimen", region="ottoman")["region"], "none")
        # shuffles: the region never repeats one of the last 3, and the hero
        # (form) of a composition changes from look to look
        rng = random.Random(21)
        history = []
        for _ in range(60):
            design = TD.shuffle_design(rng, history[-1] if history else None, history[-20:])
            if design["region"] != "none":
                self.assertNotIn(design["region"], {d["region"] for d in history[-3:]})
            self.assertIn("recipe", design)
            history.append(design)
        self.assertEqual({d["region"] for d in history} - {"none"}, set(TD.REGION_NAMES))
        self.assertTrue(set(TD.TEMPLATES) <= {d["layout"] for d in history})

    def test_old_saved_designs_are_kept_or_repaired(self):
        old = {
            "layout": "papercut",
            "mood": "dawn",
            "fonts": "garamond",
            "texture": "glow",
            "swipe": "circle",
            "backdrop": "stars",
            "seed": 4,
        }
        self.assertEqual(TD.clean_design(old), old)
        self.assertTrue(TD.is_legacy(TD.clean_design(old)))
        repaired = TD.clean_design(
            {"layout": "minimal", "mood": "nope", "number": "ribbon", "panel": "arch"}
        )
        self.assertEqual(repaired["number"], "giant")
        self.assertIn(repaired["panel"], TD.FAMILY_RULES["minimal"]["shapes"])
        self.assertIn(repaired["mood"], TD.LAYOUT_MOODS["minimal"])
        self.assertEqual(
            TD.clean_design({"layout": "flatarch", "number": "medallion"})["number"], "hero"
        )
        self.assertNotEqual(
            TD.clean_design({"layout": "rosette", "number": "chip"})["number"], "chip"
        )
        self.assertIn(
            TD.clean_design({"layout": "flatdome", "mood": "midnight"})["mood"], TD.FLAT_MOODS
        )
        self.assertEqual(TD.clean_design({"layout": "rug", "panel": "circle"})["panel"], "arch")
        self.assertNotEqual(
            TD.clean_design({"layout": "zellige", "texture": "halftone"})["texture"], "halftone"
        )
        # Modern-only values stay with modern families, and the other way round.
        self.assertNotEqual(
            TD.clean_design({"layout": "rosette", "number": "hero"})["number"], "hero"
        )
        self.assertEqual(
            TD.clean_design({"layout": "aurora", "ornament": "girih8"})["ornament"], "none"
        )
        self.assertIn(
            TD.clean_design({"layout": "neon", "mood": "pearl"})["mood"], TD.LAYOUT_MOODS["neon"]
        )

    def test_names_fit_the_style_name(self):
        for family in TD.FAMILIES:
            for mood in TD.SCHEMES:
                self.assertLessEqual(len(TD.design_name({"layout": family, "mood": mood})), 40)


class LookPageTests(unittest.TestCase):
    def test_every_family_colour_and_dial_value_uses_only_the_palette(self):
        pages = []
        for family in TD.FAMILIES:
            for mood in TD.SCHEMES:
                pages.append(look(layout=family, mood=mood, seed=len(pages) + 1))
        families = list(TD.FAMILIES)
        for key, values in TD.DESIGN_KEYS.items():
            if key in ("layout", "mood"):
                continue
            for n, value in enumerate(values):
                for family in families[n % len(families) :] + families:
                    design = {
                        **TD.DEFAULT_DESIGN,
                        "layout": family,
                        "panel": TD.FAMILY_RULES[family]["shapes"][0],
                        key: value,
                    }
                    if value in TD.allowed_values(design, key):
                        pages.append(TD.clean_design(design))
                        break
                else:
                    self.fail(f"no family accepts {key}={value}")
        for design in pages:
            page = TD.build_page(DATA, design, "logo.png")
            extra = colours(page) - ALLOWED_RGB
            self.assertFalse(extra, f"{design} uses {sorted(extra)}")

    def test_text_is_exact_and_frame_shared(self):
        design = look(layout="mashrabiya", mood="tide", panel="horseshoe", swipe="dots")
        page = TD.build_page(DATA, design, "logo.png")
        self.assertIn("Body of takeaway number 3 &amp; more &lt;text&gt;.", page)
        self.assertIn("A welcoming masjid is one side of the covenant; do your part.", page)
        self.assertIn("Our Communal Covenant", page)
        self.assertEqual(page.count('class="slide '), 11)
        self.assertEqual(page.count('class="foot"'), 10)
        # One background, drawn once and shown on all 11 slides.
        self.assertEqual(page.count('<g id="bgart">'), 1)
        self.assertEqual(page.count('<use href="#bgart"/>'), 11)
        # The logo block is the same on every slide.
        logos = re.findall(r'<div class="logo[^"]*"[^>]*>', page)
        self.assertEqual(len(logos), 11)
        self.assertEqual(len(set(logos)), 1)

    def test_content_is_centred_and_roomy(self):
        for family, rules in TD.FAMILY_RULES.items():
            for shape in rules["shapes"]:
                for treatment in TD.TREATMENTS:
                    for number in ("rosette", "arch", "ribbon", "giant", "hero", "index"):
                        design = TD.clean_design(
                            {
                                **TD.DEFAULT_DESIGN,
                                "layout": family,
                                "panel": shape,
                                "treatment": treatment,
                                "number": number,
                            }
                        )
                        x, y, w, h = TD.layout_frame(design)["text"]
                        label = (family, design["panel"], design["treatment"], design["number"])
                        self.assertEqual(x + w / 2, 540, label)
                        self.assertGreaterEqual(x, 80, label)
                        self.assertLessEqual(y + h, 1000, label)
                        # The smallest boxes the browser check below proves can
                        # hold a 180-character takeaway at 46 px / 28 px.
                        self.assertGreaterEqual(w, 450, label)
                        self.assertGreaterEqual(h, 340, label)
                        self.assertGreaterEqual(w * h, 199_000, label)
        page = TD.build_page(DATA, look(layout="dunes"), "logo.png")
        self.assertNotIn('class="tbox left"', page)
        self.assertEqual(page.count('class="tbox center"'), 11)


def dump_dom(page_html: str) -> str:
    browser = TD.find_browser()
    with tempfile.TemporaryDirectory() as tmp:
        page = Path(tmp) / "page.html"
        page.write_text(page_html, encoding="utf-8")
        result = subprocess.run(
            [
                browser,
                "--headless=new",
                "--disable-gpu",
                f"--user-data-dir={Path(tmp) / 'profile'}",
                "--window-size=1080,11880",
                "--virtual-time-budget=6000",
                "--dump-dom",
                page.as_uri(),
            ],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=120,
        )
        return result.stdout


@unittest.skipUnless(TD.find_browser(), "needs Microsoft Edge or Google Chrome")
class LookRenderTests(unittest.TestCase):
    def test_long_takeaways_fit_the_tightest_boxes(self):
        tight = [
            look(
                layout="rosette",
                panel="scallop",
                treatment="band",
                number="rosette",
                fonts="bahnschrift",
            ),
            look(
                layout="reflection",
                panel="rounded",
                treatment="cutpaper",
                number="arch",
                fonts="bahnschrift",
            ),
            look(
                layout="rug",
                panel="multifoil",
                treatment="band",
                number="rosette",
                fonts="bahnschrift",
            ),
            look(
                layout="muqarnas",
                panel="shield",
                treatment="cutpaper",
                number="arch",
                fonts="bahnschrift",
            ),
            look(
                layout="mashrabiya",
                panel="oval",
                treatment="band",
                number="rosette",
                fonts="bahnschrift",
            ),
            look(layout="archway", panel="horseshoe", number="hero", fonts="bahnschrift"),
            look(layout="numeral", number="hero", label="pill", fonts="bahnschrift"),
            look(
                layout="glass",
                panel="circle",
                treatment="frosted",
                number="outline",
                fonts="bahnschrift",
            ),
            look(layout="flatdome", mood="teal", fonts="bahnschrift"),
            look(layout="nested", mood="sky", fonts="georgia", number="chip"),
            look(layout="starbadge", mood="paper", fonts="bahnschrift"),
            look(layout="skyline", mood="navy", fonts="bahnschrift", number="chip"),
            look(layout="split", form="dome", mood="teal", fonts="bahnschrift"),
            look(layout="badge", form="star", mood="mist", fonts="bahnschrift"),
            look(layout="trio", form="lantern", mood="navy", fonts="georgia"),
            look(layout="nest", form="round", mood="sky", fonts="bahnschrift"),
            look(layout="window", form="onion", region="persian", mood="deep", fonts="bahnschrift"),
            look(layout="specimen", form="rahl", mood="mist", fonts="bahnschrift", number="chip"),
            look(layout="medallion", form="star", mood="teal", fonts="bahnschrift"),
            look(layout="eclipse", form="moon", mood="navy", fonts="georgia"),
            look(layout="cutpaper", form="onion", mood="paper", fonts="bahnschrift"),
            look(
                layout="caravan", form="masjid", accent="palms", mood="paper", fonts="bahnschrift"
            ),
        ]
        with ThreadPoolExecutor(4) as pool:
            doms = list(
                pool.map(lambda d: dump_dom(TD.build_page(LONG_DATA, d, "logo.png")), tight)
            )
        for design, dom in zip(tight, doms):
            self.assertIn('data-fit="ok"', dom, design)
            sizes = re.search(r'data-sizes="(\d+)/(\d+)"', dom)
            self.assertGreaterEqual(int(sizes.group(1)), 46)
            self.assertGreaterEqual(int(sizes.group(2)), 28)

    def test_every_template_keeps_calm_space(self):
        # 2.9.39: at least 30% of a slide is one calm, unfilled colour.
        designs = [look(layout=comp, mood="deep", seed=5) for comp in (*TD.TEMPLATES, *TD.SCENES)]
        with tempfile.TemporaryDirectory() as tmp:
            paths = [Path(tmp) / f"{d['layout']}.png" for d in designs]
            with ThreadPoolExecutor(4) as pool:
                list(
                    pool.map(
                        lambda pair: TD.render_slides(DATA, pair[0], {4: pair[1]}),
                        zip(designs, paths),
                    )
                )
            for design, path in zip(designs, paths):
                with Image.open(path) as image:
                    pixels = image.convert("RGB").resize((270, 270)).getcolors(270 * 270)
                calm = max(count for count, _ in pixels) / (270 * 270)
                self.assertGreaterEqual(calm, 0.30, (design["layout"], calm))

    def test_look_frame_is_identical_on_every_slide(self):
        self.check_frame(
            look(
                layout="crescent",
                mood="midnight",
                panel="circle",
                logo="stamp",
                swipe="arrow",
                number="medallion",
                texture="none",
                depth="flat",
            )
        )

    def test_flat_frame_is_identical_on_every_slide(self):
        self.check_frame(look(layout="flatcrescent", mood="dusk", logo="roundel"))

    def check_frame(self, design):
        frame = TD.layout_frame(design)
        with tempfile.TemporaryDirectory() as tmp:
            outputs = {i: Path(tmp) / f"s{i}.png" for i in range(11)}
            TD.render_slides(DATA, design, outputs)
            images = [Image.open(outputs[i]).convert("RGB") for i in range(11)]
        lx, ly, size = frame["logo"]
        # Same place on every slide. Edge smooths a scaled logo a little
        # differently at each page offset, so allow a few edge pixels; a moved
        # or different logo would change hundreds.
        logos = [im.convert("L").crop((lx - 40, ly - 40, lx + 40, ly + 40)) for im in images]
        for logo in logos[1:]:
            diff = list(ImageChops.difference(logo, logos[0]).getdata())
            self.assertLessEqual(sum(v > 24 for v in diff), 40)
            self.assertLess(sum(diff) / len(diff), 1.0)
        ax, ay = frame["arrow"]

        def cue(im):
            return (
                im.crop((ax - 24, ay - 24, ax + 24, ay + 24))
                .convert("L")
                .point(lambda v: 255 if v > 150 else 0)
            )

        cues = [cue(im) for im in images]
        self.assertIsNotNone(cues[0].getbbox())
        for drawn in cues[1:10]:
            self.assertIsNone(ImageChops.difference(drawn, cues[0]).getbbox())
        self.assertNotEqual(cues[10].tobytes(), cues[0].tobytes())  # no cue on the last slide
        # The same background on every slide: the margins match. Blur filters
        # rasterise a few pixels differently at each slide's page offset, so
        # count pixels that differ clearly; moved art would differ in thousands.
        for box in ((0, 0, 140, 140), (940, 300, 1080, 700), (0, 860, 140, 960)):
            first = images[0].crop(box)
            for image in images[1:]:
                diff = ImageChops.difference(image.crop(box), first).convert("L")
                changed = sum(1 for v in diff.getdata() if v > 16)
                self.assertLessEqual(changed, 60, box)


@unittest.skipUnless(TD.find_browser(), "needs Microsoft Edge or Google Chrome")
class DesignRenderTests(unittest.TestCase):
    def test_frame_is_identical_on_every_slide(self):
        design = {**TD.DEFAULT_DESIGN, "layout": "cartouche", "mood": "night", "swipe": "circle"}
        with tempfile.TemporaryDirectory() as tmp:
            outputs = {i: Path(tmp) / f"s{i}.png" for i in range(11)}
            TD.render_slides(DATA, design, outputs)
            images = [Image.open(outputs[i]).convert("RGB") for i in range(11)]
        for image in images:
            self.assertEqual(image.size, (1080, 1080))
        # Logo and swipe cue sit in the same pixels on slides 1-10.
        logo = [im.crop((510, 105, 570, 165)).tobytes() for im in images]  # inside the roundel
        self.assertEqual(len(set(logo)), 1)
        # The cue's own light pixels (the dark background's shading can differ
        # by a level or two between slides, so compare the drawn cue only).
        x, y = 983, 968

        def cue(im):
            return (
                im.crop((x - 22, y - 22, x + 22, y + 22))
                .convert("L")
                .point(lambda v: 255 if v > 120 else 0)
            )

        cues = [cue(im) for im in images[:10]]
        for drawn in cues[1:]:
            self.assertIsNone(ImageChops.difference(drawn, cues[0]).getbbox())
        self.assertIsNotNone(cues[0].getbbox())
        # No cue on the last slide.
        self.assertIsNone(cue(images[10]).getbbox())
        # The same background art on every slide (2.9.30): the side margins
        # (lanterns, stars, moon, arcade) match, give or take a shading level.
        for box in ((0, 0, 145, 1080), (935, 0, 1080, 900)):
            first = images[0].crop(box)
            for image in images[1:]:
                diff = ImageChops.difference(image.crop(box), first).convert("L")
                # Gradient dithering differs by a few levels; moved art by 100+.
                self.assertLessEqual(max(diff.getdata()), 16, box)

    def test_carousel_falls_back_to_classic_without_a_browser(self):
        with tempfile.TemporaryDirectory() as tmp:
            data = {**DATA, "style": takeaways.new_style(random.Random(2))}
            with mock.patch.object(TD, "find_browser", return_value=None):
                takeaways.render_slides(tmp, data, [0, 1])
            self.assertIn("No Microsoft Edge", takeaways.last_render_problem)
            self.assertTrue(takeaways.slide_path(tmp, 1).is_file())


if __name__ == "__main__":
    unittest.main()
