"""The main window's own controls (2.9.70): buttons, tabs, fields, menus, messages.

``build`` is called once per window, with its theme. Everything is drawn from the
theme's colors and the smooth shapes in ``shapes.py``. tkinter is imported here
only when a window is made, so the worker process never loads it.
"""

from __future__ import annotations

import ctypes
import time
from pathlib import Path
from types import SimpleNamespace

ICONS = Path(__file__).resolve().parent / "assets" / "icons"
SANS, SEMI = "Segoe UI", "Segoe UI Semibold"


def shorten(text, measure, width):
    """``text``, cut with "…" when ``measure`` says it is wider than ``width``."""
    if measure(text) <= width:
        return text
    low, high = 0, len(text)
    while low < high:
        middle = (low + high + 1) // 2
        if measure(text[:middle].rstrip() + "…") <= width:
            low = middle
        else:
            high = middle - 1
    return text[:low].rstrip() + "…" if low else ""


def build(theme_name, t, px):
    """The controls for one window. ``px`` turns logical pixels into real ones."""
    import tkinter as tk
    import tkinter.font as tkfont
    from tkinter import ttk

    from .shapes import Shapes

    BG, SURF, SURF2, BORDER = t["bg"], t["surf"], t["surf2"], t["border"]
    ACCENT, FG, MUTED, DIM = t["accent"], t["fg"], t["muted"], t["dim"]
    shapes = Shapes()
    current = SimpleNamespace(app=None, menu=None, menu_owner=None, menu_closed=0.0)

    # ---------- windows ----------
    def handle_of(window):
        window.update_idletasks()
        return int(window.wm_frame(), 16)

    def color_number(color):
        red, green, blue = (int(color[i : i + 2], 16) for i in (1, 3, 5))
        return ctypes.c_int((blue << 16) | (green << 8) | red)

    def window_look(window, attributes):
        """Windows 11 looks (title bar, corners); older Windows ignores them."""
        try:
            handle = handle_of(window)
            for number, value in attributes:
                ctypes.windll.dwmapi.DwmSetWindowAttribute(
                    handle, number, ctypes.byref(value), 4
                )
        except Exception:
            pass

    def title_bar(window, color=BG):
        dark = ctypes.c_int(1 if theme_name == "dark" else 0)
        window_look(window, ((20, dark), (19, dark), (35, color_number(color))))

    def popup(owner):
        """A borderless window with a thin line and, on Windows 11, round corners."""
        made = tk.Toplevel(owner)
        made.withdraw()
        made.overrideredirect(True)
        made.configure(bg=BORDER)
        made.inside = tk.Frame(made, bg=t["tip_bg"])
        made.inside.pack(fill="both", expand=True, padx=1, pady=1)
        return made

    def show_popup(made, x, y, above=None, width=None, height=None):
        """Show it at x, y, moved to stay on the screen; ``above``: where its
        bottom goes when there is no room below."""
        made.update_idletasks()
        width, height = width or made.winfo_reqwidth(), height or made.winfo_reqheight()
        left, top = made.winfo_vrootx(), made.winfo_vrooty()
        right, bottom = left + made.winfo_vrootwidth(), top + made.winfo_vrootheight()
        x = max(left + px(6), min(x, right - width - px(6)))
        if y + height > bottom - px(6):
            y = max(top + px(6), (above if above is not None else y) - height)
        made.geometry(f"{width}x{height}+{int(x)}+{int(y)}")
        made.deiconify()
        window_look(made, ((33, ctypes.c_int(3)), (34, color_number(BORDER))))

    def tooltip(widget, text, delay=400):
        """Show ``text`` (or what it returns) when the mouse rests on ``widget``."""
        state = SimpleNamespace(timer=None, window=None)

        def hide(_event=None):
            if state.timer is not None:
                widget.after_cancel(state.timer)
                state.timer = None
            window, state.window = state.window, None
            if window is not None:
                window.destroy()

        def show():
            state.timer = None
            words = text() if callable(text) else text
            if not words or not widget.winfo_exists():
                return
            state.window = tip = popup(widget.winfo_toplevel())
            tk.Label(
                tip.inside, text=words, bg=t["tip_bg"], fg=FG, font=(SANS, 9),
                padx=px(10), pady=px(6), justify="left", wraplength=px(420),
            ).pack()  # fmt: skip
            x, y = widget.winfo_rootx(), widget.winfo_rooty()
            show_popup(tip, x, y + widget.winfo_height() + px(6), above=y - px(6))

        def enter(_event=None):
            hide()
            state.timer = widget.after(delay, show)

        widget.bind("<Enter>", enter, add="+")
        for event in ("<Leave>", "<ButtonPress>", "<Destroy>", "<Unmap>"):
            widget.bind(event, hide, add="+")
        widget.show_tooltip, widget.hide_tooltip = show, hide

    # ---------- buttons ----------
    class Pressable(tk.Canvas):
        """What every drawn button shares: mouse, keyboard (Tab, Space, Enter)
        and its states. ``paint`` draws it."""

        def __init__(self, parent, width, height, back, enabled=True):
            super().__init__(
                parent, width=width, height=height, bg=back, highlightthickness=0, bd=0,
                takefocus=enabled, cursor="hand2" if enabled else "arrow",
            )  # fmt: skip
            self.w, self.h = width, height
            self.enabled, self.hover, self.down, self.focused = enabled, False, False, False
            for event, changes in (
                ("<Enter>", {"hover": True}),
                ("<Leave>", {"hover": False, "down": False}),
                ("<ButtonPress-1>", {"down": True}),
                ("<FocusIn>", {"focused": True}),
                ("<FocusOut>", {"focused": False}),
            ):
                self.bind(event, lambda _event, changes=changes: self._change(**changes))
            self.bind("<ButtonRelease-1>", self._release)
            for key in ("<space>", "<Return>"):
                self.bind(key, self._key)

        def _change(self, **changes):
            for name, value in changes.items():
                setattr(self, name, value)
            self._draw()

        def _release(self, event):
            pressed = self.down
            self._change(down=False)
            if pressed and self.enabled and 0 <= event.x <= self.w and 0 <= event.y <= self.h:
                self.press()

        def _key(self, _event):
            if self.enabled:
                self.press()
            return "break"  # a dialog's own Enter must not run as well

        def set_state(self, enabled):
            self.enabled = bool(enabled)
            self.hover = self.down = False
            self.configure(cursor="hand2" if self.enabled else "arrow", takefocus=self.enabled)
            self._draw()

        def _draw(self):
            self.delete("all")
            self.paint()

        def back(self, fill, outline="", radius=9):
            """The rounded background; a ring while the keyboard is on it."""
            line = 1
            if self.focused and self.enabled:
                outline, line = (FG if fill == ACCENT else ACCENT), 2
            if fill or outline:
                self.shape = shapes.box(self.w, self.h, px(radius), fill, outline, line)
                self.create_image(0, 0, image=self.shape, anchor="nw")

    def words(label):
        """The text of a button, and whether an arrow ends it: "▾" for a menu, or "▴◂▸"."""
        return label.rstrip(" ▾▴◂▸"), label.endswith(("▾", "▴", "◂", "▸"))

    def label_width(font, label):
        text, opens = words(label)
        return font.measure(text) + (px(20) if opens else 0)

    def draw_label(button, x, color):
        """The button's text from ``x`` on, with the menu arrow after it."""
        text, opens = words(button.label)
        middle = button.h / 2
        button.create_text(x, middle, text=text, anchor="w", fill=color, font=button.f)
        if opens:
            button.arrow = shapes.chevron(px(14), color, px(2) * 0.8, button.label[-1])
            left = x + button.f.measure(text) + (px(6) if text else px(3))
            button.create_image(left, middle, image=button.arrow, anchor="w")

    class Btn(Pressable):
        """Styles: primary, secondary, soft (tinted), ghost, danger, and for rows
        of tabs nav / nav_on and seg / seg_on."""

        def __init__(
            self, parent, text, command, style="primary", padx=20, height=40, parent_bg=SURF,
            enabled=True, sky="",
        ):  # fmt: skip
            self.f = tkfont.Font(family=SEMI, size=10)
            self.label, self.cmd, self.style, self.padx = text, command, style, px(padx)
            self.sky = sky  # "moon" or "sun": drawn in place of the text
            width = (px(18) if sky else label_width(self.f, text)) + self.padx * 2
            super().__init__(parent, width, px(height), parent_bg, enabled)
            self._draw()

        def press(self):
            self.cmd()

        def set_text(self, text):
            self.label = text
            self.w = label_width(self.f, text) + self.padx * 2
            self.configure(width=self.w, height=self.h)
            self._draw()

        def paint(self):
            # style: (fill, fill under the mouse, fill while pressed, text, line)
            fill, over, pressed, color, line = {
                "primary": (ACCENT, t["accent_h"], t["accent_p"], t["on_accent"], ""),
                "secondary": (SURF2, t["btn_secondary_hover"], t["pill_down"], FG, BORDER),
                "soft": (t["badge_bg"], t["btn_secondary_hover"], t["pill_down"], t["badge_fg"], ""),
                "danger": ("", t["danger_bg_active"], t["danger_bg_active"], t["danger_fg"], ""),
                "nav": ("", SURF2, t["pill_down"], MUTED, ""),
                "nav_on": (t["badge_bg"], t["badge_bg"], t["badge_bg"], t["badge_fg"], ""),
                "seg": ("", "", "", MUTED, ""),
                "seg_on": (t["raised"], t["raised"], t["raised"], FG, ""),
            }.get(self.style, ("", SURF2, t["pill_down"], MUTED, ""))
            if not self.enabled:
                color = t["disabled_fg"]
                fill = {
                    "primary": t["btn_disabled_primary"],
                    "secondary": t["btn_disabled_secondary"],
                    "soft": t["btn_disabled_secondary"],
                }.get(self.style, "")
                line = t["card_border"] if self.style == "secondary" else ""
            elif self.down or self.hover:
                fill = pressed if self.down else over
                if color == MUTED:
                    color = FG
            self.back(fill, line, 7 if self.style.startswith("seg") else 9)
            if self.sky:
                self.sign = shapes.sky(self.sky, px(18), color)
                self.create_image(self.w / 2, self.h / 2, image=self.sign)
                return
            draw_label(self, (self.w - label_width(self.f, self.label)) / 2, color)

    class IconAction(Pressable):
        """A clip card's button: an icon (or none) and a word, as wide as its column."""

        def __init__(self, parent, icon, label, tip, command, parent_bg=SURF):
            self.f = tkfont.Font(family=SEMI, size=9)
            self.icon, self.label, self.command = icon, label, command
            self.requested_width = label_width(self.f, label) + px(48)
            super().__init__(parent, self.requested_width, px(36), parent_bg)
            self.bind("<Configure>", self._resized, add="+")
            tooltip(self, tip)
            self._draw()

        def _resized(self, event):
            self.w, self.h = event.width, event.height
            self._draw()

        def press(self):
            self.command()

        def set_command(self, command):
            self.command = command

        def paint(self):
            fill, line = t["pill"], t["pill_outline"]
            color, tint = FG, t["highlight_fg"]
            if not self.enabled:
                fill, line = t["pill_disabled"], t["card_border"]
                color = tint = t["disabled_fg"]
            elif self.down or self.hover:
                fill = t["pill_down"] if self.down else t["pill_hover"]
            self.back(fill, line)
            size, gap = px(16), px(8)
            if not self.icon:
                draw_label(self, (self.w - label_width(self.f, self.label)) / 2, color)
                return
            self.sign = shapes.icon(ICONS / f"{self.icon}.png", size, tint)
            x = (self.w - size - gap - label_width(self.f, self.label)) / 2
            self.create_image(x, self.h / 2, image=self.sign, anchor="w")
            draw_label(self, x + size + gap, color)

    class Toggle(Pressable):
        """A small word with a round mark that is switched on and off (2.15.0).
        ``command`` gets the new state; ``set`` shows a state."""

        def __init__(self, parent, text, tips, command, back=SURF):
            self.f = tkfont.Font(family=SEMI, size=9)
            self.label, self.tips, self.command, self.on = text, tips, command, False
            super().__init__(parent, self.f.measure(text) + px(37), px(24), back)
            tooltip(self, lambda: self.tips[self.on])
            self._draw()

        def press(self):
            self.command(not self.on)

        def set(self, on):
            if on != self.on:
                self.on = on
                self._draw()

        def paint(self):
            side, over = px(14), self.hover or self.down
            if self.on:
                fill, color = t["badge_bg"], t["badge_fg"]
                self.spot = shapes.dot(side, color)
                self.sign = shapes.tick(side, fill, px(2) * 0.8)
            else:
                fill, color = (SURF2 if over else ""), (FG if over else MUTED)
                self.spot = shapes.box(side, side, side / 2, "", color, 1)
            self.back(fill, "", 12)
            self.create_image(px(8), self.h / 2, image=self.spot, anchor="w")
            if self.on:
                self.create_image(px(8), self.h / 2, image=self.sign, anchor="w")
            self.create_text(
                px(28), self.h / 2, text=self.label, anchor="w", fill=color, font=self.f
            )

    class OneLine(tk.Label):
        """Text that never takes more than one line: what does not fit ends in
        "…" and is shown in full under the mouse. It asks for no width itself."""

        def __init__(self, parent, text="", size=9, family=SANS, fg=MUTED, bg=SURF, anchor="w"):
            self.f = tkfont.Font(family=family, size=size)
            self.full = str(text)
            super().__init__(
                parent, bg=bg, fg=fg, font=self.f, anchor=anchor, width=1,
                bd=0, padx=0, pady=0, highlightthickness=0,
            )  # fmt: skip
            tooltip(self, lambda: self.full if self.cget("text") != self.full else "")
            self.bind("<Configure>", self._fit, add="+")

        def configure(self, cnf=None, **options):
            if "text" in options:
                self.full = " ".join(str(options.pop("text")).split())
                self._fit()
            return super().configure(cnf, **options) if cnf or options else None

        config = configure

        def _fit(self, _event=None):
            super().configure(text=shorten(self.full, self.f.measure, self.winfo_width()))

    def segments(parent, choices, chosen, command, back=BG, height=32, sky=None):
        """A row of joined choices, one of them on. Returns (frame, {name: button}).
        ``sky`` names the choices shown as a moon or sun; their label is the hint."""
        frame = ttk.Frame(parent, style="Track.TFrame")
        buttons = {}
        for name, label in choices:
            buttons[name] = Btn(
                frame, label, lambda name=name: command(name),
                "seg_on" if name == chosen else "seg", padx=16, height=height, parent_bg=SURF2,
                sky=(sky or {}).get(name, ""),
            )  # fmt: skip
            if buttons[name].sky:
                tooltip(buttons[name], label)
            buttons[name].pack(
                side="left", padx=(px(4) if len(buttons) == 1 else 0, px(4)), pady=px(4)
            )
        return frame, buttons

    # ---------- small parts ----------
    class Chip(tk.Canvas):
        """A state in words with a colored dot."""

        def __init__(self, parent, parent_bg=BG):
            super().__init__(
                parent, width=px(10), height=px(30), bg=parent_bg, highlightthickness=0, bd=0
            )
            self.f = tkfont.Font(family=SANS, size=9)

        def set(self, text, color):
            width, height = self.f.measure(text) + px(40), px(30)
            self.configure(width=width, height=height)
            self.delete("all")
            self.shape = shapes.box(width, height, height / 2, SURF2, t["card_border"])
            self.spot = shapes.dot(px(8), color)
            self.create_image(0, 0, image=self.shape, anchor="nw")
            self.create_image(px(13), height / 2, image=self.spot, anchor="w")
            self.create_text(px(28), height / 2, text=text, anchor="w", fill=FG, font=self.f)

    def tag(parent, text, fill, color, back=SURF):
        """A small rounded label."""
        font = tkfont.Font(family=SEMI, size=9)
        height = font.metrics("linespace") + px(8)
        shape = shapes.box(font.measure(text) + px(20), height, height / 2, fill)
        made = tk.Label(
            parent, text=text, image=shape, compound="center", bg=back, fg=color, font=font,
            bd=0, padx=0, pady=0,
        )  # fmt: skip
        made.image, made.font = shape, font
        return made

    class Progress(tk.Canvas):
        def __init__(self, parent, parent_bg=SURF):
            super().__init__(parent, height=px(8), bg=parent_bg, highlightthickness=0, bd=0)
            self.cur = self.target = 0.0
            self.bind("<Configure>", lambda _event: self._draw())
            self._tick()

        def set(self, value, instant=False):
            self.target = max(0.0, min(100.0, float(value)))
            if instant:
                self.cur = self.target
                self._draw()

        def _tick(self):
            if abs(self.target - self.cur) > 0.05:
                self.cur += (self.target - self.cur) * 0.22
                self._draw()
            self.after(30, self._tick)

        def _bar(self, width, color):
            # Two round ends and a plain middle: nothing new to draw per step.
            height = self.winfo_height()
            end = shapes.dot(height, color)
            self.ends.append(end)
            self.create_image(0, 0, image=end, anchor="nw")
            self.create_image(width - height, 0, image=end, anchor="nw")
            if width > height:
                self.create_rectangle(
                    height / 2, 0, width - height / 2, height, fill=color, outline="", width=0
                )

        def _draw(self):
            self.delete("all")
            self.ends = []
            width, height = self.winfo_width(), self.winfo_height()
            if width < 4 or height < 2:
                return
            self._bar(width, SURF2)
            if self.cur > 0.1:
                self._bar(max(height, int(width * self.cur / 100)), ACCENT)

    class Steps(tk.Canvas):
        """What a run is doing. A step gets its tick only when it is finished, and
        the last one only when the whole run is (2.9.76)."""

        NAMES = {1: "Fetch audio", 2: "Transcribe", 3: "Make clips", 4: "Save files"}
        CLIPS, DONE = 3, 5

        def __init__(self, parent, clips=True, parent_bg=SURF):
            super().__init__(parent, height=px(30), bg=parent_bg, highlightthickness=0, bd=0)
            self.phase, self.missed = 0, None
            self.clips = bool(clips)
            self.f = tkfont.Font(family=SANS, size=10)
            self.on = tkfont.Font(family=SEMI, size=10)
            self.bind("<Configure>", lambda _event: self._draw())

        def begin(self, clips):
            """Show the steps of a run with or without clips, none of them done."""
            self.clips = bool(clips)
            self.set(0)

        def state(self, step):
            if step == self.missed:
                return "missed"
            return "done" if self.phase > step else "active" if self.phase == step else ""

        def set(self, phase, missed=None):
            """``phase`` is the step being done, 0 for none, DONE when all are.
            ``missed`` is a step that ended without a result."""
            self.phase, self.missed = phase, missed
            self._draw()

        def _draw(self):
            self.delete("all")
            self.signs = []
            width, middle = self.winfo_width(), self.winfo_height() / 2
            if width < 10:
                return
            size, gap, line = px(24), px(10), px(2)
            # The lines between the steps share the width the words leave.
            steps = [step for step in self.NAMES if self.clips or step != self.CLIPS]
            words = [self.on.measure(self.NAMES[step]) for step in steps]
            used = sum(words) + len(words) * (size + gap) + (len(words) - 1) * px(28)
            between = max(px(8), (width - used) / (len(words) - 1))
            x = 0
            for number, step in enumerate(steps, 1):
                name, state = self.NAMES[step], self.state(step)
                done, active, missed = state == "done", state == "active", state == "missed"
                if missed:
                    circle = shapes.dot(size, t["notice_bg"])
                elif done or active:
                    circle = shapes.dot(size, t["ok"] if done else ACCENT)
                else:
                    circle = shapes.box(size, size, size / 2, SURF2, BORDER)
                self.signs.append(circle)
                self.create_image(x, middle, image=circle, anchor="w")
                if done:
                    mark = shapes.tick(size, t["on_accent"], px(2))
                    self.signs.append(mark)
                    self.create_image(x, middle, image=mark, anchor="w")
                else:
                    self.create_text(
                        x + size / 2, middle, text="!" if missed else str(number), font=(SEMI, 9),
                        fill=t["on_accent"] if active else t["notice_fg"] if missed else MUTED,
                    )  # fmt: skip
                self.create_text(
                    x + size + gap, middle, text=name, anchor="w",
                    font=self.on if active else self.f, fill=FG if state else MUTED,
                )  # fmt: skip
                x += size + gap + words[number - 1] + px(14)
                if number < len(steps):
                    self.create_line(
                        x, middle, x + between, middle, width=line,
                        fill=t["ok"] if done else t["line"],
                    )  # fmt: skip
                    x += between + px(14)

    class Slider(tk.Canvas):
        """A volume slider: drag, click, or the arrow keys. ``command(value)``."""

        def __init__(self, parent, low, high, step, length=200, command=None, back=SURF):
            super().__init__(
                parent, width=px(length), height=px(24), bg=back, highlightthickness=0, bd=0,
                takefocus=True, cursor="hand2",
            )  # fmt: skip
            self.low, self.high, self.step, self.command = low, high, step, command
            self.value, self.lit, self.w, self.h = low, False, px(length), px(24)
            for event in ("<ButtonPress-1>", "<B1-Motion>"):
                self.bind(event, self._point)
            for key, move in (("Left", -1), ("Down", -1), ("Right", 1), ("Up", 1)):
                self.bind(
                    f"<{key}>", lambda _event, move=move: self.set(self.value + move * self.step)
                )
            for event, lit in (("<Enter>", 1), ("<Leave>", 0), ("<FocusIn>", 1), ("<FocusOut>", 0)):
                self.bind(event, lambda _event, lit=lit: self._light(lit))
            self._draw()

        def _light(self, lit):
            self.lit = bool(lit)
            self._draw()

        def _point(self, event):
            knob = px(16)
            part = (event.x - knob / 2) / (self.w - knob)
            self.set(self.low + part * (self.high - self.low))

        def get(self):
            return self.value

        def set(self, value):
            value = max(self.low, min(self.high, round(value / self.step) * self.step))
            if value != self.value:
                self.value = value
                self._draw()
                if self.command:
                    self.command(value)

        def _draw(self):
            self.delete("all")
            knob, thin = px(16), px(4)
            x = (self.w - knob) * (self.value - self.low) / (self.high - self.low)
            self.signs = [
                shapes.box(self.w, thin, thin / 2, t["slider_groove"]),
                shapes.box(max(thin, int(x + knob / 2)), thin, thin / 2, ACCENT),
                shapes.dot(knob, t["accent_h"] if self.lit else ACCENT),
            ]
            for sign, left in zip(self.signs, (0, 0, x)):
                self.create_image(left, self.h / 2, image=sign, anchor="w")

    def check(parent, text, variable, command=None, strong=False):
        """A tick box on a card."""
        made = ttk.Checkbutton(
            parent, text=text, variable=variable, command=command or "", cursor="hand2",
            style="Strong.Dark.TCheckbutton" if strong else "Dark.TCheckbutton",
        )  # fmt: skip
        return made

    def field(parent, size=10, pad=9, **options):
        """A rounded one-line text box. Returns (its frame, the tk.Entry in it)."""
        frame = ttk.Frame(parent, style="Field.TFrame")
        entry = tk.Entry(
            frame, bg=SURF2, fg=FG, insertbackground=FG, relief="flat", bd=0,
            highlightthickness=0, font=(SANS, size), selectbackground=ACCENT,
            selectforeground=t["on_accent"], **options,
        )  # fmt: skip
        entry.pack(fill="x", expand=True, padx=px(12), pady=px(pad))
        entry.bind("<FocusIn>", lambda _event: frame.state(["focus"]), add="+")
        entry.bind("<FocusOut>", lambda _event: frame.state(["!focus"]), add="+")
        frame.bind("<Button-1>", lambda _event: entry.focus_set())
        return frame, entry

    def card(parent, pad_y=18):
        outer = ttk.Frame(parent, style="Card.TFrame")
        inner = tk.Frame(outer, bg=SURF)
        inner.pack(fill="both", expand=True, padx=px(22), pady=px(pad_y))
        return outer, inner

    def section_header(parent, title, subtitle, badge=None):
        """The top of a page. Returns (row for buttons, row of the title)."""
        header = tk.Frame(parent, bg=BG, height=px(58))
        header.pack(fill="x", padx=px(26), pady=(px(14), px(10)))
        header.pack_propagate(False)
        group = tk.Frame(header, bg=BG)
        group.pack(side="left", fill="both", expand=True)
        title_row = tk.Frame(group, bg=BG)
        title_row.pack(anchor="w", fill="x")
        tk.Label(title_row, text=title, bg=BG, fg=FG, font=(SEMI, 18), bd=0, pady=0).pack(
            side="left"
        )
        if badge:
            tag(title_row, badge, t["badge_bg"], t["badge_fg"], BG).pack(
                side="left", padx=(px(10), 0), pady=(px(4), 0)
            )
        tk.Label(
            group, text=subtitle, bg=BG, fg=MUTED, font=(SANS, 10), anchor="w", bd=0, pady=0
        ).pack(anchor="w", fill="x")
        return header, title_row

    # ---------- menus ----------
    def close_menu():
        window, current.menu = current.menu, None
        if window is not None:
            current.menu_closed = time.monotonic()
            try:
                window.destroy()
            except tk.TclError:
                pass

    def menu(anchor, items):
        """Open a menu under ``anchor``: (label, command) pairs, None for a line.
        A command of None is greyed out. Pressing the button again closes it."""
        was_open = current.menu is not None or time.monotonic() - current.menu_closed < 0.3
        close_menu()
        if was_open and current.menu_owner is anchor:
            current.menu_owner = None
            return
        current.menu_owner = anchor
        window = current.menu = popup(anchor.winfo_toplevel())
        font = tkfont.Font(family=SANS, size=10)
        rows = []
        chosen = SimpleNamespace(row=-1)
        width = max(font.measure(item[0]) for item in items if item) + px(44)
        high = px(34)

        def light(number):
            chosen.row = number
            for index, row in enumerate(rows):
                row.delete("all")
                on = index == number and row.command is not None
                danger = row.label.startswith("Delete")
                if on:
                    row.shape = shapes.box(
                        width - px(8), high, px(7),
                        t["danger_bg_active"] if danger else t["btn_secondary_hover"],
                    )  # fmt: skip
                    row.create_image(px(4), 0, image=row.shape, anchor="nw")
                color = t["danger_fg"] if danger else FG
                row.create_text(
                    px(16), high / 2, text=row.label, anchor="w", font=font,
                    fill=color if row.command else t["disabled_fg"],
                )  # fmt: skip

        def run(number):
            if 0 <= number < len(rows) and rows[number].command is not None:
                command = rows[number].command
                close_menu()
                current.menu_owner = None
                command()

        def move(step):
            number = chosen.row
            for _row in rows:
                number = (number + step) % len(rows)
                if rows[number].command is not None:
                    light(number)
                    break
            return "break"

        inside = window.inside
        tk.Frame(inside, bg=t["tip_bg"], height=px(4)).pack()
        for item in items:
            if item is None:
                tk.Frame(inside, bg=BORDER, height=1).pack(fill="x", padx=px(10), pady=px(4))
                continue
            row = tk.Canvas(
                inside, width=width, height=high, bg=t["tip_bg"], highlightthickness=0, bd=0,
                cursor="hand2" if item[1] else "arrow",
            )  # fmt: skip
            row.label, row.command = item
            number = len(rows)
            row.bind("<Enter>", lambda _event, number=number: light(number))
            row.bind("<ButtonRelease-1>", lambda _event, number=number: run(number))
            row.pack()
            rows.append(row)
        tk.Frame(inside, bg=t["tip_bg"], height=px(4)).pack()
        light(-1)
        window.bind("<Down>", lambda _event: move(1))
        window.bind("<Up>", lambda _event: move(-1))
        window.bind("<Return>", lambda _event: run(chosen.row))
        window.bind("<Escape>", lambda _event: close_menu())

        def left():
            if current.menu is window and not str(window.focus_get() or "").startswith(str(window)):
                close_menu()

        window.bind("<FocusOut>", lambda _event: window.after(80, left))
        x, y = anchor.winfo_rootx(), anchor.winfo_rooty()
        show_popup(window, x, y + anchor.winfo_height() + px(4), above=y - px(4))
        window.lift()
        window.focus_force()
        return window

    # ---------- messages ----------
    def show_dialog(d, parent, focus=None):
        """Center a finished dialog over ``parent`` and show it."""
        d.update_idletasks()
        width, height = d.winfo_reqwidth(), d.winfo_reqheight()
        if parent.winfo_viewable():
            x = parent.winfo_rootx() + (parent.winfo_width() - width) // 2
            y = parent.winfo_rooty() + (parent.winfo_height() - height) // 2
        else:
            x = (d.winfo_screenwidth() - width) // 2
            y = (d.winfo_screenheight() - height) // 2
        d.geometry(f"+{max(x, d.winfo_vrootx())}+{max(y, d.winfo_vrooty())}")
        d.deiconify()
        title_bar(d, SURF)
        d.grab_set()
        (focus or d).focus_set()

    def message(parent, title, text, kind="error", buttons=(("OK", None),), checks=()):
        """Show ``text`` and wait. ``buttons`` are (label, answer) pairs, the first
        one for Enter; Esc and closing the window give the last one's answer. The
        part before the first empty line is shown as the heading. ``checks`` are
        (label, variable, command) tick boxes under the text."""
        d = tk.Toplevel(parent)
        d.withdraw()
        d.title(title)
        d.configure(bg=SURF)
        if parent.winfo_viewable():
            d.transient(parent)
        d.resizable(False, False)
        result = SimpleNamespace(answer=buttons[-1][1])

        def done(answer):
            result.answer = answer
            d.destroy()

        body = tk.Frame(d, bg=SURF)
        body.pack(padx=px(26), pady=px(24))
        row = tk.Frame(body, bg=SURF)
        row.pack(fill="x")
        color = {"error": t["err"], "warn": t["warn"]}.get(kind, ACCENT)
        sign = {"info": "i", "ask": "?"}.get(kind, "!")
        icon = tk.Canvas(
            row, width=px(40), height=px(40), bg=SURF, highlightthickness=0
        )
        d.sign = shapes.dot(px(40), color)
        icon.create_image(0, 0, image=d.sign, anchor="nw")
        icon.create_text(px(20), px(20), text=sign, fill=SURF, font=(SEMI, 16))
        icon.pack(side="left", anchor="n")
        words = tk.Frame(row, bg=SURF)
        words.pack(side="left", padx=(px(16), 0), fill="x", expand=True)
        heading, _, rest = str(text).strip().partition("\n\n")
        if len(heading) > 160:  # a long text reads better as plain text
            heading, rest = "", str(text).strip()
        for part, fg, font in ((heading, FG, (SEMI, 11)), (rest.strip(), MUTED, (SANS, 10))):
            if part:
                tk.Label(
                    words, text=part, bg=SURF, fg=fg if heading else FG, font=font,
                    justify="left", anchor="w", wraplength=px(420),
                ).pack(fill="x", pady=(px(6), 0))  # fmt: skip
        for number, (label, variable, command) in enumerate(checks):
            check(words, label, variable, command).pack(
                anchor="w", pady=(px(8 if number else 16), 0)
            )
        line = tk.Frame(body, bg=SURF)
        line.pack(fill="x", pady=(px(22), 0))
        for number, (label, answer) in reversed(list(enumerate(buttons))):
            Btn(
                line, label, lambda answer=answer: done(answer),
                "secondary" if number else "primary", padx=26, height=36,
            ).pack(side="right", padx=(px(8), 0))  # fmt: skip
        d.bind("<Return>", lambda _event: done(buttons[0][1]))
        d.bind("<Escape>", lambda _event: d.destroy())
        before = parent.grab_current()
        show_dialog(d, parent)
        parent.wait_window(d)
        try:  # a dialog this one was opened from holds the window again
            if before is not None and before.winfo_exists():
                before.grab_set()
        except tk.TclError:
            pass
        return result.answer

    def askyesno(title, text, icon="question", checks=(), **_options):
        kind = "warn" if icon == "warning" else "ask"
        return message(current.app, title, text, kind, (("Yes", True), ("No", False)), checks)

    def showwarning(title, text, **_options):
        message(current.app, title, text, "warn")

    def dress(app):
        """Set up the ttk styles of a new window."""
        current.app = app
        style = ttk.Style(app)
        style.theme_use("clam")
        shapes.dress(style, t, px)
        style.configure("Dark.TCheckbutton", font=(SANS, 10))
        style.layout("Strong.Dark.TCheckbutton", style.layout("Dark.TCheckbutton"))
        style.configure("Strong.Dark.TCheckbutton", font=(SEMI, 10))
        style.configure(
            "Dark.TCombobox", foreground=FG, background=SURF, fieldbackground=SURF2,
            selectbackground=SURF2, selectforeground=FG, borderwidth=0, padding=0,
            insertcolor=FG,
        )  # fmt: skip
        style.map(
            "Dark.TCombobox",
            foreground=[("disabled", t["disabled_fg"]), ("readonly", FG)],
            background=[("disabled", SURF), ("active", SURF)],
            fieldbackground=[("active", t["btn_secondary_hover"]), ("readonly", SURF2)],
            selectbackground=[("active", t["btn_secondary_hover"]), ("readonly", SURF2)],
            selectforeground=[("disabled", t["disabled_fg"]), ("readonly", FG)],
        )
        style.configure("ComboboxPopdownFrame", background=BORDER, bordercolor=BORDER, borderwidth=1)
        style.configure("Pick.Treeview", font=(SANS, 10))
        for name, value in (
            ("background", t["tip_bg"]), ("foreground", FG),
            ("selectBackground", t["badge_bg"]), ("selectForeground", t["badge_fg"]),
            ("font", (SANS, 10)), ("borderWidth", 0), ("highlightThickness", 0),
        ):  # fmt: skip
            app.option_add(f"*TCombobox*Listbox.{name}", value)

    return SimpleNamespace(
        Btn=Btn, IconAction=IconAction, Chip=Chip, Progress=Progress, Steps=Steps, Slider=Slider,
        OneLine=OneLine, Toggle=Toggle,
        shapes=shapes, segments=segments, tag=tag, check=check, field=field, card=card,
        section_header=section_header, popup=popup, show_popup=show_popup, tooltip=tooltip,
        menu=menu, close_menu=close_menu, current=current, title_bar=title_bar,
        show_dialog=show_dialog, message=message, dress=dress,
        messagebox=SimpleNamespace(askyesno=askyesno, showwarning=showwarning),
    )  # fmt: skip
