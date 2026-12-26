"""Random, always-readable burned-in caption styles (one style per clip).

Each clip gets a seed; ``generate_style(seed)`` turns it into the same
``CaptionStyle`` every time, so a re-render or trim keeps the clip's look.
The seed ``"classic"`` is the app's original white-on-black-outline style,
used for clips made before random styles existed and when the setting is off.

Styles are built from curated palette presets (``CONFIG["palettes"]``) and
must pass ``style_problems()`` (enforced, and covered by tests):
* WCAG contrast of at least 4.5:1 for text and accent against what sits
  directly behind the letters (outline, or box blended with white).
* Accent vs text: CIEDE2000 Delta-E >= 25, and >= 15 under simulated
  protanopia/deuteranopia, so highlights stand out for everyone.
* No harsh primaries/neon green as text, no muddy or mid-gray colors, no dark
  text without a box, no red+green pairs, no vibrating complementary pairs,
  outlines always neutral and dark.
* Look, font, ALL CAPS and outline thickness are matched; at most two of word
  highlight / keyword color / tilt per clip.
* The only animation is the highlight on the word being spoken (no pop-in,
  fades or other movement).
* Per-word tags (highlight, keyword color) are never applied to cues that
  contain Arabic: splitting an Arabic run into tagged pieces can break letter
  joining and right-to-left order in libass.
* Fonts are Windows-shipped files from ``C:\\Windows\\Fonts`` (the folder the
  ``subtitles`` filter already loads). Arabic cues always switch to Arial
  Bold: its vowel marks are slanted as in print, where Segoe UI draws them as
  flat dashes (2.9.80). Display fonts like Impact have no Arabic at all.
"""

from __future__ import annotations

import os
import random
import re
from dataclasses import asdict, dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Any

CLASSIC_SEED = "classic"

