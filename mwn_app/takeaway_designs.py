"""Illustrated designs for the 10 Takeaways carousel (2.9.29), made by the app.

Each carousel gets its own art direction, picked at random with no ChatGPT
request. Since 2.9.31 a look is one of 18 composition families (Concentric
Rosette, Mashrabiya Window, Prayer Rug, Still Water ...) multiplied by
independent dials: colour distribution, panel shape and treatment, ornament
system, density, light, depth, texture, number, label, logo, swipe cue and
font pair. ``FAMILY_RULES`` and ``GLOBAL_RULES`` keep every combination
readable, and ``shuffle_design`` keeps each new look far from the recent
ones. The five 2.9.29-2.9.30 layouts are kept only to draw saved carousels. The slides are drawn as HTML and SVG and photographed by the
Microsoft Edge (or Chrome) already on the computer, in headless mode, so the
art can use gradients, line work and real typefaces. If no browser can draw
them, the classic Pillow slides are used instead.

Rules every design keeps:

* Colours are only the masjid logo's: navy, deep navy, teal, light teal, mist
  and white (``PALETTE``), at full strength or with transparency.
* Within one carousel the frame never moves: logo, number badge, text box,
  counter and swipe arrow sit in the same place on all 11 slides. Text sizes
  are shared by the ten point slides (the largest at which every point fits)
  and the text block starts at the same height on each. The background art
  is the same on every slide too (2.9.30; it changed per slide in 2.9.29):
  only the number and the words change.
* Text always sits on a calm white or mist panel, never on the art, in deep
  navy or navy (at least 7:1 contrast).
* No Arabic script or calligraphy: architecture, geometry, lanterns,
  crescents, stars and plants, plus (since 2.9.35, at the user's request)
  flat camel, rider and guide silhouettes in Caravan scenes. No faces.
* The logo is the real logo file, never redrawn or stretched.
"""

from __future__ import annotations

import html
import math
import os
import random
import re
import shutil
import subprocess
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path

from PIL import Image

from .config import PROJECT_DIR

SIZE = 1080
SLIDES = 11

N, D, T, L, M, W = "#1A5C7A", "#0E3A50", "#52A7B2", "#A8D3D9", "#E2F0F2", "#FFFFFF"
PALETTE = {"navy": N, "deep_navy": D, "teal": T, "light_teal": L, "mist": M, "white": W}


def rgba(hex_color: str, alpha: float) -> str:
    h = hex_color.lstrip("#")
    r, g, b = (int(h[i : i + 2], 16) for i in (0, 2, 4))
    return f"rgba({r},{g},{b},{alpha:.2f})"


# ---------------------------------------------------------------- choices

# The five layouts of 2.9.29-2.9.30. Shuffles no longer pick them (they looked
# too alike), but carousels saved with one are still drawn exactly as before.
LEGACY_LAYOUTS = {
    "mihrab": "Mihrab Lanterns",
    "manuscript": "Illuminated Manuscript",
    "papercut": "Paper Cut Arches",
    "tiles": "Open Tile",
    "cartouche": "Night Cartouche",
}
LEGACY_MOODS = {"night": "Night", "dawn": "Dawn", "lagoon": "Lagoon"}

# 2.9.32: modern families, the only ones a shuffle picks. One bold idea per
# slide (a soft glow, a single arch, orbit lines, a huge numeral...), flat
# colour, big type and lots of space: no repeated tiles, borders or badges.
MODERN_FAMILIES = {
    "aurora": "Aurora Glow",
    "archway": "Open Arch",
    "orbits": "Orbit Lines",
    "contour": "Contour Waves",
    "bigstar": "Grand Star",
    "halftone": "Halftone Light",
    "numeral": "Bold Numeral",
    "glass": "Glass Card",
    "horizon": "Horizon Disc",
    "monoline": "Monoline Arches",
    "blocks": "Geometric Blocks",
    "ribbons": "Silk Ribbons",
    "dotgrid": "Dot Field",
    "neon": "Neon Arch",
    "curve": "Curved Horizon",
}
# 2.9.31: ornamental families. Too old-fashioned for Instagram (2.9.32), so
# shuffles no longer pick them; carousels saved with one still draw.
CLASSIC_FAMILIES = {
    "rosette": "Concentric Rosette",
    "mashrabiya": "Mashrabiya Window",
    "muqarnas": "Muqarnas Canopy",
    "courtyard": "Riad Courtyard",
    "rug": "Prayer Rug",
    "zellige": "Zellige Burst",
    "crescent": "Crescent Horizon",
    "lanterns": "Lantern Constellation",
    "colonnade": "Arched Colonnade",
    "shamsa": "Shamsa Medallion",
    "reflection": "Still Water",
    "garden": "Garden of Paradise",
    "kufic": "Kufic Maze",
    "dome": "Starry Dome",
    "gates": "Layered Gates",
    "minimal": "Quiet Numeral",
    "embroidered": "Embroidered Linen",
    "dunes": "Moonlit Dunes",
}
# 2.9.33: flat families, the only ones a shuffle picks. Flat colour, bold
# clean lines, very large type and one big Islamic shape (an arch, a dome, a
# crescent, an eight-point star, a masjid): no gradients, glows, shadows,
# textures, veils or tiled patterns.
FLAT_FAMILIES = {
    "flatarch": "Solid Arch",
    "editorial": "Editorial",
    "flatdome": "Dome Block",
    "starcrop": "Star Crop",
    "archline": "Bold Arch Line",
    "flatcrescent": "Crescent",
    "nested": "Nested Arches",
    "skyline": "Masjid Skyline",
    "starbadge": "Star Badge",
}
# 2.9.34: the flat kit. A shuffle picks a composition, a form and an accent
# (and colours, type and number style), so there are well over 1000 looks.
# The 9 flat families of 2.9.33 still draw for saved carousels.
ARCH_FORMS = ["pointed", "round", "horseshoe", "onion", "multifoil"]
COMPOSITIONS = {
    "rise": "Rising",
    "frame": "Framed",
    "nest": "Nested",
    "split": "Split",
    "corner": "Corner",
    "badge": "Badge",
    "pair": "Paired",
    "trio": "Trio",
    "horizon": "Horizon",
    "column": "Editorial",
    "giant": "Giant",
    # 2.9.35 scenes: art along the top and bottom edges, text in the open sky
    "skyline": "Skyline",
    "lanterns": "Hanging",
    "window": "Window",
    "sunset": "Sunset",
    "caravan": "Caravan",
    # 2.9.39 editorial templates: a hero, 2-3 supporting elements, accents
    "eclipse": "Eclipse",
    "specimen": "Specimen",
    "medallion": "Medallion",
    "cutpaper": "Cut-Paper",
}
SCENES = ("skyline", "lanterns", "window", "sunset", "caravan")
TEMPLATES = ("eclipse", "specimen", "medallion", "cutpaper")
# 2.9.39: architecture follows one regional tradition per look.
REGION_NAMES = {
    "ottoman": "Ottoman",
    "mamluk": "Mamluk",
    "maghrebi": "Maghrebi",
    "persian": "Persian",
    "mughal": "Mughal",
}
# the arches each tradition builds (used by the Window portal)
REGION_ARCHES = {
    "ottoman": ["pointed", "round"],
    "mamluk": ["pointed"],
    # 2.9.40: no multifoil: the Window arch fills the slide, where lobes read
    # as a cloud (reported twice)
    "maghrebi": ["horseshoe", "pointed"],
    "persian": ["pointed", "onion"],
    "mughal": ["onion", "pointed"],
}
REGION_COMPOSITIONS = (*SCENES, "medallion")
FORM_NAMES = {
    "pointed": "Arch",
    "round": "Round Arch",
    "horseshoe": "Horseshoe",
    "onion": "Onion Arch",
    "multifoil": "Multifoil",
    "dome": "Dome",
    "star": "Star",
    "crescent": "Crescent",
    "lantern": "Lantern",
    "masjid": "Masjid",
    "city": "City",
    "minaret": "Minaret",
    "moon": "Moon",
    "shamsa": "Shamsa",
    "circle": "Circle",
    "lamp": "Mosque Lamp",
    "misbaha": "Misbaha",
    "rahl": "Qur'an Stand",
    "inkpot": "Ink & Pen",
    "mihrab": "Mihrab",
}
# 2.9.40: multifoil is retired (reported as a cloud); old saves with it are
# repaired to another form by clean_design
FORMS = [f for f in FORM_NAMES if f != "multifoil"]
ACCENTS = [
    "none",
    "offset",
    "double",
    "dots",
    "ground",
    "sun",
    "moon",
    "palms",
    "star",
    "corners",
    "rule",
]
COMPOSITION_FORMS = {
    # 2.9.37: no multifoil at full-slide size: its lobes read as a cloud
    "rise": ["pointed", "round", "horseshoe", "onion", "dome"],
    "frame": ["pointed", "round", "horseshoe"],
    "nest": ["pointed", "round"],  # horseshoe legs are too narrow for text
    "split": ["dome", "pointed", "round", "horseshoe"],
    "corner": ["crescent", "star", "lantern"],
    # 2.9.40: no multifoil anywhere: at any size its lobes read as a cloud
    "badge": ["pointed", "round", "horseshoe", "onion", "dome", "star", "lantern"],
    "pair": ["minaret", "lantern", "star"],  # 2.9.40: minarets, not bare arch bars
    "trio": ["pointed", "round", "onion", "dome", "star", "lantern"],
    "horizon": ["masjid", "dome"],
    "column": ["star", "crescent", "pointed", "dome"],
    "giant": ["star"],
    # 2.9.39: scene domes and minarets come from the region, so the form
    # names the arrangement; the Window's arch is one its region builds
    "skyline": ["city", "masjid"],
    "lanterns": ["lantern", "star", "crescent"],
    "window": ["pointed", "round", "horseshoe", "onion"],
    "sunset": ["minaret", "masjid"],
    "caravan": ["minaret", "masjid"],
    "eclipse": ["moon", "shamsa", "star"],
    "specimen": ["lamp", "lantern", "misbaha", "rahl", "inkpot", "mihrab"],
    "medallion": ["pointed", "circle", "star"],
    "cutpaper": ["pointed", "round", "horseshoe", "onion"],
}
COMPOSITION_ACCENTS = {
    "rise": ["none", "offset", "double", "dots"],
    "frame": ["none", "offset", "double", "dots"],
    "nest": ["none", "double", "dots"],
    "split": ["none", "ground", "dots"],
    "corner": ["none", "offset", "dots", "ground"],
    "badge": ["none", "offset", "double", "dots"],
    "pair": ["none", "offset", "dots", "ground"],
    "trio": ["none", "ground", "dots"],
    "horizon": ["none", "ground", "dots"],
    "column": ["none", "dots"],
    "giant": ["none", "dots", "double"],
    "skyline": ["none", "sun", "moon", "dots", "palms"],
    "lanterns": ["none", "dots", "palms"],
    "window": ["none", "sun", "dots"],
    "sunset": ["none", "dots", "palms"],
    "caravan": ["none", "sun", "moon", "dots", "palms"],
    "eclipse": ["none", "star", "dots"],
    "specimen": ["none", "corners", "dots"],
    "medallion": ["none", "dots"],
    "cutpaper": ["none", "rule", "dots"],
}
FAMILIES = {**COMPOSITIONS, **FLAT_FAMILIES, **MODERN_FAMILIES, **CLASSIC_FAMILIES}
SHUFFLE_FAMILIES = list(COMPOSITIONS)
# Colour distributions: how the six logo colours are spread over the slide.
SCHEMES = {
    "midnight": "Midnight",  # dark navy field, white panel
    "harbour": "Ink on Mist",  # light mist field, deep navy panel, white text
    "lagoon": "Lagoon Teal",  # teal-dominant field, white panel
    "pearl": "Pearl",  # high-key white and mist
    "tide": "Navy Tide",  # navy-to-teal duotone, mist panel
    "linework": "Linework",  # mostly white with navy line art
    "tonal": "Navy on Navy",  # tonal navy, deep navy panel
}
# Flat colour sets (2.9.33): the field, the big shape and the bold line.
FLAT_MOODS = {
    "deep": ("Deep Navy", D, N, T),
    "navy": ("Navy", N, D, L),
    "teal": ("Teal", T, D, W),
    "mist": ("Mist", M, L, N),
    "paper": ("Paper White", W, N, T),
    "sky": ("Light Teal", L, N, D),
    "dusk": ("Navy & Teal", D, T, L),
}
# Scene layers per colour set: sun/moon, far, middle (or None) and front.
# The counter sits on the front layer.
SCENE_TONES = {
    "deep": (M, N, T, L),
    "navy": (L, T, None, D),
    "dusk": (T, N, None, L),
    "teal": (M, L, N, D),
    "mist": (W, L, T, N),
    "sky": (W, T, N, D),
    "paper": (L, M, T, N),
}

LAYOUTS = {**LEGACY_LAYOUTS, **FAMILIES}
# Which colour distributions (moods) each layout accepts.
LAYOUT_MOODS = {
    "mihrab": ["night", "lagoon", "dawn"],
    "manuscript": ["night", "dawn", "lagoon"],
    "papercut": ["night", "dawn", "lagoon"],
    "tiles": ["night", "dawn", "lagoon"],
    "cartouche": ["night", "lagoon"],
    **{family: list(SCHEMES) for family in FAMILIES},
    # glowing line work needs a dark field
    "neon": ["midnight", "lagoon", "tide", "tonal"],
    **{family: list(FLAT_MOODS) for family in (*FLAT_FAMILIES, *COMPOSITIONS)},
}
MOOD_NAMES = {**LEGACY_MOODS, **SCHEMES, **{k: v[0] for k, v in FLAT_MOODS.items()}}

# Fonts installed with Windows 10/11; numerals use a face with lining figures.
FONT_PAIRS = {
    "sitka": {
        "label": "Sitka Display & Segoe UI",
        "display": "'Sitka Display', 'Sitka Heading', Cambria, Georgia, serif",
        "weight": 600,
        "body": "'Segoe UI Variable Text', 'Segoe UI', sans-serif",
        "numeral": "'Sitka Display', Cambria, serif",
    },
    "palatino": {
        "label": "Palatino Linotype & Segoe UI",
        "display": "'Palatino Linotype', 'Book Antiqua', Palatino, serif",
        "weight": 700,
        "body": "'Segoe UI', sans-serif",
        "numeral": "'Palatino Linotype', 'Book Antiqua', serif",
    },
    "constantia": {
        "label": "Constantia & Corbel",
        "display": "Constantia, Cambria, Georgia, serif",
        "weight": 700,
        "body": "Corbel, 'Segoe UI', sans-serif",
        "numeral": "Cambria, 'Palatino Linotype', serif",
    },
    "cambria": {
        "label": "Cambria & Candara",
        "display": "Cambria, Georgia, serif",
        "weight": 700,
        "body": "Candara, 'Segoe UI', sans-serif",
        "numeral": "Cambria, serif",
    },
    "garamond": {
        "label": "Garamond & Segoe UI",
        "display": "Garamond, 'Palatino Linotype', Georgia, serif",
        "weight": 700,
        "body": "'Segoe UI Variable Text', 'Segoe UI', sans-serif",
        "numeral": "'Palatino Linotype', serif",
    },
    "bahnschrift": {
        "label": "Bahnschrift & Segoe UI",
        "display": "Bahnschrift, 'Segoe UI', sans-serif",
        "weight": 600,
        "body": "'Segoe UI', sans-serif",
        "numeral": "Bahnschrift, 'Segoe UI', sans-serif",
    },
    "segoe": {
        "label": "Segoe UI Variable",
        "display": "'Segoe UI Variable Display', 'Segoe UI', sans-serif",
        "weight": 700,
        "body": "'Segoe UI Variable Text', 'Segoe UI', sans-serif",
        "numeral": "'Segoe UI Variable Display', 'Segoe UI', sans-serif",
    },
    "georgia": {
        "label": "Georgia & Corbel",
        "display": "Georgia, Cambria, serif",
        "weight": 700,
        "body": "Corbel, 'Segoe UI', sans-serif",
        "numeral": "Georgia, Cambria, serif",
    },
    "antiqua": {
        "label": "Book Antiqua & Candara",
        "display": "'Book Antiqua', 'Palatino Linotype', serif",
        "weight": 700,
        "body": "Candara, 'Segoe UI', sans-serif",
        "numeral": "'Book Antiqua', 'Palatino Linotype', serif",
    },
    "gabriola": {
        # Gabriola only for the cover title, sparingly; headlines stay sober.
        "label": "Gabriola cover, Constantia & Segoe UI",
        "display": "Constantia, Cambria, Georgia, serif",
        "cover": "Gabriola, Constantia, Georgia, serif",
        "weight": 700,
        "body": "'Segoe UI', sans-serif",
        "numeral": "Constantia, Cambria, serif",
    },
}
# Legacy dial values (2.9.29 layouts only).
TEXTURES = ["grain", "linen", "glow", "plain"]
SWIPE_CUES = ["arrow", "chevrons", "circle"]
BACKDROPS = ["girih", "lattice", "stars"]

# 2.9.31 dials. Every family accepts most of them; FAMILY_RULES and
# GLOBAL_RULES below say which combinations are not allowed.
PANEL_SHAPES = [
    "circle",
    "oval",
    "arch",
    "horseshoe",
    "multifoil",
    "fourcentred",
    "octagon",
    "star",
    "rounded",
    "scallop",
    "lozenge",
    "shield",
    "none",
]
TREATMENTS = ["solid", "outline", "double", "frosted", "cutpaper", "inset", "band"]
ORNAMENTS = [
    "girih8",
    "girih12",
    "starcross",
    "hexagon",
    "interlace",
    "arabesque",
    "tazhib",
    "zellige",
    "mashrabiya",
    "scallop",
    "none",  # modern looks: no ornament system
]
DENSITIES = ["fine", "medium", "bold"]
LIGHTS = ["glow", "top", "side", "lanterns", "flat", "rim"]
DEPTHS = ["flat", "layered", "deep", "blur"]
LOOK_TEXTURES = ["grain", "linen", "plaster", "wash", "halftone", "stitch", "none"]
NUMBERS = [
    "medallion",
    "star",
    "rosette",
    "arch",
    "ribbon",
    "tab",
    "giant",
    "hero",
    "outline",
    "index",
    "chip",
]
LABELS = ["caps", "smallcaps", "italic", "spaced", "pill"]
LOGOS = ["roundel", "seal", "plate", "crest", "stamp", "pill"]
LOOK_SWIPES = ["arrow", "chevrons", "circle", "word", "dots", "bar", "pill"]


DEFAULT_DESIGN = {
    "layout": "rise",
    "form": "pointed",
    "accent": "none",
    "region": "none",
    "mood": "deep",
    "fonts": "segoe",
    "texture": "none",
    "swipe": "word",
    "panel": "none",
    "treatment": "solid",
    "ornament": "none",
    "density": "medium",
    "light": "flat",
    "depth": "flat",
    "number": "hero",
    "label": "caps",
    "logo": "roundel",
    "seed": 1,
}
DESIGN_KEYS = {
    "layout": list(FAMILIES),
    "mood": [*SCHEMES, *FLAT_MOODS],
    "form": [*FORMS, "none"],
    "accent": ACCENTS,
    "region": [*REGION_NAMES, "none"],
    "fonts": list(FONT_PAIRS),
    "texture": LOOK_TEXTURES,
    "swipe": LOOK_SWIPES,
    "panel": PANEL_SHAPES,
    "treatment": TREATMENTS,
    "ornament": ORNAMENTS,
    "density": DENSITIES,
    "light": LIGHTS,
    "depth": DEPTHS,
    "number": NUMBERS,
    "label": LABELS,
    "logo": LOGOS,
}
LEGACY_DEFAULT = {
    "layout": "mihrab",
    "mood": "night",
    "fonts": "sitka",
    "texture": "grain",
    "swipe": "arrow",
    "backdrop": "girih",
    "seed": 1,
}
LEGACY_KEYS = {
    "layout": list(LEGACY_LAYOUTS),
    "mood": list(LEGACY_MOODS),
    "fonts": list(FONT_PAIRS),
    "texture": TEXTURES,
    "swipe": SWIPE_CUES,
    "backdrop": BACKDROPS,
}

# The text window (x0, y0, x1, y1) a family's panel fills, and the footer
# line (y, left x, right x) where counter, swipe cue and wordmark sit.
DEFAULT_WIN = (150, 215, 930, 945)
DEFAULT_FOOT = (1000, 96, 984)

# Dial values that belong to the modern look only, and the values every
# modern family is limited to (flat or glass cards, no ornament, big numbers,
# pills and progress bars, clean sans or editorial serif type).
MODERN_ONLY = {
    "ornament": ["none"],
    "number": ["hero", "outline", "index"],
    "label": ["pill"],
    "logo": ["pill"],
    "swipe": ["bar", "pill"],
}
# Flat families take one value for every dial that would add depth or
# ornament; numbers, labels, logos and fonts still vary.
FLAT_DIALS = {
    "panel": ["none"],
    "treatment": ["solid"],
    "ornament": ["none"],
    "density": ["medium"],
    "light": ["flat"],
    "depth": ["flat"],
    "texture": ["none"],
    "number": ["hero", "chip", "outline"],
    "label": ["caps", "pill"],
    "logo": ["roundel", "pill"],
    "swipe": ["word"],
    "fonts": ["segoe", "bahnschrift", "georgia"],
}
MODERN_DIALS = {
    "treatment": ["solid", "frosted"],
    "ornament": ["none"],
    "light": ["flat", "glow"],
    "depth": ["flat", "layered"],
    "texture": ["grain", "none"],
    "number": ["hero", "outline", "index", "tab"],
    "label": ["caps", "spaced", "pill"],
    "logo": ["pill", "roundel", "stamp"],
    "swipe": ["arrow", "pill", "bar", "word"],
    "fonts": ["segoe", "bahnschrift", "sitka", "georgia", "constantia", "palatino"],
}
MODERN_WIN = (150, 180, 930, 935)

# Compatibility rules. "shapes": the panel shapes a family is drawn for.
# "only": the values a dial may take with this family. "not": values that
# would make it muddy or unreadable (a dense mosaic with a busy texture, a
# second set of lanterns over the lantern family, and so on).
FAMILY_RULES = {
    **{family: {"shapes": ["none"]} for family in (*FLAT_FAMILIES, *COMPOSITIONS)},
    # the badge and trio hold the number inside the shape
    "badge": {"shapes": ["none"], "only": {"number": ["hero", "outline"]}},
    "trio": {"shapes": ["none"], "only": {"number": ["hero", "outline"]}},
    # the star badge and dome hold the number themselves
    "starbadge": {"shapes": ["none"], "only": {"number": ["hero", "outline"]}},
    "flatdome": {"shapes": ["none"], "only": {"number": ["hero", "outline"]}},
    "aurora": {"shapes": ["none", "rounded"]},
    "archway": {
        "shapes": ["arch", "fourcentred", "horseshoe"],
        "win": (190, 172, 890, 1110),
        "only": {"swipe": ["arrow", "pill", "word"], "treatment": ["solid"]},
    },
    "orbits": {"shapes": ["none", "rounded"]},
    "contour": {"shapes": ["none", "rounded"]},
    "bigstar": {"shapes": ["none", "circle"]},
    "halftone": {"shapes": ["none", "rounded"]},
    "numeral": {"shapes": ["none"], "only": {"number": ["hero", "outline"]}, "number_scale": 1.45},
    "glass": {"shapes": ["rounded", "circle"], "only": {"treatment": ["frosted", "solid"]}},
    "horizon": {"shapes": ["none"]},
    "monoline": {"shapes": ["none"]},
    "blocks": {"shapes": ["none", "rounded"]},
    "ribbons": {"shapes": ["none", "rounded"]},
    "dotgrid": {"shapes": ["none", "rounded", "circle"]},
    "neon": {"shapes": ["none"]},
    "curve": {"shapes": ["none", "rounded"]},
    "rosette": {
        "shapes": ["circle", "scallop", "star", "octagon", "oval", "none"],
        "not": {"texture": ["halftone", "wash"]},
    },
    "mashrabiya": {
        "shapes": ["arch", "horseshoe", "multifoil", "fourcentred", "oval", "circle"],
        "not": {"texture": ["halftone", "wash"], "density": ["fine"], "light": ["lanterns"]},
    },
    "muqarnas": {
        "shapes": ["rounded", "octagon", "shield", "lozenge", "fourcentred", "arch", "none"],
        "win": (160, 300, 920, 950),
        "not": {"texture": ["halftone"], "light": ["top"]},
    },
    "courtyard": {
        "shapes": ["octagon", "circle", "star", "scallop", "rounded", "oval"],
        "not": {"texture": ["halftone"], "light": ["side"]},
    },
    "rug": {
        "shapes": ["arch", "horseshoe", "multifoil", "fourcentred"],
        "win": (175, 205, 905, 880),
        "foot": (940, 150, 915),
        "not": {
            "texture": ["halftone", "wash"],
            "light": ["lanterns"],
            "depth": ["deep"],
            "treatment": ["cutpaper"],
        },
    },
    "zellige": {
        "shapes": ["circle", "star", "scallop", "octagon", "oval"],
        "not": {"texture": ["halftone", "wash", "plaster"], "light": ["lanterns"]},
    },
    "crescent": {"shapes": ["circle", "rounded", "oval", "none", "lozenge", "scallop"]},
    "lanterns": {
        "shapes": ["circle", "rounded", "oval", "arch", "scallop", "none", "octagon"],
        "not": {"light": ["lanterns", "top"], "texture": ["halftone"]},
    },
    "colonnade": {
        "shapes": ["arch", "horseshoe", "multifoil", "fourcentred"],
        "not": {"depth": ["flat"], "texture": ["halftone"], "light": ["side"]},
    },
    "shamsa": {
        "shapes": ["circle", "scallop", "star", "oval", "octagon"],
        "not": {"texture": ["halftone"]},
    },
    "reflection": {
        "shapes": ["rounded", "none"],
        "win": (150, 450, 930, 950),
        "only": {"logo": ["stamp", "roundel", "seal"]},
        "not": {"light": ["top", "lanterns"]},
    },
    "garden": {
        "shapes": ["rounded", "shield", "arch", "octagon", "fourcentred", "lozenge", "multifoil"]
    },
    "kufic": {
        "shapes": ["rounded", "octagon", "none", "lozenge", "shield", "circle"],
        "win": (150, 215, 930, 925),
        "foot": (960, 150, 920),
        "not": {"texture": ["halftone", "wash"]},
    },
    "dome": {
        "shapes": ["circle", "star", "scallop", "octagon", "oval"],
        "not": {"light": ["top", "side"], "texture": ["halftone"]},
    },
    "gates": {
        "shapes": ["arch", "horseshoe", "multifoil", "fourcentred"],
        "not": {"texture": ["halftone"]},
    },
    "minimal": {
        "shapes": ["none", "rounded"],
        "only": {
            "number": ["giant"],
            "depth": ["flat", "deep"],
            "light": ["flat", "glow", "side"],
            "treatment": ["outline", "double", "solid"],
            "texture": ["grain", "plaster", "none", "linen"],
        },
    },
    "embroidered": {
        "shapes": ["rounded", "scallop", "circle", "oval", "octagon", "shield"],
        "only": {"texture": ["linen", "stitch"]},
        "not": {"treatment": ["frosted", "cutpaper"], "depth": ["blur"]},
    },
    "dunes": {
        "shapes": ["rounded", "arch", "none", "lozenge", "fourcentred"],
        "win": (175, 225, 905, 870),
        "not": {"light": ["top"]},
    },
}
# Rules that hold for every family: (dial, value, other dial, banned values).
GLOBAL_RULES = [
    ("panel", "none", "treatment", ["outline", "double", "frosted", "cutpaper", "inset", "band"]),
    ("density", "bold", "texture", ["halftone", "wash"]),
    ("mood", "linework", "depth", ["blur"]),
    ("mood", "linework", "texture", ["wash", "plaster"]),
    ("mood", "linework", "light", ["rim", "lanterns"]),
    ("mood", "pearl", "light", ["rim"]),
    ("mood", "tonal", "light", ["flat"]),
    ("mood", "harbour", "treatment", ["frosted"]),
    ("mood", "pearl", "treatment", ["frosted"]),  # white glass on white vanishes
    ("mood", "linework", "treatment", ["frosted"]),
    ("treatment", "band", "number", ["ribbon"]),
]
# The order dials are chosen in; each later dial respects the ones before.
DIAL_ORDER = [
    "region",
    "form",
    "accent",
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
]


def allowed_values(design: dict, key: str) -> list:
    """The values ``key`` may take, given the family and the dials before it."""
    values = list(DESIGN_KEYS[key])
    family = design.get("layout")
    rules = FAMILY_RULES.get(family, {})
    if key == "region":
        return list(REGION_NAMES) if family in REGION_COMPOSITIONS else ["none"]
    if key == "form":
        forms = list(COMPOSITION_FORMS.get(family, ["none"]))
        if family == "window":
            arches = REGION_ARCHES.get(design.get("region"), forms)
            forms = [f for f in forms if f in arches] or forms
        return forms
    if key == "accent":
        return list(COMPOSITION_ACCENTS.get(family, ["none"]))
    if key == "panel":
        return [v for v in rules.get("shapes", values) if v in values]
    if family in FLAT_FAMILIES or family in COMPOSITIONS:
        if key in FLAT_DIALS:
            values = [v for v in values if v in FLAT_DIALS[key]]
    elif family in MODERN_FAMILIES:
        if key in MODERN_DIALS:
            values = [v for v in values if v in MODERN_DIALS[key]]
    else:
        values = [v for v in values if v not in MODERN_ONLY.get(key, ()) and v != "chip"]
    if key in rules.get("only", {}):
        values = [v for v in values if v in rules["only"][key]]
    values = [v for v in values if v not in rules.get("not", {}).get(key, ())]
    for dial, value, other, banned in GLOBAL_RULES:
        if other == key and design.get(dial) == value:
            values = [v for v in values if v not in banned]
    return values or [DESIGN_KEYS[key][0]]


def harmonise(design: dict) -> dict:
    """Repair a design so every dial obeys the compatibility rules."""
    for key in ["panel", *DIAL_ORDER]:
        allowed = allowed_values(design, key)
        if design.get(key) not in allowed:
            design[key] = allowed[0]
    return design


def design_name(design: dict) -> str:
    if design.get("layout") in COMPOSITIONS:
        form = FORM_NAMES.get(design.get("form"), "")
        region = REGION_NAMES.get(design.get("region"))
        where = f" · {region}" if region else ""
        return f"{COMPOSITIONS[design['layout']]} {form}{where} · {MOOD_NAMES[design['mood']]}"
    return f"{LAYOUTS[design['layout']]} · {MOOD_NAMES[design['mood']]}"


# How each composition is built: its template, hero and supporting elements
# (2.9.39). Stored with every design as its "recipe", for the user's reports.
COMPOSITION_TEMPLATES = {
    "window": "Portal",
    "skyline": "Nocturne",
    "sunset": "Nocturne",
    "caravan": "Nocturne",
    "lanterns": "Nocturne",
    "eclipse": "Eclipse",
    "specimen": "Specimen",
    "medallion": "Medallion field",
    "cutpaper": "Cut-paper",
}
COMPOSITION_SUPPORT = {
    "window": ["plain band", "far skyline"],
    "skyline": ["far skyline", "middle skyline", "front skyline"],
    "sunset": ["sun", "dunes", "domes"],
    "caravan": ["dunes", "masjid", "camels"],
    "lanterns": ["garland", "small stars", "low skyline"],
    "eclipse": ["second disc", "orbit"],
    "specimen": ["hairline rules", "catalogue star", "catalogue number"],
    "medallion": ["cut-out", "skyline"],
    "cutpaper": ["corner arcs", "sun disc"],
}


def recipe(design: dict) -> dict:
    """The hero / supporting / accents breakdown of a look."""
    layout = design.get("layout")
    accent = design.get("accent", "none")
    return {
        "template": COMPOSITION_TEMPLATES.get(
            layout, COMPOSITIONS.get(layout, LAYOUTS.get(layout, ""))
        ),
        "hero": FORM_NAMES.get(design.get("form"), LAYOUTS.get(layout, "")),
        "supporting": COMPOSITION_SUPPORT.get(layout, []),
        "accents": [] if accent in (None, "none") else [accent],
        "region": REGION_NAMES.get(design.get("region"), ""),
    }


def is_legacy(design) -> bool:
    return isinstance(design, dict) and design.get("layout") in LEGACY_LAYOUTS


def shuffle_design(rng=None, previous=None, history=()) -> dict:
    """A new art direction, far from the recent looks.

    "Different" is measured dial by dial: the family, the colour distribution
    (mood) and the panel shape differ from each of the last 6 looks, and the
    ornament system and light from each of the last 3. Family and colour are
    always kept apart (18 families, 7 colours); the panel shape, ornament and
    light fall back to "not the same as the last look" only if a family has no
    unused value left. Families unseen in the last 12 looks, and family and
    colour pairs unused in the last 20, are preferred, so every family comes
    round and no pairing returns soon. Everything else is random within the
    rules.
    """
    rng = rng or random.SystemRandom()
    recent = [d for d in history if isinstance(d, dict)]
    if isinstance(previous, dict) and (not recent or recent[-1] != previous):
        recent.append(previous)
    last6, last3 = recent[-6:], recent[-3:]

    def used(key, looks):
        return {d.get(key) for d in looks}

    def pick(values, avoid, fallback_avoid=()):
        fresh = [v for v in values if v not in avoid]
        if not fresh:
            fresh = [v for v in values if v not in fallback_avoid] or list(values)
        return rng.choice(fresh)

    last = recent[-1] if recent else {}
    last12 = recent[-12:]
    pool = SHUFFLE_FAMILIES
    families = [f for f in pool if f not in used("layout", last6)] or [
        f for f in pool if f != last.get("layout")
    ]
    all_moods = list(dict.fromkeys(m for f in pool for m in LAYOUT_MOODS[f]))
    moods = [m for m in all_moods if m not in used("mood", last6)] or [
        m for m in all_moods if m != last.get("mood")
    ]
    pairs = {(d.get("layout"), d.get("mood")) for d in recent[-20:]}
    shapes_used = used("panel", last6)
    # Every family/colour pair allowed, best first: family unseen in the last
    # 12 looks, pair unused in the last 20, a panel shape still unused.
    options = [(f, m) for f in families for m in moods if m in LAYOUT_MOODS[f]]
    if not options:
        options = [(f, m) for f in families for m in LAYOUT_MOODS[f] if m != last.get("mood")]

    def score(option):
        f, m = option
        return (
            f not in used("layout", last12),
            (f, m) not in pairs,
            bool(set(FAMILY_RULES[f]["shapes"]) - shapes_used),
        )

    best = max(score(o) for o in options)
    family, mood = rng.choice([o for o in options if score(o) == best])
    design = {"layout": family, "mood": mood}
    design["panel"] = pick(allowed_values(design, "panel"), shapes_used, {last.get("panel")})
    for key in DIAL_ORDER:
        values = allowed_values(design, key)
        if key in ("ornament", "light", "form", "region"):
            design[key] = pick(values, used(key, last3), {last.get(key)})
        elif key == "accent":
            design[key] = pick(values, {last.get(key)})
        else:
            design[key] = rng.choice(values)
    design["seed"] = rng.randrange(1, 1_000_000)
    design = harmonise(design)
    if family in COMPOSITIONS:
        design["recipe"] = recipe(design)
    return design


def clean_design(design) -> dict | None:
    """A complete, valid design. Old 2.9.29-2.9.30 designs keep their layout;
    anything unknown or incompatible is repaired."""
    if not isinstance(design, dict):
        return None
    legacy = is_legacy(design)
    keys, defaults = (LEGACY_KEYS, LEGACY_DEFAULT) if legacy else (DESIGN_KEYS, DEFAULT_DESIGN)
    result = {}
    for key, values in keys.items():
        value = design.get(key)
        result[key] = value if value in values else defaults[key]
    if result["mood"] not in LAYOUT_MOODS[result["layout"]]:
        result["mood"] = LAYOUT_MOODS[result["layout"]][0]
    try:
        result["seed"] = int(design.get("seed") or 1)
    except (TypeError, ValueError):
        result["seed"] = 1
    if legacy:
        return result
    result = harmonise(result)
    if result["layout"] in COMPOSITIONS:
        result["recipe"] = recipe(result)
        # 2.9.42: ChatGPT's ornament layer, cleaned again on every load
        layer = sanitize_overlay(design.get("overlay"), overlay_zones(result))
        if layer:
            result["overlay"] = layer
    return result


# ---------------------------------------------------------------- moods


def mood_colors(mood: str) -> dict:
    """Colour roles for a mood. ``line`` is the ornament line colour,
    ``line2`` its highlight; text always sits on ``panel`` (white)."""
    if mood == "dawn":
        return {
            "sky_top": M,
            "sky_bottom": W,
            "sky_glow": W,
            "line": T,
            "line2": N,
            "line3": L,
            "art": N,
            "art2": T,
            "art_soft": L,
            "panel": W,
            "panel_edge": M,
            "head": N,
            "ink": D,
            "label": N,
            "badge": N,
            "badge_text": W,
            "dark": False,
        }
    if mood == "lagoon":
        return {
            "sky_top": T,
            "sky_bottom": D,
            "sky_glow": L,
            "line": W,
            "line2": L,
            "line3": M,
            "art": D,
            "art2": N,
            "art_soft": L,
            "panel": W,
            "panel_edge": M,
            "head": N,
            "ink": D,
            "label": N,
            "badge": D,
            "badge_text": W,
            "dark": True,
        }
    return {
        "sky_top": N,
        "sky_bottom": D,
        "sky_glow": T,
        "line": L,
        "line2": W,
        "line3": T,
        "art": D,
        "art2": N,
        "art_soft": L,
        "panel": W,
        "panel_edge": M,
        "head": N,
        "ink": D,
        "label": N,
        "badge": N,
        "badge_text": W,
        "dark": True,
    }


