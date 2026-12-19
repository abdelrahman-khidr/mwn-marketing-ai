"""Styles for the 10 Takeaways slides: the app designs them and draws them.

The layout never changes: the logo and wordmark at the top, one card in the
middle holding the text, a slide number on point slides and a swipe cue. Within
that, ``shuffle_style`` picks every visual choice from the menus below
(background, pattern, card shape and colour, fonts, number style…) under a few
design rules, with no ChatGPT request (ChatGPT chose them in 2.9.21-2.9.22).
Every colour is one of the masjid logo's two colours, white, or a tint or shade
of them, and text colours are always chosen for contrast with what is behind
them.
"""

from __future__ import annotations

import functools
import math
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont

from .config import PROJECT_DIR

SIZE = 1080

# Sampled from logo.png: navy #1A5C7A and teal #52A7B2, on white.
PALETTE = {
    "navy": (26, 92, 122),
    "deep_navy": (14, 58, 80),
    "teal": (82, 167, 178),
    "light_teal": (168, 211, 217),
    "mist": (226, 240, 242),
    "white": (255, 255, 255),
}
GRADIENTS = {
    "navy_to_teal": ("navy", "teal"),
    "deep_navy_to_navy": ("deep_navy", "navy"),
    "teal_to_mist": ("teal", "mist"),
    "mist_to_white": ("mist", "white"),
    "light_teal_to_white": ("light_teal", "white"),
}

HEADING_FONTS = {
    "segoe_bold": "segoeuib.ttf",
    "segoe_black": "seguibl.ttf",
    "bahnschrift": "bahnschrift.ttf",
    "georgia": "georgiab.ttf",
    "trebuchet": "trebucbd.ttf",
    "candara": "Candarab.ttf",
    "corbel": "corbelb.ttf",
}
BODY_FONTS = {
    "segoe": "segoeui.ttf",
    "segoe_light": "segoeuil.ttf",
    "georgia": "georgia.ttf",
    "candara": "Candara.ttf",
    "corbel": "corbel.ttf",
}

# Every style choice, with its allowed values.
OPTIONS = {
    "background": list(PALETTE) + list(GRADIENTS),
    "pattern": ["none", "arches", "stars", "dots", "waves", "diagonal_lines", "corner_arcs"],
    "card": ["white", "mist", "light_teal", "navy", "deep_navy", "none"],
    "card_shape": ["rounded", "arch", "pill", "square", "ticket"],
    "card_effect": ["offset_shadow", "soft_shadow", "outline", "none"],
    "accent": ["teal", "navy", "light_teal", "white"],
    "heading_font": list(HEADING_FONTS),
    "body_font": list(BODY_FONTS),
    "title_case": ["upper", "title"],
    "number_style": [
        "circle_badge",
        "outline_number",
        "corner_tab",
        "arabic_digit_badge",
        "big_faded_number",
    ],
    "divider": ["line", "dots", "diamond", "none"],
    "swipe_cue": ["arrow_circle", "chevrons", "swipe_text"],
}

# The look of the first version (2.9.20): pale background, white card.
DEFAULT_STYLE = {
    "name": "Classic Mist",
    "background": "light_teal",
    "pattern": "none",
    "card": "white",
    "card_shape": "rounded",
    "card_effect": "offset_shadow",
    "accent": "teal",
    "heading_font": "segoe_bold",
    "body_font": "segoe",
    "title_case": "upper",
    "number_style": "circle_badge",
    "divider": "line",
    "swipe_cue": "arrow_circle",
}

# The app designs each style (2.9.23): random choices from the menus above, held
# together by the design rules below, at no cost. They replace the styles ChatGPT
# designed in 2.9.21-2.9.22. Tried on 24 samples first: pure random picks gave
# blending cards and clashing fonts in about half; with these rules all 24 were
# readable and on brand.