# ---------------------------------------------------------------------------
# Tunable configuration: edit these tables to change how styles are chosen.
# Weights are relative: a weight of 4 is picked twice as often as 2.
# ---------------------------------------------------------------------------
CONFIG: dict[str, Any] = {
    # Curated palette presets. Each pairs text, an optional accent (highlighted
    # words) and what sits behind the letters: a neutral outline, or a box.
    #   kind:    "outline" (outline/glow/heavy_shadow looks) or "box"
    #   behind:  outline color, or box color
    #   accents: highlight colors; empty = no per-word color for this preset
    #   looks:   looks this palette may use (glow only with white text;
    #            heavy_shadow only with a black outline)
    # Yellow #FFD60A -> #F8D528, #FFE14D -> #FADD52 and orange #FFB347 ->
    # #F9B24D: the originals are 100% saturated (or 52% light in the
    # yellow band) and fail the taste rules below; each change is under
    # Delta-E 2.3, i.e. not visibly different.
    "palettes": {
        # The most popular creator look: white words, yellow highlight.
        "white_yellow": {
            "weight": 10,
            "kind": "outline",
            "text": "#FFFFFF",
            "accents": ["#F8D528"],
            "behind": "#000000",
            "looks": {"outline": 5, "glow": 2, "heavy_shadow": 2},
        },
        "yellow_white": {
            "weight": 6,
            "kind": "outline",
            "text": "#FADD52",
            "accents": ["#FFFFFF"],
            "behind": "#000000",
            "looks": {"outline": 4, "heavy_shadow": 2},
        },
        "white_cyan_navy": {
            "weight": 4,
            "kind": "outline",
            "text": "#FFFFFF",
            "accents": ["#4CC9F0"],
            "behind": "#0B132B",
            "looks": {"outline": 3, "glow": 2},
        },
        "white_pink": {
            "weight": 4,
            "kind": "outline",
            "text": "#FFFFFF",
            "accents": ["#FF6B9D"],
            "behind": "#000000",
            "looks": {"outline": 3, "glow": 2, "heavy_shadow": 1},
        },
        "soft_orange_white": {
            "weight": 3,
            "kind": "outline",
            "text": "#F9B24D",
            "accents": ["#FFFFFF"],
            "behind": "#1A0F0A",
            "looks": {"outline": 1},
        },
        # Boxes. #E63946 gives white text only 4.0:1, so the crimson is
        # deepened to #D62839 (4.6:1). Yellow/cyan accents fail 4.5:1 on
        # mid-tone boxes, so those boxes highlight nothing (white text only).
        "crimson_box": {
            "weight": 3,
            "kind": "box",
            "text": "#FFFFFF",
            "accents": [],
            "behind": "#D62839",
            "looks": {"box": 1},
        },
        "royal_blue_box": {
            "weight": 3,
            "kind": "box",
            "text": "#FFFFFF",
            "accents": [],
            "behind": "#3A5BD9",
            "looks": {"box": 1},
        },
        "violet_box": {
            "weight": 2,
            "kind": "box",
            "text": "#FFFFFF",
            "accents": [],
            "behind": "#7B2FF7",
            "looks": {"box": 1},
        },
        "smoke_box": {  # near-black at 70% opacity
            "weight": 4,
            "kind": "box",
            "box_alpha": 0x4D,
            "text": "#FFFFFF",
            "accents": ["#F8D528"],
            "behind": "#111111",
            "looks": {"box": 1},
        },
        "black_on_yellow_box": {
            "weight": 3,
            "kind": "box",
            "text": "#111111",
            "accents": ["#1D3FBF"],
            "behind": "#F8D528",
            "looks": {"box": 1},
        },
        "black_on_white_box": {
            "weight": 2,
            "kind": "box",
            "text": "#111111",
            "accents": ["#1D3FBF", "#C1121F"],
            "behind": "#FFFFFF",
            "looks": {"box": 1},
        },
        # 2.9.8 (user request: many more, very visible colors). Only seeds made
        # by ``new_seed`` from 2.9.8 on ("p2-…") draw from these, so a clip
        # saved earlier keeps its look. Light text colors keep saturation at
        # or under 95% (the oversaturation rule); every pair below passes
        # ``style_problems`` including the colour-blind checks.
        **{
            name: {"weight": 1, "kind": "outline", "text": text, "accents": accents,
                   "behind": behind, "looks": looks}
            for name, text, accents, behind, looks in (
                ("cyan_yellow", "#5CE1E6", ["#F8D528"], "#000000",
                 {"outline": 3, "glow": 2, "heavy_shadow": 1}),
                ("mint_pink", "#6EF0B4", ["#F590C6", "#C3A6F5"], "#000000",
                 {"outline": 3, "heavy_shadow": 1}),
                ("lime_white", "#C6F432", ["#FFFFFF"], "#000000",
                 {"outline": 3, "heavy_shadow": 1}),
                ("sky_yellow", "#82C6F5", ["#F8D528"], "#0B132B", {"outline": 3}),
                ("lavender_yellow", "#C3A6F5", ["#F8D528", "#FFFFFF"], "#000000",
                 {"outline": 3, "heavy_shadow": 1}),
                ("pink_white", "#F590C6", ["#FFFFFF", "#F8D528"], "#000000",
                 {"outline": 3, "glow": 2}),
                ("coral_white", "#F78B6A", ["#FFFFFF"], "#000000",
                 {"outline": 3, "heavy_shadow": 1}),
                ("peach_cyan", "#F7C6A3", ["#4CC9F0"], "#000000", {"outline": 3}),
                ("aqua_yellow", "#4DE8D0", ["#F8D528", "#C3A6F5"], "#000000",
                 {"outline": 3, "heavy_shadow": 1}),
                ("gold_white", "#F5C542", ["#FFFFFF", "#4CC9F0"], "#000000",
                 {"outline": 3, "heavy_shadow": 1}),
                ("light_red_white", "#F57272", ["#FFFFFF"], "#000000",
                 {"outline": 3, "heavy_shadow": 1}),
                ("orange_white", "#F99F45", ["#FFFFFF", "#4CC9F0"], "#000000",
                 {"outline": 3, "heavy_shadow": 1}),
                ("lemon_pink", "#F2F27A", ["#F590C6", "#4CC9F0"], "#000000", {"outline": 3}),
                ("white_lime", "#FFFFFF", ["#C6F432"], "#000000",
                 {"outline": 3, "heavy_shadow": 1}),
                ("white_orange", "#FFFFFF", ["#F99F45"], "#000000",
                 {"outline": 3, "heavy_shadow": 1}),
                ("white_lavender", "#FFFFFF", ["#B794F6"], "#000000", {"outline": 3, "glow": 1}),
                ("white_coral", "#FFFFFF", ["#FF8A65"], "#000000",
                 {"outline": 3, "heavy_shadow": 1}),
            )
        },
        **{
            name: {"weight": 1, "kind": "box", "text": text, "accents": accents,
                   "behind": behind, "looks": {"box": 1}}
            for name, text, accents, behind in (
                ("teal_box", "#FFFFFF", [], "#0F766E"),
                ("emerald_box", "#FFFFFF", [], "#15803D"),
                ("magenta_box", "#FFFFFF", [], "#B5179E"),
                ("navy_box", "#FFFFFF", ["#F8D528", "#4CC9F0"], "#1E3A8A"),
                ("purple_box", "#FFFFFF", ["#F8D528"], "#5B21B6"),
                ("burnt_orange_box", "#FFFFFF", [], "#C2410C"),
                ("black_box_cyan", "#FFFFFF", ["#4CC9F0"], "#111111"),
                ("black_box_pink", "#FFFFFF", ["#F590C6"], "#111111"),
                ("black_box_lime", "#FFFFFF", ["#C6F432"], "#111111"),
                ("orange_box", "#111111", [], "#F99F45"),
                ("cyan_box", "#111111", [], "#22D3EE"),
                ("pink_box", "#111111", [], "#F472B6"),
                ("lime_box", "#111111", ["#5B21B6"], "#A3E635"),
                ("mint_box", "#111111", ["#1D3FBF"], "#6EF0B4"),
                ("lavender_box", "#111111", [], "#C9A7FF"),
            )
        },
    },
    # Small random variation inside a preset (fractions of HSL hue/lightness);
    # any variation that breaks a rule is dropped and the preset color is kept.
    "jitter": 0.04,
    # Windows font family -> (weight, size range, heavy/condensed).
    # Sizes are for the 1080x1920 canvas; wide fonts get smaller ranges.
    "fonts": {
        "Segoe UI": (4, (68, 80), False),
        "Segoe UI Black": (3, (64, 76), True),
        "Arial Black": (2, (58, 68), True),
        "Impact": (2, (74, 88), True),
        "Bahnschrift": (2, (70, 84), True),
        "Trebuchet MS": (1, (68, 80), False),
    },
    # Fonts each look may use: heavy faces for boxes and bold outlines,
    # cleaner faces for glow and shadow.
    "look_fonts": {
        "box": ["Impact", "Arial Black", "Segoe UI Black"],
        "outline": ["Impact", "Arial Black", "Segoe UI Black"],
        "glow": ["Segoe UI", "Bahnschrift", "Trebuchet MS"],
        "heavy_shadow": ["Segoe UI", "Bahnschrift", "Trebuchet MS"],
    },
    "arabic_font": "Arial",
    # For a sign such as \ufdfa inside an English caption, so its words keep
    # the look of the other captions.
    "sign_font": "Segoe UI",
    # Outline thickness as a fraction of font size (non-box looks).
    "outline_ratio": (0.06, 0.09),
    # Chance (0-1) that each extra is switched on for a clip. At most
    # ``max_extras`` of word highlight / keyword color are kept.
    # The only animation is the highlight on the word being spoken: no
    # pop-in, fades or other movement. Captions are never tilted.
    "chance": {
        "uppercase": 0.45,  # heavy/condensed fonts only
        "word_highlight": 0.5,
        "keyword_color": 0.35,  # static color; only when word highlight is off
    },
    "max_extras": 2,
    # Never used as text: harsh pure primaries and tiring neon green.
    "banned_text_colors": ["#FF0000", "#0000FF", "#00FF00", "#39FF14"],
    "min_delta_e": 25.0,  # text vs accent, CIEDE2000
    "min_delta_e_colorblind": 15.0,  # same, after protan/deutan simulation
    # Until 2.8.19 each style drew its caption bottom edge from this range.
    # It is still drawn (so a saved seed keeps its colors and extras), but
    # every caption now sits at CAPTION_BOTTOM_Y.
    "bottom_y": (1448, 1488),
    "min_contrast": 4.5,
    # -----------------------------------------------------------------------
    # Professional styles (2.9.25). Every new clip uses these ("p3-" seeds);
    # the tables above stay only so clips saved earlier keep their look.
    # Built from what caption guides in 2026 describe as professional rather
    # than loud: white text (or black on a white box), at most ONE accent
    # colour, a clean bold sans-serif, a thin dark outline or soft shadow, or
    # a calm dark/brand box; no neon, glow, coloured text or condensed meme
    # fonts; emphasis on the spoken word or on one key word, never many.
    # -----------------------------------------------------------------------
    "pro_palettes": {
        # Classic creator look, toned for brands: white words, gold emphasis.
        "pro_white_gold": {"weight": 4, "kind": "outline", "text": "#FFFFFF",
                           "accents": ["#F8D528"], "behind": "#0A0C12",
                           "looks": {"outline": 3, "soft_shadow": 2}},
        "pro_white_amber": {"weight": 2, "kind": "outline", "text": "#FFFFFF",
                            "accents": ["#F9B24D"], "behind": "#0A0C12",
                            "looks": {"outline": 3, "soft_shadow": 2}},
        # The masjid logo's teal, lightened to stay readable on a dark outline.
        "pro_white_teal": {"weight": 3, "kind": "outline", "text": "#FFFFFF",
                           "accents": ["#5CC8D4"], "behind": "#0A0C12",
                           "looks": {"outline": 3, "soft_shadow": 2}},
        # Minimal: plain white, nothing highlighted.
        "pro_white_clean": {"weight": 3, "kind": "outline", "text": "#FFFFFF",
                            "accents": [], "behind": "#0A0C12",
                            "looks": {"outline": 1, "soft_shadow": 2}},
        # Subtitle-block looks: a calm box behind the words.
        "pro_smoke_box": {"weight": 3, "kind": "box", "text": "#FFFFFF",
                          "accents": ["#F8D528"], "behind": "#111111", "box_alpha": 0x4D,
                          "looks": {"box": 1}},
        "pro_charcoal_box": {"weight": 2, "kind": "box", "text": "#FFFFFF",
                             "accents": ["#5CC8D4"], "behind": "#16181D", "box_alpha": 0x1A,
                             "looks": {"box": 1}},
        # The logo's navy.
        "pro_navy_box": {"weight": 2, "kind": "box", "text": "#FFFFFF",
                         "accents": ["#F8D528"], "behind": "#1A5C7A",
                         "looks": {"box": 1}},
        "pro_white_box": {"weight": 2, "kind": "box", "text": "#111111",
                          "accents": ["#1A5C7A"], "behind": "#FFFFFF",
                          "looks": {"box": 1}},
    },
    # Clean, wide sans-serifs only (Montserrat, the most used caption font,
    # is not shipped with Windows; Segoe UI Bold is the closest). Bahnschrift
    # was tried and dropped: libass draws the variable font at its thin
    # default weight, so its captions looked small and weak on real video.
    # A sky-blue accent was dropped too: next to the teal it looked the same.
    "pro_look_fonts": {
        "outline": ["Segoe UI", "Segoe UI Black"],
        "soft_shadow": ["Segoe UI"],
        "box": ["Segoe UI", "Segoe UI Black"],
    },
    # Outline as a fraction of font size: thinner than the old 6-9%.
    "pro_outline_ratio": {"outline": (0.045, 0.06), "soft_shadow": (0.025, 0.035)},
    "pro_chance": {"uppercase": 0.25, "word_highlight": 0.5},
    # -----------------------------------------------------------------------
    # Wider professional palette (2.9.26, user request: much more colour
    # variety, still very visible and professional). New clips ("p4-" seeds)
    # pick a base (text colour on an outline, or a box), then one accent.
    # Every base x accent pair is checked with ``style_problems`` (4.5:1
    # contrast, Delta-E vs the text, colour-blind distinctness, no red+green
    # or vibrating pairs) and pairs that fail are never used.
    # All colours are muted/softened versions, never pure or neon.
    # -----------------------------------------------------------------------
    "pro2": {
        # name: (kind, text, behind, box_alpha, weight)
        "bases": {
            # Text on a thin dark outline / soft shadow.
            "pro2_white": ("outline", "#FFFFFF", "#0A0C12", 0, 6.0),
            "pro2_ivory": ("outline", "#FAF0D7", "#0A0C12", 0, 2.0),
            "pro2_soft_gold": ("outline", "#F5DC7A", "#0A0C12", 0, 2.0),
            "pro2_ice": ("outline", "#D9EAF7", "#0A0C12", 0, 1.5),
            "pro2_blush": ("outline", "#F7DDE4", "#0A0C12", 0, 1.0),
            "pro2_mint_white": ("outline", "#DDF7EC", "#0A0C12", 0, 1.0),
            # White text on a deep, muted box.
            "pro2_smoke_box": ("box", "#FFFFFF", "#111111", 0x4D, 1.2),
            "pro2_charcoal_box": ("box", "#FFFFFF", "#16181D", 0x1A, 1.0),
            "pro2_navy_box": ("box", "#FFFFFF", "#1A5C7A", 0, 1.0),
            "pro2_deep_teal_box": ("box", "#FFFFFF", "#0B4A4E", 0, 0.8),
            "pro2_forest_box": ("box", "#FFFFFF", "#1E4D3A", 0, 0.8),
            "pro2_burgundy_box": ("box", "#FFFFFF", "#7A1F3D", 0, 0.8),
            "pro2_plum_box": ("box", "#FFFFFF", "#4A2A6B", 0, 0.8),
            "pro2_slate_box": ("box", "#FFFFFF", "#334155", 0, 0.8),
            "pro2_royal_box": ("box", "#FFFFFF", "#1E3A8A", 0, 0.8),
            "pro2_espresso_box": ("box", "#FFFFFF", "#3E2C23", 0, 0.6),
            # Dark text on a light box.
            "pro2_white_box": ("box", "#111111", "#FFFFFF", 0, 1.0),
            "pro2_ivory_box": ("box", "#111111", "#FFF3D6", 0, 0.8),
            "pro2_gold_box": ("box", "#111111", "#F8D528", 0, 0.6),
        },
        # Light accents (for dark outlines/boxes) and deep accents (light boxes).
        "accents": {
            "white": "#FFFFFF",
            "gold": "#F8D528",
            "amber": "#F9B24D",
            "teal": "#5CC8D4",
            "coral": "#FF8A70",
            "rose": "#F49AC1",
            "mint": "#6EE7B7",
            "lavender": "#B9A6FF",
            "periwinkle": "#8FB0FF",
            "peach": "#FDBA8C",
            "lime": "#C5E86C",
            "sky": "#7DD3FC",
            "navy": "#1A5C7A",
            "burgundy": "#9F1239",
            "deep_teal": "#0F766E",
            "plum": "#6B21A8",
            "royal": "#1D3FBF",
            "forest": "#166534",
        },
        "no_accent_chance": 0.12,
    },
}