# ---------------------------------------------------------------- geometry


def _f(value: float) -> str:
    return f"{value:.1f}".rstrip("0").rstrip(".")


def star_points(cx, cy, r, n=8, inner=None, rot=-90.0) -> str:
    """A star polygon; the default is the eight-point star of two squares."""
    inner = inner if inner is not None else r * math.cos(math.pi / n) / math.cos(0) * 0.828
    pts = []
    for i in range(2 * n):
        a = math.radians(rot + 180.0 / n * i)
        rr = r if i % 2 == 0 else inner
        pts.append(f"{_f(cx + rr * math.cos(a))},{_f(cy + rr * math.sin(a))}")
    return " ".join(pts)


def star8(cx, cy, r) -> str:
    return star_points(cx, cy, r, 8, r * 0.7654)


def arch_path(left, right, bottom, spring, apex) -> str:
    """A pointed (ogee-shouldered) arch from ``bottom`` up to ``apex``."""
    cx = (left + right) / 2
    w = (right - left) / 2
    h = spring - apex
    return (
        f"M{_f(left)} {_f(bottom)} L{_f(left)} {_f(spring)} "
        f"C{_f(left)} {_f(spring - h * 0.62)} {_f(cx - w * 0.36)} {_f(apex + h * 0.28)} {_f(cx)} {_f(apex)} "
        f"C{_f(cx + w * 0.36)} {_f(apex + h * 0.28)} {_f(right)} {_f(spring - h * 0.62)} {_f(right)} {_f(spring)} "
        f"L{_f(right)} {_f(bottom)} Z"
    )


def round_arch_path(left, right, bottom, spring) -> str:
    r = (right - left) / 2
    return (
        f"M{_f(left)} {_f(bottom)} L{_f(left)} {_f(spring)} "
        f"A{_f(r)} {_f(r)} 0 0 1 {_f(right)} {_f(spring)} L{_f(right)} {_f(bottom)} Z"
    )


def dome_path(cx, base, w, h) -> str:
    """An onion dome sitting on ``base``."""
    return (
        f"M{_f(cx - w / 2)} {_f(base)} "
        f"C{_f(cx - w * 0.62)} {_f(base - h * 0.55)} {_f(cx - w * 0.14)} {_f(base - h * 0.72)} {_f(cx)} {_f(base - h)} "
        f"C{_f(cx + w * 0.14)} {_f(base - h * 0.72)} {_f(cx + w * 0.62)} {_f(base - h * 0.55)} {_f(cx + w / 2)} {_f(base)} Z"
    )


def finial(cx, top, size, fill) -> str:
    return (
        f'<line x1="{_f(cx)}" y1="{_f(top)}" x2="{_f(cx)}" y2="{_f(top - size * 1.6)}" '
        f'stroke="{fill}" stroke-width="{_f(max(1.5, size * 0.18))}"/>'
        f'<circle cx="{_f(cx)}" cy="{_f(top - size * 1.7)}" r="{_f(size * 0.32)}" fill="{fill}"/>'
    )


def minaret(cx, base, h, w, fill) -> str:
    shaft = f'<rect x="{_f(cx - w / 2)}" y="{_f(base - h)}" width="{_f(w)}" height="{_f(h)}" fill="{fill}"/>'
    balcony_y = base - h * 0.72
    balcony = (
        f'<rect x="{_f(cx - w * 0.85)}" y="{_f(balcony_y)}" width="{_f(w * 1.7)}" '
        f'height="{_f(w * 0.35)}" fill="{fill}"/>'
    )
    top_y = base - h
    cone = (
        f'<path d="M{_f(cx - w * 0.6)} {_f(top_y)} L{_f(cx)} {_f(top_y - w * 2.2)} '
        f'L{_f(cx + w * 0.6)} {_f(top_y)} Z" fill="{fill}"/>'
    )
    return shaft + balcony + cone + finial(cx, top_y - w * 2.2, w * 0.6, fill)


def masjid(cx, base, s, fill, window=None, variant=0) -> str:
    """A masjid silhouette: hall, drum and dome, side domes and minarets."""
    parts = []
    hall_w, hall_h = 300 * s, 90 * s
    parts.append(
        f'<rect x="{_f(cx - hall_w / 2)}" y="{_f(base - hall_h)}" width="{_f(hall_w)}" height="{_f(hall_h)}" fill="{fill}"/>'
    )
    drum_w, drum_h = 150 * s, 40 * s
    parts.append(
        f'<rect x="{_f(cx - drum_w / 2)}" y="{_f(base - hall_h - drum_h)}" width="{_f(drum_w)}" height="{_f(drum_h)}" fill="{fill}"/>'
    )
    dome_base = base - hall_h - drum_h
    parts.append(f'<path d="{dome_path(cx, dome_base + 2, 170 * s, 150 * s)}" fill="{fill}"/>')
    parts.append(finial(cx, dome_base - 150 * s, 9 * s, fill))
    if variant % 2 == 0:
        for side in (-1, 1):
            sx = cx + side * 105 * s
            parts.append(
                f'<path d="{dome_path(sx, base - hall_h + 2, 70 * s, 62 * s)}" fill="{fill}"/>'
            )
            parts.append(finial(sx, base - hall_h - 62 * s, 5 * s, fill))
    m_count = 2 if variant < 2 else 1
    positions = [-1, 1] if m_count == 2 else [1 if variant % 2 else -1]
    for side in positions:
        mx = cx + side * (hall_w / 2 + 26 * s)
        parts.append(minaret(mx, base, 260 * s, 22 * s, fill))
    if window:
        for k in range(-2, 3):
            wx = cx + k * 52 * s
            parts.append(
                f'<path d="{arch_path(wx - 14 * s, wx + 14 * s, base - 14 * s, base - 50 * s, base - 72 * s)}" fill="{window}"/>'
            )
    return "".join(parts)


def crescent(cx, cy, r, fill, uid, angle=-30) -> str:
    """A crescent moon (circle with an offset circle cut out by a mask)."""
    dx = r * 0.42 * math.cos(math.radians(angle))
    dy = r * 0.42 * math.sin(math.radians(angle))
    return (
        f'<mask id="cm{uid}"><rect x="{_f(cx - r - 2)}" y="{_f(cy - r - 2)}" width="{_f(2 * r + 4)}" height="{_f(2 * r + 4)}" fill="#FFFFFF"/>'
        f'<circle cx="{_f(cx + dx)}" cy="{_f(cy + dy)}" r="{_f(r * 0.86)}" fill="#000000"/></mask>'
        f'<circle cx="{_f(cx)}" cy="{_f(cy)}" r="{_f(r)}" fill="{fill}" mask="url(#cm{uid})"/>'
    )


def sparkles(rng, region, count, color, big_color=None) -> str:
    x0, y0, x1, y1 = region
    out = []
    for k in range(count):
        x = x0 + rng.random() * (x1 - x0)
        y = y0 + rng.random() * (y1 - y0)
        s = 1.2 + rng.random() * 2.4
        o = 0.35 + rng.random() * 0.6
        if k % 6 == 0:
            c = big_color or color
            out.append(
                f'<path d="M{_f(x)} {_f(y - s * 2.8)} L{_f(x + s * 0.5)} {_f(y - s * 0.5)} L{_f(x + s * 2.8)} {_f(y)} '
                f"L{_f(x + s * 0.5)} {_f(y + s * 0.5)} L{_f(x)} {_f(y + s * 2.8)} L{_f(x - s * 0.5)} {_f(y + s * 0.5)} "
                f'L{_f(x - s * 2.8)} {_f(y)} L{_f(x - s * 0.5)} {_f(y - s * 0.5)} Z" fill="{c}" opacity="{o:.2f}"/>'
            )
        else:
            out.append(
                f'<circle cx="{_f(x)}" cy="{_f(y)}" r="{_f(s * 0.5)}" fill="{color}" opacity="{o:.2f}"/>'
            )
    return "".join(out)


def lantern(
    kind: str, x: float, top: float, scale: float, line: str, glass: str, chain_top=-10
) -> str:
    """A hanging fanous drawn in line work, its hook at (x, top)."""
    g = f'stroke="{line}" fill="none" stroke-width="2.2" stroke-linejoin="round"'
    gf = f'stroke="{line}" stroke-width="2.2" stroke-linejoin="round" fill="url(#glass)"'
    if kind == "A":
        body = (
            f'<circle cx="40" cy="6" r="6" {g}/>'
            f'<path d="M30 12 L50 12 L57 27 L23 27 Z" {gf}/>'
            f'<path d="M23 27 L57 27 L68 72 L57 122 L23 122 L12 72 Z" {gf}/>'
            f'<path d="M40 27 L40 122 M12 72 L68 72 M23 27 L33 72 L23 122 M57 27 L47 72 L57 122" {g} stroke-width="1.2"/>'
            f'<path d="M23 122 L57 122 L48 137 L32 137 Z" {gf}/>'
            f'<path d="M40 137 L40 152" stroke="{line}" stroke-width="2.2"/><circle cx="40" cy="157" r="4.5" fill="{line}"/>'
        )
    elif kind == "B":
        body = (
            f'<circle cx="40" cy="6" r="6" {g}/>'
            f'<path d="M40 12 L40 22" stroke="{line}" stroke-width="2.2"/>'
            f'<path d="M22 40 Q40 10 58 40 Z" {gf}/>'
            f'<circle cx="40" cy="78" r="36" {gf}/>'
            f'<path d="M40 42 L40 114 M4 78 L76 78 M15 53 L65 103 M65 53 L15 103" {g} stroke-width="1"/>'
            f'<polygon points="{star8(40, 78, 20)}" {g} stroke-width="1.2"/>'
            f'<path d="M30 113 L50 113 L44 126 L36 126 Z" {gf}/>'
            f'<path d="M40 126 L40 140" stroke="{line}" stroke-width="2.2"/><path d="M40 140 L35 150 L40 160 L45 150 Z" fill="{line}"/>'
        )
    else:
        body = (
            f'<circle cx="40" cy="6" r="6" {g}/>'
            f'<path d="M40 12 L40 18" stroke="{line}" stroke-width="2.2"/>'
            f'<path d="M28 18 L52 18 L52 30 L28 30 Z" {gf}/>'
            f'<path d="M28 30 L52 30 L60 102 L40 136 L20 102 Z" {gf}/>'
            f'<path d="M40 30 L40 136 M20 102 L60 102 M24 66 L56 66" {g} stroke-width="1.1"/>'
            f'<path d="M30 44 Q40 34 50 44 L50 60 L30 60 Z" {g} stroke-width="1.1"/>'
            f'<path d="M40 136 L40 150" stroke="{line}" stroke-width="2.2"/><circle cx="40" cy="155" r="4" fill="{line}"/>'
        )
    chain = (
        f'<line x1="{_f(x)}" y1="{_f(chain_top)}" x2="{_f(x)}" y2="{_f(top)}" stroke="{line}" '
        f'stroke-width="1.4" stroke-dasharray="5 3" opacity=".8"/>'
    )
    glow = f'<circle cx="{_f(x)}" cy="{_f(top + 80 * scale)}" r="{_f(120 * scale)}" fill="url(#glow)"/>'
    return (
        chain
        + glow
        + f'<g transform="translate({_f(x - 40 * scale)} {_f(top)}) scale({scale:.3f})">{body}</g>'
    )


def rosette(cx, cy, r, petals, line, fill, width=1.6, rot=0.0) -> str:
    """A tazhib-style rosette: petals around an eight-point star."""
    out = []
    for k in range(petals):
        a = rot + 360.0 / petals * k
        out.append(
            f'<ellipse cx="{_f(cx)}" cy="{_f(cy - r * 0.55)}" rx="{_f(r * 0.17)}" ry="{_f(r * 0.42)}" '
            f'transform="rotate({_f(a)} {_f(cx)} {_f(cy)})" fill="{fill}" stroke="{line}" stroke-width="{width}"/>'
        )
    out.append(
        f'<circle cx="{_f(cx)}" cy="{_f(cy)}" r="{_f(r * 0.34)}" fill="{fill}" stroke="{line}" stroke-width="{width}"/>'
    )
    out.append(f'<polygon points="{star8(cx, cy, r * 0.3)}" fill="{line}"/>')
    return "".join(out)


# ---------------------------------------------------------------- shared defs


def defs(design: dict, c: dict) -> str:
    """Gradients, patterns and filters every slide refers to by id."""
    line, line2, line3 = c["line"], c["line2"], c["line3"]
    grain = (
        '<filter id="grain" x="0" y="0" width="100%" height="100%">'
        '<feTurbulence type="fractalNoise" baseFrequency=".85" numOctaves="2" seed="5" result="n"/>'
        '<feColorMatrix in="n" type="matrix" values="0 0 0 0 .055  0 0 0 0 .227  0 0 0 0 .314  0 0 0 .08 0"/>'
        '<feComposite in2="SourceGraphic" operator="in"/></filter>'
    )
    tile = 120
    girih = (
        "".join(
            f'<polygon points="{star8(x, y, 38)}" fill="none" stroke="{line}" stroke-width="1"/>'
            for x, y in ((60, 60), (0, 0), (tile, 0), (0, tile), (tile, tile))
        )
        + f'<path d="M60 22 L60 0 M60 98 L60 120 M22 60 L0 60 M98 60 L120 60" stroke="{line}" stroke-width="1"/>'
    )
    lattice = (
        f'<path d="M0 0 L48 48 M48 0 L0 48" stroke="{line}" stroke-width="1.2"/>'
        f'<circle cx="24" cy="24" r="6" fill="none" stroke="{line}" stroke-width="1.2"/>'
        f'<circle cx="0" cy="0" r="6" fill="none" stroke="{line}" stroke-width="1.2"/>'
        f'<circle cx="48" cy="0" r="6" fill="none" stroke="{line}" stroke-width="1.2"/>'
        f'<circle cx="0" cy="48" r="6" fill="none" stroke="{line}" stroke-width="1.2"/>'
        f'<circle cx="48" cy="48" r="6" fill="none" stroke="{line}" stroke-width="1.2"/>'
    )
    linen = f'<path d="M0 2 H6 M2 0 V6" stroke="{N}" stroke-width=".5" opacity=".18"/>'
    return f"""
<svg width="0" height="0" style="position:absolute">
 <defs>
  <linearGradient id="sheen" x1="0" y1="0" x2="1" y2="1">
   <stop offset="0" stop-color="{line2}"/><stop offset=".35" stop-color="{line}"/>
   <stop offset=".6" stop-color="{line3}"/><stop offset=".85" stop-color="{line}"/>
   <stop offset="1" stop-color="{line2}"/>
  </linearGradient>
  <linearGradient id="sheenU" gradientUnits="userSpaceOnUse" x1="0" y1="0" x2="1080" y2="1080">
   <stop offset="0" stop-color="{line2}"/><stop offset=".35" stop-color="{line}"/>
   <stop offset=".6" stop-color="{line3}"/><stop offset=".85" stop-color="{line}"/>
   <stop offset="1" stop-color="{line2}"/>
  </linearGradient>
  <radialGradient id="sky" cx=".5" cy=".42" r=".78">
   <stop offset="0" stop-color="{c["sky_top"]}"/><stop offset="1" stop-color="{c["sky_bottom"]}"/>
  </radialGradient>
  <linearGradient id="skyV" x1="0" y1="0" x2="0" y2="1">
   <stop offset="0" stop-color="{c["sky_top"]}"/><stop offset="1" stop-color="{c["sky_bottom"]}"/>
  </linearGradient>
  <radialGradient id="glow">
   <stop offset="0" stop-color="{c["sky_glow"]}" stop-opacity=".45"/>
   <stop offset=".5" stop-color="{c["sky_glow"]}" stop-opacity=".12"/>
   <stop offset="1" stop-color="{c["sky_glow"]}" stop-opacity="0"/>
  </radialGradient>
  <radialGradient id="glass" cx=".5" cy=".55" r=".6">
   <stop offset="0" stop-color="{W}"/><stop offset=".55" stop-color="{L}"/><stop offset="1" stop-color="{T}"/>
  </radialGradient>
  <radialGradient id="panelLight" cx=".5" cy=".3" r=".85">
   <stop offset="0" stop-color="{W}"/><stop offset=".75" stop-color="{W}"/><stop offset="1" stop-color="{M}"/>
  </radialGradient>
  <pattern id="girih" width="{tile}" height="{tile}" patternUnits="userSpaceOnUse">{girih}</pattern>
  <pattern id="lattice" width="48" height="48" patternUnits="userSpaceOnUse">{lattice}</pattern>
  <pattern id="linen" width="6" height="6" patternUnits="userSpaceOnUse">{linen}</pattern>
  {grain}
  <filter id="shadow" x="-15%" y="-15%" width="130%" height="135%">
   <feDropShadow dx="0" dy="12" stdDeviation="14" flood-color="{D}" flood-opacity=".38"/>
  </filter>
  <filter id="soft" x="-15%" y="-15%" width="130%" height="135%">
   <feDropShadow dx="0" dy="6" stdDeviation="7" flood-color="{D}" flood-opacity=".30"/>
  </filter>
 </defs>
</svg>"""


def texture_over(design: dict, shape: str) -> str:
    """The chosen texture laid over a panel ``shape`` (an SVG path d)."""
    kind = design["texture"]
    if kind == "grain":
        return f'<path d="{shape}" fill="#FFFFFF" filter="url(#grain)"/>'
    if kind == "linen":
        return f'<path d="{shape}" fill="url(#linen)"/>'
    if kind == "glow":
        return f'<path d="{shape}" fill="url(#panelLight)"/>'
    return ""


def backdrop(design: dict, c: dict, opacity=0.09) -> str:
    kind = design["backdrop"]
    if kind == "stars":
        return ""
    return f'<rect width="{SIZE}" height="{SIZE}" fill="url(#{kind})" opacity="{opacity:.2f}"/>'


def rect_path(x0, y0, x1, y1) -> str:
    return f"M{x0} {y0} H{x1} V{y1} H{x0} Z"


# ---------------------------------------------------------------- layouts
#
# Each layout returns its fixed frame and a function drawing the art of
# slide ``i`` (0 = cover). The frame keys:
#   text:  (x, y, w, h) of the point text box; cover: the cover's box
#   align: "center" or "left"
#   number: (cx, cy, kind, size) where the point number is drawn
#   logo:  (x, y, size, plate) plate = "round", "plate" or "none"
#   arrow: (x, y) centre of the swipe cue; counter: (x, y, anchor)
#   wordmark: (x, y, anchor) or None; foot: colour of footer text


def _foot(c, dark_behind: bool) -> str:
    return L if dark_behind else N


def layout_mihrab(design, c):
    frame = {
        "text": (270, 418, 540, 470),
        "cover": (262, 400, 556, 500),
        "align": "center",
        "number": (540, 327, "star", 82),
        "logo": (540, 140, 108, "round"),
        "arrow": (983, 968),
        "counter": (950, 968, "end"),
        "wordmark": (80, 968, "start"),
        "foot": _foot(c, c["dark"]),
    }
    panel = arch_path(200, 880, 920, 470, 175)
    inner = arch_path(214, 866, 906, 474, 200)
    outer = arch_path(184, 896, 936, 466, 152)
    seats = [
        [(118, 250, "A", 1.15), (962, 330, "B", 1.0), (1010, 520, "C", 0.7)],
        [(112, 300, "B", 1.0), (968, 230, "A", 1.1)],
        [(128, 210, "C", 1.0), (70, 470, "A", 0.7), (960, 320, "C", 1.05)],
        [(115, 340, "A", 1.05), (965, 250, "B", 0.95), (1012, 560, "A", 0.62)],
        [(120, 240, "B", 1.05), (962, 380, "C", 0.95)],
        [(110, 320, "C", 1.05), (972, 220, "A", 1.1), (1010, 610, "B", 0.6)],
        [(122, 230, "A", 1.0), (72, 520, "B", 0.62), (960, 300, "B", 1.05)],
        [(116, 360, "B", 0.95), (966, 240, "C", 1.05)],
        [(124, 260, "C", 1.0), (962, 340, "A", 1.05), (1008, 600, "C", 0.6)],
        [(114, 280, "A", 1.1), (70, 560, "C", 0.6), (966, 230, "B", 1.0)],
        [(120, 230, "B", 1.05), (962, 290, "A", 1.05), (1012, 540, "B", 0.62)],
    ]

    def art(i, rng):
        lamps = "".join(lantern(k, x, y, s, c["line"], "") for x, y, k, s in seats[i % len(seats)])
        sky = sparkles(rng, (20, 30, 175, 930), 13, c["line2"]) + sparkles(
            rng, (905, 30, 1060, 930), 13, c["line2"]
        )
        return (
            '<rect width="1080" height="1080" fill="url(#sky)"/>'
            + backdrop(design, c)
            + sky
            + lamps
            + f'<path d="{outer}" fill="none" stroke="url(#sheenU)" stroke-width="1.2" opacity=".8"/>'
            + f'<path d="{panel}" fill="{c["panel"]}" filter="url(#shadow)"/>'
            + texture_over(design, panel)
            + f'<path d="{panel}" fill="none" stroke="url(#sheenU)" stroke-width="3.2"/>'
            + f'<path d="{inner}" fill="none" stroke="url(#sheenU)" stroke-width="1.1"/>'
        )

    return frame, art


def layout_manuscript(design, c):
    band = N if c["dark"] or design["mood"] == "dawn" else D
    outer_bg = D if design["mood"] == "night" else (M if design["mood"] == "dawn" else T)
    frame = {
        "text": (210, 330, 660, 520),
        "cover": (210, 290, 660, 580),
        "align": "center",
        "number": (540, 258, "lobe", 56),
        "logo": (540, 118, 92, "lozenge"),
        "arrow": (853, 885),
        "counter": (210, 885, "start"),
        "wordmark": (540, 990, "middle"),
        "foot": N,
        "wordmark_color": L,
    }
    page = rect_path(150, 150, 930, 930)

    def band_motif():
        out = []
        for k in range(12):
            t = 180 + k * 65
            for x, y in ((t, 100), (t, 980), (100, t), (980, t)):
                if (y == 100 and 380 < x < 700) or (y == 980 and 300 < x < 780):
                    continue
                out.append(
                    f'<polygon points="{star8(x, y, 17)}" fill="none" stroke="url(#sheenU)" stroke-width="1.4"/>'
                )
                out.append(f'<circle cx="{x}" cy="{y}" r="3" fill="{L}"/>')
        return "".join(out)

    motif = band_motif()

    def art(i, rng):
        petals = [8, 12, 16, 10, 12, 8, 16, 12, 10, 8, 12][i % 11]
        rot = (i * 11.25) % 45
        corners = "".join(
            rosette(x, y, 46, petals, L, band, 1.4, rot)
            for x, y in ((100, 100), (980, 100), (100, 980), (980, 980))
        )
        # Quarter-rosette fills in the page corners (one variant per carousel).
        inner_corners = []
        tint = rgba(T, 0.22)
        for k, (x, y) in enumerate(((150, 150), (930, 150), (150, 930), (930, 930))):
            inner_corners.append(
                f'<g clip-path="url(#pageclip)">{rosette(x, y, 90 + (i % 3) * 10, petals, tint, "none", 1.2, rot + k * 7)}</g>'
            )
        return (
            f'<rect width="1080" height="1080" fill="{outer_bg}"/>'
            + f'<rect x="50" y="50" width="980" height="980" fill="{band}"/>'
            + '<rect x="58" y="58" width="964" height="964" fill="none" stroke="url(#sheenU)" stroke-width="1.6"/>'
            + motif
            + corners
            + f'<clipPath id="pageclip"><path d="{page}"/></clipPath>'
            + f'<path d="{page}" fill="{W}"/>'
            + texture_over(design, page)
            + "".join(inner_corners)
            + '<rect x="150" y="150" width="780" height="780" fill="none" stroke="url(#sheenU)" stroke-width="3"/>'
            + f'<rect x="168" y="168" width="744" height="744" fill="none" stroke="{T}" stroke-width="1" opacity=".8"/>'
        )

    return frame, art


def layout_papercut(design, c):
    mood = design["mood"]
    layers = {"night": [T, L, M, W], "dawn": [N, T, L, W], "lagoon": [D, N, L, W]}[mood]
    hills = {
        "night": [rgba(T, 0.45), N, D],
        "dawn": [rgba(T, 0.35), T, N],
        "lagoon": [rgba(L, 0.35), N, D],
    }[mood]
    frame = {
        "text": (300, 440, 480, 400),
        "cover": (296, 440, 488, 420),
        "align": "center",
        "number": (540, 365, "coin", 56),
        "logo": (540, 112, 96, "round"),
        "arrow": (983, 980),
        "counter": (950, 980, "end"),
        "wordmark": (80, 980, "start"),
        "foot": L if mood != "dawn" else W,
    }
    arches = []
    for k, colour in enumerate(layers):
        inset = 24 * k
        arches.append(
            (
                arch_path(
                    190 + inset,
                    890 - inset,
                    920 - inset * 0.4,
                    470 + inset * 0.2,
                    200 + inset * 1.25,
                ),
                colour,
            )
        )

    def skyline(i, rng, y, colour, scale, shift):
        out = [
            f'<path d="M0 1080 L0 {y} Q270 {y - 40} 540 {y} T1080 {y} L1080 1080 Z" fill="{colour}" filter="url(#soft)"/>'
        ]
        xs = [(90 + shift + 230 * k) % 1180 - 50 for k in range(5)]
        for k, x in enumerate(xs):
            if (k + i) % 3 == 0:
                out.append(minaret(x, y + 10, 170 * scale, 16 * scale, colour))
            else:
                out.append(
                    f'<path d="{dome_path(x, y + 12, 120 * scale, 104 * scale)}" fill="{colour}"/>'
                )
                out.append(finial(x, y + 12 - 104 * scale, 6 * scale, colour))
        return "".join(out)

    def art(i, rng):
        moon_x = [150, 930, 210, 880, 120, 960, 180, 900, 140, 940, 170][i % 11]
        moon_y = [210, 260, 300, 200, 280, 230, 190, 300, 250, 210, 270][i % 11]
        hills_svg = (
            skyline(i, rng, 740, hills[0], 0.9, 40 * i)
            + skyline(i + 1, rng, 830, hills[1], 1.0, 70 * i + 110)
            + skyline(i + 2, rng, 930, hills[2], 0.8, 50 * i + 30)
        )
        stack = "".join(f'<path d="{d}" fill="{col}" filter="url(#soft)"/>' for d, col in arches)
        inner_shape = arches[-1][0]
        return (
            '<rect width="1080" height="1080" fill="url(#skyV)"/>'
            + backdrop(design, c, 0.06)
            + sparkles(rng, (30, 30, 1050, 640), 30, c["line2"])
            + crescent(moon_x, moon_y, 34, c["line2"] if c["dark"] else T, f"p{i}")
            + hills_svg
            + stack
            + texture_over(design, inner_shape)
        )

    return frame, art


def layout_tiles(design, c):
    mood = design["mood"]
    fills = {"night": (D, N), "dawn": (W, M), "lagoon": (N, D)}[mood]
    stroke = {"night": rgba(L, 0.42), "dawn": rgba(T, 0.6), "lagoon": rgba(L, 0.45)}[mood]
    accent = {"night": rgba(T, 0.35), "dawn": rgba(L, 0.7), "lagoon": rgba(T, 0.45)}[mood]
    frame = {
        "text": (215, 345, 650, 495),
        "cover": (215, 320, 650, 540),
        "align": "center",
        "number": (135, 270, "star", 66),
        "logo": (540, 135, 104, "tile"),
        "arrow": (853, 895),
        "counter": (215, 895, "start"),
        "wordmark": None,
        "foot": N,
    }
    panel = rect_path(135, 270, 945, 945)
    size = 135

    def tile(kind, x, y, f):
        cx, cy = x + size / 2, y + size / 2
        base = f'<rect x="{x}" y="{y}" width="{size}" height="{size}" fill="{f}"/>'
        if kind == 0:
            return (
                base
                + f'<polygon points="{star8(cx, cy, 52)}" fill="none" stroke="{stroke}" stroke-width="1.6"/>'
                + f'<circle cx="{cx}" cy="{cy}" r="14" fill="{accent}"/>'
            )
        if kind == 1:
            return base + "".join(
                f'<circle cx="{_f(cx + dx)}" cy="{_f(cy + dy)}" r="30" fill="none" stroke="{stroke}" stroke-width="1.5"/>'
                for dx, dy in ((-22, 0), (22, 0), (0, -22), (0, 22))
            )
        if kind == 2:
            return base + rosette(cx, cy, 54, 8, stroke, "none", 1.4)
        if kind == 3:
            return (
                base
                + f'<rect x="{x + 30}" y="{y + 30}" width="{size - 60}" height="{size - 60}" transform="rotate(45 {cx} {cy})" fill="{accent}" stroke="{stroke}" stroke-width="1.4"/>'
                + f'<path d="M{x} {y} L{x + size} {y + size} M{x + size} {y} L{x} {y + size}" stroke="{stroke}" stroke-width="1"/>'
            )
        return (
            base
            + f'<polygon points="{star_points(cx, cy, 58, 12, 40)}" fill="none" stroke="{stroke}" stroke-width="1.4"/>'
        )

    def art(i, rng):
        out = []
        order = list(range(5))
        local = random.Random(design["seed"] * 31 + i)
        for r in range(8):
            for col in range(8):
                kind = local.choice(order)
                out.append(tile(kind, col * size, r * size, fills[(r + col) % 2]))
        return (
            "".join(out)
            + f'<path d="{panel}" fill="{W}" filter="url(#shadow)"/>'
            + texture_over(design, panel)
            + '<rect x="135" y="270" width="810" height="675" fill="none" stroke="url(#sheenU)" stroke-width="3"/>'
            + f'<rect x="151" y="286" width="778" height="643" fill="none" stroke="{L}" stroke-width="1"/>'
        )

    return frame, art


def layout_cartouche(design, c):
    frame = {
        "text": (220, 410, 640, 420),
        "cover": (214, 380, 652, 470),
        "align": "center",
        "number": (540, 318, "star", 70),
        "logo": (540, 135, 104, "round"),
        "arrow": (983, 1000 - 32),
        "counter": (950, 968, "end"),
        "wordmark": (80, 968, "start"),
        "foot": L,
    }
    r = 46
    x0, y0, x1, y1 = 150, 318, 930, 880
    shape = (
        f"M{x0 + r} {y0} H{x1 - r} A{r} {r} 0 0 0 {x1} {y0 + r} V{y1 - r} A{r} {r} 0 0 0 {x1 - r} {y1} "
        f"H{x0 + r} A{r} {r} 0 0 0 {x0} {y1 - r} V{y0 + r} A{r} {r} 0 0 0 {x0 + r} {y0} Z"
    )
    ri = 30
    a0, b0, a1, b1 = x0 + 14, y0 + 14, x1 - 14, y1 - 14
    inner = (
        f"M{a0 + ri} {b0} H{a1 - ri} A{ri} {ri} 0 0 0 {a1} {b0 + ri} V{b1 - ri} A{ri} {ri} 0 0 0 {a1 - ri} {b1} "
        f"H{a0 + ri} A{ri} {ri} 0 0 0 {a0} {b1 - ri} V{b0 + ri} A{ri} {ri} 0 0 0 {a0 + ri} {b0} Z"
    )

    def art(i, rng):
        arcade_fill = D
        arcade = [f'<rect x="0" y="720" width="1080" height="360" fill="{arcade_fill}"/>']
        for k in range(7):
            x = 20 + k * 160
            arcade.append(
                f'<path d="{arch_path(x + 22, x + 138, 1080, 860, 760)}" fill="url(#skyV)" opacity=".55"/>'
            )
        side = 1 if i % 2 else -1
        dome = f'<path d="{dome_path(540 + side * 300, 724, 300, 250)}" fill="{N}"/>' + finial(
            540 + side * 300, 474, 12, N
        )
        mins = minaret(540 - side * 380, 724, 330, 26, N)
        # Lanterns hang from the top in the side margins (one set per carousel).
        drops = [(200, 330), (300, 230), (250, 380), (180, 290), (330, 210), (230, 350)]
        left_drop, right_drop = drops[i % len(drops)], drops[(i + 3) % len(drops)]
        lamps = (
            lantern("ABC"[i % 3], 78, left_drop[0], 0.85, c["line"], "")
            + lantern("ABC"[(i + 1) % 3], 1002, right_drop[0], 0.85, c["line"], "")
            + (
                lantern("ABC"[(i + 2) % 3], 1030, right_drop[1] + 260, 0.5, c["line"], "")
                if i % 2
                else ""
            )
        )
        moon_x = 860 - (i * 61) % 640
        return (
            '<rect width="1080" height="1080" fill="url(#skyV)"/>'
            + backdrop(design, c, 0.07)
            + sparkles(rng, (20, 20, 1060, 700), 36, c["line2"])
            + crescent(
                moon_x if abs(moon_x - 540) > 140 else moon_x + 300, 220, 30, c["line2"], f"c{i}"
            )
            + dome
            + mins
            + "".join(arcade)
            + lamps
            + f'<path d="{shape}" fill="{W}" filter="url(#shadow)"/>'
            + texture_over(design, shape)
            + f'<path d="{shape}" fill="none" stroke="url(#sheenU)" stroke-width="3"/>'
            + f'<path d="{inner}" fill="none" stroke="{L}" stroke-width="1.2"/>'
        )

    return frame, art


LAYOUT_BUILDERS = {
    "mihrab": layout_mihrab,
    "manuscript": layout_manuscript,
    "papercut": layout_papercut,
    "tiles": layout_tiles,
    "cartouche": layout_cartouche,
}


# ---------------------------------------------------------------- overlays


def number_svg(frame, c, design, number: int | None) -> str:
    """The number badge at the frame's fixed spot. ``None`` on the cover draws
    the badge with an ornament instead of a number."""
    cx, cy, kind, size = frame["number"]
    label = f"{number:02d}" if number else ""
    fonts = FONT_PAIRS[design["fonts"]]
    text = ""
    if kind == "star":
        shape = (
            f'<polygon points="{star8(cx, cy, size)}" fill="{c["badge"]}" stroke="url(#sheen)" stroke-width="3"/>'
            f'<polygon points="{star8(cx, cy, size * 0.87)}" fill="none" stroke="{L}" stroke-width="1" opacity=".85"/>'
        )
        fs = size * 0.78
    elif kind == "coin":
        shape = (
            f'<circle cx="{cx}" cy="{cy}" r="{size}" fill="{c["badge"]}" filter="url(#soft)"/>'
            f'<circle cx="{cx}" cy="{cy}" r="{size - 8}" fill="none" stroke="{L}" stroke-width="1.4"/>'
        )
        fs = size * 0.9
    else:  # lobe: a cartouche with round ends
        w, h = size * 1.9, size * 0.95
        shape = (
            f'<rect x="{cx - w}" y="{cy - h}" width="{2 * w}" height="{2 * h}" rx="{h}" fill="{c["badge"]}"/>'
            f'<rect x="{cx - w + 7}" y="{cy - h + 7}" width="{2 * w - 14}" height="{2 * h - 14}" rx="{h - 7}" fill="none" stroke="{L}" stroke-width="1.2"/>'
            f'<polygon points="{star8(cx - w - 4, cy, 12)}" fill="{L}"/><polygon points="{star8(cx + w + 4, cy, 12)}" fill="{L}"/>'
        )
        fs = size * 1.05
    if number is None:
        text = f'<polygon points="{star8(cx, cy, size * 0.36)}" fill="{L}"/><circle cx="{cx}" cy="{cy}" r="{size * 0.12}" fill="{c["badge"]}"/>'
    else:
        text = f'<text class="num" x="{cx}" y="{cy}" font-size="{fs:.0f}" fill="{c["badge_text"]}">{label}</text>'
    return shape + text


def logo_html(frame, logo_url: str) -> str:
    x, y, size, plate = frame["logo"]
    img = f'<img src="{logo_url}" alt="Muslim Wellness Network" style="width:{size * 0.72:.0f}px;height:{size * 0.72:.0f}px">'
    if plate == "round":
        return (
            f'<div class="logo round" style="left:{x - size / 2:.0f}px;top:{y - size / 2:.0f}px;'
            f'width:{size}px;height:{size}px">{img}</div>'
        )
    if plate == "lozenge":
        return (
            f'<div class="logo lozenge" style="left:{x - size * 1.3:.0f}px;top:{y - size / 2:.0f}px;'
            f'width:{size * 2.6:.0f}px;height:{size}px">{img}</div>'
        )
    if plate == "tile":
        return (
            f'<div class="logo tile" style="left:{x - size * 1.6:.0f}px;top:{y - size * 0.62:.0f}px;'
            f'width:{size * 3.2:.0f}px;height:{size * 1.24:.0f}px">{img}'
            f'<span class="lw">MUSLIM<br>WELLNESS<br>NETWORK</span></div>'
        )
    # plate / inline: logo with the wordmark beside it
    cls = "logo plate" if plate == "plate" else "logo inline"
    return (
        f'<div class="{cls}" style="left:{x}px;top:{y}px;height:{size}px">'
        f'<img src="{logo_url}" alt="Muslim Wellness Network" style="width:{size * 0.82:.0f}px;height:{size * 0.82:.0f}px">'
        f'<span class="lw">MUSLIM<br>WELLNESS<br>NETWORK</span></div>'
    )


