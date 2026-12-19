"""Color themes for every window of the app (Dark and Light).

Each theme maps the same color names to values; the interface never uses a
hard-coded color, so switching themes recolors every page and tool.

* ``dark``: neutral dark grey with the original teal accent (2.9.19).
* ``light``: white surfaces with the logo's blue (#185478) for accents and
  primary buttons, and its teal (#489CA8, deepened for contrast) for success.

Action-button badge colors (the small pastel circles behind the black icons)
work on both backgrounds and are shared.
"""

from __future__ import annotations

THEMES: dict[str, dict[str, str]] = {
    # Neutral dark grey since 2.9.19 (was dark blue-teal: bg #0B1820,
    # surf #102630). The teal accent and the status colors are unchanged.
    "dark": {
        "bg": "#1C1C1E",
        "surf": "#252527",
        "surf2": "#2E2E31",
        "border": "#46464A",
        "accent": "#52A7B2",
        "accent_h": "#6ABBC3",
        "accent_p": "#3D8997",
        "fg": "#F2F2F3",
        "muted": "#B0B0B5",
        "dim": "#76767B",
        "ok": "#52A7B2",
        "warn": "#F2C66D",
        "err": "#F07D78",
        "on_accent": "#FFFFFF",
        # buttons
        "btn_disabled_primary": "#2C2C2F",
        "btn_disabled_secondary": "#28282A",
        "btn_secondary_hover": "#3A3A3E",
        # action pills on clip cards
        "pill": "#2A2A2D",
        "pill_disabled": "#252527",
        "pill_outline": "#4A4A4F",
        "pill_hover": "#36363A",
        "pill_down": "#414146",
        "badge_disabled": "#55555A",
        # small labels and highlights
        "tip_bg": "#2E2E31",
        "badge_bg": "#36363A",
        "badge_fg": "#8EE1E5",
        "highlight_fg": "#9DE2E5",
        "score_bg": "#333337",
        "score_fg": "#9DE2E5",
        "tag_bg": "#2F2F33",
        "tag_fg": "#8ED8C8",
        # lines and frames
        "divider": "#323235",
        "line": "#3A3A3E",
        "card_border": "#3C3C40",
        "disabled_fg": "#6B6B70",
        "poster_bg": "#161618",
        # destructive "Delete project" button
        "danger_fg": "#F09A91",
        "danger_bg_active": "#3A2E2F",
        "danger_fg_active": "#FFB0A7",
        "danger_border": "#634849",
        # caption-review notice
        "notice_bg": "#3A3426",
        "notice_border": "#6F5D3C",
        "notice_fg": "#F2D18E",
        # Clip editor window (Qt)
        "video_bg": "#0E0E0F",
        "slider_groove": "#3A3A3E",
    },
    "light": {
        "bg": "#F3F7FA",
        "surf": "#FFFFFF",
        "surf2": "#EBF2F7",
        "border": "#C5D7E3",
        "accent": "#1B5A80",
        "accent_h": "#246E98",
        "accent_p": "#134766",
        "fg": "#10293A",
        "muted": "#4A6676",
        "dim": "#7F96A3",
        "ok": "#237F8C",
        "warn": "#9A6200",
        "err": "#C0392B",
        "on_accent": "#FFFFFF",
        "btn_disabled_primary": "#DCE6ED",
        "btn_disabled_secondary": "#F1F5F8",
        "btn_secondary_hover": "#DCEAF3",
        "pill": "#F5F9FC",
        "pill_disabled": "#EEF2F5",
        "pill_outline": "#C5D7E3",
        "pill_hover": "#E3EFF7",
        "pill_down": "#D2E4F0",
        "badge_disabled": "#C9D3D9",
        "tip_bg": "#FFFFFF",
        "badge_bg": "#DDEBF4",
        "badge_fg": "#1B5A80",
        "highlight_fg": "#1B5A80",
        "score_bg": "#DDEBF4",
        "score_fg": "#1B5A80",
        "tag_bg": "#DDF0F1",
        "tag_fg": "#1D6670",
        "divider": "#D3E1EA",
        "line": "#DCE7EE",
        "card_border": "#C5D7E3",
        "disabled_fg": "#9FB1BC",
        "poster_bg": "#DCE6ED",
        "danger_fg": "#B42318",
        "danger_bg_active": "#FDECEA",
        "danger_fg_active": "#8F1C13",
        "danger_border": "#F0B6B0",
        "notice_bg": "#FFF5DC",
        "notice_border": "#E6CB86",
        "notice_fg": "#6E4B00",
        "video_bg": "#0B1820",
        "slider_groove": "#C5D7E3",
    },
}

DEFAULT_THEME = "dark"
LABELS = {"dark": "Dark", "light": "Light"}


def palette(name: str | None) -> dict[str, str]:
    return THEMES.get(name or DEFAULT_THEME, THEMES[DEFAULT_THEME])


def qt_stylesheet(name: str | None) -> str:
    """Stylesheet for the Clip editor window (PySide6)."""
    t = palette(name)
    return f"""
QMainWindow, QWidget {{ background: {t["bg"]}; color: {t["fg"]}; }}
QLabel#status {{ color: {t["muted"]}; }}
QPushButton, QComboBox, QDoubleSpinBox {{
    background: {t["surf2"]}; border: 1px solid {t["border"]};
    border-radius: 5px; padding: 8px 12px; color: {t["fg"]};
}}
QPushButton:hover {{ background: {t["btn_secondary_hover"]}; }}
QPushButton#save {{ background: {t["accent"]}; color: {t["on_accent"]}; font-weight: 600; }}
QSlider::groove:horizontal {{ height: 6px; background: {t["slider_groove"]}; border-radius: 3px; }}
QSlider::handle:horizontal {{ width: 14px; margin: -5px 0; background: {t["accent"]}; border-radius: 7px; }}
QPushButton:disabled {{ color: {t["muted"]}; }}
QPlainTextEdit {{
    background: {t["surf2"]}; border: 1px solid {t["border"]}; border-radius: 5px;
    color: {t["fg"]}; padding: 6px; selection-background-color: {t["accent"]};
}}
QLabel#section {{ color: {t["accent"]}; font-weight: 600; letter-spacing: 1px; }}
QLabel#warn {{ color: {t["warn"]}; }}
"""