PRO_SEED_PREFIX = "p3-"  # 2.9.25 professional styles (kept for saved clips)
PRO2_SEED_PREFIX = "p4-"  # 2.9.26 wider professional palette (new clips)

# Bottom edge of every caption block: 20% from the bottom of the 1080x1920
# video (user decision, 2026-11-25). Text grows upward from here (\an2), so
# one-line and three-line captions end at the same height. Until 2.8.19 it
# was drawn per clip from 1448-1488 (23-25% from the bottom). Earlier
# measurement: a bottom edge at 1580 overlapped Instagram's open-Reel
# description and username, so check a posted Reel at 1536.
# The 11 palettes that existed before 2.9.8, in their original order. Seeds
# made before 2.9.8 pick only from these (with their weights), so a saved
# clip's look never changes; seeds from ``new_seed`` ("p2-…") pick evenly
# from every palette.
ORIGINAL_PALETTES = (
    "white_yellow",
    "yellow_white",
    "white_cyan_navy",
    "white_pink",
    "soft_orange_white",
    "crimson_box",
    "royal_blue_box",
    "violet_box",
    "smoke_box",
    "black_on_yellow_box",
    "black_on_white_box",
)
PALETTE_SEED_PREFIX = "p2-"
# A new style's main caption color (text color, or box color for a box look)
# must differ this much (CIEDE2000) from the colors it must not repeat.
MIN_REPEAT_DELTA_E = 15.0

CAPTION_BOTTOM_FRACTION = 0.20
CAPTION_BOTTOM_Y = round(1920 * (1 - CAPTION_BOTTOM_FRACTION))

ARABIC_RE = re.compile(r"[\u0600-\u06ff\u0750-\u077f\u08a0-\u08ff\ufb50-\ufdff\ufe70-\ufeff]")
KEYWORD_RE = re.compile(r"^\W*(\d[\d,.:%]*|[^\W\d_]{7,})\W*$")


@dataclass
class CaptionStyle:
    seed: str
    preset: str = "classic"
    look: str = "outline"
    fontname: str = "Segoe UI"
    fontsize: int = 72
    bold: bool = True
    text_color: str = "#FFFFFF"
    outline_color: str = "#0A0C12"
    outline: float = 5.0
    shadow: float = 3.0
    shadow_color: str = "#000000"
    shadow_alpha: int = 0x28  # ASS alpha: 0 opaque, 255 invisible
    box_color: str = ""
    box_alpha: int = 0
    glow_color: str = ""
    accent_color: str = ""  # highlight / keyword color
    uppercase: bool = False
    word_highlight: bool = False
    highlight_scale: int = 100
    keyword_color: bool = False
    key_words: int = 2  # how they are chosen: 1 = by length only (before 2.15.0)
    max_keywords: int = 0  # keyword colour on at most this many words per cue (0 = all)
    bottom_y: int = CAPTION_BOTTOM_Y
    edge_blur: float = 0.0
    extras: dict[str, Any] = field(default_factory=dict)

    def summary(self) -> dict[str, Any]:
        """JSON-friendly description saved in the project manifest."""
        data = asdict(self)
        data.pop("extras", None)
        return data


# ---------------------------------------------------------------------------
# Color helpers
# ---------------------------------------------------------------------------
def _rgb(hex_color: str) -> tuple[int, int, int]:
    value = hex_color.lstrip("#")
    return int(value[0:2], 16), int(value[2:4], 16), int(value[4:6], 16)


def ass_color(hex_color: str) -> str:
    """``#RRGGBB`` as an ASS inline color (``&HBBGGRR&``)."""
    r, g, b = _rgb(hex_color)
    return f"&H{b:02X}{g:02X}{r:02X}&"


def ass_alpha(alpha: int) -> str:
    return f"&H{max(0, min(255, int(alpha))):02X}&"


def relative_luminance(hex_color: str) -> float:
    def channel(value: int) -> float:
        c = value / 255
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4

    r, g, b = _rgb(hex_color)
    return 0.2126 * channel(r) + 0.7152 * channel(g) + 0.0722 * channel(b)


def contrast_ratio(first: str, second: str) -> float:
    a, b = relative_luminance(first), relative_luminance(second)
    lighter, darker = max(a, b), min(a, b)
    return (lighter + 0.05) / (darker + 0.05)


def _hex(rgb: tuple[float, float, float]) -> str:
    return "#{:02X}{:02X}{:02X}".format(*(max(0, min(255, round(c))) for c in rgb))


def _to_linear(c: float) -> float:
    c /= 255
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4


def _from_linear(c: float) -> float:
    c = max(0.0, min(1.0, c))
    return 255 * (12.92 * c if c <= 0.0031308 else 1.055 * c ** (1 / 2.4) - 0.055)


def to_lab(hex_color: str) -> tuple[float, float, float]:
    """sRGB hex -> CIE L*a*b* (D65)."""
    r, g, b = (_to_linear(c) for c in _rgb(hex_color))
    x = (0.4124564 * r + 0.3575761 * g + 0.1804375 * b) / 0.95047
    y = 0.2126729 * r + 0.7151522 * g + 0.0721750 * b
    z = (0.0193339 * r + 0.1191920 * g + 0.9503041 * b) / 1.08883

    def f(t: float) -> float:
        return t ** (1 / 3) if t > 216 / 24389 else (24389 / 27 * t + 16) / 116

    fx, fy, fz = f(x), f(y), f(z)
    return 116 * fy - 16, 500 * (fx - fy), 200 * (fy - fz)


def delta_e_2000(first: str, second: str) -> float:
    """CIEDE2000 perceptual color difference (about 2.3 = just noticeable)."""
    from math import atan2, cos, degrees, exp, hypot, radians, sin, sqrt

    l1, a1, b1 = to_lab(first)
    l2, a2, b2 = to_lab(second)
    c_bar = (hypot(a1, b1) + hypot(a2, b2)) / 2
    g = 0.5 * (1 - sqrt(c_bar**7 / (c_bar**7 + 25**7)))
    a1p, a2p = a1 * (1 + g), a2 * (1 + g)
    c1p, c2p = hypot(a1p, b1), hypot(a2p, b2)
    h1p = degrees(atan2(b1, a1p)) % 360 if c1p else 0.0
    h2p = degrees(atan2(b2, a2p)) % 360 if c2p else 0.0
    dl, dc = l2 - l1, c2p - c1p
    if not c1p * c2p:
        dh = 0.0
    elif abs(h2p - h1p) <= 180:
        dh = h2p - h1p
    else:
        dh = h2p - h1p - 360 if h2p > h1p else h2p - h1p + 360
    dH = 2 * sqrt(c1p * c2p) * sin(radians(dh / 2))
    l_bar, cp_bar = (l1 + l2) / 2, (c1p + c2p) / 2
    if not c1p * c2p:
        h_bar = h1p + h2p
    elif abs(h1p - h2p) <= 180:
        h_bar = (h1p + h2p) / 2
    else:
        h_bar = (h1p + h2p + 360) / 2 if h1p + h2p < 360 else (h1p + h2p - 360) / 2
    t = (
        1
        - 0.17 * cos(radians(h_bar - 30))
        + 0.24 * cos(radians(2 * h_bar))
        + 0.32 * cos(radians(3 * h_bar + 6))
        - 0.20 * cos(radians(4 * h_bar - 63))
    )
    s_l = 1 + 0.015 * (l_bar - 50) ** 2 / sqrt(20 + (l_bar - 50) ** 2)
    s_c = 1 + 0.045 * cp_bar
    s_h = 1 + 0.015 * cp_bar * t
    r_t = (
        -2
        * sqrt(cp_bar**7 / (cp_bar**7 + 25**7))
        * sin(radians(60 * exp(-(((h_bar - 275) / 25) ** 2))))
    )
    return sqrt((dl / s_l) ** 2 + (dc / s_c) ** 2 + (dH / s_h) ** 2 + r_t * (dc / s_c) * (dH / s_h))