def swipe_svg(kind: str, x: float, y: float, color: str) -> str:
    if kind == "chevrons":
        return "".join(
            f'<path d="M{x + dx - 8} {y - 12} L{x + dx + 4} {y} L{x + dx - 8} {y + 12}" fill="none" stroke="{color}" stroke-width="3" stroke-linecap="round" stroke-linejoin="round"/>'
            for dx in (-6, 8)
        )
    if kind == "circle":
        return (
            f'<circle cx="{x}" cy="{y}" r="17" fill="none" stroke="{color}" stroke-width="2"/>'
            f'<path d="M{x - 8} {y} H{x + 7} M{x + 1} {y - 6} L{x + 7} {y} L{x + 1} {y + 6}" fill="none" stroke="{color}" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"/>'
        )
    return f'<path d="M{x - 17} {y} H{x + 15} M{x + 8} {y - 7} L{x + 16} {y} L{x + 8} {y + 7}" fill="none" stroke="{color}" stroke-width="2.2"/>'


# ---------------------------------------------------------------- page


CSS = """
html, body { margin: 0; padding: 0; background: #0E3A50; }
.slide { position: relative; width: 1080px; height: 1080px; overflow: hidden; }
.slide > svg { position: absolute; left: 0; top: 0; }
.logo { position: absolute; display: flex; align-items: center; justify-content: center; box-sizing: border-box; }
.logo img { display: block; object-fit: contain; mix-blend-mode: multiply; }
.logo.round { border-radius: 50%; background: #FFFFFF;
  box-shadow: 0 0 0 3px #52A7B2, 0 0 0 8px rgba(255,255,255,.0), 0 6px 16px rgba(14,58,80,.35); }
.logo.lozenge { border-radius: 60px; background: #FFFFFF; box-shadow: 0 0 0 3px #A8D3D9, 0 6px 14px rgba(14,58,80,.3); }
.logo.tile { background: #FFFFFF; gap: 14px; box-shadow: 0 0 0 3px #A8D3D9, 0 8px 18px rgba(14,58,80,.35); }
.logo.plate { background: #FFFFFF; border-radius: 14px; padding: 0 22px 0 14px; gap: 12px;
  box-shadow: 0 6px 16px rgba(14,58,80,.3); }
.logo.inline { gap: 14px; }
.lw { font: 700 15px/1.15 'Segoe UI', sans-serif; letter-spacing: .16em; color: #1A5C7A; text-align: left; }
.tbox { position: absolute; display: flex; flex-direction: column; box-sizing: border-box; }
.tbox .inner { display: flex; flex-direction: column; width: 100%; flex-shrink: 0; }
.tbox.center .inner { align-items: center; text-align: center; }
.tbox.left .inner { align-items: flex-start; text-align: left; }
.title { margin: 0; line-height: 1.08; text-wrap: balance; font-size: var(--ts); }
.body { margin: 0; line-height: 1.42; text-wrap: pretty; font-size: var(--bs); }
.label { font: 700 19px/1.2 'Segoe UI', sans-serif; letter-spacing: .3em; text-transform: uppercase; margin-bottom: 18px; }
.subtitle { margin: 0; line-height: 1.2; text-wrap: balance; font-size: var(--ss); }
.rule { margin: 20px 0; display: block; }
.foot { position: absolute; font: 600 19px/1 'Segoe UI', sans-serif; letter-spacing: .14em; white-space: nowrap; }
.wm { position: absolute; font: 700 15px/1 'Segoe UI', sans-serif; letter-spacing: .28em; white-space: nowrap; }
text.num { font-variant-numeric: lining-nums tabular-nums; font-feature-settings: "lnum" 1, "tnum" 1; }
"""

FIT_JS = """
(function () {
  function measure(el) {
    const cs = getComputedStyle(el);
    const ctx = document.createElement('canvas').getContext('2d');
    ctx.font = cs.fontStyle + ' ' + cs.fontWeight + ' ' + el.getAttribute('font-size') + 'px ' + cs.fontFamily;
    return ctx.measureText(el.textContent);
  }
  function centreNumbers() {
    document.querySelectorAll('text.num').forEach(function (el) {
      const m = measure(el);
      const x = parseFloat(el.getAttribute('x')), y = parseFloat(el.getAttribute('y'));
      const asc = m.actualBoundingBoxAscent, desc = m.actualBoundingBoxDescent;
      el.setAttribute('y', (y + (asc - desc) / 2).toFixed(1));
      if (el.dataset.align === 'start') {
        el.setAttribute('x', (x + m.actualBoundingBoxLeft).toFixed(1));
        el.setAttribute('y', (y + asc).toFixed(1));
      } else {
        el.setAttribute('text-anchor', 'start');
        const ink = m.actualBoundingBoxLeft + m.actualBoundingBoxRight;
        el.setAttribute('x', (x - ink / 2 + m.actualBoundingBoxLeft).toFixed(1));
      }
    });
  }
  function fits(boxes) {
    return boxes.every(function (b) { return b.querySelector('.inner').scrollHeight <= b.clientHeight + 0.5
      && b.querySelector('.inner').scrollWidth <= b.clientWidth + 0.5; });
  }
  function fit() {
    const root = document.documentElement;
    const points = Array.from(document.querySelectorAll('.point .tbox'));
    let ts = TMAX, bs = BMAX;
    for (let step = 0; step < 40; step++) {
      root.style.setProperty('--ts', ts + 'px');
      root.style.setProperty('--bs', bs + 'px');
      if (fits(points)) break;
      if (step % 2 === 0 && bs > BMIN) bs -= 1; else if (ts > TMIN) ts -= 2; else if (bs > BMIN) bs -= 1; else break;
    }
    // Each slide's text block is centred in its panel (2.9.30): same sizes and
    // gaps on every slide, the block always in the middle.
    points.forEach(function (b) {
      b.style.paddingTop = Math.max(0, (b.clientHeight - b.querySelector('.inner').scrollHeight) / 2) + 'px';
    });
    const cover = document.querySelector('.cover .tbox');
    if (cover) {
      const inner = cover.querySelector('.inner');
      let cs = CMAX, ss = 40;
      for (let step = 0; step < 40; step++) {
        cover.style.setProperty('--ts', cs + 'px');
        cover.style.setProperty('--ss', ss + 'px');
        if (inner.scrollHeight <= cover.clientHeight && inner.scrollWidth <= cover.clientWidth) break;
        if (cs > 44) cs -= 3; else if (ss > 26) ss -= 2; else break;
      }
      cover.style.paddingTop = Math.max(0, (cover.clientHeight - inner.scrollHeight) / 2) + 'px';
    }
    centreNumbers();
    // 2.9.31: say whether everything fitted, for the tests (data-fit).
    const coverOk = !cover || (cover.querySelector('.inner').scrollHeight <= cover.clientHeight + 0.5
      && cover.querySelector('.inner').scrollWidth <= cover.clientWidth + 0.5);
    points.forEach(function (b) { b.style.paddingTop = '0px'; });
    const pointsOk = fits(points);
    points.forEach(function (b) {
      b.style.paddingTop = Math.max(0, (b.clientHeight - b.querySelector('.inner').scrollHeight) / 2) + 'px';
    });
    document.body.setAttribute('data-fit', pointsOk && coverOk ? 'ok' : 'overflow');
    document.body.setAttribute('data-sizes', ts + '/' + bs);
    document.body.setAttribute('data-ready', '1');
  }
  if (document.fonts && document.fonts.ready) document.fonts.ready.then(fit); else window.addEventListener('load', fit);
})();
"""


def rule_svg(align: str, color: str) -> str:
    if align == "left":
        return (
            f'<svg class="rule" width="150" height="16" viewBox="0 0 150 16">'
            f'<polygon points="{star8(8, 8, 7)}" fill="{color}"/>'
            f'<line x1="22" y1="8" x2="150" y2="8" stroke="{color}" stroke-width="1.4"/></svg>'
        )
    return (
        f'<svg class="rule" width="230" height="22" viewBox="0 0 230 22">'
        f'<line x1="0" y1="11" x2="96" y2="11" stroke="{color}" stroke-width="1.4" opacity=".8"/>'
        f'<line x1="134" y1="11" x2="230" y2="11" stroke="{color}" stroke-width="1.4" opacity=".8"/>'
        f'<polygon points="{star8(115, 11, 10)}" fill="{color}"/>'
        f'<circle cx="115" cy="11" r="3" fill="#FFFFFF"/></svg>'
    )


def build_page(data: dict, design: dict, logo_url: str, points_count: int = 10) -> str:
    """The HTML page holding all 11 slides stacked from top to bottom."""
    design = clean_design(design) or dict(DEFAULT_DESIGN)
    if design["layout"] in FLAT_FAMILIES or design["layout"] in COMPOSITIONS:
        return flat_page(data, design, logo_url, points_count)
    if not is_legacy(design):
        return look_page(data, design, logo_url, points_count)
    c = mood_colors(design["mood"])
    frame, art = LAYOUT_BUILDERS[design["layout"]](design, c)
    fonts = FONT_PAIRS[design["fonts"]]
    esc = html.escape
    rule_color = T
    tx, ty, tw, th = frame["text"]
    cx_, cy_, cw, ch = frame["cover"]
    align = frame["align"]
    slides = []
    points = list(data.get("points") or [])[:points_count]
    cover = data.get("cover") or {}
    label = "10 Key Takeaways"
    # One background for the whole carousel (2.9.30): every slide shows the
    # same art. Which variant (scene, lantern set, rosette, tile mix) is
    # picked from the seed, so different carousels still differ.
    variant = 1 + design["seed"] % points_count
    background = art(variant, random.Random(design["seed"] * 1000 + variant))
    for i in range(points_count + 1):
        number = i if i else None
        bg = background
        overlay = [number_svg(frame, c, design, number)]
        foot = frame["foot"]
        if i < points_count:
            overlay.append(swipe_svg(design["swipe"], frame["arrow"][0], frame["arrow"][1], foot))
        svg = (
            f'<svg width="1080" height="1080" viewBox="0 0 1080 1080" xmlns="http://www.w3.org/2000/svg">'
            f"{bg}{''.join(overlay)}</svg>"
        )
        parts = [svg, logo_html(frame, logo_url)]
        if i == 0:
            subtitle = (cover.get("subtitle") or "").strip()
            parts.append(
                f'<div class="tbox {align}" style="left:{cx_}px;top:{cy_}px;width:{cw}px;height:{ch}px">'
                f'<div class="inner"><div class="label" style="color:{c["label"]}">{esc(label)}</div>'
                f'<h1 class="title" style="font-family:{fonts["display"]};font-weight:{fonts["weight"]};color:{c["head"]}">'
                f"{esc(cover.get('title') or '')}</h1>"
                + rule_svg(align, rule_color)
                + (
                    f'<p class="subtitle" style="font-family:{fonts["display"]};font-style:italic;color:{c["ink"]}">{esc(subtitle)}</p>'
                    if subtitle
                    else ""
                )
                + "</div></div>"
            )
        else:
            point = points[i - 1] if i - 1 < len(points) else {}
            parts.append(
                f'<div class="tbox {align}" style="left:{tx}px;top:{ty}px;width:{tw}px;height:{th}px">'
                f'<div class="inner"><h2 class="title" style="font-family:{fonts["display"]};font-weight:{fonts["weight"]};color:{c["head"]}">'
                f"{esc(point.get('title') or '')}</h2>"
                + rule_svg(align, rule_color)
                + f'<p class="body" style="font-family:{fonts["body"]};color:{c["ink"]}">{esc(point.get("body") or "")}</p>'
                "</div></div>"
            )
            x, y, anchor = frame["counter"]
            shift = {"start": "0", "middle": "-50%", "end": "-100%"}[anchor]
            parts.append(
                f'<div class="foot" style="left:{x}px;top:{y}px;transform:translate({shift},-50%);color:{foot}">'
                f"{i} / {points_count}</div>"
            )
        if frame.get("wordmark"):
            x, y, anchor = frame["wordmark"]
            shift = {"start": "0", "middle": "-50%", "end": "-100%"}[anchor]
            parts.append(
                f'<div class="wm" style="left:{x}px;top:{y}px;transform:translate({shift},-50%);'
                f'color:{frame.get("wordmark_color", foot)}">MUSLIM WELLNESS NETWORK</div>'
            )
        kind = "cover" if i == 0 else "point"
        slides.append(f'<div class="slide {kind}" id="s{i}">{"".join(parts)}</div>')
    narrow = tw < 520
    js = (
        FIT_JS.replace("TMAX", "66" if narrow else "72")
        .replace("TMIN", "46")
        .replace("BMAX", "37")
        .replace("BMIN", "28")
        .replace("CMAX", "92" if not narrow else "80")
    )
    return (
        '<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">'
        f"<title>{esc(design_name(design))}</title><style>{CSS}</style></head><body>"
        + defs(design, c)
        + "".join(slides)
        + f"<script>{js}</script></body></html>"
    )


# ================================================================ 2.9.31 looks
#
# A look = family (structure and background art) x colour distribution x
# panel shape and treatment x ornament, density, light, depth, texture x
# number, label, logo and swipe styling. The background (field, family art,
# light, panel and the static parts of the frame) is drawn once and shown on
# every slide with <use>; each slide adds only its number and words.


def scheme_colors(mood: str) -> dict:
    """Colour roles of a colour distribution.

    bg0/bg1: field gradient (centre or bottom / edge or top). art/art2: solid
    motifs; art_line: their outline (line-art schemes only). line: ornament
    line work; hi: highlights and light; calm: the quiet colour text sits on
    when there is no panel. panel/p_*: panel fill and the text on it;
    f_*: text straight on the calm field. foot/halo: counter, cue and
    wordmark, with a halo of the field colour so they read on any art.
    """
    roles = {
        "midnight": dict(
            bg0=N,
            bg1=D,
            art=D,
            art2=N,
            line=L,
            line_op=0.16,
            hi=L,
            calm=D,
            water=T,
            panel=W,
            panel2=M,
            edge=L,
            p_head=N,
            p_ink=D,
            p_label=N,
            p_rule=T,
            f_head=W,
            f_ink=M,
            f_label=L,
            f_rule=L,
            foot=L,
            halo=D,
            badge=N,
            badge_text=W,
            badge_ring=L,
            tiles=[N, T, L, M],
        ),
        "harbour": dict(
            bg0=M,
            bg1=L,
            art=N,
            art2=T,
            line=N,
            line_op=0.13,
            hi=W,
            calm=M,
            water=W,
            panel=D,
            panel2=N,
            edge=T,
            p_head=W,
            p_ink=M,
            p_label=L,
            p_rule=L,
            f_head=D,
            f_ink=D,
            f_label=N,
            f_rule=T,
            foot=D,
            halo=M,
            badge=N,
            badge_text=W,
            badge_ring=W,
            tiles=[N, T, W, M],
            dark=False,
            panel_dark=True,
        ),
        "lagoon": dict(
            bg0=T,
            bg1=N,
            art=D,
            art2=N,
            line=W,
            line_op=0.15,
            hi=L,
            calm=D,
            water=L,
            panel=W,
            panel2=M,
            edge=W,
            p_head=N,
            p_ink=D,
            p_label=N,
            p_rule=T,
            f_head=W,
            f_ink=M,
            f_label=L,
            f_rule=L,
            foot=W,
            halo=D,
            badge=D,
            badge_text=W,
            badge_ring=L,
            tiles=[D, N, L, W],
        ),
        "pearl": dict(
            bg0=W,
            bg1=M,
            art=L,
            art2=M,
            line=T,
            line_op=0.22,
            hi=W,
            calm=W,
            water=L,
            panel=W,
            panel2=M,
            edge=L,
            p_head=N,
            p_ink=D,
            p_label=N,
            p_rule=T,
            f_head=N,
            f_ink=D,
            f_label=N,
            f_rule=T,
            foot=N,
            halo=W,
            badge=N,
            badge_text=W,
            badge_ring=L,
            tiles=[L, M, T, W],
            dark=False,
        ),
        "tide": dict(
            bg0=T,
            bg1=N,
            art=D,
            art2=N,
            line=L,
            line_op=0.16,
            hi=W,
            calm=D,
            water=L,
            panel=M,
            panel2=W,
            edge=W,
            p_head=D,
            p_ink=D,
            p_label=N,
            p_rule=N,
            f_head=W,
            f_ink=M,
            f_label=L,
            f_rule=L,
            foot=M,
            halo=D,
            badge=D,
            badge_text=W,
            badge_ring=W,
            tiles=[D, N, L, M],
            diagonal=True,
        ),
        "linework": dict(
            bg0=W,
            bg1=W,
            art=M,
            art2=W,
            art_line=N,
            line=N,
            line_op=0.24,
            hi=M,
            calm=W,
            water=M,
            panel=W,
            panel2=M,
            edge=N,
            p_head=D,
            p_ink=D,
            p_label=N,
            p_rule=N,
            f_head=D,
            f_ink=D,
            f_label=N,
            f_rule=N,
            foot=N,
            halo=W,
            badge=N,
            badge_text=W,
            badge_ring=N,
            tiles=[W, M],
            dark=False,
        ),
        "tonal": dict(
            bg0=N,
            bg1=D,
            art=D,
            art2=N,
            line=T,
            line_op=0.3,
            hi=T,
            calm=D,
            water=N,
            panel=D,
            panel2=N,
            edge=T,
            p_head=W,
            p_ink=M,
            p_label=L,
            p_rule=T,
            f_head=W,
            f_ink=M,
            f_label=L,
            f_rule=T,
            foot=L,
            halo=D,
            badge=N,
            badge_text=W,
            badge_ring=T,
            tiles=[N, D, T],
            panel_dark=True,
        ),
    }
    c = {"art_line": "none", "dark": True, "panel_dark": False, "diagonal": False}
    c.update(roles.get(mood, roles["midnight"]))
    # The moon must show on white fields too.
    c["moon"] = c["hi"] if c["dark"] or mood == "harbour" else L
    # Modern looks (2.9.32): numbers and dividers in an accent with at least
    # 3:1 contrast on what they sit on, and the colours of the bold shapes.
    c["f_accent"] = T if c["dark"] else N
    c["motif"] = {
        "midnight": L,
        "harbour": T,
        "lagoon": W,
        "pearl": T,
        "tide": W,
        "linework": N,
        "tonal": T,
    }.get(mood, L)
    c["p_accent"] = T if c["panel_dark"] else N
    c["pop"] = {
        "midnight": [T, L, N],
        "harbour": [T, N, L],
        "lagoon": [T, L, N],
        "pearl": [L, T, M],
        "tide": [T, L, N],
        "linework": [N, T, L],
        "tonal": [N, T, D],
    }.get(mood, [T, L, N])
    return c


# ---------------------------------------------------------------- shapes


def inflate(box, m):
    x0, y0, x1, y1 = box
    return (x0 - m, y0 - m, x1 + m, y1 + m)


def _circle_d(cx, cy, r) -> str:
    return (
        f"M{_f(cx - r)} {_f(cy)} A{_f(r)} {_f(r)} 0 1 0 {_f(cx + r)} {_f(cy)} "
        f"A{_f(r)} {_f(r)} 0 1 0 {_f(cx - r)} {_f(cy)} Z"
    )


def _ellipse_d(cx, cy, rx, ry) -> str:
    return (
        f"M{_f(cx - rx)} {_f(cy)} A{_f(rx)} {_f(ry)} 0 1 0 {_f(cx + rx)} {_f(cy)} "
        f"A{_f(rx)} {_f(ry)} 0 1 0 {_f(cx - rx)} {_f(cy)} Z"
    )


def _poly_d(points) -> str:
    return "M" + " L".join(f"{_f(x)} {_f(y)}" for x, y in points) + " Z"


def _lobes(cx, cy, r, n, start, span, bulge=0.58) -> str:
    """Arc commands joining n+1 points on a circle, each lobe bulging outward
    (points run clockwise, so sweep-flag 1 bulges away from the centre)."""
    out = []
    for i in range(1, n + 1):
        a = math.radians(start + span * i / n)
        x, y = cx + r * math.cos(a), cy + r * math.sin(a)
        chord = 2 * r * math.sin(math.radians(span / n / 2))
        rr = chord * bulge
        out.append(f"A{_f(rr)} {_f(rr)} 0 0 1 {_f(x)} {_f(y)}")
    return " ".join(out)


def scallop_d(cx, cy, r, n=30) -> str:
    r0 = r * 0.955
    a = math.radians(-90)
    return (
        f"M{_f(cx + r0 * math.cos(a))} {_f(cy + r0 * math.sin(a))} "
        + _lobes(cx, cy, r0, n, -90, 360)
        + " Z"
    )


def four_centred_path(x0, x1, y1, spring, apex) -> str:
    """A Persian four-centred (keel) arch: tight shoulders, straight flanks."""
    cx, hw, ha = (x0 + x1) / 2, (x1 - x0) / 2, spring - apex
    return (
        f"M{_f(x0)} {_f(y1)} L{_f(x0)} {_f(spring)} "
        f"Q{_f(x0)} {_f(spring - ha * 0.62)} {_f(x0 + hw * 0.38)} {_f(spring - ha * 0.74)} "
        f"L{_f(cx)} {_f(apex)} L{_f(x1 - hw * 0.38)} {_f(spring - ha * 0.74)} "
        f"Q{_f(x1)} {_f(spring - ha * 0.62)} {_f(x1)} {_f(spring)} L{_f(x1)} {_f(y1)} Z"
    )


def panel_shape(kind: str, box) -> dict:
    """The outline of a panel filling ``box``: its path, the y of its top
    (where a number badge sits) and the text rectangle (x, y, w, h) that
    fits inside it with breathing room."""
    x0, y0, x1, y1 = box
    w, h = x1 - x0, y1 - y0
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    if kind in ("circle", "star", "scallop"):
        # A circle may reach 25 px above and below a tall window: it needs
        # the height to hold long takeaways at phone sizes.
        r = min(w, h + 50) / 2
        d = scallop_d(cx, cy, r) if kind == "scallop" else _circle_d(cx, cy, r)
        rt = r * (0.955 if kind == "scallop" else 1.0)
        return {
            "d": d,
            "top": cy - r,
            "text": (cx - 0.77 * rt, cy - 0.59 * rt, 1.54 * rt, 1.18 * rt),
            "r": r,
        }
    if kind == "oval":
        return {
            "d": _ellipse_d(cx, cy, w / 2, h / 2),
            "top": y0,
            "text": (cx - 0.37 * w, cy - 0.31 * h, 0.74 * w, 0.62 * h),
        }
    if kind in ("arch", "fourcentred"):
        spring = y0 + 0.32 * h
        d = (
            arch_path(x0, x1, y1, spring, y0)
            if kind == "arch"
            else four_centred_path(x0, x1, y1, spring, y0)
        )
        return {"d": d, "top": y0, "text": (x0 + 0.09 * w, y0 + 0.27 * h, 0.82 * w, 0.68 * h)}
    if kind == "horseshoe":
        r = min(w / 2, 0.5 * h)
        inset = 0.12 * r
        yc = y0 + r
        yk = yc + math.sqrt(r * r - (r - inset) ** 2)
        xl, xr = cx - r + inset, cx + r - inset
        d = (
            f"M{_f(xl)} {_f(y1)} L{_f(xl)} {_f(yk)} A{_f(r)} {_f(r)} 0 1 1 {_f(xr)} {_f(yk)} "
            f"L{_f(xr)} {_f(y1)} Z"
        )
        top = y0 + 0.42 * r
        return {"d": d, "top": y0, "text": (cx - 0.78 * r, top, 1.56 * r, y1 - 0.05 * h - top)}
    if kind == "multifoil":
        r = min(w / 2, 0.52 * h / 1.13)
        n = 5
        chord = 2 * r * math.sin(math.radians(18))
        rr = chord * 0.58
        peak = r * math.cos(math.radians(18)) + rr - math.sqrt(max(rr * rr - (chord / 2) ** 2, 0))
        spring = y0 + peak
        xl, xr = cx - r, cx + r
        d = (
            f"M{_f(xl)} {_f(y1)} L{_f(xl)} {_f(spring)} "
            + _lobes(cx, spring, r, n, 180, 180)
            + f" L{_f(xr)} {_f(y1)} Z"
        )
        top = y0 + 0.5 * r
        return {"d": d, "top": y0, "text": (cx - 0.8 * r, top, 1.6 * r, y1 - 0.05 * h - top)}
    if kind == "octagon":
        k = 0.25 * min(w, h)
        pts = [
            (x0 + k, y0),
            (x1 - k, y0),
            (x1, y0 + k),
            (x1, y1 - k),
            (x1 - k, y1),
            (x0 + k, y1),
            (x0, y1 - k),
            (x0, y0 + k),
        ]
        return {
            "d": _poly_d(pts),
            "top": y0,
            "text": (x0 + 0.11 * w, y0 + 0.15 * h, 0.78 * w, 0.70 * h),
        }
    if kind == "lozenge":
        k = 0.12 * w
        pts = [(x0, cy), (x0 + k, y0), (x1 - k, y0), (x1, cy), (x1 - k, y1), (x0 + k, y1)]
        return {
            "d": _poly_d(pts),
            "top": y0,
            "text": (x0 + 0.10 * w, y0 + 0.13 * h, 0.80 * w, 0.74 * h),
        }
    if kind == "shield":
        r = 34
        sy = y0 + 0.60 * h
        d = (
            f"M{_f(x0 + r)} {_f(y0)} H{_f(x1 - r)} Q{_f(x1)} {_f(y0)} {_f(x1)} {_f(y0 + r)} V{_f(sy)} "
            f"C{_f(x1)} {_f(sy + 0.22 * h)} {_f(cx + 0.18 * w)} {_f(y1 - 0.06 * h)} {_f(cx)} {_f(y1)} "
            f"C{_f(cx - 0.18 * w)} {_f(y1 - 0.06 * h)} {_f(x0)} {_f(sy + 0.22 * h)} {_f(x0)} {_f(sy)} "
            f"V{_f(y0 + r)} Q{_f(x0)} {_f(y0)} {_f(x0 + r)} {_f(y0)} Z"
        )
        return {"d": d, "top": y0, "text": (x0 + 0.10 * w, y0 + 0.07 * h, 0.80 * w, 0.64 * h)}
    if kind == "none":
        return {"d": "", "top": y0 + 34, "text": (x0 + 0.06 * w, y0 + 0.08 * h, 0.88 * w, 0.86 * h)}
    # rounded square
    r = 54
    d = (
        f"M{_f(x0 + r)} {_f(y0)} H{_f(x1 - r)} A{r} {r} 0 0 1 {_f(x1)} {_f(y0 + r)} V{_f(y1 - r)} "
        f"A{r} {r} 0 0 1 {_f(x1 - r)} {_f(y1)} H{_f(x0 + r)} A{r} {r} 0 0 1 {_f(x0)} {_f(y1 - r)} "
        f"V{_f(y0 + r)} A{r} {r} 0 0 1 {_f(x0 + r)} {_f(y0)} Z"
    )
    return {"d": d, "top": y0, "text": (x0 + 0.08 * w, y0 + 0.09 * h, 0.84 * w, 0.82 * h)}


# How far below the panel top the text must start to clear each badge.
BADGE_CLEARANCE = {
    "medallion": 62,
    "star": 66,
    "rosette": 70,
    "arch": 70,
    "ribbon": 46,
    "tab": 44,
    "giant": 20,
}


# ---------------------------------------------------------------- the look