# Heading and body fonts that belong together.
FONT_PAIRS = [
    ("segoe_bold", "segoe"),
    ("segoe_black", "segoe_light"),
    ("bahnschrift", "segoe_light"),
    ("bahnschrift", "segoe"),
    ("georgia", "georgia"),
    ("georgia", "segoe"),
    ("trebuchet", "segoe"),
    ("candara", "candara"),
    ("corbel", "corbel"),
]
SERIF_HEADINGS = {"georgia"}

# A theme is chosen first, so background, card and accent agree.
THEMES = {
    "light": {
        "background": ["mist", "white", "light_teal", "mist_to_white", "light_teal_to_white"],
        "card": ["white", "navy", "deep_navy"],
        "accent": ["teal", "navy"],
    },
    "dark": {
        "background": ["navy", "deep_navy", "deep_navy_to_navy", "navy_to_teal"],
        "card": ["white", "mist", "navy", "none"],
        "accent": ["light_teal", "teal", "white"],
    },
    "teal": {
        "background": ["teal", "teal_to_mist", "navy_to_teal"],
        "card": ["white", "mist", "deep_navy"],
        "accent": ["navy", "teal", "light_teal"],
    },
}
# A card must stand this far apart (contrast ratio) from the background.
CARD_SEPARATION = 1.6
# A new shuffle shares at most this many choices with the previous look.
MAX_SHARED_CHOICES = 6


def shuffle_style(rng=None, previous=None) -> dict:
    """A new style designed by the app: random, within the design rules."""
    import random

    rng = rng or random.SystemRandom()
    style: dict = {}
    for _attempt in range(60):
        theme_name = rng.choice(list(THEMES))
        theme = THEMES[theme_name]
        card = rng.choice(theme["card"])
        heading, body = rng.choice(FONT_PAIRS)
        serif = heading in SERIF_HEADINGS
        style = {
            "background": rng.choice(theme["background"]),
            "card": card,
            "accent": rng.choice(theme["accent"]),
            "heading_font": heading,
            "body_font": body,
            # Serif headings read better in title case.
            "title_case": "title" if serif else rng.choice(OPTIONS["title_case"]),
            "card_shape": rng.choice(OPTIONS["card_shape"]),
            "card_effect": rng.choice(["offset_shadow", "soft_shadow", "outline"]),
            "pattern": rng.choice(OPTIONS["pattern"]),
            "number_style": rng.choice(OPTIONS["number_style"]),
            "divider": rng.choice(OPTIONS["divider"]),
            # A plain "SWIPE" label looks out of place beside a serif heading.
            "swipe_cue": rng.choice(
                ["arrow_circle", "chevrons"] if serif else OPTIONS["swipe_cue"]
            ),
        }
        if card == "none":
            # Text sits straight on the background: keep it calm.
            style["pattern"] = rng.choice(["none", "dots"])
            style["card_effect"] = "none"
            if style["number_style"] in ("big_faded_number", "outline_number", "corner_tab"):
                style["number_style"] = "circle_badge"
        else:
            behind = Scheme({**DEFAULT_STYLE, **style}).background_mid
            if contrast(PALETTE[card], behind) < CARD_SEPARATION:
                continue
        if style["number_style"] == "arabic_digit_badge" and not serif:
            # The Arabic digit suits the classical serif look.
            style["number_style"] = "circle_badge"
        if previous and sum(style[k] == previous.get(k) for k in OPTIONS) > MAX_SHARED_CHOICES:
            continue
        shape = style["card_shape"].title() if card != "none" else "Open"
        style["name"] = f"{theme_name.title()} {shape}"
        return clean_style(style)
    return clean_style(style or DEFAULT_STYLE)


def clean_style(style) -> dict:
    """A complete style: unknown or missing values fall back to the default."""
    style = style if isinstance(style, dict) else {}
    result = {"name": " ".join(str(style.get("name") or "").split())[:40] or "Custom Style"}
    for key, values in OPTIONS.items():
        value = style.get(key)
        result[key] = value if value in values else DEFAULT_STYLE[key]
    # An illustrated design (2.9.29) drawn by takeaway_designs; the choices
    # above are then only the fallback when no browser can draw it.
    from .takeaway_designs import clean_design

    design = clean_design(style.get("design"))
    if design:
        result["design"] = design
    return result