# Machado, Oliveira & Fernandes (2009), severity 1.0, linear RGB.
_CVD_MATRICES = {
    "protanopia": (
        (0.152286, 1.052583, -0.204868),
        (0.114503, 0.786281, 0.099216),
        (-0.003882, -0.048116, 1.051998),
    ),
    "deuteranopia": (
        (0.367322, 0.860646, -0.227968),
        (0.280085, 0.672501, 0.047413),
        (-0.011820, 0.042940, 0.968881),
    ),
}


def simulate_colorblind(hex_color: str, kind: str) -> str:
    """How ``hex_color`` looks with protanopia or deuteranopia."""
    linear = [_to_linear(c) for c in _rgb(hex_color)]
    r, g, b = (_from_linear(sum(m * c for m, c in zip(row, linear))) for row in _CVD_MATRICES[kind])
    return _hex((r, g, b))


def to_hsl(hex_color: str) -> tuple[float, float, float]:
    """(hue degrees, saturation 0-1, lightness 0-1)."""
    import colorsys

    r, g, b = (c / 255 for c in _rgb(hex_color))
    h, light, s = colorsys.rgb_to_hls(r, g, b)
    return h * 360, s, light


def from_hsl(hue: float, saturation: float, lightness: float) -> str:
    import colorsys

    r, g, b = colorsys.hls_to_rgb((hue % 360) / 360, lightness, saturation)
    return _hex((r * 255, g * 255, b * 255))


def _is_red(hex_color: str) -> bool:
    h, s, _l = to_hsl(hex_color)
    return s > 0.4 and (h < 20 or h > 340)


def _is_green(hex_color: str) -> bool:
    h, s, _l = to_hsl(hex_color)
    return s > 0.4 and 75 <= h <= 165


def _vibrates(first: str, second: str) -> bool:
    """Fully saturated near-complementary pair (edges appear to shimmer)."""
    h1, s1, l1 = to_hsl(first)
    h2, s2, l2 = to_hsl(second)
    gap = abs(h1 - h2) % 360
    gap = min(gap, 360 - gap)
    return gap >= 150 and s1 >= 0.85 and s2 >= 0.85 and 0.3 <= l1 <= 0.7 and 0.3 <= l2 <= 0.7


def _is_muddy(hex_color: str) -> bool:
    """Brown/olive/khaki/mustard/beige and mid-grays read as dull and dated."""
    h, s, light = to_hsl(hex_color)
    if s < 0.08:
        return 0.2 < light < 0.85  # mid-grays (near-white and near-black are fine)
    return 30 <= h <= 60 and (s < 0.6 or light < 0.55)


def _is_neutral_dark(hex_color: str) -> bool:
    """Black, near-black, or a very dark tint (outlines must be this)."""
    return to_hsl(hex_color)[2] <= 0.16


def _effective_box(hex_color: str, alpha: int) -> str:
    """Box color as seen over the brightest plausible video (white).

    A semi-transparent box lets the video show through; assuming pure white
    behind it gives the worst case for light text.
    """
    opacity = 1 - alpha / 255
    r, g, b = _rgb(hex_color)
    blend = [round(c * opacity + 255 * (1 - opacity)) for c in (r, g, b)]
    return "#{:02X}{:02X}{:02X}".format(*blend)


def _weighted(rng: random.Random, table: dict[str, Any], weight_index: int | None = None):
    names = list(table)
    weights = [table[name] if weight_index is None else table[name][weight_index] for name in names]
    return rng.choices(names, weights=weights, k=1)[0]


# ---------------------------------------------------------------------------
# Style generation
# ---------------------------------------------------------------------------
def classic_style() -> CaptionStyle:
    """The app's original caption look, at the fixed caption size."""
    fontsize = CAPTION_FONT_SIZE
    # Outline and shadow keep their original share of the size (5 and 3 at 72).
    return CaptionStyle(
        seed=CLASSIC_SEED,
        fontsize=fontsize,
        outline=round(5 * fontsize / 72, 1),
        shadow=round(3 * fontsize / 72, 1),
    )


def caption_main_color(style: CaptionStyle) -> str:
    """The color a viewer sees as "the caption color": the box for a box
    look, otherwise the text."""
    return style.box_color if style.look == "box" and style.box_color else style.text_color


def is_pro(style: CaptionStyle) -> bool:
    """A professional style (2.9.25 on)."""
    return style.preset in CONFIG["pro_palettes"] or style.preset in CONFIG["pro2"]["bases"]


PRO_TEXT_COLORS = {"#FFFFFF", "#111111"} | {
    base[1] for base in CONFIG["pro2"]["bases"].values()
}


def signature_color(style: CaptionStyle) -> str:
    """The colour that sets a style apart from another.

    Professional outline styles all use white text, so their accent (or plain
    white when there is none) is what tells two of them apart.
    """
    if is_pro(style) and style.look != "box":
        return style.accent_color or style.text_color
    return caption_main_color(style)


def _repeats(style: CaptionStyle, avoided: list[CaptionStyle]) -> bool:
    """True when ``style`` reuses a palette or a signature color of ``avoided``."""
    main = signature_color(style)
    return any(
        style.preset == other.preset
        or delta_e_2000(main, signature_color(other)) < MIN_REPEAT_DELTA_E
        for other in avoided
    )


def new_seed(avoid: list[str] | tuple[str, ...] = ()) -> str:
    """A new random style seed whose colors do not repeat ``avoid``.

    ``avoid`` holds seeds of styles not to repeat (a clip's earlier renders,
    or the clips rendered just before it). The new style uses a different
    palette and a clearly different main caption color from every one of
    them (2.9.8). When that is impossible for all of them, the most recent
    (last) one is still never repeated.
    """
    system = random.SystemRandom()
    avoided = [
        generate_style(seed)
        for seed in avoid
        if seed and str(seed) != CLASSIC_SEED
    ]

    def draw() -> str:
        # Professional styles only from 2.9.25; the wider palette from 2.9.26.
        return f"{PRO2_SEED_PREFIX}{system.getrandbits(48):012x}"

    for group in (avoided, avoided[-1:]):
        for _attempt in range(400):
            seed = draw()
            if not _repeats(generate_style(seed), group):
                return seed
    return draw()