class Look:
    """Everything fixed for one carousel: colours, geometry, frame."""

    def __init__(self, design: dict):
        self.d = design
        self.c = scheme_colors(design["mood"])
        self.rng = random.Random(int(design["seed"]) * 7919 + 101)
        rules = FAMILY_RULES[design["layout"]]
        self.modern = design["layout"] in MODERN_FAMILIES
        self.win = rules.get("win", MODERN_WIN if self.modern else DEFAULT_WIN)
        self.foot_y, self.foot_left, self.foot_right = rules.get("foot", DEFAULT_FOOT)
        self.kind = design["panel"]
        self.treatment = design["treatment"] if self.kind != "none" else "solid"
        pad = 24 if self.treatment == "cutpaper" else 0
        self.pbox = inflate(self.win, -pad)
        self.shape = panel_shape(self.kind, self.pbox)
        self.inner = (
            panel_shape(self.kind, inflate(self.pbox, -30))
            if self.treatment == "band"
            else self.shape
        )
        x0, y0, x1, y1 = self.pbox
        self.pcx, self.pcy = (x0 + x1) / 2, (y0 + y1) / 2
        self.prad = min(x1 - x0, y1 - y0) / 2
        self.scale = {"fine": 0.7, "medium": 1.0, "bold": 1.5}[design["density"]]
        self.badge_y = self.shape["top"]
        if self.kind == "none" and design["number"] != "giant":
            self.badge_y = y0 + 40
        number = design["number"]
        clearance = BADGE_CLEARANCE.get(number, 50)
        # Modern numbers sit inside the text area, above the headline.
        area_top = y0 if self.kind == "none" else self.shape["top"] + 34
        self.number_size = 150 * rules.get("number_scale", 1.0)
        if number in ("hero", "outline"):
            half = self.number_size * 0.36
            self.badge_y = area_top + half + 4
            clearance = half + 44
        elif number == "index":
            self.badge_y = area_top + 22
            clearance = 52
        # The text sits on the panel colour, or on the calm field colour when
        # the panel is only outlined or there is none.
        self.on_field = self.kind == "none" or self.treatment == "outline"
        tx, ty, tw, th = self.inner["text"]
        top = max(ty, self.badge_y + clearance)
        bottom = min(ty + th, 928)
        tw = 2 * int(tw / 2)
        self.text = (540 - tw // 2, int(top), tw, int(bottom - top))

    # colours of the words
    def ink(self, role):
        return self.c[("f_" if self.on_field else "p_") + role]

    def dark_text_bg(self) -> bool:
        return self.c["dark"] if self.on_field else self.c["panel_dark"]

    def sil(self, inner: str) -> str:
        """Solid motifs; line-art schemes outline them in navy."""
        c = self.c
        if c["art_line"] == "none":
            return inner
        return f'<g stroke="{c["art_line"]}" stroke-width="1.8" stroke-linejoin="round">{inner}</g>'

    def orn(self, opacity: float, d: str | None = None) -> str:
        if d:
            return f'<path d="{d}" fill="url(#orn)" opacity="{opacity:.2f}"/>'
        return f'<rect width="1080" height="1080" fill="url(#orn)" opacity="{opacity:.2f}"/>'

    def field(self, kind="R") -> str:
        return f'<rect width="1080" height="1080" fill="url(#field{kind})"/>'


# ---------------------------------------------------------------- defs


def ornament_tile(kind: str, u: float, color: str, sw: float) -> tuple[float, float, str]:
    """One tile of an ornament system: (width, height, svg)."""
    s = f'fill="none" stroke="{color}" stroke-width="{_f(sw)}" stroke-linejoin="round"'
    if kind == "girih12":
        body = (
            f'<polygon points="{star_points(u / 2, u / 2, u * 0.36, 12, u * 0.26)}" {s}/>'
            + "".join(
                f'<polygon points="{star_points(x, y, u * 0.26, 12, u * 0.19)}" {s}/>'
                for x, y in ((0, 0), (u, 0), (0, u), (u, u))
            )
            + f'<circle cx="{_f(u / 2)}" cy="{_f(u / 2)}" r="{_f(u * 0.12)}" {s}/>'
        )
        return u, u, body
    if kind == "starcross":
        k = u * 0.1
        body = "".join(
            f'<polygon points="{star8(x, y, u * 0.34)}" {s}/>'
            for x, y in ((u / 2, u / 2), (0, 0), (u, 0), (0, u), (u, u))
        ) + "".join(
            f'<path d="M{_f(x - k)} {_f(y - 2 * k)} h{_f(2 * k)} v{_f(k)} h{_f(k)} v{_f(2 * k)} h{_f(-k)} v{_f(k)} '
            f'h{_f(-2 * k)} v{_f(-k)} h{_f(-k)} v{_f(-2 * k)} h{_f(k)} Z" {s}/>'
            for x, y in ((u / 2, 0), (0, u / 2), (u, u / 2), (u / 2, u))
        )
        return u, u, body
    if kind == "hexagon":
        r = u / 3
        wd, ht = 3 * r, math.sqrt(3) * r
        cells = ((0, 0), (wd, 0), (0, ht), (wd, ht), (1.5 * r, ht / 2))
        body = "".join(
            f'<polygon points="{star_points(x, y, r * 0.94, 3, r * 0.94, 0)}" {s}/>'
            f'<polygon points="{star_points(x, y, r * 0.42, 6, r * 0.24)}" {s}/>'
            for x, y in cells
        )
        return wd, ht, body
    if kind == "interlace":
        o = u * 0.07
        body = (
            f'<path d="M{_f(-o)} {_f(o)} L{_f(u - o)} {_f(u + o)} M{_f(o)} {_f(-o)} L{_f(u + o)} {_f(u - o)} '
            f'M{_f(u + o)} {_f(o)} L{_f(o)} {_f(u + o)} M{_f(u - o)} {_f(-o)} L{_f(-o)} {_f(u - o)}" {s}/>'
            f'<circle cx="{_f(u / 2)}" cy="{_f(u / 2)}" r="{_f(u * 0.16)}" {s}/>'
            + "".join(
                f'<circle cx="{x}" cy="{y}" r="{_f(u * 0.16)}" {s}/>'
                for x, y in ((0, 0), (u, 0), (0, u), (u, u))
            )
        )
        return u, u, body
    if kind == "arabesque":
        h = u / 2
        body = (
            f'<path d="M0 {_f(h)} C{_f(u * 0.22)} {_f(h - u * 0.42)} {_f(u * 0.5)} {_f(h - u * 0.42)} {_f(u * 0.5)} {_f(h)} '
            f'S{_f(u * 0.78)} {_f(h + u * 0.42)} {_f(u)} {_f(h)}" {s}/>'
            f'<path d="M{_f(u * 0.5)} {_f(h)} c{_f(-u * 0.12)} {_f(-u * 0.02)} {_f(-u * 0.12)} {_f(-u * 0.16)} {_f(-u * 0.02)} {_f(-u * 0.16)}" {s}/>'
            f'<ellipse cx="{_f(u * 0.25)}" cy="{_f(h - u * 0.2)}" rx="{_f(u * 0.05)}" ry="{_f(u * 0.12)}" transform="rotate(-40 {_f(u * 0.25)} {_f(h - u * 0.2)})" {s}/>'
            f'<ellipse cx="{_f(u * 0.75)}" cy="{_f(h + u * 0.2)}" rx="{_f(u * 0.05)}" ry="{_f(u * 0.12)}" transform="rotate(-40 {_f(u * 0.75)} {_f(h + u * 0.2)})" {s}/>'
            f'<circle cx="{_f(u * 0.25)}" cy="{_f(h + u * 0.28)}" r="{_f(u * 0.05)}" {s}/>'
            f'<circle cx="{_f(u * 0.75)}" cy="{_f(h - u * 0.28)}" r="{_f(u * 0.05)}" {s}/>'
        )
        return u, u, body
    if kind == "tazhib":
        body = rosette(u / 2, u / 2, u * 0.36, 8, color, "none", sw) + "".join(
            f'<circle cx="{x}" cy="{y}" r="{_f(u * 0.07)}" {s}/>'
            f'<ellipse cx="{x}" cy="{y}" rx="{_f(u * 0.05)}" ry="{_f(u * 0.15)}" {s}/>'
            f'<ellipse cx="{x}" cy="{y}" rx="{_f(u * 0.15)}" ry="{_f(u * 0.05)}" {s}/>'
            for x, y in ((0, 0), (u, 0), (0, u), (u, u))
        )
        return u, u, body
    if kind == "zellige":
        f = f'fill="{color}" fill-opacity=".35" stroke="{color}" stroke-width="{_f(sw)}"'
        body = f'<polygon points="{star8(u / 2, u / 2, u * 0.38)}" {f}/>' + "".join(
            f'<rect x="{_f(x - u * 0.1)}" y="{_f(y - u * 0.1)}" width="{_f(u * 0.2)}" height="{_f(u * 0.2)}" '
            f'transform="rotate(45 {_f(x)} {_f(y)})" {f}/>'
            for x, y in ((0, 0), (u, 0), (0, u), (u, u))
        )
        return u, u, body
    if kind == "mashrabiya":
        body = (
            f'<path d="M0 0 H{_f(u)} M0 0 V{_f(u)}" stroke="{color}" stroke-width="{_f(sw * 2.4)}"/>'
            + "".join(
                f'<circle cx="{x}" cy="{y}" r="{_f(u * 0.12)}" fill="{color}"/>'
                for x, y in ((0, 0), (u, 0), (0, u), (u, u))
            )
            + f'<circle cx="{_f(u / 2)}" cy="{_f(u / 2)}" r="{_f(u * 0.17)}" {s}/>'
            + f'<path d="M{_f(u / 2)} 0 V{_f(u)} M0 {_f(u / 2)} H{_f(u)}" stroke="{color}" stroke-width="{_f(sw * 0.8)}"/>'
        )
        return u, u, body
    if kind == "scallop":
        r, h = u / 2, u / 2
        body = (
            f'<path d="M0 {_f(h)} A{_f(r)} {_f(r)} 0 0 1 {_f(u)} {_f(h)} '
            f'M{_f(-r)} 0 A{_f(r)} {_f(r)} 0 0 1 {_f(r)} 0 M{_f(r)} 0 A{_f(r)} {_f(r)} 0 0 1 {_f(u + r)} 0" {s}/>'
        )
        return u, h, body
    # girih8
    body = "".join(
        f'<polygon points="{star8(x, y, u * 0.32)}" {s}/>'
        for x, y in ((u / 2, u / 2), (0, 0), (u, 0), (0, u), (u, u))
    ) + (
        f'<path d="M{_f(u / 2)} {_f(u * 0.18)} V0 M{_f(u / 2)} {_f(u * 0.82)} V{_f(u)} '
        f'M{_f(u * 0.18)} {_f(u / 2)} H0 M{_f(u * 0.82)} {_f(u / 2)} H{_f(u)}" {s}/>'
    )
    return u, u, body


def look_defs(look: Look) -> str:
    """Gradients, patterns and filters a look's art refers to by id."""
    c, d = look.c, look.d
    cx, cy = look.pcx / SIZE, look.pcy / SIZE
    u = 64 * look.scale
    sw = {"fine": 1.0, "medium": 1.3, "bold": 2.0}[d["density"]]
    tw, th, tile = ornament_tile(d["ornament"], u, c["line"], sw)
    if c["diagonal"]:
        field = (
            f'<linearGradient id="fieldR" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="{c["bg1"]}"/>'
            f'<stop offset="1" stop-color="{c["bg0"]}"/></linearGradient>'
            f'<linearGradient id="fieldV" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="{c["bg1"]}"/>'
            f'<stop offset="1" stop-color="{c["bg0"]}"/></linearGradient>'
        )
    else:
        field = (
            f'<radialGradient id="fieldR" cx="{cx:.3f}" cy="{cy:.3f}" r=".78"><stop offset="0" stop-color="{c["bg0"]}"/>'
            f'<stop offset="1" stop-color="{c["bg1"]}"/></radialGradient>'
            f'<linearGradient id="fieldV" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="{c["bg1"]}"/>'
            f'<stop offset="1" stop-color="{c["bg0"]}"/></linearGradient>'
        )
    shadow_op = 0.42 if c["dark"] else 0.24
    return f"""
  {field}
  <radialGradient id="fieldC" cx="{cx:.3f}" cy="{cy:.3f}" r=".82"><stop offset="0" stop-color="{c["calm"]}"/>
   <stop offset=".42" stop-color="{c["calm"]}"/><stop offset="1" stop-color="{c["bg0"] if c["bg0"] != c["calm"] else c["bg1"]}"/></radialGradient>
  <linearGradient id="waterG" x1="0" y1="0" x2="0" y2="1">
   <stop offset="0" stop-color="{c["water"]}" stop-opacity=".85"/><stop offset="1" stop-color="{c["bg1"]}"/>
  </linearGradient>
  <radialGradient id="glowG"><stop offset="0" stop-color="{c["hi"]}" stop-opacity=".5"/>
   <stop offset=".45" stop-color="{c["hi"]}" stop-opacity=".16"/><stop offset="1" stop-color="{c["hi"]}" stop-opacity="0"/></radialGradient>
  <radialGradient id="glow"><stop offset="0" stop-color="{c["hi"]}" stop-opacity=".45"/>
   <stop offset=".5" stop-color="{c["hi"]}" stop-opacity=".12"/><stop offset="1" stop-color="{c["hi"]}" stop-opacity="0"/></radialGradient>
  <radialGradient id="veil"><stop offset="0" stop-color="{c["calm"]}" stop-opacity=".97"/>
   <stop offset=".58" stop-color="{c["calm"]}" stop-opacity=".95"/><stop offset=".8" stop-color="{c["calm"]}" stop-opacity=".72"/>
   <stop offset="1" stop-color="{c["calm"]}" stop-opacity="0"/></radialGradient>
  <radialGradient id="glass" cx=".5" cy=".55" r=".6">
   <stop offset="0" stop-color="{W}"/><stop offset=".55" stop-color="{L}"/><stop offset="1" stop-color="{T}"/>
  </radialGradient>
  <linearGradient id="sheen" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="{W}" stop-opacity=".55"/>
   <stop offset=".35" stop-color="{W}" stop-opacity="0"/></linearGradient>
  <pattern id="orn" width="{_f(tw)}" height="{_f(th)}" patternUnits="userSpaceOnUse">{tile}</pattern>
  <pattern id="linen" width="6" height="6" patternUnits="userSpaceOnUse">
   <path d="M0 2 H6 M2 0 V6" stroke="{N}" stroke-width=".5" opacity=".2"/></pattern>
  <pattern id="dots" width="14" height="14" patternUnits="userSpaceOnUse">
   <circle cx="7" cy="7" r="2.3" fill="{c["line"]}"/></pattern>
  <radialGradient id="edgeMaskG" cx="{cx:.3f}" cy="{cy:.3f}" r=".72"><stop offset=".45" stop-color="#000000"/>
   <stop offset="1" stop-color="#FFFFFF"/></radialGradient>
  <mask id="edgeMask" maskUnits="userSpaceOnUse" x="0" y="0" width="1080" height="1080">
   <rect width="1080" height="1080" fill="url(#edgeMaskG)"/></mask>
  <radialGradient id="vignette" cx="{cx:.3f}" cy="{cy:.3f}" r=".75"><stop offset=".55" stop-color="{D}" stop-opacity="0"/>
   <stop offset="1" stop-color="{D}" stop-opacity="{0.5 if c["dark"] else 0.16}"/></radialGradient>
  <radialGradient id="rimG" cx="{cx:.3f}" cy="{cy:.3f}" r=".75"><stop offset=".6" stop-color="{c["hi"]}" stop-opacity="0"/>
   <stop offset="1" stop-color="{c["hi"]}" stop-opacity=".3"/></radialGradient>
  <filter id="grain" x="0" y="0" width="100%" height="100%">
   <feTurbulence type="fractalNoise" baseFrequency=".85" numOctaves="2" seed="5" result="n"/>
   <feColorMatrix in="n" type="matrix" values="0 0 0 0 .055  0 0 0 0 .227  0 0 0 0 .314  0 0 0 .1 0"/>
   <feComposite in2="SourceGraphic" operator="in"/></filter>
  <filter id="plaster" x="0" y="0" width="100%" height="100%">
   <feTurbulence type="fractalNoise" baseFrequency=".018" numOctaves="4" seed="9" result="n"/>
   <feColorMatrix in="n" type="matrix" values="0 0 0 0 .055  0 0 0 0 .227  0 0 0 0 .314  0 0 0 .22 -.06"/>
   <feComposite in2="SourceGraphic" operator="in"/></filter>
  <filter id="wash" x="0" y="0" width="100%" height="100%">
   <feTurbulence type="fractalNoise" baseFrequency=".005" numOctaves="3" seed="{d["seed"] % 97}" result="n"/>
   <feColorMatrix in="n" type="matrix" values="0 0 0 0 .32  0 0 0 0 .655  0 0 0 0 .698  0 0 0 .9 -.32"/>
   <feComposite in2="SourceGraphic" operator="in"/></filter>
  <filter id="pshadow" x="-20%" y="-20%" width="140%" height="145%">
   <feDropShadow dx="0" dy="10" stdDeviation="14" flood-color="{D}" flood-opacity="{shadow_op * 0.8:.2f}"/></filter>
  <filter id="pshadow2" x="-25%" y="-25%" width="150%" height="155%">
   <feDropShadow dx="0" dy="20" stdDeviation="26" flood-color="{D}" flood-opacity="{min(shadow_op * 1.25, 0.55):.2f}"/></filter>
  <filter id="soft" x="-10%" y="-10%" width="120%" height="125%">
   <feDropShadow dx="0" dy="6" stdDeviation="7" flood-color="{D}" flood-opacity="{shadow_op * 0.7:.2f}"/></filter>
  <filter id="backblur" x="-5%" y="-5%" width="110%" height="110%"><feGaussianBlur stdDeviation="2.6"/></filter>
  <filter id="blur1"><feGaussianBlur stdDeviation="1.2"/></filter>
  <filter id="blur3" x="-30%" y="-30%" width="160%" height="160%"><feGaussianBlur stdDeviation="3.2"/></filter>
  <filter id="haze" x="-30%" y="-30%" width="160%" height="160%"><feGaussianBlur stdDeviation="22"/></filter>
  <filter id="frost" x="0" y="0" width="100%" height="100%"><feGaussianBlur stdDeviation="12"/></filter>
  <filter id="bloom" x="-60%" y="-60%" width="220%" height="220%"><feGaussianBlur stdDeviation="70"/></filter>
  <filter id="neon" x="-20%" y="-20%" width="140%" height="140%"><feGaussianBlur stdDeviation="9"/></filter>
  <filter id="inner" x="-5%" y="-5%" width="110%" height="110%">
   <feComponentTransfer in="SourceAlpha" result="inv"><feFuncA type="table" tableValues="1 0"/></feComponentTransfer>
   <feGaussianBlur in="inv" stdDeviation="9"/><feOffset dy="7" result="o"/>
   <feFlood flood-color="{D}" flood-opacity="{0.55 if look.c["panel_dark"] else 0.3}"/>
   <feComposite in2="o" operator="in"/><feComposite in2="SourceAlpha" operator="in" result="sh"/>
   <feMerge><feMergeNode in="SourceGraphic"/><feMergeNode in="sh"/></feMerge></filter>
"""


# ---------------------------------------------------------------- families
#
# Each family function draws the art under the panel and returns
# (back, front): back is the field and distant layers (blurred by the
# "blur" depth), front the main motifs.


def fam_rosette(k: Look):
    c, rng = k.c, k.rng
    cx, cy = k.pcx, k.pcy
    n = rng.choice([12, 16])
    rot = rng.random() * 360 / n
    step = rng.choice([56, 64, 72]) * (0.9 + 0.1 * k.scale)
    radii, r = [], k.prad + 30
    while r < 830:
        radii.append(r)
        r += step * (1 + 0.16 * len(radii))
    out = []
    for j in range(len(radii) - 1, -1, -1):
        r = radii[j]
        fill = c["art"] if j % 2 == 0 else c["art2"]
        a = rot + (j % 2) * 180 / n - 90
        out.append(
            f'<polygon points="{star_points(cx, cy, r, n, r * 0.9, a)}" fill="{fill}" stroke="{c["line"]}" '
            f'stroke-width="1.5" stroke-opacity=".7"/>'
        )
        inner = radii[j - 1] if j else k.prad
        mid, band = (r * 0.9 + inner) / 2, r * 0.9 - inner
        if band > 18:
            for i in range(n):
                ang = math.radians(a + 360 / n * (i + 0.5))
                px, py = cx + mid * math.cos(ang), cy + mid * math.sin(ang)
                out.append(
                    f'<ellipse cx="{_f(px)}" cy="{_f(py)}" rx="{_f(band * 0.14)}" ry="{_f(band * 0.34)}" '
                    f'transform="rotate({_f(math.degrees(ang) + 90)} {_f(px)} {_f(py)})" fill="none" '
                    f'stroke="{c["line"]}" stroke-width="1.2" opacity=".55"/>'
                )
                ang2 = math.radians(a + 360 / n * i)
                out.append(
                    f'<polygon points="{star8(cx + r * 0.9 * math.cos(ang2), cy + r * 0.9 * math.sin(ang2), 4 + band * 0.05)}" '
                    f'fill="{c["line"]}" opacity=".6"/>'
                )
    ring = f'<circle cx="{_f(cx)}" cy="{_f(cy)}" r="{_f(k.prad + 14)}" fill="none" stroke="{c["line"]}" stroke-width="1.4" opacity=".6"/>'
    return k.field("R") + k.orn(c["line_op"]), k.sil("".join(out)) + ring


def fam_mashrabiya(k: Look):
    c = k.c
    u = 52 * k.scale
    opening = panel_shape(k.kind, inflate(k.pbox, 36))["d"]
    frame2 = panel_shape(k.kind, inflate(k.pbox, 52))["d"]
    holes = (
        f'<pattern id="mholes" width="{_f(u)}" height="{_f(u)}" patternUnits="userSpaceOnUse">'
        f'<rect width="{_f(u)}" height="{_f(u)}" fill="#FFFFFF"/>'
        f'<rect x="{_f(u * 0.13)}" y="{_f(u * 0.13)}" width="{_f(u * 0.74)}" height="{_f(u * 0.74)}" rx="{_f(u * 0.16)}" fill="#000000"/>'
        f'<path d="M{_f(u / 2)} 0 V{_f(u)} M0 {_f(u / 2)} H{_f(u)}" stroke="#FFFFFF" stroke-width="{_f(u * 0.1)}"/>'
        f'<circle cx="{_f(u / 2)}" cy="{_f(u / 2)}" r="{_f(u * 0.17)}" fill="#FFFFFF"/>'
        f'<circle cx="{_f(u / 2)}" cy="{_f(u / 2)}" r="{_f(u * 0.07)}" fill="#000000"/></pattern>'
        f'<mask id="mscreen" maskUnits="userSpaceOnUse" x="0" y="0" width="1080" height="1080">'
        f'<rect width="1080" height="1080" fill="url(#mholes)"/><path d="{opening}" fill="#000000"/></mask>'
    )
    light = (
        f'<ellipse cx="{_f(k.pcx)}" cy="{_f(k.pcy)}" rx="620" ry="640" fill="url(#glowG)"/>'
        f'<ellipse cx="{_f(k.pcx)}" cy="{_f(k.pcy)}" rx="420" ry="460" fill="url(#glowG)"/>'
    )
    back = k.field("R") + light
    screen = f'{holes}<rect width="1080" height="1080" fill="{c["art"]}" mask="url(#mscreen)"/>'
    if c["art_line"] != "none":
        screen += (
            '<rect width="1080" height="1080" fill="url(#orn)" mask="url(#mscreen)" opacity=".5"/>'
        )
    beams = "".join(
        f'<polygon points="{_f(x)},0 {_f(x + 70)},0 {_f(x + 380)},1080 {_f(x + 230)},1080" fill="{c["hi"]}" opacity=".07"/>'
        for x in (60, 260, 520)
    )
    rim = (
        f'<path d="{opening}" fill="none" stroke="{c["line"]}" stroke-width="3"/>'
        f'<path d="{frame2}" fill="none" stroke="{c["line"]}" stroke-width="1.2" opacity=".75"/>'
    )
    return back, screen + rim + beams


def fam_muqarnas(k: Look):
    c = k.c
    rh = 46 * (0.85 + 0.15 * k.scale)
    cw = rh * 1.18
    # Niches glow faintly on dark grounds (so the vault reads in tonal
    # navy) and are shaded on light ones.
    shade = rgba(c["hi"], 0.2) if c["dark"] else rgba(N, 0.12)

    def edge(x):
        return 250 + 330 * ((x - 540) / 540) ** 2

    cells = []
    row = 0
    y = -rh * 0.4
    while y < 600:
        off = (row % 2) * cw / 2
        x = -cw + off
        while x < 1080 + cw:
            if y + rh <= edge(x) + rh * 0.35:
                fill = c["art"] if (row + int((x + 2000) // cw)) % 2 else c["art2"]
                d = arch_path(x - cw / 2 + 2, x + cw / 2 - 2, y + rh, y + rh * 0.5, y + 2)
                inner = arch_path(x - cw / 4, x + cw / 4, y + rh - 3, y + rh * 0.62, y + rh * 0.26)
                cells.append(
                    f'<path d="{d}" fill="{fill}" stroke="{c["line"]}" stroke-width="1.2" stroke-opacity=".75"/>'
                    f'<path d="{inner}" fill="{shade}"/>'
                )
                if y + rh * 2 > edge(x) + rh * 0.35:
                    cells.append(
                        f'<circle cx="{_f(x)}" cy="{_f(y + rh + 7)}" r="4" fill="{c["line"]}" opacity=".8"/>'
                    )
            x += cw
        y += rh * 0.78
        row += 1
    pillars = "".join(
        f'<rect x="{x}" y="{_f(edge(x + 35) - 10)}" width="70" height="1100" fill="{c["art"]}" opacity=".9"/>'
        f'<path d="M{x + 18} {_f(edge(x + 35))} V1080 M{x + 35} {_f(edge(x + 35))} V1080 M{x + 52} {_f(edge(x + 35))} V1080" '
        f'stroke="{c["line"]}" stroke-width="1" opacity=".45"/>'
        for x in (24, 986)
    )
    back = (
        k.field("V")
        + k.orn(c["line_op"] * 0.8)
        + '<ellipse cx="540" cy="640" rx="560" ry="420" fill="url(#glowG)"/>'
    )
    return back, k.sil(pillars + "".join(cells))


def fam_courtyard(k: Look):
    c, rng = k.c, k.rng
    cx, cy = k.pcx, k.pcy
    out = []
    # gallery walls with an arcade on each side
    out.append(f'<rect width="1080" height="1080" fill="{c["art"]}"/>')
    arches = []
    for i in range(12):
        x = 60 + i * 80
        arches.append(arch_path(x + 12, x + 68, 46, 28, 10))
    walk = "".join(
        f'<path d="{a}" fill="{c["art2"]}" stroke="{c["line"]}" stroke-width="1" stroke-opacity=".6"/>'
        for a in arches
    )
    for angle in (0, 90, 180, 270):
        out.append(f'<g transform="rotate({angle} 540 540)">{walk}</g>')
    out.append(
        f'<rect x="56" y="56" width="968" height="968" fill="url(#fieldR)" stroke="{c["line"]}" stroke-width="2"/>'
    )
    # four gardens
    ch = 30
    quads = [
        (76, 76, cx - ch - 20, cy - ch - 20),
        (cx + ch + 20, 76, 1004, cy - ch - 20),
        (76, cy + ch + 20, cx - ch - 20, 1004),
        (cx + ch + 20, cy + ch + 20, 1004, 1004),
    ]
    trees = rng.choice([3, 4])
    for x0, y0, x1, y1 in quads:
        out.append(
            f'<rect x="{_f(x0)}" y="{_f(y0)}" width="{_f(x1 - x0)}" height="{_f(y1 - y0)}" rx="18" fill="{c["art2"]}" '
            f'stroke="{c["line"]}" stroke-width="1.6" stroke-opacity=".8"/>'
            f'<rect x="{_f(x0 + 10)}" y="{_f(y0 + 10)}" width="{_f(x1 - x0 - 20)}" height="{_f(y1 - y0 - 20)}" rx="12" '
            f'fill="none" stroke="{c["line"]}" stroke-width="1" stroke-dasharray="3 5" opacity=".7"/>'
        )
        for i in range(trees):
            for j in range(trees):
                tx = x0 + 34 + (x1 - x0 - 68) * (i + 0.5) / trees
                ty = y0 + 34 + (y1 - y0 - 68) * (j + 0.5) / trees
                rr = min(x1 - x0, y1 - y0) / trees * 0.3
                out.append(
                    f'<circle cx="{_f(tx)}" cy="{_f(ty)}" r="{_f(rr)}" fill="{c["art"]}" stroke="{c["line"]}" stroke-width="1.2" stroke-opacity=".7"/>'
                    f'<polygon points="{star8(tx, ty, rr * 0.5)}" fill="none" stroke="{c["line"]}" stroke-width="1" opacity=".75"/>'
                )
    # water channels and the fountain basin
    water = f'fill="url(#waterG)" stroke="{c["line"]}" stroke-width="1.4"'
    out.append(f'<rect x="{_f(cx - ch)}" y="56" width="{2 * ch}" height="968" {water}/>')
    out.append(f'<rect x="56" y="{_f(cy - ch)}" width="968" height="{2 * ch}" {water}/>')
    for x in range(80, 1000, 26):
        out.append(
            f'<path d="M{x} {_f(cy - 6)} q6 -5 12 0 t12 0" fill="none" stroke="{c["hi"]}" stroke-width="1.2" opacity=".55"/>'
        )
    for y in range(80, 1000, 26):
        out.append(
            f'<path d="M{_f(cx - 6)} {y} q-5 6 0 12 t0 12" fill="none" stroke="{c["hi"]}" stroke-width="1.2" opacity=".55"/>'
        )
    basin = panel_shape(
        "octagon" if k.kind not in ("circle", "scallop", "star", "oval") else k.kind,
        inflate(k.pbox, 34),
    )["d"]
    out.append(f'<path d="{basin}" {water}/>')
    jets = "".join(
        f'<circle cx="{_f(cx + (k.prad + 50) * math.cos(math.radians(a)))}" cy="{_f(cy + (k.prad + 50) * math.sin(math.radians(a)))}" '
        f'r="5" fill="{c["hi"]}" opacity=".8"/>'
        for a in range(0, 360, 30)
    )
    return k.field("R"), k.sil("".join(out)) + jets


def fam_rug(k: Look):
    c = k.c
    fringe = "".join(
        f'<path d="M{x} 0 V26 M{x} 1054 V1080" stroke="{c["line"]}" stroke-width="2" opacity=".7"/>'
        for x in range(14, 1070, 9)
    )
    body = f'<rect x="0" y="24" width="1080" height="1032" fill="{c["art"]}"/>'
    band_d = "M28 46 H1052 V1034 H28 Z M98 112 V968 H982 V112 Z"
    band = (
        f'<path d="{band_d}" fill="{c["art2"]}" fill-rule="evenodd"/>'
        f'<path d="{band_d}" fill="url(#orn)" fill-rule="evenodd" opacity=".75"/>'
        f'<rect x="14" y="36" width="1052" height="1008" fill="none" stroke="{c["line"]}" stroke-width="2.5"/>'
        f'<rect x="28" y="46" width="1024" height="988" fill="none" stroke="{c["line"]}" stroke-width="1.4"/>'
        f'<rect x="98" y="112" width="884" height="856" fill="none" stroke="{c["line"]}" stroke-width="2"/>'
        f'<rect x="106" y="120" width="868" height="840" fill="none" stroke="{c["line"]}" stroke-width="1" stroke-dasharray="2 4"/>'
    )
    motif = []
    for i in range(14):
        t = 120 + i * 64
        for x, y in ((t, 79), (t, 1001), (63, t), (1017, t)):
            motif.append(
                f'<polygon points="{star8(x, y, 13)}" fill="{c["art"]}" stroke="{c["line"]}" stroke-width="1.2"/>'
            )
    corners = "".join(
        rosette(x, y, 30, 8, c["line"], c["art"], 1.2)
        for x, y in ((63, 79), (1017, 79), (63, 1001), (1017, 1001))
    )
    niche = panel_shape(k.kind, inflate(k.pbox, 30))["d"]
    spandrel = (
        f'<rect x="114" y="128" width="852" height="824" fill="{c["art2"]}"/>'
        + k.orn(c["line_op"] * 1.2, "M114 128 H966 V952 H114 Z")
        + rosette(230, 220, 64, 12, c["line"], c["art"], 1.2)
        + rosette(850, 220, 64, 12, c["line"], c["art"], 1.2)
        + f'<path d="{niche}" fill="url(#fieldR)" stroke="{c["line"]}" stroke-width="3"/>'
        + f'<path d="{panel_shape(k.kind, inflate(k.pbox, 16))["d"]}" fill="none" stroke="{c["line"]}" stroke-width="1" opacity=".8"/>'
    )
    floor = f'<rect x="114" y="912" width="852" height="40" fill="{c["art2"]}"/>'
    return k.field("R"), fringe + body + band + "".join(motif) + corners + spandrel + floor


def fam_zellige(k: Look):
    c, rng = k.c, k.rng
    cx, cy = k.pcx, k.pcy
    tiles = c["tiles"]
    q = rng.choice([8, 12, 16])
    s0 = 18 * (0.75 + 0.35 * k.scale)
    rr = k.prad + 44
    ring = 0
    out = [
        f'<circle cx="{_f(cx)}" cy="{_f(cy)}" r="{_f(k.prad + 26)}" fill="none" stroke="{c["line"]}" stroke-width="2" opacity=".7"/>'
    ]
    stroke = c["art_line"] if c["art_line"] != "none" else c["bg1"]
    while rr < 820:
        s = s0 * (1 + (rr - k.prad) / 260)
        m = max(q, q * round(2 * math.pi * rr / (s * 1.3) / q))
        kind = ring % 4
        seg = m // q
        for t in range(m):
            a = 360 * t / m + (ring % 2) * 180 / m
            x = cx + rr * math.cos(math.radians(a))
            y = cy + rr * math.sin(math.radians(a))
            col = tiles[(ring + (t % seg) % 3 + (1 if (t % seg) == seg // 2 else 0)) % len(tiles)]
            f = f'fill="{col}" stroke="{stroke}" stroke-width="1.2"'
            if kind == 0:
                out.append(
                    f'<rect x="{_f(x - s / 2)}" y="{_f(y - s / 2)}" width="{_f(s)}" height="{_f(s)}" transform="rotate({_f(a + 45)} {_f(x)} {_f(y)})" {f}/>'
                )
            elif kind == 1:
                out.append(
                    f'<polygon points="{star8(x, y, s * 0.62)}" transform="rotate({_f(a)} {_f(x)} {_f(y)})" {f}/>'
                )
            elif kind == 2:
                out.append(f'<polygon points="{star_points(x, y, s * 0.6, 3, s * 0.6, a)}" {f}/>')
            else:
                out.append(
                    f'<polygon points="{star_points(x, y, s * 0.55, 4, s * 0.55 * 0.92, a + 22.5)}" {f}/>'
                )
        rr += s * 1.38
        ring += 1
    return k.field("R"), "".join(out)


def skyline(rng, y, color, scale, seed_shift=0) -> str:
    """A band of distant domes and minarets standing on ``y``."""
    out = [f'<rect x="0" y="{_f(y)}" width="1080" height="{_f(1100 - y)}" fill="{color}"/>']
    x = -40 + seed_shift
    while x < 1120:
        pick = rng.random()
        if pick < 0.35:
            out.append(minaret(x, y + 2, (120 + rng.random() * 90) * scale, 13 * scale, color))
            x += 60 * scale
        elif pick < 0.8:
            w = (70 + rng.random() * 60) * scale
            out.append(
                f'<rect x="{_f(x - w * 0.55)}" y="{_f(y - w * 0.35)}" width="{_f(w * 1.1)}" height="{_f(w * 0.37)}" fill="{color}"/>'
            )
            out.append(f'<path d="{dome_path(x, y - w * 0.33, w, w * 0.85)}" fill="{color}"/>')
            out.append(finial(x, y - w * 0.33 - w * 0.85, 5 * scale, color))
            x += w * 1.2
        else:
            out.append(
                f'<rect x="{_f(x)}" y="{_f(y - 40 * scale)}" width="{_f(80 * scale)}" height="{_f(42 * scale)}" fill="{color}"/>'
            )
            x += 90 * scale
    return "".join(out)


def fam_crescent(k: Look):
    c, rng = k.c, k.rng
    side = rng.choice([-1, 1])
    mx, my, R = 540 + side * 70, 470, 540
    cut = (mx - side * 170, my - 120, R * 0.93)
    moon = (
        f'<mask id="bigmoon" maskUnits="userSpaceOnUse" x="0" y="0" width="1080" height="1080">'
        f'<rect width="1080" height="1080" fill="#000000"/><circle cx="{mx}" cy="{my}" r="{R}" fill="#FFFFFF"/>'
        f'<circle cx="{_f(cut[0])}" cy="{_f(cut[1])}" r="{_f(cut[2])}" fill="#000000"/></mask>'
        f'<g mask="url(#bigmoon)"><circle cx="{mx}" cy="{my}" r="{R}" fill="{c["moon"]}" opacity=".9"/>'
        f'<circle cx="{mx}" cy="{my}" r="{R}" fill="url(#orn)" opacity=".35"/></g>'
        f'<circle cx="{mx}" cy="{my}" r="{R + 26}" fill="none" stroke="{c["line"]}" stroke-width="1.2" opacity=".45"/>'
        f'<circle cx="{mx}" cy="{my}" r="{R + 52}" fill="none" stroke="{c["line"]}" stroke-width="1" opacity=".3" stroke-dasharray="2 7"/>'
    )
    halo = f'<circle cx="{mx}" cy="{my}" r="{R}" fill="none" stroke="{c["hi"]}" stroke-width="60" opacity=".25" filter="url(#haze)"/>'
    stars = sparkles(rng, (30, 30, 1050, 700), 46, c["hi"], c["line"])
    far = skyline(rng, 846, rgba(c["art2"], 0.75), 0.75)
    near = skyline(rng, 916, c["art"], 1.0, 30)
    back = k.field("V") + k.orn(c["line_op"] * 0.6) + stars + halo
    return back, moon + k.sil(far + near)


def fam_lanterns(k: Look):
    c, rng = k.c, k.rng
    x0, y0, x1, y1 = inflate(k.pbox, 26)
    kinds = "ABC"

    def free(x, top, s):
        lx0, lx1, ly0, ly1 = x - 44 * s, x + 44 * s, top, top + 165 * s
        if lx1 > x0 and lx0 < x1 and ly1 > y0 and ly0 < y1:
            return False
        if ly0 < 175 and lx1 > 360 and lx0 < 720:
            return False
        return ly1 < 960 and lx0 > 10 and lx1 < 1070

    layers = []
    for count, smin, smax, extra in (
        (18, 0.3, 0.42, 'filter="url(#blur3)" opacity=".5"'),
        (10, 0.5, 0.62, 'filter="url(#blur1)" opacity=".8"'),
        (5, 0.82, 1.0, ""),
    ):
        items = []
        tries = 0
        while len(items) < count and tries < 600:
            tries += 1
            s = smin + rng.random() * (smax - smin)
            x = 30 + rng.random() * 1020
            top = 20 + rng.random() * 860
            if free(x, top, s):
                items.append(lantern(rng.choice(kinds), x, top, s, c["line"], "", chain_top=-10))
        layers.append(f"<g {extra}>{''.join(items)}</g>")
    glow = f'<ellipse cx="{_f(k.pcx)}" cy="{_f(k.pcy)}" rx="600" ry="560" fill="url(#glowG)"/>'
    back = k.field("R") + k.orn(c["line_op"] * 0.5) + glow + layers[0]
    return back, layers[1] + layers[2]


def fam_colonnade(k: Look):
    c = k.c
    inner = inflate(k.pbox, 26)
    outer = (-70, 30, 1150, 1220)
    count = 6
    q = 0.6
    fr = [(1 - q**i) / (1 - q**count) for i in range(count + 1)]
    boxes = [tuple(o + (n - o) * f for o, n in zip(outer, inner)) for f in fr]
    out = []
    for i, box in enumerate(boxes[:-1]):
        nxt = boxes[i + 1]
        d = panel_shape(k.kind, box)["d"]
        fill = c["art"] if i % 2 == 0 else c["art2"]
        out.append(
            f'<path d="{d}" fill="{fill}" stroke="{c["line"]}" stroke-width="1.6" stroke-opacity=".8"/>'
        )
        out.append(f'<path d="{d}" fill="{c["hi"]}" opacity="{0.035 * i:.2f}"/>')
        out.append(k.orn(c["line_op"] * 0.9, d) if i % 2 else "")
        # floor between this arch and the next
        out.append(
            f'<path d="M{_f(box[0])} {_f(min(box[3], 1090))} L{_f(box[2])} {_f(min(box[3], 1090))} '
            f'L{_f(nxt[2])} {_f(nxt[3])} L{_f(nxt[0])} {_f(nxt[3])} Z" fill="{c["art2"] if i % 2 == 0 else c["art"]}" '
            f'stroke="{c["line"]}" stroke-width="1" stroke-opacity=".6"/>'
        )
        # column lines at the legs
        spring = box[1] + 0.32 * (box[3] - box[1])
        for x in (box[0] + 7, box[2] - 7):
            out.append(
                f'<path d="M{_f(x)} {_f(spring)} V{_f(min(box[3], 1080))}" stroke="{c["line"]}" stroke-width="1" opacity=".5"/>'
            )
    last = panel_shape(k.kind, boxes[-1])["d"]
    out.append(f'<path d="{last}" fill="url(#fieldR)" stroke="{c["line"]}" stroke-width="2"/>')
    out.append(f'<ellipse cx="{_f(k.pcx)}" cy="{_f(k.pcy)}" rx="420" ry="420" fill="url(#glowG)"/>')
    return k.field("R"), k.sil("".join(out))


def fam_shamsa(k: Look):
    c, rng = k.c, k.rng
    cx, cy, r = k.pcx, k.pcy, k.prad
    n = rng.choice([32, 40, 48])
    rays = []
    for i in range(n):
        a = math.radians(360 * i / n)
        long_ = 820 if i % 2 == 0 else 640
        w = math.radians(180 / n * 0.55)
        p = [
            (cx + (r + 90) * math.cos(a - w), cy + (r + 90) * math.sin(a - w)),
            (cx + long_ * math.cos(a), cy + long_ * math.sin(a)),
            (cx + (r + 90) * math.cos(a + w), cy + (r + 90) * math.sin(a + w)),
        ]
        rays.append(
            f'<path d="{_poly_d(p)}" fill="{c["line"]}" opacity="{0.22 if i % 2 == 0 else 0.12}"/>'
        )
    spikes = []
    m = n // 2
    for i in range(m):
        a = 360 * i / m
        x, y = cx, cy - (r + 70)
        spikes.append(
            f'<path d="M{_f(x)} {_f(y - 52)} C{_f(x + 16)} {_f(y - 18)} {_f(x + 14)} {_f(y + 14)} {_f(x)} {_f(y + 22)} '
            f'C{_f(x - 14)} {_f(y + 14)} {_f(x - 16)} {_f(y - 18)} {_f(x)} {_f(y - 52)} Z" '
            f'transform="rotate({_f(a)} {_f(cx)} {_f(cy)})" fill="{c["art2"]}" stroke="{c["line"]}" stroke-width="1.3"/>'
        )
    rings = (
        f'<path d="{scallop_d(cx, cy, r + 44, 36)}" fill="{c["art"]}" stroke="{c["line"]}" stroke-width="2"/>'
        f'<circle cx="{_f(cx)}" cy="{_f(cy)}" r="{_f(r + 22)}" fill="none" stroke="{c["line"]}" stroke-width="1.4" stroke-dasharray="2 6"/>'
        f'<circle cx="{_f(cx)}" cy="{_f(cy)}" r="{_f(r + 136)}" fill="none" stroke="{c["line"]}" stroke-width="1.2" opacity=".6"/>'
        f'<circle cx="{_f(cx)}" cy="{_f(cy)}" r="{_f(r + 146)}" fill="none" stroke="{c["line"]}" stroke-width="1" opacity=".4"/>'
    )
    corners = "".join(
        rosette(x, y, 150, 16, c["line"], c["art2"], 1.3, rng.random() * 20)
        for x, y in ((0, 0), (1080, 0), (0, 1080), (1080, 1080))
    )
    return k.field("R") + k.orn(c["line_op"] * 0.7), "".join(rays) + k.sil(corners) + k.sil(
        "".join(spikes) + rings
    )


def fam_reflection(k: Look):
    c, rng = k.c, k.rng
    hz = 405
    variant = rng.randrange(4)
    scene = masjid(540, hz, 0.7, c["art"], window=c["hi"], variant=variant)
    far = (
        "".join(
            f'<path d="{dome_path(x, hz + 2, 70, 58)}" fill="{c["art2"]}"/>'
            + minaret(x + 60, hz, 110, 10, c["art2"])
            for x in (150, 900)
        )
        + f'<rect x="0" y="{hz - 22}" width="1080" height="24" fill="{c["art2"]}"/>'
    )
    trees = "".join(
        f'<path d="M{x} {hz} C{x - 14} {hz - 40} {x - 6} {hz - 80} {x} {hz - 104} C{x + 6} {hz - 80} {x + 14} {hz - 40} {x} {hz} Z" fill="{c["art"]}"/>'
        for x in (300, 330, 750, 780)
    )
    land = k.sil(far + trees + scene)
    stripes = (
        f'<pattern id="ripple" width="1080" height="14" patternUnits="userSpaceOnUse">'
        f'<rect width="1080" height="9" fill="#FFFFFF"/></pattern>'
        f'<mask id="rippleMask" maskUnits="userSpaceOnUse" x="0" y="0" width="1080" height="1080">'
        f'<rect y="{hz}" width="1080" height="700" fill="url(#ripple)"/></mask>'
    )
    mirror = f'{stripes}<g mask="url(#rippleMask)" opacity=".4"><g transform="matrix(1 0 0 -1 0 {2 * hz})">{land}</g></g>'
    moon_x = 900 if k.d["logo"] == "stamp" else rng.choice([180, 900])
    sky = sparkles(rng, (20, 20, 1060, hz - 60), 34, c["hi"], c["line"]) + crescent(
        moon_x, 150, 38, c["moon"], "rf"
    )
    water = f'<rect y="{hz}" width="1080" height="{1080 - hz}" fill="url(#waterG)"/>' + "".join(
        f'<path d="M{_f(rng.random() * 900)} {y} h{_f(60 + rng.random() * 140)}" stroke="{c["hi"]}" stroke-width="1.5" opacity=".35"/>'
        for y in range(hz + 20, 1060, 22)
    )
    back = k.field("V") + sky
    return (
        back,
        water
        + mirror
        + land
        + f'<path d="M0 {hz} H1080" stroke="{c["line"]}" stroke-width="1.5" opacity=".7"/>',
    )


def fam_garden(k: Look):
    c, rng = k.c, k.rng

    def cypress(x, base, h, w):
        return (
            f'<path d="M{_f(x)} {_f(base)} C{_f(x - w)} {_f(base - h * 0.3)} {_f(x - w * 0.55)} {_f(base - h * 0.78)} {_f(x)} {_f(base - h)} '
            f'C{_f(x + w * 0.55)} {_f(base - h * 0.78)} {_f(x + w)} {_f(base - h * 0.3)} {_f(x)} {_f(base)} Z" fill="{c["art"]}"/>'
            f'<path d="M{_f(x)} {_f(base - 6)} V{_f(base - h * 0.85)}" stroke="{c["line"]}" stroke-width="1" opacity=".5"/>'
        )

    def palm(x, base, h):
        top = (x + 26, base - h)
        fronds = []
        for a in (-150, -120, -90, -60, -30, -170, -10):
            r = h * 0.38
            ex = top[0] + r * math.cos(math.radians(a))
            ey = top[1] + r * math.sin(math.radians(a)) + r * 0.35
            mx = top[0] + r * 0.5 * math.cos(math.radians(a))
            my = top[1] + r * 0.5 * math.sin(math.radians(a)) - 18
            fronds.append(
                f'<path d="M{_f(top[0])} {_f(top[1])} Q{_f(mx)} {_f(my - 12)} {_f(ex)} {_f(ey)} Q{_f(mx)} {_f(my + 8)} {_f(top[0])} {_f(top[1])} Z" fill="{c["art"]}"/>'
            )
        trunk = f'<path d="M{_f(x)} {_f(base)} Q{_f(x - 6)} {_f(base - h * 0.5)} {_f(top[0])} {_f(top[1])}" stroke="{c["art"]}" stroke-width="9" fill="none"/>'
        return trunk + "".join(fronds)

    half = (
        palm(30, 1000, 430 + rng.random() * 60)
        + cypress(112, 930, 400, 34)
        + cypress(70, 960, 300, 28)
        + cypress(126, 600, 170, 20)
        + cypress(100, 470, 130, 16)
        + rosette(100, 870, 40, 12, c["line"], c["art2"], 1.2)
        + f'<ellipse cx="96" cy="{_f(k.pcy)}" rx="44" ry="12" fill="url(#waterG)" stroke="{c["line"]}" stroke-width="1.2"/>'
        + "".join(
            f'<path d="M96 {_f(k.pcy - 4)} q{dx} -40 {dx * 2} -4" fill="none" stroke="{c["hi"]}" stroke-width="1.6" opacity=".8"/>'
            for dx in (-12, -6, 6, 12)
        )
    )
    channel = (
        f'<rect x="512" y="0" width="56" height="1080" fill="url(#waterG)" stroke="{c["line"]}" stroke-width="1.2"/>'
        f'<rect x="0" y="{_f(k.pcy - 22)}" width="1080" height="44" fill="url(#waterG)" stroke="{c["line"]}" stroke-width="1.2"/>'
    )
    hedges = "".join(
        f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="16" fill="none" stroke="{c["line"]}" stroke-width="1.2" opacity=".6"/>'
        for x, y, w, h in (
            (40, 160, 440, 360),
            (600, 160, 440, 360),
            (40, 640, 440, 400),
            (600, 640, 440, 400),
        )
    )
    stars = sparkles(rng, (20, 20, 1060, 300), 26, c["hi"]) if c["dark"] else ""
    back = k.field("V") + k.orn(c["line_op"] * 0.8) + stars
    front = channel + hedges + k.sil(half + f'<g transform="matrix(-1 0 0 1 1080 0)">{half}</g>')
    return back, front


def fam_kufic(k: Look):
    c = k.c
    u = 38 * (0.8 + 0.2 * k.scale)
    sw = u * 0.16
    maze = (
        f'<pattern id="kmaze" width="{_f(u)}" height="{_f(u)}" patternUnits="userSpaceOnUse">'
        f'<path d="M{_f(u * 0.1)} {_f(u * 0.9)} V{_f(u * 0.1)} H{_f(u * 0.9)} V{_f(u * 0.9)} H{_f(u * 0.3)} V{_f(u * 0.3)} '
        f'H{_f(u * 0.7)} V{_f(u * 0.7)} H{_f(u * 0.5)}" fill="none" stroke="{c["line"]}" stroke-width="{_f(sw)}" stroke-linecap="square"/>'
        f"</pattern>"
    )
    band_d = "M34 34 H1046 V1046 H34 Z M112 112 V968 H968 V112 Z"
    out = [
        maze,
        f'<path d="{band_d}" fill="{c["art"]}" fill-rule="evenodd"/>',
        f'<path d="{band_d}" fill="url(#kmaze)" fill-rule="evenodd" opacity=".85"/>',
        f'<rect x="34" y="34" width="1012" height="1012" fill="none" stroke="{c["line"]}" stroke-width="3"/>',
        f'<rect x="112" y="112" width="856" height="856" fill="none" stroke="{c["line"]}" stroke-width="3"/>',
        f'<rect x="124" y="124" width="832" height="832" fill="none" stroke="{c["line"]}" stroke-width="1.2" opacity=".8"/>',
    ]
    for x, y in ((73, 73), (1007, 73), (73, 1007), (1007, 1007)):
        out.append(
            f'<rect x="{x - 44}" y="{y - 44}" width="88" height="88" fill="{c["art2"]}" stroke="{c["line"]}" stroke-width="2"/>'
            f'<rect x="{x - 26}" y="{y - 26}" width="52" height="52" transform="rotate(45 {x} {y})" fill="none" stroke="{c["line"]}" stroke-width="2"/>'
            f'<polygon points="{star8(x, y, 16)}" fill="{c["line"]}"/>'
        )
    chain = []
    for i in range(23):
        t = 150 + i * 35
        for x, y in ((t, 140), (140, t), (940, t)):
            chain.append(
                f'<rect x="{_f(x - 6)}" y="{_f(y - 6)}" width="12" height="12" transform="rotate(45 {_f(x)} {_f(y)})" fill="none" stroke="{c["line"]}" stroke-width="1.2" opacity=".7"/>'
            )
    back = k.field("R") + k.orn(c["line_op"] * 0.7)
    return back, k.sil("".join(out)) + "".join(chain)


def fam_dome(k: Look):
    c, rng = k.c, k.rng
    cx, cy, r0 = k.pcx, k.pcy, k.prad + 28
    n = rng.choice([16, 20, 24])
    out = []
    radii = [r0 + 40 * i * (1 + 0.12 * i) for i in range(1, 12)]
    for i, r in enumerate(radii):
        if r > 900:
            break
        out.append(
            f'<circle cx="{_f(cx)}" cy="{_f(cy)}" r="{_f(r)}" fill="none" stroke="{c["line"]}" stroke-width="{1.6 if i % 3 == 0 else 0.9}" opacity=".5"/>'
        )
    for i in range(n):
        a = 360 * i / n
        out.append(
            f'<g transform="rotate({_f(a)} {_f(cx)} {_f(cy)})">'
            f'<path d="M{_f(cx - 4)} {_f(cy - r0)} L{_f(cx - 14)} {_f(cy - 900)} M{_f(cx + 4)} {_f(cy - r0)} L{_f(cx + 14)} {_f(cy - 900)}" '
            f'stroke="{c["line"]}" stroke-width="1.4" opacity=".75"/>'
            f'<path d="{arch_path(cx - 18, cx + 18, cy - 600, cy - 640, cy - 690)}" fill="{c["hi"]}" opacity=".35" '
            f'transform="rotate({_f(180 / n)} {_f(cx)} {_f(cy)})"/></g>'
        )
    for i in range(n * 3):
        a = math.radians(360 * (i + 0.5) / (n * 3) + rng.random() * 3)
        r = r0 + 60 + rng.random() * 420
        out.append(
            f'<polygon points="{star8(cx + r * math.cos(a), cy + r * math.sin(a), 4 + rng.random() * 6)}" fill="{c["hi"]}" opacity="{0.4 + rng.random() * 0.5:.2f}"/>'
        )
    oculus = (
        f'<circle cx="{_f(cx)}" cy="{_f(cy)}" r="{_f(r0)}" fill="none" stroke="{c["hi"]}" stroke-width="18" opacity=".35" filter="url(#haze)"/>'
        f'<circle cx="{_f(cx)}" cy="{_f(cy)}" r="{_f(r0 - 8)}" fill="none" stroke="{c["line"]}" stroke-width="2.4"/>'
    )
    dome = f'<circle cx="{_f(cx)}" cy="{_f(cy)}" r="900" fill="url(#fieldR)"/>'
    return dome + k.orn(c["line_op"] * 0.5), "".join(out) + oculus


def fam_gates(k: Look):
    c, rng = k.c, k.rng
    kinds = [s for s in ("fourcentred", "horseshoe", "multifoil", "arch") if s != k.kind]
    rng.shuffle(kinds)
    out = []
    steps = [(220, kinds[0]), (150, kinds[1]), (82, kinds[2]), (30, k.kind)]
    for i, (m, kind) in enumerate(steps):
        x0, y0, x1, y1 = inflate(k.pbox, m)
        box = (x0, y0, x1, 1100) if i < 3 else (x0, y0, x1, y1)
        d = panel_shape(kind, box)["d"]
        if i < 3:
            fill = c["art"] if i % 2 == 0 else c["art2"]
            out.append(f'<path d="{d}" fill="{fill}" stroke="{c["line"]}" stroke-width="2.4"/>')
            out.append(k.orn(c["line_op"] * 1.3, d))
            inner = panel_shape(kind, (x0 + 10, y0 + 10, x1 - 10, 1100))["d"]
            out.append(
                f'<path d="{inner}" fill="none" stroke="{c["line"]}" stroke-width="1" opacity=".7"/>'
            )
        else:
            out.append(f'<path d="{d}" fill="url(#fieldR)" stroke="{c["line"]}" stroke-width="2"/>')
            out.append(
                f'<ellipse cx="{_f(k.pcx)}" cy="{_f(k.pcy)}" rx="380" ry="420" fill="url(#glowG)"/>'
            )
    stars = sparkles(rng, (20, 20, 1060, 260), 24, c["hi"]) if c["dark"] else ""
    return k.field("V") + stars, k.sil("".join(out))


def fam_minimal(k: Look):
    c = k.c
    color = c["f_rule"]
    y = k.win[1] - 6
    line = (
        f'<path d="M330 {y} H500 M580 {y} H750" stroke="{color}" stroke-width="1.4"/>'
        f'<polygon points="{star8(540, y, 16)}" fill="none" stroke="{color}" stroke-width="1.6"/>'
        f'<polygon points="{star8(540, y, 7)}" fill="{color}"/>'
        + "".join(
            f'<rect x="{_f(x - 4)}" y="{y - 4}" width="8" height="8" transform="rotate(45 {_f(x)} {y})" fill="{color}"/>'
            for x in (512, 568, 330, 750)
        )
    )
    return k.field("R"), line


def fam_embroidered(k: Look):
    c = k.c
    thread = c["line"]
    out = [
        '<rect width="1080" height="1080" fill="url(#linen)"/>',
        f'<rect x="30" y="30" width="1020" height="1020" fill="none" stroke="{thread}" stroke-width="3" stroke-dasharray="10 7" stroke-linecap="round"/>',
        f'<rect x="44" y="44" width="992" height="992" fill="none" stroke="{c["art2"] if c["dark"] else T}" stroke-width="2" stroke-dasharray="4 5"/>',
    ]
    motif = [
        "....#....",
        "...###...",
        "..##.##..",
        ".##.#.##.",
        "##.###.##",
        ".##.#.##.",
        "..##.##..",
        "...###...",
        "....#....",
    ]

    def cross_motif(x0, y0, cell, color):
        bits = []
        for j, row in enumerate(motif):
            for i, ch in enumerate(row):
                if ch == "#":
                    x, y = x0 + i * cell, y0 + j * cell
                    bits.append(
                        f"M{_f(x)} {_f(y)} l{_f(cell)} {_f(cell)} M{_f(x + cell)} {_f(y)} l{_f(-cell)} {_f(cell)}"
                    )
        return (
            f'<path d="{" ".join(bits)}" stroke="{color}" stroke-width="2" stroke-linecap="round"/>'
        )

    cell = 11
    span = cell * 9
    for x, y in ((70, 70), (1010 - span, 70), (64, 540 - span / 2), (1016 - span, 540 - span / 2)):
        out.append(cross_motif(x, y, cell, thread))
    for i in range(12):
        x = 200 + i * 62
        out.append(cross_motif(x, 64, 5, c["art2"] if not c["dark"] else c["hi"]) if i % 2 else "")
    return k.field("R"), "".join(out)


def fam_dunes(k: Look):
    c, rng = k.c, k.rng
    side = (
        1 if k.d["logo"] == "stamp" else rng.choice([-1, 1])
    )  # keep the moon clear of a corner logo
    mx = 540 + side * 350
    moon = (
        f'<circle cx="{mx}" cy="150" r="250" fill="url(#glowG)"/>'
        f'<circle cx="{mx}" cy="150" r="86" fill="{c["moon"]}" opacity=".95"/>'
        f'<circle cx="{mx}" cy="150" r="86" fill="url(#orn)" opacity=".25"/>'
    )
    stars = sparkles(rng, (20, 20, 1060, 640), 52, c["hi"], c["line"])
    dunes = []
    fills = [(c["art2"], 0.55), (c["art2"], 1.0), (c["art"], 0.8), (c["art"], 1.0)]
    for i, base in enumerate((640, 740, 850, 960)):
        a = rng.uniform(-60, 60)
        b = rng.uniform(-50, 50)
        d = (
            f"M0 {_f(base + a)} C270 {_f(base - 80 + b)} 540 {_f(base + 60 - a)} 760 {_f(base - 20 + b)} "
            f"S1000 {_f(base - 70)} 1080 {_f(base - 30 + a / 2)} L1080 1080 L0 1080 Z"
        )
        col, op = fills[i]
        dunes.append(f'<path d="{d}" fill="{col}" opacity="{op}"/>')
        dunes.append(
            f'<path d="M0 {_f(base + a)} C270 {_f(base - 80 + b)} 540 {_f(base + 60 - a)} 760 {_f(base - 20 + b)} '
            f'S1000 {_f(base - 70)} 1080 {_f(base - 30 + a / 2)}" fill="none" stroke="{c["hi"]}" stroke-width="1.6" opacity=".4"/>'
        )
        if i == 0:
            dunes.append(
                masjid(540 - side * 340, base + 18, 0.33, c["art2"], variant=rng.randrange(4))
            )
    back = k.field("V") + stars + moon
    return back, k.sil("".join(dunes))


# ---------------------------------------------------------------- modern families (2.9.32)
#
# One bold idea each, drawn in flat colour on a calm field: nothing repeats
# as a border or tile, and the middle stays quiet for the words.


def _tone(c: dict, alpha: float) -> str:
    """A tone-on-tone colour that reads on the field without fighting text."""
    return rgba(c["hi"] if c["dark"] else c["line"], alpha)


def fam_aurora(k: Look):
    c, rng = k.c, k.rng
    a, b, d = c["pop"]
    spots = [(90, 140, 330, a), (1010, 330, 300, b), (180, 1040, 360, b), (980, 1000, 260, a)]
    rng.shuffle(spots)
    strength = 0.75 if c["dark"] else 0.6
    blobs = "".join(
        f'<circle cx="{x}" cy="{y}" r="{r}" fill="{col}" opacity="{strength:.2f}"/>'
        for x, y, r, col in spots[:3]
    )
    return k.field("C") + f'<g filter="url(#bloom)">{blobs}</g>', ""


def fam_archway(k: Look):
    c = k.c
    x0, y0, x1, _ = k.pbox
    col = c["f_accent"]
    rings = "".join(
        f'<path d="{four_centred_path(x0 - m, x1 + m, 1120, y0 + 150, y0 - m * 1.1) if k.kind == "fourcentred" else arch_path(x0 - m, x1 + m, 1120, y0 + (x1 - x0) * 0.42, y0 - m)}" '
        f'fill="none" stroke="{col}" stroke-width="{2.5 if i == 0 else 1.5}" opacity="{0.9 - i * 0.3:.2f}"/>'
        for i, m in enumerate((34, 70))
    )
    return k.field("C"), rings


def fam_orbits(k: Look):
    c, rng = k.c, k.rng
    cx, cy = rng.choice([(1000, 90), (80, 120), (1040, 1000), (60, 980)])
    rings, dots = [], []
    for i, r in enumerate(range(140, 1500, 95)):
        rings.append(
            f'<circle cx="{cx}" cy="{cy}" r="{r}" fill="none" stroke="{_tone(c, 0.34)}" stroke-width="{2 if i % 3 else 3}"/>'
        )
        if i % 2 == 0 and i < 12:
            ang = math.radians(rng.uniform(0, 360))
            x, y = cx + r * math.cos(ang), cy + r * math.sin(ang)
            if 0 < x < 1080 and 0 < y < 1080:
                dots.append(
                    f'<circle cx="{_f(x)}" cy="{_f(y)}" r="{rng.choice([6, 9, 12])}" fill="{c["pop"][i % 2]}"/>'
                )
    return k.field("C") + "".join(rings), "".join(dots)


def fam_contour(k: Look):
    c, rng = k.c, k.rng
    amp, phase = rng.uniform(30, 55), rng.uniform(0, 6.28)
    paths = []
    for i in range(16):
        y = -20 + i * 72
        pts = " ".join(
            f"L{x} {_f(y + amp * math.sin(x / 170 + phase + i * 0.35))}" for x in range(0, 1101, 20)
        )
        paths.append(
            f'<path d="M{pts[1:]}" fill="none" stroke="{_tone(c, 0.3)}" stroke-width="{3 if i % 4 == 0 else 1.6}"/>'
        )
    return k.field("C") + "".join(paths), ""


def fam_bigstar(k: Look):
    c, rng = k.c, k.rng
    # One huge eight-point star of two squares, rising from the bottom edge
    # and cropped by it, in outline: not a centred, filled ornament.
    cx, cy = 540, rng.choice([1080, 1120])
    out = []
    for r, width, op in ((620, 3, 0.75), (580, 1.5, 0.5)):
        for rot in (0, 45):
            out.append(
                f'<rect x="{cx - r * 0.707:.0f}" y="{cy - r * 0.707:.0f}" width="{r * 1.414:.0f}" height="{r * 1.414:.0f}" '
                f'transform="rotate({rot} {cx} {cy})" fill="none" stroke="{c["motif"]}" stroke-width="{width}" opacity="{op}"/>'
            )
    return (
        k.field("C")
        + f'<circle cx="{cx}" cy="{cy}" r="430" fill="{_tone(c, 0.1)}"/>'
        + "".join(out),
        "",
    )


def fam_halftone(k: Look):
    c, rng = k.c, k.rng
    corners = rng.choice([((0, 0), (1080, 1080)), ((1080, 0), (0, 1080))])
    dots = []
    step = 34
    for gy in range(step // 2, 1080, step):
        for gx in range(step // 2, 1080, step):
            r = max(0.0, max(1 - math.dist((gx, gy), corner) / 640 for corner in corners) * 12)
            if r > 1:
                dots.append(f'<circle cx="{gx}" cy="{gy}" r="{_f(r)}"/>')
    return k.field("C") + f'<g fill="{c["f_accent"]}" opacity=".55">{"".join(dots)}</g>', ""


def fam_numeral(k: Look):
    c, rng = k.c, k.rng
    side = rng.choice([1, -1])
    cx = 540 + side * 470
    return (
        k.field("C")
        + f'<circle cx="{cx}" cy="140" r="330" fill="{_tone(c, 0.12)}"/>'
        + f'<circle cx="{1080 - cx}" cy="1000" r="230" fill="{_tone(c, 0.08)}"/>',
        "",
    )


def fam_glass(k: Look):
    c, rng = k.c, k.rng
    a, b, _ = c["pop"]
    flip = rng.choice([False, True])
    p1, p2 = ((210, 250), (880, 860)) if not flip else ((880, 250), (210, 860))
    shapes = (
        f'<circle cx="{p1[0]}" cy="{p1[1]}" r="250" fill="{a}"/>'
        f'<circle cx="{p2[0]}" cy="{p2[1]}" r="300" fill="{b}"/>'
        f'<circle cx="{p2[0]}" cy="{p1[1] + 80}" r="90" fill="none" stroke="{c["f_accent"]}" stroke-width="3"/>'
    )
    return k.field("C") + shapes, ""


def fam_horizon(k: Look):
    c = k.c
    cy, r = 560, 450
    stripes = "".join(
        f'<rect x="0" y="{cy + 150 + i * 60}" width="1080" height="{10 + i * 7}" fill="url(#fieldC)"/>'
        for i in range(5)
    )
    return (
        k.field("C")
        + f'<circle cx="540" cy="{cy}" r="{r}" fill="{_tone(c, 0.13)}"/>'
        + stripes
        + f'<path d="M0 {cy + 150} H1080" stroke="{c["f_accent"]}" stroke-width="2" opacity=".6"/>',
        "",
    )


def fam_monoline(k: Look):
    c = k.c
    arches = "".join(
        f'<path d="{arch_path(540 - w, 540 + w, 1100, 150 + (500 - w) * 0.9 + w * 0.85, 150 + (500 - w) * 0.9)}" fill="none" '
        f'stroke="{_tone(c, 0.42 - i * 0.05)}" stroke-width="{3 if i == 0 else 2}"/>'
        for i, w in enumerate((500, 440, 380, 320))
    )
    return k.field("C") + arches, ""


def fam_blocks(k: Look):
    c, rng = k.c, k.rng
    a, b, d = c["pop"]
    left = rng.choice([True, False])
    m = (lambda x: x) if left else (lambda x: 1080 - x)
    sweep = 1 if left else 0
    shapes = (
        f'<path d="M{m(0)} 0 H{m(230)} A230 230 0 0 {sweep} {m(0)} 230 Z" fill="{a}"/>'
        f'<circle cx="{m(1080)}" cy="560" r="120" fill="{b}" opacity=".9"/>'
        f'<rect x="{min(m(30), m(130))}" y="930" width="100" height="100" fill="none" stroke="{c["f_accent"]}" stroke-width="3"/>'
        f'<path d="M{m(940)} 0 V{140} A140 140 0 0 {1 - sweep} {m(800)} 0 Z" fill="{_tone(c, 0.18)}"/>'
    )
    return k.field("C"), shapes


def fam_ribbons(k: Look):
    c, rng = k.c, k.rng
    a, b, _ = c["pop"]
    lift = rng.uniform(-60, 60)
    grad = (
        f'<linearGradient id="rib1" x1="0" y1="0" x2="1" y2="0"><stop offset="0" stop-color="{a}"/>'
        f'<stop offset="1" stop-color="{a}" stop-opacity="0"/></linearGradient>'
        f'<linearGradient id="rib2" x1="1" y1="0" x2="0" y2="0"><stop offset="0" stop-color="{b}"/>'
        f'<stop offset="1" stop-color="{b}" stop-opacity="0"/></linearGradient>'
    )
    bands = (
        f'<path d="M-60 {_f(330 + lift)} C260 {_f(60 + lift)}, 520 {_f(250 + lift)}, 900 -40" fill="none" stroke="url(#rib1)" stroke-width="120" stroke-linecap="round" opacity=".85"/>'
        f'<path d="M1140 {_f(760 - lift)} C820 {_f(1060 - lift)}, 560 {_f(860 - lift)}, 200 1140" fill="none" stroke="url(#rib2)" stroke-width="150" stroke-linecap="round" opacity=".8"/>'
        f'<path d="M-60 {_f(400 + lift)} C260 {_f(130 + lift)}, 520 {_f(320 + lift)}, 900 30" fill="none" stroke="{c["f_accent"]}" stroke-width="2" opacity=".5"/>'
    )
    return f"<defs>{grad}</defs>" + k.field("C") + bands, ""


def fam_dotgrid(k: Look):
    c, rng = k.c, k.rng
    cx, cy = rng.choice([(930, 960), (150, 960)])  # the top corners are for the motif
    return (
        k.field("C")
        + f'<pattern id="grid" width="30" height="30" patternUnits="userSpaceOnUse"><circle cx="15" cy="15" r="2.2" fill="{_tone(c, 0.6)}"/></pattern>'
        + '<rect width="1080" height="1080" fill="url(#grid)" mask="url(#edgeMask)"/>'
        + f'<circle cx="{cx}" cy="{cy}" r="120" fill="none" stroke="{c["pop"][0]}" stroke-width="4"/>'
        + f'<circle cx="{cx}" cy="{cy}" r="40" fill="{c["pop"][1]}"/>',
        "",
    )


def fam_neon(k: Look):
    c = k.c
    d = arch_path(130, 950, 975, 520, 150)
    glow = (
        f'<path d="{d}" fill="none" stroke="{T}" stroke-width="16" filter="url(#neon)" opacity=".9"/>'
        f'<path d="{d}" fill="none" stroke="{L}" stroke-width="4"/>'
        f'<path d="{arch_path(156, 924, 975, 530, 180)}" fill="none" stroke="{T}" stroke-width="1.5" opacity=".6"/>'
    )
    return k.field(
        "C"
    ) + f'<ellipse cx="540" cy="560" rx="520" ry="460" fill="{rgba(c["hi"], 0.06)}"/>', glow


def fam_curve(k: Look):
    c = k.c
    cap = c["bg1"] if c["bg1"] != c["calm"] else c["bg0"]
    if cap == c["calm"] or not c["dark"]:
        cap = L if not c["dark"] else rgba(T, 0.4)
    elif c["dark"]:
        cap = rgba(T, 0.4)
    return (
        k.field("C")
        + f'<circle cx="540" cy="-1535" r="1700" fill="{cap}"/>'
        + f'<circle cx="540" cy="-1535" r="1722" fill="none" stroke="{c["f_accent"]}" stroke-width="2.5" opacity=".7"/>',
        "",
    )


FAMILY_ART = {
    "aurora": fam_aurora,
    "archway": fam_archway,
    "orbits": fam_orbits,
    "contour": fam_contour,
    "bigstar": fam_bigstar,
    "halftone": fam_halftone,
    "numeral": fam_numeral,
    "glass": fam_glass,
    "horizon": fam_horizon,
    "monoline": fam_monoline,
    "blocks": fam_blocks,
    "ribbons": fam_ribbons,
    "dotgrid": fam_dotgrid,
    "neon": fam_neon,
    "curve": fam_curve,
    "rosette": fam_rosette,
    "mashrabiya": fam_mashrabiya,
    "muqarnas": fam_muqarnas,
    "courtyard": fam_courtyard,
    "rug": fam_rug,
    "zellige": fam_zellige,
    "crescent": fam_crescent,
    "lanterns": fam_lanterns,
    "colonnade": fam_colonnade,
    "shamsa": fam_shamsa,
    "reflection": fam_reflection,
    "garden": fam_garden,
    "kufic": fam_kufic,
    "dome": fam_dome,
    "gates": fam_gates,
    "minimal": fam_minimal,
    "embroidered": fam_embroidered,
    "dunes": fam_dunes,
}


# ---------------------------------------------------------------- light, panel, texture


def light_layer(k: Look) -> str:
    c, kind, rng = k.c, k.d["light"], random.Random(k.d["seed"] + 5)
    if kind == "glow":
        return f'<ellipse cx="{_f(k.pcx)}" cy="{_f(k.pcy)}" rx="640" ry="620" fill="url(#glowG)"/>'
    if kind == "top":
        return (
            f'<linearGradient id="topL" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="{c["hi"]}" stop-opacity=".38"/>'
            f'<stop offset=".55" stop-color="{c["hi"]}" stop-opacity="0"/></linearGradient>'
            f'<rect width="1080" height="1080" fill="url(#topL)"/>'
            + "".join(
                f'<polygon points="{x},0 {x + 90},0 {x + 90 + sk},1080 {x - 60 + sk},1080" fill="{c["hi"]}" opacity=".06"/>'
                for x, sk in ((330, -120), (490, 0), (650, 120))
            )
        )
    if kind == "side":
        left = rng.random() < 0.5
        x1, x2 = ("0", "1") if left else ("1", "0")
        cxm = 120 if left else 960
        return (
            f'<linearGradient id="sideL" x1="{x1}" y1="0" x2="{x2}" y2="0"><stop offset="0" stop-color="{c["hi"]}" stop-opacity=".34"/>'
            f'<stop offset=".6" stop-color="{c["hi"]}" stop-opacity="0"/></linearGradient>'
            f'<rect width="1080" height="1080" fill="url(#sideL)"/>'
            f'<circle cx="{cxm}" cy="260" r="300" fill="url(#glowG)"/>'
        )
    if kind == "lanterns":
        spots = [(150, 260), (930, 300), (130, 820), (950, 780), (540, 120)]
        rng.shuffle(spots)
        return "".join(
            f'<circle cx="{x}" cy="{y}" r="210" fill="url(#glowG)"/>' for x, y in spots[:4]
        )
    if kind == "rim":
        return '<rect width="1080" height="1080" fill="url(#rimG)"/>'
    return ""


def panel_layer(k: Look) -> str:
    """The panel holding the text, in the chosen treatment."""
    c, d = k.c, k.d
    depth = d["depth"]
    if k.kind == "none":
        tx, ty, tw, th = k.text
        if k.modern:
            return (
                f'<ellipse cx="540" cy="{_f(ty + th / 2)}" rx="{_f(tw / 2 * 1.6)}" '
                f'ry="{_f(th / 2 * 1.45)}" fill="url(#veil)" opacity=".9"/>'
            )
        return f'<ellipse cx="540" cy="{_f(ty + th / 2)}" rx="{_f(tw / 2 * 1.75)}" ry="{_f(th / 2 * 1.75)}" fill="url(#veil)"/>'
    shape = k.shape["d"]
    shadow = {
        "flat": "",
        "layered": ' filter="url(#pshadow)"',
        "deep": ' filter="url(#pshadow2)"',
        "blur": ' filter="url(#pshadow)"',
    }[depth]
    fill = c["calm"] if k.on_field else c["panel"]
    out = []
    if k.modern:
        # Flat card, or frosted glass with a hairline: no rules or borders.
        if k.treatment == "frosted":
            glass = rgba(c["panel"], 0.93 if c["dark"] else 0.86)
            return (
                f'<clipPath id="pclip"><path d="{shape}"/></clipPath>'
                f'<g clip-path="url(#pclip)"><g filter="url(#frost)"><use href="#scene"/></g></g>'
                f'<path d="{shape}" fill="{glass}"{shadow}/>'
                f'<path d="{shape}" fill="none" stroke="{W}" stroke-width="1.5" opacity=".7"/>'
            )
        return f'<path d="{shape}" fill="{fill}"{shadow}/>'
    if k.kind == "star":
        r = k.shape["r"]
        halo = star_points(k.pcx, k.pcy, r * 1.15, 8, r * 0.98, -67.5)
        out.append(
            f'<polygon points="{halo}" fill="{c["panel2"] if not c["panel_dark"] else c["art2"]}" stroke="{c["line"]}" stroke-width="2"{shadow}/>'
        )
        out.append(
            f'<polygon points="{star_points(k.pcx, k.pcy, r * 1.08, 8, r * 0.98, -67.5)}" fill="none" stroke="{c["edge"]}" stroke-width="1"/>'
        )
    t = k.treatment
    inset1 = panel_shape(k.kind, inflate(k.pbox, -14))["d"]
    if t == "cutpaper":
        layers = [(30, c["line"]), (20, c["art2"]), (10, c["panel2"])]
        for m, col in layers:
            lay = panel_shape(
                k.kind, (k.pbox[0] - m, k.pbox[1] - m, k.pbox[2] + m, k.pbox[3] + m * 0.6)
            )["d"]
            out.append(f'<path d="{lay}" fill="{col}" filter="url(#soft)"/>')
        out.append(f'<path d="{shape}" fill="{fill}" filter="url(#soft)"/>')
    elif t == "frosted":
        glass = rgba(c["panel"], 0.84 if not c["panel_dark"] else 0.88)
        out.append(
            f'<clipPath id="pclip"><path d="{shape}"/></clipPath>'
            f'<g clip-path="url(#pclip)"><g filter="url(#frost)"><use href="#scene"/></g></g>'
            f'<path d="{shape}" fill="{glass}"{shadow}/>'
            f'<path d="{shape}" fill="url(#sheen)" opacity=".6"/>'
            f'<path d="{shape}" fill="none" stroke="{c["hi"] if c["dark"] else W}" stroke-width="2" opacity=".85"/>'
        )
    elif t == "inset":
        out.append(f'<path d="{shape}" fill="{fill}"{shadow}/>')
        out.append(f'<path d="{shape}" fill="{fill}" filter="url(#inner)"/>')
        out.append(f'<path d="{shape}" fill="none" stroke="{c["edge"]}" stroke-width="2"/>')
    elif t == "band":
        band = c["badge"] if not c["panel_dark"] else c["art2"]
        out.append(f'<path d="{shape}" fill="{band}"{shadow}/>')
        out.append(k.orn(0.85, shape).replace('fill="url(#orn)"', 'fill="url(#bandorn)"'))
        out.append(f'<path d="{shape}" fill="none" stroke="{c["edge"]}" stroke-width="2"/>')
        out.append(
            f'<path d="{k.inner["d"]}" fill="{fill}" stroke="{c["edge"]}" stroke-width="2"/>'
        )
    elif t == "outline":
        out.append(f'<path d="{shape}" fill="{fill}"/>')
        out.append(f'<path d="{shape}" fill="none" stroke="{c["line"]}" stroke-width="3.5"/>')
        out.append(
            f'<path d="{inset1}" fill="none" stroke="{c["line"]}" stroke-width="1.2" opacity=".85"/>'
        )
    else:  # solid, double
        out.append(f'<path d="{shape}" fill="{fill}"{shadow}/>')
        if t == "double":
            out.append(
                f'<path d="{shape}" fill="none" stroke="{c["line"] if not c["dark"] else c["edge"]}" stroke-width="5"/>'
            )
            out.append(
                f'<path d="{inset1}" fill="none" stroke="{c["p_rule"]}" stroke-width="1.5"/>'
            )
        else:
            out.append(f'<path d="{shape}" fill="none" stroke="{c["edge"]}" stroke-width="2"/>')
    if d["light"] == "rim":
        out.append(
            f'<path d="{shape}" fill="none" stroke="{c["hi"]}" stroke-width="3" opacity=".8"/>'
        )
    return "".join(out)


def band_pattern(k: Look) -> str:
    """The ornament, in the panel text colour, for the 'band' treatment."""
    tw, th, tile = ornament_tile(k.d["ornament"], 40, k.c["badge_ring"], 1.2)
    return f'<pattern id="bandorn" width="{_f(tw)}" height="{_f(th)}" patternUnits="userSpaceOnUse">{tile}</pattern>'


def texture_layers(k: Look) -> tuple[str, str]:
    """(over the field, over everything) for the chosen texture."""
    kind, c = k.d["texture"], k.c
    shape = k.shape["d"]
    if kind == "grain":
        return "", '<rect width="1080" height="1080" fill="#FFFFFF" filter="url(#grain)"/>'
    if kind == "linen":
        panel = f'<path d="{shape}" fill="url(#linen)"/>' if shape else ""
        return '<rect width="1080" height="1080" fill="url(#linen)" opacity=".8"/>', panel
    if kind == "plaster":
        return '<rect width="1080" height="1080" fill="#FFFFFF" filter="url(#plaster)"/>', ""
    if kind == "wash":
        return (
            '<rect width="1080" height="1080" fill="#FFFFFF" filter="url(#wash)" opacity=".7"/>',
            "",
        )
    if kind == "halftone":
        return (
            f'<rect width="1080" height="1080" fill="url(#dots)" mask="url(#edgeMask)" opacity="{0.3 if c["dark"] else 0.22}"/>',
            "",
        )
    if kind == "stitch":
        over = (
            f'<rect x="22" y="22" width="1036" height="1036" rx="8" fill="none" stroke="{c["line"]}" stroke-width="2" '
            f'stroke-dasharray="8 6" opacity=".7"/>'
        )
        if shape:
            inner = panel_shape(k.kind, inflate(k.pbox, -9 if k.treatment != "band" else -39))["d"]
            col = c["f_rule"] if k.on_field else c["p_rule"]
            over += f'<path d="{inner}" fill="none" stroke="{col}" stroke-width="1.8" stroke-dasharray="7 5" opacity=".9"/>'
        return "", over
    return "", ""


# ---------------------------------------------------------------- frame (logo, badge, footer)


def logo_extras(k: Look) -> str:
    """The SVG parts of the logo presentation (ring of stars, crest wings)."""
    c, kind = k.c, k.d["logo"]
    color = c["foot"]
    if kind == "seal":
        stars = "".join(
            f'<polygon points="{star8(540 + 66 * math.cos(math.radians(a)), 100 + 66 * math.sin(math.radians(a)), 5)}" fill="{color}"/>'
            for a in range(0, 360, 24)
        )
        return (
            f'<circle cx="540" cy="100" r="78" fill="none" stroke="{color}" stroke-width="1.2" opacity=".8"/>'
            + stars
        )
    if kind == "crest":
        wing = (
            f'<path d="M598 100 H720 M604 90 Q660 70 700 90 M604 110 Q660 130 700 110" fill="none" stroke="{color}" stroke-width="1.8" stroke-linecap="round"/>'
            f'<polygon points="{star8(736, 100, 10)}" fill="{color}"/><circle cx="760" cy="100" r="3" fill="{color}"/>'
        )
        return wing + f'<g transform="matrix(-1 0 0 1 1080 0)">{wing}</g>'
    return ""


def logo_block(k: Look, logo_url: str) -> str:
    kind = k.d["logo"]
    if kind == "pill":
        return (
            f'<div class="logo pill" style="left:540px;top:60px;height:62px;transform:translateX(-50%)">'
            f'<img src="{logo_url}" alt="Muslim Wellness Network" style="width:50px;height:50px">'
            f'<span class="lw1">MUSLIM WELLNESS NETWORK</span></div>'
        )
    if kind == "stamp":
        size, x, y = 86, 128, 128
    elif kind == "seal":
        size, x, y = 92, 540, 100
    elif kind == "plate":
        return (
            f'<div class="logo plate" style="left:540px;top:60px;height:80px;transform:translateX(-50%)">'
            f'<img src="{logo_url}" alt="Muslim Wellness Network" style="width:66px;height:66px">'
            f'<span class="lw">MUSLIM<br>WELLNESS<br>NETWORK</span></div>'
        )
    else:
        size, x, y = 104, 540, 100
    img = f'<img src="{logo_url}" alt="Muslim Wellness Network" style="width:{size * 0.72:.0f}px;height:{size * 0.72:.0f}px">'
    return (
        f'<div class="logo round" style="left:{x - size / 2:.0f}px;top:{y - size / 2:.0f}px;'
        f'width:{size}px;height:{size}px">{img}</div>'
    )


def look_badge(k: Look, number: int | None) -> str:
    c, kind = k.c, k.d["number"]
    x, y = 540, k.badge_y
    label = f"{number:02d}" if number else ""
    font = FONT_PAIRS[k.d["fonts"]]["numeral"].replace('"', "'")
    on_card = k.kind != "none" and not k.on_field
    accent = c["p_accent"] if on_card else c["f_accent"]
    if kind in ("hero", "outline"):
        text = label or "10"  # the cover shows the 10 of "10 Key Takeaways"
        fs = k.number_size
        paint = (
            f'fill="{accent}"'
            if kind == "hero"
            else f'fill="none" stroke="{accent}" stroke-width="{_f(fs / 34)}"'
        )
        return (
            f'<text class="num" x="{x}" y="{_f(y)}" font-size="{fs:.0f}" font-weight="700" '
            f'font-family="{font}" letter-spacing="-2" {paint}>{text}</text>'
        )
    if kind == "index":
        if number is None:
            return ""
        return (
            f'<path d="M{x - 92} {_f(y)} H{x - 44} M{x + 44} {_f(y)} H{x + 92}" stroke="{accent}" stroke-width="2"/>'
            f'<text class="num" x="{x}" y="{_f(y)}" font-size="34" font-weight="700" font-family="{font}" '
            f'letter-spacing="3" fill="{accent}">{label}</text>'
        )
    if kind == "tab" and k.modern:
        pill = f'<rect x="{x - 58}" y="{_f(y - 27)}" width="116" height="54" rx="27" fill="{c["badge"]}"/>'
        if number is None:
            return pill + f'<circle cx="{x}" cy="{_f(y)}" r="6" fill="{c["badge_text"]}"/>'
        return pill + (
            f'<text class="num" x="{x}" y="{_f(y)}" font-size="32" font-weight="700" font-family="{font}" '
            f'fill="{c["badge_text"]}">{label}</text>'
        )
    if kind == "giant":
        tx, ty, tw, th = k.text
        dark = k.dark_text_bg()
        # Quiet enough that the words on top keep their contrast.
        fill = rgba(N, 0.5) if dark else rgba(L, 0.26)
        stroke = rgba(T, 0.32) if dark else rgba(L, 0.7)
        cy = ty + th / 2
        if number is None:
            return f'<polygon points="{star8(540, cy, min(th, tw) * 0.48)}" fill="{fill}" stroke="{stroke}" stroke-width="2"/>'
        fs = min(th * 1.02, 520)
        return f'<text class="num" x="540" y="{_f(cy)}" font-size="{fs:.0f}" font-family="{font}" fill="{fill}" stroke="{stroke}" stroke-width="3">{label}</text>'
    ring, fillc = c["badge_ring"], c["badge"]
    if kind == "star":
        shape = (
            f'<polygon points="{star8(x, y, 58)}" fill="{fillc}" stroke="{ring}" stroke-width="2.5"/>'
            f'<polygon points="{star8(x, y, 49)}" fill="none" stroke="{ring}" stroke-width="1" opacity=".8"/>'
        )
        fs, ty_ = 40, y
    elif kind == "rosette":
        shape = (
            rosette(x, y, 64, 12, ring, fillc, 1.3)
            + f'<circle cx="{x}" cy="{_f(y)}" r="38" fill="{fillc}" stroke="{ring}" stroke-width="2"/>'
        )
        fs, ty_ = 36, y
    elif kind == "arch":
        shape = (
            f'<path d="{arch_path(x - 42, x + 42, y + 54, y - 8, y - 62)}" fill="{fillc}" stroke="{ring}" stroke-width="2.5"/>'
            f'<path d="{arch_path(x - 34, x + 34, y + 46, y - 4, y - 50)}" fill="none" stroke="{ring}" stroke-width="1" opacity=".8"/>'
        )
        fs, ty_ = 38, y + 10
    elif kind == "ribbon":
        tail = f'points="{x - 92},{_f(y - 14)} {x - 138},{_f(y - 14)} {x - 120},{_f(y + 6)} {x - 138},{_f(y + 26)} {x - 92},{_f(y + 26)}"'
        shape = (
            f'<polygon {tail} fill="{fillc}" stroke="{ring}" stroke-width="1.5" opacity=".85"/>'
            f'<g transform="matrix(-1 0 0 1 1080 0)"><polygon {tail} fill="{fillc}" stroke="{ring}" stroke-width="1.5" opacity=".85"/></g>'
            f'<rect x="{x - 96}" y="{_f(y - 28)}" width="192" height="56" fill="{fillc}" stroke="{ring}" stroke-width="2"/>'
            f'<rect x="{x - 88}" y="{_f(y - 20)}" width="176" height="40" fill="none" stroke="{ring}" stroke-width="1" opacity=".8"/>'
        )
        fs, ty_ = 34, y
    elif kind == "tab":
        shape = (
            f'<rect x="{x - 70}" y="{_f(y - 28)}" width="140" height="56" rx="28" fill="{fillc}" stroke="{ring}" stroke-width="2"/>'
            f'<polygon points="{star8(x - 88, y, 9)}" fill="{fillc}" stroke="{ring}" stroke-width="1.2"/>'
            f'<polygon points="{star8(x + 88, y, 9)}" fill="{fillc}" stroke="{ring}" stroke-width="1.2"/>'
        )
        fs, ty_ = 34, y
    else:  # medallion
        shape = (
            f'<circle cx="{x}" cy="{_f(y)}" r="48" fill="{fillc}" stroke="{ring}" stroke-width="3"/>'
            f'<circle cx="{x}" cy="{_f(y)}" r="40" fill="none" stroke="{ring}" stroke-width="1" opacity=".8"/>'
        )
        fs, ty_ = 42, y
    if number is None:
        mark = f'<polygon points="{star8(x, ty_, 15)}" fill="{ring}"/><circle cx="{x}" cy="{_f(ty_)}" r="5" fill="{fillc}"/>'
    else:
        mark = f'<text class="num" x="{x}" y="{_f(ty_)}" font-size="{fs}" font-family="{font}" fill="{c["badge_text"]}">{label}</text>'
    return shape + mark


def halo_path(d: str, color: str, halo: str, width=2.4) -> str:
    return (
        f'<path d="{d}" fill="none" stroke="{halo}" stroke-width="{width + 5}" stroke-linecap="round" stroke-linejoin="round" opacity=".55"/>'
        f'<path d="{d}" fill="none" stroke="{color}" stroke-width="{width}" stroke-linecap="round" stroke-linejoin="round"/>'
    )


def look_swipe(k: Look, index: int, total: int) -> str:
    """The swipe cue at its fixed place (none on the last slide)."""
    c, kind = k.c, k.d["swipe"]
    if index >= total:
        return ""
    x, y, color, halo = k.foot_right, k.foot_y, c["foot"], c["halo"]
    if kind == "bar":
        w = 220
        x0 = 540 - w / 2
        done = w * (index + 1) / (total + 1)
        return (
            f'<path d="M{_f(x0)} {y} H{_f(x0 + w)}" stroke="{color}" stroke-width="4" stroke-linecap="round" opacity=".3"/>'
            f'<path d="M{_f(x0)} {y} H{_f(x0 + done)}" stroke="{color}" stroke-width="4" stroke-linecap="round"/>'
            + halo_path(
                f"M{_f(x0 + w + 18)} {y - 7} L{_f(x0 + w + 25)} {y} L{_f(x0 + w + 18)} {y + 7}",
                color,
                halo,
                2.4,
            )
        )
    if kind == "pill":
        return (
            f'<rect x="{x - 112}" y="{y - 19}" width="128" height="38" rx="19" fill="{halo}" fill-opacity=".35" '
            f'stroke="{color}" stroke-width="1.6"/>'
            f'<text x="{x - 62}" y="{y + 5}" text-anchor="middle" font-family="Segoe UI, sans-serif" font-weight="700" '
            f'font-size="14" letter-spacing="3" fill="{color}">SWIPE</text>'
            f'<path d="M{x - 20} {y} H{x + 2} M{x - 4} {y - 6} L{x + 2} {y} L{x - 4} {y + 6}" fill="none" '
            f'stroke="{color}" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/>'
        )
    if kind == "chevrons":
        return "".join(
            halo_path(
                f"M{x + dx - 8} {y - 12} L{x + dx + 4} {y} L{x + dx - 8} {y + 12}", color, halo, 3
            )
            for dx in (-6, 8)
        )
    if kind == "circle":
        return (
            f'<circle cx="{x}" cy="{y}" r="17" fill="{halo}" fill-opacity=".35" stroke="{color}" stroke-width="2"/>'
            + halo_path(
                f"M{x - 8} {y} H{x + 7} M{x + 1} {y - 6} L{x + 7} {y} L{x + 1} {y + 6}",
                color,
                halo,
                2.2,
            )
        )
    if kind == "word":
        return (
            f'<text x="{x - 30}" y="{y + 6}" text-anchor="end" font-family="Segoe UI, sans-serif" font-weight="700" '
            f'font-size="17" letter-spacing="4" fill="{color}" stroke="{halo}" stroke-width="4" stroke-opacity=".5" '
            f'paint-order="stroke">SWIPE</text>'
            + halo_path(
                f"M{x - 20} {y} H{x + 14} M{x + 7} {y - 7} L{x + 15} {y} L{x + 7} {y + 7}",
                color,
                halo,
                2.2,
            )
        )
    if kind == "dots":
        dots = []
        for i in range(total + 1):
            dx = 540 + (i - total / 2) * 22
            filled = i == index
            dots.append(
                f'<circle cx="{_f(dx)}" cy="{y}" r="{6 if filled else 4.2}" fill="{color if filled else "none"}" '
                f'stroke="{color}" stroke-width="1.6"/>'
            )
        bg = f'<rect x="{_f(540 - total * 11 - 18)}" y="{y - 14}" width="{_f(total * 22 + 36)}" height="28" rx="14" fill="{halo}" opacity=".35"/>'
        return (
            bg
            + "".join(dots)
            + halo_path(f"M{x - 6} {y - 10} L{x + 4} {y} L{x - 6} {y + 10}", color, halo, 2.6)
        )
    return halo_path(
        f"M{x - 17} {y} H{x + 15} M{x + 8} {y - 7} L{x + 16} {y} L{x + 8} {y + 7}", color, halo, 2.2
    )


def look_rule(ornament: str, color: str) -> str:
    """The divider under the headline, its centre drawn from the ornament system."""
    cx, cy = 115, 11
    if ornament == "none":
        return (
            f'<svg class="rule" width="64" height="6" viewBox="0 0 64 6">'
            f'<rect x="0" y="1" width="64" height="4" rx="2" fill="{color}"/></svg>'
        )
    if ornament == "girih12":
        glyph = f'<polygon points="{star_points(cx, cy, 11, 12, 7)}" fill="{color}"/>'
    elif ornament == "hexagon":
        glyph = f'<polygon points="{star_points(cx, cy, 10, 3, 10, 0)}" fill="none" stroke="{color}" stroke-width="1.6"/><circle cx="{cx}" cy="{cy}" r="3" fill="{color}"/>'
    elif ornament == "interlace":
        glyph = f'<circle cx="{cx - 5}" cy="{cy}" r="7" fill="none" stroke="{color}" stroke-width="1.6"/><circle cx="{cx + 5}" cy="{cy}" r="7" fill="none" stroke="{color}" stroke-width="1.6"/>'
    elif ornament in ("arabesque", "tazhib"):
        glyph = (
            f'<ellipse cx="{cx - 8}" cy="{cy}" rx="9" ry="4" transform="rotate(-20 {cx - 8} {cy})" fill="{color}"/>'
            f'<ellipse cx="{cx + 8}" cy="{cy}" rx="9" ry="4" transform="rotate(20 {cx + 8} {cy})" fill="{color}"/>'
            f'<circle cx="{cx}" cy="{cy}" r="3.4" fill="{color}"/>'
        )
    elif ornament == "mashrabiya":
        glyph = (
            f'<rect x="{cx - 8}" y="{cy - 8}" width="16" height="16" transform="rotate(45 {cx} {cy})" fill="none" stroke="{color}" stroke-width="1.6"/>'
            f'<circle cx="{cx}" cy="{cy}" r="4" fill="{color}"/>'
        )
    elif ornament == "scallop":
        glyph = f'<path d="M{cx - 18} {cy + 4} a6 6 0 0 1 12 0 a6 6 0 0 1 12 0 a6 6 0 0 1 12 0" fill="none" stroke="{color}" stroke-width="1.8"/>'
    else:
        glyph = f'<polygon points="{star8(cx, cy, 10)}" fill="{color}"/>'
    return (
        f'<svg class="rule" width="230" height="22" viewBox="0 0 230 22">'
        f'<line x1="0" y1="11" x2="92" y2="11" stroke="{color}" stroke-width="1.4" opacity=".8"/>'
        f'<line x1="138" y1="11" x2="230" y2="11" stroke="{color}" stroke-width="1.4" opacity=".8"/>'
        f"{glyph}</svg>"
    )


LABEL_CSS = {
    "caps": "font: 700 19px/1.2 'Segoe UI', sans-serif; letter-spacing: .3em; text-transform: uppercase;",
    "smallcaps": "font-variant: small-caps; font-size: 27px; letter-spacing: .12em; line-height: 1.1;",
    "italic": "font-style: italic; font-size: 27px; letter-spacing: .03em; line-height: 1.1;",
    "spaced": "font: 600 16px/1.2 'Segoe UI', sans-serif; letter-spacing: .5em; text-transform: uppercase;"
    " display: flex; align-items: center; gap: 16px;",
    "pill": "font: 600 16px/1 'Segoe UI', sans-serif; letter-spacing: .26em; text-transform: uppercase;"
    " display: inline-block; border: 1.5px solid currentColor; border-radius: 999px; padding: 11px 18px 10px 24px; margin-bottom: 24px;",
}

LOOK_CSS = """
.label.spaced::before, .label.spaced::after { content: ""; width: 40px; height: 1.5px; background: currentColor; opacity: .7; }
.foot.look { font: 600 19px/1 'Segoe UI', sans-serif; letter-spacing: .14em; }
.logo.pill { background: #FFFFFF; border-radius: 999px; padding: 0 28px 0 8px; gap: 12px;
  box-shadow: 0 6px 18px rgba(14,58,80,.22); }
.lw1 { font: 700 14px/1 'Segoe UI', sans-serif; letter-spacing: .22em; color: #1A5C7A; white-space: nowrap; }
"""


def layout_frame(design: dict) -> dict:
    """Where the fixed parts of a design sit (for tests and tools)."""
    design = clean_design(design) or dict(DEFAULT_DESIGN)
    if is_legacy(design):
        frame, _ = LAYOUT_BUILDERS[design["layout"]](design, mood_colors(design["mood"]))
        return frame
    if design["layout"] in FLAT_FAMILIES or design["layout"] in COMPOSITIONS:
        return flat_frame(design)
    k = Look(design)
    logo = {
        "stamp": (128, 128, 86),
        "seal": (540, 100, 92),
        "plate": (540, 100, 80),
        "pill": (540, 91, 62),
    }.get(design["logo"], (540, 100, 104))
    counter_left = design["swipe"] in ("word", "pill")
    return {
        "text": k.text,
        "cover": k.text,
        "align": "center",
        "number": (540, k.badge_y, design["number"]),
        "logo": logo,
        "arrow": (540, k.foot_y) if design["swipe"] == "bar" else (k.foot_right, k.foot_y),
        "counter": (k.foot_left, k.foot_y, "start")
        if counter_left
        else (
            (k.foot_right, k.foot_y, "end")
            if design["swipe"] in ("dots", "bar")
            else (k.foot_right - 34, k.foot_y, "end")
        ),
        "wordmark": None
        if (design["logo"] in ("plate", "pill") or design["swipe"] in ("word", "pill"))
        else (k.foot_left, k.foot_y, "start"),
        "panel": k.shape["d"],
    }


def look_page(data: dict, design: dict, logo_url: str, points_count: int = 10) -> str:
    """The HTML page of a 2.9.31 look: 11 slides sharing one background."""
    k = Look(design)
    c, d = k.c, design
    frame = layout_frame(design)
    if d["swipe"] == "dots":
        # dots sit in the middle; the counter takes the cue's place on the right
        frame["counter"] = (k.foot_right - 30, k.foot_y, "end")
    back, front = FAMILY_ART[d["layout"]](k)
    if d["depth"] == "blur":
        back = f'<g filter="url(#backblur)">{back}</g>'
    if d["depth"] in ("layered", "blur"):
        front = f'<g filter="url(#soft)">{front}</g>'
    field_tex, over_tex = texture_layers(k)
    vignette = (
        '<rect width="1080" height="1080" fill="url(#vignette)"/>' if d["depth"] == "deep" else ""
    )
    scene = back + field_tex + front + light_layer(k) + vignette
    background = '<use href="#scene"/>' + panel_layer(k) + over_tex + logo_extras(k)
    fonts = FONT_PAIRS[d["fonts"]]
    esc = html.escape
    tx, ty, tw, th = k.text
    head, ink, lab, rule_c = k.ink("head"), k.ink("ink"), k.ink("label"), k.ink("rule")
    foot, halo = c["foot"], c["halo"]
    halo_css = f"text-shadow: 0 0 6px {halo}, 0 0 3px {halo}, 0 0 1px {halo};"
    label_css = LABEL_CSS[d["label"]]
    if d["label"] in ("smallcaps", "italic"):
        label_css += f" font-family: {fonts['display']}; font-weight: 600;"
    points = list(data.get("points") or [])[:points_count]
    cover = data.get("cover") or {}
    slides = []
    for i in range(points_count + 1):
        number = i if i else None
        overlay = look_badge(k, number) + look_swipe(k, i, points_count)
        svg = (
            f'<svg width="1080" height="1080" viewBox="0 0 1080 1080" xmlns="http://www.w3.org/2000/svg">'
            f'<use href="#bgart"/>{overlay}</svg>'
        )
        parts = [svg, logo_block(k, logo_url)]
        box = f'class="tbox center" style="left:{tx}px;top:{ty}px;width:{tw}px;height:{th}px"'
        if i == 0:
            subtitle = (cover.get("subtitle") or "").strip()
            cover_font = fonts.get("cover", fonts["display"])
            parts.append(
                f'<div {box}><div class="inner">'
                f'<div class="label {d["label"]}" style="{label_css}color:{lab}">10 Key Takeaways</div>'
                f'<h1 class="title" style="font-family:{cover_font};font-weight:{fonts["weight"]};color:{head}'
                f'{";line-height:1.0" if "cover" in fonts else ""}">{esc(cover.get("title") or "")}</h1>'
                + look_rule(d["ornament"], rule_c)
                + (
                    f'<p class="subtitle" style="font-family:{fonts["display"]};font-style:italic;color:{ink}">{esc(subtitle)}</p>'
                    if subtitle
                    else ""
                )
                + "</div></div>"
            )
        else:
            point = points[i - 1] if i - 1 < len(points) else {}
            parts.append(
                f'<div {box}><div class="inner">'
                f'<h2 class="title" style="font-family:{fonts["display"]};font-weight:{fonts["weight"]};color:{head}">'
                f"{esc(point.get('title') or '')}</h2>"
                + look_rule(d["ornament"], rule_c)
                + f'<p class="body" style="font-family:{fonts["body"]};color:{ink}">{esc(point.get("body") or "")}</p>'
                "</div></div>"
            )
            x, y, anchor = frame["counter"]
            shift = {"start": "0", "middle": "-50%", "end": "-100%"}[anchor]
            parts.append(
                f'<div class="foot" style="left:{x}px;top:{y}px;transform:translate({shift},-50%);color:{foot};{halo_css}">'
                f"{i} / {points_count}</div>"
            )
        if frame.get("wordmark"):
            x, y, anchor = frame["wordmark"]
            parts.append(
                f'<div class="wm" style="left:{x}px;top:{y}px;transform:translate(0,-50%);color:{foot};{halo_css}">'
                f"MUSLIM WELLNESS NETWORK</div>"
            )
        kind = "cover" if i == 0 else "point"
        slides.append(f'<div class="slide {kind}" id="s{i}">{"".join(parts)}</div>')
    narrow = tw < 560
    js = (
        FIT_JS.replace("TMAX", "64" if narrow else "72")
        .replace("TMIN", "46")
        .replace("BMAX", "36" if narrow else "37")
        .replace("BMIN", "28")
        .replace("CMAX", "80" if narrow else "92")
    )
    hidden = (
        '<svg width="0" height="0" style="position:absolute" xmlns="http://www.w3.org/2000/svg"><defs>'
        + look_defs(k)
        + band_pattern(k)
        + f'<g id="scene">{scene}</g><g id="bgart">{background}</g>'
        + "</defs></svg>"
    )
    return (
        '<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">'
        f"<title>{esc(design_name(design))}</title><style>{CSS}{LOOK_CSS}</style></head>"
        f'<body data-look="{esc(design["layout"])}">'
        + hidden
        + "".join(slides)
        + f"<script>{js}</script></body></html>"
    )


# ---------------------------------------------------------------- flat looks (2.9.33)
#
# Flat colour, bold clean lines and very large type. Each family is one big
# Islamic shape drawn in three flat colours (field, shape, line) and a fixed
# frame: logo at the top, number in its slot, text box, counter and arrow
# centred at the foot. Nothing is blurred, shaded, textured or tiled.

# (number centre y, number size, text box (x, y, w, h), text on, number on,
#  counter on, logo place)
FLAT_GEOMETRY = {
    "flatarch": (300, 150, (190, 385, 700, 545), "shape", "shape", "shape", "top"),
    "editorial": (240, 170, (140, 370, 800, 520), "field", "field", "field", "top"),
    "flatdome": (380, 110, (220, 455, 640, 475), "shape", "shape", "shape", "corner"),
    "starcrop": (300, 140, (150, 390, 780, 540), "shape", "shape", "shape", "top"),
    "archline": (290, 150, (180, 370, 720, 560), "field", "field", "field", "top"),
    "flatcrescent": (330, 150, (150, 430, 780, 500), "field", "field", "field", "top"),
    "nested": (320, 140, (210, 395, 660, 535), "shape", "shape", "shape", "top"),
    "skyline": (215, 130, (150, 290, 780, 450), "field", "field", "shape", "top"),
    "starbadge": (322, 110, (150, 505, 780, 425), "field", "shape", "field", "top"),
}
FLAT_FOOT_Y = 1000
FLAT_ARROW_X = 652


def flat_colors(mood: str) -> tuple[str, str, str]:
    _, field, shape, line = FLAT_MOODS[mood]
    return field, shape, line


def flat_ink(bg: str) -> dict:
    """Text colours that read on a flat surface of colour ``bg``."""
    if bg in (D, N):
        return {"head": W, "ink": M, "label": L, "accent": T if bg == D else L, "foot": L}
    if bg == T:
        return {"head": D, "ink": D, "label": D, "accent": W, "foot": D}
    return {"head": D, "ink": D, "label": N, "accent": N, "foot": N}


def _star(cx, cy, r, rot=0.0) -> str:
    return star_points(cx, cy, r, 8, r * 0.7654, -90 + rot)


# ---------------------------------------------------------------- ChatGPT ornament layer (2.9.42)
#
# "Refine with ChatGPT" asks ChatGPT to look at the current slide and add its
# own flat Islamic ornament to that design. Its SVG is never used as sent:
# ``sanitize_overlay`` rebuilds it from a whitelist (simple shapes, numbers,
# the six logo colours, no text, images, scripts, links, gradients, filters or
# opacity), and ``overlay_svg`` clips it out of the logo, number, text box and
# footer so the fixed frame and readability are kept on every slide.
OVERLAY_TAGS = {"g", "path", "circle", "ellipse", "rect", "polygon", "polyline", "line"}
OVERLAY_NUMBERS = {
    "cx", "cy", "r", "rx", "ry", "x", "y", "width", "height", "x1", "y1", "x2", "y2",
    "stroke-width",
}  # fmt: skip
OVERLAY_MAX_ELEMENTS = 60
OVERLAY_MAX_CHARS = 16000
_NUMBER = re.compile(r"^-?\d+(\.\d+)?$")
_PATH = re.compile(r"^[MmLlHhVvCcSsQqTtAaZz0-9eE\s,.+\-]{1,6000}$")
_POINTS = re.compile(r"^[0-9eE\s,.+\-]{1,4000}$")
_TRANSFORM = re.compile(
    r"^(\s*(translate|rotate|scale)\(\s*-?[\d.]+(\s*[, ]\s*-?[\d.]+){0,2}\s*\)\s*)+$"
)
_LINE_STYLES = {"round", "miter", "bevel", "butt", "square"}


def _overlay_colour(value: str):
    value = value.strip().lower()
    if value == "none":
        return "none"
    for name, hex_ in PALETTE.items():
        if value in (hex_.lower(), name, name.replace("_", " "), name.replace("_", "")):
            return hex_
    return None


_PATH_TOKEN = re.compile(r"[MmLlHhVvCcSsQqTtAaZz]|[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?")
_PATH_ARGS = {"M": 2, "L": 2, "H": 1, "V": 1, "C": 6, "S": 4, "Q": 4, "T": 2, "A": 7, "Z": 0}


def _path_points(d: str) -> list:
    """End and control points of a path (they bound the curve); arcs add a
    box of their radius around the chord's middle."""
    tokens, points = _PATH_TOKEN.findall(d), []
    x = y = sx = sy = 0.0
    cmd, i = None, 0
    while i < len(tokens):
        if tokens[i].isalpha():
            cmd, i = tokens[i], i + 1
            if cmd in "Zz":
                x, y = sx, sy
            continue
        if cmd is None or cmd in "Zz":
            return []
        up, rel = cmd.upper(), cmd.islower()
        n = _PATH_ARGS[up]
        try:
            args = [float(v) for v in tokens[i : i + n]]
        except ValueError:
            return []
        if len(args) < n:
            break
        i += n
        if up == "H":
            x = args[0] + (x if rel else 0)
        elif up == "V":
            y = args[0] + (y if rel else 0)
        elif up == "A":
            ex, ey = args[5] + (x if rel else 0), args[6] + (y if rel else 0)
            r = max(abs(args[0]), abs(args[1]), math.hypot(ex - x, ey - y) / 2)
            mx, my = (x + ex) / 2, (y + ey) / 2
            points += [(mx - r, my - r), (mx + r, my + r)]
            x, y = ex, ey
        else:
            for k in range(0, n, 2):
                px, py = args[k] + (x if rel else 0), args[k + 1] + (y if rel else 0)
                points.append((px, py))
            x, y = points[-1]
            if up == "M":
                sx, sy = x, y
                cmd = "l" if rel else "L"  # later pairs are lines
        points.append((x, y))
    return points


def _matrix(transform: str):
    """A 2x3 matrix (a, b, c, d, e, f) for translate/rotate/scale lists."""
    m = (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)

    def times(p, q):
        a, b, c, d, e, f = p
        A, B, C, D, E, F = q
        return (a * A + c * B, b * A + d * B, a * C + c * D, b * C + d * D, a * E + c * F + e, b * E + d * F + f)

    for name, raw in re.findall(r"(translate|rotate|scale)\(([^)]*)\)", transform or ""):
        v = [float(n) for n in re.split(r"[\s,]+", raw.strip()) if n]
        if name == "translate":
            step = (1, 0, 0, 1, v[0], v[1] if len(v) > 1 else 0)
        elif name == "scale":
            step = (v[0], 0, 0, v[1] if len(v) > 1 else v[0], 0, 0)
        else:
            t = math.radians(v[0])
            cx, cy = (v[1], v[2]) if len(v) > 2 else (0, 0)
            cos, sin = math.cos(t), math.sin(t)
            step = (cos, sin, -sin, cos, cx - cos * cx + sin * cy, cy - sin * cx - cos * cy)
        m = times(m, step)
    return m


def _shape_box(tag, attrs):
    """The shape's box (x0, y0, x1, y1) in its own coordinates, or None."""
    num = lambda k, default=0.0: float(attrs.get(k, default))  # noqa: E731
    try:
        if tag == "circle":
            r = num("r")
            pts = [(num("cx") - r, num("cy") - r), (num("cx") + r, num("cy") + r)]
        elif tag == "ellipse":
            pts = [(num("cx") - num("rx"), num("cy") - num("ry")), (num("cx") + num("rx"), num("cy") + num("ry"))]
        elif tag == "rect":
            pts = [(num("x"), num("y")), (num("x") + num("width"), num("y") + num("height"))]
        elif tag == "line":
            pts = [(num("x1"), num("y1")), (num("x2"), num("y2"))]
        elif tag in ("polygon", "polyline"):
            v = [float(n) for n in re.split(r"[\s,]+", attrs.get("points", "").strip()) if n]
            pts = list(zip(v[0::2], v[1::2]))
        else:
            pts = _path_points(attrs.get("d", ""))
    except ValueError:
        return None
    if not pts:
        return None
    pad = float(attrs.get("stroke-width", 0)) / 2 if attrs.get("stroke") not in (None, "none") else 0
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    return (min(xs) - pad, min(ys) - pad, max(xs) + pad, max(ys) + pad)


def _apply(m, box):
    a, b, c, d, e, f = m
    x0, y0, x1, y1 = box
    corners = [(a * x + c * y + e, b * x + d * y + f) for x in (x0, x1) for y in (y0, y1)]
    xs, ys = [p[0] for p in corners], [p[1] for p in corners]
    return (min(xs), min(ys), max(xs), max(ys))


def sanitize_overlay(svg, zones=()) -> str:
    """ChatGPT's ornament rebuilt from the whitelist, or "" if nothing is
    usable. A shape touching one of ``zones`` (x, y, w, h), or off the slide,
    is dropped whole, so nothing is left cut in half (2.9.42)."""
    if not isinstance(svg, str) or not svg.strip():
        return ""
    text = re.sub(r"^```[a-z]*|```$", "", svg.strip()).strip()[:OVERLAY_MAX_CHARS]
    try:
        root = ET.fromstring(f"<g>{text}</g>")
    except ET.ParseError:
        return ""
    count = [0]

    def clear(box) -> bool:
        x0, y0, x1, y1 = box
        if x1 < 0 or y1 < 0 or x0 > 1080 or y0 > 1080:
            return False
        return not any(
            x0 < zx + zw and x1 > zx and y0 < zy + zh and y1 > zy for zx, zy, zw, zh in zones
        )

    def walk(el, inherited_fill, matrix=(1.0, 0.0, 0.0, 1.0, 0.0, 0.0)) -> str:
        tag = el.tag.split("}")[-1]
        if tag == "svg":
            return "".join(walk(child, inherited_fill, matrix) for child in el)
        if tag not in OVERLAY_TAGS or count[0] >= OVERLAY_MAX_ELEMENTS:
            return ""
        count[0] += 1
        attrs, fill = {}, inherited_fill
        for key, value in el.attrib.items():
            key, value = key.split("}")[-1], str(value).strip()
            if key in ("fill", "stroke"):
                colour = _overlay_colour(value)
                if colour is None:
                    if key == "fill":
                        return ""  # an off-palette fill: drop the element
                    continue
                attrs[key] = colour
                if key == "fill":
                    fill = colour
            elif key in OVERLAY_NUMBERS and _NUMBER.match(value):
                if key == "stroke-width":
                    value = str(min(float(value), 40))
                attrs[key] = value
            elif key == "d" and _PATH.match(value):
                attrs[key] = value
            elif key == "points" and _POINTS.match(value):
                attrs[key] = value
            elif key == "transform" and _TRANSFORM.match(value):
                attrs[key] = value
            elif key in ("stroke-linejoin", "stroke-linecap") and value in _LINE_STYLES:
                attrs[key] = value
            elif key == "fill-rule" and value in ("evenodd", "nonzero"):
                attrs[key] = value
        if tag == "rect":
            try:
                if float(attrs.get("width", 0)) * float(attrs.get("height", 0)) > 0.4 * 1080 * 1080:
                    return ""  # no repainting the whole slide
            except ValueError:
                return ""
        if tag != "g" and fill is None and "fill" not in attrs:
            attrs["fill"] = "none"  # SVG's default black is not a logo colour
        try:
            here = _matrix(attrs.get("transform", ""))
        except (ValueError, IndexError):
            return ""
        a, b, c, d, e, f = matrix
        A, B, C, D, E, F = here
        here = (a * A + c * B, b * A + d * B, a * C + c * D, b * C + d * D, a * E + c * F + e, b * E + d * F + f)
        if tag != "g":
            box = _shape_box(tag, attrs)
            if box is None or not clear(_apply(here, box)):
                count[0] -= 1  # dropped shapes do not use up the budget
                return ""
        body = "".join(walk(child, fill, here) for child in el) if tag == "g" else ""
        if tag == "g" and not body:
            return ""
        attr_text = "".join(f' {k}="{html.escape(v, quote=True)}"' for k, v in attrs.items())
        return f"<{tag}{attr_text}>{body}</{tag}>" if tag == "g" else f"<{tag}{attr_text}/>"

    return "".join(walk(child, None) for child in root)


def overlay_zones(design: dict) -> list[tuple]:
    """Boxes (x, y, w, h) the ornament layer is cut out of: text, number,
    logo and footer."""
    num_y, size, (x, y, w, h), *_rest, logo = flat_geometry(design)
    zones = [
        (x - 24, y - 24, w + 48, h + 48),
        (540 - size * 1.1, num_y - size * 0.75, size * 2.2, size * 1.5),
        (380, FLAT_FOOT_Y - 42, 330, 84),
        (0, 20, 620, 170) if logo == "corner" else (310, 30, 460, 135),
    ]
    return [tuple(round(v) for v in zone) for zone in zones]


def overlay_svg(design: dict) -> str:
    layer = design.get("overlay") or ""
    if not layer:
        return ""
    holes = "".join(f"M{x} {y}h{w}v{h}h{-w}Z" for x, y, w, h in overlay_zones(design))
    return (
        f'<clipPath id="aiclip"><path clip-rule="evenodd" d="M0 0H1080V1080H0Z{holes}"/></clipPath>'
        f'<g clip-path="url(#aiclip)">{layer}</g>'
    )


def flat_art(design: dict) -> str:
    """The background: one flat Islamic shape in the look's three colours."""
    family = design["layout"]
    if family in COMPOSITIONS:
        return compose(design)[0] + overlay_svg(design)
    field, shape, line = flat_colors(design["mood"])
    rng = random.Random(int(design["seed"]) * 7919 + 13)
    out = [f'<rect width="1080" height="1080" fill="{field}"/>']
    if family == "flatarch":
        out.append(f'<path d="{arch_path(150, 930, 1140, 470, 160)}" fill="{shape}"/>')
    elif family == "editorial":
        y = FLAT_GEOMETRY["editorial"][0] + 100
        out.append(f'<rect x="495" y="{y}" width="90" height="5" fill="{line}"/>')
        out.append(f'<polygon points="{_star(540, 935, 16)}" fill="{line}"/>')
    elif family == "flatdome":
        dome = "M0 1080 V560 H200 C200 340 380 290 540 240 C700 290 880 340 880 560 H1080 V1080 Z"
        out.append(f'<path d="{dome}" fill="{shape}"/>')
        out.append(f'<path d="M540 244 V198" stroke="{shape}" stroke-width="7"/>')
        out.append(f'<circle cx="540" cy="172" r="27" fill="{shape}"/>')
        out.append(f'<circle cx="540" cy="160" r="23" fill="{field}"/>')
    elif family == "starcrop":
        # the outline only shows near the slide edge: clear of the text and counter
        rot = rng.choice([0, 11, 22.5])
        out.append(f'<polygon points="{_star(540, 560, 900, rot)}" fill="{shape}"/>')
        out.append(
            f'<polygon points="{_star(540, 540, 720, 22.5)}" fill="none" stroke="{line}" '
            f'stroke-width="6" stroke-linejoin="round"/>'
        )
    elif family == "archline":
        out.append(
            f'<path d="{arch_path(110, 970, 1140, 430, 100)}" fill="none" stroke="{line}" '
            f'stroke-width="16" stroke-linejoin="round"/>'
        )
    elif family == "flatcrescent":
        cx, cy, r = 900, 200, 230
        out.append(f'<circle cx="{cx}" cy="{cy}" r="{r}" fill="{line}"/>')
        out.append(
            f'<circle cx="{cx - 0.33 * r:.0f}" cy="{cy + 0.23 * r:.0f}" r="{0.84 * r:.0f}" fill="{field}"/>'
        )
    elif family == "nested":
        out.append(f'<path d="{arch_path(90, 990, 1140, 470, 120)}" fill="{line}"/>')
        out.append(f'<path d="{arch_path(125, 955, 1140, 490, 160)}" fill="{field}"/>')
        out.append(f'<path d="{arch_path(160, 920, 1140, 510, 200)}" fill="{shape}"/>')
    elif family == "skyline":
        out.append(f'<circle cx="540" cy="900" r="130" fill="{line}"/>')
        out.append(masjid(540, 1050, 0.95, shape, variant=rng.randrange(4)))
        out.append(f'<rect x="0" y="1040" width="1080" height="40" fill="{shape}"/>')
    elif family == "starbadge":
        cy = FLAT_GEOMETRY["starbadge"][0]
        out.append(
            f'<polygon points="{_star(540, cy, 172)}" fill="none" stroke="{line}" stroke-width="6" stroke-linejoin="round"/>'
        )
        out.append(f'<polygon points="{_star(540, cy, 148)}" fill="{shape}"/>')
    return "".join(out)


# ---------------------------------------------------------------- the flat kit (2.9.34)
#
# A flat look is a composition (how the big shape sits on the slide) x a form
# (which Islamic shape) x an accent x a colour set. Every combination keeps the
# fixed frame: logo at the top, number in its slot, centred text box, counter
# and arrow at the foot. Nothing is blurred, shaded, textured or tiled.


def form_d(form: str, x0, y0, x1, y1, rot=0.0) -> str:
    """The outline of one Islamic form in the box (x0, y0, x1, y1). Arches,
    domes and their legs run down to ``y1``; stars, crescents and lanterns
    fill the box."""
    w, h = x1 - x0, y1 - y0
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    if form == "pointed":
        return arch_path(x0, x1, y1, y0 + w * 0.42, y0)
    if form == "round":
        return round_arch_path(x0, x1, y1, y0 + w / 2)
    if form == "horseshoe":
        # 2.9.40: a pointed (Almohad) horseshoe from two offset circles. The
        # old round one on a narrow neck read as a cloud or a keyhole.
        e = w * 0.08
        rho = w / 2 + e
        cyc = y0 + math.sqrt(rho * rho - e * e)
        foot = (cx + e - (x0 + w * 0.07)) / rho
        legs = cyc + rho * math.sqrt(1 - foot * foot)
        return (
            f"M{_f(x0 + w * 0.07)} {_f(y1)} V{_f(legs)} A{_f(rho)} {_f(rho)} 0 0 1 {_f(cx)} {_f(y0)} "
            f"A{_f(rho)} {_f(rho)} 0 0 1 {_f(x1 - w * 0.07)} {_f(legs)} V{_f(y1)} Z"
        )
    if form == "onion":
        s = y0 + w * 0.62
        k = s - y0
        return (
            f"M{_f(x0)} {_f(y1)} V{_f(s)} C{_f(x0 - w * 0.06)} {_f(s - k * 0.55)} {_f(cx - w * 0.32)} "
            f"{_f(y0 + k * 0.42)} {_f(cx)} {_f(y0)} C{_f(cx + w * 0.32)} {_f(y0 + k * 0.42)} "
            f"{_f(x1 + w * 0.06)} {_f(s - k * 0.55)} {_f(x1)} {_f(s)} V{_f(y1)} Z"
        )
    if form == "multifoil":
        # 2.9.40: a cusped (Mughal/Almohad) arch: nine small, shallow lobes
        # with sharp cusps along a pointed arch, the top lobe itself pointed.
        # The old three big round lobes read as a cloud. Still kept off
        # full-slide compositions (see COMPOSITION_FORMS and REGION_ARCHES).
        rise = w * 0.58
        s = y0 + rise
        rho = (w * w / 4 + rise * rise) / w  # left arc centre (x0 + rho, s)
        t_apex = math.acos((w / 2 - rho) / rho)
        steps = 4.5
        pts = [
            (x0 + rho + rho * math.cos(t), s - rho * math.sin(t))
            for t in (math.pi - (math.pi - t_apex) * i / steps for i in range(5))
        ]
        pts += [(cx, y0)] + [(2 * cx - x, y) for x, y in reversed(pts)]
        d = f"M{_f(x0)} {_f(y1)} V{_f(s)}"
        for (ax, ay), (bx, by) in zip(pts, pts[1:]):
            r = math.hypot(bx - ax, by - ay) * 0.78
            d += f" A{_f(r)} {_f(r)} 0 0 1 {_f(bx)} {_f(by)}"
        return d + f" V{_f(y1)} Z"
    if form == "dome":
        yb = y0 + w * 0.55
        return (
            f"M{_f(x0)} {_f(y1)} V{_f(yb)} C{_f(x0)} {_f(yb - w * 0.45)} {_f(cx - w * 0.2)} {_f(y0 + w * 0.12)} "
            f"{_f(cx)} {_f(y0)} C{_f(cx + w * 0.2)} {_f(y0 + w * 0.12)} {_f(x1)} {_f(yb - w * 0.45)} "
            f"{_f(x1)} {_f(yb)} V{_f(y1)} Z"
        )
    if form == "shallow":  # Ottoman: a wide, low dome
        return f"M{_f(x0)} {_f(y1)} A{_f(w / 2)} {_f(h)} 0 0 1 {_f(x1)} {_f(y1)} Z"
    if form == "tall":  # Mamluk: a tall, pointed dome
        return (
            f"M{_f(x0)} {_f(y1)} C{_f(x0)} {_f(y1 - h * 0.62)} {_f(cx - w * 0.12)} {_f(y0 + h * 0.24)} "
            f"{_f(cx)} {_f(y0)} C{_f(cx + w * 0.12)} {_f(y0 + h * 0.24)} {_f(x1)} {_f(y1 - h * 0.62)} "
            f"{_f(x1)} {_f(y1)} Z"
        )
    if form == "bulb":  # Mughal: a swelling onion dome on a narrow neck
        return (
            f"M{_f(x0 + w * 0.16)} {_f(y1)} C{_f(x0 - w * 0.08)} {_f(y1 - h * 0.3)} {_f(x0)} "
            f"{_f(y0 + h * 0.42)} {_f(cx)} {_f(y0)} C{_f(x1)} {_f(y0 + h * 0.42)} {_f(x1 + w * 0.08)} "
            f"{_f(y1 - h * 0.3)} {_f(x1 - w * 0.16)} {_f(y1)} Z"
        )
    if form == "pyramid":  # Maghrebi tiled roof
        return f"M{_f(x0)} {_f(y1)} L{_f(cx)} {_f(y0)} L{_f(x1)} {_f(y1)} Z"
    if form == "circle":
        r = min(w, h) / 2
        return f"M{_f(cx - r)} {_f(cy)} A{_f(r)} {_f(r)} 0 1 1 {_f(cx + r)} {_f(cy)} A{_f(r)} {_f(r)} 0 1 1 {_f(cx - r)} {_f(cy)} Z"
    if form == "star":
        pts = _star(cx, cy, min(w, h) / 2, rot).split()
        return "M" + " L".join(p.replace(",", " ") for p in pts) + " Z"
    if form == "crescent":
        # outer circle minus an offset circle; the open side faces ``rot`` degrees
        r = min(w, h) / 2
        r2, ix, iy = r * 0.84, r * 0.577, r * 0.8166
        a = math.radians(rot)

        def turn(x, y):
            return (cx + x * math.cos(a) - y * math.sin(a), cy + x * math.sin(a) + y * math.cos(a))

        (tx, ty), (bx, by) = turn(ix, -iy), turn(ix, iy)
        return (
            f"M{_f(tx)} {_f(ty)} A{_f(r)} {_f(r)} 0 1 0 {_f(bx)} {_f(by)} "
            f"A{_f(r2)} {_f(r2)} 0 1 1 {_f(tx)} {_f(ty)} Z"
        )
    if form == "lantern":
        half = [
            (0.0, 0.0),
            (0.16, 0.1),
            (0.16, 0.16),
            (0.5, 0.34),
            (0.5, 0.7),
            (0.22, 0.86),
            (0.0, 1.0),
        ]
        right = [(cx + w * x, y0 + h * y) for x, y in half]
        left = [(cx - w * x, y0 + h * y) for x, y in reversed(half[1:-1])]
        return "M" + " L".join(f"{_f(x)} {_f(y)}" for x, y in right + left) + " Z"
    raise ValueError(form)


def kit_combinations() -> int:
    """How many different flat looks (composition, region, form, accent,
    colours). Seeds, fonts and number styles multiply these further."""
    total = 0
    for comp in COMPOSITIONS:
        for region in allowed_values({"layout": comp}, "region"):
            forms = allowed_values({"layout": comp, "region": region}, "form")
            total += len(forms) * len(COMPOSITION_ACCENTS[comp])
    return total * len(FLAT_MOODS)


def _fill(d, color):
    return f'<path d="{d}" fill="{color}"/>'


def _stroke(d, color, width):
    return f'<path d="{d}" fill="none" stroke="{color}" stroke-width="{width}" stroke-linejoin="round"/>'


def _sparkles(color, spots=((80, 230, 15), (1000, 262, 11), (1000, 845, 15), (80, 880, 10))):
    return "".join(
        f'<polygon points="{star_points(x, y, s, 4, s * 0.3, -90)}" fill="{color}"/>'
        for x, y, s in spots
    )


def compose(design: dict):
    """(background SVG, geometry) of a flat-kit look. Geometry is (number
    centre y, number size, text box, text on, number on, counter on, logo)."""
    comp, form, accent = design["layout"], design["form"], design["accent"]
    if comp in SCENES:
        return scene(design)
    if comp in TEMPLATES:
        return template(design)
    F, S, Ln = flat_colors(design["mood"])
    rng = random.Random(int(design["seed"]) * 7919 + 29)
    out = [f'<rect width="1080" height="1080" fill="{F}"/>']
    dots = _sparkles(Ln) if accent == "dots" else ""
    if comp == "rise":
        box = {
            "onion": (100, 120, 980, 1140),
            "horseshoe": (100, 150, 980, 1140),
            "dome": (110, 170, 970, 1140),
            "multifoil": (140, 150, 940, 1140),
        }.get(form, (150, 150, 930, 1140))
        x0, y0, x1, y1 = box
        out.append(_fill(form_d(form, *box), S))
        if accent == "offset":
            out.append(_stroke(form_d(form, x0 + 24, y0 - 24, x1 + 24, y1 - 24), Ln, 5))
        elif accent == "double":
            out.append(_stroke(form_d(form, x0 + 28, y0 + 28, x1 - 28, y1), Ln, 4))
        out.append(dots)
        return "".join(out), (300, 150, (200, 395, 680, 535), "shape", "shape", "shape", "top")
    if comp == "frame":
        box = (110, 100, 970, 1140)
        if accent == "offset":
            out.append(_stroke(form_d(form, 132, 122, 992, 1162), S, 10))
        out.append(_stroke(form_d(form, *box), Ln, 16))
        if accent == "double":
            out.append(_stroke(form_d(form, 144, 134, 936, 1140), Ln, 4))
        out.append(dots)
        return "".join(out), (290, 150, (190, 380, 700, 550), "field", "field", "field", "cut")
    if comp == "nest":
        out.append(_fill(form_d(form, 90, 120, 990, 1140), Ln))
        out.append(_fill(form_d(form, 125, 155, 955, 1140), F))
        out.append(_fill(form_d(form, 160, 190, 920, 1140), S))
        if accent == "double":
            out.append(_stroke(form_d(form, 182, 212, 898, 1140), Ln, 4))
        out.append(dots)
        return "".join(out), (320, 140, (210, 395, 660, 535), "shape", "shape", "shape", "top")
    if comp == "split":
        top = 240  # 2.9.40: every arch now peaks at the top of its box
        out.append(_fill(form_d(form, 200, 240, 880, 1080), S))
        out.append(f'<rect x="0" y="560" width="1080" height="520" fill="{S}"/>')
        out.append(f'<path d="M540 {top + 4} V198" stroke="{S}" stroke-width="7"/>')
        out.append(
            f'<circle cx="540" cy="172" r="27" fill="{S}"/><circle cx="540" cy="160" r="23" fill="{F}"/>'
        )
        if accent == "ground":
            out.append(f'<rect x="0" y="1046" width="1080" height="34" fill="{Ln}"/>')
        out.append(dots)
        return "".join(out), (380, 110, (220, 455, 640, 475), "shape", "shape", "shape", "corner")
    if comp == "corner":
        right = rng.random() < 0.65
        mx = (lambda x: x) if right else (lambda x: 1080 - x)
        if form == "crescent":
            cx = mx(900)
            d = form_d("crescent", cx - 230, -30, cx + 230, 430, rot=145 if right else 35)
        elif form == "star":
            cx = mx(960)
            d = form_d("star", cx - 270, -130, cx + 270, 410, rot=rng.choice([0, 22.5]))
        else:
            cx = mx(930)
            out.append(f'<path d="M{cx} 0 V130" stroke="{Ln}" stroke-width="5"/>')
            d = form_d("lantern", cx - 70, 120, cx + 70, 420)
        if accent == "offset":
            out.append(
                f'<g transform="translate({-26 if right else 26} 26)">{_stroke(d, S, 6)}</g>'
            )
        out.append(_fill(d, Ln))
        if accent == "ground":
            out.append(f'<rect x="0" y="1046" width="1080" height="34" fill="{Ln}"/>')
        out.append(dots)
        return "".join(out), (340, 150, (150, 430, 780, 500), "field", "field", "field", "top")
    if comp == "badge":
        if form == "star":
            num_y, size = 340, 110
            d = form_d("star", 390, 190, 690, 490)
            ring = form_d("star", 368, 168, 712, 512)
        elif form == "lantern":
            num_y, size = 360, 80
            d = form_d("lantern", 440, 180, 640, 500)
            ring = form_d("lantern", 418, 160, 662, 520)
            out.append(f'<path d="M540 142 V180" stroke="{Ln}" stroke-width="5"/>')
        elif form == "horseshoe":
            # 2.9.40: a Maghrebi horseshoe sits in its alfiz (a square frame),
            # not in a copy of itself, which read as a cloud
            num_y, size = 345, 100
            d = form_d(form, 420, 180, 660, 480)
            ring = "M392 152 H688 V500 H392 Z"
        else:
            num_y, size = 375, 100
            d = form_d(form, 420, 180, 660, 480)
            ring = form_d(form, 400, 160, 680, 500)
        if accent == "offset":
            out.append(f'<g transform="translate(16 -16)">{_stroke(d, Ln, 4)}</g>')
        out.append(_stroke(ring, Ln, 6))
        out.append(_fill(d, S))
        if accent == "double":
            out.append(
                f'<g transform="translate(540 {num_y}) scale(.86) translate(-540 {-num_y})">{_stroke(d, Ln, 3)}</g>'
            )
        out.append(dots)
        return "".join(out), (num_y, size, (150, 520, 780, 410), "field", "shape", "field", "top")
    if comp == "pair":
        shapes = []
        if form == "lantern":
            for x in (85, 995):
                out.append(f'<path d="M{x} 0 V150" stroke="{Ln}" stroke-width="5"/>')
                shapes.append(form_d("lantern", x - 55, 140, x + 55, 420))
        elif form == "star":
            shapes = [form_d("star", -160, 380, 160, 700), form_d("star", 920, 380, 1240, 700)]
        else:
            # 2.9.40: a minaret either side, like a masjid gate. Bare arch-
            # topped bars (old pointed/round/onion saves) did not read as Islamic.
            # An offset copy behind a minaret doubles its finial: no offset here.
            out.extend(_minaret(x, 1080, 250, 56, Ln) for x in (88, 992))
        if accent == "offset" and shapes:
            out.append(f'<g transform="translate(22 -22)">{_stroke(shapes[0], S, 6)}</g>')
            out.append(f'<g transform="translate(-22 -22)">{_stroke(shapes[1], S, 6)}</g>')
        out.extend(_fill(d, Ln) for d in shapes)
        if accent == "ground":
            out.append(f'<rect x="0" y="1046" width="1080" height="34" fill="{Ln}"/>')
        if accent == "dots":
            out.append(_sparkles(Ln, ((300, 210, 12), (780, 210, 12), (540, 930, 14))))
        return "".join(out), (220, 130, (170, 300, 740, 600), "field", "field", "field", "top")
    if comp == "trio":
        if form == "star":
            centre = form_d("star", 455, 215, 625, 385)
            sides = [form_d("star", 280, 265, 390, 375), form_d("star", 690, 265, 800, 375)]
            num_y, size = 300, 64
        elif form == "lantern":
            for x, top in ((540, 170), (340, 210), (740, 210)):
                out.append(f'<path d="M{x} 150 V{top}" stroke="{Ln}" stroke-width="4"/>')
            centre = form_d("lantern", 475, 170, 605, 440)
            sides = [form_d("lantern", 300, 210, 380, 400), form_d("lantern", 700, 210, 780, 400)]
            num_y, size = 335, 52
        else:
            top = 170
            centre = form_d(form, 462, top, 618, 440)
            sides = [form_d(form, 283, top + 50, 397, 440), form_d(form, 683, top + 50, 797, 440)]
            num_y, size = 360, 64
        out.extend(_fill(d, Ln) for d in sides)
        out.append(_fill(centre, S))
        if accent == "ground":
            out.append(f'<rect x="250" y="458" width="580" height="7" rx="3.5" fill="{Ln}"/>')
        out.append(dots)
        return "".join(out), (num_y, size, (150, 485, 780, 445), "field", "shape", "field", "top")
    if comp == "horizon":
        # 2.9.40: a big moon the dome stands against, so it shows as a ring
        # round the dome; the old small one hid behind it
        out.append(f'<circle cx="540" cy="1000" r="250" fill="{Ln}"/>')
        if form == "masjid":
            out.append(masjid(540, 1050, 0.95, S, variant=rng.randrange(4)))
        else:
            out.append(_fill(form_d("dome", 360, 770, 720, 1080), S))
            out.append(f'<path d="M540 774 V735" stroke="{S}" stroke-width="6"/>')
            out.append(
                f'<circle cx="540" cy="716" r="20" fill="{S}"/><circle cx="540" cy="707" r="17" fill="{F}"/>'
            )
        out.append(f'<rect x="0" y="1040" width="1080" height="40" fill="{S}"/>')
        if accent == "ground":
            out.append(f'<rect x="0" y="1030" width="1080" height="6" fill="{Ln}"/>')
        if accent == "dots":
            out.append(
                _sparkles(Ln, ((110, 220, 15), (970, 250, 12), (180, 700, 10), (900, 690, 14)))
            )
        return "".join(out), (215, 130, (150, 290, 780, 450), "field", "field", "shape", "top")
    if comp == "column":
        out.append(f'<rect x="495" y="340" width="90" height="5" fill="{Ln}"/>')
        icon = {
            "star": form_d("star", 522, 917, 558, 953),
            "crescent": form_d("crescent", 520, 915, 560, 955, rot=-30),
            "pointed": form_d("pointed", 526, 912, 554, 956),
            "dome": form_d("dome", 520, 914, 560, 956),
        }[form]
        out.append(_fill(icon, Ln))
        if accent == "dots":
            out.append(_sparkles(Ln, ((470, 935, 7), (610, 935, 7))))
        return "".join(out), (240, 170, (140, 370, 800, 520), "field", "field", "field", "top")
    # giant: one eight-point star larger than the slide
    rot = rng.choice([0, 11, 22.5])
    out.append(f'<polygon points="{_star(540, 560, 900, rot)}" fill="{S}"/>')
    out.append(
        f'<polygon points="{_star(540, 540, 720, 22.5)}" fill="none" stroke="{Ln}" stroke-width="6" stroke-linejoin="round"/>'
    )
    if accent == "double":
        out.append(
            f'<polygon points="{_star(540, 540, 690, 22.5)}" fill="none" stroke="{Ln}" stroke-width="2.5" stroke-linejoin="round"/>'
        )
    out.append(dots)
    return "".join(out), (300, 140, (150, 390, 780, 540), "shape", "shape", "shape", "top")


# ---------------------------------------------------------------- scenes (2.9.35)
#
# Scenes put the art along the slide's edges, like a skyline poster: layered
# flat silhouettes (far, middle, front) along the bottom, lanterns hanging
# from the top, or an arch window cut out of a band of stars. The text keeps
# the open middle; nothing taller than y=780 stands between x=150 and x=930.

SCENE_MID = (150, 930)
SCENE_TEXT_TOP = 780


def _finial(cx, y, size, color) -> str:
    """A spike with a small crescent on top, standing on ``y``."""
    tip = y - size * 1.6
    return (
        f'<path d="M{_f(cx)} {_f(y)} V{_f(tip)}" stroke="{color}" stroke-width="{_f(max(2.5, size * 0.28))}"/>'
        + _fill(form_d("crescent", cx - size / 2, tip - size, cx + size / 2, tip, rot=-90), color)
    )


def _minaret(cx, base, top, w, color) -> str:
    cap = w * 1.7
    shaft = top + cap
    out = [
        f'<rect x="{_f(cx - w / 2)}" y="{_f(shaft)}" width="{_f(w)}" height="{_f(base - shaft)}" fill="{color}"/>'
    ]
    for k in (0.1, 0.42):
        y, h = shaft + (base - shaft) * k, max(5, w * 0.32)
        out.append(
            f'<polygon points="{_f(cx - w * 0.95)},{_f(y)} {_f(cx + w * 0.95)},{_f(y)} '
            f'{_f(cx + w * 0.5)},{_f(y + h * 1.8)} {_f(cx - w * 0.5)},{_f(y + h * 1.8)}" fill="{color}"/>'
        )
    out.append(
        f'<polygon points="{_f(cx - w * 0.62)},{_f(shaft + 1)} {_f(cx + w * 0.62)},{_f(shaft + 1)} {_f(cx)},{_f(top)}" fill="{color}"/>'
    )
    out.append(_finial(cx, top, max(7, w * 0.45), color))
    return "".join(out)


def _domed(cx, base, w, top, kind, color) -> str:
    """A building with one dome (``kind``: dome, onion or pointed) and a finial."""
    dw = w * 0.78
    body = min(top + dw * 0.62, base - 18)
    return (
        f'<rect x="{_f(cx - w / 2)}" y="{_f(body)}" width="{_f(w)}" height="{_f(base - body)}" fill="{color}"/>'
        + _fill(form_d(kind, cx - dw / 2, top, cx + dw / 2, body + dw * 0.12), color)
        + _finial(cx, top + 2, max(6, dw * 0.07), color)
    )


def _rect(x, y, w, h, color, rx=0) -> str:
    corner = f' rx="{_f(rx)}"' if rx else ""
    return (
        f'<rect x="{_f(x)}" y="{_f(y)}" width="{_f(w)}" height="{_f(h)}"{corner} fill="{color}"/>'
    )


def _balcony(cx, y, half, color) -> str:
    h = max(5, half * 0.34)
    return (
        f'<polygon points="{_f(cx - half)},{_f(y)} {_f(cx + half)},{_f(y)} {_f(cx + half * 0.55)},{_f(y + h * 1.8)} '
        f'{_f(cx - half * 0.55)},{_f(y + h * 1.8)}" fill="{color}"/>'
    )


def _tower_half(region, w) -> float:
    """Half the widest part of a minaret of shaft width ``w``."""
    return w * (1.15 if region == "maghrebi" else 0.95)


def _tower(region, cx, base, top, w, color) -> str:
    """A minaret in the style of ``region`` (2.9.39):
    Ottoman pencil, Mamluk three-stage, Maghrebi square tower, Persian slim
    shaft with a muqarnas balcony, Mughal shaft with a chhatri kiosk."""
    h = base - top
    if region == "mamluk":
        y1, y2, y3 = top + h * 0.5, top + h * 0.27, top + h * 0.13
        return "".join(
            [
                _rect(cx - w * 0.75, y1, w * 1.5, base - y1, color),
                _balcony(cx, y1 - 4, w * 0.95, color),
                f'<polygon points="{_f(cx - w * 0.55)},{_f(y1)} {_f(cx - w * 0.55)},{_f(y2 + 8)} {_f(cx - w * 0.4)},{_f(y2)} '
                f'{_f(cx + w * 0.4)},{_f(y2)} {_f(cx + w * 0.55)},{_f(y2 + 8)} {_f(cx + w * 0.55)},{_f(y1)}" fill="{color}"/>',
                _balcony(cx, y2 - 4, w * 0.8, color),
                _rect(cx - w * 0.36, y3, w * 0.72, y2 - y3, color),
                _fill(form_d("onion", cx - w * 0.42, top, cx + w * 0.42, y3 + 2), color),
                _finial(cx, top + 1, max(6, w * 0.4), color),
            ]
        )
    if region == "maghrebi":
        tw = w * 2.2
        shaft, lantern = top + h * 0.2, top + h * 0.08
        out = [_rect(cx - tw / 2, shaft, tw, base - shaft, color)]
        n = 4
        for i in range(n):
            out.append(
                _rect(cx - tw / 2 + i * tw / n + tw / (4 * n), shaft - 9, tw / (2 * n), 10, color)
            )
        out.append(_rect(cx - tw * 0.26, lantern, tw * 0.52, shaft - lantern, color))
        out.append(_fill(form_d("dome", cx - tw * 0.26, top, cx + tw * 0.26, lantern + 2), color))
        out.append(_finial(cx, top + 1, max(6, w * 0.4), color))
        return "".join(out)
    if region == "persian":
        band, lantern = top + h * 0.14, top + h * 0.06
        return "".join(
            [
                f'<polygon points="{_f(cx - w * 0.55)},{_f(base)} {_f(cx - w * 0.4)},{_f(band)} '
                f'{_f(cx + w * 0.4)},{_f(band)} {_f(cx + w * 0.55)},{_f(base)}" fill="{color}"/>',
                _rect(cx - w * 0.72, band - 10, w * 1.44, 12, color),
                _balcony(cx, band + 2, w * 0.72, color),
                _rect(cx - w * 0.34, lantern, w * 0.68, band - lantern - 8, color),
                _fill(form_d("dome", cx - w * 0.36, top, cx + w * 0.36, lantern + 2), color),
                _finial(cx, top + 1, max(6, w * 0.38), color),
            ]
        )
    if region == "mughal":
        deck, canopy = top + h * 0.2, top + h * 0.11
        return "".join(
            [
                f'<polygon points="{_f(cx - w * 0.55)},{_f(base)} {_f(cx - w * 0.42)},{_f(deck)} '
                f'{_f(cx + w * 0.42)},{_f(deck)} {_f(cx + w * 0.55)},{_f(base)}" fill="{color}"/>',
                _balcony(cx, top + h * 0.5, w * 0.9, color),
                _rect(cx - w * 0.75, deck - 6, w * 1.5, 8, color),
                _rect(cx - w * 0.6, canopy, w * 0.16, deck - canopy, color),
                _rect(cx + w * 0.44, canopy, w * 0.16, deck - canopy, color),
                _rect(cx - w * 0.72, canopy - 6, w * 1.44, 7, color),
                _fill(form_d("bulb", cx - w * 0.5, top, cx + w * 0.5, canopy - 5), color),
                _finial(cx, top + 1, max(6, w * 0.38), color),
            ]
        )
    return _minaret(cx, base, top, w, color)


# dome profile, dome width (share of the hall) and drum height (share of the dome)
REGION_DOMES = {
    "ottoman": ("shallow", 0.62, 0.3),  # narrower, on a drum: not a cloud
    "mamluk": ("tall", 0.56, 0.32),
    "persian": ("onion", 0.66, 0.22),
    "mughal": ("bulb", 0.6, 0.1),
}
DOME_HEIGHT = {"shallow": 0.36, "tall": 0.78, "onion": 0.86, "bulb": 0.9}


def _hall(region, cx, base, w, top, color, kind="dome") -> str:
    """A domed hall in the style of ``region``; without a region, the plain
    2.9.35 hall with a ``kind`` dome."""
    if region == "maghrebi":
        h = base - top
        roof = top + h * 0.3
        body = roof + h * 0.12
        out = [_rect(cx - w / 2, body, w, base - body, color)]
        n = max(3, int(w / 26))
        for i in range(n):
            out.append(
                _rect(cx - w / 2 + i * w / n + w / (4 * n), body - 10, w / (2 * n), 11, color)
            )
        out.append(_rect(cx - w * 0.26, roof, w * 0.52, body - roof + 1, color))
        out.append(_fill(form_d("pyramid", cx - w * 0.3, top, cx + w * 0.3, roof + 1), color))
        out.append(_finial(cx, top + 2, max(6, w * 0.05), color))
        return "".join(out)
    if region not in REGION_DOMES:
        return _domed(
            cx, base, w, top, kind if kind in ("dome", "onion", "pointed") else "dome", color
        )
    profile, share, drum = REGION_DOMES[region]
    dw = w * share
    dh = dw * DOME_HEIGHT[profile]
    room = base - top - 22
    if dh * (1 + drum) > room:
        scale = room / (dh * (1 + drum))
        dw, dh = dw * scale, dh * scale
    dome_foot = top + dh
    body = dome_foot + dh * drum
    out = [
        _rect(cx - w / 2, body, w, base - body, color),
        _rect(cx - dw * 0.46, dome_foot - 1, dw * 0.92, body - dome_foot + 2, color),
        _fill(form_d(profile, cx - dw / 2, top, cx + dw / 2, dome_foot), color),
    ]
    if region == "ottoman" and w > 90:  # half-domes on the shoulders
        for side in (-1, 1):
            hx = cx + side * w * 0.33
            out.append(
                _fill(
                    form_d("shallow", hx - w * 0.16, body - w * 0.11, hx + w * 0.16, body + 1),
                    color,
                )
            )
    if region == "mughal" and w > 90:  # chhatri kiosks on the corners
        for side in (-1, 1):
            kx = cx + side * (w / 2 - w * 0.08)
            k = w * 0.14
            out.append(_rect(kx - k / 2, body - k * 0.9, k * 0.18, k * 0.9, color))
            out.append(_rect(kx + k / 2 - k * 0.18, body - k * 0.9, k * 0.18, k * 0.9, color))
            out.append(_rect(kx - k * 0.62, body - k * 0.98, k * 1.24, 5, color))
            out.append(
                _fill(
                    form_d("bulb", kx - k * 0.45, body - k * 1.75, kx + k * 0.45, body - k * 0.96),
                    color,
                )
            )
    out.append(_finial(cx, top + 2, max(6, dw * 0.07), color))
    return "".join(out)


def _limit(a, b, top_mid, top_side):
    return top_mid if (b > SCENE_MID[0] and a < SCENE_MID[1]) else top_side


def _skyline(rng, color, base, top_mid, top_side, region, step, minarets=0.25, clear=()) -> str:
    """One flat layer of domes and minarets across the slide, drawn from the
    seed so every carousel gets its own skyline. Buildings stand apart (2.9.38),
    so each one reads on its own, and nothing is built in the `clear` x
    ranges, which are kept for palms."""

    def free(a, b):
        return not any(b > c0 and a < c1 for c0, c1 in clear)

    out = [f'<rect x="0" y="{base}" width="1080" height="{1080 - base}" fill="{color}"/>']
    x = -50 + rng.uniform(0, step * 0.6)
    while x < 1110:
        if rng.random() < minarets:
            w = rng.uniform(15, 24)
            half = _tower_half(region, w)
            cx = x + half + 6
            limit = _limit(cx - half, cx + half, top_mid, top_side)
            if base - limit > 140 and free(cx - half, cx + half):
                top = base - rng.uniform(0.78, 1.0) * (base - limit)
                out.append(
                    f'<g data-x="{_f(cx - half)} {_f(cx + half)}">{_tower(region, cx, base + 5, top, w, color)}</g>'
                )
            x = cx + half + rng.uniform(10, 22)
            continue
        w = rng.uniform(0.6, 1.35) * step
        limit = _limit(x, x + w, top_mid, top_side)
        height = min(base - limit, w * 1.5) * rng.uniform(0.55, 1.0)
        if free(x, x + w):
            out.append(
                f'<g data-x="{_f(x)} {_f(x + w)}">{_hall(region, x + w / 2, base + 5, w, base - height, color)}</g>'
            )
        x += w * rng.uniform(1.06, 1.18)
    return "".join(out)


def _masjid_group(cx, base, region, color, wide=410, minarets=True) -> str:
    """A symmetric masjid in the style of ``region``: a big dome, two side
    halls and two tall minarets far out at the sides, beside the text."""
    out = [
        _hall(region, cx - 150, base, 120, base - 120, color),
        _hall(region, cx + 150, base, 120, base - 120, color),
        _hall(region, cx, base, 270, base - 190, color),
    ]
    for x in (cx - wide, cx + wide) if minarets else ():
        limit = _limit(x - 20, x + 20, SCENE_TEXT_TOP, 470)
        out.append(_tower(region, x, base, limit + 30, 24, color))
    return "".join(out)


def _dunes(rng, color, y_mid, amp, base=1080) -> str:
    xs = [0, 270, 540, 810, 1080]
    ys = [y_mid + rng.uniform(-amp, amp) for _ in xs]
    d = f"M0 {base} V{_f(ys[0])}"
    for (x0, y0), (x1, y1) in zip(zip(xs, ys), zip(xs[1:], ys[1:])):
        d += f" C{_f(x0 + 135)} {_f(y0)} {_f(x1 - 135)} {_f(y1)} {x1} {_f(y1)}"
    return _fill(d + f" V{base} Z", color)


def _palm(x, base, h, lean, color) -> str:
    tx, ty = x + lean, base - h
    out = [
        f'<path d="M{_f(x)} {_f(base)} Q{_f(x + lean * 0.1)} {_f(base - h * 0.55)} {_f(tx)} {_f(ty)}" '
        f'fill="none" stroke="{color}" stroke-width="13" stroke-linecap="round"/>'
    ]
    length = h * 0.42
    for a in (-168, -140, -112, -68, -40, -12):
        r = math.radians(a)
        ex = tx + length * math.cos(r)
        ey = ty + length * math.sin(r) + length * 0.45 * abs(math.cos(r))
        mx, my = (tx + ex) / 2, (ty + ey) / 2
        nx, ny = -(ey - ty) / length, (ex - tx) / length
        wid = length * 0.2
        out.append(
            f'<path d="M{_f(tx)} {_f(ty)} Q{_f(mx + nx * wid)} {_f(my + ny * wid - wid)} {_f(ex)} {_f(ey)} '
            f'Q{_f(mx - nx * wid * 0.3)} {_f(my - ny * wid * 0.3)} {_f(tx)} {_f(ty)} Z" fill="{color}"/>'
        )
    return "".join(out)


# A dromedary facing right, feet on y=160, in a 200 x 160 box.
CAMEL = (
    "M30 70 C40 40 70 18 92 20 C112 22 122 44 136 54 L146 58 C154 54 158 40 163 26 "
    "C167 14 173 8 182 8 L194 11 L198 19 L184 23 C179 32 177 46 173 60 C169 76 162 86 152 92 "
    "L151 160 L144 160 L141 106 L136 106 L135 160 L128 160 L125 100 L72 100 L70 160 L63 160 "
    "L59 108 L54 108 L53 160 L46 160 L40 100 C31 95 25 84 30 70 Z"
)


def _camel(x, ground, s, color, load, guide=False) -> str:
    """A flat camel at ``x`` (its left edge) with a rider, a load or neither,
    and perhaps a guide walking ahead with the rope."""
    parts = [
        f'<path d="{CAMEL}" fill="{color}"/>',
        f'<path d="M30 74 Q22 88 25 104" fill="none" stroke="{color}" stroke-width="4" stroke-linecap="round"/>',
    ]
    if load == "rider":
        parts += [
            f'<polygon points="80,24 106,24 101,-10 85,-10" fill="{color}"/>',
            f'<circle cx="93" cy="-20" r="10" fill="{color}"/>',
            f'<polygon points="84,-24 102,-24 106,-8 80,-8" fill="{color}"/>',
            f'<polygon points="99,18 115,48 108,52 93,26" fill="{color}"/>',
            f'<path d="M102 0 L178 18" stroke="{color}" stroke-width="3"/>',
        ]
    elif load == "cargo":
        parts.append(f'<rect x="70" y="-2" width="46" height="26" rx="7" fill="{color}"/>')
    if guide:
        parts += [
            f'<circle cx="228" cy="68" r="10" fill="{color}"/>',
            f'<polygon points="218,62 238,62 241,84 215,84" fill="{color}"/>',
            f'<polygon points="215,80 241,80 246,160 210,160" fill="{color}"/>',
            f'<path d="M216 100 L192 22 M243 74 L252 160" stroke="{color}" stroke-width="4" stroke-linecap="round"/>',
        ]
    return (
        f'<g transform="translate({_f(x)} {_f(ground - 160 * s)}) scale({s})">{"".join(parts)}</g>'
    )


def _scene_sky(accent, sun, rng) -> str:
    if accent == "sun":
        return f'<circle cx="{rng.choice([330, 540, 750])}" cy="885" r="118" fill="{sun}"/>'
    if accent == "moon":
        return _fill(form_d("crescent", 885, 180, 975, 270, rot=200), sun)
    return ""


def scene(design: dict):
    """(background SVG, geometry) of a scene look."""
    comp, form, accent = design["layout"], design["form"], design["accent"]
    F, S, Ln = flat_colors(design["mood"])
    sun, far, mid, front = SCENE_TONES[design["mood"]]
    rng = random.Random(int(design["seed"]) * 7919 + 31)
    region = design.get("region", "none")
    out = [f'<rect width="1080" height="1080" fill="{F}"/>']
    palms = accent == "palms"
    # palms get the slide's sides to themselves: no building, lantern or
    # sparkle there, so a palm never overlaps a masjid (2.9.38)
    clear = ((0, 190), (890, 1080)) if palms else ()
    spots = (
        ((80, 250, 14), (1000, 310, 11), (240, 185, 9), (840, 185, 9))
        if palms
        else ((80, 250, 14), (1000, 310, 11), (85, 560, 10), (995, 620, 13))
    )
    text = (150, 290, 780, 470)
    logo = "top"
    palm_spots = ((62, 22, 300), (1018, -22, 270))
    if comp == "skyline":
        out.append(_scene_sky(accent, sun, rng))
        out.append(_skyline(rng, far, 975, 790, 470, region, 120, 0.3, clear))
        if mid:
            out.append(_skyline(rng, mid, 975, 850, 620, region, 150, 0.22, clear))
        out.append(f'<rect x="0" y="965" width="1080" height="115" fill="{front}"/>')
        if form == "masjid":
            # with palms, the palms flank the masjid in place of its minarets
            out.append(_masjid_group(540, 975, region, front, minarets=not palms))
        else:
            out.append(_skyline(rng, front, 975, 895, 700, region, 175, 0.18, clear))
    elif comp == "lanterns":
        low = (300, 350) if palms else (420, 560)
        hang = {
            "lantern": ("lantern", "lantern"),
            "star": ("star", "lantern"),
            "crescent": ("lantern", "crescent"),
        }[form]
        out.append(
            f'<path d="M-10 26 Q150 112 330 34 M750 34 Q930 112 1090 26" fill="none" stroke="{Ln}" stroke-width="5"/>'
        )
        for x, end, size, what in (
            (72, rng.randint(*low), 130, hang[0]),
            (1008, rng.randint(*low), 130, hang[0]),
            (196, 150, 100, hang[1]),
            (884, 150, 100, hang[1]),
            (288, 70, 46, "star"),
            (792, 70, 46, "star"),
        ):
            out.append(f'<path d="M{x} 0 V{end}" stroke="{Ln}" stroke-width="3"/>')
            if what == "lantern":
                w = size * 0.3
                out.append(
                    f'<rect x="{_f(x - w * 0.45)}" y="{end - 4}" width="{_f(w * 0.9)}" height="8" rx="4" fill="{Ln}"/>'
                )
                out.append(_fill(form_d("lantern", x - w, end, x + w, end + size), Ln))
                out.append(
                    f'<rect x="{_f(x - w * 0.28)}" y="{_f(end + size * 0.4)}" width="{_f(w * 0.56)}" height="{_f(size * 0.26)}" rx="{_f(w * 0.28)}" fill="{F}"/>'
                )
            elif what == "star":
                out.append(_fill(form_d("star", x - size / 2, end, x + size / 2, end + size), Ln))
            else:
                out.append(
                    _fill(
                        form_d(
                            "crescent",
                            x - size * 0.42,
                            end,
                            x + size * 0.42,
                            end + size * 0.84,
                            rot=180,
                        ),
                        Ln,
                    )
                )
        out.append(_skyline(rng, far, 975, 870, 760, region, 130, 0.25, clear))
        out.append(f'<rect x="0" y="965" width="1080" height="115" fill="{front}"/>')
        if accent == "dots":
            spots = ((300, 215, 11), (780, 215, 11), (420, 120, 8), (660, 120, 8))
    elif comp == "window":
        out = [f'<rect width="1080" height="1080" fill="{S}"/>']  # a plain band: no tiled pattern
        arch = form_d(form, 70, 140, 1010, 1100)
        out.append(_fill(arch, F))
        out.append(_stroke(arch, Ln, 10))
        out.append(_scene_sky(accent, sun, rng))
        out.append(_skyline(rng, far, 975, 840, 640, region, 130, 0.25))
        out.append(f'<rect x="0" y="965" width="1080" height="115" fill="{front}"/>')
        text, logo = (200, 360, 680, 410), "cut"
        # sparkles on the band, clear of the arch outline
        spots = ((40, 60, 13), (1040, 60, 13), (35, 330, 9), (1045, 330, 9))
    elif comp == "sunset":
        out.append(f'<circle cx="{rng.choice([400, 540, 680])}" cy="880" r="130" fill="{sun}"/>')
        out.append(_dunes(rng, far, 850, 35))
        if mid:
            out.append(_dunes(rng, mid, 910, 22))
        out.append(f'<rect x="0" y="965" width="1080" height="115" fill="{front}"/>')
        side = rng.random() < 0.5
        mx = (lambda v: v) if side else (lambda v: 1080 - v)
        if form == "masjid":
            out.append(_masjid_group(540, 975, region, front, minarets=not palms))
        else:
            out.append(_tower(region, mx(985), 975, 430, 30, front))
            out.append(_hall(region, mx(845), 975, 190, 790, front))
            out.append(_hall(region, mx(690), 975, 90, 885, front))
        # one palm, on the side away from the minaret and domes
        palm_spots = ((1080 - mx(1018), 22 if side else -22, 300),) if form != "masjid" else ()
    else:  # caravan: camels and riders crossing the dunes towards a masjid
        out.append(_scene_sky(accent, sun, rng))
        out.append(_dunes(rng, far, 870, 28))
        if mid:
            out.append(_dunes(rng, mid, 925, 14))
        group = [
            _fill("M0 1080 V966 C300 966 600 968 760 958 C880 950 960 944 1080 944 V1080 Z", front),
            _tower(region, 1000, 960, 500, 26, front),
        ]
        if form == "masjid":
            group += [
                _hall(region, 860, 960, 190, 790, front),
                _tower(region, 722, 960, SCENE_TEXT_TOP + 10, 18, front),
            ]
        else:
            group.append(_hall(region, 860, 960, 200, 790, front))
        loads = ["rider", rng.choice(["rider", "cargo"]), rng.choice(["cargo", "none"])]
        s = 0.86
        # with a palm, the camels walk further in, so the palm stands alone
        xs = (430, 262, 104) if palms else (392, 214, 36)
        for i, x in enumerate(xs):
            group.append(_camel(x, 967, s, front, loads[i], guide=(i == 0 and rng.random() < 0.6)))
        if palms:
            group.append(_palm(56, 978, 300, 20, front))
        palm_spots = ()
        flip = rng.random() < 0.4
        out.append(
            f'<g transform="translate(1080 0) scale(-1 1)">{"".join(group)}</g>'
            if flip
            else "".join(group)
        )
    if palms:
        out.extend(_palm(x, 978, h, lean, front) for x, lean, h in palm_spots)
        text = (190, 290, 700, 470)
    if accent == "dots":
        out.append(_sparkles(Ln if comp in ("lanterns", "window") else sun, spots))
    num_y, size = (285, 100) if comp == "window" else (225, 120)
    return "".join(out), (num_y, size, text, "field", "field", front, logo)


# ---------------------------------------------------------------- editorial templates (2.9.39)
#
# Each template is built from named elements with a role: one HERO (the focal
# point, at least 3x any supporting element), 2-3 SUPPORTING elements and up
# to 3 ACCENTS. Every element knows its colour and bounding box, so tests can
# check that no two elements of one colour overlap and that the slide keeps
# its calm space. Elements sit on a 12-column grid with 76 px margins.

GRID_MARGIN = 76
GRID_COL = (1080 - 2 * GRID_MARGIN) / 12


def gx(col: float) -> float:
    """The x of a 12-column grid line (0-12)."""
    return GRID_MARGIN + col * GRID_COL


def _tone_steps(field: str) -> list[str]:
    """The palette colours other than ``field``, nearest in tone first."""
    order = [D, N, T, L, M, W]
    i = order.index(field)
    return sorted(
        (c for c in order if c != field), key=lambda c: (abs(order.index(c) - i), order.index(c))
    )


def _item(role, name, color, bbox, svg, line=False) -> dict:
    """One named element. `line` marks hairlines (rules, orbits, corner
    brackets), which are not weighed against the hero's size."""
    return {
        "role": role,
        "name": name,
        "color": color,
        "bbox": tuple(bbox),
        "svg": svg,
        "line": line,
    }


def _object(form, x0, y0, x1, y1, ink, cut) -> str:
    """A flat object drawn in ``ink`` with details cut in ``cut``."""
    w, h = x1 - x0, y1 - y0
    cx = (x0 + x1) / 2
    if form == "lamp":  # hanging mosque lamp on three chains
        a = y0 + h * 0.22
        out = [
            f'<circle cx="{_f(cx)}" cy="{_f(y0 + 6)}" r="7" fill="none" stroke="{ink}" stroke-width="3"/>',
            f'<path d="M{_f(cx)} {_f(y0 + 13)} L{_f(cx - w * 0.27)} {_f(a)} M{_f(cx)} {_f(y0 + 13)} L{_f(cx + w * 0.27)} {_f(a)} '
            f'M{_f(cx)} {_f(y0 + 13)} V{_f(a)}" stroke="{ink}" stroke-width="3"/>',
        ]
        rest = y1 - a
        body = (
            f"M{_f(cx - w * 0.3)} {_f(a)} L{_f(cx + w * 0.3)} {_f(a)} "
            f"C{_f(cx + w * 0.2)} {_f(a + rest * 0.1)} {_f(cx + w * 0.15)} {_f(a + rest * 0.18)} {_f(cx + w * 0.15)} {_f(a + rest * 0.28)} "
            f"C{_f(cx + w * 0.42)} {_f(a + rest * 0.36)} {_f(cx + w * 0.42)} {_f(a + rest * 0.66)} {_f(cx + w * 0.12)} {_f(a + rest * 0.82)} "
            f"L{_f(cx + w * 0.2)} {_f(y1)} L{_f(cx - w * 0.2)} {_f(y1)} L{_f(cx - w * 0.12)} {_f(a + rest * 0.82)} "
            f"C{_f(cx - w * 0.42)} {_f(a + rest * 0.66)} {_f(cx - w * 0.42)} {_f(a + rest * 0.36)} {_f(cx - w * 0.15)} {_f(a + rest * 0.28)} "
            f"C{_f(cx - w * 0.15)} {_f(a + rest * 0.18)} {_f(cx - w * 0.2)} {_f(a + rest * 0.1)} {_f(cx - w * 0.3)} {_f(a)} Z"
        )
        out.append(_fill(body, ink))
        out.append(_rect(cx - w * 0.2, a + rest * 0.07, w * 0.4, 5, cut))
        for dx in (-0.17, 0, 0.17):
            out.append(
                f'<circle cx="{_f(cx + w * dx)}" cy="{_f(a + rest * 0.55)}" r="{_f(w * 0.04)}" fill="{cut}"/>'
            )
        return "".join(out)
    if form == "lantern":  # fanous with a domed cap and window slots
        out = [
            f'<circle cx="{_f(cx)}" cy="{_f(y0 + 7)}" r="7" fill="none" stroke="{ink}" stroke-width="3"/>',
            _fill(form_d("dome", cx - w * 0.17, y0 + 14, cx + w * 0.17, y0 + h * 0.2), ink),
            _rect(cx - w * 0.26, y0 + h * 0.2, w * 0.52, 10, ink),
            _fill(form_d("lantern", cx - w * 0.3, y0 + h * 0.22, cx + w * 0.3, y1 - h * 0.08), ink),
            _rect(cx - w * 0.14, y1 - h * 0.09, w * 0.28, h * 0.09, ink, rx=4),
        ]
        for dx in (-0.13, 0, 0.13):
            out.append(
                _rect(cx + w * dx - w * 0.035, y0 + h * 0.4, w * 0.07, h * 0.26, cut, rx=w * 0.035)
            )
        return "".join(out)
    if form == "misbaha":  # 33 beads, two dividers, the imam bead and a tassel
        cy, rx, ry = y0 + h * 0.36, w * 0.36, h * 0.33
        out = []
        for i in range(33):
            t = math.radians(110 + i * (320 / 32))
            r = w * (0.05 if i in (11, 22) else 0.034)
            out.append(
                f'<circle cx="{_f(cx + rx * math.cos(t))}" cy="{_f(cy - ry * math.sin(t))}" r="{_f(r)}" fill="{ink}"/>'
            )
        top = cy + ry + 2
        out.append(_rect(cx - w * 0.04, top, w * 0.08, h * 0.17, ink, rx=w * 0.04))
        tassel = top + h * 0.17
        out.append(
            f'<polygon points="{_f(cx)},{_f(tassel)} {_f(cx + w * 0.1)},{_f(y1)} {_f(cx - w * 0.1)},{_f(y1)}" fill="{ink}"/>'
        )
        return "".join(out)
    if form == "rahl":  # a closed Qur'an resting on its X-shaped stand
        top = y0 + h * 0.5
        bar = w * 0.07
        out = [
            f'<polygon points="{_f(cx - w * 0.4)},{_f(y1)} {_f(cx - w * 0.4 + bar)},{_f(y1)} '
            f'{_f(cx + w * 0.34)},{_f(top)} {_f(cx + w * 0.34 - bar)},{_f(top)}" fill="{ink}"/>',
            f'<polygon points="{_f(cx + w * 0.4)},{_f(y1)} {_f(cx + w * 0.4 - bar)},{_f(y1)} '
            f'{_f(cx - w * 0.34)},{_f(top)} {_f(cx - w * 0.34 + bar)},{_f(top)}" fill="{ink}"/>',
            f'<circle cx="{_f(cx)}" cy="{_f((top + y1) / 2 + 2)}" r="{_f(w * 0.035)}" fill="{cut}"/>',
            _rect(cx - w * 0.3, y0 + h * 0.08, w * 0.6, top - y0 - h * 0.08 - 8, ink, rx=8),
            _rect(cx - w * 0.3, y0 + h * 0.08, w * 0.06, top - y0 - h * 0.08 - 8, cut),
            f'<polygon points="{_star(cx + w * 0.03, y0 + h * 0.29, w * 0.1)}" fill="{cut}"/>',
        ]
        return "".join(out)
    if form == "inkpot":  # an ink pot with a reed pen
        px = cx - w * 0.12
        body = y1 - h * 0.34
        return "".join(
            [
                f'<polygon points="{_f(px + w * 0.02)},{_f(body - h * 0.06)} {_f(px + w * 0.07)},{_f(body - h * 0.08)} '
                f'{_f(cx + w * 0.4)},{_f(y0 + h * 0.02)} {_f(cx + w * 0.37)},{_f(y0)}" fill="{ink}"/>',
                _rect(px - w * 0.26, body, w * 0.52, y1 - body, ink, rx=w * 0.09),
                f'<ellipse cx="{_f(px)}" cy="{_f(body + 4)}" rx="{_f(w * 0.26)}" ry="{_f(h * 0.07)}" fill="{ink}"/>',
                _rect(px - w * 0.1, body - h * 0.11, w * 0.2, h * 0.12, ink),
                _rect(px - w * 0.14, body - h * 0.14, w * 0.28, h * 0.04, ink, rx=4),
                _rect(px - w * 0.2, body + h * 0.13, w * 0.4, 5, cut),
            ]
        )
    # mihrab: a niche in a frame, a smaller niche inside, a small lamp
    return "".join(
        [
            _rect(cx - w * 0.36, y0, w * 0.72, h, ink, rx=6),
            _fill(arch_path(cx - w * 0.27, cx + w * 0.27, y1, y0 + h * 0.42, y0 + h * 0.1), cut),
            _fill(arch_path(cx - w * 0.18, cx + w * 0.18, y1, y0 + h * 0.55, y0 + h * 0.28), ink),
            _fill(arch_path(cx - w * 0.12, cx + w * 0.12, y1, y0 + h * 0.62, y0 + h * 0.38), cut),
            f'<path d="M{_f(cx)} {_f(y0 + h * 0.44)} V{_f(y0 + h * 0.6)}" stroke="{ink}" stroke-width="2.5"/>',
            _fill(
                form_d("lantern", cx - w * 0.045, y0 + h * 0.6, cx + w * 0.045, y0 + h * 0.76), ink
            ),
        ]
    )


def template_parts(design: dict):
    """The named elements and geometry of an editorial template."""
    comp, form, accent = design["layout"], design["form"], design["accent"]
    F, S, Ln = flat_colors(design["mood"])
    steps = _tone_steps(F)
    rng = random.Random(int(design["seed"]) * 7919 + 37)
    items = [
        _item(
            "field",
            "field",
            F,
            (0, 0, 1080, 1080),
            f'<rect width="1080" height="1080" fill="{F}"/>',
        )
    ]
    foot, logo = "field", "top"
    if comp == "eclipse":
        # one big disc in a bottom corner, a small disc eclipsing it and an
        # orbit; the counter keeps the middle of the foot
        right = rng.random() < 0.5
        mx = (lambda v: 1080 - v) if right else (lambda v: v)
        hx, hy, r = mx(165), 960, 200
        order = [D, N, T, L, M, W]
        # the hero takes a colour that stands well clear of the field
        strong = abs(order.index(S) - order.index(F)) >= 2
        H = S if strong else Ln
        ring_c = next(t for t in steps if t not in (Ln, S))
        disc_c = Ln if strong else next(t for t in steps[::-1] if t not in (H, ring_c))
        S_field = S
        S = H
        if form == "moon":
            hero = _fill(
                form_d("crescent", hx - r, hy - r, hx + r, hy + r, rot=200 if right else -20), S
            )
        elif form == "shamsa":
            hero = (
                f'<circle cx="{hx}" cy="{hy}" r="{r}" fill="{S}"/>'
                f'<polygon points="{star_points(hx, hy, r * 0.72, 12, r * 0.72 * 0.62)}" fill="none" stroke="{F}" '
                f'stroke-width="7" stroke-linejoin="round"/><circle cx="{hx}" cy="{hy}" r="{_f(r * 0.24)}" fill="{F}"/>'
            )
        else:
            hero = (
                f'<circle cx="{hx}" cy="{hy}" r="{r}" fill="{S}"/>'
                f'<polygon points="{_star(hx, hy, r * 0.62, 22.5)}" fill="{F}"/>'
            )
        items.append(_item("hero", FORM_NAMES[form], S, (hx - r, hy - r, hx + r, hy + r), hero))
        sx, sy, sr = mx(360), 805, 56
        items.append(
            _item(
                "supporting",
                "second disc",
                disc_c,
                (sx - sr, sy - sr, sx + sr, sy + sr),
                f'<circle cx="{sx}" cy="{sy}" r="{sr}" fill="{disc_c}"/>',
            )
        )
        S = S_field
        ring, c = r + 30, ring_c
        items.append(
            _item(
                "supporting",
                "orbit",
                c,
                (hx - ring, hy - ring, hx + ring, hy + ring),
                f'<circle cx="{hx}" cy="{hy}" r="{ring}" fill="none" stroke="{c}" stroke-width="3"/>',
                line=True,
            )
        )
        if accent == "star":  # a small star riding the orbit
            a = math.radians(-122 if right else -58)
            px, py = hx + ring * math.cos(a), hy + ring * math.sin(a)
            items.append(
                _item(
                    "accent",
                    "orbit star",
                    disc_c,
                    (px - 16, py - 16, px + 16, py + 16),
                    f'<polygon points="{_star(px, py, 16)}" fill="{disc_c}"/>',
                )
            )
        text, num_y, size = (150, 300, 780, 420), 225, 120
    elif comp == "specimen":
        # one object, catalogue style, with its number under the text
        box = (gx(4), 150, gx(8), 420)
        items.append(_item("hero", FORM_NAMES[form], Ln, box, _object(form, *box, Ln, F)))
        rule = _rect(gx(1), 434, gx(4) - gx(1) - 20, 3, Ln) + _rect(
            gx(8) + 20, 434, gx(11) - gx(8) - 20, 3, Ln
        )
        items.append(
            _item("supporting", "hairline rules", Ln, (gx(1), 434, gx(11), 437), rule, line=True)
        )
        # a catalogue mark in the gap between the rules
        mark = next(t for t in steps if t not in (Ln, S))
        items.append(
            _item(
                "supporting",
                "catalogue star",
                mark,
                (528, 423, 552, 447),
                f'<polygon points="{_star(540, 435, 12)}" fill="{mark}"/>',
            )
        )
        if accent == "corners":  # on two corners only
            c = next(t for t in steps if t not in (Ln, S))
            for (x, y), (dx, dy) in (((60, 60), (1, 1)), ((1020, 1020), (-1, -1))):
                corner = (
                    f'<path d="M{x} {y + 90 * dy} V{y} H{x + 90 * dx}" fill="none" stroke="{c}" stroke-width="5"/>'
                    f'<polygon points="{_star(x, y, 13)}" fill="{c}"/>'
                )
                box = (
                    min(x, x + 90 * dx) - 13,
                    min(y, y + 90 * dy) - 13,
                    max(x, x + 90 * dx) + 13,
                    max(y, y + 90 * dy) + 13,
                )
                items.append(_item("accent", "corner", c, box, corner, line=True))
        text, num_y, size = (150, 455, 780, 360), 885, 72
    elif comp == "medallion":
        # a 12-fold rosette rising from the foot, broken open by one cut-out
        cx, cy, r = 540, 1330, 600
        lines = [
            f'<circle cx="{cx}" cy="{cy}" r="{r}" fill="{S}"/>',
            f'<circle cx="{cx}" cy="{cy}" r="{r - 16}" fill="none" stroke="{Ln}" stroke-width="6"/>',
            f'<circle cx="{cx}" cy="{cy}" r="{r - 62}" fill="none" stroke="{Ln}" stroke-width="4"/>',
            f'<polygon points="{star_points(cx, cy, r - 130, 12, (r - 130) * 0.66)}" fill="none" stroke="{Ln}" stroke-width="5" stroke-linejoin="round"/>',
        ]
        for i in range(12):
            a = math.radians(-90 + i * 30)
            lines.append(
                f'<path d="M{_f(cx + (r - 130) * math.cos(a))} {_f(cy + (r - 130) * math.sin(a))} '
                f'L{_f(cx + (r - 62) * math.cos(a))} {_f(cy + (r - 62) * math.sin(a))}" stroke="{Ln}" stroke-width="4"/>'
            )
            b = math.radians(-75 + i * 30)
            lines.append(
                f'<circle cx="{_f(cx + (r - 96) * math.cos(b))}" cy="{_f(cy + (r - 96) * math.sin(b))}" r="13" fill="{Ln}"/>'
            )
        items.append(
            _item("hero", "12-fold rosette", S, (cx - r, cy - r, cx + r, 1080), "".join(lines))
        )
        sun, far, mid, front = SCENE_TONES[design["mood"]]
        cut = {
            "pointed": form_d("pointed", 395, 790, 685, 1110),
            "circle": form_d("circle", 390, 795, 690, 1095),
            "star": form_d("star", 365, 740, 715, 1090),
        }[form]
        cut_box = {
            "pointed": (395, 790, 685, 1080),
            "circle": (390, 795, 690, 1080),
            "star": (365, 740, 715, 1080),
        }[form]
        # the skyline in the cut-out never takes the rosette's colour
        town = next(c for c in (front, far, mid, Ln) if c and c not in (S, F))
        hill = next((c for c in (far, mid, sun) if c and c not in (S, F, town)), town)
        opening = [f'<clipPath id="medcut"><path d="{cut}"/></clipPath>', _fill(cut, F)]
        items.append(_item("supporting", "cut-out", F, cut_box, "".join(opening)))
        view = [
            '<g clip-path="url(#medcut)">',
            _fill(form_d("crescent", 556, 850, 596, 890, rot=200), sun),
            _skyline(rng, hill, 975, 880, 880, design.get("region", "none"), 90, 0.35),
            _rect(0, 965, 1080, 115, town),
            "</g>",
            _stroke(cut, Ln, 8),
        ]
        items.append(
            _item("supporting", "skyline", town, (cut_box[0], 860, cut_box[2], 1080), "".join(view))
        )
        text, num_y, size = (150, 290, 780, 420), 225, 120
        foot = town
    else:  # cutpaper: nested paper arches in one bottom corner, arcs in the other top corner
        left = rng.random() < 0.5
        mx = (lambda v: v) if left else (lambda v: 1080 - v)
        layers = []
        for k, color in enumerate(steps[:4]):
            w, h = 440 - 80 * k, 360 - 62 * k
            x0 = mx(120 + 26 * k - w / 2) if left else mx(120 + 26 * k + w / 2)
            layers.append(_fill(form_d(form, x0, 1080 - h, x0 + w, 1080), color))
        hero_box = (mx(-100), 720, mx(340), 1080) if left else (mx(340), 720, mx(-100), 1080)
        items.append(
            _item("hero", FORM_NAMES[form] + " layers", steps[0], hero_box, "".join(layers))
        )
        ox = 1080 if left else 0
        arcs = "".join(
            f'<circle cx="{ox}" cy="0" r="{rr}" fill="{color}"/>'
            for rr, color in zip((190, 140, 90), steps[:3])
        )
        abox = (max(0, ox - 190), 0, min(1080, ox + 190), 190)
        items.append(_item("supporting", "corner arcs", steps[0], abox, arcs))
        sx = mx(420)
        items.append(
            _item(
                "supporting",
                "sun disc",
                Ln,
                (sx - 30, 770, sx + 30, 830),
                f'<circle cx="{sx}" cy="800" r="30" fill="{Ln}"/>',
            )
        )
        if accent == "rule":
            items.append(
                _item(
                    "accent", "hairline rule", Ln, (500, 812, 580, 815), _rect(500, 812, 80, 3, Ln)
                )
            )
        text, num_y, size = (150, 290, 780, 420), 225, 120
    if accent == "dots":
        spots = {
            "specimen": ((gx(2), 250, 11), (gx(10), 250, 11)),
            "medallion": ((110, 300, 13), (970, 330, 10)),
            "cutpaper": ((110, 330, 12), (970, 330, 10)),
        }.get(comp)
        if comp == "eclipse":  # on the side away from the discs
            left_hero = items[1]["bbox"][0] < 540
            spots = ((985, 820, 12), (930, 900, 9)) if left_hero else ((95, 820, 12), (150, 900, 9))
        for x, y, size_ in spots:
            items.append(
                _item(
                    "accent",
                    "sparkle",
                    Ln,
                    (x - size_, y - size_, x + size_, y + size_),
                    _sparkles(Ln, ((x, y, size_),)),
                )
            )
    return items, (num_y, size, text, "field", "field", foot, logo)


def template(design: dict):
    items, geometry = template_parts(design)
    return "".join(item["svg"] for item in items), geometry


def flat_geometry(design: dict) -> tuple:
    if design["layout"] in COMPOSITIONS:
        return compose(design)[1]
    return FLAT_GEOMETRY[design["layout"]]


def flat_frame(design: dict) -> dict:
    num_y, _, text, *_rest, logo = flat_geometry(design)
    if logo == "corner":
        logo_spot = (102, 100, 84)
    elif design["logo"] == "pill":
        logo_spot = (540, 91, 62)
    else:
        logo_spot = (540, 100, 88)
    return {
        "text": text,
        "cover": text,
        "align": "center",
        "number": (540, num_y, design["number"]),
        "logo": logo_spot,
        "arrow": (FLAT_ARROW_X, FLAT_FOOT_Y),
        "counter": (540, FLAT_FOOT_Y, "middle"),
        "wordmark": (156, 100, "start") if logo == "corner" else None,
        "panel": "",
    }


def flat_number(design: dict, label: str, color: str, chip_color: str) -> str:
    num_y, size, *_ = flat_geometry(design)
    fonts = FONT_PAIRS[design["fonts"]]
    font = fonts["numeral"].replace('"', "'")
    weight = 400 if design["fonts"] == "georgia" else 700
    kind = design["number"]
    if kind == "chip":
        text_color = D if chip_color in (T, L, W, M) else W
        return (
            f'<circle cx="540" cy="{num_y}" r="64" fill="{chip_color}"/>'
            f'<text class="num" x="540" y="{num_y}" font-size="58" font-weight="700" font-family="{font}" '
            f'fill="{text_color}">{label}</text>'
        )
    paint = (
        f'fill="{color}"' if kind == "hero" else f'fill="none" stroke="{color}" stroke-width="6"'
    )
    return (
        f'<text class="num" x="540" y="{num_y}" font-size="{size}" font-weight="{weight}" font-family="{font}" '
        f'letter-spacing="-3" {paint}>{label}</text>'
    )


FLAT_CSS = """
.logo.flat { border-radius: 50%; background: #FFFFFF; }
.logo.flatpill { background: #FFFFFF; border-radius: 999px; padding: 0 28px 0 8px; gap: 12px; }
.flabel { font: 700 22px/1 'Segoe UI', sans-serif; letter-spacing: .32em; text-transform: uppercase; margin-bottom: 26px; }
.flabel.pill { border: 2.5px solid currentColor; border-radius: 999px; padding: 12px 20px 11px 27px; }
.ffoot { position: absolute; font: 700 22px/1 'Segoe UI', sans-serif; letter-spacing: .2em; white-space: nowrap; }
.fwm { position: absolute; font: 700 17px/1.2 'Segoe UI', sans-serif; letter-spacing: .2em; }
.point .title { margin-bottom: 26px; }
.cover .subtitle { margin-top: 26px; }
"""


def flat_page(data: dict, design: dict, logo_url: str, points_count: int = 10) -> str:
    """The HTML page of a flat look: 11 slides on one shared background."""
    family = design["layout"]
    field, shape, line = flat_colors(design["mood"])
    _, _, (tx, ty, tw, th), text_on, num_on, foot_on, logo_place = flat_geometry(design)
    surface = {"field": field, "shape": shape}  # scenes name the colour itself
    ink = flat_ink(surface.get(text_on, text_on))
    num_ink = flat_ink(surface.get(num_on, num_on))
    foot = flat_ink(surface.get(foot_on, foot_on))["foot"]
    frame = flat_frame(design)
    fonts = FONT_PAIRS[design["fonts"]]
    serif = design["fonts"] == "georgia"
    weight = 400 if serif else 700
    spacing = "-0.5px" if serif else "-1.5px"
    esc = html.escape
    # The logo is drawn once in the shared SVG and reused on every slide, so
    # it is the same to the pixel (Edge scales the first <img> differently).
    img = f'<image href="{logo_url}" x="{{x}}" y="{{y}}" width="{{s}}" height="{{s}}"/>'
    if logo_place == "corner":
        wm = flat_ink(field)["label"]
        logo_svg = (
            f'<circle cx="102" cy="100" r="42" fill="{W}"/>'
            + img.format(x=71, y=69, s=62)
            + f'<text x="158" y="95" font-family="Segoe UI, sans-serif" font-weight="700" font-size="17" '
            f'letter-spacing="3.4" fill="{wm}">MUSLIM WELLNESS<tspan x="158" dy="21">NETWORK</tspan></text>'
        )
    elif design["logo"] == "pill":
        logo_svg = (
            f'<rect x="336" y="60" width="408" height="62" rx="31" fill="{W}"/>'
            + img.format(x=344, y=66, s=50)
            + f'<text x="406" y="96" font-family="Segoe UI, sans-serif" font-weight="700" font-size="14" '
            f'letter-spacing="3" textLength="310" fill="{N}">MUSLIM WELLNESS NETWORK</text>'
        )
    else:
        cut = (
            f'<circle cx="540" cy="100" r="56" fill="{field}"/>'
            if family == "archline" or logo_place == "cut"
            else ""
        )
        logo_svg = (
            cut + f'<circle cx="540" cy="100" r="44" fill="{W}"/>' + img.format(x=507, y=67, s=66)
        )
    label_class = "flabel pill" if design["label"] == "pill" else "flabel"
    points = list(data.get("points") or [])[:points_count]
    cover = data.get("cover") or {}
    box = f'class="tbox center" style="left:{tx}px;top:{ty}px;width:{tw}px;height:{th}px"'
    title_css = f"font-family:{fonts['display']};font-weight:{weight};letter-spacing:{spacing};line-height:1.04;color:{ink['head']}"
    slides = []
    for i in range(points_count + 1):
        number = flat_number(
            design, f"{i:02d}" if i else f"{points_count:02d}", num_ink["accent"], line
        )
        arrow = (
            f'<path d="M{FLAT_ARROW_X - 14} {FLAT_FOOT_Y} H{FLAT_ARROW_X + 14} M{FLAT_ARROW_X + 4} {FLAT_FOOT_Y - 10} '
            f'L{FLAT_ARROW_X + 15} {FLAT_FOOT_Y} L{FLAT_ARROW_X + 4} {FLAT_FOOT_Y + 10}" fill="none" stroke="{foot}" '
            f'stroke-width="3" stroke-linecap="round" stroke-linejoin="round"/>'
            if i < points_count
            else ""
        )
        svg = (
            f'<svg width="1080" height="1080" viewBox="0 0 1080 1080" xmlns="http://www.w3.org/2000/svg">'
            f'<use href="#bgart"/><use href="#flatlogo"/>{number}{arrow}</svg>'
        )
        parts = [svg]
        if i == 0:
            subtitle = (cover.get("subtitle") or "").strip()
            parts.append(
                f'<div {box}><div class="inner">'
                f'<div class="{label_class}" style="color:{ink["label"]}">Key Takeaways</div>'
                f'<h1 class="title" style="{title_css}">{esc(cover.get("title") or "")}</h1>'
                + (
                    f'<p class="subtitle" style="font-family:{fonts["body"]};color:{ink["label"]}">{esc(subtitle)}</p>'
                    if subtitle
                    else ""
                )
                + "</div></div>"
            )
            counter = "SWIPE"
        else:
            point = points[i - 1] if i - 1 < len(points) else {}
            parts.append(
                f'<div {box}><div class="inner">'
                f'<h2 class="title" style="{title_css}">{esc(point.get("title") or "")}</h2>'
                f'<p class="body" style="font-family:{fonts["body"]};color:{ink["ink"]}">{esc(point.get("body") or "")}</p>'
                "</div></div>"
            )
            counter = f"{i:02d} / {points_count}"
        parts.append(
            f'<div class="{"foot" if i else "cue foot"}" style="left:540px;top:{FLAT_FOOT_Y}px;transform:translate(-50%,-50%);'
            f"font:700 22px/1 'Segoe UI',sans-serif;letter-spacing:.2em;color:{foot}\">"
            f"{counter}</div>"
        )
        kind = "cover" if i == 0 else "point"
        slides.append(f'<div class="slide {kind}" id="s{i}">{"".join(parts)}</div>')
    narrow = tw < 680
    js = (
        FIT_JS.replace("TMAX", "68" if narrow else "76")
        .replace("TMIN", "46")
        .replace("BMAX", "36" if narrow else "37")
        .replace("BMIN", "28")
        .replace("CMAX", "76" if narrow else "86")
    )
    hidden = (
        '<svg width="0" height="0" style="position:absolute" xmlns="http://www.w3.org/2000/svg"><defs>'
        f'<g id="bgart">{flat_art(design)}</g><g id="flatlogo">{logo_svg}</g></defs></svg>'
    )
    return (
        '<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">'
        f"<title>{esc(design_name(design))}</title><style>{CSS}{LOOK_CSS}{FLAT_CSS}</style></head>"
        f'<body data-look="{esc(family)}">'
        + hidden
        + "".join(slides)
        + f"<script>{js}</script></body></html>"
    )


# ---------------------------------------------------------------- rendering


def find_browser() -> str | None:
    """Microsoft Edge (installed with Windows) or Google Chrome."""
    candidates = []
    for base in (
        os.environ.get("PROGRAMFILES(X86)"),
        os.environ.get("PROGRAMFILES"),
        os.environ.get("LOCALAPPDATA"),
    ):
        if base:
            candidates.append(Path(base) / "Microsoft/Edge/Application/msedge.exe")
            candidates.append(Path(base) / "Google/Chrome/Application/chrome.exe")
    for path in candidates:
        if path.is_file():
            return str(path)
    for name in ("msedge", "chrome", "google-chrome", "chromium"):
        found = shutil.which(name)
        if found:
            return found
    return None


class RenderError(RuntimeError):
    pass


def render_slides(data: dict, design: dict, outputs: dict[int, Path], logo_path=None) -> None:
    """Draw the carousel and save the slides named in ``outputs`` ({index: path}).

    All 11 slides are laid out on one page, so shared text sizes are the same
    whichever slides are saved, and photographed in one browser run.
    """
    browser = find_browser()
    if not browser:
        raise RenderError("No Microsoft Edge or Google Chrome found to draw the designed slides.")
    logo_path = Path(logo_path or PROJECT_DIR / "logo.png")
    work = Path(tempfile.mkdtemp(prefix="mwn_takeaways_"))
    try:
        logo_copy = work / "logo.png"
        if logo_path.is_file():
            shutil.copyfile(logo_path, logo_copy)
        page = work / "carousel.html"
        page.write_text(build_page(data, design, "logo.png"), encoding="utf-8")
        shot = work / "sheet.png"
        height = SIZE * SLIDES
        command = [
            browser,
            "--headless=new",
            "--disable-gpu",
            "--hide-scrollbars",
            "--no-first-run",
            "--no-default-browser-check",
            "--disable-extensions",
            "--mute-audio",
            "--allow-file-access-from-files",
            f"--user-data-dir={work / 'profile'}",
            "--force-device-scale-factor=1",
            f"--window-size={SIZE},{height}",
            "--virtual-time-budget=6000",
            f"--screenshot={shot}",
            page.as_uri(),
        ]
        try:
            subprocess.run(
                command,
                capture_output=True,
                timeout=120,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise RenderError(f"The browser could not draw the slides: {exc}") from exc
        if not shot.is_file():
            raise RenderError("The browser did not save the slides.")
        with Image.open(shot) as sheet:
            sheet = sheet.convert("RGB")
            if sheet.size != (SIZE, height):
                raise RenderError(
                    f"The browser drew {sheet.size[0]}Ã—{sheet.size[1]} instead of {SIZE}Ã—{height}."
                )
            for index, path in outputs.items():
                slide = sheet.crop((0, index * SIZE, SIZE, (index + 1) * SIZE))
                path = Path(path)
                path.parent.mkdir(parents=True, exist_ok=True)
                tmp = path.with_name(f"{path.stem}.{os.getpid()}.tmp.png")
                slide.save(tmp, "PNG", optimize=True)
                os.replace(tmp, path)
    finally:
        shutil.rmtree(work, ignore_errors=True)
