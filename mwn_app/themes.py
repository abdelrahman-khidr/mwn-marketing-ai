"""Color themes for every window of the app (Dark and Light).

Each theme maps the same color names to values; the interface never uses a
hard-coded color, so switching themes recolors every page and tool.

* ``dark``: neutral dark grey with the original teal accent (2.9.19).
* ``light``: white surfaces with the logo's blue (#185478) for accents and
  primary buttons, and its teal (#489CA8, deepened for contrast) for success.
"""

from __future__ import annotations

THEMES: dict[str, dict[str, str]] = {
    # Neutral dark grey since 2.9.19 (was dark blue-teal: bg #0B1820,
    # surf #102630). The teal accent and the status colors are unchanged.
    "dark": {
        "bg": "#18181A",
        "surf": "#222224",
        "surf2": "#2C2C2F",
        "raised": "#424246",
        "inset": "#29292B",
        "border": "#434347",
        "accent": "#52A7B2",
        "accent_h": "#6ABBC3",
        "accent_p": "#3D8997",
        "fg": "#F2F2F3",
        "muted": "#B0B0B5",
        "dim": "#8A8A90",
        "ok": "#52A7B2",
        "warn": "#F2C66D",
        "err": "#F07D78",
        "on_accent": "#0A2226",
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
        "badge_bg": "#24393D",
        "badge_fg": "#8EE1E5",
        "highlight_fg": "#9DE2E5",
        "score_bg": "#24393D",
        "score_fg": "#9DE2E5",
        "tag_bg": "#2F2F33",
        "tag_fg": "#8ED8C8",
        # lines and frames
        "divider": "#323235",
        "line": "#3A3A3E",
        "card_border": "#323236",
        "disabled_fg": "#6B6B70",
        "poster_bg": "#161618",
        # destructive "Delete project" button
        "danger_fg": "#F09A91",
        "danger_bg_active": "#3D2A2B",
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
        "raised": "#FFFFFF",
        "inset": "#F3F7FA",
        "border": "#C5D7E3",
        "accent": "#1B5A80",
        "accent_h": "#246E98",
        "accent_p": "#134766",
        "fg": "#10293A",
        "muted": "#4A6676",
        "dim": "#6B8391",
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
        "line": "#E3ECF2",
        "card_border": "#D6E3EC",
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


def qt_stylesheet(name: str | None, icons: dict[str, str] | None = None) -> str:
    """Stylesheet for the Clip editor window (PySide6).

    ``icons`` maps "down" and "check" to image files. Styling a box in Qt turns
    off Windows' own drawing of its arrows and ticks, so every part that shows
    is styled here: before 2.9.57 the arrows were broken bars and an unticked
    checkbox was invisible.
    """
    t = palette(name)
    icons = icons or {}

    def image(key: str) -> str:
        return f'image: url("{icons[key]}");' if key in icons else ""

    return f"""
QMainWindow, QDialog, QMessageBox {{ background: {t["bg"]}; }}
QWidget {{ color: {t["fg"]}; font-family: "Segoe UI"; font-size: 10pt; }}
QLabel, QCheckBox {{ background: transparent; }}
QToolTip {{
    background: {t["tip_bg"]}; color: {t["fg"]}; border: 1px solid {t["border"]}; padding: 5px;
}}
QFrame#card {{
    background: {t["surf"]}; border: 1px solid {t["card_border"]}; border-radius: 14px;
}}
QFrame#inset {{ background: {t["inset"]}; border: none; border-radius: 10px; }}
QLabel#title {{ font-size: 14pt; font-weight: 600; }}
QLabel#section {{ color: {t["fg"]}; font-size: 11pt; font-weight: 600; }}
QLabel#status, QLabel#muted {{ color: {t["muted"]}; }}
QLabel#warn {{ color: {t["warn"]}; }}
QLabel#chip {{
    background: {t["badge_bg"]}; color: {t["badge_fg"]}; border-radius: 9px;
    padding: 2px 10px; font-size: 9pt; font-weight: 600;
}}
QLabel#time {{ font-size: 11pt; font-weight: 600; }}
QPushButton {{
    background: {t["surf2"]}; border: 1px solid {t["border"]}; border-radius: 9px;
    padding: 7px 13px; font-weight: 600; color: {t["fg"]};
}}
QPushButton:hover {{ background: {t["btn_secondary_hover"]}; }}
QPushButton:pressed {{ background: {t["pill_down"]}; }}
QPushButton:focus {{ border-color: {t["accent"]}; }}
QPushButton:disabled {{
    color: {t["disabled_fg"]}; background: {t["btn_disabled_secondary"]};
    border-color: {t["divider"]};
}}
QPushButton#save, QPushButton#play {{
    background: {t["accent"]}; color: {t["on_accent"]}; border: 1px solid {t["accent"]};
    font-weight: 600;
}}
QPushButton#play {{ border-radius: 20px; padding: 0; }}
QPushButton#save:hover, QPushButton#play:hover {{ background: {t["accent_h"]}; }}
QPushButton#save:pressed, QPushButton#play:pressed {{ background: {t["accent_p"]}; }}
QPushButton#save:focus, QPushButton#play:focus {{ border-color: {t["fg"]}; }}
QPushButton#save:disabled {{
    background: {t["btn_disabled_primary"]}; border-color: {t["btn_disabled_primary"]};
    color: {t["disabled_fg"]};
}}
QPushButton#icon {{ background: transparent; border: 1px solid transparent; padding: 7px; }}
QPushButton#icon:hover {{ background: {t["btn_secondary_hover"]}; }}
QPushButton#icon:focus {{ border-color: {t["accent"]}; }}
QPushButton#tab {{
    background: transparent; border: none; border-radius: 8px; padding: 8px 20px;
    color: {t["muted"]}; font-weight: 600;
}}
QPushButton#tab:hover {{ color: {t["fg"]}; }}
QPushButton#tab:checked {{ background: {t["raised"]}; color: {t["fg"]}; }}
QPushButton#tab:focus {{ border: 1px solid {t["accent"]}; padding: 7px 19px; }}
QComboBox, QDoubleSpinBox, QLineEdit {{
    background: {t["surf2"]}; border: 1px solid {t["border"]}; border-radius: 9px;
    padding: 6px 10px; color: {t["fg"]}; selection-background-color: {t["accent"]};
    selection-color: {t["on_accent"]};
}}
QComboBox:focus, QDoubleSpinBox:focus, QLineEdit:focus {{ border-color: {t["accent"]}; }}
QComboBox:disabled, QDoubleSpinBox:disabled, QLineEdit:disabled {{ color: {t["disabled_fg"]}; }}
QComboBox {{ padding-right: 28px; }}
QComboBox::drop-down {{
    subcontrol-origin: padding; subcontrol-position: center right; width: 26px; border: none;
}}
QComboBox::down-arrow {{ {image("down")} width: 12px; height: 12px; }}
QComboBox QAbstractItemView {{
    background: {t["surf"]}; border: 1px solid {t["border"]}; color: {t["fg"]};
    selection-background-color: {t["badge_bg"]}; selection-color: {t["badge_fg"]};
    outline: none; padding: 4px;
}}
QCheckBox {{ spacing: 8px; }}
QCheckBox::indicator {{
    width: 17px; height: 17px; border: 1px solid {t["muted"]}; border-radius: 5px;
    background: {t["surf"]};
}}
QCheckBox::indicator:hover, QCheckBox:focus::indicator {{ border-color: {t["accent"]}; }}
QCheckBox::indicator:checked {{
    background: {t["accent"]}; border-color: {t["accent"]}; {image("check")}
}}
QCheckBox:disabled {{ color: {t["disabled_fg"]}; }}
QSlider {{ background: transparent; min-height: 22px; }}
QSlider::groove:horizontal {{ height: 4px; background: {t["slider_groove"]}; border-radius: 2px; }}
QSlider::sub-page:horizontal {{ background: {t["accent"]}; border-radius: 2px; }}
QSlider::handle:horizontal {{
    width: 16px; height: 16px; margin: -6px 0; background: {t["accent"]}; border-radius: 8px;
}}
QSlider::handle:horizontal:hover {{ background: {t["accent_h"]}; }}
QSlider::sub-page:horizontal:disabled, QSlider::handle:horizontal:disabled {{
    background: {t["border"]};
}}
QPlainTextEdit, QListWidget {{
    background: {t["surf2"]}; border: 1px solid {t["divider"]}; border-radius: 10px;
    color: {t["fg"]}; padding: 8px; selection-background-color: {t["accent"]};
    selection-color: {t["on_accent"]}; outline: none;
}}
QPlainTextEdit {{ font-size: 11pt; }}
QListWidget::item {{ padding: 9px 10px; border-radius: 7px; }}
QListWidget::item:hover {{ background: {t["btn_secondary_hover"]}; }}
QListWidget::item:selected {{ background: {t["badge_bg"]}; color: {t["badge_fg"]}; }}
QScrollArea {{ background: transparent; border: none; }}
QScrollBar:vertical {{ background: transparent; width: 10px; margin: 2px; }}
QScrollBar:horizontal {{ background: transparent; height: 10px; margin: 2px; }}
QScrollBar::handle {{ background: {t["border"]}; border-radius: 3px; }}
QScrollBar::handle:vertical {{ min-height: 36px; }}
QScrollBar::handle:horizontal {{ min-width: 36px; }}
QScrollBar::handle:hover {{ background: {t["dim"]}; }}
QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; height: 0; border: none; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; }}
QSplitter::handle {{ background: transparent; }}
"""