def generate_style(seed: str | int | None) -> CaptionStyle:
    """Same seed -> same style. ``None`` or ``"classic"`` -> the original look."""
    if seed is None or str(seed) == CLASSIC_SEED:
        return classic_style()
    seed = str(seed)
    rng = random.Random(f"mwn-caption-style|{seed}")
    if seed.startswith(PRO2_SEED_PREFIX):
        return _generate_pro2(seed, rng)
    if seed.startswith(PRO_SEED_PREFIX):
        return _generate_pro(seed, rng)
    cfg = CONFIG
    chance = cfg["chance"]

    if seed.startswith(PALETTE_SEED_PREFIX):
        # Every palette equally often, so colors vary as much as possible.
        weights = {name: 1 for name in cfg["palettes"]}
    else:
        # A seed saved before 2.9.8 keeps exactly the palette it had.
        weights = {name: cfg["palettes"][name]["weight"] for name in ORIGINAL_PALETTES}
    preset_name = _weighted(rng, weights)
    preset = cfg["palettes"][preset_name]
    look = _weighted(rng, preset["looks"])
    font = rng.choice(cfg["look_fonts"][look])
    _w, (size_low, size_high), heavy_font = cfg["fonts"][font]
    # The size range is still drawn from, so a saved seed gives the same
    # colors and extras as before, but the size is fixed by letter height.
    rng.randint(size_low, size_high)
    fontsize = CAPTION_FONT_SIZE  # one size on every render (2.9.27)
    accents = list(preset["accents"])
    accent_color = rng.choice(accents) if accents else ""
    # Drawn in its old place and discarded, so a saved seed keeps the same
    # colors and extras; every caption now ends at CAPTION_BOTTOM_Y (2.8.19).
    rng.randint(*cfg["bottom_y"])
    style = CaptionStyle(
        seed=seed,
        preset=preset_name,
        look=look,
        fontname=font,
        fontsize=fontsize,
        text_color=preset["text"],
        accent_color=accent_color,
        bottom_y=CAPTION_BOTTOM_Y,
        uppercase=heavy_font and rng.random() < chance["uppercase"],
    )

    if preset["kind"] == "box":
        style.box_color = preset["behind"]
        style.box_alpha = preset.get("box_alpha", 0)
        style.outline = rng.choice([10, 14, 18])  # box padding in BorderStyle 3
        style.shadow = 0
    else:
        style.outline_color = preset["behind"]
        low, high = cfg["outline_ratio"]
        style.outline = round(fontsize * rng.uniform(low, high), 1)
        if look == "outline":
            style.shadow = rng.choice([0, 2, 3])
            style.edge_blur = rng.choice([0.0, 0.6])
        elif look == "glow":
            # Glow in the accent when it is cyan/pink, otherwise white.
            accent_hue = to_hsl(style.accent_color)[0] if style.accent_color else None
            cool_or_pink = accent_hue is not None and (
                180 <= accent_hue <= 210 or accent_hue >= 320
            )
            style.glow_color = style.accent_color if cool_or_pink else "#FFFFFF"
            style.shadow = 0
        else:  # heavy_shadow
            style.shadow = rng.choice([5, 6, 7, 8])
            style.shadow_alpha = rng.choice([0x20, 0x40, 0x60])

    _jitter_colors(style, rng)

    # Extras: decide each, then keep at most ``max_extras`` so it never looks busy.
    extras = []
    if style.accent_color:
        if rng.random() < chance["word_highlight"]:
            extras.append("word_highlight")
        elif rng.random() < chance["keyword_color"]:
            extras.append("keyword_color")
    rng.shuffle(extras)
    for extra in extras[: cfg["max_extras"]]:
        if extra == "word_highlight":
            style.word_highlight = True
            # Box captions keep the spoken word at its size so it stays inside
            # the measured rectangle.
            style.highlight_scale = 100 if look == "box" else rng.choice([100, 108, 115])
        elif extra == "keyword_color":
            style.keyword_color = True
    return style


def _pro2_preset(name: str) -> dict[str, Any]:
    kind, text, behind, box_alpha, weight = CONFIG["pro2"]["bases"][name]
    looks = {"box": 1} if kind == "box" else {"outline": 3, "soft_shadow": 2}
    return {"kind": kind, "text": text, "behind": behind, "box_alpha": box_alpha,
            "weight": weight, "looks": looks}


@lru_cache(maxsize=None)
def pro2_accents(base: str) -> tuple[str, ...]:
    """The accent colours that pass every visibility rule on ``base``, for
    every look and font it can use."""
    preset = _pro2_preset(base)
    good = []
    for accent in CONFIG["pro2"]["accents"].values():
        ok = True
        for look in preset["looks"]:
            for font in CONFIG["pro_look_fonts"][look]:
                box = look == "box"
                style = CaptionStyle(
                    seed="check", preset=base, look=look, fontname=font, fontsize=100,
                    text_color=preset["text"], accent_color=accent,
                    outline_color="#0A0C12" if box else preset["behind"],
                    outline=16 if box else CONFIG["pro_outline_ratio"][look][0] * 100,
                    box_color=preset["behind"] if box else "",
                    box_alpha=preset["box_alpha"],
                )
                ok = ok and not style_problems(style)
        if ok:
            good.append(accent)
    return tuple(good)


def _generate_pro2(seed: str, rng: random.Random) -> CaptionStyle:
    """Wider professional palette: a base (text colour or box), then one
    accent from those proven visible on it."""
    bases = CONFIG["pro2"]["bases"]
    name = _weighted(rng, {base: spec[4] for base, spec in bases.items()})
    accents = list(pro2_accents(name))
    if rng.random() < CONFIG["pro2"]["no_accent_chance"]:
        accents = []
    return _generate_pro(seed, rng, name, {**_pro2_preset(name), "accents": accents})


def _generate_pro(
    seed: str,
    rng: random.Random,
    preset_name: str | None = None,
    preset: dict[str, Any] | None = None,
) -> CaptionStyle:
    """A professional style: one of the curated palettes, exact colours (no
    jitter), a clean font, thin outline or soft shadow, calm emphasis."""
    cfg = CONFIG
    if preset_name is None or preset is None:
        palettes = cfg["pro_palettes"]
        preset_name = _weighted(rng, {name: p["weight"] for name, p in palettes.items()})
        preset = palettes[preset_name]
    look = _weighted(rng, preset["looks"])
    font = rng.choice(cfg["pro_look_fonts"][look])
    heavy_font = cfg["fonts"][font][2]
    uppercase = heavy_font and rng.random() < cfg["pro_chance"]["uppercase"]
    if preset_name in cfg["pro2"]["bases"]:
        # ALL CAPS at the same size reads larger; new clips keep one look.
        uppercase = False
    fontsize = CAPTION_FONT_SIZE
    accents = list(preset["accents"])
    style = CaptionStyle(
        seed=seed,
        preset=preset_name,
        look=look,
        fontname=font,
        fontsize=fontsize,
        text_color=preset["text"],
        accent_color=rng.choice(accents) if accents else "",
        uppercase=uppercase,
    )
    if look == "box":
        style.box_color = preset["behind"]
        style.box_alpha = preset.get("box_alpha", 0)
        style.outline = rng.choice([14, 18])  # box padding
        style.shadow = 0
    else:
        style.outline_color = preset["behind"]
        low, high = cfg["pro_outline_ratio"][look]
        style.outline = round(fontsize * rng.uniform(low, high), 1)
        if look == "outline":
            # Thin outline with a faint shadow underneath.
            style.shadow, style.shadow_alpha, style.edge_blur = 2, 0x60, 0.6
        else:  # soft_shadow: barely-there outline, soft blurred drop shadow
            style.shadow, style.shadow_alpha, style.edge_blur = 4, 0x50, 1.2
    if style.accent_color:
        # One kind of emphasis: the spoken word in the accent (no size
        # change), or a single key word per caption.
        if rng.random() < cfg["pro_chance"]["word_highlight"]:
            style.word_highlight = True
        else:
            style.keyword_color = True
            style.max_keywords = 1
    return style


def _jitter_colors(style: CaptionStyle, rng: random.Random) -> None:
    """Nudge text/accent hue and lightness by up to ``jitter``; keep it only if
    every rule still passes. Pure white/near-black stay exact."""
    amount = CONFIG["jitter"]
    for attribute in ("text_color", "accent_color"):
        original = getattr(style, attribute)
        if not original:
            continue
        h, s, light = to_hsl(original)
        if s < 0.05:
            continue
        nudged = from_hsl(
            h + rng.uniform(-amount, amount) * 360,
            s,
            max(0.0, min(1.0, light + rng.uniform(-amount, amount))),
        )
        setattr(style, attribute, nudged)
        if style_problems(style):
            setattr(style, attribute, original)