# ---------------------------------------------------------------- colours


def _luminance(rgb) -> float:
    def channel(value):
        value /= 255
        return value / 12.92 if value <= 0.03928 else ((value + 0.055) / 1.055) ** 2.4

    r, g, b = (channel(v) for v in rgb[:3])
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast(a, b) -> float:
    la, lb = sorted((_luminance(a), _luminance(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


def _mix(a, b, amount):
    return tuple(round(x + (y - x) * amount) for x, y in zip(a, b))


def is_dark(rgb) -> bool:
    return _luminance(rgb) < 0.2


class Scheme:
    """The concrete colours of one style, with readable text guaranteed."""

    def __init__(self, style: dict):
        self.style = style
        background = style["background"]
        if background in GRADIENTS:
            top, bottom = GRADIENTS[background]
            self.background_top, self.background_bottom = PALETTE[top], PALETTE[bottom]
        else:
            self.background_top = self.background_bottom = PALETTE[background]
        self.background_mid = _mix(self.background_top, self.background_bottom, 0.5)
        self.has_card = style["card"] != "none"
        if self.has_card:
            self.surface = PALETTE[style["card"]]
            # A card the same colour as the background gets an outline to show.
            if contrast(self.surface, self.background_mid) < 1.15 and style["card_effect"] in (
                "none",
                "soft_shadow",
            ):
                self.style = {**style, "card_effect": "outline"}
        else:
            self.surface = self.background_mid
        dark = is_dark(self.surface)
        self.heading = PALETTE["white"] if dark else PALETTE["navy"]
        self.body = PALETTE["mist"] if dark else PALETTE["deep_navy"]
        # Mid tones such as teal suit neither navy nor white well: take the
        # palette colour with the most contrast.
        if contrast(self.heading, self.surface) < 4.5:
            self.heading = self.body = max(
                (PALETTE["white"], PALETTE["deep_navy"]),
                key=lambda color: contrast(color, self.surface),
            )
        self.accent = self._readable(PALETTE[style["accent"]], dark)
        self.on_accent = PALETTE["deep_navy"] if not is_dark(self.accent) else PALETTE["white"]
        self.header_dark = is_dark(self.background_top)

    def _readable(self, color, dark_surface):
        if contrast(color, self.surface) >= 2.2:
            return color
        for name in (
            ("light_teal", "white", "teal") if dark_surface else ("teal", "navy", "deep_navy")
        ):
            if contrast(PALETTE[name], self.surface) >= 2.2:
                return PALETTE[name]
        return self.heading

    def pattern_color(self, base):
        # Fainter when the text sits straight on the background (no card).
        amount = 0.09 if self.has_card else 0.05
        return _mix(base, PALETTE["white"] if is_dark(base) else PALETTE["navy"], amount)


# ---------------------------------------------------------------- fonts


@functools.lru_cache(maxsize=64)
def font(key: str, size: int, heading: bool = True):
    fonts = Path("C:/Windows/Fonts")
    name = (HEADING_FONTS if heading else BODY_FONTS).get(key)
    for candidate in [name, "segoeuib.ttf" if heading else "segoeui.ttf", "arial.ttf"]:
        if candidate and (fonts / candidate).is_file():
            try:
                loaded = ImageFont.truetype(str(fonts / candidate), size=size)
            except OSError:
                continue
            if candidate == "bahnschrift.ttf" and heading:
                try:
                    loaded.set_variation_by_name("Bold")
                except Exception:
                    pass
            return loaded
    return ImageFont.load_default()


def wrap(draw, text, face, max_width) -> list[str]:
    lines, current = [], ""
    for word in text.split():
        candidate = f"{current} {word}".strip()
        if current and draw.textlength(candidate, font=face) > max_width:
            lines.append(current)
            current = word
        else:
            current = candidate
    if current:
        lines.append(current)
    return lines


def line_height(face) -> int:
    ascent, descent = face.getmetrics()
    return int((ascent + descent) * 1.12)


def fit(draw, text, key, heading, sizes, max_width, max_lines):
    for size in sizes:
        face = font(key, size, heading)
        lines = wrap(draw, text, face, max_width)
        if len(lines) <= max_lines and all(
            draw.textlength(line, font=face) <= max_width for line in lines
        ):
            return face, lines
    face = font(key, sizes[-1], heading)
    return face, wrap(draw, text, face, max_width)


def draw_lines(draw, lines, face, top, fill, center_x=SIZE // 2) -> int:
    height = line_height(face)
    for line in lines:
        draw.text((center_x, top), line, font=face, fill=fill, anchor="ma")
        top += height
    return top


# ---------------------------------------------------------------- logo


LOGO_HEIGHT = 112
LOGO_TOP = 50
# Where the logo and wordmark sit; the pattern is cleared from here (2.9.22).
HEADER_BOX = (340, 30, 740, 186)
# Minimum contrast of each logo part against the colour behind it (3:1 is the
# usual threshold for graphics; the crescent is a small accent, so 2.2:1).
STROKE_CONTRAST = 3.0
CRESCENT_CONTRAST = 2.2


def logo_colors(behind) -> tuple[tuple, tuple]:
    """Colours for the logo's strokes and crescent that stay visible on ``behind``.

    Brand colours come first (navy strokes, teal crescent); a part switches to
    another logo-palette colour only when it would be hard to see. On teal, for
    example, both navy and white reach only 2.6:1, so the strokes turn deep navy;
    the teal crescent would vanish (1.0:1), so it turns white or deep navy.
    """
    strokes = None
    for name in ("navy", "white", "deep_navy"):
        if contrast(PALETTE[name], behind) >= 4.5:
            strokes = PALETTE[name]
            break
    if strokes is None:
        strokes = max(
            (PALETTE[name] for name in ("navy", "white", "deep_navy")),
            key=lambda color: contrast(color, behind),
        )
    crescent = None
    for name in ("teal", "light_teal", "white", "deep_navy"):
        if contrast(PALETTE[name], behind) >= CRESCENT_CONTRAST:
            crescent = PALETTE[name]
            break
    return strokes, crescent or strokes


@functools.lru_cache(maxsize=1)
def _logo_source():
    """The logo at full size as (alpha mask of the strokes, of the crescent)."""
    import numpy as np

    try:
        from .cover_generator import _logo

        logo = _logo(PROJECT_DIR / "logo.png")
    except Exception:
        return None
    if logo is None:
        return None
    pixels = np.asarray(logo).astype(np.float32)
    rgb, alpha = pixels[..., :3], pixels[..., 3] / 255
    navy = np.array(PALETTE["navy"], np.float32)
    teal = np.array(PALETTE["teal"], np.float32)

    # Each visible pixel is the navy or teal ink blended with white; how much ink
    # it holds becomes its opacity, so recoloured edges stay smooth.
    def ink(base):
        return np.clip(((255 - rgb) / np.maximum(255 - base, 1)).mean(axis=-1), 0, 1)

    near_teal = np.linalg.norm(rgb - teal, axis=-1) < np.linalg.norm(rgb - navy, axis=-1)
    strokes = np.where(near_teal, 0, ink(navy)) * alpha
    crescent = np.where(near_teal, ink(teal), 0) * alpha
    to_mask = lambda values: Image.fromarray((values * 255).round().astype(np.uint8), "L")  # noqa: E731
    return to_mask(strokes), to_mask(crescent)


@functools.lru_cache(maxsize=32)
def logo_image(height: int, strokes: tuple, crescent: tuple):
    """The logo mark at ``height`` px with its strokes and crescent recoloured."""
    source = _logo_source()
    if source is None:
        return None
    stroke_mask, crescent_mask = source
    width = round(stroke_mask.width * height / stroke_mask.height)
    logo = Image.new("RGBA", stroke_mask.size, strokes + (0,))
    logo.paste(Image.new("RGBA", logo.size, strokes + (255,)), (0, 0), stroke_mask)
    logo.paste(Image.new("RGBA", logo.size, crescent + (255,)), (0, 0), crescent_mask)
    logo.putalpha(ImageChops.lighter(stroke_mask, crescent_mask))
    return logo.resize((width, height), Image.Resampling.LANCZOS)


def header_background(image) -> tuple:
    """The average colour behind the logo and wordmark."""
    from PIL import ImageStat

    mean = ImageStat.Stat(image.crop(HEADER_BOX)).mean
    return tuple(round(value) for value in mean[:3])


def draw_header(image, draw, scheme):
    strokes, crescent = logo_colors(header_background(image))
    logo = logo_image(LOGO_HEIGHT, strokes, crescent)
    word_font = font("segoe_bold", 34)
    words = ["MUSLIM", "WELLNESS", "NETWORK"]
    word_width = max(int(draw.textlength(word, font=word_font)) for word in words)
    gap = 18
    total = (logo.width + gap if logo is not None else 0) + word_width
    left = (SIZE - total) // 2
    if logo is not None:
        image.paste(logo, (left, LOGO_TOP), logo)
        left += logo.width + gap
    for row, word in enumerate(words):
        draw.text((left, 56 + row * 35), word, font=word_font, fill=strokes)


# ---------------------------------------------------------------- background


def draw_background(scheme) -> Image.Image:
    top, bottom = scheme.background_top, scheme.background_bottom
    image = Image.new("RGB", (SIZE, SIZE), top)
    if top != bottom:
        draw = ImageDraw.Draw(image)
        for y in range(SIZE):
            draw.line((0, y, SIZE, y), fill=_mix(top, bottom, y / (SIZE - 1)))
    pattern = scheme.style["pattern"]
    if pattern == "none":
        return image
    layer = Image.new("L", (SIZE, SIZE), 0)
    draw = ImageDraw.Draw(layer)
    if pattern == "dots":
        for y in range(30, SIZE, 60):
            for x in range(30 + (30 if (y // 60) % 2 else 0), SIZE, 60):
                draw.ellipse((x - 5, y - 5, x + 5, y + 5), fill=255)
    elif pattern == "diagonal_lines":
        for offset in range(-SIZE, SIZE, 46):
            draw.line((offset, SIZE, offset + SIZE, 0), fill=255, width=6)
    elif pattern == "waves":
        for base in range(40, SIZE + 40, 70):
            points = [(x, base + 14 * math.sin(x / 55)) for x in range(0, SIZE + 10, 10)]
            draw.line(points, fill=255, width=5)
    elif pattern == "corner_arcs":
        for radius in range(120, 560, 60):
            draw.arc((-radius, -radius, radius, radius), 0, 90, fill=255, width=8)
            draw.arc(
                (SIZE - radius, SIZE - radius, SIZE + radius, SIZE + radius),
                180,
                270,
                fill=255,
                width=8,
            )
    elif pattern == "arches":
        for row, y in enumerate(range(10, SIZE, 150)):
            for x in range(-40 + (60 if row % 2 else 0), SIZE + 60, 120):
                draw.rectangle((x, y + 45, x + 80, y + 130), outline=255, width=5)
                draw.pieslice((x, y, x + 80, y + 90), 180, 360, outline=255, width=5)
                draw.line((x + 5, y + 45, x + 75, y + 45), fill=0, width=5)
    elif pattern == "stars":
        for row, y in enumerate(range(50, SIZE + 50, 130)):
            for x in range(50 + (65 if row % 2 else 0), SIZE + 50, 130):
                _star(draw, (x, y), 30, fill=None, outline=255)
    # Keep the pattern out from behind the logo and wordmark, fading at the edges.
    clear = Image.new("L", (SIZE, SIZE), 255)
    ImageDraw.Draw(clear).rounded_rectangle(HEADER_BOX, radius=40, fill=0)
    layer = ImageChops.multiply(layer, clear.filter(ImageFilter.GaussianBlur(12)))
    color = scheme.pattern_color(scheme.background_mid)
    image.paste(Image.new("RGB", (SIZE, SIZE), color), (0, 0), layer)
    return image


def _star(draw, center, radius, fill=None, outline=None):
    """Eight-pointed star (two overlapping squares), a common Islamic motif."""
    cx, cy = center
    for angle in (0, 45):
        points = [
            (
                cx + radius * math.cos(math.radians(angle + 90 * k)),
                cy + radius * math.sin(math.radians(angle + 90 * k)),
            )
            for k in range(4)
        ]
        draw.polygon(points, fill=fill, outline=outline, width=4)


# ---------------------------------------------------------------- card


def card_mask(box, shape) -> Image.Image:
    mask = Image.new("L", (SIZE, SIZE), 0)
    draw = ImageDraw.Draw(mask)
    left, top, right, bottom = box
    if shape == "square":
        draw.rectangle(box, fill=255)
    elif shape == "pill":
        draw.rounded_rectangle(box, radius=120, fill=255)
    elif shape == "arch":
        width = right - left
        # A low arch (2.9.23; it rose 30% of the width), so long text keeps its size.
        draw.ellipse((left, top, right, top + width * 0.4), fill=255)
        draw.rounded_rectangle((left, top + width * 0.2, right, bottom), radius=28, fill=255)
    elif shape == "ticket":
        draw.rounded_rectangle(box, radius=30, fill=255)
        middle = (top + bottom) // 2
        for x in (left, right):
            draw.ellipse((x - 34, middle - 34, x + 34, middle + 34), fill=0)
    else:
        draw.rounded_rectangle(box, radius=46, fill=255)
    return mask


def text_top_offset(box, shape) -> int:
    """How far into the card the text area starts (an arch's top is curved)."""
    return round((box[2] - box[0]) * 0.07) if shape == "arch" else 0


def draw_card(image, scheme, box):
    if not scheme.has_card:
        return
    style = scheme.style
    mask = card_mask(box, style["card_shape"])
    effect = style["card_effect"]
    if effect == "offset_shadow":
        shadow = ImageChops.offset(mask, -14, 18)
        tone = _mix(scheme.background_bottom, PALETTE["deep_navy"], 0.35)
        image.paste(Image.new("RGB", image.size, tone), (0, 0), shadow)
    elif effect == "soft_shadow":
        shadow = ImageChops.offset(mask, 0, 14).filter(ImageFilter.GaussianBlur(18))
        shadow = shadow.point(lambda value: value * 0.45)
        image.paste(Image.new("RGB", image.size, PALETTE["deep_navy"]), (0, 0), shadow)
    elif effect == "outline":
        ring = mask.filter(ImageFilter.MaxFilter(13))
        image.paste(Image.new("RGB", image.size, scheme.accent), (0, 0), ring)
    image.paste(Image.new("RGB", image.size, scheme.surface), (0, 0), mask)


# ---------------------------------------------------------------- details


def draw_divider(draw, scheme, y):
    kind = scheme.style["divider"]
    color = scheme.accent
    cx = SIZE // 2
    if kind == "line":
        draw.line((cx - 60, y, cx + 60, y), fill=color, width=5)
    elif kind == "dots":
        for dx in (-30, 0, 30):
            draw.ellipse((cx + dx - 6, y - 6, cx + dx + 6, y + 6), fill=color)
    elif kind == "diamond":
        draw.line((cx - 90, y, cx - 22, y), fill=color, width=4)
        draw.line((cx + 22, y, cx + 90, y), fill=color, width=4)
        draw.polygon([(cx, y - 12), (cx + 12, y), (cx, y + 12), (cx - 12, y)], fill=color)


def draw_swipe(draw, scheme, center):
    kind = scheme.style["swipe_cue"]
    color = scheme.accent
    x, y = center
    if kind == "chevrons":
        for dx in (-12, 12):
            draw.line((x + dx - 10, y - 16, x + dx + 6, y), fill=color, width=6)
            draw.line((x + dx + 6, y, x + dx - 10, y + 16), fill=color, width=6)
    elif kind == "swipe_text":
        draw.text((x + 30, y), "SWIPE  →", font=font("segoe_bold", 28), fill=color, anchor="rm")
    else:
        draw.ellipse((x - 34, y - 34, x + 34, y + 34), outline=color, width=5)
        draw.line((x - 14, y, x + 14, y), fill=color, width=6)
        draw.line((x + 2, y - 12, x + 15, y), fill=color, width=6)
        draw.line((x + 2, y + 12, x + 15, y), fill=color, width=6)


ARABIC_DIGITS = "٠١٢٣٤٥٦٧٨٩"


def draw_centered(draw, center, text, face, fill):
    """Draw ``text`` with its visible ink centred on ``center``.

    Pillow's "mm" anchor centres the font's whole line box, which includes
    room for accents and descenders, so digits sat 7 px low in a badge (16 px
    for Georgia's old-style 4 and 7) and Arabic digits 3-4 px left (2.9.24).
    """
    # The glyph box Pillow reports still includes side spacing (up to 3 px off
    # for "1" and "7"), so measure the ink actually drawn.
    left, top, right, bottom = draw.textbbox((0, 0), text, font=face)
    pad = 8
    ink = Image.new("L", (int(right - left) + 2 * pad, int(bottom - top) + 2 * pad), 0)
    ImageDraw.Draw(ink).text((pad - left, pad - top), text, font=face, fill=255)
    bounds = ink.getbbox()
    if bounds:
        left = left + bounds[0] - pad
        right = left + (bounds[2] - bounds[0])
        top = top + bounds[1] - pad
        bottom = top + (bounds[3] - bounds[1])
    x, y = center
    draw.text((x - (left + right) / 2, y - (top + bottom) / 2), text, font=face, fill=fill)


def number_reserve(style) -> int:
    """Room the number takes inside the card's top (the same on every slide)."""
    return 30 if style["number_style"] == "corner_tab" else 0


def draw_number(image, draw, scheme, box, number):
    """The point's number. Returns how much room it takes inside the card's top.

    The badge and the digits are the same size on every slide (2.9.28): "10"
    used to be set smaller than 1-9, and the corner tab grew with its label.
    """
    kind = scheme.style["number_style"]
    left, top, right, _bottom = box
    heading_key = scheme.style["heading_font"]
    badge_fill = scheme.accent if scheme.has_card else scheme.heading
    badge_text = scheme.on_accent if scheme.has_card else scheme.surface
    if kind in ("circle_badge", "arabic_digit_badge"):
        text = (
            "".join(ARABIC_DIGITS[int(d)] for d in str(number))
            if kind == "arabic_digit_badge"
            else str(number)
        )
        face = (
            font("segoe", 64, heading=False)
            if kind == "arabic_digit_badge"
            else font(heading_key, 66)
        )
        cx, cy, radius = right - 40, top + 10, 78
        draw.ellipse((cx - radius, cy - radius, cx + radius, cy + radius), fill=badge_fill)
        draw_centered(draw, (cx, cy), text, face, badge_text)
        return number_reserve(scheme.style)
    if kind == "corner_tab":
        face = font(heading_key, 54)
        label = f"{number:02d}"
        width = max(int(draw.textlength(f"{n:02d}", font=face)) for n in range(1, 11)) + 60
        draw.rounded_rectangle((left + 50, top - 40, left + 50 + width, top + 50), 22, badge_fill)
        draw_centered(draw, (left + 50 + width / 2, top + 5), label, face, badge_text)
        return 30
    if kind == "outline_number":
        face = font(heading_key, 190)
        draw.text(
            (left - 10, top - 40),
            str(number),
            font=face,
            fill=scheme.background_mid,
            stroke_width=8,
            stroke_fill=PALETTE["white"] if scheme.header_dark else scheme.accent,
            anchor="lm",
        )
        return 0
    # big_faded_number: a large, pale number behind the text.
    face = font(heading_key, 520)
    # Faint (2.9.23; was 16%), so it never competes with the words in front of it.
    faded = _mix(scheme.surface, scheme.accent, 0.07)
    draw_centered(draw, ((left + right) // 2, (top + _bottom) // 2), str(number), face, faded)
    return 0