def style_problems(style: CaptionStyle) -> list[str]:
    """Every readability/taste rule this style breaks (empty list = good)."""
    cfg = CONFIG
    problems = []
    text, accent = style.text_color, style.accent_color
    behind = backdrop_color(style)
    box = style.look == "box"

    if contrast_ratio(text, behind) < cfg["min_contrast"]:
        problems.append("text contrast below 4.5:1")
    if text.upper() in cfg["banned_text_colors"]:
        problems.append("banned text color")
    if _is_muddy(text) and not _is_neutral_dark(text):
        problems.append("muddy text color")
    h, s, light = to_hsl(text)
    if not box:
        if light < 0.55:
            problems.append("dark text without a box")
        if s > 0.95 and text.upper() != "#FFFFFF":
            problems.append("oversaturated text")
        if not _is_neutral_dark(style.outline_color):
            problems.append("outline is not a neutral dark color")
    elif text.upper() not in ("#FFFFFF", "#111111", "#000000"):
        problems.append("box text must be white or black")

    if accent:
        if contrast_ratio(accent, behind) < cfg["min_contrast"]:
            problems.append("accent contrast below 4.5:1")
        if delta_e_2000(text, accent) < cfg["min_delta_e"]:
            problems.append("accent too similar to text")
        for kind in _CVD_MATRICES:
            seen = delta_e_2000(simulate_colorblind(text, kind), simulate_colorblind(accent, kind))
            if seen < cfg["min_delta_e_colorblind"]:
                problems.append(f"accent indistinct with {kind}")
        if _is_muddy(accent) and not _is_neutral_dark(accent):
            problems.append("muddy accent color")
        pair = (text, accent)
        if any(_is_red(a) and _is_green(b) for a, b in (pair, pair[::-1])):
            problems.append("red + green")
        if _vibrates(text, accent):
            problems.append("vibrating complementary pair")
    if box:
        colors = [text, accent] if accent else [text]
        if any(_is_red(c) and _is_green(style.box_color) for c in colors) or any(
            _is_green(c) and _is_red(style.box_color) for c in colors
        ):
            problems.append("red + green")
        if any(_vibrates(c, style.box_color) for c in colors):
            problems.append("vibrating complementary pair")

    if style.look == "glow" and not (
        text.upper() == "#FFFFFF" or 180 <= h <= 210 or h >= 320 and s > 0.3
    ):
        problems.append("glow needs white, cyan or pink text")
    if style.look == "heavy_shadow" and style.outline_color.upper() not in ("#000000",):
        problems.append("heavy shadow needs a black outline")
    pro = is_pro(style)
    look_fonts = cfg["pro_look_fonts"] if pro else cfg["look_fonts"]
    if style.fontname not in look_fonts.get(style.look, ()):
        problems.append("font does not match look")
    if style.uppercase and not cfg["fonts"][style.fontname][2]:
        problems.append("ALL CAPS on a non-heavy font")
    if pro:
        if text.upper() not in PRO_TEXT_COLORS:
            problems.append("professional text colour not in the curated set")
        if box and text.upper() != "#111111" and text.upper() != "#FFFFFF":
            problems.append("box text must be white or black")
        if style.word_highlight and style.highlight_scale != 100:
            problems.append("professional highlight must not change size")
        if style.keyword_color and style.max_keywords != 1:
            problems.append("professional keyword colour must mark one word")
        if style.word_highlight and style.keyword_color:
            problems.append("professional styles use one kind of emphasis")
    if not box and pro:
        low, high = cfg["pro_outline_ratio"][style.look]
        if not low * style.fontsize - 0.06 <= style.outline <= high * style.fontsize + 0.06:
            problems.append("outline outside the professional range")
    elif not box:
        low, high = cfg["outline_ratio"]
        if not low * style.fontsize - 0.06 <= style.outline <= high * style.fontsize + 0.06:
            problems.append("outline not 6-9% of font size")
    extras = [style.word_highlight, style.keyword_color]
    if sum(extras) > cfg["max_extras"]:
        problems.append("too many effects")
    return problems


def backdrop_color(style: CaptionStyle) -> str:
    """The color directly behind the letters (used by tests and the contrast rule)."""
    if style.look == "box":
        return _effective_box(style.box_color, style.box_alpha)
    return style.outline_color


# ---------------------------------------------------------------------------
# ASS output
# ---------------------------------------------------------------------------
# Arabic letters and vowel marks, without one-character signs such as \ufdfa.
ARABIC_WORD_RE = re.compile(r"[\u0620-\u065f\u066e-\u06d3\u0750-\u077f\u08a0-\u08ff]")

ARABIC_MARK_RE = re.compile(r"[\u064b-\u065f\u0670]")
RIGHT_TO_LEFT = "\u200f"  # invisible; punctuation next to it reads right to left


def has_arabic(text: str) -> bool:
    return bool(ARABIC_RE.search(text))


def _word_spans(words: list[str], start_ms: int, end_ms: int) -> list[tuple[int, int]]:
    """Estimate each word's time by its length (cues carry no word timings)."""
    weights = [max(1, len(word)) + 1 for word in words]
    total = sum(weights)
    spans, cursor = [], float(start_ms)
    for weight in weights:
        length = (end_ms - start_ms) * weight / total
        spans.append((round(cursor), round(cursor + length)))
        cursor += length
    spans[-1] = (spans[-1][0], end_ms)
    return spans


def caption_font(style: CaptionStyle, text: str) -> str:
    """The font a caption is drawn in: Arabic words always get the Arabic font."""
    if ARABIC_WORD_RE.search(text):
        return CONFIG["arabic_font"]
    return CONFIG["sign_font"] if has_arabic(text) else style.fontname


def _line_gap(text: str, fontsize: int) -> int:
    """Extra space between lines with vowel marks, which reach above and below
    the letters: without it a kasra touches the shadda of the line under it."""
    return round(fontsize * 0.2) if ARABIC_MARK_RE.search(text) else 0


def _arabic_lines(words: list[str], breaks: set[int], fontsize: int) -> str:
    """The caption's text with punctuation on the correct side of Arabic lines."""
    starts = [0, *sorted(breaks), len(words)]
    lines = []
    for first, last in zip(starts, starts[1:]):
        line = " ".join(words[first:last])
        only_arabic = ARABIC_WORD_RE.search(line) and not re.search(r"[A-Za-z\u00c0-\u024f]", line)
        if only_arabic and not (ARABIC_WORD_RE.match(line[0]) and ARABIC_WORD_RE.match(line[-1])):
            line = RIGHT_TO_LEFT + line + RIGHT_TO_LEFT
        lines.append(line)
    gap = _line_gap(" ".join(words), fontsize)
    # An empty line is half as high as its font size.
    return (f"\\N{{\\fs{2 * gap}}}\\N{{\\fs{fontsize}}}" if gap else "\\N").join(lines)


def _text_fontsize(style: CaptionStyle, arabic: bool) -> int:
    """Arabic lines use the fixed caption size, whatever the style's own size is."""
    return arabic_fontsize() if arabic else style.fontsize


def _base_tags(style: CaptionStyle, text: str) -> str:
    """Static placement/look tags. No animation: captions appear and disappear
    instantly; only the spoken-word highlight changes during a cue."""
    # Bottom-centre anchor: extra lines push the caption up, never into Reel UI.
    tags = [f"\\an2\\pos(540,{style.bottom_y})"]
    arabic, fontname = has_arabic(text), caption_font(style, text)
    if fontname != style.fontname:
        tags.append(f"\\fn{fontname}")
    if arabic and not style.bold:
        tags.append("\\b1")
    if arabic and _text_fontsize(style, arabic) != style.fontsize:
        tags.append(f"\\fs{_text_fontsize(style, arabic)}")
    if style.edge_blur:
        tags.append(f"\\blur{style.edge_blur:g}")
    return "".join(tags)


# ---------------------------------------------------------------------------
# Box captions: one clean rectangle behind the text
# ---------------------------------------------------------------------------
# libass's own "opaque box" (BorderStyle 3) boxes every glyph separately, so
# letters of different heights (and Arabic vowel marks) give a ragged outline.
# Box captions are instead drawn as a vector rectangle on a layer under the
# text, sized from the text measured with the same Windows font files.
FONT_FILES = {
    "Segoe UI": "segoeuib.ttf",  # bold, as rendered
    "Arial": "arialbd.ttf",
    "Segoe UI Black": "seguibl.ttf",
    "Arial Black": "ariblk.ttf",
    "Impact": "impact.ttf",
    "Bahnschrift": "bahnschrift.ttf",
    "Trebuchet MS": "trebucbd.ttf",
}
CAPTION_AREA_WIDTH = 1080 - 2 * 164  # the ASS style's side margins
BOX_RADIUS = 10
WIDTH_SLACK = 1.06  # libass synthetic bold/shaping can be a little wider


# Every caption shows lowercase letters this tall (x-height, in pixels on the
# 1080x1920 video), whatever its font. Until 2.8.14 each style drew a size from
# its font's range, and fonts differ in letter height at the same size, so the
# x-height ranged from 21 px (Arial Black at 58) to 47 px (Impact at 88).
# 40 px: on the narrowest common phone (360 CSS px wide, 3 video px per CSS px)
# that is the x-height of about 27 px text, above WCAG's 24 px "large text"
# (18 pt), so it stays readable for older viewers once posted.
CAPTION_X_HEIGHT = 40
# 2.9.27 (user decision): every caption is drawn at this one ASS font size on
# the 1080x1920 video, in every font, style, case and language, on every
# render. The letter-height sizing above made Segoe UI 107 (too big on a
# phone). 72 is the app's original size and inside the 55-75 range caption
# guides give for 1080x1920; Segoe UI Bold then has 27 px lowercase letters,
# about 18 CSS px text on a 360 px-wide phone.
CAPTION_FONT_SIZE = 72
# ALL CAPS captions show capitals only, so they are sized by capital height
# instead: 56 px, the capitals of mixed-case Segoe UI captions. Sized by
# x-height, Impact capitals were only 49 px and looked smaller (rendered check).
CAPTION_CAP_HEIGHT = 56
# Used if a font file cannot be read: Segoe UI Bold's measured ratios.
_FALLBACK_RATIOS = {"x": 0.38, "H": 0.53}


@lru_cache(maxsize=32)
def readable_fontsize(fontname: str, uppercase: bool = False) -> int:
    """ASS font size giving ``fontname`` 40 px lowercase letters (56 px capitals if ALL CAPS)."""
    letter = "H" if uppercase else "x"
    try:
        _left, top, _right, bottom = _measuring_font(fontname, 200).getbbox(letter)
        ratio = (bottom - top) / 200
    except Exception:
        ratio = 0.0
    if ratio <= 0.1:
        ratio = _FALLBACK_RATIOS[letter]
    return round((CAPTION_CAP_HEIGHT if uppercase else CAPTION_X_HEIGHT) / ratio)


def arabic_fontsize() -> int:
    """Arabic lines use the same fixed caption size (2.9.27)."""
    return CAPTION_FONT_SIZE


@lru_cache(maxsize=32)
def _measuring_font(fontname: str, fontsize: int):
    from PIL import ImageFont

    fonts = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts"
    path = fonts / FONT_FILES.get(fontname, "segoeuib.ttf")
    if not path.exists():
        path = fonts / "segoeuib.ttf"
    probe = ImageFont.truetype(str(path), 200)
    ascent, descent = probe.getmetrics()
    # libass scales a font so that ascent + descent equals the ASS Fontsize.
    return ImageFont.truetype(str(path), max(1, round(200 * fontsize / (ascent + descent))))


def text_width(text: str, fontname: str, fontsize: int) -> float:
    """Rendered width of one line in pixels on the 1080-wide canvas."""
    measured = text
    if has_arabic(text):
        try:  # joined (presentation) forms measure like the shaped text
            import arabic_reshaper

            measured = arabic_reshaper.reshape(text)
        except Exception:
            pass
    try:
        return _measuring_font(fontname, fontsize).getlength(measured) * WIDTH_SLACK
    except Exception:
        return len(text) * fontsize * 0.6  # rough fallback if a font can't load


def wrap_words(words: list[str], fontname: str, fontsize: int, max_width: float) -> list[list[str]]:
    """Wrap by measured width into as few lines as fit, then balance them.

    Greedy wrapping finds the line count; the words are then split into that
    many lines with the widest line as narrow as possible, so a caption reads
    "and take this / side and throw" rather than leaving one word alone.
    """
    from itertools import combinations

    greedy: list[list[str]] = []
    for word in words:
        if greedy and text_width(" ".join([*greedy[-1], word]), fontname, fontsize) <= max_width:
            greedy[-1].append(word)
        else:
            greedy.append([word])
    count = len(greedy)
    if count < 2 or len(words) > 14:
        return greedy
    best, best_width = (
        greedy,
        max(text_width(" ".join(line), fontname, fontsize) for line in greedy),
    )
    for cuts in combinations(range(1, len(words)), count - 1):
        bounds = (0, *cuts, len(words))
        lines = [words[a:b] for a, b in zip(bounds, bounds[1:])]
        widest = max(text_width(" ".join(line), fontname, fontsize) for line in lines)
        if widest <= max_width and widest < best_width - 0.5:
            best, best_width = lines, widest
    return best


# Dots at the end of a caption: full stop, ellipsis ("..." or "…"), Arabic
# full stop. A closing quote or bracket after them stays ("…me.”" -> "…me”").
_END_DOTS = re.compile(r"[.…۔]+(?=[\"”’'»)\]]*\s*$)")


def without_end_dots(text: str) -> str:
    """Caption text as burned into the clip: no dots at its end (2.8.21).

    "So he walked out." -> "So he walked out"; "and then..." -> "and then".
    Question and exclamation marks, commas and dots inside the text stay.
    A caption that is only dots becomes empty and is not shown.
    """
    return _END_DOTS.sub("", str(text).rstrip()).rstrip()


# Space kept between the bottom of the speaker's face (chin) and the top of a
# caption, so the mouth is never covered (user requirement, 2026-11-25).
FACE_CLEARANCE_PX = 24

# Most lines any caption may take, whatever the room above it (user decision,
# 2026-12-01: five-line ALL CAPS captions rose far up the frame). A longer cue
# is shown as two or more shorter captions over the same time.
MAX_CAPTION_LINES = 2


def _block_padding(style: CaptionStyle, arabic: bool) -> int:
    """Height a caption block adds beyond its lines: outline or box padding, vowel marks."""
    fontsize = _text_fontsize(style, arabic)
    pad = max(8, int(style.outline * 0.6) + 4) if style.look == "box" else int(style.outline)
    return 2 * pad + (round(fontsize * 0.15) if arabic else 0)


def _wrap_width(style: CaptionStyle) -> float:
    """Line width captions are wrapped to: the caption area, less box padding,
    less room for the highlighted word drawn larger (``highlight_scale``), so
    the line breaks fit every highlight step."""
    pad_x = max(12, int(style.outline) + 8) if style.look == "box" else 0
    width = CAPTION_AREA_WIDTH - 2 * pad_x
    if style.word_highlight and style.highlight_scale > 100:
        width *= 100 / style.highlight_scale
    return width


def caption_lines(style: CaptionStyle, words: list[str], arabic: bool) -> list[list[str]]:
    """The caption's lines, decided once per cue and burned in with fixed breaks.

    ``words`` are as displayed (already upper-cased for ALL CAPS styles).
    Until 2.9.3 only box captions had fixed breaks; other looks let libass
    wrap each word-highlight event on its own, and the larger highlighted
    word moved the breaks mid-sentence.
    """
    fontname = caption_font(style, " ".join(words))
    return wrap_words(words, fontname, _text_fontsize(style, arabic), _wrap_width(style))


def _breaks(lines: list[list[str]]) -> set[int]:
    """Indices of the words that start a new line."""
    breaks, index = set(), 0
    for line in lines[:-1]:
        index += len(line)
        breaks.add(index)
    return breaks


def caption_line_count(style: CaptionStyle, words: list[str]) -> int:
    """Lines a caption with these words takes in this style (measured text widths)."""
    if not words:
        return 0
    arabic = has_arabic(" ".join(words))
    if style.uppercase and not arabic:
        words = [word.upper() for word in words]
    return len(caption_lines(style, words, arabic))


def caption_block_height(style: CaptionStyle, lines: int, arabic: bool = False) -> int:
    fontsize = _text_fontsize(style, arabic)
    # Counted for every Arabic caption, with or without vowel marks.
    gaps = (lines - 1) * round(fontsize * 0.2) if arabic else 0
    return lines * fontsize + gaps + _block_padding(style, arabic)


def max_caption_lines(style: CaptionStyle, face_bottom_px: float | None) -> int:
    """Most caption lines that stay below the speaker's face, never above ``MAX_CAPTION_LINES``.

    Captions end at ``style.bottom_y`` and grow upward, so the room is the
    space between the chin (plus ``FACE_CLEARANCE_PX``) and that line.
    Arabic lines are measured at their own (Arabic font) size. At least one
    line is always allowed; ``caption_covers_face`` tells when even one
    line does not fit. Without a detected face the cap alone applies.
    """
    if face_bottom_px is None:
        return MAX_CAPTION_LINES
    room = style.bottom_y - float(face_bottom_px) - FACE_CLEARANCE_PX
    lines = 1
    while lines < MAX_CAPTION_LINES and all(
        caption_block_height(style, lines + 1, arabic) <= room for arabic in (False, True)
    ):
        lines += 1
    return lines


def caption_covers_face(style: CaptionStyle, face_bottom_px: float | None) -> bool:
    """True when even a one-line caption would reach the speaker's face."""
    if face_bottom_px is None:
        return False
    room = style.bottom_y - float(face_bottom_px) - FACE_CLEARANCE_PX
    return caption_block_height(style, 1, arabic=True) > room


def _balanced_chunks(words: list[str], style: CaptionStyle, max_lines: int) -> list[list[str]]:
    """Fewest captions that each fit in ``max_lines``, split as evenly as possible.

    Filling each caption greedily left a lone last word ("Why are you not in
    your" / "home?"); instead every way to cut the words into that many parts
    is tried and the one whose longest part is shortest (in characters) wins.
    """
    from itertools import combinations

    def fits(chunk: list[str]) -> bool:
        return caption_line_count(style, chunk) <= max_lines

    for count in range(2, len(words) + 1):
        best, best_longest = None, None
        if len(words) <= 16:
            for cuts in combinations(range(1, len(words)), count - 1):
                bounds = (0, *cuts, len(words))
                chunks = [words[a:b] for a, b in zip(bounds, bounds[1:])]
                longest = max(len(" ".join(chunk)) for chunk in chunks)
                if (best_longest is None or longest < best_longest) and all(map(fits, chunks)):
                    best, best_longest = chunks, longest
        if best:
            return best
        if len(words) > 16:
            break
    # Very long cues: fill greedily.
    chunks: list[list[str]] = []
    current: list[str] = []
    for word in words:
        if current and not fits([*current, word]):
            chunks.append(current)
            current = [word]
        else:
            current.append(word)
    if current:
        chunks.append(current)
    return chunks


def split_cues_to_fit(
    cues: list[dict[str, Any]], style: CaptionStyle, max_lines: int | None
) -> list[dict[str, Any]]:
    """Split captions that would need more than ``max_lines`` lines.

    The text size and the bottom line stay fixed, so a caption that would
    rise over the speaker's face is shown as two (or more) shorter captions
    in a row instead. Each part keeps its words in order and gets a share of
    the cue's time by its length in characters.
    """
    if not max_lines:
        return cues
    result: list[dict[str, Any]] = []
    for cue in cues:
        words = str(cue["text"]).split()
        if caption_line_count(style, words) <= max_lines:
            result.append(cue)
            continue
        chunks = _balanced_chunks(words, style, max_lines)
        start, end = float(cue["start"]), float(cue["end"])
        total = sum(len(" ".join(chunk)) for chunk in chunks) or 1
        cursor = start
        for index, chunk in enumerate(chunks):
            share = (end - start) * len(" ".join(chunk)) / total
            part_end = end if index == len(chunks) - 1 else cursor + share
            result.append({**cue, "start": cursor, "end": part_end, "text": " ".join(chunk)})
            cursor = part_end
    return result


def _box_layout(style: CaptionStyle, words: list[str], arabic: bool):
    """Line breaks (indices of words starting a line) and the box drawing event text."""
    fontname = caption_font(style, " ".join(words))
    fontsize = _text_fontsize(style, arabic)
    pad_x = max(12, int(style.outline) + 8)
    pad_y = max(8, int(style.outline * 0.6) + 4)
    lines = caption_lines(style, words, arabic)
    breaks = _breaks(lines)
    text_w = max(text_width(" ".join(line), fontname, fontsize) for line in lines)
    width = round(text_w + 2 * pad_x)
    # Arabic vowel marks (tashkeel) sit above the normal letter height; give
    # them extra room at the top so they never touch the edge.
    extra_top = round(fontsize * 0.15) if arabic else 0
    gaps = (len(lines) - 1) * _line_gap(" ".join(words), fontsize)
    height = round(len(lines) * fontsize + gaps + 2 * pad_y + extra_top)
    left = round(540 - width / 2)
    top = round(style.bottom_y + pad_y - height)
    r = min(BOX_RADIUS, height // 2, width // 2)
    w, h = width, height
    path = (
        f"m {r} 0 l {w - r} 0 b {w} 0 {w} 0 {w} {r} l {w} {h - r} b {w} {h} {w} {h} {w - r} {h} "
        f"l {r} {h} b 0 {h} 0 {h} 0 {h - r} l 0 {r} b 0 0 0 0 {r} 0"
    )
    drawing = (
        f"{{\\an7\\pos({left},{top})\\p1\\bord0\\shad0\\blur0"
        f"\\1c{ass_color(style.box_color)}\\1a{ass_alpha(style.box_alpha)}}}{path}{{\\p0}}"
    )
    return breaks, drawing


def _join(pieces: list[str], breaks: set[int]) -> str:
    out = []
    for index, piece in enumerate(pieces):
        if index:
            out.append("\\N" if index in breaks else " ")
        out.append(piece)
    return "".join(out)


# Long words that carry no meaning of their own: never coloured (2.15.0).
_PLAIN_WORDS = frozenset(
    """about above across actually after again against almost already although always among another
    anybody anymore anyone anything anyway anyways anywhere around available basically because before
    behind being believe between beyond certain certainly clearly comfortable coming completely
    considered couldn currently definitely depending described despite different difference directly
    discuss discussed discussing doesn doing during either else especially essentially eventually
    everybody everyone everything everywhere exactly example examples except explain explained
    explaining finally following forward further general generally getting going gonna happen
    happened happening happens having however including inside instead involved itself literally
    looking making maybe mention mentioned mentioning moving myself normally nothing obviously
    ourselves outside particular particularly perhaps personally possible possibly pretty previous
    previously probably putting rather really recently regarding regardless saying section several
    should shouldn similar simply somebody someone something sometimes somewhere specific
    specifically started starting suddenly supposed taking talked talking telling thankfully
    themselves therefore these things thinking those though through throughout together towards
    trying typically understand understood unfortunately usually various wanted wanting whatever
    whenever where wherever whether which whichever whoever within without wondering working
    wouldn right allowed amongst building carried concerning continue figured missing
    willing subhanahu sayyidina sayyidna wasalam wassalam wasallam salallahu sallallahu alayhi
    radiallahu yourself yourselves herself himself seriously honestly absolutely definitively"""
    .split()
)


def _key_word_strengths(words: list[str]) -> dict[int, float]:
    """The words of a caption worth a colour and how strong each is (2.15.0).

    Numbers, then words that name something to feel or to picture ("rights",
    "parents"), then other long words. A caption may have none.
    """
    from .effects import word_strength

    found = {}
    for index, word in enumerate(words):
        core = re.sub(r"^\W+|\W+$", "", word)
        plain = re.split(r"['’]", core.lower())[0]
        if plain in _PLAIN_WORDS:
            continue
        if re.fullmatch(r"\d[\d,.:%]*", core):
            found[index] = 5.0
        elif strength := word_strength(plain):
            found[index] = 2.0 + strength
        elif len(plain) >= 7 and plain.isalpha():
            found[index] = 1.0 + min(len(plain), 12) / 100
    return found


def _colored_words(
    words: list[str], style: CaptionStyle, active: int | None, breaks: set[int] | None = None
) -> str:
    """Words joined by spaces with inline color/scale tags on emphasised ones."""
    base = ass_color(style.text_color)
    accent = ass_color(style.accent_color)
    keywords = set()
    if active is None and style.keyword_color:
        chosen = _key_word_strengths(words)
        if style.key_words < 2:
            keywords = {i for i, word in enumerate(words) if KEYWORD_RE.match(word)}
        elif style.max_keywords:
            keywords = set(sorted(chosen, key=lambda i: (-chosen[i], i))[: style.max_keywords])
        else:
            keywords = set(chosen)
        if style.max_keywords and len(keywords) > style.max_keywords:
            # Keep the strongest: numbers first, then the longest words.
            def strength(i: int) -> tuple[bool, int]:
                core = re.sub(r"\W", "", words[i])
                return (core[:1].isdigit(), len(core))

            keywords = set(sorted(keywords, key=strength, reverse=True)[: style.max_keywords])
    pieces = []
    for index, word in enumerate(words):
        emphasise = index == active or index in keywords
        if emphasise:
            scale = (
                f"\\fscx{style.highlight_scale}\\fscy{style.highlight_scale}"
                if index == active and style.highlight_scale != 100
                else ""
            )
            reset = "\\fscx100\\fscy100" if scale else ""
            pieces.append(f"{{\\c{accent}{scale}}}{word}{{\\c{base}{reset}}}")
        else:
            pieces.append(word)
    return _join(pieces, breaks or set())


def cue_events(
    style: CaptionStyle, text: str, start_ms: int, end_ms: int
) -> list[tuple[int, int, int, str]]:
    """``(layer, start_ms, end_ms, ass_text)`` events for one caption cue.

    ``text`` must already be escaped for ASS (no braces/backslashes).
    """
    arabic = has_arabic(text)
    if style.uppercase and not arabic:
        text = text.upper()
    words = text.split()
    per_word = bool(words) and not arabic and style.seed != CLASSIC_SEED

    # Every caption is wrapped here once (\q2 = no automatic wrapping), so the
    # lines stay the same while the highlight moves word to word, and a box's
    # drawn rectangle matches the text exactly.
    breaks: set[int] = set()
    box_drawing = ""
    tags = _base_tags(style, text)
    if words:
        if style.look == "box":
            breaks, box_drawing = _box_layout(style, words, arabic)
        else:
            breaks = _breaks(caption_lines(style, words, arabic))
        tags += "\\q2"
    if arabic and words:
        plain = _arabic_lines(words, breaks, _text_fontsize(style, arabic))
    else:
        plain = _join(words, breaks) if words else text

    if per_word and style.word_highlight and style.accent_color:
        segments = [
            (span_start, span_end, _colored_words(words, style, index, breaks))
            for index, (span_start, span_end) in enumerate(_word_spans(words, start_ms, end_ms))
        ]
    elif per_word and style.keyword_color and style.accent_color:
        segments = [(start_ms, end_ms, _colored_words(words, style, None, breaks))]
    else:
        segments = [(start_ms, end_ms, plain)]

    events = []
    if box_drawing:
        events.append((0, start_ms, end_ms, box_drawing))
    for seg_start, seg_end, body in segments:
        if style.look == "glow":
            glow = (
                f"{{{tags}\\1a&HFF&\\3c{ass_color(style.glow_color)}\\3a&H50&"
                f"\\bord{style.outline + 12:g}\\blur14\\shad0}}"
            )
            # Plain text on the glow layer: per-word color tags would reset \1a.
            events.append((0, seg_start, seg_end, glow + plain))
        events.append((1, seg_start, seg_end, f"{{{tags}}}{body}"))
    return events
